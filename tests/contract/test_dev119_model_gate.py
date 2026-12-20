import io
import json

import pytest

from scripts import dev119_model_gate as gate


def request(obj):
    body = json.dumps(obj).encode()
    return io.BufferedReader(
        io.BytesIO(
            b"POST /v1/responses HTTP/1.1\r\nContent-Type: application/json\r\nContent-Length: "
            + str(len(body)).encode()
            + b"\r\n\r\n"
            + body
        )
    )


def valid():
    return {"model": gate.MODEL, "input": "合成文本", "max_output_tokens": 32}


@pytest.mark.parametrize(
    "bad",
    [
        {"input": []},
        {"input": " "},
        {"input": "x" * 2049},
        {"model": "other"},
        {"tools": []},
        {"stream": True},
        {"max_output_tokens": True},
        {"max_output_tokens": 257},
        {"max_output_tokens": 0},
    ],
)
def test_reject(bad):
    with pytest.raises(ValueError):
        gate.parse(request(valid() | bad))


def test_only_pinned_local(monkeypatch, tmp_path):
    calls = []

    def local(path, body=None):
        calls.append(path)
        if path == "/api/tags":
            return {"models": [{"name": gate.MODEL, "digest": gate.DIGEST}]}
        assert json.loads(body) == valid()
        return {"model": gate.MODEL, "status": "completed"}

    monkeypatch.setattr(gate, "__file__", str(tmp_path / "gate.py"))
    monkeypatch.setattr(gate, "local", local)
    monkeypatch.setenv("SSH_ORIGINAL_COMMAND", "wrong")
    assert gate.handle(request(valid()))[0] == 403
    monkeypatch.setenv("SSH_ORIGINAL_COMMAND", "npcink-model-v1")
    assert gate.handle(request(valid()))[0] == 200
    assert calls == ["/api/tags", "/v1/responses"]
    monkeypatch.setattr(gate, "DIGEST", "wrong")
    monkeypatch.setattr(
        gate, "local", lambda path: {"models": [{"name": gate.MODEL, "digest": "old"}]}
    )
    assert gate.handle(request(valid()))[0] == 503
