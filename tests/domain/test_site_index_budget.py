from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from threading import Barrier

import pytest
from sqlalchemy import select

from app.adapters.providers.base import ProviderExecutionError
from app.core.db import get_session, init_schema
from app.core.models import (
    AccountSubscription,
    Plan,
    PlanVersion,
    ProviderBudgetClaim,
    RunRecord,
    Site,
)
from app.domain.runtime.provider_budget import ProviderBudgetService
from app.domain.site_knowledge.contracts import SITE_KNOWLEDGE_SYNC_ABILITY
from app.domain.site_knowledge.index_budget import INDEX_INTENT
from tests.domain.test_native_call_metering import RUN_ID, seed_metering_run
from tests.domain.test_provider_budget_postgres import disposable_pg_schema as disposable_pg_schema


@pytest.fixture(params=["sqlite", "postgresql"])
def budget_db(request, tmp_path):
    url = (
        f"sqlite+pysqlite:///{tmp_path}/limits.db"
        if request.param == "sqlite"
        else request.getfixturevalue("disposable_pg_schema")
    )
    init_schema(url)
    seed_metering_run(url)
    with get_session(url) as s:
        run = s.get(RunRecord, RUN_ID)
        run.ability_name = SITE_KNOWLEDGE_SYNC_ABILITY
        s.add(Site(site_id="other", account_id=run.account_id, name="other"))
        s.commit()
    return url


def reserve(
    url, key, amount, *, intent="initial", site="site_alpha", now=None, barrier=None, run_id=RUN_ID
):
    with get_session(url) as s:
        run = s.get(RunRecord, run_id)
        s.expunge(run)
        run.site_id = site
        run.policy_json = {INDEX_INTENT: intent}
        if barrier:
            barrier.wait(10)
        guard = ProviderBudgetService(now_factory=lambda: now or datetime.now(UTC))
        guard._reserve_new_dispatch(
            session=s,
            run=run,
            dispatch_key=key,
            provider_id="siliconflow",
            account_class="test",
            daily_limit=Decimal(150),
            monthly_limit=Decimal(500),
            estimated_cost=Decimal(amount),
            warning_ratio=0.9,
        )
        s.commit()


def test_lifetime_and_explicit_monthly_remainder(budget_db):
    url = budget_db
    reserve(url, "seed", "2.60")
    reserve(url, "change", ".12", intent="incremental")
    reserve(url, "rest", ".40", intent="manual")
    with pytest.raises(ProviderExecutionError, match="Initial"):
        reserve(url, "automatic", ".01")
    reserve(url, "more", ".18", intent="manual")
    with pytest.raises(ProviderExecutionError, match="Monthly"):
        reserve(url, "extra", ".000000001", intent="manual")
    later = datetime.now(UTC) + timedelta(days=65)
    with get_session(url) as s:
        sub = s.scalar(select(AccountSubscription))
        sub.current_period_start_at = later - timedelta(days=2)
        sub.current_period_end_at = later + timedelta(days=28)
        s.commit()
    with pytest.raises(ProviderExecutionError, match="Initial"):
        reserve(url, "after", ".01", now=later)
    reserve(url, "next", ".30", intent="incremental", now=later)
    with get_session(url) as s:
        rows = s.scalars(
            select(ProviderBudgetClaim).where(ProviderBudgetClaim.index_site_id.is_not(None))
        ).all()
        assert len(rows) == 5 and all(r.period_kind == "day" for r in rows)


def test_last_seat_serializes_and_upgrade_only_adds_difference(budget_db):
    url = budget_db
    barrier = Barrier(2)

    def attempt(site):
        try:
            reserve(url, site, "1", site=site, barrier=barrier)
        except ProviderExecutionError as e:
            assert "Initial" in str(e)
            return False
        return True

    sites = ["site_alpha", "other"]
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(attempt, sites))
    assert sorted(results) == [False, True]
    with get_session(url) as s:
        version = s.get(PlanVersion, s.get(RunRecord, RUN_ID).plan_version_id)
        s.add(Plan(plan_id="plus", name="Plus"))
        s.flush()
        version.plan_id = "plus"
        s.get(AccountSubscription, s.get(RunRecord, RUN_ID).subscription_id).plan_id = "plus"
        s.commit()
    reserve(url, "upgrade", "1", site=sites[results.index(False)])


def test_same_site_busy_until_terminal_and_rebinding_does_not_reset(budget_db):
    from app.adapters.repositories.runtime_repository import RuntimeRepository
    from tests.domain.test_runtime_provider_execution import create_run

    url = budget_db
    reserve(url, "first", "2.99")
    with get_session(url) as s:
        first = s.get(RunRecord, RUN_ID)
        other = create_run(RuntimeRepository(s), run_id="another")
        other.account_id = first.account_id
        other.subscription_id = first.subscription_id
        other.plan_version_id = first.plan_version_id
        other.ability_name = first.ability_name
        s.commit()
    with pytest.raises(ProviderExecutionError, match="already running"):
        reserve(url, "busy", ".01", run_id="another")
    with get_session(url) as s:
        s.get(RunRecord, RUN_ID).status = "failed"
        site = s.get(Site, "site_alpha")
        site.status = "inactive"
        s.commit()
        site.status = "active"
        s.commit()
    with pytest.raises(ProviderExecutionError, match="Initial"):
        reserve(url, "again", ".02", run_id="another")
    reserve(url, "remaining", ".01", run_id="another")


def test_pro_seats_then_downgrade_keeps_only_original_remainders(budget_db):
    url = budget_db
    with get_session(url) as s:
        run = s.get(RunRecord, RUN_ID)
        s.add(Plan(plan_id="pro", name="Pro"))
        s.flush()
        s.get(PlanVersion, run.plan_version_id).plan_id = "pro"
        s.get(AccountSubscription, run.subscription_id).plan_id = "pro"
        for n in range(6):
            s.add(Site(site_id=f"seat{n}", account_id=run.account_id, name=f"seat{n}"))
        s.commit()
    for n in range(5):
        reserve(url, f"grant{n}", "1", site=f"seat{n}")
    with pytest.raises(ProviderExecutionError, match="Initial"):
        reserve(url, "sixth", "1", site="seat5")
    with get_session(url) as s:
        run = s.get(RunRecord, RUN_ID)
        s.get(PlanVersion, run.plan_version_id).plan_id = "free"
        s.get(AccountSubscription, run.subscription_id).plan_id = "free"
        s.commit()
    reserve(url, "original", "2", site="seat4")
    with pytest.raises(ProviderExecutionError, match="Initial"):
        reserve(url, "replacement", "1", site="seat5")


def test_unknown_retains_bound_known_settles_and_platform_caps(budget_db, monkeypatch):
    from app.domain.site_knowledge import index_budget

    url = budget_db
    reserve(url, "one", "2")
    with pytest.raises(ProviderExecutionError, match="Initial"):
        reserve(url, "uncertain", "1.01")
    with get_session(url) as s:
        day = s.scalar(
            select(ProviderBudgetClaim).where(ProviderBudgetClaim.index_bucket == "initial")
        )
        day.actual_cost = 0.1
        s.commit()
    monkeypatch.setattr(index_budget, "PLATFORM_DAY", Decimal(".15"))
    with pytest.raises(ProviderExecutionError, match="Platform"):
        reserve(url, "day", ".06")
    monkeypatch.setattr(index_budget, "PLATFORM_DAY", Decimal("15"))
    monkeypatch.setattr(index_budget, "PLATFORM_MONTH", Decimal(".16"))
    with pytest.raises(ProviderExecutionError, match="Platform"):
        reserve(url, "month", ".07")
    reserve(url, "fit", ".06")


def test_standard_site_combines_only_its_own_physical_indexes(budget_db):
    from sqlalchemy import insert

    from app.adapters.repositories.runtime_repository import RuntimeRepository
    from app.core.config import Settings
    from app.core.models import SiteKnowledgeChunk, SiteKnowledgeDocument
    from app.domain.runtime.service import RuntimeService
    from app.domain.site_knowledge.native_media import _capacity, media_index_id
    from app.domain.site_knowledge.repository import SiteKnowledgeRepository

    url = budget_db
    runtime = RuntimeService(
        url, settings=Settings(_env_file=None, environment="test", database_url=url)
    )
    with get_session(url) as db:
        run = db.get(RunRecord, RUN_ID)
        src = run.site_id
        version = db.get(PlanVersion, run.plan_version_id)
        version.metadata_json = {
            **version.metadata_json,
            "max_media_images": 1000,
            "max_vector_documents": 800,
        }
        media = Site(
            site_id=media_index_id(src),
            name="media",
            account_id=run.account_id,
            metadata_json={"media_source_site": src},
        )
        article = Site(
            site_id="article",
            name="article",
            account_id=run.account_id,
            metadata_json={"article_source_site": src},
        )
        db.add_all([media, article])
        db.commit()
        repo = SiteKnowledgeRepository(db)
        rr = RuntimeRepository(db)
        settings = runtime._index_settings(rr, run)
        assert (
            settings.site_knowledge_max_indexed_documents_per_site,
            settings.site_knowledge_max_indexed_chunks_per_site,
        ) == (10000, 10000)
        # Preserve both stricter infrastructure limits and a higher document guard.
        for docs, chunks in [(4000, 7000), (12000, 200000)]:
            deployment = runtime.settings.model_copy(
                update={
                    "site_knowledge_max_indexed_documents_per_site": docs,
                    "site_knowledge_max_indexed_chunks_per_site": chunks,
                }
            )
            guard = RuntimeService(url, settings=deployment)._index_settings(rr, run)
            assert guard.site_knowledge_max_indexed_documents_per_site == docs
            assert guard.site_knowledge_max_indexed_chunks_per_site == min(10000, chunks)
        # The admitted version, not a caller label, determines contract handling.
        with db.no_autoflush:
            original_plan = version.plan_id
            version.plan_id = "agency"
            assert runtime._index_settings(rr, run) is runtime.settings
            version.plan_id = original_plan
        _, text_limit, image_limit = runtime._resolve_site_knowledge_account_limit(
            repository=rr, site_id=src
        )
        assert not text_limit and not image_limit

        def add(index, kind, first, last, size, session=db):
            docs = [
                dict(
                    site_id=index.site_id,
                    source_id=i,
                    post_id=i,
                    post_type="post",
                    post_status="publish",
                    source_type=kind,
                    title="",
                    url="",
                    content_hash=str(i),
                )
                for i in range(first, last + 1)
            ]
            session.execute(insert(SiteKnowledgeDocument), docs)
            session.execute(
                insert(SiteKnowledgeChunk),
                [
                    {
                        **d,
                        "chunk_index": j,
                        "chunk_text": "",
                        "embedding_json": [0.1],
                        "embedding_model": "test",
                    }
                    for d in docs
                    for j in range(size)
                ],
            )

        add(article, "post", 1, 500, 3)
        add(media, "media", 1, 1000, 1)
        _capacity(repo, media, 1001, image_limit, settings)
        add(media, "media", 1001, 2000, 1)
        assert repo.site_storage(src) == (2500, 3500)
        assert repo.site_storage("other") == (0, 0)
        for doc_cap, chunk_cap in [(2500, 10000), (5000, 3500)]:
            tight = settings.model_copy(
                update={
                    "site_knowledge_max_indexed_documents_per_site": doc_cap,
                    "site_knowledge_max_indexed_chunks_per_site": chunk_cap,
                }
            )
            _capacity(repo, media, 2000, image_limit, tight)
            with pytest.raises(ProviderExecutionError, match="capacity"):
                _capacity(repo, media, 2001, image_limit, tight)
        # Stale rows still use physical storage, but restoration needs a contract slot.
        for model in (SiteKnowledgeDocument, SiteKnowledgeChunk):
            db.query(model).filter_by(site_id=media.site_id, source_id=2000).update(
                {"post_status": "stale"}
            )
        db.flush()
        _capacity(repo, media, 2000, 2000, tight)
        with pytest.raises(ProviderExecutionError, match="capacity"):
            _capacity(repo, media, 2000, 1999, tight)
        assert repo.site_storage(src) == (2500, 3500)

        # Actual shared rows: accept item 5,001, stop at vector 10,001.
        add(media, "media", 2001, 4500, 1)
        assert repo.site_storage(src) == (5000, 6000)
        _capacity(repo, media, 4501, image_limit, settings)
        add(media, "media", 4501, 8499, 1)
        assert repo.site_storage(src) == (8999, 9999)
        db.commit()

        barrier = Barrier(2)

        def compete(aid):
            with get_session(url) as session:
                target = session.get(Site, media.site_id)
                barrier.wait(10)
                try:
                    _capacity(SiteKnowledgeRepository(session), target, aid, image_limit, settings)
                except ProviderExecutionError as exc:
                    assert exc.error_code == "site_knowledge.capacity_exhausted"
                    return None
                add(target, "media", aid, aid, 1, session=session)
                session.commit()
                return aid

        with ThreadPoolExecutor(max_workers=2) as pool:
            accepted = [aid for aid in pool.map(compete, [8500, 8501]) if aid]
        assert len(accepted) == 1 and repo.site_storage(src) == (9000, 10000)
        _capacity(repo, media, accepted[0], image_limit, settings)
        with pytest.raises(ProviderExecutionError, match="capacity"):
            _capacity(repo, media, 8502, image_limit, settings)
        repo.delete_source_index(site_id=media.site_id, source_type="media", source_id=accepted[0])
        _capacity(repo, media, 8502, image_limit, settings)
        assert repo.site_storage(src) == (8999, 9999)


@pytest.mark.parametrize("expired", [False, True])
def test_index_admission_clock_after_lock(budget_db, monkeypatch, expired):
    from app.core.models import ProviderBudgetCounter
    from app.domain.site_knowledge.index_budget import _utc

    boundary = datetime(2027, 1, 1, tzinfo=UTC)
    before = boundary - timedelta(seconds=1)
    with get_session(budget_db) as db:
        run = db.get(RunRecord, RUN_ID)
        sub = db.get(AccountSubscription, run.subscription_id)
        sub.current_period_start_at = before - timedelta(days=1)
        sub.current_period_end_at = boundary if expired else boundary + timedelta(days=1)
        db.commit()
    clock = before
    lock = ProviderBudgetService._lock_dispatch

    def cross_boundary(guard, session, dispatch_key):
        nonlocal clock
        lock(guard, session, dispatch_key)
        if dispatch_key == "site-knowledge-index-budget.v1":
            clock = boundary

    monkeypatch.setattr(ProviderBudgetService, "_lock_dispatch", cross_boundary)
    with get_session(budget_db) as db:
        guard = ProviderBudgetService(now_factory=lambda: clock)

        def claim():
            guard._reserve_new_dispatch(
                session=db, run=db.get(RunRecord, RUN_ID), dispatch_key="boundary",
                provider_id="siliconflow", account_class="test", daily_limit=Decimal(150),
                monthly_limit=Decimal(500), estimated_cost=Decimal("0.01"), warning_ratio=0.9,
            )

        if expired:
            with pytest.raises(ProviderExecutionError) as exc:
                claim()
            assert exc.value.error_code == "site_knowledge.scope_invalid"
            db.rollback()
            assert not db.query(ProviderBudgetClaim).count()
        else:
            claim()
            db.commit()
            counters = db.query(ProviderBudgetCounter).all()
            assert {c.period_kind for c in counters} == {"day", "month"}
            assert all(_utc(c.period_start_at) == boundary for c in counters)
            day = db.query(ProviderBudgetClaim).filter_by(period_kind="day").one()
            assert _utc(day.index_reserved_at) == boundary
