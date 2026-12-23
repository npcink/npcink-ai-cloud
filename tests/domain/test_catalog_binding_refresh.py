from types import SimpleNamespace

from app.adapters.repositories.catalog_repository import CatalogRepository
from app.core.db import get_engine, get_session
from app.core.models import Base, RoutingBinding, RoutingProfile
from app.domain.catalog.service import CatalogService
from app.domain.hosted_model_defaults import TEXT_MODEL_CONSUMER_PROFILE_IDS
from app.domain.wordpress_ai_connector.routing_profiles import ADMIN_PROFILE_REVISION_PREFIX


def test_refresh_preserves_admin_bindings_and_ignores_retired_tiers(tmp_path):
    url = f"sqlite:///{tmp_path}/routes.db"
    Base.metadata.create_all(get_engine(url))
    retired = ("text.balanced", "text.economy", "text.quality", "text.free-gpt55")
    with get_session(url) as session:
        for profile_id in (*retired, "wp-ai.short-text", "embed.default"):
            revision = (
                ADMIN_PROFILE_REVISION_PREFIX + "fixture"
                if profile_id == "embed.default"
                else "auto"
            )
            session.add(
                RoutingProfile(profile_id=profile_id, execution_kind="text", default_policy_json={})
            )
            session.add(
                RoutingBinding(
                    profile_id=profile_id, revision=revision, candidate_instance_ids=["old"]
                )
            )
        session.commit()
        repo = CatalogRepository(session)
        for profile_id in retired:
            assert repo.get_runtime_routing_binding(profile_id) is None
        for profile_id in TEXT_MODEL_CONSUMER_PROFILE_IDS:
            effective = repo.get_runtime_routing_binding(profile_id)
            assert effective is not None and effective.profile_id == "wp-ai.short-text"
            assert effective.candidate_instance_ids == ["old"]
        CatalogService(
            url, providers={}, settings=SimpleNamespace(database_url=url)
        )._sync_default_routing(repo, "refresh", [])
        session.commit()
        auto = session.get_one(RoutingBinding, "wp-ai.short-text")
        assert auto.revision == "refresh"
        assert auto.candidate_instance_ids == []
        assert session.get_one(RoutingBinding, "embed.default").candidate_instance_ids == ["old"]
