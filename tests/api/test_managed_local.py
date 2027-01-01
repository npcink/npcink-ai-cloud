"""Exercise the local control channel without provider traffic or shared resources."""

import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
import pytest

from app.api import main, managed_local
from tests.api.test_managed_agent import PATH
from tests.api.test_site_knowledge_runtime import _build_client


@pytest.mark.asyncio
async def test_local_window(tmp_path, monkeypatch):
    _, settings, _, client = _build_client(
        tmp_path, settings_overrides={"environment": "development"}
    )
    app = client.app
    monkeypatch.setattr(main, "get_settings", lambda: settings)
    monkeypatch.setattr(main, "create_default_services", lambda _: app.state.services)
    host = main.create_deployment_app()
    sockets = []

    def private(**kwargs):
        folder = TemporaryDirectory(dir="/tmp")
        sockets.append(Path(folder.name) / "control")
        return folder

    monkeypatch.setattr(managed_local, "TemporaryDirectory", private)
    async with host.router.lifespan_context(host):
        assert not sockets  # Normal development startup has no control channel.
    monkeypatch.setattr(managed_local, "_eligible", lambda _: True)
    monkeypatch.setattr(managed_local, "_same_user", lambda _: False)
    async with (
        host.router.lifespan_context(host),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=host), base_url="http://127.0.0.1"
        ) as api,
    ):
        (path,) = sockets
        assert path.parent.stat().st_mode & 0o077 == 0
        assert (await api.post(PATH)).status_code == 404
        r, w = await asyncio.open_unix_connection(path)
        assert not await r.read()
        w.close()
        monkeypatch.setattr(managed_local, "_same_user", lambda _: True)

        async def open_grant(**overrides):
            reader, writer = await asyncio.open_unix_connection(path)
            nonce = (await reader.readline()).decode().strip()
            assert len(nonce) == 64
            payload = dict(
                challenge=nonce,
                site_id="site_127-0-0-1_p18020",
                actor="a" * 64,
                account_revision="b" * 64,
                key_id="key_default",
                agent_id="agt_pilot",
                environment_id="env_pilot",
                approved_task="test",
                max_cny=1.0,
                delivery_credits=5,
            )
            writer.write(json.dumps(payload | overrides).encode() + b"\n")
            return reader, writer, nonce

        for bad in (
            dict(max_cny=2),
            dict(site_id="other"),
            dict(delivery_credits=0),
            dict(extra=1),
            dict(approved_task={"browser_tasks": 4, "seconds": 300}),
            dict(approved_task={"browser_tasks": 1, "seconds": 3601}),
            dict(approved_task={"browser_tasks": True, "seconds": 300}),
            dict(approved_task={"browser_tasks": 1, "seconds": 300}, max_cny=0.1),
        ):
            r, w, _ = await open_grant(**bad)
            assert not await r.read()
            w.close()
        r, w, _ = await open_grant(approved_task={"browser_tasks": 1, "seconds": 300})
        assert await r.readline() == b"ready\n"
        assert (await api.post(PATH)).status_code == 401
        w.write_eof()
        assert not await r.read()
        w.close()
        assert (await api.post(PATH)).status_code == 404
        r, w, nonce = await open_grant()
        assert await r.readline() == b"ready\n"
        assert (await api.post(PATH)).status_code == 401
        other, peer = await asyncio.open_unix_connection(path)
        assert not await other.read()
        peer.close()
        w.write(b"!")
        assert not await r.read()
        w.close()
        assert (await api.post(PATH)).status_code == 404
        r, w, _ = await open_grant(challenge=nonce)
        assert not await r.read()
        w.close()
        monkeypatch.setattr(managed_local, "_WINDOW_SECONDS", 0.05)
        r, w, _ = await open_grant()
        assert await r.readline() == b"ready\n"
        assert not await asyncio.wait_for(r.read(), 2)
        w.close()
        assert (await api.post(PATH)).status_code == 404
        r, w, _ = await open_grant()
        assert await r.readline() == b"ready\n"
    assert not path.exists() and not await r.read()
    w.close()
    assert host.state.managed_dispatch is None


def test_119_only(tmp_path, monkeypatch):
    from types import SimpleNamespace

    _, settings, _, client = _build_client(
        tmp_path, settings_overrides={"environment": "development"}
    )
    monkeypatch.setattr(managed_local, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(managed_local, "os", SimpleNamespace(getpid=lambda: 1, geteuid=lambda: 999))
    settings.deployment_release = "119-candidate"
    settings.deployment_source_revision = "a" * 40
    settings.deployment_source_dirty = False
    assert managed_local._eligible(client.app)
    for key, value in (
        ("environment", "production"),
        ("deployment_source_dirty", True),
        ("deployment_release", "other"),
        ("deployment_source_revision", "unknown"),
    ):
        with monkeypatch.context() as patch:
            patch.setattr(settings, key, value)
            assert not managed_local._eligible(client.app)
    monkeypatch.setattr(managed_local, "production_runtime_enabled", lambda: True)
    assert not managed_local._eligible(client.app)
