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
        "/internal/service/admin/cli-tokens",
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
            "/internal/service/admin/cli-tokens", headers=build_internal_headers()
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
            "/internal/service/admin/cli-tokens",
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
            "/admin/overview",
            "/admin/runtime-telemetry",
            "/admin/runtime-telemetry/runs",
            "/admin/agent-feedback",
            "/audit-events",
            "/audit-events/summary",
        ):
            response = client.get(f"/internal/service{path}", headers=headers)
            assert response.status_code == 200, (path, response.text)

        for path in (
            "/admin/accounts",
            "/admin/accounts/acc_1/credit-ledger",
            "/admin/accounts/acc_1/payment-orders",
            "/admin/support-requests/req_1/attachments/attachment_1",
            "/admin/provider-connections",
            "/admin/agent-workflow-metadata",
            "/admin/editor-assist-quality",
            "/advisor/ops-summary",
            "/advisor/ops-summary-preview",
        ):
            response = client.get(f"/internal/service{path}", headers=headers)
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
    path = "/internal/service/admin/agent-feedback"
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

        @matrix_app.post("/internal/service/admin/matrix")
        async def matrix_post(request: Request) -> Any:
            auth = await authorize_internal_request(request, require_idempotency=True)
            if auth is not None:
                return auth
            return {"status": "written"}

        @matrix_app.put("/internal/service/admin/matrix")
        async def matrix_put(request: Request) -> Any:
            auth = await authorize_internal_request(request, require_idempotency=True)
            if auth is not None:
                return auth
            return {"status": "written"}

        @matrix_app.patch("/internal/service/admin/matrix")
        async def matrix_patch(request: Request) -> Any:
            auth = await authorize_internal_request(request, require_idempotency=True)
            if auth is not None:
                return auth
            return {"status": "written"}

        @matrix_app.delete("/internal/service/admin/matrix")
        async def matrix_delete(request: Request) -> Any:
            auth = await authorize_internal_request(request, require_idempotency=True)
            if auth is not None:
                return auth
            return {"status": "written"}

        matrix_client = TestClient(matrix_app)
        for method in ("post", "put", "patch", "delete"):
            response = getattr(matrix_client, method)(
                "/internal/service/admin/matrix",
                headers={**_cli_headers(token), "Idempotency-Key": f"matrix-{method}"},
            )
            assert response.status_code == 403, (method, response.text)
            assert response.json()["error_code"] == "auth.admin_cli_token_read_only"

        # 真实写端点同样被拒绝（在业务逻辑执行前）。
        real_write = client.post(
            "/internal/service/admin/accounts/acc_matrix/suspend",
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
            "/internal/service/admin/accounts/creation-operations/op_1"
            "?primary_email=operator%40example.com",
            "/internal/service/admin/plans/plan_1/parameter-operations/op_1?source_revision=rev_1",
            "/internal/service/admin/sites/site_1/operations/op_1?action=activate",
            "/internal/service/admin/credit-packs/operations/op_1?expected_revision=rev_1",
            "/internal/service/admin/accounts/acc_1/credit-ledger/adjustments/op_1",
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
            f"/internal/service/admin/cli-tokens/{issued['token_id']}/revoke",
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
            "/internal/service/admin/cli-tokens",
            json={"label": "escalation"},
            headers={**_cli_headers(token), "Idempotency-Key": "cli-escalation-issue"},
        )
        assert issue_attempt.status_code == 403
        assert issue_attempt.json()["error_code"] == "auth.admin_cli_token_read_only"

        revoke_attempt = client.post(
            f"/internal/service/admin/cli-tokens/{issued['token_id']}/revoke",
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
            "/internal/service/admin/cli-tokens",
            json={"label": "no-session"},
            headers=build_internal_headers(idempotency_key="cli-no-session-001"),
        )
        assert without_cookie.status_code == 403
        assert without_cookie.json()["error_code"] == "admin.cli_token_session_required"
    finally:
        dispose_engine(database_url)
