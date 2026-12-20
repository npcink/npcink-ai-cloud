from pathlib import Path

from app.adapters.repositories.commercial_subscription_lifecycle_repository import (
    CommercialSubscriptionLifecycleRepository,
)
from app.core.config import Settings
from app.core.db import get_session, init_schema
from app.core.models import PlanVersion
from app.domain.commercial.service import CommercialService


def test_public_plans_share_runtime_access_but_keep_usage_limits(tmp_path: Path) -> None:
    url = f"sqlite+pysqlite:///{tmp_path / 'plans.sqlite3'}"
    init_schema(url)
    service = CommercialService(url, settings=Settings(environment="test", database_url=url))
    with get_session(url) as session:
        repository = CommercialSubscriptionLifecycleRepository(session)
        access = []
        for tier, credits, sites, concurrency in (
            ("free", 300, 1, 2),
            ("plus", 3000, 3, 2),
            ("pro", 10000, 5, 2),
        ):
            _, version_id = service._ensure_plan_tier_version_in_session(
                repository=repository, tier_id=tier
            )
            version = session.get(PlanVersion, version_id)
            assert version is not None and version.metadata_json is not None
            metadata = version.metadata_json
            assert metadata["tier_id"] == tier
            assert metadata["site_limit"] == sites
            assert version.budgets_json["max_ai_credits_per_period"] == credits
            assert version.concurrency_json["max_active_runs"] == concurrency
            assert metadata["max_vector_documents"] == 800
            assert metadata["max_media_images"] == 1000
            assert metadata["max_batch_items"] == 15
            for flag in ("api_enabled", "automation_enabled", "openclaw_enabled"):
                assert metadata[flag] is True
            access.append(version.entitlements_json)
        assert access[0] == access[1] == access[2]
        assert "cloud" in access[0]["execution_tiers"]
