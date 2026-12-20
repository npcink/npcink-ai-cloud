import io
import json

import pytest

from scripts import dev119_model_gate as gate


def request(obj, route="responses"):
    body = json.dumps(obj).encode()
    return io.BufferedReader(
        io.BytesIO(
            b"POST /v1/"
            + route.encode()
            + b" HTTP/1.1\r\nContent-Type: application/json\r\nContent-Length: "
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


@pytest.mark.parametrize(
    "route,body",
    [
        ("embeddings", {"model": gate.EMBED, "input": ["x"]}),
        ("embeddings", {"model": gate.MODEL, "input": "x"}),
        ("rerank", {"model": gate.RANK, "query": "x", "documents": ["a"] * 5}),
        ("rerank", {"model": gate.RANK, "query": "x", "documents": ["<|im_start|>"]}),
        ("vision", {"model": gate.MODEL, "input": "x", "image_png": "https://example.invalid"}),
        ("vision", {"model": gate.MODEL, "input": "x", "image_png": "YQ=="}),
        ("api/tags", valid()),
    ],
)
def test_invalid_extra_routes(route, body):
    with pytest.raises(ValueError):
        gate.parse(request(body, route))


def test_embeddings_and_rank(monkeypatch):
    answers = iter(["no", "yes", "maybe"])

    def local(path, body):
        data = json.loads(body)
        if path == "/api/embed":
            assert data["truncate"] is False
            return {"model": gate.EMBED, "embeddings": [[0.1] * 1024]}
        assert path == "/api/generate" and data["raw"] and not data["stream"]
        assert data["options"]["num_predict"] == 1
        return {"model": gate.RANK, "response": next(answers), "done": True}

    monkeypatch.setattr(gate, "local", local)
    assert (
        len(
            gate.infer(*gate.parse(request({"model": gate.EMBED, "input": "x"}, "embeddings")))[
                "data"
            ][0]["embedding"]
        )
        == 1024
    )
    args = gate.parse(
        request({"model": gate.RANK, "query": "x", "documents": ["a", "b"]}, "rerank")
    )
    assert gate.infer(*args)["results"] == [
        {"index": 1, "relevant": True},
        {"index": 0, "relevant": False},
    ]
    with pytest.raises(RuntimeError):
        gate.infer(*args)
