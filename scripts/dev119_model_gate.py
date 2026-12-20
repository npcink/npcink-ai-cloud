"""M4 forced command: one strictly bounded HTTP request on SSH standard IO."""

import fcntl
import http.client
import json
import os
import signal
import sys
from pathlib import Path

MODEL = "qwen3-vl:2b-instruct"
DIGEST = "afc393e3572c07db0bc84aa460d928a16c75f3fbb9ca9e0dccc4fbd2dafb573e"


def parse(stream):
    if stream.readline(256) != b"POST /v1/responses HTTP/1.1\r\n":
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
    if headers[b"content-type"] != b"application/json" or not 1 <= size <= 8192:
        raise ValueError
    body = stream.read(size)
    if len(body) != size:
        raise ValueError
    obj = json.loads(body)
    if not isinstance(obj, dict) or set(obj) != {"model", "input", "max_output_tokens"}:
        raise ValueError
    text, limit = obj["input"], obj["max_output_tokens"]
    if (
        obj["model"] != MODEL
        or type(limit) is not int
        or not 1 <= limit <= 256
        or not isinstance(text, str)
        or not text.strip()
        or len(text) > 2048
    ):
        raise ValueError
    return json.dumps(obj, ensure_ascii=True).encode()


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
        body = None
    else:
        body = parse(stream)
    with Path(__file__).with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if not any(
            m["name"] == MODEL and m["digest"] == DIGEST for m in local("/api/tags")["models"]
        ):
            return 503, {}
        if health:
            return 200, {"ready": True}
        result = local("/v1/responses", body)
        if result.get("model") != MODEL or result.get("status") != "completed":
            return 502, {}
        return 200, result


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
