"""Offline route regression, not proof of live supplier availability."""
from pathlib import Path

import httpx

from app.adapters.providers.base import ProviderExecutionRequest
from app.adapters.providers.openai import OpenAIProviderAdapter
from app.adapters.providers.registry import build_enabled_connection_provider_adapters
from app.core.config import Settings
from app.core.db import init_schema
from app.domain.provider_connections.service import ProviderConnectionAdminService


def test_deepseek_uses_saved_route_not_sample_or_environment(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("NPCINK_CLOUD_OPENAI_BASE_URL", "https://ignored.invalid/v1")
    database_url = f"sqlite+pysqlite:///{tmp_path / 'deepseek-readiness.sqlite3'}"
    init_schema(database_url)
    settings = Settings(_env_file=None, environment="test", database_url=database_url)
    ProviderConnectionAdminService(database_url, settings).save_connection({
        "connection_id": "deepseek_readiness", "provider_id": "deepseek",
        "kind": "openai_compatible", "display_name": "DeepSeek readiness",
        "base_url": "https://api.deepseek.com/v1", "credential": "synthetic",
        "config": {"model_metadata_overrides": {"deepseek-flash": {
            "endpoint_variant": "responses", "source": "operator", "revision": "fixture",
        }}},
    })
    calls = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, str(request.url)))
        if request.method == "GET":
            return httpx.Response(200, json={"data": [{"id": "deepseek-flash"}]})
        return httpx.Response(200, json={
            "model": "deepseek-flash", "status": "completed", "output_text": "ready",
            "usage": {"input_tokens": 5, "output_tokens": 1},
        })

    adapter = build_enabled_connection_provider_adapters(settings)["deepseek"]
    assert isinstance(adapter, OpenAIProviderAdapter)
    adapter.transport = httpx.MockTransport(respond)
    snapshot = adapter.fetch_catalog()
    assert snapshot.provider_id == "deepseek" and snapshot.display_name == "DeepSeek readiness"
    model, = snapshot.models
    instance, = model.instances
    assert instance.endpoint_variant == "responses"
    result = adapter.execute(ProviderExecutionRequest(
        run_id="run_readiness", site_id="test", ability_name="readiness.smoke",
        profile_id="cloud.text-runtime", execution_kind="text", model_id=model.model_id,
        instance_id=instance.instance_id, endpoint_variant=instance.endpoint_variant,
        trace_id="readiness", input_payload={"input": "check"}, policy={}, timeout_ms=3000,
    ))
    assert result.output["output_text"] == "ready"
    assert (result.tokens_in, result.tokens_out) == (5, 1)
    assert calls == [("GET", "https://api.deepseek.com/v1/models"),
                     ("POST", "https://api.deepseek.com/v1/responses")]
