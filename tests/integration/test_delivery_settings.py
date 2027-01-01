from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core.db import get_session
from app.core.models import ProviderConnection, RunRecord, ServiceAuditEvent, ServiceSetting, Site
from app.domain.site_knowledge.article_embedding import NEW_ARTICLE_POLICY, _configured_reader
from app.domain.site_knowledge.native_media import NEW_MEDIA_POLICY, media_index_id
from app.domain.site_knowledge.service import SiteKnowledgeService
from tests.api import test_portal_routes as portal
from tests.conftest import build_internal_headers
from tests.integration.test_connection_credit_lifecycle import register

PATH = "/internal/admin/v1/site-knowledge-vector-profile"


@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize("environment", ["production", "development", "development_both"])
def test_delivery_policy(tmp_path, existing, monkeypatch, environment):
    db, client = portal._build_client(tmp_path)
    account = register(client, "policy@example.com")
    settings = client.app.state.services.settings

    def read():
        res = client.get(PATH, headers=build_internal_headers())
        assert res.status_code == 200, res.text
        assert "fixture-secret" not in res.text
        return res.json()["data"]["delivery"]

    def save(body, code=200):
        res = client.put(
            PATH + "/delivery",
            headers=build_internal_headers(idempotency_key=uuid4().hex),
            json=body,
        )
        assert res.status_code == code, res.text
        assert "fixture-secret" not in res.text and "8374621" not in res.text
        if code == 200:
            assert res.json()["data"]["receipt"]["audit_state"] == "persisted"
            return res.json()["data"]

    def connect(seq):
        _, connection = portal._connect_wordpress_addon(
            client,
            account_id=account,
            site_url="https://binding.example.com",
            site_name="Binding",
            state=f"binding-addon-state-{seq}",
            idempotency_key=f"connect-binding-{seq}",
        )
        return connection["site_id"]

    def status():
        with get_session(db) as session:
            return SiteKnowledgeService(session, settings=settings).status(
                site_id=site, input_payload={"include_coverage": True}
            )

    body = dict(
        kind="article",
        enabled=True,
        confirmed=True,
        evidence="8374621",
        text_price=0.7,
        revision=read()["article"]["revision"],
    )
    assert read()["blocked"] == "environment"
    assert client.put(PATH + "/delivery", json=body).status_code != 200
    save(body, 409)
    settings.environment = "production"
    settings.browser_origin_allowlist = "https://cloud.example.com"
    client.headers.update({"origin": "https://cloud.example.com"})
    settings.site_knowledge_vector_backend = "postgres_json"
    assert read()["blocked"] == "environment"
    settings.site_knowledge_vector_backend = "zilliz_cloud"
    assert read()["blocked"] == "provider"
    with get_session(db) as session:
        session.add(
            ProviderConnection(
                connection_id="siliconflow",
                provider_type="siliconflow",
                display_name="shared",
                enabled=True,
                status="ready",
                base_url="https://api.siliconflow.cn/v1",
                secret_ciphertext="fixture-secret",
                config_json={"kind": "siliconflow", "provider_id": "siliconflow"},
            )
        )
        session.commit()
    assert read()["blocked"] == "budget"
    save(dict(body, revision=read()["article"]["revision"]), 409)
    with get_session(db) as session:
        session.add(
            ServiceSetting(
                setting_id="provider_account_spend_budget",
                setting_kind="runtime",
                enabled=True,
                status="ready",
                config_json={
                    "providers": {
                        "siliconflow": {"unit": "CNY", "daily_cny": 10, "monthly_cny": 50}
                    }
                },
            )
        )
        session.commit()
    before = read()
    assert before["blocked"] == ""
    if environment == "development":
        settings.environment = environment
        mount = tmp_path / "milvus"
        monkeypatch.setattr("app.domain.site_knowledge.media_projection.SECRET", mount)
        article_mount = tmp_path / "article"
        monkeypatch.setattr("app.domain.site_knowledge.article_projection.SECRET", article_mount)
        assert read()["media"]["blocked"] == "media_mount"
        media = dict(body, kind="media", image_price=1, revision=read()["media"]["revision"])
        save(media, 409)
        mount.write_text("a" * 32)
        settings.allow_dev_admin_internal_token_fallback = True
        assert read()["blocked"] == "environment"
        settings.allow_dev_admin_internal_token_fallback = False
        view = read()
        assert not view["blocked"] and view["article"]["blocked"] == "article_mount"
        save(dict(body, revision=view["article"]["revision"]), 409)
        save(dict(media, revision=before["media"]["revision"]), 409)
        old_site = connect(0) if existing else None
        enabled = save(dict(media, revision=view["media"]["revision"]))
        assert enabled["media"]["enabled"]
        site = connect(1)
        assert connect(2) == site
        with get_session(db) as session:
            assert _configured_reader(session, site) is None
            assert not session.scalar(select(RunRecord))
            assert (
                session.get(ServiceSetting, NEW_MEDIA_POLICY).config_json["deployment"]
                == environment
            )
            grant = session.get(ServiceSetting, media_index_id(site))
            if existing:
                assert old_site == site and grant is None
            else:
                assert grant.config_json["deployment"] == environment
                assert grant.config_json["items"] == {} and not grant.config_json["native_search"]
        if existing:
            assert "delivery_state" not in status()
        else:
            result = status()
            assert result["delivery_state"] == dict(article="unbound", media="ready")
            assert not result["article_delivery"]["enabled"]
            assert not result["article_delivery"]["native_search"]
            assert result["media_delivery"]["enabled"]
        settings.environment = "production"
        assert read()["media"]["blocked"] == "environment"
        pause = dict(kind="media", enabled=False, confirmed=True)
        save(dict(pause, revision=read()["media"]["revision"]), 409)
        settings.environment = environment
        mount.unlink()
        if not existing:
            result = status()
            assert result["delivery_state"] == dict(article="unbound", media="paused")
            assert not result["media_delivery"]["enabled"]
        assert not save(dict(pause, revision=read()["media"]["revision"]))["media"]["enabled"]
        return
    if environment == "development_both":
        settings.environment = "development"
        article_mount = tmp_path / "articles"
        mount = tmp_path / "media"
        monkeypatch.setattr("app.domain.site_knowledge.article_projection.SECRET", article_mount)
        monkeypatch.setattr("app.domain.site_knowledge.media_projection.SECRET", mount)
        article_mount.write_text("a" * 32)
        assert not read()["article"]["blocked"] and read()["media"]["blocked"] == "media_mount"
        mount.write_text("b" * 32)
        before = read()
    body.update(revision=before["article"]["revision"])
    for bad in [
        dict(native_search=True),
        dict(confirmed=False),
        dict(evidence="fixture-secret"),
        dict(text_price=0),
        dict(kind="media"),
        dict(image_price=1),
    ]:
        save({**body, **bad}, 422)
    old_site = connect(0) if existing else None
    article = save(body)
    assert article["article"]["enabled"] and not article["media"]["configured"]
    save(body, 409)
    media = save(dict(body, kind="media", revision=before["media"]["revision"], image_price=1))
    with get_session(db) as session:
        if not existing:
            assert not session.scalar(select(Site))
        assert not session.scalar(select(RunRecord))
        events = session.scalars(
            select(ServiceAuditEvent).where(
                ServiceAuditEvent.event_kind == "site_knowledge.delivery.save"
            )
        ).all()
        assert len(events) == 2 and all(e.payload_json["evidence_id"] == "8374621" for e in events)
    site = connect(1)

    if environment == "development_both":
        if existing:
            assert "delivery_state" not in status()
            with get_session(db) as session:
                assert site == old_site and _configured_reader(session, site) is None
                assert session.get(ServiceSetting, media_index_id(site)) is None
            return
        article_mount.unlink()
        assert status()["delivery_state"] == dict(article="paused", media="ready")
        article_mount.write_text("a" * 32)
        mount.unlink()
        assert status()["delivery_state"] == dict(article="ready", media="paused")
        mount.write_text("b" * 32)
        with get_session(db) as session:
            reader = _configured_reader(session, site)
            assert reader.development_policy and not reader.available_in("production")
            assert not reader.allows_surface("development", change=False, payload={})
            assert not reader.allows_surface("development", change=False, payload={
                "search_surface": "wordpress_native_articles_v1"
            })
    elif not existing:
        assert status()["delivery_state"] == dict(article="paused", media="paused")
    monkeypatch.setattr("app.domain.site_knowledge.native_zilliz.activated", lambda db: True)
    expected = "unbound" if existing else "ready"
    assert status()["delivery_state"] == dict(article=expected, media=expected)
    with get_session(db) as session:
        reader = _configured_reader(session, site)
        if existing:
            assert site == old_site and reader is None
            assert not session.get(ServiceSetting, media_index_id(site))
            assert not session.scalar(select(RunRecord))
            return
        assert reader.quote(session, site) and not reader.native_search
        grant = session.get(ServiceSetting, media_index_id(site))
        assert (
            grant.enabled
            and not grant.config_json["native_search"]
            and not grant.config_json["items"]
        )
        generation = grant.config_json["generation"]
    with get_session(db) as session:
        before_quote = reader.quote(session, site)
    # Saving a new credential does not change the grant or the selected index.
    with get_session(db) as session:
        conn = session.get(ProviderConnection, "siliconflow")
        conn.secret_ciphertext = "second-fixture"
        session.commit()
        current = _configured_reader(session, site)
        after_quote = current.quote(session, site)
        assert after_quote["dispatch_revision"] != before_quote["dispatch_revision"]
        assert current.binding == reader.binding and current.read_index == reader.read_index
        assert current.price_revision == reader.price_revision and not current.native_search
        stored = session.get(ServiceSetting, media_index_id(site))
        assert stored.config_json["generation"] == generation
    assert status()["delivery_state"] == dict(article="ready", media="ready")
    previous = media
    media = read()
    assert previous["article"]["revision"] != media["article"]["revision"]
    # Already bound without search: changing the shared policy must not upgrade this site.
    search = dict(operation="search", kind="article", enabled=True, confirmed=True,
                  revision=media["article"]["revision"])
    for bad in (dict(text_price=1), dict(image_price=None), dict(evidence="1234"),
                dict(confirmed=False), dict(native_search=True), dict(operation="other")):
        save({**search, **bad}, 422)
    authorized = save(search)
    save(search, 409)
    assert authorized["article"]["native_search"] and not authorized["media"]["native_search"]
    assert connect(3) == site and not status()["article_delivery"]["native_search"]
    with get_session(db) as session:
        assert not _configured_reader(session, site).native_search
    pause = dict(
        kind="article", enabled=False, confirmed=True, revision=authorized["article"]["revision"]
    )
    paused = save(pause)
    assert not paused["article"]["enabled"] and paused["media"]["enabled"]
    assert not paused["article"]["native_search"]
    save(dict(search, revision=paused["article"]["revision"]), 409)
    result = status()
    assert result["delivery_state"] == dict(article="paused", media="ready")
    assert result["article_delivery"]["enabled"] and result["media_delivery"]["enabled"]
    assert connect(2) == site
    with get_session(db) as session:
        assert _configured_reader(session, site).quote(session, site) is None
        assert (
            session.get(ServiceSetting, media_index_id(site)).config_json["generation"]
            == generation
        )
    resumed = save(dict(body, revision=paused["article"]["revision"], text_price=1.2))
    assert resumed["article"]["text_price"] == 1.2
    assert not resumed["article"]["native_search"]
    assert status()["delivery_state"] == dict(article="ready", media="ready")
    settings.commercial_emergency_stop = True
    assert status()["delivery_state"] == dict(article="paused", media="paused")
    settings.commercial_emergency_stop = False
    save(pause, 409)
    paused = save(dict(pause, revision=resumed["article"]["revision"]))
    with get_session(db) as session:
        policy = session.get(ServiceSetting, NEW_MEDIA_POLICY)
        policy.config_json = {**policy.config_json, "native_search": True}
        session.commit()
    assert read()["media"]["blocked"] == "search_policy"
    save(dict(pause, kind="media", revision=read()["media"]["revision"]), 409)
    with get_session(db) as session:
        policy = session.get(ServiceSetting, NEW_MEDIA_POLICY)
        policy.config_json = {**policy.config_json, "native_search": False}
        session.get(ProviderConnection, "siliconflow").secret_ciphertext = "rotated"
        session.commit()
    assert not read()["media"]["blocked"]
    assert status()["delivery_state"] == dict(article="paused", media="ready")
    assert not status()["media_delivery"]["native_search"]
    # Recreating a connection under its old ID must not inherit the previous grant.
    from datetime import timedelta

    with get_session(db) as session:
        conn = session.get(ProviderConnection, "siliconflow")
        created = conn.created_at
        conn.created_at = created + timedelta(seconds=1)
        session.commit()
    assert read()["media"]["blocked"] == "account_changed"
    # A different organization on the same endpoint is not a credential edit.
    with get_session(db) as session:
        conn = session.get(ProviderConnection, "siliconflow")
        conn.created_at = created
        conn.config_json = dict(conn.config_json, organization="different")
        session.commit()
    assert read()["media"]["blocked"] == "account_changed"
    rotated = status()
    assert not rotated["media_delivery"]["enabled"]
    assert rotated["delivery_state"]["media"] == "paused"
    save(dict(body, revision=paused["article"]["revision"]), 409)
    save(dict(body, revision=read()["article"]["revision"]), 409)
    with get_session(db) as session:
        assert not session.get(ServiceSetting, NEW_ARTICLE_POLICY).enabled
        assert session.get(ServiceSetting, NEW_MEDIA_POLICY).enabled
        assert not session.scalar(select(RunRecord))
