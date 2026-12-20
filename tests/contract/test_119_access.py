from __future__ import annotations

import asyncio
import copy
import gzip
import hashlib
import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import bridge_119_access as bridge
from scripts import browser_119_access as browser
from scripts import check_119_access as access
from scripts import check_119_candidate as base


@pytest.fixture(scope="module")
def models() -> tuple[dict, dict, dict]:
    if not shutil.which("docker"):
        pytest.skip("requires Compose CLI only")
    original, inputs = base.render(base.image_lock())
    return original, inputs, base.render_compose(inputs, access=True)


def test_scoped_compose_delta(models: tuple[dict, dict, dict]) -> None:
    access.validate(*models)
    assert access.PROJECT != base.PROJECT
    assert access.ENTRY.relative_to(base.ROOT) == Path(*bridge.ENTRY.parts[3:])
    with pytest.raises(ValueError, match="unexpected project"):
        base.validate(models[2], models[1])


def test_frontend_only_update_and_rollback(models: tuple[dict, dict, dict]) -> None:
    original, inputs, baseline = models
    access.validate(original, inputs, baseline)
    revision = "b" * 40
    updated = base.render_compose(inputs, access=True, frontend_revision=revision)
    expected = copy.deepcopy(baseline)
    frontend = expected["services"]["frontend"]
    frontend["image"] = f"npcink-cloud-119-frontend:{revision}"
    frontend["environment"]["NPCINK_CLOUD_FRONTEND_REVISION"] = revision
    # Do not let pytest dump rendered environments even with synthetic inputs.
    base.require(updated == expected, "frontend update changed more than image and revision")
    restored = base.render_compose(inputs, access=True)
    base.require(restored == baseline, "removing the overlay did not restore P3.1")
    with pytest.raises(ValueError, match="requires P3.1"):
        base.render_compose(inputs, frontend_revision=revision)
    with pytest.raises(ValueError, match="invalid frontend revision"):
        base.render_compose(inputs, access=True, frontend_revision="latest")


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("services", "proxy", "ports"), [{"published": "8011"}]),
        (("services", "proxy", "volumes", 2, "source"), "/var/run/docker.sock"),
        (("services", "proxy", "volumes", 2, "bind", "create_host_path"), True),
        (("services", "proxy", "volumes", 1, "read_only"), False),
        (("services", "worker", "cpus"), 10),
        (("services", "frontend", "mem_limit"), str(16 * 1024**3)),
        (("networks", "default", "internal"), False),
        (("volumes", "cloud-postgres-dev", "name"), base.PROJECT + "_cloud-postgres-dev"),
        (("services", "api", "environment", "NPCINK_CLOUD_BASE_URL"), "http://127.0.0.1:18010"),
    ],
)
def test_no_extra_119_changes(models: tuple[dict, dict, dict], path: tuple, value: object) -> None:
    original, inputs, model = models
    changed = copy.deepcopy(model)
    node = changed
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    with pytest.raises(ValueError, match="beyond approved"):
        access.validate(original, inputs, changed)


@pytest.fixture
def private_dir() -> Iterator[Path]:
    # macOS Unix socket paths are short. Never use a real user runtime directory.
    with tempfile.TemporaryDirectory(dir="/tmp") as temp:
        yield Path(temp)


def test_forced_command_policy(private_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = SimpleNamespace(pw_name="dxy", pw_uid=os.getuid(), pw_dir=str(private_dir))
    monkeypatch.setattr(bridge.pwd, "getpwuid", lambda uid: fake)
    monkeypatch.setattr(sys, "argv", ["bridge"])
    monkeypatch.delenv("SSH_TTY", raising=False)
    monkeypatch.setenv("SSH_ORIGINAL_COMMAND", bridge.COMMAND)
    entry = private_dir / bridge.ENTRY
    entry.mkdir(mode=0o700, parents=True)
    for path in entry.parents:
        if path == private_dir:
            break
        path.chmod(0o700)
    entry.chmod(0o700)
    target = entry / "preview.sock"
    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(str(target))
        assert bridge.checked_socket() == target
        for invalid in ["", bridge.COMMAND + " other", "127.0.0.1:8010"]:
            monkeypatch.setenv("SSH_ORIGINAL_COMMAND", invalid)
            with pytest.raises(PermissionError):
                bridge.checked_socket()
        monkeypatch.setenv("SSH_ORIGINAL_COMMAND", bridge.COMMAND)
        fake.pw_name = "other"
        with pytest.raises(PermissionError):
            bridge.checked_socket()
        fake.pw_name = "dxy"
        with monkeypatch.context() as bad:
            bad.setenv("SSH_TTY", "unexpected")
            with pytest.raises(PermissionError):
                bridge.checked_socket()
        with monkeypatch.context() as bad:
            bad.setattr(sys, "argv", ["bridge", "other"])
            with pytest.raises(PermissionError):
                bridge.checked_socket()
        entry.chmod(0o755)
        with pytest.raises(PermissionError):
            bridge.checked_socket()
        entry.chmod(0o700)
        target.rename(entry / "other.sock")
        target.symlink_to(entry / "other.sock")
        with pytest.raises(PermissionError):
            bridge.checked_socket()


def relay_command(target: Path) -> list[str]:
    # Exercise real pipes in a child; no SSH, user lookup, or live target.
    return [
        sys.executable,
        "-c",
        (
            "from scripts.bridge_119_access import relay; from pathlib import Path; "
            "import sys; relay(Path(sys.argv[1]))"
        ),
        str(target),
    ]


def test_fixed_stdio_roundtrip(private_dir: Path) -> None:
    target = private_dir / "mock.sock"
    command = relay_command(target)
    request = b"GET /api/health HTTP/1.1\r\nHost: 127.0.0.1:18011\r\n\r\n"
    payload = b"synthetic" * 8192
    with socket.socket(socket.AF_UNIX) as upstream:
        upstream.settimeout(3)
        upstream.bind(str(target))
        upstream.listen(1)
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
            try:
                assert proc.stdin is not None and proc.stdout is not None
                proc.stdin.write(request)
                proc.stdin.close()
                client, _ = upstream.accept()
                with client:
                    client.settimeout(3)
                    with client.makefile("rb") as stream:
                        assert stream.read() == request
                    client.sendall(payload)
                proc.stdin = None
                output, _ = proc.communicate(timeout=3)
                assert proc.returncode == 0 and output == payload
            finally:
                if proc.poll() is None:
                    proc.kill()
    with pytest.raises(OSError):
        bridge.relay(target)


def test_dedicated_ssh_example_is_non_forwarding() -> None:
    if not shutil.which("ssh"):
        pytest.skip("requires OpenSSH client for local -G configuration output")
    config = base.ROOT / "deploy/ssh.119-access.conf.example"
    result = subprocess.run(
        ["ssh", "-G", "-F", str(config), "npcink-119-p31"],
        check=True,
        capture_output=True,
        text=True,
        timeout=5,
    )
    lines = result.stdout.splitlines()
    settings = dict(line.split(" ", 1) for line in lines if " " in line)
    assert settings["hostname"] == "preview.invalid"
    assert settings["user"] == "dxy"
    assert settings["remotecommand"] == bridge.COMMAND
    assert settings["identityagent"] == "none"
    assert settings["preferredauthentications"] == "publickey"
    assert settings["hostkeyalgorithms"] == "ssh-ed25519"
    assert [line for line in lines if line.startswith("identityfile ")] == [
        "identityfile ~/.ssh/npcink-119-p31"
    ]
    for key in ("batchmode", "identitiesonly", "clearallforwardings", "stricthostkeychecking"):
        assert settings[key] in {"yes", "true"}
    for key in ("requesttty", "controlmaster", "forwardagent", "forwardx11", "updatehostkeys"):
        assert settings[key] in {"no", "false"}
    assert not {"localforward", "remoteforward", "proxycommand", "controlpath"} & settings.keys()


def test_entry_target_is_fixed() -> None:
    assert access.entry_config().count("proxy_pass ") == 1


def start_nginx(binary: str, root: Path, name: str, server: str) -> subprocess.Popen:
    conf = root / f"{name}.conf"
    conf.write_text(
        f"daemon off; master_process off; worker_processes 1; pid {name}.pid;\n"
        "error_log stderr crit; events { worker_connections 32; }\n"
        "http { access_log off; client_body_temp_path body; proxy_temp_path proxy;\n"
        "fastcgi_temp_path fastcgi; uwsgi_temp_path uwsgi; scgi_temp_path scgi;\n" + server + "\n}"
    )
    proc = subprocess.Popen(
        [binary, "-p", str(root) + "/", "-e", "stderr", "-c", str(conf)],
        cwd=root,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    for _ in range(200):
        if proc.poll() is not None:
            pytest.fail(proc.communicate()[1].decode())
        if (root / f"{name}.sock").is_socket():
            return proc
        time.sleep(0.01)
    proc.kill()
    proc.wait(timeout=5)
    pytest.fail("test socket unavailable")


def stop(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=3)
    proc.communicate()


def offline_config(private_dir: Path) -> str:
    entry = private_dir / "entry.sock"
    upstream = private_dir / "mock.sock"
    # Use private transport endpoints and disable container file logging.
    config = access.entry_config().replace(access.LISTENER, f"unix:{entry}")
    inner = private_dir / "inner.sock"
    config = config.replace(access.UPSTREAM, f"http://unix:{inner}")
    preview = (base.ROOT / "deploy/nginx.m4-preview.conf").read_text()
    assert preview.count("listen ") == 1 and "listen 8080 default_server;" in preview
    preview = preview.replace("listen 8080", f"listen unix:{inner}")
    preview = preview.replace(
        "access_log /var/log/nginx/access.log npcink_uri_only;", "access_log off;"
    )
    for address in ["api:8000", "frontend:3000"]:
        assert preview.count(f" {address};") == 1
        preview = preview.replace(f" {address};", f" unix:{upstream}:;")
    assert "access_log /" not in preview
    config += "\n" + preview
    return config


def test_nginx_anonymous_unix_entry(private_dir: Path) -> None:
    binary = os.environ.get("P31_TEST_NGINX") or shutil.which("nginx")
    if not binary:
        pytest.skip("supply P31_TEST_NGINX for offline Unix socket integration")
    entry = private_dir / "entry.sock"
    upstream = private_dir / "mock.sock"
    config = offline_config(private_dir)
    mock = f"""server {{
        listen unix:{upstream};
        absolute_redirect off;
        add_header Set-Cookie 'synthetic=discard';
        if ($http_x_forwarded_host = 'wrong') {{ return 400; }}
        if ($http_x_forwarded_proto = 'https') {{ return 400; }}
        location = /admin {{ return 307 /admin/login?redirect=%2Fadmin; }}
        location = /portal {{ return 307 http://127.0.0.1:18010/portal/login; }}
        location = /api/admin/overview {{ return 401; }}
        location / {{ return 200 'synthetic'; }}
    }}"""

    def request(
        path: str,
        status: int,
        headers: str = "",
        method: str = "GET",
        host: str = "127.0.0.1:18011",
    ) -> http.client.HTTPResponse:
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(3)
            client.connect(str(entry))
            client.sendall(
                (
                    f"{method} {path} HTTP/1.1\r\nHost: {host}\r\n"
                    f"{headers}Connection: close\r\n\r\n"
                ).encode()
            )
            with http.client.HTTPResponse(client, method=method) as response:
                response.begin()
                assert response.status == status, path
                assert response.getheader("Set-Cookie") is None
                assert response.getheader("X-Npcink-Preview") == "119-p31"
                if status == 200:
                    assert response.read() == (b"" if method == "HEAD" else b"synthetic")
                return response

    proxy = start_nginx(binary, private_dir, "entry", config)
    try:
        request("/", 502)
        backend = start_nginx(binary, private_dir, "mock", mock)
        try:
            request("/", 200, "X-Forwarded-Host: wrong\r\nX-Forwarded-Proto: https\r\n")
            # Exercise both SSH stdin half-close and a client waiting for HTTP close.
            half_closed = subprocess.run(
                relay_command(entry),
                input=(
                    b"GET /api/health HTTP/1.1\r\nHost: 127.0.0.1:18011\r\n"
                    b"Connection: close\r\n\r\n"
                ),
                capture_output=True,
                check=True,
                timeout=4,
            )
            assert half_closed.stdout.endswith(b"synthetic")
            with subprocess.Popen(
                relay_command(entry), stdin=subprocess.PIPE, stdout=subprocess.PIPE
            ) as proc:
                try:
                    assert proc.stdin is not None and proc.stdout is not None
                    proc.stdin.write(
                        b"GET /api/health HTTP/1.1\r\nHost: 127.0.0.1:18011\r\n"
                        b"Connection: close\r\n\r\n"
                    )
                    proc.stdin.flush()
                    assert proc.wait(timeout=4) == 0
                    response = proc.stdout.read()
                    assert response.startswith(b"HTTP/1.1 200")
                    assert response.endswith(b"synthetic")
                finally:
                    if proc.poll() is None:
                        proc.kill()
            request("/admin/login", 200, method="HEAD")
            request("/portal/login", 200, "Origin: http://127.0.0.1:18011\r\n")
            request("/_next/static/chunks/page.js", 200)
            request("/_next/static/chunks/%5Bslug%5D/page.js", 200)
            request("/api/admin/overview", 401)
            request("/api/setup/state", 200)
            request("/health/live", 200)
            assert request("/admin", 307).getheader("Location") == "/admin/login?redirect=%2Fadmin"
            request("/admin/login?redirect=%2Fadmin", 200)
            assert request("/portal", 307).getheader("Location") is None
            for path in [
                "/internal/service",
                "/v1/runtime",
                "/admin/dev-entry",
                "/portal/dev-entry",
                "/api/health?token=synthetic",
                "/_next/static/../test",
                "/setup",
                "/ADMIN",
                "/_next/static/%2e%2e/test",
            ]:
                request(path, 404)
            request("/", 403, host="127.0.0.1:18010")
            for header in [
                "Origin: null",
                "Origin: http://127.0.0.1:18010",
                "Cookie: synthetic=1",
                "Authorization: synthetic",
            ]:
                request("/", 403, header + "\r\n")
            request("/", 405, method="POST")
            request("/", 400, "Content-Length: 1\r\n")
        finally:
            stop(backend)
        request("/health/live", 502)
        backend = start_nginx(binary, private_dir, "mock", mock)
        try:
            request("/api/health", 200)
        finally:
            stop(backend)
    finally:
        stop(proxy)


@pytest.mark.asyncio
async def test_offline_browser_replay(private_dir: Path) -> None:
    if os.environ.get("P31_BROWSER_REPLAY") != "1":
        pytest.skip("opt in with P31_BROWSER_REPLAY=1 and the local anonymous P2.1 snapshot")
    binary = os.environ["P31_TEST_NGINX"]
    archive = (base.ROOT / ".runtime/119-p21/public.gz").read_bytes()
    assert hashlib.sha256(archive).hexdigest() == (
        "033dbd66090626fbc81de48e8dd5dfc97e3662b9b58d6e92a310b16a8d1e2680"
    )
    pages = {"/": "home.html", "/admin/login": "admin.html", "/portal/login": "portal.html"}
    assets = {}
    root = private_dir / "public"
    for path, text in json.loads(gzip.decompress(archive)).items():
        if path not in pages:
            assert path.startswith("/_next/static/") and ".." not in path and "//" not in path
            assets[path] = hashlib.sha256(text.encode()).hexdigest()
        file = root / pages.get(path, path[1:])
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(text.encode())
    assert len(assets) == 29
    mock = f"""server {{
        listen unix:{private_dir}/mock.sock;
        absolute_redirect off;
        root {root};
        types {{ text/html html; text/css css; application/javascript js; }}
        location = /admin {{ return 307 /admin/login?redirect=%2Fadmin; }}
        location = /portal {{ return 307 /portal/login?redirect=%2Fportal; }}
        location = /api/health {{ default_type application/json; return 200 '{{"status":"ok"}}'; }}
        location /api/ {{ return 401; }}
        location /_next/static/ {{ try_files $uri =404; }}
        location / {{ return 404; }}
    """
    for route, name in pages.items():
        mock += f"location = {route} {{ try_files /{name} =404; default_type text/html; }}\n"
    preview = browser.Preview(tuple(relay_command(private_dir / "entry.sock")))
    proxy = start_nginx(binary, private_dir, "entry", offline_config(private_dir) + mock + "}")
    try:
        async with preview.offline() as port:
            assert port not in (18010, 18011)
            proc = await asyncio.create_subprocess_exec(
                "node",
                str(Path(__file__).with_name("119-browser.cjs")),
                str(port),
                stdin=asyncio.subprocess.PIPE,
                cwd=base.ROOT,
            )
            try:
                await asyncio.wait_for(proc.communicate(json.dumps(assets).encode()), 75)
                assert proc.returncode == 0
            finally:
                if proc.returncode is None:
                    proc.kill()
                    await proc.wait()
        print(f"P3.1c relay requests={preview.started} peak={preview.peak}")
        assert 0 < preview.peak <= browser.MAX_RELAYS and preview.active == 0
    finally:
        stop(proxy)
