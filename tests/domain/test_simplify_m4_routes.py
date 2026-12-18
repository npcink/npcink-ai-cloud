from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.adapters.repositories.catalog_repository import CatalogRepository
from app.core.db import get_engine, get_session
from app.core.models import Base, CatalogInstance, RoutingBinding, RoutingProfile
from app.domain.catalog.service import CatalogService
from app.domain.hosted_model_defaults import TEXT_MODEL_CONSUMER_PROFILE_IDS
from scripts.simplify_m4_routes import DEEPSEEK_FLASH, INSTANCES, TARGETS, apply


@pytest.fixture
def config(tmp_path):
    url = f"sqlite:///{tmp_path}/routes.db"
    Base.metadata.create_all(get_engine(url))
    with get_session(url) as session:
        for key, (provider, model, endpoint) in INSTANCES.items():
            session.add(
                CatalogInstance(
                    instance_id=key,
                    provider_id=provider,
                    model_id=model,
                    endpoint_variant=endpoint,
                    region="global",
                )
            )
        for key in TARGETS:
            kind = "image_editing" if key == "wp-ai.image-editing" else "text"
            session.add(
                RoutingProfile(
                    profile_id=key, execution_kind=kind, default_policy_json={"timeout_ms": 1234}
                )
            )
            session.add(
                RoutingBinding(profile_id=key, revision="old", candidate_instance_ids=["old"])
            )
        session.commit()
    return SimpleNamespace(database_url=url, environment="test", deployment_release="m4-preview")


def test_apply_refresh_reapply(config):
    assert apply(settings=config)["changed_count"] == 17
    assert apply(settings=config, dry_run=False)["changed_count"] == 17
    with get_session(config.database_url) as session:
        CatalogService(config.database_url, providers={}, settings=config)._sync_default_routing(
            CatalogRepository(session), "refresh", []
        )
        session.commit()
        assert (
            session.get_one(RoutingProfile, "wp-ai.image-editing").execution_kind
            == "image_generation"
        )
        assert session.get_one(RoutingBinding, "wp-ai.image-editing").candidate_instance_ids == []
        for key in TEXT_MODEL_CONSUMER_PROFILE_IDS:
            assert session.get_one(RoutingBinding, key).candidate_instance_ids == []
            effective = CatalogRepository(session).get_runtime_routing_binding(key)
            assert effective.profile_id == "wp-ai.short-text"
            assert effective.candidate_instance_ids == [DEEPSEEK_FLASH]
        assert session.get_one(RoutingProfile, "text.ai").default_policy_json == {
            "allow_fallback": False,
            "max_retries": 0,
            "timeout_ms": 1234,
        }
    assert apply(settings=config, dry_run=False)["changed_count"] == 0


@pytest.mark.parametrize("model", [CatalogInstance, RoutingBinding, RoutingProfile])
def test_incomplete_inventory(config, model):
    with get_session(config.database_url) as session:
        session.delete(session.scalar(select(model)))
        session.commit()
    with pytest.raises(RuntimeError):
        apply(settings=config, dry_run=False)
    with get_session(config.database_url) as session:
        assert set(session.scalars(select(RoutingBinding.revision))) == {"old"}


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("environment", "production"),
        ("deployment_release", "other"),
        ("database_url", "postgresql://other/db"),
    ],
)
def test_wrong_target(config, field, value):
    setattr(config, field, value)
    with pytest.raises(RuntimeError):
        apply(settings=config, dry_run=False)


def test_refresh_only_replaces_unpinned_routes(config):
    apply(settings=config, dry_run=False)
    with get_session(config.database_url) as session:
        auto = session.get_one(RoutingBinding, "wp-ai.short-text")
        auto.revision = "auto"
        CatalogService(config.database_url, providers={}, settings=config)._sync_default_routing(
            CatalogRepository(session), "refresh", []
        )
        session.commit()
        assert auto.revision == "refresh"
        assert auto.candidate_instance_ids == []
        assert session.get_one(RoutingBinding, "embed.default").candidate_instance_ids


def test_retired_tiers_are_inert_and_optional(config):
    retired = ("text.balanced", "text.economy", "text.quality", "text.free-gpt55")
    with get_session(config.database_url) as session:
        for key in retired:
            assert session.get_one(RoutingBinding, key).candidate_instance_ids
            assert CatalogRepository(session).get_runtime_routing_binding(key) is None
    apply(settings=config, dry_run=False)
    with get_session(config.database_url) as session:
        for key in retired:
            binding = session.get_one(RoutingBinding, key)
            assert binding.candidate_instance_ids == []
            session.delete(binding)
        session.flush()
        for key in retired:
            session.delete(session.get_one(RoutingProfile, key))
        session.commit()
    assert apply(settings=config)["changed_count"] == 0
