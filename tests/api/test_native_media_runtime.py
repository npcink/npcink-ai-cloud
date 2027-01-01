from datetime import UTC, datetime, timedelta
from io import BytesIO

import httpx
import pytest

from app.core.db import get_session
from app.core.models import (
    MediaArtifact,
    ProviderBudgetClaim,
    ProviderCallRecord,
    ProviderConnection,
    RunRecord,
    ServiceSetting,
    SiteKnowledgeChunk,
)
from app.core.secrets import encrypt_provider_connection_secret
from app.domain.media_artifacts.store import LocalVolumeArtifactStore
from app.domain.site_knowledge.article_embedding import source_binding
from app.domain.site_knowledge.media_projection import _backend as real_media_backend
from app.domain.site_knowledge.native_media import SURFACE
from tests.api.test_site_knowledge_runtime import (
    _build_client,
    _execute,
    _search_payload,
    _sync_payload,
)
from tests.domain.test_native_media import DIGEST, INDEX, JPEG, SITE, seed_media


@pytest.fixture
def media(tmp_path, monkeypatch):
    root = tmp_path / "artifacts"
    url, settings, _, client = _build_client(
        tmp_path, settings_overrides={"artifact_store_root": str(root)}
    )
    sent, options = seed_media(url, settings, monkeypatch)
    monkeypatch.setattr("app.domain.site_knowledge.native_zilliz.activated", lambda db: True)
    stored = LocalVolumeArtifactStore(root).put(BytesIO(JPEG), max_bytes=1024 * 1024)
    with get_session(url) as db:
        db.add(
            MediaArtifact(
                artifact_id="art_" + "1" * 32,
                run_id="upload",
                site_id=SITE,
                media_kind="image",
                operation="image.upload.v1",
                content_type="image/jpeg",
                byte_size=stored.byte_size,
                storage_key=stored.storage_key,
                status="available",
                format="jpeg",
                width=128,
                height=128,
                checksum=stored.checksum,
                expires_at=datetime.now(UTC) + timedelta(minutes=30),
            )
        )
        db.commit()
    return client, url, sent, options


def body(action):
    b = _search_payload("snow") if action == "search" else _sync_payload()
    d = dict(
        media_surface=SURFACE,
        action=action,
        write_posture="suggestion_only",
        direct_wordpress_write=False,
    )
    if action == "search":
        d.update(query="snow")
    elif action == "withdraw":
        d.update(items={"7": DIGEST}, generation="g1")
    else:
        d.update(attachment_id=7, sha256=DIGEST)
    if action == "index":
        d.update(source_artifact_id="art_" + "1" * 32)
    b.update(
        input=d,
        execution_pattern="inline",
        data_classification="internal",
        retry_max=0,
        policy={"allow_fallback": False},
    )
    return b


@pytest.mark.parametrize(
    "fault, expected",
    [
        (401, "provider.auth_invalid"),
        (429, "provider.rate_limited"),
        (503, "provider.upstream_unavailable"),
        (httpx.ReadTimeout, "provider.timeout"),
        (httpx.ConnectError, "provider.network_error"),
        (httpx.DecodingError, "provider.output_contract_invalid"),
        (200, "provider.output_contract_invalid"),  # Invalid JSON, not a transport failure.
    ],
)
def test_signed_media_failure_is_redacted_and_not_replayed(media, fault, expected):
    client, url, sent, options = media
    assert _execute(client, body("index"), idempotency_key="index")["json"]["status"] == "ok"

    def fail():
        if isinstance(fault, int):
            return httpx.Response(fault, text="upstream-private-detail")
        raise fault("upstream-private-detail")

    options["response"] = fail
    first = _execute(client, body("search"), idempotency_key="search")["json"]
    assert first["error_code"] == expected
    rid = first["data"]["run_id"]
    replay = _execute(client, body("search"), idempotency_key="search", nonce="again")["json"]
    assert replay["data"]["run_id"] == rid and replay["error_code"] == expected
    assert len(sent) == 2  # One image and one query.
    with get_session(url) as db:
        run = db.get(RunRecord, rid)
        call = db.query(ProviderCallRecord).filter_by(run_id=rid).one()
        assert run.status == "failed" and run.error_code == call.error_code == expected
        assert "upstream-private-detail" not in str((first, replay, run.error_message))
        assert not call.retry_count and not call.fallback_used and not call.tokens_in
        claims = db.query(ProviderBudgetClaim).filter_by(run_id=rid).all()
        assert len(claims) == 2
        assert all(c.status == "reconciled" and c.actual_cost is None for c in claims)


def test_signed_search(media):
    client, url, sent, _ = media
    for action in ("index", "search", "withdraw"):
        resp = _execute(client, body(action), idempotency_key=action)
        assert resp["status_code"] == 200, resp
        data = resp["json"]["data"]
        assert data["status"] == "succeeded", data
        with get_session(url) as s:
            run = s.get(RunRecord, data["run_id"])
            assert not run.input_json and not run.execution_input_ciphertext
            assert run.data_classification == "internal"
            assert data["result"] == run.result_json
            assert run.result_json == dict(
                media_surface=SURFACE,
                site_id=SITE,
                action=action,
                direct_wordpress_write=False,
                write_posture="suggestion_only",
                results=[] if action == "withdraw" else [{"attachment_id": 7, "sha256": DIGEST}],
            )
        replay = _execute(client, body(action), idempotency_key=action, nonce="re-" + action)
        assert replay["json"]["data"]["run_id"] == data["run_id"]
    assert len(sent) == 2
    assert (
        _execute(client, body("search"), idempotency_key="search", nonce="stale")["status_code"]
        == 403
    )
    with get_session(url) as s:
        assert not s.query(SiteKnowledgeChunk).count()
        assert s.query(ProviderBudgetClaim).filter_by(status="reconciled").count() == 4
        attributed = s.query(ProviderBudgetClaim).filter_by(index_site_id=SITE).one()
        assert attributed.index_bucket == "initial" and attributed.period_kind == "day"


@pytest.mark.parametrize(
    "bad",
    [
        "extra",
        "scope",
        "generation",
        "posture",
        "id",
        "retry",
        "fallback",
        "classification",
        "queued",
        "storage",
        "foreign",
        "expired",
        "hash",
        "wrong_site",
        "tampered",
        "usage",
    ],
)
def test_rejected(media, bad):
    client, url, sent, options = media
    b = body("index")
    d = b["input"]
    if bad == "extra":
        d["url"] = "https://example.test/x.jpg"
    if bad == "scope":
        d["media_surface"] = "wordpress_native_articles_v1"
    if bad == "posture":
        d.pop("direct_wordpress_write")
    if bad == "id":
        d["attachment_id"] = True
    if bad == "retry":
        b.pop("retry_max")
    if bad == "fallback":
        b["policy"]["allow_fallback"] = True
    if bad == "classification":
        b["data_classification"] = "public_site_content"
    if bad == "queued":
        b["execution_pattern"] = "whole_run_offload"
    if bad == "storage":
        b["storage_mode"] = "full_store_with_ttl"
    if bad == "hash":
        d["sha256"] = "a" * 64
    if bad == "usage":
        options["usage"] = {"total_tokens": 1}
    with get_session(url) as s:
        if bad == "generation":
            s.get(ServiceSetting, INDEX).enabled = False
        art = s.get(MediaArtifact, "art_" + "1" * 32)
        if bad == "expired":
            art.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        if bad == "foreign":
            art.site_id = "site_beta"
        if bad == "tampered":
            art.checksum = "sha256:" + "1" * 64
        s.commit()
    kwargs = {"site_id": "site_beta", "key_id": "key_beta"} if bad == "wrong_site" else {}
    resp = _execute(client, b, **kwargs)
    if bad in ("foreign", "expired", "tampered", "usage"):
        assert resp["json"]["data"]["status"] == "failed", resp
    else:
        assert resp["status_code"] in (400, 403), resp
    assert len(sent) == int(bad == "usage")
    with get_session(url) as s:
        assert not s.query(SiteKnowledgeChunk).count()


def test_empty_and_changed_grant(media):
    client, url, sent, _ = media
    result = _execute(client, body("search"))["json"]["data"]
    assert result["status"] == "succeeded" and result["result"]["results"] == []
    with get_session(url) as session:
        row = session.get(ServiceSetting, INDEX)
        row.config_json = dict(row.config_json, generation="new")
        session.commit()
    assert _execute(client, body("search"), nonce="changed")["status_code"] == 409
    assert len(sent) == 1


def test_missing_signature(media):
    client, _, sent, _ = media
    assert client.post("/v1/runtime/execute", json=body("index")).status_code in (401, 403)
    assert not sent


def test_withdraw_generation_and_batch(media):
    client, url, sent, _ = media
    assert _execute(client, body("index"))["json"]["data"]["status"] == "succeeded"
    b = body("withdraw")
    b["input"]["generation"] = "old"
    assert _execute(client, b, idempotency_key="old")["json"]["data"]["status"] == "failed"
    with get_session(url) as db:
        assert db.query(SiteKnowledgeChunk).count() == 1
        row = db.get(ServiceSetting, INDEX)
        row.config_json = dict(row.config_json, items={"7": DIGEST, "8": DIGEST, "9": DIGEST})
        db.commit()
    b = body("withdraw")
    b["input"]["items"]["08"] = DIGEST
    assert _execute(client, b, idempotency_key="bad")["status_code"] == 400
    b["input"]["items"] = {"7": DIGEST, "8": DIGEST}
    assert _execute(client, b, idempotency_key="batch")["json"]["data"]["status"] == "succeeded"
    with get_session(url) as db:
        assert not db.query(SiteKnowledgeChunk).count()
        assert db.get(ServiceSetting, INDEX).config_json["items"] == {"9": DIGEST}
    assert len(sent) == 1


@pytest.mark.parametrize("withdraw_first", [True, False])
def test_withdraw_serializes_with_terminal_publication(media, monkeypatch, withdraw_first):
    from sqlalchemy.exc import OperationalError

    from app.domain.site_knowledge import native_media
    from tests.domain.test_site_knowledge_vector_profile import _settings

    client, url, _, _ = media
    settings = _settings(url).model_copy(update={"site_knowledge_vector_backend": "postgres_json"})
    original = native_media.media_result
    checked = []

    def withdraw():
        native_media.withdraw_media(settings, SITE, {"7": DIGEST}, "g1")

    if withdraw_first:
        dispatch = native_media.dispatch_media

        def revoke_before_lock(*args):
            ids = dispatch(*args)
            assert ids == [7]
            withdraw()
            return ids

        monkeypatch.setattr(native_media, "dispatch_media", revoke_before_lock)
    else:
        begin = native_media.begin_sqlite_write

        def no_wait(session):
            session.connection().exec_driver_sql("PRAGMA busy_timeout=0")
            begin(session)

        def revoke_after_check(*args):
            result = original(*args)
            with monkeypatch.context() as patch:
                patch.setattr(native_media, "begin_sqlite_write", no_wait)
                with pytest.raises(OperationalError, match="database is locked"):
                    withdraw()
            checked.append(True)
            return result

        monkeypatch.setattr(native_media, "media_result", revoke_after_check)
    data = _execute(client, body("index"))["json"]["data"]
    if not withdraw_first:
        assert checked
        withdraw()  # lock released only after terminal commit
    with get_session(url) as s:
        run = s.get(RunRecord, data["run_id"])
        assert not s.query(SiteKnowledgeChunk).count()
        if withdraw_first:
            assert run.status == "failed" and not run.result_json and not data.get("result")
        else:
            assert run.status == "succeeded" and run.result_json == data["result"]


def test_manual_index_only_uses_remaining_month_when_requested(media, monkeypatch):
    from decimal import Decimal

    from app.domain.site_knowledge import index_budget

    client, url, sent, _ = media
    # One nanoyuan below the visual reservation; a text-only reservation would fit.
    monkeypatch.setattr(index_budget, "INITIAL", Decimal("0.058982399"))
    request = body("index")
    attempt = _execute(client, request, idempotency_key="initial")
    assert attempt["json"]["data"]["status"] == "failed"
    assert not sent
    with get_session(url) as db:
        assert not db.query(ProviderBudgetClaim).count()
    request["input"]["operation_source"] = "admin_continue"
    attempt = _execute(client, request, idempotency_key="continue", nonce="manual")
    assert attempt["json"]["data"]["status"] == "succeeded", attempt
    assert len(sent) == 1
    with get_session(url) as db:
        charged = db.query(ProviderBudgetClaim).filter_by(index_site_id=SITE).one()
        assert charged.index_bucket == "monthly" and charged.actual_cost > 0


@pytest.mark.parametrize(
    "case",
    [
        "initial",
        "incremental",
        "attempt",
        "call",
        "claim",
        "manual",
        "cancel",
        "unknown",
        "changed",
        "other_image",
        "legacy_changed",
        "legacy",
        "different_scope",
        "other_epoch",
        "mismatched_epoch",
        "race",
        "limit",
        "stop",
    ],
)
def test_budget_refusal_is_not_a_dispatch_or_permission_to_replay(media, monkeypatch, case):
    from decimal import Decimal

    from app.core.models import ProviderCallRecord
    from app.domain.site_knowledge import index_budget
    from app.domain.site_knowledge.media_host import prior_digest, reconcile

    client, url, sent, _ = media
    scope = "b" * 64
    with get_session(url) as db:
        grant = db.get(ServiceSetting, INDEX)
        grant.config_json = dict(grant.config_json, host_sync_v1=scope)
        if case == "incremental":
            grant.config_json = dict(grant.config_json, incremental_items=["7"])
            monkeypatch.setattr(index_budget, "MONTHLY", Decimal("0"))
        db.commit()
    monkeypatch.setattr(index_budget, "INITIAL", Decimal("0"))
    key = "pixels_index_auto_g1_7"
    receipt = _execute(client, body("index"), idempotency_key=key)["json"]["data"]
    assert receipt["status"] == "failed" and not sent
    with get_session(url) as db:
        run = db.get(RunRecord, receipt["run_id"])
        assert run.error_code == "site_knowledge.index_budget_exhausted"
        assert (
            not db.query(ProviderBudgetClaim).count() and not db.query(ProviderCallRecord).count()
        )
        assert not db.get(ServiceSetting, INDEX).metadata_json.get("image_attempts_v1")
    pins = {"7": DIGEST}
    assert (
        reconcile(
            client.app.state.services.settings,
            dict(
                site=SITE, scope=scope, generation="g1", items=pins, prior_digest=prior_digest(pins)
            ),
        )["blocked"]
        == 1
    )
    assert not sent

    settings = client.app.state.services.settings
    snap = dict(
        site=SITE, scope=scope, generation="g1", items=pins, prior_digest=prior_digest(pins)
    )
    monkeypatch.setattr(index_budget, "INITIAL", Decimal("3"))
    if case == "incremental":
        assert reconcile(settings, snap)["blocked"] == 1
        monkeypatch.setattr(index_budget, "MONTHLY", Decimal("0.30"))
    if case == "stop":
        monkeypatch.setattr(settings, "commercial_emergency_stop", True)
    with get_session(url) as db:
        run = db.get(RunRecord, receipt["run_id"])
        grant = db.get(ServiceSetting, INDEX)
        if case == "attempt":
            from app.domain.site_knowledge.native_media import image_attempt_key

            token = image_attempt_key(grant.config_json, "7")
            grant.metadata_json = dict(grant.metadata_json, image_attempts_v1=[token])
        elif case == "claim":
            db.add(
                ProviderBudgetClaim(
                    claim_id="held",
                    dispatch_key="held",
                    scope_key="held",
                    run_id=run.run_id,
                    provider_id="siliconflow",
                    account_class="shared",
                    period_kind="day",
                    unit="CNY",
                )
            )
        elif case == "call":
            db.add(
                ProviderCallRecord(
                    run_id=run.run_id,
                    provider_id="siliconflow",
                    model_id="vl",
                    instance_id="mock",
                    region="test",
                    latency_ms=1,
                )
            )
        elif case == "manual":
            run.policy_json = dict(run.policy_json, knowledge_index_intent="manual")
        elif case == "unknown":
            run.error_code = "provider.timeout"
        elif case == "changed":
            grant.config_json = dict(grant.config_json, revision="new")
        elif case in ("other_epoch", "mismatched_epoch"):
            if case == "mismatched_epoch":
                # A key collision cannot transplant the old refusal to a new image epoch.
                run.idempotency_key = "pixels_index_auto_" + "b" * 32 + "_7"
            grant.config_json = dict(grant.config_json, host_epochs={"7": "b" * 32})
        elif case == "different_scope":
            snap["scope"] = "c" * 64
            grant.config_json = dict(grant.config_json, host_sync_v1=snap["scope"])
        elif case in ("legacy_changed", "legacy"):
            from app.domain.site_knowledge.native_media import RECOVERY_PROOF

            run.policy_json = {k: v for k, v in run.policy_json.items() if k != RECOVERY_PROOF}
        elif case == "cancel":
            run.cancel_requested_at = datetime.now(UTC)
        db.commit()
    if case in ("other_image", "legacy_changed"):
        out = reconcile(settings, dict(snap, items={**pins, "8": "c" * 64}))
        assert ("7" in out["missing"]) == (case == "other_image")
        assert "8" in out["missing"] and not sent
        if case == "other_image":
            op = out["missing"]["7"]
            resumed = _execute(
                client, body("index"), idempotency_key="pixels_index_" + op, nonce="fresh"
            )
            assert resumed["json"]["data"]["status"] == "succeeded" and len(sent) == 1
        return
    recovered = reconcile(settings, snap)
    if case == "other_epoch":
        # A separately authorized epoch has its own first operation, not a recovery.
        assert recovered["missing"] == {"7": "auto_" + "b" * 32 + "_7"} and not sent
        return
    if case not in ("initial", "incremental", "race", "limit", "legacy"):
        assert recovered["blocked"] == 1 and not recovered["missing"] and not sent
        return
    assert recovered["blocked"] == 0
    op = recovered["missing"]["7"]
    assert op != "auto_g1_7" and reconcile(settings, snap) == recovered and not sent
    replay = _execute(client, body("index"), idempotency_key=key, nonce="replay")
    assert replay["json"]["data"]["run_id"] == receipt["run_id"] and not sent
    for n in range({"race": 1, "limit": 3}.get(case, 0)):
        monkeypatch.setattr(index_budget, "INITIAL", Decimal("0"))
        denied = _execute(
            client, body("index"), idempotency_key="pixels_index_" + op, nonce=f"race{n}"
        )
        assert denied["json"]["data"]["status"] == "failed" and not sent
        monkeypatch.setattr(index_budget, "INITIAL", Decimal("3"))
        again = reconcile(settings, snap)
        if n == 2:
            assert again["blocked"] == 1 and not again["missing"]
            return
        assert again["missing"]["7"] != op
        op = again["missing"]["7"]
    resumed = _execute(client, body("index"), idempotency_key="pixels_index_" + op, nonce="resume")
    assert resumed["json"]["data"]["status"] == "succeeded"
    assert len(sent) == 1 and not reconcile(settings, snap)["missing"]
    with get_session(url) as db:
        assert db.get(RunRecord, receipt["run_id"]).status == "failed"
        claim = db.query(ProviderBudgetClaim).filter_by(index_site_id=SITE).one()
        assert claim.index_bucket == ("monthly" if case == "incremental" else "initial")


def _customer_media(media, *, search=True, deployment="production", legacy=False):
    from app.core.models import Site
    from app.domain.site_knowledge.native_media import NEW_MEDIA_POLICY, bind_new_media_index

    client, url, sent, _ = media
    client.app.state.services.settings.environment = "production"
    client.app.state.services.settings.site_knowledge_vector_backend = "zilliz_cloud"
    # Existing development pins never grant production access.
    assert _execute(client, body("index"), idempotency_key="dev")["status_code"] == 403
    client.app.state.services.settings.environment = deployment
    with get_session(url) as db:
        old = db.get(ServiceSetting, INDEX)
        policy = {k: old.config_json[k] for k in (
            "probe", "revision", "image_price", "query_price", "account_revision"
        )}
        if not legacy:
            policy["account_revision"] = source_binding(db.get_one(ProviderConnection, "sf"))
        db.delete(old)
        db.delete(db.get(Site, INDEX))
        db.flush()
        db.add(ServiceSetting(
            setting_id=NEW_MEDIA_POLICY, setting_kind=NEW_MEDIA_POLICY, status="ready",
            config_json=dict(policy, deployment=deployment, retrieval="milvus",
                             incremental=True, native_search=search),
        ))
        db.flush()
        bind_new_media_index(db, db.get(Site, SITE), deployment=deployment)
        db.commit()
    assert not sent


def _media_state(client, key):
    from tests.api.test_site_knowledge_runtime import _status_payload

    request = _status_payload()
    request["input"]["media_attachment_ids"] = [7]
    response = _execute(client, request, idempotency_key=key)
    return response["json"]["data"]["result"]["media_delivery"]


@pytest.fixture(params=["production", "development"])
def deployment(request, tmp_path, monkeypatch):
    if request.param == "development":
        from app.domain.site_knowledge import media_projection

        mount = tmp_path / "media_mount"
        mount.write_text("a" * 32)
        monkeypatch.setattr(media_projection, "SECRET", mount)
    return request.param


def test_managed_image_environment_isolation(media, deployment):
    from app.adapters.providers.base import ProviderExecutionError
    from app.domain.site_knowledge import media_projection as mp
    from tests.api.test_site_knowledge_runtime import _status_payload

    _customer_media(media, deployment=deployment)
    client, url, sent, options = media
    settings = client.app.state.services.settings
    coverage = _execute(client, _status_payload(), idempotency_key="coverage")
    result = coverage["json"]["data"]["result"]
    assert result["delivery_state"] == {"article": "unbound", "media": "ready"}
    assert not result["article_delivery"]["enabled"]
    assert not result["article_delivery"]["native_search"]
    assert not sent and not options["flat"].calls
    state = _media_state(client, "bound")
    assert state["environment"] == deployment and state["enabled"]
    request = body("index")
    request["input"]["generation"] = state["generation"]
    for operation in (mp.initialize_empty, mp.rebuild):
        with pytest.raises(ProviderExecutionError):
            operation(settings, SITE)
    settings.environment = "development" if deployment == "production" else "production"
    for action in (request, body("withdraw"), body("search")):
        key = action["input"]["action"]
        assert _execute(client, action, idempotency_key=key)["status_code"] == 403
    with get_session(url) as db:
        assert not db.query(ProviderBudgetClaim).count()
        assert not db.query(SiteKnowledgeChunk).count()
        assert not db.get(ServiceSetting, INDEX).metadata_json
    assert not sent and not options["flat"].rows


@pytest.mark.parametrize("fault", ["missing_mount", "mixed_host", "foreign_policy"])
def test_development_managed_media_fails_closed(media, tmp_path, monkeypatch, fault):
    from app.domain.site_knowledge import media_projection as mp
    from app.domain.site_knowledge.native_media import NEW_MEDIA_POLICY

    _customer_media(media, deployment="development")
    client, url, sent, options = media
    monkeypatch.setattr(mp, "SECRET", tmp_path / "not-mounted")
    monkeypatch.setattr(mp, "_backend", real_media_backend)
    with get_session(url) as db:
        row = db.get(ServiceSetting, INDEX)
        generation = row.config_json["generation"]
        if fault == "mixed_host":
            row.config_json = dict(row.config_json, host_sync_v1="a" * 64)
        if fault == "foreign_policy":
            policy = db.get(ServiceSetting, NEW_MEDIA_POLICY)
            policy.config_json = dict(policy.config_json, deployment="production")
        db.commit()
    if fault == "missing_mount":
        state = _media_state(client, "paused")
        assert not state["enabled"] and state["generation"] == generation
    request = body("index")
    request["input"]["generation"] = generation
    result = _execute(client, request, idempotency_key=fault)
    if fault == "missing_mount":
        assert result["json"]["data"]["status"] == "failed"
    else:
        assert result["status_code"] == 403
    with get_session(url) as db:
        assert not db.query(ProviderBudgetClaim).count()
        assert not db.query(SiteKnowledgeChunk).count()
        assert db.get(ServiceSetting, INDEX).config_json["items"] == {}
    assert not sent and not options["flat"].rows


def test_rotation_during_media_dispatch_charges_once_without_publication(media, deployment):
    from app.domain.site_knowledge.vector_profile_contract import VL_MODEL

    _customer_media(media, deployment=deployment)
    client, url, sent, options = media
    settings = client.app.state.services.settings

    def rotate():
        with get_session(url) as db:
            db.get_one(ProviderConnection, "sf").secret_ciphertext = (
                encrypt_provider_connection_secret("replacement-fixture", settings=settings)
            )
            db.commit()
        return httpx.Response(200, json={
            "model": VL_MODEL,
            "usage": {"prompt_tokens": 18, "image_tokens": 100, "total_tokens": 118,
                      "completion_tokens": 0},
            "data": [{"index": 0, "embedding": [1] * 4096}],
        })

    options["response"] = rotate
    request = body("index")
    request["input"]["generation"] = _media_state(client, "initial")["generation"]
    run = _execute(client, request, idempotency_key="rotate")["json"]["data"]
    assert run["status"] == "failed" and len(sent) == 1 and not options["flat"].rows
    with get_session(url) as db:
        assert not db.query(SiteKnowledgeChunk).count()
        assert db.query(ProviderCallRecord).filter_by(run_id=run["run_id"]).count() == 1
        claims = db.query(ProviderBudgetClaim).filter_by(run_id=run["run_id"]).all()
        assert len(claims) == 2 and all(c.actual_cost == 0.0001926 for c in claims)
        assert "dispatch_revision" not in db.get_one(ServiceSetting, INDEX).config_json


def test_customer_media_lifecycle(media, deployment):
    from app.domain.site_knowledge.native_media import NEW_MEDIA_POLICY

    _customer_media(media, deployment=deployment)
    client, url, sent, options = media
    flat = options["flat"]
    state = _media_state(client, "empty")
    assert state["enabled"]
    assert state["items"] == [dict(attachment_id=7, sha256=None, indexed=False)]
    request = body("index")
    assert _execute(client, request, idempotency_key="no-generation")["status_code"] == 403
    request["input"]["generation"] = state["generation"]
    bad = dict(request, input=dict(request["input"], sha256="a" * 64))
    failed = _execute(client, bad, idempotency_key="tamper")
    assert failed["json"]["data"]["status"] == "failed" and not sent
    assert _media_state(client, "not-pinned") == state
    result = _execute(client, request, idempotency_key="customer-add")
    assert result["json"]["data"]["status"] == "succeeded", result
    assert flat.rows[7]["content_hash"] == DIGEST
    current = _media_state(client, "current")
    assert current["generation"] != state["generation"]
    assert current["items"] == [dict(attachment_id=7, sha256=DIGEST, indexed=True)]
    assert _execute(client, request, idempotency_key="stale")["status_code"] == 403
    request["input"]["generation"] = current["generation"]
    same = _execute(client, request, idempotency_key="unchanged")
    assert same["json"]["data"]["status"] == "succeeded" and len(sent) == 1
    with get_session(url) as db:
        conn = db.get_one(ProviderConnection, "sf")
        conn.secret_ciphertext = encrypt_provider_connection_secret(
            "replacement-fixture", settings=client.app.state.services.settings,
        )
        db.commit()
    assert _media_state(client, "rotated") == current
    options["expected_credential"] = "replacement-fixture"
    query = body("search")
    description = "找一张雪后松林里有小木屋的照片"
    query["input"]["query"] = description
    search = _execute(client, query, idempotency_key="find")
    assert search["json"]["data"]["result"]["results"] == [dict(attachment_id=7, sha256=DIGEST)]
    replay = _execute(client, query, idempotency_key="find", nonce="replay-find")
    assert replay["json"]["data"]["run_id"] == search["json"]["data"]["run_id"]
    assert sent[1:] == [description]
    assert len(flat.calls) == 1
    with get_session(url) as db:
        db.get(ServiceSetting, NEW_MEDIA_POLICY).enabled = False
        db.commit()
    assert not _media_state(client, "paused")["enabled"]
    assert _execute(client, body("search"), idempotency_key="revoked")["status_code"] == 403
    withdraw = body("withdraw")
    withdraw["input"]["generation"] = current["generation"]
    removed = _execute(client, withdraw, idempotency_key="remove")
    assert removed["json"]["data"]["status"] == "succeeded"
    assert not flat.rows
    assert not _media_state(client, "gone")["items"][0]["indexed"]
    assert len(sent) == 2
    with get_session(url) as db:
        assert not db.query(SiteKnowledgeChunk).count()
        claims = db.query(ProviderBudgetClaim).filter_by(index_site_id=SITE).all()
        assert claims and all(claim.index_bucket == "monthly" for claim in claims)


def test_customer_media_replacement_and_stale_withdrawal(media, deployment):
    from hashlib import sha256

    from PIL import Image

    _customer_media(media, search=False, deployment=deployment)
    client, url, sent, _ = media
    change = body("index")
    change["input"]["generation"] = _media_state(client, "first")["generation"]
    assert _execute(client, change, idempotency_key="add")["json"]["data"]["status"] == "succeeded"
    before = _media_state(client, "before")
    assert not before["native_search"]
    assert _execute(client, body("search"), idempotency_key="denied")["status_code"] == 403
    stream = BytesIO()
    Image.new("RGB", (128, 128), "blue").save(stream, "JPEG")
    digest = sha256(stream.getvalue()).hexdigest()
    stream.seek(0)
    root = client.app.state.services.settings.artifact_store_root
    stored = LocalVolumeArtifactStore(root).put(stream, max_bytes=1024 * 1024)
    artifact = "art_" + "2" * 32
    with get_session(url) as db:
        db.add(MediaArtifact(
            artifact_id=artifact, run_id="replace", site_id=SITE, media_kind="image",
            operation="image.upload.v1", content_type="image/jpeg", byte_size=stored.byte_size,
            storage_key=stored.storage_key, status="available", format="jpeg", width=128,
            height=128, checksum=stored.checksum, expires_at=datetime.now(UTC) + timedelta(hours=1),
        ))
        db.commit()
    change["input"].update(generation=before["generation"], sha256=digest,
                           source_artifact_id=artifact)
    new = _execute(client, change, idempotency_key="replace")
    assert new["json"]["data"]["status"] == "succeeded", new
    old = body("withdraw")
    old["input"]["generation"] = before["generation"]
    stale = _execute(client, old, idempotency_key="obsolete")
    assert stale["json"]["data"]["status"] == "failed"
    after = _media_state(client, "after")
    assert after["items"] == [dict(attachment_id=7, sha256=digest, indexed=True)]
    assert len(sent) == 2


def test_customer_media_uncertain_attempt_does_not_repeat(media, deployment):
    _customer_media(media, deployment=deployment)
    client, _, sent, options = media
    options["usage"] = {"total_tokens": 1}
    change = body("index")
    change["input"]["generation"] = _media_state(client, "first")["generation"]
    assert _execute(client, change, idempotency_key="lost")["json"]["data"]["status"] == "failed"
    current = _media_state(client, "after")
    assert current["items"] == [dict(attachment_id=7, sha256=DIGEST, indexed=False)]
    options.clear()
    change["input"]["generation"] = current["generation"]
    second = _execute(client, change, idempotency_key="retry")
    assert second["json"]["data"]["status"] == "failed" and len(sent) == 1


def test_customer_empty_and_orphan_media_never_charge(media, deployment):
    from app.core.models import SiteKnowledgeDocument
    from tests.api.test_site_knowledge_runtime import _status_payload

    _customer_media(media, deployment=deployment)
    client, url, sent, _ = media

    def empty(key):
        with get_session(url) as db:
            count = db.query(ProviderBudgetClaim).count()
        calls = len(sent)
        response = _execute(client, body("search"), idempotency_key=key)
        assert response["json"]["data"]["result"]["results"] == []
        assert len(sent) == calls
        with get_session(url) as db:
            assert db.query(ProviderBudgetClaim).count() == count

    empty("new-empty")
    request = body("index")
    request["input"]["generation"] = _media_state(client, "before-add")["generation"]
    added = _execute(client, request, idempotency_key="add-img")
    assert added["json"]["data"]["status"] == "succeeded"
    with get_session(url) as db:
        assert db.query(SiteKnowledgeDocument).filter_by(source_id=7).delete() == 1
        db.commit()
    page = _status_payload()
    page["input"]["media_source_page"] = dict(after_source_id=0, limit=100)
    response = _execute(client, page, idempotency_key="orphan-page")
    grant = response["json"]["data"]["result"]["media_delivery"]
    assert grant["items"] == [dict(attachment_id=7, sha256=DIGEST, indexed=False)]
    assert grant["next_after_source_id"] == 0 and not grant["has_more"]
    empty("orphan-only")
    remove = body("withdraw")
    remove["input"]["generation"] = grant["generation"]
    removed = _execute(client, remove, idempotency_key="remove-orphan")
    assert removed["json"]["data"]["status"] == "succeeded"
    with get_session(url) as db:
        assert not db.query(SiteKnowledgeChunk).count()
    empty("all-removed")


def test_customer_status_lost_budget_blocks_new_image_without_losing_generation(media, deployment):
    _customer_media(media, deployment=deployment)
    client, url, sent, _ = media
    initial = _media_state(client, "budget-before")
    assert initial["enabled"]
    with get_session(url) as db:
        db.get(ServiceSetting, "provider_account_spend_budget").enabled = False
        db.commit()
    blocked = _media_state(client, "budget-paused")
    assert not blocked["enabled"] and not blocked["native_search"]
    assert blocked["generation"] == initial["generation"] and blocked["items"] == initial["items"]
    with get_session(url) as db:
        db.get(ServiceSetting, "provider_account_spend_budget").enabled = True
        db.commit()
    assert _media_state(client, "budget-restored") == initial
    assert not sent


def test_customer_projection_repair_does_not_rebill(media, monkeypatch, deployment):
    from app.adapters.providers.base import ProviderExecutionError
    from app.domain.site_knowledge import media_projection as mp

    _customer_media(media, deployment=deployment)
    client, url, sent, options = media
    flat = options["flat"]
    settings = client.app.state.services.settings
    change = body("index")
    change["input"]["generation"] = _media_state(client, "before")["generation"]

    def offline(**kwargs):
        raise OSError("offline")

    with monkeypatch.context() as patch:
        patch.setattr(flat, "upsert", offline)
        result = _execute(client, change, idempotency_key="interrupt")
        assert result["json"]["data"]["status"] == "succeeded"  # SQL receipt only
    assert len(sent) == 1 and not flat.rows
    with get_session(url) as db:
        grant = db.get(ServiceSetting, INDEX)
        token = grant.metadata_json[mp.STATE]
        generation = grant.config_json["generation"]
        claims = db.query(ProviderBudgetClaim).count()
        assert token != "ready" and claims
    search = _execute(client, body("search"), idempotency_key="blocked")
    assert search["json"]["data"]["status"] == "failed" and len(sent) == 1
    repair = dict(generation=generation, token=token, attachment=7)
    for override in (dict(token="f" * 32), dict(generation="stale"), dict(attachment=8)):
        with pytest.raises(ProviderExecutionError):
            mp.repair_attachment(settings, SITE, **dict(repair, **override))
        assert not flat.rows
    mp.repair_attachment(settings, SITE, **repair)
    assert flat.rows[7]["content_hash"] == DIGEST
    with pytest.raises(ProviderExecutionError):
        mp.repair_attachment(settings, SITE, **repair)
    with get_session(url) as db:
        assert db.get(ServiceSetting, INDEX).metadata_json[mp.STATE] == "ready"
        assert len(sent) == 1 and db.query(ProviderBudgetClaim).count() == claims
