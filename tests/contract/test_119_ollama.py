"""M5 only: real Cloud candidate execution, simulated M4 boundary, no sockets."""

from __future__ import annotations

import json
import socket

import httpx
import pytest

from app.adapters.providers.openai import OpenAIProviderAdapter
from app.adapters.providers.registry import build_provider_adapter_from_connection
from app.adapters.repositories.runtime_repository import RuntimeRepository
from app.core.config import Settings
from app.core.db import get_session
from app.core.models import ProviderConnection
from app.domain.provider_connections.model_allowlist import (
    provider_model_allowlist_from_connections,
)
from tests.domain.test_runtime_provider_execution import (
    Candidate,
    RecordingRunController,
    SequenceProvider,
    create_run,
    execute_chain,
    execution_service,
)
from tests.domain.test_runtime_provider_execution import (
    database_url as database_url,
)

PROVIDER = "ollama-m4"
MODEL = "qwen3-vl:2b-instruct"
CATALOG_ID = f"{PROVIDER}/{MODEL}"
BASE = "http://host.docker.internal:11434/v1"
PROMPT = "为这段合成文字写一个简短标题：春天的花园。"


@pytest.fixture
def connection() -> ProviderConnection:
    return ProviderConnection(
        connection_id=PROVIDER,
        provider_type="openai_compatible",
        enabled=True,
        source_role="execution_source",
        base_url=BASE,
        config_json={"kind": "openai_compatible", "secretless": True, "model_ids": [MODEL]},
    )


def test_candidate_catalog_only_allows_namespaced_target(connection: ProviderConnection) -> None:
    allowed = provider_model_allowlist_from_connections([connection])
    assert allowed.enforced
    assert allowed.allowed_model_ids_by_provider == {PROVIDER: {CATALOG_ID}}
    assert allowed.allows(provider_id=PROVIDER, model_id=CATALOG_ID)
    assert not allowed.allows(provider_id=PROVIDER, model_id=f"{PROVIDER}/qwen3-vl:2b")
    assert not allowed.allows(provider_id="other", model_id=CATALOG_ID)


def permitted(request: httpx.Request) -> bool:
    # Proposed wire contract only, NOT a deployed access control. Check the exact
    # synthetic payload rather than implementing a second general-purpose proxy.
    return (
        request.method == "POST"
        and request.url == httpx.URL(f"{BASE}/responses")
        and request.headers.get("content-type") == "application/json"
        and "authorization" not in request.headers
        and json.loads(request.content)
        == {
            "model": MODEL,
            "input": PROMPT,
            "max_output_tokens": 32,
        }
    )


@pytest.mark.parametrize(
    ("case", "error"),
    [
        ("text", None),
        ("wrong-label", "provider.access_denied"),
        ("legacy-chat", "provider.budget_configuration_missing"),
        ("native-chat", "provider.budget_configuration_missing"),
        ("missing-quote", "provider.budget_configuration_missing"),
        ("image", "runtime.text_media_not_allowed"),
        ("disconnect", "provider.network_error"),
        ("timeout", "provider.timeout"),
        ("unavailable", "provider.upstream_unavailable"),
        ("compatibility", "provider.invalid_request"),
    ],
)
def test_candidate_single_text_attempt(
    database_url: str,
    connection: ProviderConnection,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
    error: str | None,
) -> None:
    def deny_network(*args, **kwargs):
        pytest.fail("offline test tried to open a connection or resolve a host")

    monkeypatch.setattr(socket, "getaddrinfo", deny_network)
    monkeypatch.setattr(socket.socket, "connect", deny_network)
    attempts: list[httpx.Request] = []
    accepted: list[httpx.Request] = []

    def boundary(request: httpx.Request) -> httpx.Response:
        attempts.append(request)
        if not permitted(request):
            return httpx.Response(403, json={"error": {"message": "outside text contract"}})
        accepted.append(request)
        if case == "disconnect":
            raise httpx.ConnectError("offline", request=request)
        if case == "timeout":
            raise httpx.ReadTimeout("offline", request=request)
        if case == "unavailable":
            return httpx.Response(503, json={"error": {"message": "unavailable"}})
        if case == "compatibility":
            return httpx.Response(
                400, json={"error": {"message": "temperature: only 1 is allowed"}}
            )
        return httpx.Response(
            200,
            json={
                "model": MODEL,
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "role": "assistant",
                        "content": [{"type": "output_text", "text": "春日花园"}],
                    }
                ],
                "usage": {"input_tokens": 12, "output_tokens": 4},
            },
        )

    settings = Settings(_env_file=None, environment="development", database_url=database_url)
    adapter = build_provider_adapter_from_connection(settings, connection)
    assert isinstance(adapter, OpenAIProviderAdapter)
    adapter.transport = httpx.MockTransport(boundary)
    backup = SequenceProvider("other", [])  # Any attempted fallback raises immediately.
    service = execution_service(
        providers={PROVIDER: adapter, "other": backup},
        controller=RecordingRunController(),
    )
    # Inject stale candidates after catalog selection to exercise both checks.
    model = f"{PROVIDER}/qwen3-vl:2b" if case == "wrong-label" else CATALOG_ID
    variant = {
        "legacy-chat": "chat_completions",
        "native-chat": "ollama_chat",
    }.get(case, "responses")
    payload = {"input": PROMPT, "max_tokens": 32}
    if case == "image":
        image = {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}}
        payload["messages"] = [{"role": "user", "content": [image]}]
    with get_session(database_url) as session:
        repo = RuntimeRepository(session)
        run = create_run(
            repo,
            run_id=f"offline-{case}",
            policy={
                "allow_fallback": False,
                "max_retries": 0,
                "execution_contract": {"single_provider_attempt": True},
            },
        )
        candidates = [
            Candidate(PROVIDER, model, "local", variant),
            Candidate("other", "other/model", "backup"),
        ]
        args = dict(repository=repo, run=run, input_payload=payload, candidates=candidates)
        if case == "missing-quote":
            service.execute_candidate_chain(**args)
        else:
            # Use the same synthetic frozen CNY quote and caps as the runtime suite.
            execute_chain(service, **args)
        assert backup.attempts == []
        if error in {"provider.budget_configuration_missing", "runtime.text_media_not_allowed"}:
            assert (run.status, run.error_code) == ("failed", error)
            assert not attempts and not accepted and not repo.list_provider_calls(run.run_id)
            return
        [wire] = attempts
        assert wire.url.path == "/v1/responses"
        body = json.loads(wire.content)
        assert body["model"] == model.removeprefix(f"{PROVIDER}/")
        assert len(accepted) == (0 if error == "provider.access_denied" else 1)
        [call] = repo.list_provider_calls(run.run_id)
        assert (call.provider_id, call.model_id, call.retry_count) == (PROVIDER, model, 0)
        assert call.fallback_used is False and call.error_code == error
        if error:
            assert run.status == "failed" and run.error_code == error
        else:
            assert run.status == "succeeded" and run.result_json["output_text"] == "春日花园"
            assert (call.tokens_in, call.tokens_out) == (12, 4)
