import json
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
from threading import Event

import httpx
import pytest
from PIL import Image
from sqlalchemy import select

from app.adapters.providers.base import ProviderExecutionError
from app.adapters.providers.siliconflow import VL_MODEL, SiliconFlowProviderAdapter
from app.core.db import get_session, init_schema
from app.core.models import (
    ProviderBudgetClaim,
    ProviderCallRecord,
    ProviderConnection,
    RunRecord,
    ServiceSetting,
    Site,
    SiteKnowledgeChunk,
    UsageMeterEvent,
)
from app.core.secrets import encrypt_provider_connection_secret
from app.domain.runtime.service import RuntimeService
from app.domain.site_knowledge.article_embedding import account_revision
from app.domain.site_knowledge.contracts import (
    SITE_KNOWLEDGE_SEARCH_ABILITY,
    SITE_KNOWLEDGE_SYNC_ABILITY,
)
from app.domain.site_knowledge.native_media import (
    MEDIA,
    PREFIX,
    VL_SPACE_ID,
    _rank_media,
    execute_media,
    host_revision,
    media_index_id,
    media_policy,
    withdraw_media,
)
from tests.domain.test_native_call_metering import RUN_ID, seed_metering_run
from tests.domain.test_site_knowledge_vector_profile import _settings

SITE = "site_alpha"
INDEX = media_index_id(SITE)
QUERY = "snow"


def sample():
    buf = BytesIO()
    Image.new("RGB", (128, 128), "red").save(buf, "JPEG", comment=b"private")
    return buf.getvalue()


JPEG = sample()
DIGEST = sha256(JPEG).hexdigest()


@pytest.fixture
def pilot(tmp_path, monkeypatch):
    url = f"sqlite+pysqlite:///{tmp_path}/media.db"
    init_schema(url)
    seed_metering_run(url)
    settings = _settings(url).model_copy(update={"site_knowledge_vector_backend": "postgres_json"})
    sent, options = seed_media(url, settings, monkeypatch)
    with get_session(url) as db:
        run = db.get(RunRecord, RUN_ID)
        source = db.get(Site, SITE)
        cfg = db.get(ServiceSetting, INDEX).config_json
        run.status = "running"
        run.ability_name = SITE_KNOWLEDGE_SYNC_ABILITY
        run.policy_json = media_policy(cfg, DIGEST, 7)
        db.add(
            RunRecord(
                run_id="query",
                site_id=SITE,
                account_id=source.account_id,
                status="running",
                ability_name=SITE_KNOWLEDGE_SEARCH_ABILITY,
                execution_kind="knowledge",
                channel="internal",
                profile_id="test",
                trace_id="test",
                policy_json=media_policy(cfg, sha256(QUERY.encode()).hexdigest(), 0),
            )
        )
        db.commit()
    service = RuntimeService(url, settings=settings).provider_execution_service

    def send():
        return execute_media(settings, service, RUN_ID, attachment_id=7, jpeg=JPEG)

    return settings, service, send, sent, options


def test_image_search_withdraw(pilot):
    settings, service, send, sent, _ = pilot
    assert send() == [7]
    assert send() == [7]  # unchanged fingerprint: no second dispatch
    assert execute_media(settings, service, "query", query=QUERY) == [7]
    assert (
        list(sent[0]) == ["image"]
        and sent[0]["image"].startswith("data:image/jpeg;base64,")
        and sent[1] == PREFIX + QUERY
        and len(sent) == 2
    )
    with get_session(settings.database_url) as s:
        chunk = s.scalars(select(SiteKnowledgeChunk)).one()
        assert chunk.site_id == INDEX and not chunk.url and not chunk.title and not chunk.chunk_text
        assert s.query(ProviderBudgetClaim).filter_by(status="reconciled").count() == 4
        assert sorted(
            s.scalars(
                select(UsageMeterEvent.quantity).where(UsageMeterEvent.meter_key == "cost_cny")
            )
        ) == [0.0000126, 0.0001926]
        for rid, visual, upper, cost in (
            (RUN_ID, 100, 0.0589824, 0.0001926),
            ("query", 0, 0.0229376, 0.0000126),
        ):
            claims = s.query(ProviderBudgetClaim).filter_by(run_id=rid).all()
            assert len(claims) == 2
            assert all(c.reserved_cost == upper and c.actual_cost == cost for c in claims)
            event = s.query(UsageMeterEvent).filter_by(run_id=rid, meter_key="cost_cny").one()
            assert event.payload_json["prompt_tokens"] == 18
            assert event.payload_json["image_tokens"] == visual
            assert event.payload_json["text_cny_per_million"] == 0.7
            assert event.payload_json.get("visual_cny_per_million") == (1.8 if visual else None)
    withdraw_media(settings, SITE, {"7": DIGEST}, "g1")
    with get_session(settings.database_url) as s:
        assert not s.query(SiteKnowledgeChunk).count()


@pytest.mark.parametrize(
    "bad",
    [
        "site",
        "digest",
        "price",
        "missing_text",
        "precision",
        "article",
        "disabled",
        "production",
        "rotation",
        "no_budget",
        "withdraw",
    ],
)
def test_fail_closed(pilot, bad):
    settings, _, send, sent, options = pilot
    with get_session(settings.database_url) as s:
        g = s.get(ServiceSetting, INDEX)
        run = s.get(RunRecord, RUN_ID)
        if bad == "site":
            s.get(Site, INDEX).account_id = "different"
        if bad == "digest":
            g.config_json = {**g.config_json, "items": {"7": "0" * 64}}
        if bad == "disabled":
            g.enabled = False
        if bad == "rotation":
            s.get(ProviderConnection, "sf").secret_ciphertext = "changed"
        if bad in ("price", "missing_text", "precision"):
            changes = {
                "price": {"image_price": None},
                "missing_text": {"query_price": None},
                "precision": {"image_price": 1.8001},
            }
            g.config_json = {**g.config_json, **changes[bad]}
            run.policy_json = media_policy(g.config_json, DIGEST, 7)
        if bad == "article":
            run.policy_json = {"native_article_embedding_space": {}}
        if bad == "production":
            settings.environment = "production"
        if bad == "no_budget":
            s.delete(s.get(ServiceSetting, "provider_account_spend_budget"))
        if bad == "withdraw":
            options["withdraw"] = True
        s.commit()
    with pytest.raises(ProviderExecutionError):
        send()
    assert len(sent) == int(bad == "withdraw")
    with get_session(settings.database_url) as s:
        assert not s.query(SiteKnowledgeChunk).count()


@pytest.mark.parametrize(
    "options",
    [
        {"usage": {"image_tokens": True}},
        {"usage": {"total_tokens": 18}},
        {"usage": {"completion_tokens": 1}},
        {"dim": 4095},
    ],
)
def test_invalid_usage_or_vector(pilot, options):
    settings, _, send, sent, fields = pilot
    fields.update(options)
    with pytest.raises(ProviderExecutionError):
        send()
    assert len(sent) == 1
    with get_session(settings.database_url) as s:
        assert not s.query(SiteKnowledgeChunk).count()
        claims = s.query(ProviderBudgetClaim).filter_by(status="reconciled").all()
        assert len(claims) == 2
        assert all(c.reserved_cost == 0.0589824 for c in claims)
        assert all(c.actual_cost == (0.0001926 if "dim" in options else None) for c in claims)


@pytest.mark.parametrize(
    "text,visual,upper,cost",
    [(0.7, 1.8, 0.0589824, 0.00018), (2, 0, 0.065536, 0), (0, 0, 0, 0)],
)
def test_image_only_rates(pilot, text, visual, upper, cost):
    settings, _, send, _, options = pilot
    options["usage"] = {"prompt_tokens": 0, "total_tokens": 100}
    with get_session(settings.database_url) as s:
        g = s.get(ServiceSetting, INDEX)
        g.config_json = {**g.config_json, "query_price": text, "image_price": visual}
        s.get(RunRecord, RUN_ID).policy_json = media_policy(g.config_json, DIGEST, 7)
        s.commit()
    assert send() == [7]
    with get_session(settings.database_url) as s:
        claims = s.query(ProviderBudgetClaim).all()
        assert len(claims) == 2
        assert all(c.reserved_cost == upper and c.actual_cost == cost for c in claims)


def test_query_without_visual_price(pilot):
    settings, service, send, _, _ = pilot
    assert send() == [7]
    with get_session(settings.database_url) as s:
        g = s.get(ServiceSetting, INDEX)
        g.config_json = {**g.config_json, "image_price": None}
        s.get(RunRecord, "query").policy_json = media_policy(
            g.config_json, sha256(QUERY.encode()).hexdigest(), 0
        )
        s.commit()
    assert execute_media(settings, service, "query", query=QUERY) == [7]


def test_failed_attempt_cannot_be_charged_twice(pilot):
    _, _, send, sent, options = pilot
    options["dim"] = 4095
    for _ in range(2):
        with pytest.raises(ProviderExecutionError):
            send()
    assert len(sent) == 1


def test_stale_removal_cannot_delete_new_version(pilot):
    settings, service, send, _, _ = pilot
    send()
    withdraw_media(settings, SITE, {"7": "a" * 64}, "g1")
    assert execute_media(settings, service, "query", query=QUERY) == [7]


def test_bad_jpeg_before_claim(pilot):
    settings, service, _, sent, _ = pilot
    data = b"not an image"
    digest = sha256(data).hexdigest()
    with get_session(settings.database_url) as s:
        g = s.get(ServiceSetting, INDEX)
        g.config_json = {**g.config_json, "items": {"7": digest}}
        s.get(RunRecord, RUN_ID).policy_json = media_policy(g.config_json, digest, 7)
        s.commit()
    with pytest.raises(ProviderExecutionError):
        execute_media(settings, service, RUN_ID, attachment_id=7, jpeg=data)
    assert not sent
    with get_session(settings.database_url) as s:
        assert not s.query(ProviderBudgetClaim).count()


def seed_media(url, settings, monkeypatch):
    sent = []
    options = {}

    def reply(request):
        if "expected_credential" in options:
            assert request.headers["authorization"] == "Bearer " + options["expected_credential"]
        assert str(request.url) == "https://api.siliconflow.cn/v1/embeddings"
        data = json.loads(request.content)
        assert set(data) == {"model", "input"} and data["model"] == VL_MODEL
        sent.append(data["input"])
        if "response" in options:
            return options["response"]()
        if "barrier" in options:
            entered, release = options["barrier"]
            entered.set()
            assert release.wait(10)
        if options.get("withdraw"):
            withdraw_media(settings, SITE, {"7": DIGEST}, "g1")
        u = {"prompt_tokens": 18, "completion_tokens": 0, "total_tokens": 18}
        if isinstance(sent[-1], dict):
            u.update(image_tokens=100, total_tokens=118)
        return httpx.Response(
            200,
            json={
                "model": VL_MODEL,
                "usage": {**u, **options.get("usage", {})},
                "data": [{"index": 0, "embedding": [1] * options.get("dim", 4096)}],
            },
        )

    original = SiliconFlowProviderAdapter.__init__

    def init(self, **kw):
        kw["transport"] = httpx.MockTransport(reply)
        original(self, **kw)

    monkeypatch.setattr(SiliconFlowProviderAdapter, "__init__", init)
    with get_session(url) as db:
        row = ProviderConnection(
            connection_id="sf",
            provider_type="siliconflow",
            display_name="shared",
            enabled=True,
            status="ready",
            source_role="execution_source",
            base_url="https://api.siliconflow.cn/v1",
            secret_ciphertext=encrypt_provider_connection_secret("fixture", settings=settings),
            config_json={
                "kind": "siliconflow",
                "provider_id": "siliconflow",
                "capability_ids": ["embedding"],
            },
        )
        db.add(row)
        source = db.get(Site, SITE)
        cfg = dict(
            generation="g1",
            probe="vl8b-pixels-4096.v1",
            items={"7": DIGEST},
            image_price=1.8,
            query_price=0.7,
            revision="test",
            account_revision=account_revision(row),
        )
        db.add(
            Site(
                site_id=INDEX,
                name="isolated",
                account_id=source.account_id,
                metadata_json={"media_source_site": SITE},
            )
        )
        db.add(
            ServiceSetting(
                setting_id=INDEX, setting_kind=MEDIA, enabled=True, status="ready", config_json=cfg
            )
        )
        db.add(
            ServiceSetting(
                setting_id="provider_account_spend_budget",
                setting_kind="runtime",
                enabled=True,
                status="ready",
                config_json={"providers": {"siliconflow": {"daily_cny": 1, "monthly_cny": 5}}},
            )
        )
        db.commit()
    from app.domain.site_knowledge.media_projection import rebuild
    from tests.domain.media_projection_fake import install

    options["flat"] = install(monkeypatch, INDEX)
    rebuild(settings, SITE)
    return sent, options


def test_guard_media_digest_digits_are_not_phone_numbers():
    from app.domain.runtime.data_guard import find_runtime_data_guard_finding

    digest = "a" * 53 + "12345678901"

    def scan(value, version="site_knowledge_sync.v1"):
        return find_runtime_data_guard_finding(
            value, ability_name=SITE_KNOWLEDGE_SYNC_ABILITY, contract_version=version
        )

    index = dict(media_surface="wordpress_native_media_v1", action="index", sha256=digest)
    assert scan(index) is None and index["sha256"] == digest
    withdraw = dict(media_surface=index["media_surface"], action="withdraw", items={"7": digest})
    assert scan(withdraw) is None and withdraw["items"]["7"] == digest
    for bad in [
        dict(index, query=digest),
        dict(index, sha256=digest + "z"),
        dict(index, media_surface="other"),
        dict(index, action="search"),
        dict(withdraw, items={"bad": digest}),
    ]:
        assert scan(bad).kind == "pii"
    assert scan(index, "other").kind == "pii"
    assert scan(dict(index, api_key="blocked")).kind == "secret"


def test_raw_leaders_protected_only_when_needed():
    scores = [(float(i), i) for i in range(1, 14)]
    assert _rank_media(scores, []) == list(range(13, 3, -1))
    reverse = [(-score, i) for score, i in scores]
    assert _rank_media(scores, reverse) == [1, 2, 3, 4, 5, 6, 7, 8, 12, 13]
    assert _rank_media(scores[:10], reverse[:10]) == list(range(1, 11))
    assert _rank_media(scores, scores) == list(range(13, 3, -1))
    assert _rank_media([], []) == []


def configure_center(db, profile):
    g = db.get(ServiceSetting, INDEX)
    g.config_json = {
        **g.config_json,
        "query_center_v1": profile,
        "items": {"7": DIGEST, "8": "a" * 64},
    }
    db.get(RunRecord, "query").policy_json = media_policy(
        g.config_json, sha256(QUERY.encode()).hexdigest(), 0
    )
    db.commit()


@pytest.mark.parametrize(
    "bad",
    [
        None,
        {"space": "wrong"},
        {"prefix": "wrong"},
        {"mean": [1.0]},
        {"mean": [True] + [0] * 4095},
        {"mean": [1.0] * 4096},
    ],
)
def test_center_rejected_before_billing(pilot, bad):
    settings, service, _, sent, _ = pilot
    profile = dict(space=VL_SPACE_ID, prefix=PREFIX, mean=[0.01] * 4096)
    with get_session(settings.database_url) as s:
        configure_center(s, None if bad is None else {**profile, **bad})
    with pytest.raises(ProviderExecutionError):
        execute_media(settings, service, "query", query=QUERY)
    assert not sent


def test_center_single_query_with_granted_images_only(pilot):
    settings, service, send, sent, _ = pilot
    assert send() == [7]
    with get_session(settings.database_url) as s:
        chunk = s.scalars(select(SiteKnowledgeChunk)).one()
        chunk.embedding_json = [1.0] + [0.0] * 4095
        for i in (8, 9):
            s.add(
                SiteKnowledgeChunk(
                    site_id=INDEX,
                    source_type="media",
                    source_id=i,
                    post_id=i,
                    post_type="attachment",
                    post_status="inherit",
                    chunk_index=0,
                    title="",
                    url="",
                    chunk_text="",
                    embedding_json=[0.0, 1.0] + [0.0] * 4094,
                    embedding_model=VL_SPACE_ID,
                    content_hash="a" * 64,
                    metadata_json={"embedding_input": "image_pixels.v1"},
                )
            )
        configure_center(s, dict(space=VL_SPACE_ID, prefix=PREFIX, mean=[0.0, 0.2] + [0.0] * 4094))
    from app.domain.site_knowledge.media_projection import rebuild

    rebuild(settings, SITE)
    assert execute_media(settings, service, "query", query=QUERY) == [7, 8]
    assert len(sent) == 2 and sent[1] == PREFIX + QUERY
    with get_session(settings.database_url) as s:
        assert (
            s.query(ProviderBudgetClaim).filter_by(run_id="query", status="reconciled").count() == 2
        )


def test_host_reconcile(pilot):
    from app.domain.site_knowledge.media_host import prior_digest, reconcile

    settings, _, send, sent, _ = pilot
    assert send() == [7]
    scope = "a" * 64
    snap = dict(
        site=SITE,
        scope=scope,
        generation="g1",
        prior_digest=prior_digest({"7": DIGEST}),
        items={"7": DIGEST, "8": "b" * 64},
    )
    with pytest.raises(ProviderExecutionError):
        reconcile(settings, snap)
    with get_session(settings.database_url) as s:
        g = s.get(ServiceSetting, INDEX)
        g.config_json = {**g.config_json, "host_sync_v1": scope}
        s.commit()
    for invalid in [
        dict(snap, scope="b" * 64),
        dict(snap, items={"0": DIGEST}),
        dict(snap, items={"7": "bad"}),
        dict(snap, changes={"8": None}),
        dict(snap, generation="unknown"),
    ]:
        with pytest.raises(ProviderExecutionError):
            reconcile(settings, invalid)
    out = reconcile(settings, snap)
    gen = out["generation"]
    assert gen != "g1" and out["missing"] == {"8": f"auto_{gen}_8"}
    proof = prior_digest(snap["items"])
    assert reconcile(settings, dict(snap, items={})) == {
        "refresh": gen,
        "prior_digest": proof,
        "prior_ids": ["7", "8"],
    }
    snap["prior_digest"] = proof
    assert reconcile(settings, dict(snap, generation=gen)) == out
    with get_session(settings.database_url) as s:
        s.get(RunRecord, "query").idempotency_key = f"pixels_index_auto_{gen}_8"
        s.commit()
    assert reconcile(settings, dict(snap, generation=gen)) == {
        "generation": gen,
        "missing": {},
        "blocked": 1,
    }
    out = reconcile(settings, dict(snap, generation=gen, items={"7": "c" * 64}))
    assert list(out["missing"]) == ["7"]
    with get_session(settings.database_url) as s:
        assert not s.query(SiteKnowledgeChunk).count()
    snap["prior_digest"] = prior_digest({"7": "c" * 64})
    empty = reconcile(settings, dict(snap, generation=out["generation"], items={}))
    snap["prior_digest"] = prior_digest({})
    assert not empty["missing"]
    assert list(reconcile(settings, dict(snap, generation=empty["generation"]))["missing"]) == [
        "7",
        "8",
    ]
    assert len(sent) == 1
    settings.environment = "production"
    with pytest.raises(ProviderExecutionError):
        reconcile(settings, snap)


def test_withdraw_fences_late_host_snapshot(pilot):
    from app.domain.site_knowledge.media_host import prior_digest, reconcile

    settings, *_ = pilot
    scope = "a" * 64
    items = {"7": DIGEST, "8": DIGEST}
    snap = dict(
        site=SITE, scope=scope, generation="g1", items=items, prior_digest=prior_digest(items)
    )
    with get_session(settings.database_url) as s:
        grant = s.get(ServiceSetting, INDEX)
        grant.config_json = dict(grant.config_json, host_sync_v1=scope, items=items)
        s.commit()
    withdraw_media(settings, SITE, {"7": "b" * 64}, "g1")
    assert reconcile(settings, snap)["generation"] == "g1"
    withdraw_media(settings, SITE, {"7": DIGEST}, "g1")
    refresh = reconcile(settings, snap)
    gen = refresh["refresh"]
    assert gen != "g1"
    assert refresh == {
        "refresh": gen,
        "prior_digest": prior_digest({"8": DIGEST}),
        "prior_ids": ["8"],
    }
    with pytest.raises(ProviderExecutionError):
        reconcile(settings, dict(snap, generation=gen))
    snap["prior_digest"] = refresh["prior_digest"]
    with get_session(settings.database_url) as s:
        cfg = s.get(ServiceSetting, INDEX).config_json
        assert cfg["items"] == {"8": DIGEST} and cfg["host_epochs"] == {"8": "g1"}
    fresh = reconcile(settings, dict(snap, generation=gen))
    assert fresh["missing"] == {"7": f"auto_{fresh['generation']}_7", "8": "auto_g1_8"}


@pytest.mark.parametrize("ambiguous", [False, True])
def test_image_claim_spans_distinct_runs(pilot, ambiguous):
    settings, service, send, sent, options = pilot
    with get_session(settings.database_url) as s:
        first = s.get(RunRecord, RUN_ID)
        other = s.get(RunRecord, "query")
        first.idempotency_key, other.idempotency_key = "first", "second"
        other.ability_name = first.ability_name
        other.policy_json = first.policy_json
        s.commit()

    def second():
        return execute_media(settings, service, "query", attachment_id=7, jpeg=JPEG)

    entered, release = Event(), Event()
    options["barrier"] = entered, release
    if ambiguous:
        options["usage"] = {"total_tokens": 1}
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(send)
        try:
            assert entered.wait(10)
            with pytest.raises(ProviderExecutionError):
                second()
        finally:
            release.set()
        if ambiguous:
            with pytest.raises(ProviderExecutionError):
                pending.result()
            # Unrelated rotation followed by disabling host enrollment must not
            # let the second run re-bill the unchanged first attachment.
            with get_session(settings.database_url) as s:
                grant = s.get(ServiceSetting, INDEX)
                cfg = host_revision(
                    dict(grant.config_json, host_sync_v1="a" * 64), {"7": DIGEST, "8": "b" * 64}
                )
                del cfg["host_sync_v1"]
                grant.config_json = cfg
                s.get(RunRecord, "query").policy_json = media_policy(cfg, DIGEST, 7)
                s.commit()
            with pytest.raises(ProviderExecutionError):
                second()
        else:
            assert pending.result() == second() == [7]
    assert len(sent) == 1
    with get_session(settings.database_url) as s:
        assert s.query(ProviderCallRecord).one().run_id == RUN_ID
        claims = s.query(ProviderBudgetClaim).all()
        assert len(claims) == 2  # daily and monthly for one call
        assert all(c.run_id == RUN_ID and c.status == "reconciled" for c in claims)
        assert all((c.actual_cost is None) == ambiguous for c in claims)


def test_host_revision_avoids_phone_like_generation(monkeypatch):
    from uuid import UUID

    values = iter([UUID("1234567890" + "a" * 22), UUID("b" * 32)])
    monkeypatch.setattr("app.domain.site_knowledge.native_media.uuid4", lambda: next(values))
    assert host_revision({"generation": "g1", "items": {}}, {})["generation"] == "b" * 32


@pytest.mark.parametrize(
    "case", ["continuous", "empty", "restart", "restart_empty", "finished_empty"]
)
def test_first_history_scan_does_not_consume_monthly_for_older_pages(pilot, case):
    from app.domain.site_knowledge.media_host import prior_digest, reconcile

    settings, _, _, sent, _ = pilot
    with get_session(settings.database_url) as s:
        grant = s.get(ServiceSetting, INDEX)
        grant.config_json = dict(grant.config_json, items={}, host_sync_v1="a" * 64)
        s.commit()

    def page(before, after, changes):
        with get_session(settings.database_url) as db:
            cfg = db.get(ServiceSetting, INDEX).config_json
        pins = {**cfg["items"], **changes}
        reconcile(
            settings,
            dict(
                site=SITE,
                scope="a" * 64,
                generation=cfg["generation"],
                prior_digest=prior_digest(cfg["items"]),
                changes=changes,
                target_digest=prior_digest(pins),
                discovery=[before, after],
            ),
        )
        with get_session(settings.database_url) as db:
            return set(db.get(ServiceSetting, INDEX).config_json.get("incremental_items", []))

    if case == "empty":
        assert not page(0, 201, {})
        assert not page(0, 201, {})  # Same no-op reply was lost.
        assert page(201, 101, {"200": DIGEST, "301": DIGEST}) == {"301"}
        return
    if case == "finished_empty":
        assert not page(0, 0, {})
        assert page(0, 0, {"301": DIGEST}) == {"301"}
        return
    assert not page(0, 201, {str(n): DIGEST for n in range(201, 301)})
    if case == "restart_empty":
        assert not page(0, 201, {})
        assert page(201, 101, {"150": DIGEST}) == {"150"}
        return
    if case == "restart":
        assert page(0, 201, {"301": DIGEST}) == {"301"}
        assert page(201, 101, {"150": DIGEST}) == {"301", "150"}
        return
    assert page(201, 101, {"200": DIGEST, "301": DIGEST, "222": "a" * 64}) == {"301", "222"}
    assert page(101, 0, {"100": DIGEST}) == {"301", "222"}
    assert page(0, 101, {}) == {"301", "222"}
    assert page(101, 0, {"99": DIGEST}) == {"301", "222", "99"}
    assert not sent


def test_renew_fence_never_renews_attempts(pilot):
    from app.domain.site_knowledge.media_host import prior_digest, reconcile

    settings, _, _, sent, _ = pilot
    scope = "a" * 64
    pins = {str(i): DIGEST for i in range(1, 103)}
    with get_session(settings.database_url) as s:
        g = s.get(ServiceSetting, INDEX)
        g.config_json = dict(g.config_json, items=pins, host_sync_v1=scope)
        s.get(RunRecord, "query").idempotency_key = "pixels_index_auto_g1_7"
        s.commit()
    snap = dict(
        site=SITE,
        scope=scope,
        generation="g1",
        prior_digest=prior_digest(pins),
        target_digest=prior_digest(pins),
        changes={},
        renew_fence=True,
    )
    for bad in [
        dict(snap, renew_fence=1),
        dict(snap, prior_digest="a" * 64),
        dict(
            snap,
            changes={"7": None},
            target_digest=prior_digest({k: v for k, v in pins.items() if k != "7"}),
        ),
    ]:
        with pytest.raises(ProviderExecutionError):
            reconcile(settings, bad)
    out = reconcile(settings, snap)
    assert out["generation"] != "g1" and out["blocked"] == 1 and "7" not in out["missing"]
    assert out["missing"]["102"] == "auto_g1_102" and not sent
    assert reconcile(settings, snap)["refresh"] == out["generation"]
