"""Development only: a single Responses turn over stdio, never a runtime endpoint."""

import json
import sys
from uuid import uuid4

import httpx

from app.adapters.providers.base import ProviderExecutionRequest
from app.adapters.providers.openai import OpenAIProviderAdapter


class LoopbackTransport(httpx.HTTPTransport):
    """Allow only one real local POST. No retries, proxies, or remote fallback."""

    sent = False

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        if (
            self.sent
            or request.method != "POST"
            or str(request.url) != "http://127.0.0.1:11489/v1/responses"
        ):
            raise RuntimeError("Outside probe budget")
        self.sent = True
        return super().handle_request(request)


def main() -> None:
    raw = sys.stdin.buffer.read(8193)
    if len(raw) > 8192:
        raise ValueError("Oversized probe")
    payload = json.loads(raw)
    if (
        set(payload) != {"input", "tools"}
        or len(payload["input"]) not in (2, 4)
        or len(payload["tools"]) != 1
        or payload["tools"][0]["type"] != "function"
        or payload["tools"][0]["name"] != "wpab__probe__read-code"
    ):
        raise ValueError("Unexpected probe shape")
    transport = LoopbackTransport(retries=0, trust_env=False)
    adapter = OpenAIProviderAdapter(
        base_url="http://127.0.0.1:11489/v1",
        allow_http_without_api_key=True,
        allow_sample_execution=False,
        transport=transport,
    )
    result = adapter.execute(
        ProviderExecutionRequest(
            run_id=str(uuid4()),
            trace_id=str(uuid4()),
            site_id="fixture",
            ability_name="probe/read-code",
            profile_id="fixture",
            execution_kind="text",
            model_id="qwen2.5:3b",
            instance_id="loopback",
            endpoint_variant="responses",
            input_payload={**payload, "temperature": 0, "max_output_tokens": 128},
            policy={},
            timeout_ms=60000,
        )
    )
    if not transport.sent or result.output.get("response_status") != "completed":
        raise ValueError("No completed local response")
    print(
        json.dumps(
            {
                "calls": result.output.get("tool_calls", []),
                "text": result.output["output_text"],
                "finish": result.finish_reason,
                "usage": [result.tokens_in, result.tokens_out],
            }
        )
    )


if __name__ == "__main__":
    main()
