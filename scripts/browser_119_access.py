"""Short-lived P3.1c offline loopback harness. No CLI, SSH config or live target."""

from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

import h11

HOST = b"127.0.0.1:18011"  # Candidate HTTP authority, NOT a TCP destination.
MAX_WIRE = 4 * 1024 * 1024
MAX_CLIENTS = 12
MAX_RELAYS = 3
QUEUE_SECONDS = 5
RELAY_SECONDS = 22
LOGIN = rb"/(admin|portal)/login(?:\?redirect=%2[Ff]\1)?"
ALLOWED = re.compile(
    rb"/|/admin|/portal|" + LOGIN + rb"|/_next/static/(?:[a-zA-Z0-9_@()+~./-]|%5[BbDd])+"
    rb"|/health/live|/api/(?:health|setup/state|admin/overview)"
)


def validate(request: h11.Request, authority: bytes) -> int:
    headers = dict(request.headers)
    if request.http_version != b"1.1" or headers.get(b"host") != authority:
        return 403
    if request.method not in (b"GET", b"HEAD"):
        return 405
    if any(k in headers for k in (b"cookie", b"authorization", b"proxy-authorization")):
        return 403
    if (
        any(
            (k == b"origin" and v != b"http://" + authority)
            or (k == b"sec-fetch-site" and v not in (b"none", b"same-origin"))
            for k, v in request.headers
        )
        or sum(k == b"origin" for k, _ in request.headers) > 1
    ):
        return 403
    if headers.get(b"content-length", b"0") != b"0" or any(
        k in headers for k in (b"transfer-encoding", b"upgrade", b"expect")
    ):
        return 400
    path = request.target
    if not ALLOWED.fullmatch(path) or b".." in path or b"//" in path:
        return 404
    return 200


async def exchange(command: tuple[str, ...], payload: bytes) -> bytes:
    """Exactly one child and one request. Reject partial output even on valid HTTP."""
    proc = await asyncio.create_subprocess_exec(
        *command,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        assert proc.stdin and proc.stdout
        proc.stdin.write(payload)
        await proc.stdin.drain()
        proc.stdin.close()
        result = bytearray()
        while chunk := await proc.stdout.read(65536):
            result.extend(chunk)
            if len(result) > MAX_WIRE:
                raise ValueError
        if await proc.wait() != 0:
            raise ValueError
        return bytes(result)
    finally:
        if proc.returncode is None:
            with suppress(ProcessLookupError):
                proc.kill()
            # Drain a full pipe too, otherwise asyncio may block in wait().
            await proc.communicate()


Reply = tuple[int, list[tuple[bytes, bytes]], bytes]


async def forward(command: tuple[str, ...], req: h11.Request) -> Reply:
    client = h11.Connection(h11.CLIENT)
    headers = [(b"Host", HOST), (b"Connection", b"close")]
    if b"origin" in dict(req.headers):
        headers.append((b"Origin", b"http://" + HOST))
    start = h11.Request(method=req.method, target=req.target, headers=headers)
    payload = (client.send(start) or b"") + (client.send(h11.EndOfMessage()) or b"")
    raw = await exchange(command, payload)
    client.receive_data(raw)
    client.receive_data(b"")
    response = client.next_event()
    if not isinstance(response, h11.Response):
        raise ValueError
    fields = dict(response.headers)
    if fields.get(b"x-npcink-preview") != b"119-p31" or b"content-encoding" in fields:
        raise ValueError
    status = response.status_code
    # EOF alone cannot distinguish a broken stream from a complete document.
    if req.method == b"GET" and not {b"content-length", b"transfer-encoding"} & fields.keys():
        raise ValueError
    safe = [(b"X-Npcink-Preview", b"119-p31")]
    if req.method == b"HEAD" and b"content-length" in fields:
        safe.append((b"Content-Length", fields[b"content-length"]))
    if 300 <= status < 400:
        location = fields.get(b"location", b"")
        if not re.fullmatch(LOGIN, location) or not location.startswith(req.target + b"/login"):
            raise ValueError
        safe.append((b"Location", location))
    safe.append((b"Content-Type", fields.get(b"content-type", b"application/octet-stream")))
    body = bytearray()
    while isinstance(event := client.next_event(), h11.Data):
        body.extend(event.data)
    if not isinstance(event, h11.EndOfMessage) or client.trailing_data[0]:
        raise ValueError
    return status, safe, bytes(body)


class Preview:
    def __init__(self, command: tuple[str, ...]) -> None:
        self.command = command
        self.clients: set[asyncio.Task] = set()
        self.slots = asyncio.Semaphore(MAX_RELAYS)
        self.active = self.peak = self.started = 0

    async def relay(self, req: h11.Request) -> Reply:
        try:
            async with asyncio.timeout(QUEUE_SECONDS):
                await self.slots.acquire()
        except TimeoutError:
            return 503, [], b""
        self.started += 1
        self.active += 1
        self.peak = max(self.active, self.peak)
        try:
            async with asyncio.timeout(RELAY_SECONDS):
                return await forward(self.command, req)
        except TimeoutError:
            return 504, [], b""
        except (ValueError, h11.ProtocolError, OSError):
            return 502, [], b""
        finally:
            self.active -= 1
            self.slots.release()

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            async with asyncio.timeout(4):
                raw = await reader.readuntil(b"\r\n\r\n")
            server = h11.Connection(h11.SERVER)
            server.receive_data(raw)
            req = server.next_event()
            if not isinstance(req, h11.Request):
                return
            authority = f"127.0.0.1:{writer.get_extra_info('sockname')[1]}".encode()
            status = validate(req, authority)
            headers: list[tuple[bytes, bytes]] = []
            body = b""
            if status == 200:
                job = asyncio.create_task(self.relay(req))
                disconnected = asyncio.create_task(reader.read(1))
                try:
                    await asyncio.wait([job, disconnected], return_when=asyncio.FIRST_COMPLETED)
                    if disconnected.done():
                        return  # no pipelining, no work after browser disconnect
                    status, headers, body = job.result()
                finally:
                    job.cancel()
                    disconnected.cancel()
                    await asyncio.gather(job, disconnected, return_exceptions=True)
            if req.method != b"HEAD":
                headers.append((b"Content-Length", str(len(body)).encode()))
            headers.extend(
                [
                    (b"Connection", b"close"),
                    (b"Cache-Control", b"no-store"),
                ]
            )
            writer.write(server.send(h11.Response(status_code=status, headers=headers)))
            writer.write(server.send(h11.Data(data=body)))
            writer.write(server.send(h11.EndOfMessage()))
            async with asyncio.timeout(4):
                await writer.drain()
                writer.close()
                await writer.wait_closed()
        except (OSError, h11.ProtocolError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            pass  # malformed or expired browser connection; never log input
        finally:
            writer.close()
            if writer.transport.get_write_buffer_size():
                writer.transport.abort()

    def accept(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if len(self.clients) >= MAX_CLIENTS:
            writer.write(b"HTTP/1.1 503 Busy\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            writer.close()
            return
        task = asyncio.create_task(self.handle(reader, writer))
        self.clients.add(task)
        task.add_done_callback(self.clients.discard)
        # Shutdown can cancel a new task before its try/finally runs.
        task.add_done_callback(lambda _: writer.close())

    @asynccontextmanager
    async def offline(self) -> AsyncIterator[int]:
        server = await asyncio.start_server(
            self.accept, "127.0.0.1", 0, limit=16384, backlog=MAX_CLIENTS, start_serving=False
        )
        try:
            port = server.sockets[0].getsockname()[1]
            if port in (18010, 18011):
                raise OSError("reserved preview port")
            await server.start_serving()
            yield port
        finally:
            server.close()
            for task in list(self.clients):
                task.cancel()
            await asyncio.gather(*self.clients, return_exceptions=True)
            await server.wait_closed()
