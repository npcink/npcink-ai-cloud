from datetime import UTC, datetime

import pytest

from app.adapters.repositories.commercial_membership_queries import CommercialMembershipQueries
from app.adapters.repositories.commercial_site_queries import CommercialSiteQueries
from app.core.db import get_session, init_schema
from app.core.models import (
    ServiceSetting,
    Site,
    SiteAccountBinding,
    SiteApiKey,
    SiteKnowledgeDocument,
)
from app.domain.commercial.errors import CommercialPermissionError
from app.domain.commercial.service import CommercialService
from app.domain.site_knowledge.article_embedding import reader_key
from app.domain.site_knowledge.native_media import MEDIA, media_index_id
from tests.domain.test_provider_budget_postgres import disposable_pg_schema as disposable_pg_schema


@pytest.mark.parametrize("backend", ["sqlite", "postgresql"])
def test_free_index_seats(tmp_path, request, backend):
    url = (
        f"sqlite+pysqlite:///{tmp_path}/seats.db"
        if backend == "sqlite"
        else request.getfixturevalue("disposable_pg_schema")
    )
    init_schema(url)
    service = CommercialService(url)
    account = "free_account"
    service.upsert_account(account_id=account, name="Free", bind_default_free=True)
    service.provision_site(account_id=account, site_id="main", name="WP", status="active")
    media = media_index_id("main")
    with get_session(url) as db:
        sites = CommercialSiteQueries(db)

        def check(n):
            db.flush()
            assert sites.count_sites_by_account(account_ids=[account], statuses=["active"]) == {
                account: n
            }
            assert (
                CommercialMembershipQueries(db).count_active_account_sites(account_id=account) == n
            )
            assert len(sites.list_sites(account_id=account)) == sites.count_sites() == n

        image = Site(
            site_id=media,
            account_id=account,
            name="Media",
            metadata_json={"media_source_site": "main"},
        )
        article = Site(
            site_id="derived",
            account_id=account,
            name="Articles",
            metadata_json={"article_source_site": "main", "digest": "digest"},
        )
        db.add_all([image, article])
        check(3)
        grant = ServiceSetting(
            setting_id=reader_key("main"),
            setting_kind="native_article_reader",
            config_json={"site_id": "main", "index": "derived", "manifest": "digest"},
            enabled=False,
        )
        db.add_all(
            [
                grant,
                ServiceSetting(setting_id=media, setting_kind=MEDIA, enabled=True, status="ready"),
            ]
        )
        check(1)
        assert sites.list_sites(limit=1) == [sites.get_site("main")]
        assert sites.get_site(media) is image
        grant.config_json = {"site_id": "other", "index": "derived"}
        check(2)
        grant.config_json = {"site_id": "main", "index": "derived", "manifest": "digest"}
        source = sites.get_site("main")
        source.account_id = "other"
        db.flush()
        assert sites.count_sites_by_account(account_ids=[account]) == {account: 2}
        source.account_id = account
        check(1)
        image.site_url = "https://real.invalid"
        check(2)
        image.site_url = ""
        check(1)
        for site_id, kind in [(media, "media"), ("derived", "post")]:
            db.add(
                SiteKnowledgeDocument(
                    site_id=site_id,
                    post_id=1,
                    source_id=1,
                    source_type=kind,
                    post_type="attachment" if kind == "media" else "post",
                    post_status="publish",
                    title="test",
                    url="",
                    content_hash="hash",
                )
            )
        db.commit()
    summary = service.get_admin_account_quota_summary(account)
    metrics = {m["key"]: m["used"] for m in summary["resource_limits"]}
    assert metrics["active_sites"] == metrics["bound_sites"] == 1
    assert metrics["vector_documents"] == metrics["media_images"] == 1
    for target in (media, "derived"):
        with pytest.raises(CommercialPermissionError, match="Site unavailable"):
            service.provision_site(
                account_id=account, site_id=target, name="Wrong", status="active"
            )
        with pytest.raises(CommercialPermissionError, match="Site unavailable"):
            service.activate_site(target)
        with pytest.raises(CommercialPermissionError, match="Site unavailable"):
            service.issue_site_key(
                site_id=target,
                key_id=None,
                secret=None,
                scopes=["runtime:read"],
                label="test",
                expires_at=None,
            )
    service.provision_site(account_id=account, site_id="main", name="WP", status="active")
    with get_session(url) as db:
        assert db.get(Site, media).metadata_json == {"media_source_site": "main"}
        assert db.get(Site, "derived").metadata_json == {
            "article_source_site": "main",
            "digest": "digest",
        }
        assert db.get(ServiceSetting, media).enabled
        assert not db.get(ServiceSetting, reader_key("main")).enabled
        for model in (SiteApiKey, SiteAccountBinding):
            assert not db.query(model).filter(model.site_id.in_([media, "derived"])).count()
        assert CommercialSiteQueries(db).count_sites() == 1
    with pytest.raises(CommercialPermissionError) as exc:
        service.provision_site(
            account_id=account,
            site_id="second",
            name="Real",
            status="active",
            metadata_json={"article_source_site": "main"},
        )
    assert exc.value.error_code == "service.site_limit_exceeded"
    with get_session(url) as db:
        db.add(SiteApiKey(key_id="key", site_id=media, secret_hash="test", status="revoked"))
        db.add(
            SiteAccountBinding(
                binding_id="binding",
                site_id="derived",
                account_id=account,
                bound_at=datetime.now(UTC),
            )
        )
        db.flush()
        assert CommercialSiteQueries(db).count_sites() == 3


def test_activation_and_reprovision_share_account_lock_order(disposable_pg_schema, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from app.adapters.repositories.commercial_repository import CommercialRepository

    url = disposable_pg_schema
    init_schema(url)
    service = CommercialService(url)
    service.upsert_account(account_id="owner", name="Owner", bind_default_free=True)
    site = dict(account_id="owner", site_id="main", name="WordPress")
    service.provision_site(**site, status="provisioning")
    locked, activation_entered = Event(), Event()
    acquire = CommercialRepository.get_account_for_update

    def interleave(repo, account_id):
        if locked.is_set():
            activation_entered.set()
            return acquire(repo, account_id)
        account = acquire(repo, account_id)
        locked.set()
        assert activation_entered.wait(10)
        return account

    monkeypatch.setattr(CommercialRepository, "get_account_for_update", interleave)
    with ThreadPoolExecutor(max_workers=2) as pool:
        provision = pool.submit(service.provision_site, **site, status="active")
        assert locked.wait(10)
        activation = pool.submit(service.activate_site, "main")
        provision.result(timeout=15)
        activation.result(timeout=15)
    with get_session(url) as db:
        assert CommercialSiteQueries(db).count_sites(status="active") == 1
