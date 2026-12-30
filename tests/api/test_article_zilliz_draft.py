from pathlib import Path

from sqlalchemy import select

from app.core.db import get_session
from app.core.models import ProviderConnection, ServiceAuditEvent, ServiceSetting
from app.domain.site_knowledge.vector_profile import ARTICLE_DRAFT
from tests.api.service_routes_test_support import _build_client
from tests.conftest import build_internal_headers


def test_inactive_article_connection(tmp_path: Path) -> None:
    db, client = _build_client(tmp_path)
    path = "/internal/admin/v1/site-knowledge-vector-profile/vector-store"
    endpoint = "https://example.zillizcloud.com"
    token = "test-draft-only"
    body = {"mode": "article_draft", "endpoint": endpoint, "token": token}
    assert client.put(path, json=body).status_code != 200
    for idx, (change, expected) in enumerate(
        [
            ({"endpoint": "https://example.org"}, 400),
            ({"endpoint": endpoint + "?secret=bad"}, 400),
            ({"token": None}, 400),
            ({}, 200),
            ({"token": None}, 200),
            ({"endpoint": "https://other.zillizcloud.com", "token": None}, 400),
        ]
    ):
        response = client.put(
            path,
            headers=build_internal_headers(idempotency_key=f"article-draft-{idx}"),
            json={**body, **change},
        )
        assert response.status_code == expected, response.text
        assert token not in response.text
        if expected == 200:
            data = response.json()["data"]
            assert data["article_draft"] == {"endpoint": endpoint, "token_configured": True}
            assert data["runtime"]["backend"] == "postgres_json"
            assert "vector_store" not in data and "provider" not in data
            assert data["receipt"]["event_kind"].endswith(".article_draft.save")
    read = client.get(path.removesuffix("/vector-store"), headers=build_internal_headers())
    assert read.status_code == 200 and token not in read.text
    assert read.json()["data"]["article_draft"] == {"endpoint": endpoint, "token_configured": True}
    with get_session(db) as session:
        row = session.get(ServiceSetting, ARTICLE_DRAFT)
        assert (
            row
            and not row.enabled
            and row.status == "draft"
            and row.config_json == {"endpoint": endpoint}
        )
        assert row.secret_ciphertext_json and token not in str(row.secret_ciphertext_json)
        assert not session.get(ProviderConnection, ARTICLE_DRAFT)
        assert not session.get(ProviderConnection, "site_knowledge_vector_zilliz")
        audits = session.scalars(
            select(ServiceAuditEvent).where(
                ServiceAuditEvent.event_kind == "site_knowledge_vector_profile.article_draft.save"
            )
        ).all()
        assert len(audits) == 6
        assert all(
            token not in str(a.payload_json) and not a.payload_json["model_id"] for a in audits
        )


def test_article_draft_does_not_replace_legacy_store(tmp_path: Path) -> None:
    db, client = _build_client(tmp_path)
    with get_session(db) as session:
        session.add(
            ProviderConnection(
                connection_id="site_knowledge_vector_zilliz",
                provider_type="vector_store_provider",
                display_name="Legacy",
                enabled=False,
            )
        )
        session.commit()
    response = client.put(
        "/internal/admin/v1/site-knowledge-vector-profile/vector-store",
        headers=build_internal_headers(idempotency_key="article-draft-conflict"),
        json={
            "mode": "article_draft",
            "endpoint": "https://example.zillizcloud.com",
            "token": "test",
        },
    )
    assert response.status_code == 200
    with get_session(db) as session:
        assert session.get(ServiceSetting, ARTICLE_DRAFT)
        assert not session.get(ProviderConnection, "site_knowledge_vector_zilliz").enabled


def test_draft_identity_conflict_never_selects_legacy(tmp_path: Path) -> None:
    db, client = _build_client(tmp_path)
    with get_session(db) as session:
        session.add(ServiceSetting(setting_id=ARTICLE_DRAFT, setting_kind="other", enabled=True))
        session.commit()
    path = "/internal/admin/v1/site-knowledge-vector-profile"
    assert client.get(path, headers=build_internal_headers()).status_code == 409
    assert (
        client.put(
            path + "/vector-store",
            headers=build_internal_headers(idempotency_key="identity-conflict"),
            json={
                "mode": "article_draft",
                "endpoint": "https://example.zillizcloud.com",
                "token": "mock",
            },
        ).status_code
        == 409
    )


def test_draft_is_not_a_runtime_provider(tmp_path: Path) -> None:
    import pytest

    from app.domain.provider_connections.runtime_settings import (
        apply_provider_connection_runtime_settings,
    )
    from app.domain.site_knowledge.vector_profile import (
        SiteKnowledgeVectorProfileAdminError,
        SiteKnowledgeVectorProfileAdminService,
    )
    from tests.api.service_routes_test_support import SERVICE_SETTINGS_KEY_ID, SERVICE_SETTINGS_ROOT
    from tests.domain.test_site_knowledge_vector_profile import _settings

    db, _ = _build_client(tmp_path)
    settings = _settings(db).model_copy(
        update={
            "service_settings_secret": SERVICE_SETTINGS_ROOT,
            "service_settings_encryption_key_id": SERVICE_SETTINGS_KEY_ID,
            "image_source_provider": "unsplash",
            "site_knowledge_embedding_provider": "siliconflow",
            "site_knowledge_embedding_dimensions": 4096,
        }
    )
    with get_session(db) as session:
        assert not session.scalar(select(ProviderConnection))
    uri = "https://example.zillizcloud.com"
    with pytest.raises(SiteKnowledgeVectorProfileAdminError) as error:
        SiteKnowledgeVectorProfileAdminService(
            db, settings.model_copy(update={"environment": "production"})
        ).save_article_draft(uri, "mock")
    assert error.value.status_code == 409

    # A development Zilliz backend may keep an inactive draft for the future
    # production connection, but the draft must not become runtime credentials.
    draft_settings = settings.model_copy(update={"site_knowledge_vector_backend": "zilliz_cloud"})
    SiteKnowledgeVectorProfileAdminService(db, draft_settings).save_article_draft(uri, "mock")
    with get_session(db) as session:
        draft = session.get(ServiceSetting, ARTICLE_DRAFT)
        assert draft and not draft.enabled and draft.status == "draft"
        assert not session.scalar(select(ProviderConnection))
    service = SiteKnowledgeVectorProfileAdminService(db, settings)
    before = settings.model_copy(deep=True)
    apply_provider_connection_runtime_settings(before)
    service.save_article_draft(uri, "mock")
    after = settings.model_copy(deep=True)
    apply_provider_connection_runtime_settings(after)
    assert after == before
    assert (
        after.image_source_provider == "unsplash"
        and after.site_knowledge_embedding_provider == "siliconflow"
    )
    with get_session(db) as session:
        assert not session.scalar(select(ProviderConnection))
