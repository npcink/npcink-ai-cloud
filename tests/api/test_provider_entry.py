from pathlib import Path

import pytest
from sqlalchemy import select

from app.adapters.providers.registry import build_enabled_connection_provider_adapters
from app.core.db import get_session
from app.core.models import ProviderConnection
from app.domain.provider_connections.service import (
    ProviderConnectionAdminError,
    ProviderConnectionAdminService,
)
from tests.api.service_routes_test_support import _build_client
from tests.conftest import build_internal_headers

BASE = "/internal/admin/v1/provider-connections"
DS = "https://api.deepseek.com/v1"
QW = "https://dashscope.aliyuncs.com/compatible-mode/v1"
SF = "https://api.siliconflow.cn/v1"
COMPAT = "openai_compatible"


@pytest.mark.parametrize(
    "provider,kind,url",
    [
        ("deepseek", COMPAT, DS + "/proxy"),
        ("deepseek", COMPAT, "https://api.deepseek.com.evil/v1"),
        ("deepseek", COMPAT, "https://api.deepseek.com@proxy.invalid/v1"),
        ("deepseek", COMPAT, DS + "?proxy=1"),
        ("deepseek", COMPAT, ""),
        ("deepseek", "litellm", DS),
        ("deepseek", "litellm_gateway", DS),
        ("deepseek", COMPAT, QW),
        ("custom", COMPAT, DS),
        ("qwen", COMPAT, "https://coding.dashscope.aliyuncs.com/v1"),
        ("siliconflow", "siliconflow", "http://api.siliconflow.cn/v1"),
        ("siliconflow", "embedding_provider", "https://proxy.invalid"),
        ("ollama", COMPAT, "http://host.invalid:11434/v1"),
        ("openai", COMPAT, "https://api.openai.com/v1"),
        ("xai", COMPAT, "https://api.x.ai/v1"),
        ("archived", "unlisted_adapter", DS),
        ("router", "openrouter", ""),
        ("vllm", "vllm", DS),
        ("anthropic", "anthropic", "https://api.anthropic.com"),
        ("tei", "tei", "http://localhost:8080"),
        ("kimi", COMPAT, "https://api.moonshot.cn/v1"),
        ("zhipu", COMPAT, "https://open.bigmodel.cn/api/paas/v4"),
        ("doubao", COMPAT, "https://ark.cn-beijing.volces.com/api/v3"),
        ("minimax", "minimax", "https://api.minimaxi.com"),
    ],
)
def test_model_entry_blocks_writes_and_old_rows(tmp_path: Path, provider, kind, url):
    db, client = _build_client(tmp_path)
    settings = client.app.state.services.settings
    service = ProviderConnectionAdminService(db, settings)
    body = dict(
        connection_id="custom_slot",
        provider_id=provider,
        kind=kind,
        provider_type=kind,
        base_url=url,
        credential="synthetic",
    )
    for suffix in ("", "/preview-catalog"):
        response = client.post(
            BASE + suffix,
            headers=build_internal_headers(idempotency_key="entry" + str(len(suffix))),
            json=body,
        )
        assert (
            response.status_code == 400
            and response.json()["error_code"] == "provider_connection.unsupported_provider_kind"
        )
    with pytest.raises(ProviderConnectionAdminError):
        service.save_connection({**body, "enabled": False})
    with get_session(db) as session:
        assert not session.scalar(select(ProviderConnection))
        session.add(
            ProviderConnection(
                connection_id="custom_slot",
                provider_type=kind,
                enabled=True,
                display_name="legacy",
                base_url=url,
                config_json={"provider_id": provider, "kind": kind},
                secret_ciphertext="invalid",
            )
        )
        session.commit()
    assert not build_enabled_connection_provider_adapters(settings, fail_on_credential_error=True)
    with pytest.raises(ProviderConnectionAdminError):
        service.test_connection("custom_slot")
    assert service.list_connections()["connections"][0]["status"] == "unsupported"
    with pytest.raises(ProviderConnectionAdminError):
        service.save_connection({**body, "enabled": False}, operation="update")
    # A blank secret is not permission to change the endpoint or reactivate a legacy row.
    for patch in ({"base_url": "https://different.example.test/v1"}, {"enabled": True}):
        with pytest.raises(ProviderConnectionAdminError):
            service.save_connection(
                {**body, "enabled": False, "credential": "", **patch}, operation="update"
            )
    with get_session(db) as session:
        legacy = session.get(ProviderConnection, "custom_slot")
        assert legacy.enabled and legacy.base_url == url and legacy.secret_ciphertext == "invalid"
    disabled = service.save_connection(
        {**body, "enabled": False, "credential": "", "display_name": "overwrite"},
        operation="update",
    )
    with get_session(db) as session:
        row = session.get(ProviderConnection, "custom_slot")
        assert row.display_name == "legacy" and row.secret_ciphertext is None
        assert row.config_json == {"provider_id": provider, "kind": kind}
    assert disabled["status"] == "disabled" and not disabled["configured"]


def test_presets_drive_real_registry(tmp_path: Path):
    db, client = _build_client(tmp_path)
    settings = client.app.state.services.settings
    service = ProviderConnectionAdminService(db, settings)

    def presets():
        return client.get(
            "/internal/admin/v1/ai-resources", headers=build_internal_headers()
        ).json()["data"]["model_presets"]

    rows = presets()
    assert [(r["id"], r["kind"], r["base_url"]) for r in rows] == [
        ("deepseek", COMPAT, DS),
        ("qwen", COMPAT, QW),
        ("siliconflow", "siliconflow", SF),
        ("ollama", COMPAT, "http://localhost:11434/v1"),
    ]
    for item in rows:
        service.save_connection(
            dict(
                connection_id="slot_" + item["id"],
                provider_id=item["id"],
                kind=item["kind"],
                base_url=item["base_url"] + "/",
                credential="synthetic",
            )
        )
    assert set(build_enabled_connection_provider_adapters(settings)) == {r["id"] for r in rows}
    settings.environment = "production"
    assert presets() == rows[:-1]
    assert set(build_enabled_connection_provider_adapters(settings)) == {r["id"] for r in rows[:-1]}


def test_cannot_reuse_saved_key_at_another_official_provider(tmp_path: Path):
    db, client = _build_client(tmp_path)
    service = ProviderConnectionAdminService(db, client.app.state.services.settings)
    slot = dict(connection_id="primary", kind=COMPAT)
    service.save_connection(dict(slot, provider_id="deepseek", base_url=DS, credential="mock"))
    change = dict(slot, provider_id="qwen", base_url=QW)
    for action in (service.preview_catalog, service.save_connection):
        with pytest.raises(ProviderConnectionAdminError) as error:
            action(change)
        assert error.value.error_code == "provider_connection.unsupported_provider_kind"
    assert service.list_connections()["connections"][0]["provider_id"] == "deepseek"
