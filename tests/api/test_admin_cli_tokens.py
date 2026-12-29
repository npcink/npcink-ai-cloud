from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.admin_cli_auth import hash_admin_cli_token
from app.api.auth import authorize_internal_request
from app.core.db import dispose_engine, get_session
from app.core.models import (
    ADMIN_API_TOKEN_SCOPE_READ_ONLY,
    ADMIN_API_TOKEN_STATUS_ACTIVE,
    ADMIN_API_TOKEN_STATUS_REVOKED,
    AdminApiToken,
    ServiceAuditEvent,
    Site,
    UsageMeterEvent,
)
from app.domain.agent_feedback.contracts import AGENT_FEEDBACK_EVENT_KIND
from app.setup.security import sha256_text
from tests.api.service_routes_test_support import _build_client
from tests.conftest import TEST_ADMIN_SESSION_SECRET, build_internal_headers

TEST_ADMIN_KEY = "nca_admin_npcink-cloud-admin-key-test-32"
ADMIN_PRINCIPAL = "platform:cli-token-test"
LOGIN_HEADERS = {"origin": "http://testserver", "referer": "http://testserver/"}


def _build_admin_client(
    tmp_path: Path,
    *,
    rate_limit_per_minute: int = 120,
) -> tuple[str, TestClient]:
    database_url, client = _build_client(
        tmp_path,
        settings_overrides={
            "admin_key_sha256": sha256_text(TEST_ADMIN_KEY),
            "admin_principal_id": ADMIN_PRINCIPAL,
            "admin_session_secret": TEST_ADMIN_SESSION_SECRET,
            "admin_cli_token_rate_limit_per_minute": rate_limit_per_minute,
        },
    )
    login = client.post(
        "/admin/auth/login",
        json={"admin_key": TEST_ADMIN_KEY},
        headers=LOGIN_HEADERS,
    )
    assert login.status_code == 200, login.text
    return database_url, client


def _issue_token(client: TestClient, *, label: str = "local-ai") -> dict[str, Any]:
    response = client.post(
        "/internal/admin/v1/cli-tokens",
        json={"label": label},
        headers=build_internal_headers(idempotency_key=f"cli-issue-{label}"),
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]


def _cli_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _audit_rows(
    database_url: str,
    token_id: str,
    *,
    event_kind: str = "admin_cli_token.access",
) -> list[ServiceAuditEvent]:
    with get_session(database_url) as session:
        return list(
            session.scalars(
                select(ServiceAuditEvent).where(
                    ServiceAuditEvent.scope_kind == "admin_cli_token",
                    ServiceAuditEvent.scope_id == token_id,
                    ServiceAuditEvent.event_kind == event_kind,
                )
            )
        )


def test_listing_prioritizes_older_active_tokens_before_bounded_history(tmp_path: Path) -> None:
    database_url, client = _build_admin_client(tmp_path)
    try:
        issued = _issue_token(client)
        now = datetime.now(UTC)
        with get_session(database_url) as session:
            record = session.get(AdminApiToken, issued["token_id"])
            assert record is not None
            record.created_at = now - timedelta(days=1)
            session.add_all(
                AdminApiToken(
                    token_id=f"admintok_history_{index}",
                    token_hash=f"{index:064x}",
                    status=ADMIN_API_TOKEN_STATUS_REVOKED
                    if index
                    else ADMIN_API_TOKEN_STATUS_ACTIVE,
                    created_by=ADMIN_PRINCIPAL,
                    created_at=now,
                    expires_at=now + timedelta(days=1) if index else now - timedelta(seconds=1),
                )
                for index in range(201)
            )
            session.commit()

        response = client.get(
            "/internal/admin/v1/cli-tokens", headers=build_internal_headers()
        )
        assert response.status_code == 200
        tokens = response.json()["data"]["tokens"]
        assert len(tokens) == 200
        assert tokens[0]["token_id"] == issued["token_id"]
        assert tokens[0]["status"] == "active"
        assert any(token["status"] == "expired" for token in tokens[1:])
        assert all(token["status"] in {"revoked", "expired"} for token in tokens[1:])
    finally:
        client.close()
        dispose_engine(database_url)


def test_issue_returns_plaintext_once_and_stores_only_hash(tmp_path: Path) -> None:
    database_url, client = _build_admin_client(tmp_path)
    try:
        issued = _issue_token(client)
        token = str(issued["token"])
        assert token.startswith("npcink_cli_ro_")
        assert issued["scope"] == ADMIN_API_TOKEN_SCOPE_READ_ONLY
        assert issued["status"] == ADMIN_API_TOKEN_STATUS_ACTIVE

        with get_session(database_url) as session:
            record = session.get(AdminApiToken, str(issued["token_id"]))
            assert record is not None
            assert record.token_hash == hash_admin_cli_token(token)
            assert token not in record.token_hash
            assert record.label == "local-ai"
            assert record.created_by == ADMIN_PRINCIPAL

        listed = client.get(
            "/internal/admin/v1/cli-tokens",
            headers=build_internal_headers(),
        )
        assert listed.status_code == 200
        payload = json.dumps(listed.json())
        assert token not in payload
        assert hash_admin_cli_token(token) not in payload
        assert listed.json()["data"]["tokens"][0]["token_id"] == issued["token_id"]
    finally:
        dispose_engine(database_url)


def test_readonly_token_can_call_whitelisted_get_and_is_audited(tmp_path: Path) -> None:
    database_url, client = _build_admin_client(tmp_path)
    try:
        issued = _issue_token(client)
        token = str(issued["token"])
        response = client.get(
            "/internal/service/audit-events",
            headers=_cli_headers(token),
        )
        assert response.status_code == 200, response.text

        rows = _audit_rows(database_url, str(issued["token_id"]))
        assert [row.outcome for row in rows] == ["success"]
        assert rows[0].actor_kind == "admin_cli_token"
        assert rows[0].actor_ref == issued["token_id"]
        assert rows[0].event_kind == "admin_cli_token.access"

        with get_session(database_url) as session:
            record = session.get(AdminApiToken, str(issued["token_id"]))
            assert record is not None
            assert record.last_used_at is not None
    finally:
        dispose_engine(database_url)


def test_readonly_token_allowlist_is_operational_metadata_only(tmp_path: Path) -> None:
    database_url, client = _build_admin_client(tmp_path)
    try:
        headers = _cli_headers(str(_issue_token(client)["token"]))
        for path in (
            "/internal/admin/v1/overview",
            "/internal/admin/v1/runtime-telemetry",
            "/internal/admin/v1/runtime-telemetry?history_days=270",
            "/internal/admin/v1/runtime-telemetry/runs",
            "/internal/admin/v1/agent-feedback",
            "/internal/service/audit-events",
            "/internal/service/audit-events/summary",
        ):
            response = client.get(path, headers=headers)
            assert response.status_code == 200, (path, response.text)

        for path in (
            "/internal/admin/v1/accounts",
            "/internal/admin/v1/accounts/acc_1/credit-ledger",
            "/internal/admin/v1/accounts/acc_1/payment-orders",
            "/internal/admin/v1/support-requests/req_1/attachments/attachment_1",
            "/internal/admin/v1/provider-connections",
        ):
            response = client.get(path, headers=headers)
            assert response.status_code == 403, (path, response.text)
            assert response.json()["error_code"] == "auth.admin_cli_token_route_forbidden"

        response = client.get(
            "/internal/service/audit-events?include_payload=true",
            headers=headers,
        )
        assert response.status_code == 403
        assert response.json()["error_code"] == "auth.admin_cli_token_audit_payload_forbidden"
        legacy = client.get(
            "/internal/service/audit-events?include_payload=true",
            headers=build_internal_headers(),
        )
        assert legacy.status_code == 200, legacy.text
    finally:
        dispose_engine(database_url)


def test_readonly_token_reads_only_bounded_feedback_summary(tmp_path: Path) -> None:
    database_url, client = _build_admin_client(tmp_path)
    path = "/internal/admin/v1/agent-feedback"
    note = "private note not part of the feedback summary"
    try:
        token = str(_issue_token(client)["token"])
        client.cookies.clear()
        headers = _cli_headers(token)
        recent = datetime.now(UTC) - timedelta(minutes=5)
        with get_session(database_url) as session:
            session.add_all([Site(site_id=site, name=site) for site in ("site_alpha", "site_beta")])
            session.flush()
            for site, age, outcome in (
                ("site_alpha", 0, "accepted"),
                ("site_alpha", 2, "rejected"),
                ("site_beta", 0, "rejected"),
            ):
                session.add(
                    UsageMeterEvent(
                        site_id=site,
                        event_kind=AGENT_FEEDBACK_EVENT_KIND,
                        meter_key="agent_feedback.editor",
                        dedupe_key=f"cli-feedback-{site}-{age}",
                        created_at=recent - timedelta(hours=age),
                        payload_json={"local_outcome": outcome, "operator_note": note},
                    )
                )
            session.commit()

        params = {"site_id": " site_alpha ", "window_hours": 1}
        response = client.get(path, params=params, headers=headers)
        assert response.status_code == 200, response.text
        data = response.json()["data"]
        assert (data["scope"], data["site_id"], data["window_hours"]) == ("site", "site_alpha", 1)
        assert data["events_total"] == 1
        assert data["quality_outcomes"] == {"accepted": 1}
        assert data["read_only"] is True
        assert data["boundary"]["production_mutation"] is False
        assert note not in response.text

        default = client.get(path, headers=headers)
        assert default.status_code == 200
        assert default.json()["data"]["window_hours"] == 24
        assert default.json()["data"]["events_total"] == 3
        maximum = client.get(path, params={"window_hours": 168}, headers=headers)
        assert maximum.status_code == 200
        assert maximum.json()["data"]["window_hours"] == 168
        for invalid_window in (0, 169):
            invalid = client.get(path, params={"window_hours": invalid_window}, headers=headers)
            assert invalid.status_code == 422

        for extra in ({"include_payload": "true"}, {"dimension": "outcomes"}):
            forbidden = client.get(path, params={**params, **extra}, headers=headers)
            assert forbidden.status_code == 403
            assert forbidden.json()["error_code"] == "auth.admin_cli_token_feedback_query_forbidden"
            assert forbidden.json()["data"] == {}
        assert client.get(path, params=params).status_code == 401
        assert client.post(path, headers=headers).status_code == 405
        assert client.get("/v1/agent-feedback/summary", headers=headers).status_code == 401

        with get_session(database_url) as session:
            assert len(session.scalars(select(UsageMeterEvent)).all()) == 3
    finally:
        dispose_engine(database_url)


def test_readonly_token_is_rejected_on_every_write_method(tmp_path: Path) -> None:
    database_url, client = _build_admin_client(tmp_path)
    try:
        token = str(_issue_token(client)["token"])

        matrix_app = FastAPI()
        matrix_app.state.services = client.app.state.services

        @matrix_app.post("/internal/admin/v1/matrix")
        async def matrix_post(request: Request) -> Any:
            auth = await authorize_internal_request(request, require_idempotency=True)
            if auth is not None:
                return auth
            return {"status": "written"}

        @matrix_app.put("/internal/admin/v1/matrix")
        async def matrix_put(request: Request) -> Any:
            auth = await authorize_internal_request(request, require_idempotency=True)
            if auth is not None:
                return auth
            return {"status": "written"}

        @matrix_app.patch("/internal/admin/v1/matrix")
        async def matrix_patch(request: Request) -> Any:
            auth = await authorize_internal_request(request, require_idempotency=True)
            if auth is not None:
                return auth
            return {"status": "written"}

        @matrix_app.delete("/internal/admin/v1/matrix")
        async def matrix_delete(request: Request) -> Any:
            auth = await authorize_internal_request(request, require_idempotency=True)
            if auth is not None:
                return auth
            return {"status": "written"}

        matrix_client = TestClient(matrix_app)
        for method in ("post", "put", "patch", "delete"):
            response = getattr(matrix_client, method)(
                "/internal/admin/v1/matrix",
                headers={**_cli_headers(token), "Idempotency-Key": f"matrix-{method}"},
            )
            assert response.status_code == 403, (method, response.text)
            assert response.json()["error_code"] == "auth.admin_cli_token_read_only"

        # 真实写端点同样被拒绝（在业务逻辑执行前）。
        real_write = client.post(
            "/internal/admin/v1/accounts/acc_matrix/suspend",
            headers={**_cli_headers(token), "Idempotency-Key": "matrix-real-suspend"},
        )
        assert real_write.status_code == 403, real_write.text
        assert real_write.json()["error_code"] == "auth.admin_cli_token_read_only"
    finally:
        dispose_engine(database_url)


def test_readonly_token_cannot_call_confirm_endpoints_or_unknown_reads(
    tmp_path: Path,
) -> None:
    database_url, client = _build_admin_client(tmp_path)
    try:
        token = str(_issue_token(client)["token"])
        for path in (
            "/internal/admin/v1/accounts/creation-operations/op_1"
            "?primary_email=operator%40example.com",
            "/internal/admin/v1/plans/plan_1/parameter-operations/op_1?source_revision=rev_1",
            "/internal/admin/v1/sites/site_1/operations/op_1?action=activate",
            "/internal/admin/v1/accounts/acc_1/credit-ledger/adjustments/op_1",
        ):
            response = client.get(path, headers=_cli_headers(token))
            assert response.status_code == 403, (path, response.text)
            assert response.json()["error_code"] == "auth.admin_cli_token_route_forbidden"
    finally:
        dispose_engine(database_url)


def test_revoked_and_expired_tokens_are_rejected(tmp_path: Path) -> None:
    database_url, client = _build_admin_client(tmp_path)
    try:
        issued = _issue_token(client)
        token = str(issued["token"])
        revoke = client.post(
            f"/internal/admin/v1/cli-tokens/{issued['token_id']}/revoke",
            json={},
            headers=build_internal_headers(idempotency_key="cli-revoke-001"),
        )
        assert revoke.status_code == 200, revoke.text
        rejected = client.get("/internal/service/audit-events", headers=_cli_headers(token))
        assert rejected.status_code == 401
        assert rejected.json()["error_code"] == "auth.admin_cli_token_revoked"

        expired_token = "npcink_cli_ro_expired_token_plaintext_for_test"
        with get_session(database_url) as session:
            session.add(
                AdminApiToken(
                    token_id="admintok_expired0001",
                    token_hash=hash_admin_cli_token(expired_token),
                    label="expired",
                    scope=ADMIN_API_TOKEN_SCOPE_READ_ONLY,
                    status=ADMIN_API_TOKEN_STATUS_ACTIVE,
                    created_by=ADMIN_PRINCIPAL,
                    created_at=datetime.now(UTC) - timedelta(days=2),
                    expires_at=datetime.now(UTC) - timedelta(days=1),
                )
            )
            session.commit()
        expired = client.get(
            "/internal/service/audit-events",
            headers=_cli_headers(expired_token),
        )
        assert expired.status_code == 401
        assert expired.json()["error_code"] == "auth.admin_cli_token_expired"
    finally:
        dispose_engine(database_url)


def test_rate_limit_and_missing_credential_behavior(tmp_path: Path) -> None:
    database_url, client = _build_admin_client(tmp_path, rate_limit_per_minute=2)
    try:
        token = str(_issue_token(client)["token"])
        for _ in range(2):
            allowed = client.get("/internal/service/audit-events", headers=_cli_headers(token))
            assert allowed.status_code == 200, allowed.text
        limited = client.get("/internal/service/audit-events", headers=_cli_headers(token))
        assert limited.status_code == 429
        assert limited.json()["error_code"] == "auth.admin_cli_token_rate_limited"
        assert int(limited.headers["Retry-After"]) > 0

        # 既有内部 token 行为不变：无凭证仍 401，静态 token 仍可读。
        assert client.get("/internal/service/audit-events").status_code == 401
        assert (
            client.get(
                "/internal/service/audit-events",
                headers=build_internal_headers(),
            ).status_code
            == 200
        )
        # 非本体系 bearer 不会被当作 CLI 凭证。
        other_bearer = client.get(
            "/internal/service/audit-events",
            headers={"Authorization": "Bearer not-a-cli-token"},
        )
        assert other_bearer.status_code == 401
        assert other_bearer.json()["error_code"] == "auth.internal_token_required"
    finally:
        dispose_engine(database_url)


def test_token_cannot_issue_or_revoke_tokens(tmp_path: Path) -> None:
    database_url, client = _build_admin_client(tmp_path)
    try:
        issued = _issue_token(client)
        token = str(issued["token"])
        issue_attempt = client.post(
            "/internal/admin/v1/cli-tokens",
            json={"label": "escalation"},
            headers={**_cli_headers(token), "Idempotency-Key": "cli-escalation-issue"},
        )
        assert issue_attempt.status_code == 403
        assert issue_attempt.json()["error_code"] == "auth.admin_cli_token_read_only"

        revoke_attempt = client.post(
            f"/internal/admin/v1/cli-tokens/{issued['token_id']}/revoke",
            json={},
            headers={**_cli_headers(token), "Idempotency-Key": "cli-escalation-revoke"},
        )
        assert revoke_attempt.status_code == 403
        assert revoke_attempt.json()["error_code"] == "auth.admin_cli_token_read_only"
    finally:
        dispose_engine(database_url)


def test_issuance_requires_platform_admin_cookie_session(tmp_path: Path) -> None:
    database_url, client = _build_client(
        tmp_path,
        settings_overrides={
            "admin_key_sha256": sha256_text(TEST_ADMIN_KEY),
            "admin_principal_id": ADMIN_PRINCIPAL,
            "admin_session_secret": TEST_ADMIN_SESSION_SECRET,
        },
    )
    try:
        without_cookie = client.post(
            "/internal/admin/v1/cli-tokens",
            json={"label": "no-session"},
            headers=build_internal_headers(idempotency_key="cli-no-session-001"),
        )
        assert without_cookie.status_code == 403
        assert without_cookie.json()["error_code"] == "admin.cli_token_session_required"
    finally:
        dispose_engine(database_url)


def test_retired_editor_analysis_routes_are_not_available(tmp_path: Path) -> None:
    url, client = _build_admin_client(tmp_path)
    try:
        headers = _cli_headers(str(_issue_token(client)["token"]))
        client.cookies.clear()
        for name in ("editor-adoption", "editor-assist-quality"):
            path = f"/internal/admin/v1/{name}"
            assert path not in client.app.openapi()["paths"]
            assert client.get(path, headers=headers).status_code == 404
    finally:
        dispose_engine(url)


def test_cli_admission_separates_guard_and_denial_from_runs(tmp_path: Path) -> None:
    from app.core.models import CommercialDecisionEvent, RuntimeGuardEvent
    from tests.api.test_media_observability_admin import _run_record

    url, client = _build_admin_client(tmp_path)
    path = "/internal/admin/v1/runtime-telemetry"
    try:
        headers = _cli_headers(str(_issue_token(client)["token"]))
        client.cookies.clear()
        now = datetime.now(UTC) - timedelta(minutes=2)
        with get_session(url) as session:
            session.add(
                Site(site_id="alpha", name="private-name", site_url="https://private.example")
            )
            session.flush()
            for i, reason in enumerate(
                ("output_incomplete", "normalized_text_empty", "private-value")
            ):
                run = _run_record(
                    str(i),
                    "alpha",
                    status="failed",
                    now=now,
                    policy_json={
                        "runtime_diagnostics": {
                            "contract_version": "wordpress_ai_connector_quality.v1",
                            "output_quality_reason": reason,
                        }
                    },
                )
                session.add(run)
            for site, kind, outcome, age in [
                ("alpha", "execute", "deny", 0),
                ("beta", "execute", "deny", 0),
                ("alpha", "resolve", "deny", 0),
                ("alpha", "execute", "allow", 0),
                ("alpha", "execute", "deny", 2),
            ]:
                session.add(
                    CommercialDecisionEvent(
                        site_id=site,
                        request_kind=kind,
                        decision=outcome,
                        decision_code="commercial.quota_exceeded",
                        created_at=now - timedelta(hours=age),
                        payload_json={"note": "private-value"},
                    )
                )
            for scope, operation in [
                ("public_post_site", "execute"),
                ("public_post_key", "execute"),
                ("public_post_ip", "execute"),
                ("public_post_site", "resolve"),
            ]:
                session.add(
                    RuntimeGuardEvent(
                        auth_surface="public",
                        scope_kind=scope,
                        scope_id="private-value",
                        method="POST",
                        path="/v1/runtime/" + operation,
                        event_code="auth.invalid_nonce",
                        status_code=401,
                        created_at=now,
                        site_id="alpha",
                        payload_json={"message": "private-value"},
                    )
                )
            session.commit()
        global_data = client.get(path, headers=headers).json()["data"]
        assert global_data["count_scope"]["provider_calls"] == {
            "all_in_window": ["run.started_at", "provider_call.created_at"],
            "additive_across_windows": False,
        }
        admission = global_data["admission"]
        assert admission["execute_denials"]["by_code"] == {"commercial.quota_exceeded": 2}
        assert admission["guard_site_scope_events"]["by_code"] == {"auth.invalid_nonce": 1}
        assert global_data["totals"]["runs"] == 3
        assert "private" not in json.dumps(global_data)
        scoped = client.get(path + "?site_id=alpha", headers=headers).json()["data"]["admission"]
        assert scoped["execute_denials"]["by_code"] == {"commercial.quota_exceeded": 1}
        assert scoped["guard_site_scope_events"] is None
        filtered = client.get(path + "?capability=text", headers=headers).json()["data"][
            "admission"
        ]
        assert filtered == {"available": False, "reason": "capability_not_recorded"}
        items = client.get(path + "/runs?site_id=alpha", headers=headers).json()["data"]["items"]
        assert {i["run_id"]: i["output_quality_reason"] for i in items} == {
            "0": "output_incomplete",
            "1": "normalized_text_empty",
            "2": None,
        }
        web = client.get(path, headers=build_internal_headers()).json()["data"]
        assert "count_scope" not in web
        assert "admission" not in web and web["site_display"]["alpha"]["name"] == "private-name"
    finally:
        dispose_engine(url)


def test_diagnostic_events_scope_privacy_and_cursor(tmp_path: Path) -> None:
    from app.core.models import (
        HealthSnapshot,
        MediaDerivativeJobMetric,
        PluginObservabilityEvent,
        ProviderCallRecord,
        SiteKnowledgeIndexJobMetric,
        SiteKnowledgeSearchMetric,
    )
    from tests.api.test_media_observability_admin import _run_record

    db, client = _build_admin_client(tmp_path)
    path = "/internal/admin/v1/diagnostic-events"
    now = datetime.now(UTC) - timedelta(minutes=1)
    window = {"since": (now - timedelta(hours=1)).isoformat(), "until": now.isoformat()}
    try:
        headers = _cli_headers(str(_issue_token(client)["token"]))
        client.cookies.clear()
        params = dict(window, dataset="meters", site_id="a", limit="1")
        assert client.get(path, params=params).status_code in (401, 403)
        for extra in (
            {"dataset": "accounts"},
            {"run_id": " "},
            {"run_id": "r", "dataset": "health"},
            {"dataset": "health"},
            {"include_payload": "true"},
            {"limit": "101"},
            {"after_id": "-1"},
            {"since": (now - timedelta(days=91)).isoformat()},
        ):
            assert client.get(path, params={**params, **extra}, headers=headers).status_code == 422
        assert (
            client.get(
                path, params=[*params.items(), ("site_id", "b")], headers=headers
            ).status_code
            == 422
        )

        assert client.get(
            path, params={**window, "dataset": "meters", "run_id": "r"}, headers=headers
        ).status_code == 422

        def meter(n: int, site: str = "a", key: str = "runs") -> UsageMeterEvent:
            return UsageMeterEvent(
                site_id=site,
                run_id="r",
                event_kind="run",
                meter_key=key,
                dedupe_key=str(n),
                quantity=n,
                payload_json={"secret": "private"},
                created_at=now,
            )

        with get_session(db) as session:
            session.add_all([Site(site_id=x, name="private") for x in ("a", "b")])
            session.flush()
            session.add(_run_record("r", "a", status="failed", now=now))
            session.flush()
            session.add_all([meter(1), meter(2), meter(3, "b"), meter(4, key="cost_cny")])
            for kind in (
                "plugin.failed",
                "addon.editor_assist.outcome.observed",
                "validation.technical_monitoring_only",
            ):
                session.add(
                    PluginObservabilityEvent(
                        site_id="a",
                        dedupe_key=kind,
                        event_kind=kind,
                        correlation_id="r",
                        plugin_slug="tool",
                        error_code="private text",
                        received_at=now,
                    )
                )
            session.add(
                HealthSnapshot(provider_id="p", status="ok", reason="private", measured_at=now)
            )
            session.add(
                ProviderCallRecord(
                    run_id="r",
                    provider_id="p",
                    model_id="model",
                    instance_id="i",
                    region="region",
                    latency_ms=111,
                    created_at=now,
                )
            )
            session.add(
                MediaDerivativeJobMetric(
                    site_id="a",
                    run_id="r",
                    status="failed",
                    target_format="png",
                    artifact_id="private",
                    created_at=now,
                )
            )
            session.add(
                SiteKnowledgeIndexJobMetric(
                    site_id="a",
                    run_id="r",
                    status="failed",
                    sync_mode="full",
                    embedding_provider="p",
                    embedding_model="m",
                    vector_backend="v",
                    created_at=now,
                )
            )
            session.add(
                SiteKnowledgeSearchMetric(
                    site_id="a",
                    run_id="r",
                    status="failed",
                    intent="private",
                    embedding_provider="p",
                    embedding_model="m",
                    vector_backend="v",
                    created_at=now,
                )
            )
            session.commit()

        def read(**filters: str) -> dict[str, Any]:
            response = client.get(path, params={**window, **filters}, headers=headers)
            assert response.status_code == 200 and "private" not in response.text
            return response.json()["data"]

        for dataset in (
            "provider-calls",
            "plugins",
            "media",
            "knowledge-index",
            "knowledge-search",
            "health",
        ):
            page = read(dataset=dataset)
            (row,) = page["items"]
            assert not page["has_more"] and page["next_after_id"] is None
            if dataset != "health":
                assert row["site_id"] == "a" and row["run_id"] == "r"
                assert not read(dataset=dataset, site_id="b")["items"]
                exact = read(dataset=dataset, site_id="a", run_id="r")
                assert exact["run_id"] == "r" and exact["items"] == [row]
                assert not read(dataset=dataset, site_id="a", run_id="other")["items"]
                assert not read(dataset=dataset, site_id="b", run_id="r")["items"]
            if dataset == "knowledge-search":
                assert row["no_hit"] is None
        assert read(dataset="meters", site_id="b")["items"][0]["run_id"] is None
        assert not read(dataset="meters", site_id="b", run_id="r")["items"]
        params["run_id"] = "r"
        first = read(**params)
        assert first["items"][0]["quantity"] == 2 and first["has_more"]
        with get_session(db) as session:
            session.add(meter(5))
            session.commit()
        last = read(**params, after_id=str(first["next_after_id"]))
        assert last["items"][0]["quantity"] == 1 and not last["has_more"]
    finally:
        dispose_engine(db)


def test_resource_read_requires_explicit_boolean_and_is_listed(tmp_path: Path) -> None:
    db, client = _build_admin_client(tmp_path)
    path = "/internal/admin/v1/cli-tokens"
    try:
        for index, value in enumerate((None, 0, 1, "true", "false", [], {})):
            invalid = client.post(
                path,
                json={"resource_read": value},
                headers=build_internal_headers(idempotency_key=f"invalid-resource-{index}"),
            )
            assert invalid.status_code == 422
            assert invalid.json()["error_code"] == "admin.cli_token_request_invalid"

        default = _issue_token(client)
        assert default["resource_read"] is False
        expected = {default["token_id"]: False}
        for enabled in (False, True):
            response = client.post(
                path,
                json={"resource_read": enabled},
                headers=build_internal_headers(idempotency_key=f"resource-issue-{enabled}"),
            )
            assert response.status_code == 201
            issued = response.json()["data"]
            assert issued["scope"] == ADMIN_API_TOKEN_SCOPE_READ_ONLY
            assert issued["resource_read"] is enabled
            expected[issued["token_id"]] = enabled
        listed = client.get(path, headers=build_internal_headers()).json()["data"]["tokens"]
        assert {row["token_id"]: row["resource_read"] for row in listed} == expected
    finally:
        dispose_engine(db)


def test_resource_read_is_exact_and_shares_token_controls(tmp_path: Path) -> None:
    db, client = _build_admin_client(tmp_path, rate_limit_per_minute=2)
    path = "/internal/admin/v1/cli-resources"
    url = f"{path}?dataset=providers"
    try:
        old = _issue_token(client)
        denied = client.get(url, headers=_cli_headers(old["token"]))
        assert denied.status_code == 403
        assert denied.json()["error_code"] == "auth.admin_cli_token_route_forbidden"
        assert [row.outcome for row in _audit_rows(db, old["token_id"])] == ["forbidden"]
        issued = client.post(
            "/internal/admin/v1/cli-tokens",
            json={"resource_read": True},
            headers=build_internal_headers(idempotency_key="resource-grant"),
        ).json()["data"]
        headers = _cli_headers(issued["token"])
        direct = client.get("/internal/admin/v1/provider-connections", headers=headers)
        assert direct.status_code == 403
        assert client.post(url, headers=headers).status_code == 405
        assert client.get(url, headers=headers).status_code == 200
        assert client.get("/internal/service/audit-events", headers=headers).status_code == 200
        assert client.get(url, headers=headers).status_code == 429
        revoke = client.post(
            f"/internal/admin/v1/cli-tokens/{issued['token_id']}/revoke",
            json={},
            headers=build_internal_headers(idempotency_key="resource-revoke"),
        )
        assert revoke.status_code == 200
        assert client.get(url, headers=headers).status_code == 401
        rows = _audit_rows(db, issued["token_id"])
        assert sorted(row.outcome for row in rows if row.path == path) == [
            "rate_limited",
            "revoked",
            "success",
        ]
    finally:
        dispose_engine(db)
