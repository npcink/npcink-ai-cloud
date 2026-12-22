"""Synthetic-only contract checks: no actual SDK connection, image or paid calls."""

import importlib
import math
from hashlib import sha256

import pytest
from sqlalchemy import select

from app.adapters.providers.base import ProviderExecutionError
from app.core.db import get_session
from app.core.models import RunRecord, ServiceSetting, Site, SiteKnowledgeChunk
from app.domain.site_knowledge import media_projection as mp
from app.domain.site_knowledge.media_host import prior_digest, reconcile
from app.domain.site_knowledge.native_media import (
    PREFIX,
    VL_SPACE_ID,
    execute_media,
    media_policy,
    withdraw_media,
)
from tests.domain.test_native_media import DIGEST, INDEX, QUERY, SITE
from tests.domain.test_native_media import pilot as pilot


def offline(*args, **kwargs):
    raise RuntimeError("private details must not escape")


@pytest.mark.parametrize("fault", ["absent", "missing", "digest", "site", "database"])
def test_preflight_no_charge(pilot, monkeypatch, fault):
    settings, service, send, sent, options = pilot
    flat = options["flat"]
    assert send() == [7]
    if fault == "absent":
        with get_session(settings.database_url) as s:
            s.get(ServiceSetting, INDEX).metadata_json = {}
            s.commit()
    elif fault == "missing":
        flat.rows.clear()
    elif fault == "database":
        monkeypatch.setattr(flat, "query", offline)
    else:
        flat.rows[7]["content_hash" if fault == "digest" else "site_id"] = "foreign"
    with pytest.raises(ProviderExecutionError, match="Media projection unavailable"):
        execute_media(settings, service, "query", query=QUERY)
    assert len(sent) == 1 and not flat.calls


@pytest.mark.parametrize(
    "fault",
    [
        "missing",
        "site_id",
        "source_type",
        "source_id",
        "post_id",
        "chunk_index",
        "content_hash",
        "nan",
        "range",
        "offline",
        "duplicate",
    ],
)
def test_bad_search_never_uses_sql(pilot, monkeypatch, fault):
    settings, service, send, sent, options = pilot
    flat = options["flat"]
    send()
    original = flat.search

    def broken(**kwargs):
        hits = original(**kwargs)
        hit = hits[0][0]
        if fault == "offline":
            offline()
        elif fault == "missing":
            return [[]]
        elif fault == "duplicate":
            hits[0].append(hit)
        elif fault in ("nan", "range"):
            hit["distance"] = math.nan if fault == "nan" else 1.2
        else:
            hit["entity"][fault] = False if fault == "chunk_index" else "foreign"
        return hits

    monkeypatch.setattr(flat, "search", broken)
    with pytest.raises(ProviderExecutionError, match="Media projection unavailable"):
        execute_media(settings, service, "query", query=QUERY)
    assert len(sent) == 2 and len(flat.calls) == 1


def test_pending_repair_no_rebilling(pilot, monkeypatch):
    settings, service, send, sent, options = pilot
    flat = options["flat"]
    with monkeypatch.context() as m:
        m.setattr(flat, "upsert", offline)
        assert send() == [7]  # SQL committed
        with pytest.raises(ProviderExecutionError):
            send()
    assert not flat.rows and len(sent) == 1
    mp.rebuild(settings, SITE)
    assert flat.rows[7]["content_hash"] == DIGEST
    assert send() == [7] and len(sent) == 1
    assert execute_media(settings, service, "query", query=QUERY) == [7]
    with monkeypatch.context() as m:
        m.setattr(flat, "delete", offline)
        withdraw_media(settings, SITE, {"7": DIGEST}, "g1")
    assert 7 in flat.rows
    with get_session(settings.database_url) as s:
        assert not s.scalar(select(SiteKnowledgeChunk))
        grant = s.get(ServiceSetting, INDEX)
        assert not grant.config_json["items"] and grant.metadata_json[mp.STATE] != "ready"
    mp.rebuild(settings, SITE)
    assert not flat.rows and len(sent) == 2


def test_changed_host_pin_deletes_old_projection(pilot):
    settings, _, send, sent, options = pilot
    send()
    flat = options["flat"]
    with get_session(settings.database_url) as s:
        g = s.get(ServiceSetting, INDEX)
        g.config_json = dict(g.config_json, host_sync_v1="a" * 64)
        s.commit()
    out = reconcile(
        settings,
        dict(
            site=SITE,
            scope="a" * 64,
            generation="g1",
            prior_digest=prior_digest({"7": DIGEST}),
            items={"7": "b" * 64},
        ),
    )
    assert list(out["missing"]) == ["7"] and not flat.rows and len(sent) == 1


@pytest.mark.parametrize(
    "bad", [[1.0], [0.0] * 4096, [True] + [0.0] * 4095], ids=["dimension", "norm", "boolean"]
)
def test_bad_vectors_stop_repair_before_delete(pilot, bad):
    settings, _, send, sent, options = pilot
    send()
    with get_session(settings.database_url) as s:
        s.scalar(select(SiteKnowledgeChunk)).embedding_json = bad
        s.commit()
    with pytest.raises(ProviderExecutionError):
        mp.rebuild(settings, SITE)
    assert 7 in options["flat"].rows and len(sent) == 1
    with pytest.raises(ProviderExecutionError):
        send()


def test_centered_recall_preserves_raw_leaders(pilot):
    settings, service, _, sent, options = pilot
    with get_session(settings.database_url) as s:
        g = s.get(ServiceSetting, INDEX)
        items = {str(i): sha256(str(i).encode()).hexdigest() for i in range(1, 14)}
        mean = [0.05] + [0.0] * 4095
        g.config_json = dict(
            g.config_json,
            items=items,
            query_center_v1=dict(space=VL_SPACE_ID, prefix=PREFIX, mean=mean),
        )
        s.get(RunRecord, "query").policy_json = media_policy(
            g.config_json, sha256(QUERY.encode()).hexdigest(), 0
        )
        for key, digest in items.items():
            x = int(key) / 100
            s.add(
                SiteKnowledgeChunk(
                    site_id=INDEX,
                    source_type="media",
                    source_id=int(key),
                    post_id=int(key),
                    post_type="attachment",
                    post_status="inherit",
                    chunk_index=0,
                    title="",
                    url="",
                    chunk_text="",
                    embedding_json=[x, math.sqrt(1 - x * x)] + [0.0] * 4094,
                    embedding_model=VL_SPACE_ID,
                    content_hash=digest,
                    metadata_json={"embedding_input": "image_pixels.v1"},
                )
            )
        s.commit()
    mp.rebuild(settings, SITE)
    assert not sent
    assert execute_media(settings, service, "query", query=QUERY) == [
        1,
        2,
        3,
        4,
        5,
        6,
        7,
        8,
        12,
        13,
    ]
    assert sent == [PREFIX + QUERY] and len(options["flat"].calls[0]) == 2


def test_update_after_rotation_and_stale_withdrawal(pilot):
    from tests.domain.test_native_media import JPEG, RUN_ID

    settings, service, send, sent, options = pilot
    send()
    changed = JPEG + b"v2"
    digest = sha256(changed).hexdigest()
    with get_session(settings.database_url) as s:
        g = s.get(ServiceSetting, INDEX)
        g.config_json = dict(g.config_json, host_sync_v1="a" * 64)
        s.commit()
    out = reconcile(
        settings,
        dict(
            site=SITE,
            scope="a" * 64,
            generation="g1",
            prior_digest=prior_digest({"7": DIGEST}),
            items={"7": digest},
        ),
    )
    with get_session(settings.database_url) as s:
        run = s.get(RunRecord, "query")
        first = s.get(RunRecord, RUN_ID)
        first.status = "succeeded"
        run.ability_name = first.ability_name
        run.subscription_id = first.subscription_id
        run.plan_version_id = first.plan_version_id
        run.policy_json = media_policy(s.get(ServiceSetting, INDEX).config_json, digest, 7)
        s.commit()
    assert execute_media(settings, service, "query", attachment_id=7, jpeg=changed) == [7]
    withdraw_media(settings, SITE, {"7": DIGEST}, out["generation"])
    assert options["flat"].rows[7]["content_hash"] == digest and len(sent) == 2
    withdraw_media(settings, SITE, {"7": digest}, out["generation"])
    assert not options["flat"].rows


def test_separate_collection_and_principal(monkeypatch):
    from app.domain.site_knowledge import article_projection
    from app.domain.site_knowledge.backends import SiteKnowledgeBackendError

    def refuse(settings, secret, user, collection):
        assert secret == mp.SECRET != article_projection.SECRET
        assert collection == mp.COLLECTION != article_projection.COLLECTION
        assert user == "media_runtime"
        raise SiteKnowledgeBackendError("unready", "private")

    monkeypatch.setattr(mp, "native_backend", refuse)
    with pytest.raises(ProviderExecutionError, match="Media projection unavailable"):
        mp._backend(None)


def test_warm_sdk_only_on_native_mount(monkeypatch, tmp_path):
    from app.domain.site_knowledge import article_projection as ap

    calls = []
    monkeypatch.setattr(mp, "SECRET", tmp_path / "media")
    monkeypatch.setattr(ap, "SECRET", tmp_path / "article")
    monkeypatch.setattr(importlib, "import_module", calls.append)
    mp.warm_native_sdk()
    assert calls == []
    ap.SECRET.touch()
    mp.warm_native_sdk()
    ap.SECRET.unlink()
    mp.SECRET.touch()
    mp.warm_native_sdk()
    assert calls == ["pymilvus", "pymilvus"]
    monkeypatch.setattr(importlib, "import_module", offline)
    mp.warm_native_sdk()


def test_prior_guard_and_batch_recovery(pilot):
    settings, _, send, sent, options = pilot
    send()
    items = {"7": DIGEST, "8": "c" * 64}
    with get_session(settings.database_url) as s:
        grant = s.get(ServiceSetting, INDEX)
        grant.config_json = dict(grant.config_json, host_sync_v1="a" * 64, items=items)
        s.commit()
    snap = dict(site=SITE, scope="a" * 64, generation="g1", items={})
    for bad in [
        snap,
        dict(snap, prior_digest=prior_digest({"7": DIGEST})),
        dict(snap, prior_digest=prior_digest({**items, "7": "d" * 64})),
    ]:
        with pytest.raises(ProviderExecutionError):
            reconcile(settings, bad)
        with get_session(settings.database_url) as s:
            assert s.get(ServiceSetting, INDEX).config_json["items"] == items
            assert s.query(SiteKnowledgeChunk).count() == 1
        assert 7 in options["flat"].rows
    snap["prior_digest"] = prior_digest(dict(reversed(list(items.items()))))
    out = reconcile(settings, snap)
    assert not options["flat"].rows and not out["missing"]
    assert reconcile(settings, snap) == {
        "refresh": out["generation"],
        "prior_ids": [],
        "prior_digest": prior_digest({}),
    }
    assert (
        reconcile(settings, dict(snap, generation=out["generation"], prior_digest=prior_digest({})))
        == out
    )
    assert len(sent) == 1


def test_host_input_bound():
    from app.domain.site_knowledge.media_host import _decode

    assert _decode(b"{}" + b" " * 16382) == {}
    with pytest.raises(ProviderExecutionError):
        _decode(b"{}" + b" " * 16383)


def test_replacement_waits_for_repair_before_offering_delivery(pilot, monkeypatch):
    settings, _, send, sent, options = pilot
    assert send() == [7]
    with get_session(settings.database_url) as s:
        grant = s.get(ServiceSetting, INDEX)
        grant.config_json = dict(grant.config_json, host_sync_v1="a" * 64)
        s.commit()
    snap = dict(
        site=SITE,
        scope="a" * 64,
        generation="g1",
        prior_digest=prior_digest({"7": DIGEST}),
        items={"7": "b" * 64},
    )
    with monkeypatch.context() as m:
        m.setattr(options["flat"], "delete", offline)
        held = reconcile(settings, snap)
    gen = held["generation"]
    assert gen != "g1" and held == dict(generation=gen, missing={}, blocked=1)
    snap.update(generation=gen, prior_digest=prior_digest(snap["items"]))
    assert reconcile(settings, snap) == held
    op = f"auto_{gen}_7"
    with get_session(settings.database_url) as s:
        assert not s.scalar(select(SiteKnowledgeChunk))
        assert not s.scalar(
            select(RunRecord).where(RunRecord.idempotency_key == "pixels_index_" + op)
        )
    mp.rebuild(settings, SITE)
    assert reconcile(settings, snap) == dict(generation=gen, missing={"7": op}, blocked=0)
    with get_session(settings.database_url) as s:
        s.get(RunRecord, "query").idempotency_key = "pixels_index_" + op
        s.commit()
    assert reconcile(settings, snap) == held
    assert len(sent) == 1


@pytest.mark.parametrize(
    "fault",
    [
        "none",
        "pending",
        "revoked",
        "physical",
        "offline",
        "malformed",
        "sql",
        "production",
        "wrong_owner",
    ],
)
def test_trusted_empty_initialization(pilot, monkeypatch, fault):
    from app.core.models import Site

    settings, _, send, sent, options = pilot
    flat = options["flat"]
    if fault == "sql":
        assert send() == [7]
    before = list(sent)
    original_rows = dict(flat.rows)
    meta = {"origin": "test"}
    if fault == "pending":
        meta[mp.STATE] = "pending"
    with get_session(settings.database_url) as s:
        grant = s.get(ServiceSetting, INDEX)
        grant.metadata_json = meta
        if fault == "revoked":
            grant.enabled = False
        if fault == "wrong_owner":
            s.get(Site, INDEX).metadata_json = {"media_source_site": "another"}
        s.commit()
    if fault == "production":
        settings = settings.model_copy(update={"environment": "production"})
    queries = []

    def query(**kwargs):
        queries.append(kwargs)
        if fault == "offline":
            raise RuntimeError("unavailable")
        if fault == "malformed":
            return None
        return [{"site_id": INDEX}] if fault == "physical" else []

    with monkeypatch.context() as patch:
        patch.setattr(flat, "query", query)
        patch.setattr(flat, "delete", pytest.fail)
        patch.setattr(flat, "upsert", pytest.fail)
        if fault == "none":
            mp.initialize_empty(settings, SITE)
        with pytest.raises(ProviderExecutionError):
            mp.initialize_empty(settings, SITE)
    assert queries == (
        [
            dict(
                collection_name=mp.COLLECTION,
                filter=f'site_id == "{INDEX}"',
                output_fields=["site_id"],
                limit=1,
                consistency_level="Strong",
            )
        ]
        if fault in ("none", "offline", "physical", "malformed")
        else []
    )
    assert sent == before and flat.rows == original_rows
    with get_session(settings.database_url) as s:
        assert s.get(ServiceSetting, INDEX).metadata_json == (
            {**meta, mp.STATE: "ready"} if fault == "none" else meta
        )
    if fault == "none":
        assert send() == [7]


@pytest.mark.parametrize("count", [101, 500, 2000])
def test_paged_manifest_and_global_ranking(pilot, count):
    from app.domain.site_knowledge.native_media import _withdrawal_valid

    settings, _, _, sent, options = pilot
    flat = options["flat"]
    pins = {str(n): DIGEST for n in range(1, count + 1)}
    assert not _withdrawal_valid(pins, "g1")
    assert _withdrawal_valid(dict(list(pins.items())[:100]), "g1")
    with get_session(settings.database_url) as s:
        g = s.get(ServiceSetting, INDEX)
        g.config_json = dict(g.config_json, items=pins, host_sync_v1="a" * 64)
        for n in range(1, count + 1):
            fields = dict(
                site_id=INDEX,
                source_type="media",
                source_id=n,
                post_id=n,
                post_type="attachment",
                post_status="inherit",
                chunk_index=0,
                content_hash=DIGEST,
            )
            s.add(
                SiteKnowledgeChunk(
                    **fields,
                    title="",
                    url="",
                    chunk_text="",
                    embedding_json=[],
                    embedding_model=VL_SPACE_ID,
                    metadata_json={"embedding_input": "image_pixels.v1"},
                )
            )
            # Avoid allocating the 4096-dimensional corpus in SQL: the reader must omit vectors.
            flat.rows[n] = dict(fields, vector=[n / count] + [0.0] * 4095)
        s.commit()
        index = s.get(Site, INDEX)
        backend = mp.ready(s, settings, index, pins)
        assert mp.search(s, backend, index, pins, [1.0] + [0.0] * 4095, None) == list(
            range(count, count - 10, -1)
        )
        assert len(flat.calls) == math.ceil(count / 100)
        flat.rows[count + 1] = dict(flat.rows[count], source_id=count + 1, post_id=count + 1)
        with pytest.raises(ProviderExecutionError):
            mp.ready(s, settings, index, pins)
        del flat.rows[count + 1]
        del flat.rows[count]
        with pytest.raises(ProviderExecutionError):
            mp.ready(s, settings, index, pins)
    assert not sent


def test_large_host_delta_is_atomic_and_never_replaces_other_pages(pilot):
    import json

    from app.domain.site_knowledge.media_host import _decode

    settings, _, _, sent, _ = pilot
    old = {str(i): DIGEST for i in range(1, 2001)}
    new = {**old, "2001": "b" * 64}
    del new["7"]
    with get_session(settings.database_url) as s:
        grant = s.get(ServiceSetting, INDEX)
        grant.config_json = dict(grant.config_json, items=old, host_sync_v1="a" * 64)
        s.commit()
    snap = dict(
        site=SITE,
        scope="a" * 64,
        generation="g1",
        changes={"7": None, "2001": "b" * 64},
        prior_digest=prior_digest(old),
        target_digest=prior_digest(new),
    )
    for bad in [
        dict(snap, changes={"7": None}),
        dict(snap, prior_digest="b" * 64),
        dict(snap, changes={"0": None}),
        dict(snap, changes={"9999": None}),
        dict(snap, items={}),
    ]:
        with pytest.raises(ProviderExecutionError):
            reconcile(settings, bad)
    result = reconcile(settings, _decode(json.dumps(snap).encode()))
    assert set(result["missing"]) == set(new)
    assert reconcile(settings, snap)["prior_ids"] == sorted(new)
    assert not sent
