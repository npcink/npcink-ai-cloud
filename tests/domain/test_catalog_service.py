from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from sqlalchemy import event, select

import app.domain.catalog.service as catalog_service_module
from app.adapters.providers.base import (
    CatalogInstanceSeed,
    CatalogModelSeed,
    ProviderCatalogSnapshot,
)
from app.adapters.providers.minimax import (
    MINIMAX_OFFICIAL_SCHEMA_SOURCES,
    MiniMaxProviderAdapter,
)
from app.adapters.providers.openai import OpenAIProviderAdapter
from app.adapters.repositories.catalog_repository import CatalogRepository
from app.core.db import dispose_engine, get_engine, get_session, init_schema
from app.core.models import CatalogModel, CatalogRevision, ProviderConnection, RoutingBinding
from app.domain.catalog.service import CatalogService
from app.domain.hosted_model_defaults import (
    AUDIO_NARRATION_MODEL_ID,
    AUDIO_NARRATION_PROFILE_ID,
    CATALOG_IMAGE_GENERATION_MODEL_ID,
    LEGACY_IMAGE_GENERATION_PROFILE_ID,
    TEXT_AI_PROFILE_ID,
    VISION_AI_PROFILE_ID,
)
from app.domain.runtime.models import RuntimeRequest
from app.domain.runtime.service import RuntimeService
from app.domain.wordpress_ai_connector.routing_profiles import (
    TEXT_MODEL_CONSUMER_PROFILE_IDS,
    WP_AI_CONNECTOR_SHORT_TEXT_PROFILE_ID,
)
from tests.conftest import bind_priced_text_fixture, seed_openai_model_allowlist, seed_site_auth


def _sqlite_url(tmp_path: Path) -> str:
    return f"sqlite+pysqlite:///{tmp_path / 'catalog-domain.sqlite3'}"


class SequenceCatalogProvider:
    provider_id = "openai"
    display_name = "OpenAI Compatible"
    adapter_type = "openai"

    def __init__(self, snapshots: list[ProviderCatalogSnapshot]) -> None:
        self.snapshots = snapshots
        self.index = 0

    def fetch_catalog(self) -> ProviderCatalogSnapshot:
        snapshot = self.snapshots[min(self.index, len(self.snapshots) - 1)]
        self.index += 1
        return snapshot


def test_refresh_catalog_creates_revision_and_models(tmp_path: Path) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)

    service = CatalogService(database_url, providers={"openai": OpenAIProviderAdapter()})
    refresh_result = service.refresh_catalog()
    models = service.list_models()

    assert refresh_result["refreshed_count"] == 1
    assert refresh_result["revision"].startswith("catalog-")
    assert models["total"] == 4

    dispose_engine(database_url)


def test_refresh_catalog_uses_one_unique_revision_for_multi_provider_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)

    snapshots = {
        "openai": ProviderCatalogSnapshot(
            provider_id="openai",
            display_name="OpenAI Compatible",
            adapter_type="openai",
            models=[
                CatalogModelSeed(
                    model_id="gpt-4.1-mini",
                    family="gpt-4.1",
                    feature="text",
                    status="available",
                    instances=[
                        CatalogInstanceSeed(
                            instance_id="openai-us-east-text-balanced",
                            endpoint_variant="responses",
                            region="us-east",
                            capability_tags=["text", "balanced"],
                            weight=100,
                        )
                    ],
                )
            ],
        ),
        "tei": ProviderCatalogSnapshot(
            provider_id="tei",
            display_name="TEI",
            adapter_type="tei",
            models=[
                CatalogModelSeed(
                    model_id="BAAI/bge-m3",
                    family="bge",
                    feature="embedding",
                    status="available",
                    instances=[
                        CatalogInstanceSeed(
                            instance_id="tei-cn-embedding-default",
                            endpoint_variant="embeddings",
                            region="cn",
                            capability_tags=["embedding", "default"],
                            weight=100,
                        )
                    ],
                )
            ],
        ),
    }
    service = CatalogService(
        database_url,
        providers={
            provider_id: SequenceCatalogProvider([snapshot])
            for provider_id, snapshot in snapshots.items()
        },
    )

    reads = 0
    load = CatalogRepository.list_provider_connections

    def count_reads(
        repository: CatalogRepository, *, enabled_only: bool,
    ) -> list[ProviderConnection]:
        nonlocal reads
        reads += 1
        return load(repository, enabled_only=enabled_only)

    monkeypatch.setattr(CatalogRepository, "list_provider_connections", count_reads)
    refresh_result = service.refresh_catalog(provider_ids=["openai", "tei"])
    assert reads == 1

    assert refresh_result["refreshed_count"] == 2
    assert refresh_result["revision"].startswith("catalog-")
    assert len(refresh_result["revision"]) <= 64
    with get_session(database_url) as session:
        revisions = list(session.scalars(select(CatalogRevision)))
    assert [revision.revision for revision in revisions] == [refresh_result["revision"]]
    assert revisions[0].provider_id is None
    assert revisions[0].notes == "providers=openai,tei"

    dispose_engine(database_url)


def test_batch_rolls_back_models_and_revision_on_second_write_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    service = CatalogService(database_url, providers={
        "openai": OpenAIProviderAdapter(),
        "other": SequenceCatalogProvider([ProviderCatalogSnapshot("other", "Other", "tei", [])]),
    })
    write = CatalogRepository.upsert_provider_snapshot

    def fail_second(repository: CatalogRepository, snapshot: ProviderCatalogSnapshot,
                    revision: str) -> None:
        if snapshot.provider_id == "other":
            assert repository.session.scalar(select(CatalogModel)) is not None
            raise RuntimeError("second write failed")
        write(repository, snapshot, revision)

    monkeypatch.setattr(CatalogRepository, "upsert_provider_snapshot", fail_second)
    with pytest.raises(RuntimeError, match="second write failed"):
        service.refresh_catalog()
    with get_session(database_url) as session:
        assert session.scalar(select(CatalogModel)) is None
        assert session.scalar(select(CatalogRevision)) is None
        assert session.scalar(select(RoutingBinding)) is None
    dispose_engine(database_url)


def test_list_models_supports_feature_filter(tmp_path: Path) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)

    service = CatalogService(database_url, providers={"openai": OpenAIProviderAdapter()})
    service.refresh_catalog()
    embedding_models = service.list_models(feature="embedding")

    assert embedding_models["total"] == 1
    assert embedding_models["items"][0]["model_id"] == "text-embedding-3-small"

    dispose_engine(database_url)


def test_list_models_returns_recommended_sets_and_profile_filter(tmp_path: Path) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)

    service = CatalogService(database_url, providers={"openai": OpenAIProviderAdapter()})
    service.refresh_catalog()

    all_models = service.list_models()
    balanced_models = service.list_models(recommended_for="text.balanced")

    assert "recommended_sets" in all_models
    assert all_models["platform_models"]["surface"] == "platform_models"
    assert all_models["platform_models"]["total"] == 4
    assert all_models["recommended_sets"]["text.balanced"]["model_ids"] == ["gpt-4.1-mini"]
    assert balanced_models["recommended_for"] == "text.balanced"
    assert balanced_models["platform_models"]["recommended_for"] == "text.balanced"
    assert balanced_models["total"] == 1
    assert balanced_models["items"][0]["model_id"] == "gpt-4.1-mini"
    assert balanced_models["items"][0]["recommended_profiles"] == [
        "text.ai",
        "text.economy",
        "text.balanced",
        "text.quality",
        "vision.ai",
    ]
    # Public legacy recommendations and persisted selection order must stay aligned.
    with get_session(database_url) as session:
        repository = CatalogRepository(session)
        source = repository.get_routing_binding(WP_AI_CONNECTOR_SHORT_TEXT_PROFILE_ID)
        assert source is not None and source.candidate_instance_ids
        for consumer in TEXT_MODEL_CONSUMER_PROFILE_IDS:
            assert repository.get_routing_profile(consumer) is not None
            assert repository.get_routing_binding(consumer) is None
            assert repository.get_runtime_routing_binding(consumer) is source
        for profile_id, tiers in {
            "text.economy": ["economy", "balanced"],
            "text.balanced": ["balanced", "economy", "quality"],
            "text.quality": ["quality", "balanced"],
        }.items():
            binding = session.get(RoutingBinding, profile_id)
            assert binding is not None
            assert binding.selection_policy_json["ordered_tiers"] == tiers
            assert binding.candidate_instance_ids == (
                all_models["recommended_sets"][profile_id]["instance_ids"]
            )
    assert balanced_models["items"][0]["recommended_rank"] == 1
    assert all_models["recommended_sets"][LEGACY_IMAGE_GENERATION_PROFILE_ID]["model_ids"] == [
        CATALOG_IMAGE_GENERATION_MODEL_ID
    ]
    assert all_models["recommended_sets"][VISION_AI_PROFILE_ID] == {
        **all_models["recommended_sets"][TEXT_AI_PROFILE_ID],
        "profile_id": VISION_AI_PROFILE_ID,
    }

    dispose_engine(database_url)


def test_recommendations_read_bindings_and_instances_once_in_saved_order(tmp_path: Path) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    service = CatalogService(database_url, providers={"openai": OpenAIProviderAdapter()})
    service.refresh_catalog()
    ids = ["openai-us-east-text-economy", "missing", "openai-us-east-text-balanced"]
    with get_session(database_url) as session:
        binding = session.get(RoutingBinding, WP_AI_CONNECTOR_SHORT_TEXT_PROFILE_ID)
        assert binding is not None
        binding.candidate_instance_ids = ids + ids[:1]
        session.commit()

    statements: list[str] = []
    engine = get_engine(database_url)

    def capture(conn: object, cursor: object, statement: str, *args: object) -> None:
        statements.append(statement.lower())

    event.listen(engine, "before_cursor_execute", capture)
    try:
        result = service.list_models(recommended_for=TEXT_AI_PROFILE_ID)
        for profile_id in (TEXT_AI_PROFILE_ID, VISION_AI_PROFILE_ID):
            recommended = result["recommended_sets"][profile_id]
            assert recommended["instance_ids"] == ids + ids[:1]
            assert recommended["model_ids"] == ["gpt-4.1-mini"]
        assert [item["model_id"] for item in result["items"]] == ["gpt-4.1-mini"]
        for table in ("routing_bindings", "catalog_instances"):
            assert sum(f"from {table}" in sql for sql in statements) == 1
    finally:
        event.remove(engine, "before_cursor_execute", capture)
        dispose_engine(database_url)


def test_free_gpt55_profile_filters_to_free_hosted_model(tmp_path: Path) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)

    service = CatalogService(
        database_url,
        providers={"openai": OpenAIProviderAdapter(sample_catalog_profile="free-gpt55")},
    )
    service.refresh_catalog()

    models = service.list_models(recommended_for="text.free-gpt55")

    assert models["recommended_sets"]["text.free-gpt55"]["model_ids"] == ["gpt-5.5"]
    assert models["recommended_sets"]["text.free-gpt55"]["instance_ids"] == [
        "openai-global-free-gpt55"
    ]
    assert models["total"] == 1
    assert models["items"][0]["model_id"] == "gpt-5.5"
    assert "text.free-gpt55" in models["items"][0]["recommended_profiles"]

    dispose_engine(database_url)


def test_wordpress_text_profile_ignores_embedding_only_provider_candidates(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    with get_session(database_url) as session:
        session.add_all(
            [
                ProviderConnection(
                    connection_id="mqzj",
                    provider_type="openai_compatible",
                    display_name="Hosted text",
                    enabled=True,
                    base_url="https://provider.example.test/v1",
                    config_json={
                        "provider_id": "openai",
                        "kind": "openai_compatible",
                        "capability_ids": ["text_generation"],
                        "model_ids": ["gpt-5.5"],
                    },
                    secret_ciphertext="configured-in-test",
                    status="ready",
                    source_role="execution_source",
                    metadata_json={},
                ),
                ProviderConnection(
                    connection_id="ollama_embedding",
                    provider_type="openai_compatible",
                    display_name="Embedding only",
                    enabled=True,
                    base_url="http://127.0.0.1:11434/v1",
                    config_json={
                        "provider_id": "ollama-embedding",
                        "kind": "openai_compatible",
                        "capability_ids": ["embedding"],
                        "model_ids": ["qwen2.5:1.5b"],
                        "secretless": True,
                    },
                    secret_ciphertext=None,
                    status="ready",
                    source_role="execution_source",
                    metadata_json={},
                ),
            ]
        )
        session.commit()

    hosted_snapshot = ProviderCatalogSnapshot(
        provider_id="openai",
        display_name="Hosted text",
        adapter_type="openai",
        models=[
            CatalogModelSeed(
                model_id="gpt-5.5",
                family="gpt-5.5",
                feature="text",
                status="available",
                instances=[
                    CatalogInstanceSeed(
                        instance_id="openai-global-free-gpt55",
                        endpoint_variant="responses",
                        region="global",
                        capability_tags=["text", "quality", "free-gpt55", "hosted-free"],
                        weight=140,
                    )
                ],
            )
        ],
    )
    embedding_snapshot = ProviderCatalogSnapshot(
        provider_id="ollama-embedding",
        display_name="Embedding only",
        adapter_type="openai",
        models=[
            CatalogModelSeed(
                model_id="ollama-embedding/qwen2.5:1.5b",
                family="qwen2.5",
                feature="text",
                status="available",
                instances=[
                    CatalogInstanceSeed(
                        instance_id="ollama-embedding-global-qwen2-5-1-5b",
                        endpoint_variant="responses",
                        region="global",
                        capability_tags=["text", "balanced"],
                        weight=100,
                    )
                ],
            )
        ],
    )
    CatalogService(
        database_url,
        providers={
            "openai": SequenceCatalogProvider([hosted_snapshot]),
            "ollama-embedding": SequenceCatalogProvider([embedding_snapshot]),
        },
    ).refresh_catalog()

    with get_session(database_url) as session:
        binding = session.get(RoutingBinding, "wp-ai.short-text")
        assert binding is not None
        assert binding.candidate_instance_ids == ["openai-global-free-gpt55"]

    dispose_engine(database_url)


def test_text_ai_recommendations_follow_text_model_without_free_model_tags(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)

    snapshot = ProviderCatalogSnapshot(
        provider_id="openai",
        display_name="OpenAI Compatible",
        adapter_type="openai",
        models=[
            CatalogModelSeed(
                model_id="gpt-hosted-free-next",
                family="gpt-hosted-free",
                feature="text",
                status="available",
                context_window=256000,
                price_input=0.0,
                price_output=0.0,
                fallback_candidate=True,
                raw_json={"tier": "quality", "surface": "hosted_free_tools"},
                instances=[
                    CatalogInstanceSeed(
                        instance_id="openai-global-hosted-free-next",
                        endpoint_variant="responses",
                        region="global",
                        capability_tags=["text", "quality"],
                        is_default=True,
                        weight=140,
                    )
                ],
            )
        ],
    )
    service = CatalogService(
        database_url,
        providers={"openai": SequenceCatalogProvider([snapshot])},
    )
    service.refresh_catalog()

    models = service.list_models(recommended_for=TEXT_AI_PROFILE_ID)

    assert models["recommended_sets"][TEXT_AI_PROFILE_ID]["model_ids"] == ["gpt-hosted-free-next"]
    assert models["recommended_sets"][TEXT_AI_PROFILE_ID]["instance_ids"] == [
        "openai-global-hosted-free-next"
    ]
    assert models["total"] == 1
    assert models["items"][0]["model_id"] == "gpt-hosted-free-next"
    assert TEXT_AI_PROFILE_ID in models["items"][0]["recommended_profiles"]

    dispose_engine(database_url)


def test_grok_image_quality_profile_filters_to_exact_image_model(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)

    snapshot = ProviderCatalogSnapshot(
        provider_id="openai",
        display_name="OpenAI Compatible",
        adapter_type="openai",
        models=[
            CatalogModelSeed(
                model_id="Qwen/Qwen-Image",
                family="qwen-image",
                feature="image_generation",
                status="available",
                instances=[
                    CatalogInstanceSeed(
                        instance_id="openai-global-qwen-qwen-image",
                        endpoint_variant="image_generations",
                        region="global",
                        capability_tags=["image_generation", "default", "quality"],
                        weight=100,
                    )
                ],
            ),
            CatalogModelSeed(
                model_id=CATALOG_IMAGE_GENERATION_MODEL_ID,
                family="z-image",
                feature="image_generation",
                status="available",
                instances=[
                    CatalogInstanceSeed(
                        instance_id="openai-global-tongyi-mai-z-image-turbo",
                        endpoint_variant="image_generations",
                        region="global",
                        capability_tags=["image_generation", "default", "quality"],
                        weight=100,
                    )
                ],
            ),
            CatalogModelSeed(
                model_id="gpt-image-2",
                family="gpt-image",
                feature="image_generation",
                status="available",
                instances=[
                    CatalogInstanceSeed(
                        instance_id="openai-global-gpt-image-2",
                        endpoint_variant="image_generations",
                        region="global",
                        capability_tags=["image_generation", "default", "quality"],
                        weight=100,
                    )
                ],
            ),
        ],
    )
    service = CatalogService(
        database_url,
        providers={"openai": SequenceCatalogProvider([snapshot])},
    )

    service.refresh_catalog()
    models = service.list_models(recommended_for=LEGACY_IMAGE_GENERATION_PROFILE_ID)

    recommended_set = models["recommended_sets"][LEGACY_IMAGE_GENERATION_PROFILE_ID]
    assert recommended_set["model_ids"] == [CATALOG_IMAGE_GENERATION_MODEL_ID]
    assert recommended_set["instance_ids"] == ["openai-global-tongyi-mai-z-image-turbo"]
    assert models["total"] == 1
    assert models["items"][0]["model_id"] == CATALOG_IMAGE_GENERATION_MODEL_ID

    dispose_engine(database_url)


def test_hosted_image_prefers_exact_model_before_endpoint_filter(tmp_path: Path) -> None:
    db = _sqlite_url(tmp_path)
    init_schema(db)
    exact = CatalogModelSeed(
        model_id=CATALOG_IMAGE_GENERATION_MODEL_ID, family="image", feature="image_generation",
        status="available", instances=[
            CatalogInstanceSeed(
                f"edit-{n}", "image_edits", "global", ["image_generation", "quality"],
            )
            for n in range(2)
        ],
    )
    other = CatalogModelSeed(
        model_id="other", family="image", feature="image_generation", status="available",
        instances=[CatalogInstanceSeed(
            "other-gen", "image_generations", "global", ["image_generation", "quality"],
        )],
    )
    snapshot = ProviderCatalogSnapshot("openai", "Fixture", "openai", [exact, other])
    service = CatalogService(db, providers={"openai": SequenceCatalogProvider([snapshot])})

    def check_bindings(expected: list[str]) -> None:
        service.refresh_catalog()
        with get_session(db) as session:
            generation = session.get(RoutingBinding, "wp-ai.image-generation")
            editing = session.get(RoutingBinding, "wp-ai.image-editing")
            assert generation is not None and generation.candidate_instance_ids == expected
            assert editing is not None and editing.candidate_instance_ids == ["edit-0", "edit-1"]

    check_bindings([])
    # A compatible route below two higher-ranked edits must still be selected.
    exact.instances.append(CatalogInstanceSeed(
        "exact-gen", "image_generations", "global", ["image_generation", "quality"], weight=50,
    ))
    check_bindings(["exact-gen"])
    dispose_engine(db)


def test_audio_narration_profile_filters_to_minimax_audio_model(tmp_path: Path) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)

    source_urls = {source.url for source in MINIMAX_OFFICIAL_SCHEMA_SOURCES}

    def minimax_handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) in source_urls:
            return httpx.Response(
                200,
                json={
                    "openapi": "3.1.0",
                    "components": {
                        "schemas": {
                            "Request": {"properties": {"model": {"type": "string", "enum": []}}}
                        }
                    },
                },
            )
        assert request.url.path.endswith("/v1/models")
        return httpx.Response(
            200,
            json={
                "data": [
                    {"id": AUDIO_NARRATION_MODEL_ID},
                    {"id": "MiniMax-M3"},
                ]
            },
        )

    service = CatalogService(
        database_url,
        providers={
            "minimax": MiniMaxProviderAdapter(
                api_key="test-api-key",
                group_id="test-group",
                transport=httpx.MockTransport(minimax_handler),
            )
        },
    )
    service.refresh_catalog()

    models = service.list_models(recommended_for=AUDIO_NARRATION_PROFILE_ID)

    recommended_set = models["recommended_sets"][AUDIO_NARRATION_PROFILE_ID]
    assert recommended_set["model_ids"] == [AUDIO_NARRATION_MODEL_ID]
    assert recommended_set["instance_ids"] == ["minimax-global-speech-28-turbo"]
    assert models["total"] == 1
    assert models["items"][0]["model_id"] == AUDIO_NARRATION_MODEL_ID
    assert AUDIO_NARRATION_PROFILE_ID in models["items"][0]["recommended_profiles"]

    dispose_engine(database_url)


def test_vision_ai_recommendations_follow_text_model(tmp_path: Path) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)

    service = CatalogService(database_url)
    service.refresh_catalog()

    models = service.list_models(recommended_for=VISION_AI_PROFILE_ID)

    recommended_set = models["recommended_sets"][VISION_AI_PROFILE_ID]
    assert recommended_set == {
        **models["recommended_sets"][TEXT_AI_PROFILE_ID],
        "profile_id": VISION_AI_PROFILE_ID,
    }
    assert recommended_set["model_ids"] == ["gpt-4.1-mini"]
    assert models["total"] == 1
    assert models["items"][0]["model_id"] == "gpt-4.1-mini"
    assert VISION_AI_PROFILE_ID in models["items"][0]["recommended_profiles"]

    dispose_engine(database_url)


def test_evidence_backed_vision_override_survives_catalog_refresh(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/models")
        return httpx.Response(
            200,
            json={
                "data": [
                    {"id": "gpt-5.4-mini"},
                    {"id": "Qwen/Qwen3-Omni-30B-A3B-Instruct"},
                ]
            },
        )

    service = CatalogService(
        database_url,
        providers={
            "openai": OpenAIProviderAdapter(
                base_url="https://fixture.invalid/v1",
                api_key="test-api-key",
                model_metadata_overrides={
                    "gpt-5.4-mini": {
                        "feature": "vision",
                        "source": "official model documentation",
                        "revision": "verified-2026-07-29",
                    }
                },
                transport=httpx.MockTransport(handler),
            )
        },
    )

    service.refresh_catalog()
    service.refresh_catalog()

    models = service.list_models(recommended_for=VISION_AI_PROFILE_ID)
    recommended_set = models["recommended_sets"][VISION_AI_PROFILE_ID]
    assert recommended_set["model_ids"][0] == "gpt-5.4-mini"
    assert recommended_set["instance_ids"][0] == "openai-global-gpt-5-4-mini"

    dispose_engine(database_url)


def test_get_model_exposes_platform_model_alias(tmp_path: Path) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)

    service = CatalogService(database_url)
    service.refresh_catalog()

    model = service.get_model("gpt-4.1-mini")

    assert model is not None
    assert model["platform_model"] == {
        "surface": "platform_models",
        "provider_id": "openai",
        "model_id": "gpt-4.1-mini",
    }

    dispose_engine(database_url)


def test_scan_provider_health_degrades_instance_after_failures(tmp_path: Path) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)

    catalog_service = CatalogService(database_url)
    catalog_service.refresh_catalog()
    seed_openai_model_allowlist(database_url)
    seed_site_auth(database_url, site_id="site_alpha")
    runtime_service = RuntimeService(database_url)
    bind_priced_text_fixture(database_url, runtime_service.providers["openai"])
    runtime_service.execute(
        RuntimeRequest(
            site_id="site_alpha",
            ability_name="npcink-abilities-toolkit/build-article-block-plan",
            channel="openapi",
            execution_kind="text",
            profile_id="text.balanced",
            input_payload={
                "messages": [{"role": "user", "content": "degrade me"}],
                "simulate_error_for_instances": [
                    "openai-us-east-text-balanced",
                ],
            },
            policy={"allow_fallback": True},
            idempotency_key="catalog-health-001",
            trace_id="catalog-health-trace-001",
        )
    )

    result = catalog_service.scan_provider_health()
    model = catalog_service.get_model("gpt-4.1-mini")
    assert model is not None

    balanced_instance = next(
        instance
        for instance in model["instances"]
        if instance["instance_id"] == "openai-us-east-text-balanced"
    )
    assert balanced_instance["health_status"] == "degraded"
    assert result["status_counts"]["degraded"] >= 1

    dispose_engine(database_url)


def test_refresh_catalog_replaces_stale_provider_models_and_bindings(
    tmp_path: Path,
    monkeypatch,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)

    first_snapshot = ProviderCatalogSnapshot(
        provider_id="openai",
        display_name="OpenAI Compatible",
        adapter_type="openai",
        models=[
            CatalogModelSeed(
                model_id="gpt-4.1-mini",
                family="gpt-4.1",
                feature="text",
                status="available",
                fallback_candidate=True,
                instances=[
                    CatalogInstanceSeed(
                        instance_id="openai-us-east-text-economy",
                        endpoint_variant="responses",
                        region="us-east",
                        capability_tags=["text", "economy"],
                        weight=80,
                    ),
                    CatalogInstanceSeed(
                        instance_id="openai-us-east-text-balanced",
                        endpoint_variant="responses",
                        region="us-east",
                        capability_tags=["text", "balanced"],
                        is_default=True,
                        weight=100,
                    ),
                ],
            )
        ],
    )
    second_snapshot = ProviderCatalogSnapshot(
        provider_id="openai",
        display_name="OpenAI Compatible",
        adapter_type="openai",
        models=[
            CatalogModelSeed(
                model_id="deepseek-chat",
                family="deepseek",
                feature="text",
                status="available",
                fallback_candidate=True,
                instances=[
                    CatalogInstanceSeed(
                        instance_id="deepseek-us-east-text-balanced",
                        endpoint_variant="responses",
                        region="us-east",
                        capability_tags=["text", "balanced"],
                        is_default=True,
                        weight=100,
                    )
                ],
            ),
            CatalogModelSeed(
                model_id="deepseek-reasoner",
                family="deepseek",
                feature="text",
                status="available",
                fallback_candidate=True,
                instances=[
                    CatalogInstanceSeed(
                        instance_id="deepseek-us-east-text-quality",
                        endpoint_variant="responses",
                        region="us-east",
                        capability_tags=["text", "quality"],
                        is_default=True,
                        weight=120,
                    )
                ],
            ),
        ],
    )

    provider = SequenceCatalogProvider([first_snapshot, second_snapshot])
    service = CatalogService(
        database_url,
        providers={"openai": provider},
    )

    class SequencedDateTime:
        values = iter(
            [
                datetime(2026, 3, 13, 2, 47, 23, tzinfo=UTC),
                datetime(2026, 3, 13, 2, 47, 24, tzinfo=UTC),
            ]
        )

        @classmethod
        def now(cls, tz=None):
            value = next(cls.values)
            if tz is None:
                return value.replace(tzinfo=None)
            return value.astimezone(tz)

    monkeypatch.setattr(catalog_service_module, "datetime", SequencedDateTime)

    service.refresh_catalog()
    service.refresh_catalog()

    all_models = service.list_models()
    balanced_models = service.list_models(recommended_for="text.balanced")

    assert [item["model_id"] for item in all_models["items"]] == [
        "deepseek-chat",
        "deepseek-reasoner",
    ]
    assert all_models["total"] == 2
    assert balanced_models["recommended_sets"]["text.balanced"]["model_ids"] == [
        "deepseek-chat",
        "deepseek-reasoner",
    ]
    assert balanced_models["recommended_sets"]["text.balanced"]["instance_ids"] == [
        "deepseek-us-east-text-balanced",
        "deepseek-us-east-text-quality",
    ]
    assert "gpt-4.1-mini" not in balanced_models["recommended_sets"]["text.balanced"]["model_ids"]

    dispose_engine(database_url)


def test_existing_responses_route_survives_refresh(tmp_path: Path) -> None:
    db = _sqlite_url(tmp_path)
    init_schema(db)
    service = CatalogService(db, providers={})
    for declaration, expected in [
        ("responses", "responses"), (None, "responses"),
    ]:
        adapter = OpenAIProviderAdapter(model_metadata_overrides={"example-pro": {
            "endpoint_variant": declaration, "source": "operator", "revision": "v1",
        }} if declaration else {})
        seed = adapter._build_catalog_model_seed({"id": "example-pro"})
        assert seed is not None
        snapshot = ProviderCatalogSnapshot("openai", "Fixture", "openai", [seed])
        service.store_provider_snapshot(snapshot)
        assert service.get_model(seed.model_id)["instances"][0]["endpoint_variant"] == expected
    dispose_engine(db)


@pytest.mark.parametrize("retired", ["chat_completions", "ollama_chat"])
def test_refresh_never_promotes_a_retired_endpoint(tmp_path: Path, retired: str) -> None:
    db = _sqlite_url(tmp_path)
    init_schema(db)
    service = CatalogService(db, providers={})

    def publish(*, confirmed: bool = False, missing: bool = False) -> None:
        overrides = {"example-pro": {
            "endpoint_variant": "responses", "source": "operator", "revision": "v2",
        }} if confirmed else {}
        adapter = OpenAIProviderAdapter(model_metadata_overrides=overrides)
        seed = adapter._build_catalog_model_seed({"id": "example-pro"})
        assert seed is not None
        if missing:
            assert seed.raw_json is not None
            seed.raw_json["upstream_status"] = "missing_from_latest_catalog"
        service.store_provider_snapshot(ProviderCatalogSnapshot("openai", "Test", "openai", [seed]))

    publish()
    with get_session(db) as session:
        instance, = CatalogRepository(session).list_instances_for_model("example-pro")
        instance.endpoint_variant = retired
        if retired == "ollama_chat":
            instance.instance_id = "legacy-local"
        session.commit()
    for missing in (False, True, False):
        publish(missing=missing)
        assert not service.get_model("example-pro")["instances"]
    publish(confirmed=True)
    assert service.get_model("example-pro")["instances"][0]["endpoint_variant"] == "responses"
    dispose_engine(db)


@pytest.mark.parametrize("retired", ["chat_completions", "ollama_chat"])
def test_partial_catalog_cannot_recreate_rejected_selection(tmp_path: Path, retired: str) -> None:
    from app.domain.catalog.configured_candidates import merge_configured_catalog_candidates

    db = _sqlite_url(tmp_path)
    init_schema(db)
    with get_session(db) as session:
        session.add(ProviderConnection(
            connection_id="deepseek", provider_type="openai_compatible", display_name="Test",
            config_json={"model_ids": ["example-pro"], "model_metadata_overrides": {
                "example-pro": {"endpoint_variant": retired, "source": "operator", "revision": "1"},
            }}, metadata_json={},
        ))
        session.commit()
    for _ in range(2):
        with get_session(db) as session:
            row = session.get_one(ProviderConnection, "deepseek")
            adapter = OpenAIProviderAdapter(
                model_metadata_overrides=row.config_json["model_metadata_overrides"],
            )
            snapshot = ProviderCatalogSnapshot("deepseek", "Test", "openai", [])
            assert not merge_configured_catalog_candidates(row, snapshot, adapter=adapter).models
    dispose_engine(db)
