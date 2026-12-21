from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import event, select

from app.adapters.providers.route_identity import provider_connection_route
from app.adapters.repositories.catalog_repository import CatalogRepository
from app.core.db import dispose_engine, get_session, init_schema
from app.core.models import (
    CatalogCapabilityEvidence,
    CatalogInstance,
    CatalogModel,
    ProviderConnection,
    RoutingBinding,
    RoutingProfile,
)
from app.domain.catalog.service import CatalogService
from app.domain.model_capabilities.probes import vision_probe_fingerprint
from app.domain.routing.errors import RoutingNoCandidatesError, RoutingProfileNotFoundError
from app.domain.routing.service import RoutingService
from tests.conftest import (
    seed_provider_model_allowlist,
    seed_verified_text_model_evidence,
)


def _sqlite_url(tmp_path: Path) -> str:
    return f"sqlite+pysqlite:///{tmp_path / 'routing-domain.sqlite3'}"


def test_routing_catalog_preserves_binding_order_in_one_read(tmp_path: Path) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    CatalogService(database_url).refresh_catalog()
    with get_session(database_url) as session:
        repository = CatalogRepository(session)
        first, second = session.scalars(
            select(CatalogInstance.instance_id).order_by(CatalogInstance.instance_id).limit(2)
        )
        reads = []

        @event.listens_for(session.connection(), "before_cursor_execute")
        def record(conn, cursor, statement, *args):
            reads.append(statement)

        assert repository.routing_catalog([]) == ([], {})
        assert not reads
        instances, models = repository.routing_catalog([second, "missing", first, second])
        assert [row.instance_id for row in instances] == [second, first, second]
        assert set(models) == {row.model_id for row in instances}
        assert len(reads) == 1

        # Simulate an incomplete local catalog, not an unknown instance ID.
        instances[0].model_id = "missing-model"
        session.flush()
        remaining, models = repository.routing_catalog([second])
        assert [row.instance_id for row in remaining] == [second]
        assert models == {}
        session.rollback()
    dispose_engine(database_url)


@pytest.mark.parametrize(
    "source_state", ["configured", "empty", "missing", "disabled", "unhealthy"]
)
def test_text_ai_follows_current_text_chain_without_reviving_legacy_binding(
    tmp_path: Path,
    source_state: str,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    CatalogService(database_url).refresh_catalog()
    with get_session(database_url) as session:
        session.merge(
            ProviderConnection(
                connection_id="openai",
                provider_type="openai_compatible",
                display_name="OpenAI",
                enabled=True,
                base_url="https://api.openai.test/v1",
                config_json={
                    "provider_id": "openai",
                    "kind": "openai_compatible",
                    "model_ids": ["gpt-4.1-mini", "gpt-5.5"],
                },
                secret_ciphertext="configured-in-test",
                status="ready",
                source_role="execution_source",
                metadata_json={},
            )
        )
        # Keep an old executable binding to prove empty/missing configuration
        # never silently falls back to an unrelated model.
        session.merge(
            RoutingBinding(
                profile_id="text.ai",
                candidate_instance_ids=["openai-global-free-gpt55"],
                selection_policy_json={},
                revision="legacy-text-binding",
            )
        )
        session.flush()
        profile = session.get(RoutingProfile, "text.ai")
        assert profile is not None
        profile.default_policy_json = {"timeout_ms": 15000, "allow_fallback": False}
        binding = session.get(RoutingBinding, "wp-ai.short-text")
        assert binding is not None
        binding.candidate_instance_ids = (
            [] if source_state == "empty" else ["openai-us-east-text-balanced"]
        )
        binding.revision = "runtime-profiles-admin-current"
        if source_state == "missing":
            session.delete(binding)
        if source_state == "disabled":
            connection = session.get(ProviderConnection, "openai")
            assert connection is not None
            connection.config_json = {**connection.config_json, "model_ids": ["gpt-5.5"]}
        if source_state == "unhealthy":
            instance = session.get(CatalogInstance, "openai-us-east-text-balanced")
            assert instance is not None
            instance.health_status = "unhealthy"
        session.commit()

    seed_verified_text_model_evidence(database_url)
    router = RoutingService(database_url)
    if source_state == "configured":
        resolution = router.resolve(profile_id="text.ai", execution_kind="text")
        assert [item.model_id for item in resolution.candidates] == ["gpt-4.1-mini"]
        assert resolution.profile_id == "text.ai"
        assert resolution.revision == "runtime-profiles-admin-current"
        assert resolution.default_policy == {"timeout_ms": 15000, "allow_fallback": False}
        # No catalog refresh or DB repair is needed after an operator switches models.
        with get_session(database_url) as session:
            binding = session.get(RoutingBinding, "wp-ai.short-text")
            assert binding is not None
            binding.candidate_instance_ids = ["openai-us-east-text-economy"]
            session.commit()
        assert (
            router.resolve(
                profile_id="text.ai", execution_kind="text"
            ).selected_candidate.instance_id
            == "openai-us-east-text-economy"
        )
    else:
        with pytest.raises(RoutingNoCandidatesError):
            router.resolve(profile_id="text.ai", execution_kind="text")
    with get_session(database_url) as session:
        legacy = session.get(RoutingBinding, "text.ai")
        assert legacy is not None
        assert legacy.revision == "legacy-text-binding"
    dispose_engine(database_url)


def test_retired_balanced_never_uses_saved_or_current_candidates(tmp_path: Path) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    CatalogService(database_url).refresh_catalog()
    seed_provider_model_allowlist(
        database_url, provider_id="openai", kind="openai_compatible", model_ids=["gpt-4.1-mini"],
    )
    seed_verified_text_model_evidence(database_url)
    router = RoutingService(database_url)
    current = router.resolve(profile_id="text.ai", execution_kind="text")
    with pytest.raises(RoutingProfileNotFoundError, match=r"text\.balanced"):
        router.resolve(profile_id="text.balanced", execution_kind="text")

    # An upgraded database may still contain a valid historical candidate.
    with get_session(database_url) as session:
        session.add(RoutingProfile(profile_id="text.balanced", execution_kind="text"))
        session.add(
            RoutingBinding(
                profile_id="text.balanced",
                candidate_instance_ids=[current.selected_candidate.instance_id],
                revision="legacy",
            )
        )
        session.commit()
    with pytest.raises(RoutingNoCandidatesError, match=r"text\.balanced"):
        router.resolve(profile_id="text.balanced", execution_kind="text")
    dispose_engine(database_url)


def test_routing_service_prefers_balanced_text_instance(tmp_path: Path) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    CatalogService(database_url).refresh_catalog()
    with get_session(database_url) as session:
        model = session.get(CatalogModel, "gpt-4.1-mini")
        assert model is not None
        model.raw_json = {
            **(model.raw_json or {}),
            "runtime_pricing": {
                "cache_read": 0.04,
                "cache_write": 0.4,
            },
        }
        session.add(
            ProviderConnection(
                connection_id="openai",
                provider_type="openai_compatible",
                display_name="OpenAI",
                enabled=True,
                base_url="https://api.openai.test/v1",
                config_json={
                    "provider_id": "openai",
                    "kind": "openai_compatible",
                    "capability_ids": ["text_generation"],
                    "runtime_profile_ids": ["text.ai"],
                    "model_ids": ["gpt-4.1-mini"],
                },
                secret_ciphertext="configured-in-test",
                status="ready",
                source_role="execution_source",
                metadata_json={},
            )
        )
        session.commit()

    seed_verified_text_model_evidence(database_url)
    resolution = RoutingService(database_url).resolve(
        profile_id="text.ai",
        execution_kind="text",
    )

    assert resolution.profile_id == "text.ai"
    assert resolution.default_policy["timeout_ms"] == 30000
    assert resolution.selected_candidate.instance_id == "openai-us-east-text-balanced"
    assert resolution.selected_candidate.context_window == 128000
    assert resolution.selected_candidate.price_cache_read == 0.04
    assert resolution.selected_candidate.price_cache_write == 0.4
    assert [candidate.instance_id for candidate in resolution.candidates] == [
        "openai-us-east-text-balanced",
        "openai-us-east-text-economy",
    ]

    dispose_engine(database_url)


def test_routing_service_requires_runtime_execution_provider_when_supplied(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    CatalogService(database_url).refresh_catalog()
    with get_session(database_url) as session:
        session.add(
            ProviderConnection(
                connection_id="openai",
                provider_type="openai_compatible",
                display_name="OpenAI",
                enabled=True,
                base_url="https://api.openai.test/v1",
                config_json={
                    "provider_id": "openai",
                    "kind": "openai_compatible",
                    "capability_ids": ["text_generation"],
                    "runtime_profile_ids": ["text.ai"],
                    "model_ids": ["gpt-4.1-mini"],
                },
                secret_ciphertext="configured-in-test",
                status="ready",
                source_role="execution_source",
                metadata_json={},
            )
        )
        session.commit()

    with pytest.raises(RoutingNoCandidatesError):
        RoutingService(
            database_url,
            execution_provider_ids={"anthropic"},
        ).resolve(
            profile_id="text.ai",
            execution_kind="text",
        )

    dispose_engine(database_url)


def test_routing_service_rejects_allowlisted_model_without_execution_adapter(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    CatalogService(database_url).refresh_catalog()
    with get_session(database_url) as session:
        session.add(
            ProviderConnection(
                connection_id="openai_metadata_only",
                provider_type="openai_compatible",
                display_name="OpenAI metadata only",
                enabled=True,
                base_url="https://api.openai.test/v1",
                config_json={
                    "provider_id": "openai",
                    "kind": "openai_compatible",
                    "capability_ids": ["text_generation"],
                    "runtime_profile_ids": ["text.ai"],
                    "model_ids": ["gpt-4.1-mini"],
                },
                secret_ciphertext="configured-but-not-decryptable",
                status="ready",
                source_role="runtime_metadata",
                metadata_json={},
            )
        )
        session.commit()

    with pytest.raises(RoutingNoCandidatesError):
        RoutingService(database_url).resolve(
            profile_id="text.ai",
            execution_kind="text",
        )

    dispose_engine(database_url)


def test_routing_service_accepts_allowlisted_model_with_saved_execution_credential(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    CatalogService(database_url).refresh_catalog()
    seed_provider_model_allowlist(
        database_url, provider_id="openai", kind="openai_compatible", model_ids=["gpt-4.1-mini"],
    )

    with pytest.raises(RoutingNoCandidatesError):
        RoutingService(database_url).resolve(profile_id="text.ai", execution_kind="text")
    seed_verified_text_model_evidence(database_url)
    resolution = RoutingService(database_url).resolve(
        profile_id="text.ai",
        execution_kind="text",
    )

    assert resolution.selected_candidate.provider_id == "openai"
    assert resolution.selected_candidate.model_id == "gpt-4.1-mini"

    dispose_engine(database_url)


def test_routing_service_rejects_binding_outside_provider_model_allowlist(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    CatalogService(database_url).refresh_catalog()

    with pytest.raises(RoutingNoCandidatesError):
        RoutingService(database_url).resolve(
            profile_id="text.ai",
            execution_kind="text",
        )

    dispose_engine(database_url)


def test_routing_service_rejects_deprecated_models_even_when_allowlisted(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    CatalogService(database_url).refresh_catalog()
    with get_session(database_url) as session:
        model = session.get(CatalogModel, "gpt-4.1-mini")
        assert model is not None
        model.is_deprecated = True
        session.add(
            ProviderConnection(
                connection_id="openai",
                provider_type="openai_compatible",
                display_name="OpenAI",
                enabled=True,
                base_url="https://api.openai.test/v1",
                config_json={
                    "provider_id": "openai",
                    "kind": "openai_compatible",
                    "capability_ids": ["text_generation"],
                    "runtime_profile_ids": ["text.ai"],
                    "model_ids": ["gpt-4.1-mini"],
                },
                secret_ciphertext="configured-in-test",
                status="ready",
                source_role="execution_source",
                metadata_json={},
            )
        )
        session.commit()

    with pytest.raises(RoutingNoCandidatesError):
        RoutingService(database_url).resolve(
            profile_id="text.ai",
            execution_kind="text",
        )

    dispose_engine(database_url)


def test_routing_service_requires_current_verified_capability_evidence(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    CatalogService(database_url).refresh_catalog()
    with get_session(database_url) as session:
        session.add(
            ProviderConnection(
                connection_id="openai",
                provider_type="openai_compatible",
                display_name="OpenAI",
                enabled=True,
                base_url="https://api.openai.test/v1",
                config_json={
                    "provider_id": "openai",
                    "kind": "openai_compatible",
                    "capability_ids": ["vision"],
                    "runtime_profile_ids": ["vision.default"],
                    "model_ids": ["gpt-4.1"],
                },
                secret_ciphertext="configured-in-test",
                status="ready",
                source_role="execution_source",
                metadata_json={},
            )
        )
        session.commit()

        route = provider_connection_route(session.get_one(ProviderConnection, "openai"))
    fingerprint = vision_probe_fingerprint(
        provider_connection_id=route.text_identity,
        model_id="gpt-4.1",
        endpoint_variant="responses",
    )
    with pytest.raises(RoutingNoCandidatesError):
        RoutingService(database_url).resolve(
            profile_id="vision.default",
            execution_kind="vision",
        )

    with get_session(database_url) as session:
        evidence = CatalogCapabilityEvidence(
            instance_id="openai-us-east-vision-default",
            capability="vision",
            state="verified",
            route_fingerprint=fingerprint,
            source="test_probe",
            revision="fresh",
            checked_at=datetime.now(UTC),
        )
        session.add(evidence)
        session.commit()

    resolution = RoutingService(database_url).resolve(
        profile_id="vision.default",
        execution_kind="vision",
    )
    assert resolution.selected_candidate.instance_id == "openai-us-east-vision-default"

    with get_session(database_url) as session:
        evidence = session.scalar(
            select(CatalogCapabilityEvidence).where(
                CatalogCapabilityEvidence.instance_id
                == "openai-us-east-vision-default",
                CatalogCapabilityEvidence.capability == "vision",
                CatalogCapabilityEvidence.route_fingerprint == fingerprint,
            )
        )
        assert evidence is not None
        evidence.checked_at = datetime.now(UTC) - timedelta(days=31)
        session.commit()

    with pytest.raises(RoutingNoCandidatesError):
        RoutingService(database_url).resolve(
            profile_id="vision.default",
            execution_kind="vision",
        )

    dispose_engine(database_url)
