"""M4 forced command: one strictly bounded HTTP request on SSH standard IO."""

import base64
import fcntl
import http.client
import json
import math
import os
import signal
import struct
import sys
from pathlib import Path

MODEL = "qwen3-vl:2b-instruct"
DIGEST = "afc393e3572c07db0bc84aa460d928a16c75f3fbb9ca9e0dccc4fbd2dafb573e"


EMBED = "qwen3-embedding:0.6b"
RANK = "npcink-qwen3-reranker:0.6b-int8"
PINS = {
    EMBED: "ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d",
    RANK: "6b7b233f25e4a067a8bbf31d21b7f4e978b0edb9fa51a2e326bff9a5c4bb993a",
}
ROUTES = {b"responses": MODEL, b"embeddings": EMBED, b"rerank": RANK, b"vision": MODEL}


def text(value, limit=2048):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError
    return value


def parse(stream):
    line = stream.readline(256)
    op = next((k for k in ROUTES if line == b"POST /v1/" + k + b" HTTP/1.1\r\n"), None)
    if not op:
        raise ValueError
    headers = {}
    for _ in range(16):
        line = stream.readline(1024)
        if line == b"\r\n":
            break
        k, sep, v = line.partition(b":")
        k = k.lower()
        if (
            not sep
            or k in headers
            or k
            not in {
                b"host",
                b"connection",
                b"accept",
                b"user-agent",
                b"content-type",
                b"content-length",
                b"accept-encoding",
            }
        ):
            raise ValueError
        headers[k] = v.strip()
    else:
        raise ValueError
    size = int(headers[b"content-length"])
    if headers[b"content-type"] != b"application/json" or not 1 <= size <= (
        524288 if op == b"vision" else 8192
    ):
        raise ValueError
    body = stream.read(size)
    if len(body) != size:
        raise ValueError
    obj = json.loads(body)
    if not isinstance(obj, dict) or obj.get("model") != ROUTES[op]:
        raise ValueError
    if op == b"embeddings" and set(obj) == {"model", "input"}:
        text(obj["input"])
    elif op == b"rerank" and set(obj) == {"model", "query", "documents"}:
        docs = obj["documents"]
        if not isinstance(docs, list) or not 1 <= len(docs) <= 4:
            raise ValueError
        for item in [text(obj["query"], 512), *docs]:
            if "<|" in text(item, 1024):
                raise ValueError
    elif op == b"vision" and set(obj) == {"model", "input", "image_png"}:
        text(obj["input"], 512)
        raw = base64.b64decode(text(obj["image_png"], 510000), validate=True)
        if (
            len(raw) < 45
            or raw[:16] != b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
            or not all(1 <= n <= 1024 for n in struct.unpack(">II", raw[16:24]))
            or not raw.endswith(b"IEND\xaeB`\x82")
        ):
            raise ValueError
    elif op == b"responses" and set(obj) == {"model", "input", "max_output_tokens"}:
        text(obj["input"])
        limit = obj["max_output_tokens"]
        if type(limit) is not int or not 1 <= limit <= 256:
            raise ValueError
    else:
        raise ValueError
    return op, obj


def infer(op, obj):
    model = obj["model"]

    def call(path, **params):
        result = local(path, json.dumps({"model": model, **params}).encode())
        if not isinstance(result, dict) or result.get("model") != model:
            raise RuntimeError
        return result

    if op == b"embeddings":
        vectors = call("/api/embed", input=obj["input"], truncate=False).get("embeddings")
        if (
            not isinstance(vectors, list)
            or len(vectors) != 1
            or not isinstance(vectors[0], list)
            or len(vectors[0]) != 1024
            or not all(type(v) in (float, int) and math.isfinite(v) for v in vectors[0])
        ):
            raise RuntimeError
        return {
            "model": model,
            "object": "list",
            "data": [{"index": 0, "object": "embedding", "embedding": vectors[0]}],
        }
    if op == b"rerank":
        rows = []
        for i, doc in enumerate(obj["documents"]):
            prompt = (
                "<|im_start|>system\nJudge whether the Document meets the requirements based on "
                "the Query and the Instruct provided. Note that the answer can only "
                'be "yes" or "no".<|im_end|>\n'
                "<|im_start|>user\n<Instruct>: Given a web search query, retrieve "
                "relevant passages that answer the query\n"
                f"<Query>: {obj['query']}\n<Document>: {doc}<|im_end|>\n"
                "<|im_start|>assistant\n<think>\n\n</think>\n\n"
            )
            result = call(
                "/api/generate",
                raw=True,
                prompt=prompt,
                stream=False,
                options={"temperature": 0, "num_predict": 1},
            )
            answer = str(result.get("response", "")).strip().lower()
            if not result.get("done") or answer not in ("yes", "no"):
                raise RuntimeError
            rows.append({"index": i, "relevant": answer == "yes"})
        return {"model": model, "results": sorted(rows, key=lambda r: not r["relevant"])}
    if op == b"vision":
        result = call(
            "/api/chat",
            messages=[{"role": "user", "content": obj["input"], "images": [obj["image_png"]]}],
            stream=False,
            options={"num_predict": 128, "temperature": 0},
        )
        if not result.get("done") or result.get("done_reason") == "length":
            raise RuntimeError
        return {"model": model, "text": text(result["message"]["content"], 4096)}
    result = local("/v1/responses", json.dumps(obj).encode())
    if result.get("model") != MODEL or result.get("status") != "completed":
        raise RuntimeError
    return result


def local(path, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", 11434, timeout=45)
    try:
        conn.request("POST" if body else "GET", path, body, {"Content-Type": "application/json"})
        response = conn.getresponse()
        data = response.read(262145)
        if response.status != 200 or len(data) > 262144:
            raise ValueError
        return json.loads(data)
    finally:
        conn.close()


def handle(stream):
    if os.getenv("SSH_ORIGINAL_COMMAND") != "npcink-model-v1":
        return 403, {}
    # The health probe is the only non-inference operation. Never forward a client URL.
    health = stream.peek(1)[:1] == b"G"
    if health:
        if stream.readline(256) != b"GET /healthz HTTP/1.1\r\n":
            return 403, {}
        for _ in range(16):
            if stream.readline(1024) == b"\r\n":
                break
        else:
            return 403, {}
        model = MODEL
    else:
        op, obj = parse(stream)
        model = obj["model"]
    with Path(__file__).with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if not any(
            m["name"] == model and m["digest"] == PINS.get(model, DIGEST)
            for m in local("/api/tags")["models"]
        ):
            return 503, {}
        if health:
            return 200, {"ready": True}
        try:
            return 200, infer(op, obj)
        except (ValueError, TypeError, KeyError, RuntimeError):
            return 502, {}


def main():
    signal.alarm(55)
    os.umask(0o077)
    try:
        status, result = handle(sys.stdin.buffer)
    except (ValueError, KeyError, TypeError):
        status, result = 403, {}
    except Exception:
        status, result = 503, {}
    payload = json.dumps(result).encode()
    head = (
        f"HTTP/1.1 {status} {http.client.responses[status]}\r\nContent-Type: application/json\r\n"
        f"Content-Length: {len(payload)}\r\nConnection: close\r\n\r\n"
    )
    sys.stdout.buffer.write(head.encode() + payload)


if __name__ == "__main__":
    main()
