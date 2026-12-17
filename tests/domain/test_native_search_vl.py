import json

import httpx
import pytest

from app.adapters.providers.base import ProviderExecutionError, ProviderExecutionRequest
from app.adapters.providers.siliconflow import VL_MODEL, SiliconFlowProviderAdapter


def row(index=0, x=2):
    return {"index": index, "embedding": [x] + [0.0] * 4095}


def execute(payload, source="sample", *, extra=None):
    sent = []

    def reply(request):
        sent.append(json.loads(request.content))
        assert request.url.path == "/v1/embeddings"
        return httpx.Response(200, json=payload)

    adapter = SiliconFlowProviderAdapter(api_key="fixture", transport=httpx.MockTransport(reply))
    try:
        return adapter.execute(
            ProviderExecutionRequest(
                run_id="run",
                site_id="site",
                ability_name="npcink-cloud/site-knowledge-search",
                profile_id="site-knowledge.managed",
                execution_kind="embedding",
                model_id=VL_MODEL,
                instance_id="slot",
                endpoint_variant="embeddings",
                trace_id="trace",
                input_payload={"text": source, **(extra or {})},
                policy={},
                timeout_ms=1000,
            )
        )
    finally:
        assert sent == (
            [{"model": VL_MODEL, "input": source}] if isinstance(source, str) and not extra else []
        )


def test_vl_no_implicit_batch():
    with pytest.raises(ProviderExecutionError, match="one text input"):
        execute({}, ["first", "second"])
    with pytest.raises(ProviderExecutionError, match="one text input"):
        execute({}, extra={"image_base64": "not-a-text-request"})


@pytest.mark.parametrize(
    "bad",
    [
        {"model": "wrong", "data": [row()]},
        {"data": [row()]},
        *(
            {"model": VL_MODEL, "data": rows}
            for rows in (
                [],
                [row(), row()],
                [row(i % 8) for i in range(12)],
                [row(1)],
                [row(False)],
                [{"embedding": row()["embedding"]}],
                [{"index": 0, "embedding": [1]}],
                [row(x=False)],
                [row(x=0)],
                [row(x="1")],
                [row(x=10**400)],
            )
        ),
    ],
)
def test_invalid_vl_response_never_uses_first_row(bad):
    with pytest.raises(ProviderExecutionError) as error:
        execute(bad)
    assert error.value.error_code == "provider.output_contract_invalid"
    assert not error.value.retryable


@pytest.mark.parametrize(
    "usage",
    [
        None,
        {},
        {"prompt_tokens": True},
        {"prompt_tokens": 2, "total_tokens": 3},
        {"prompt_tokens": 2, "completion_tokens": 1},
    ],
)
def test_vl_unknown_usage_is_not_repaired(usage):
    result = execute({"model": VL_MODEL, "data": [row()], "usage": usage})
    assert result.reported_usage is None and result.tokens_in == result.tokens_out == 0


def test_vl_single_input_normalized_without_legacy_estimate():
    result = execute(
        {"model": VL_MODEL, "data": [row()], "usage": {"prompt_tokens": 2, "total_tokens": 2}}
    )
    assert result.output["embedding"] == [1.0] + [0.0] * 4095
    assert result.reported_usage.total_input_tokens == 2
    assert result.tokens_out == 0 and not result.cost_estimate_mode
