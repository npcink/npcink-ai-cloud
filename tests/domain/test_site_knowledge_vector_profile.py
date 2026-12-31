from __future__ import annotations

from pathlib import Path

import pytest

from app.core.config import Settings
from app.domain.site_knowledge.backends import (
    SiteKnowledgeBackendError,
    ZillizCloudSiteKnowledgeBackend,
)
from tests.conftest import (
    TEST_ADMIN_SESSION_SECRET,
    TEST_INTERNAL_AUTH_TOKEN,
    TEST_PORTAL_JWT_SECRET,
)


def _sqlite_url(tmp_path: Path) -> str:
    return f"sqlite+pysqlite:///{tmp_path / 'site-knowledge-vector-profile.sqlite3'}"


def _settings(database_url: str) -> Settings:
    return Settings(
        _env_file=None,
        environment="test",
        database_url=database_url,
        redis_url="redis://localhost:6379/0",
        internal_auth_token=TEST_INTERNAL_AUTH_TOKEN,
        admin_session_secret=TEST_ADMIN_SESSION_SECRET,
        portal_jwt_secret=TEST_PORTAL_JWT_SECRET,
        site_knowledge_embedding_provider="deterministic",
        site_knowledge_vector_backend="postgres_json",
        siliconflow_provider_enabled=False,
        siliconflow_api_key="",
    )


def test_zilliz_collection_validation_rejects_wrong_metric() -> None:
    class FakeDataType:
        VARCHAR = "VARCHAR"
        FLOAT_VECTOR = "FLOAT_VECTOR"

    class FakeClient:
        def describe_collection(self, _collection: str) -> dict[str, object]:
            return {
                "auto_id": False,
                "fields": [
                    {"name": "id", "type": "VARCHAR", "is_primary": True},
                    {"name": "vector", "type": "FLOAT_VECTOR", "params": {"dim": 4096}},
                    {"name": "site_id", "type": "VARCHAR"},
                    {"name": "post_id", "type": "INT64"},
                    {"name": "source_type", "type": "VARCHAR"},
                    {"name": "source_id", "type": "INT64"},
                    {"name": "parent_post_id", "type": "INT64"},
                    {"name": "chunk_index", "type": "INT64"},
                    {"name": "post_type", "type": "VARCHAR"},
                    {"name": "post_status", "type": "VARCHAR"},
                    {"name": "title", "type": "VARCHAR"},
                    {"name": "url", "type": "VARCHAR"},
                    {"name": "chunk_text", "type": "VARCHAR"},
                    {"name": "content_hash", "type": "VARCHAR"},
                    {"name": "indexed_at", "type": "VARCHAR"},
                ]
            }

        def list_indexes(self, **_kwargs: object) -> list[str]:
            return ["vector"]

        def describe_index(self, **_kwargs: object) -> dict[str, str]:
            return {"metric_type": "L2"}

    backend = object.__new__(ZillizCloudSiteKnowledgeBackend)
    backend.client = FakeClient()
    backend.data_type = FakeDataType()
    backend.collection = "test_collection"
    backend.dimension = 4096
    backend.metric_type = "COSINE"
    backend.required_index = None

    with pytest.raises(SiteKnowledgeBackendError) as caught:
        backend._validate_collection_schema()

    assert caught.value.error_code == "site_knowledge.zilliz_schema_incompatible"


def test_saved_legacy_rows_cannot_select_storage_or_copy_credentials(tmp_path, monkeypatch):
    from app.adapters.providers import registry
    from app.core.db import get_session, init_schema
    from app.core.models import ProviderConnection
    from app.domain.provider_connections import runtime_settings

    db = _sqlite_url(tmp_path)
    init_schema(db)
    settings = _settings(db)
    with get_session(db) as session:
        for connection, kind, provider in (
            ("site_knowledge_vector_siliconflow", "siliconflow", "siliconflow"),
            ("site_knowledge_vector_zilliz", "vector_store_provider", "zilliz"),
        ):
            session.add(
                ProviderConnection(
                    connection_id=connection,
                    provider_type=kind,
                    enabled=True,
                    status="ready",
                    display_name="Retired",
                    base_url="https://api.siliconflow.cn/v1",
                    config_json={
                        "kind": kind,
                        "provider_id": provider,
                        "capability_ids": ["embedding"],
                        "runtime_profile_ids": ["embed.default"],
                    },
                )
            )
        session.commit()
    monkeypatch.setattr(
        runtime_settings,
        "_decrypt_connection_credential",
        lambda *_: pytest.fail("must not decrypt retired slots"),
    )
    monkeypatch.setattr(
        registry,
        "_decrypt_connection_credential",
        lambda *a, **kw: pytest.fail("retired adapter decrypted"),
    )
    with get_session(db) as session:
        rows = [
            session.get_one(ProviderConnection, key)
            for key in ("site_knowledge_vector_siliconflow", "site_knowledge_vector_zilliz")
        ]
        for row in rows:
            row.source_role = "execution_source"
            assert registry.build_provider_adapter_from_connection(settings, row) is None
        active = ProviderConnection(
            connection_id="active",
            provider_type="siliconflow",
            source_role="execution_source",
            enabled=True,
            config_json={"provider_id": "siliconflow"},
        )
        assert registry.execution_connections_by_provider([*rows, active]) == {
            "siliconflow": [active]
        }
    assert not runtime_settings.apply_provider_connection_runtime_settings(settings).applied_count
    assert settings.site_knowledge_embedding_model == "deterministic-v1"
    assert settings.site_knowledge_vector_backend == "postgres_json"
    assert not settings.siliconflow_api_key and not settings.site_knowledge_zilliz_token


def test_generic_write_cannot_forge_vl_probe(tmp_path):
    from app.core.db import get_session, init_schema
    from app.core.models import ProviderConnection
    from app.domain.provider_connections.service import ProviderConnectionAdminService
    from app.domain.site_knowledge.vector_profile_contract import (
        SITE_KNOWLEDGE_VECTOR_BASE_URL,
        VL_CONNECTION_ID,
        VL_MODEL,
        VL_PROBE_REVISION,
        VL_PROFILE_ID,
        matches_vl_profile,
    )

    db = _sqlite_url(tmp_path)
    init_schema(db)
    ProviderConnectionAdminService(db, _settings(db)).save_connection(
        {
            "connection_id": VL_CONNECTION_ID,
            "provider_id": "siliconflow",
            "provider_type": "siliconflow",
            "kind": "siliconflow",
            "display_name": "Forged",
            "enabled": True,
            "base_url": SITE_KNOWLEDGE_VECTOR_BASE_URL,
            "capability_ids": ["embedding"],
            "runtime_profile_ids": ["embed.default"],
            "config": {
                "model_id": VL_MODEL,
                "site_knowledge_profile_id": VL_PROFILE_ID,
                "site_knowledge_probe_revision": VL_PROBE_REVISION,
            },
            "credential": "fixture-only",
        }
    )
    with get_session(db) as session:
        row = session.get_one(ProviderConnection, VL_CONNECTION_ID)
        assert not matches_vl_profile(row)
        assert "site_knowledge_probe_revision" not in row.config_json
        assert "site_knowledge_profile_id" not in row.config_json
