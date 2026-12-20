"""Offline only: stdin/stdout fixtures, no SSH, Docker, or reserved preview ports."""

import asyncio
import os
import sys
import tempfile
from pathlib import Path

import pytest

from scripts import browser_119_access as browser

pytestmark = pytest.mark.asyncio


def fixture_command(code: str) -> tuple[str, ...]:
    return (sys.executable, "-c", "import sys,time,os\ndata=sys.stdin.buffer.read()\n" + code)


async def request(port: int, path: str = "/", headers: str = "", method: str = "GET") -> bytes:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    if not headers.startswith("Host:"):
        headers += f"Host: 127.0.0.1:{port}\r\n"
    writer.write(f"{method} {path} HTTP/1.1\r\n{headers}\r\n".encode())
    try:
        return await asyncio.wait_for(reader.read(), 6)
    finally:
        writer.close()
        await writer.wait_closed()


OK = b"HTTP/1.1 200 OK\r\nX-Npcink-Preview: 119-p31\r\nContent-Length: 2\r\n\r\nok"


async def test_anonymous_only() -> None:
    preview = browser.Preview(fixture_command("raise SystemExit(1)"))
    async with preview.offline() as port:
        assert port not in (18010, 18011)
        for header in [
            "Host: localhost",
            "Origin: null",
            "Origin: http://127.0.0.1:18010",
            "Cookie: synthetic",
            "Authorization: synthetic",
            "Sec-Fetch-Site: same-site",
            "Origin: bad\r\nOrigin: http://127.0.0.1:" + str(port),
        ]:
            assert (await request(port, headers=header + "\r\n")).startswith(b"HTTP/1.1 403")
        for path in [
            "/setup",
            "/api/admin/login",
            "/admin/login?redirect=%2Fportal",
            "/_next/static/../private",
            "/_next/static/%2e%2e/file",
            "/v1/runtime",
            "/admin?_rsc=x",
            "http://localhost/",
            "//admin",
            "/icon.svg?x",
        ]:
            assert (await request(port, path)).startswith(b"HTTP/1.1 404")
        assert (await request(port, method="POST")).startswith(b"HTTP/1.1 405")
        for header in ["Content-Length: 1", "Transfer-Encoding: chunked", "Upgrade: websocket"]:
            assert (await request(port, headers=header + "\r\n")).startswith(b"HTTP/1.1 400")
        assert preview.started == 0
    with pytest.raises(OSError):
        await asyncio.open_connection("127.0.0.1", port)


async def test_reconstructed_headers_and_chunked_body() -> None:
    response = (
        b"HTTP/1.1 200 OK\r\nX-Npcink-Preview: 119-p31\r\nTransfer-Encoding: chunked\r\n"
        b"Set-Cookie: discard\r\nRefresh: 0\r\n\r\n2\r\nok\r\n0\r\n\r\n"
    )
    preview = browser.Preview(
        fixture_command(
            "assert b'Origin: http://127.0.0.1:18011' in data and b'discard' not in data\n"
            f"sys.stdout.buffer.write({response!r})"
        )
    )
    async with preview.offline() as port:
        headers = f"Origin: http://127.0.0.1:{port}\r\nX-Forwarded-Host: discard\r\n"
        reply = await request(port, "/_next/static/%5Bslug%5D/page.js", headers)
        assert reply.endswith(b"\r\n\r\nok") and b"no-store" in reply
        assert b"discard" not in reply and b"Refresh" not in reply


@pytest.mark.parametrize(
    "result",
    [
        OK[:-1],
        OK.replace(b"Content-Length: 2\r\n", b""),
        OK + b"extra",
        OK.replace(b"119-p31", b"wrong"),
        OK.replace(b"200 OK", b"307 Redirect\r\nLocation: http://localhost/"),
        b"",
        b"bad",
    ],
)
async def test_invalid_upstream(result: bytes) -> None:
    preview = browser.Preview(fixture_command(f"sys.stdout.buffer.write({result!r})"))
    async with preview.offline() as port:
        assert (await request(port, "/admin")).startswith(b"HTTP/1.1 502")
        assert preview.started == 1


async def test_limits_and_recovery(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(browser, "MAX_WIRE", 2048)
    preview = browser.Preview(
        fixture_command(
            "if data.startswith(b'GET /admin '): sys.stdout.buffer.write(b'x'*3000000)\n"
            "if data.startswith(b'GET /portal '): time.sleep(20)\n"
            f"time.sleep(.08);sys.stdout.buffer.write({OK!r})"
        )
    )
    async with preview.offline() as port:
        assert (await request(port, "/admin")).startswith(b"HTTP/1.1 502")
        monkeypatch.setattr(browser, "RELAY_SECONDS", 0.3)
        assert (await request(port, "/portal")).startswith(b"HTTP/1.1 504")
        assert preview.started == 2 and preview.active == 0
        monkeypatch.setattr(browser, "RELAY_SECONDS", 4)
        results = await asyncio.gather(*(request(port) for _ in range(9)))
        assert all(result.endswith(b"ok") for result in results)
        assert preview.peak == 3 and preview.started == 11


async def test_child_reaped_on_disconnect_and_shutdown(tmp_path: Path) -> None:
    pid = tmp_path / "pid"
    preview = browser.Preview(
        fixture_command(f"open({str(pid)!r},'w').write(str(os.getpid()))\ntime.sleep(20)")
    )
    async with preview.offline() as port:
        for disconnect in [True, False]:
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            writer.write(f"GET / HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())
            async with asyncio.timeout(3):
                while not pid.exists() or not pid.stat().st_size:
                    await asyncio.sleep(0.01)
                child = int(pid.read_text())
                pid.unlink()
                if disconnect:
                    writer.close()
                    while preview.active:
                        await asyncio.sleep(0.01)
                    with pytest.raises(ProcessLookupError):
                        os.kill(child, 0)
    assert not await reader.read()
    writer.close()
    with pytest.raises(ProcessLookupError):
        os.kill(child, 0)
    assert preview.active == 0 and not preview.clients


async def test_busy_rejects_without_spawning(monkeypatch: pytest.MonkeyPatch) -> None:
    preview = browser.Preview(fixture_command("time.sleep(20)"))
    monkeypatch.setattr(browser, "QUEUE_SECONDS", 0.1)
    async with preview.offline() as port:
        pending = [asyncio.create_task(request(port)) for _ in range(browser.MAX_RELAYS)]
        async with asyncio.timeout(3):
            while preview.active < browser.MAX_RELAYS:
                await asyncio.sleep(0.01)
        assert (await request(port)).startswith(b"HTTP/1.1 503")
        assert preview.started == browser.MAX_RELAYS
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
    assert not preview.active


async def test_unix_outage_requires_new_request() -> None:
    # Keep the path short on macOS even if the pytest temp root is deep.

    async def reply(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            raw = await reader.readuntil(b"\r\n\r\n")
            writer.write(OK[:-2] if raw.startswith(b"HEAD ") else OK)
            await writer.drain()
        finally:
            writer.close()

    with tempfile.TemporaryDirectory(dir="/tmp") as temp:
        path = Path(temp) / "entry.sock"
        command = (
            sys.executable,
            "-c",
            "from scripts.bridge_119_access import relay; import sys; relay(sys.argv[1])",
            str(path),
        )
        preview = browser.Preview(command)
        async with preview.offline() as port:
            async with await asyncio.start_unix_server(reply, path):
                header = await request(port, method="HEAD")
                assert b"Content-Length: 2" in header and header.endswith(b"\r\n\r\n")
            assert (await request(port)).startswith(b"HTTP/1.1 502")
            assert preview.started == 2
            async with await asyncio.start_unix_server(reply, path):
                assert (await request(port)).endswith(b"\r\n\r\nok")
                assert preview.started == 3


async def test_client_limit() -> None:
    preview = browser.Preview(fixture_command("raise SystemExit(1)"))
    async with preview.offline() as port:
        sockets = [
            await asyncio.open_connection("127.0.0.1", port) for _ in range(browser.MAX_CLIENTS + 1)
        ]
        try:
            last, _ = sockets[-1]
            assert (await asyncio.wait_for(last.read(), 2)).startswith(b"HTTP/1.1 503")
            assert len(preview.clients) == 12 and preview.started == 0
        finally:
            for _, writer in sockets:
                writer.close()
                await writer.wait_closed()
