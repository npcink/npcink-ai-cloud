"""Isolated 119 smoke only. No shared database, provider configuration or credentials."""

import sys

import httpx
from fixture import (
    Candidate,
    RecordingRunController,
    RecordingUsageRecorder,
    SequenceProvider,
    create_run,
    execute_chain,
    execution_service,
)

from app.adapters.providers.registry import build_provider_adapter_from_connection
from app.adapters.repositories.runtime_repository import RuntimeRepository
from app.core.config import Settings
from app.core.db import get_session, init_schema
from app.core.models import ProviderConnection, Site
from app.domain.provider_connections.admission import connection_allowed
from app.domain.wordpress_ai_connector.contracts import validate_wordpress_operation_contract
from app.domain.wordpress_ai_connector.runtime import WordPressOperationRuntime

if not __debug__:
    raise RuntimeError("Smoke checks require assertions")
phase = sys.argv[1]
standalone = len(sys.argv) == 2
if standalone:
    target, ability = "ollama/qwen2.5:0.5b", "synthetic"
else:
    target, ability = sys.argv[2:]
    assert ability in ("ai/title-generation", "ai/excerpt-generation")
assert phase in ("up", "down") and target == "ollama/qwen2.5:0.5b"
provider, model = target.split("/")
base = "http://127.0.0.1:11434/v1"
assert connection_allowed("development", provider, "openai_compatible", base)
connector = WordPressOperationRuntime()
if standalone:
    payload = {"input": "为这段合成文字写一个简短标题：春天的花园。", "max_tokens": 32}
else:
    request = {
        "source_text": "<content>春天到了，社区花园开放了。居民种下了向日葵。</content>",
        "max_tokens": 32,
    }
    instruction = sys.stdin.read(4097).strip()
    assert 0 < len(instruction) <= 4096
    request["system_instruction"] = instruction
    operation = validate_wordpress_operation_contract(
        {
            "contract_version": "wordpress_operation.v1",
            "task": "text_generation",
            "request": request,
        }
    )
    payload = connector.build_provider_input({"operation_contract": operation})
if phase == "up":
    response = httpx.post(
        "http://127.0.0.1:11434/api/generate",
        json={
            "model": model,
            "prompt": "Hi",
            "stream": False,
            "options": {"num_thread": 1, "num_predict": 2, "num_ctx": 2048},
        },
        timeout=12,
        trust_env=False,
    )
    response.raise_for_status()
    assert response.json()["done"]
url = "sqlite+pysqlite:////tmp/probe.sqlite"
init_schema(url)
with get_session(url) as session:
    session.add(Site(site_id="site_alpha", name="Synthetic", status="active"))
    c = ProviderConnection(
        display_name="Smoke",
        status="ready",
        connection_id=provider,
        provider_type="openai_compatible",
        enabled=True,
        source_role="execution_source",
        base_url=base,
        config_json={"kind": "openai_compatible", "secretless": True, "model_ids": [model]},
    )
    session.add(c)
    session.commit()
    adapter = build_provider_adapter_from_connection(
        Settings(_env_file=None, environment="development", database_url=url), c
    )
    assert adapter is not None
    backup = SequenceProvider("other", [])
    usage = RecordingUsageRecorder()
    service = execution_service(
        providers={"ollama": adapter, "other": backup},
        controller=RecordingRunController(),
        usage_recorder=usage,
    )
    repo = RuntimeRepository(session)
    run = create_run(
        repo,
        run_id="smoke",
        policy={
            "allow_fallback": False,
            "max_retries": 0,
            "execution_contract": {"single_provider_attempt": True},
        },
    )
    execute_chain(
        service,
        repository=repo,
        run=run,
        input_payload=payload,
        candidates=[
            Candidate(provider, target, "local", context_window=2048),
            Candidate("other", "other/model", "backup"),
        ],
    )
    calls = repo.list_provider_calls(run.run_id)
    print(run.status, run.error_code, len(calls), usage.amounts)
    [call] = calls
    print(call.model_id, call.tokens_in, call.tokens_out, call.fallback_used, call.retry_count)
    assert not backup.attempts and not call.fallback_used and not call.retry_count
    if phase == "up":
        result = run.result_json
        if not standalone:
            result = connector.normalize_provider_output(result, input_payload=payload)
        assert (
            run.status == "succeeded"
            and result["output_text"].strip()
            and call.tokens_in > 0
            and call.tokens_out > 0
            and usage.amounts == [0]
        )
    else:
        assert run.status == "failed" and run.error_code == "provider.network_error"
    assert call.model_id == target
    print(ability, phase, "PASS")
