"""No SSH or Docker engine. Exercise the CLI guard and the frontend transaction."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import pytest

from scripts import dev119 as cli
from scripts import dev119_remote as ops

REV = "e" * 40
NEW = "sha256:" + "c" * 64


def local_git(monkeypatch, *, changed="", dirty=False):
    def read(*args):
        if args[0] == "rev-parse":
            return REV.encode()
        if args[0] == "status":
            return b"M page" if dirty else b""
        if args[0] == "merge-base":
            return b""
        if args[0] == "diff":
            return changed.encode()
        if args[0] == "ls-tree":
            return b"100644 blob abc"
        assert args[0] == "show"
        if args[1].endswith(":package.json"):
            return b'{"scripts":{}}'
        if args[1].endswith(":" + cli.PAGE):
            return b"x" * 1100
        return b"fixture"

    monkeypatch.setattr(cli, "git", read)
    monkeypatch.setattr(cli, "send", lambda *_: pytest.fail("unexpected SSH"))


@pytest.mark.parametrize("args", [["status"], ["sync"], ["rollback"], ["rollback", "--to", REV]])
def test_default_offline(monkeypatch, args, capsys):
    local_git(monkeypatch, changed=cli.PAGE)
    cli.main(args)
    assert "离线" in capsys.readouterr().out


@pytest.mark.parametrize(
    "args",
    [
        ["sync", "--apply"],
        ["rollback", "--to", "latest"],
        ["status", "--apply"],
        ["sync", "--app"],
        ["sync", "--apply", "--current", ops.BASE],
        ["rollback", "--to", "4dab6be760e4" + "0" * 28],
    ],
)
def test_reject_before_ssh(monkeypatch, args):
    local_git(monkeypatch, changed=cli.PAGE, dirty=True)
    with pytest.raises((SystemExit, ValueError)):
        cli.main(args)


@pytest.mark.parametrize(
    "file", ["app/main.py", "pnpm-lock.yaml", "frontend/.env", "frontend/src/layout.tsx"]
)
def test_no_partial_sync(monkeypatch, file):
    local_git(monkeypatch, changed=cli.PAGE + "\0" + file)
    with pytest.raises(ValueError, match="其他文件"):
        cli.main(["sync", "--current", ops.BASE, "--apply"])


@pytest.fixture
def engine(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    state = {"rev": ops.BASE, "health": "healthy", "up": [], "built": False}
    monkeypatch.setattr(ops, "budget", lambda: None)
    monkeypatch.setattr(ops, "validate_models", lambda *_: None)
    names = sorted(ops.PROJECT + "-" + s + "-1" for s in ops.SERVICES)

    def fake(*args, rev=None, **kwargs):
        if args[0] == "ps":
            return "\n".join(names)
        if args[0] == "inspect":
            rows = []
            for n in names:
                front = n == ops.FRONT
                r = state["rev"] if front else ops.BASE
                iid = ops.PARENT if r == ops.BASE else NEW
                status = "exited" if state.get("stopped") else "running"
                health = state["health"] if front else "healthy"
                rows.append(
                    f"/{n} {r} {ops.TAG}{r} {iid} {status} {health} "
                    f"{ops.PROJECT} {ops.SRC} {ops.PROJECT}_default 0 false"
                )
            return "\n".join(rows)
        if args[:2] == ("image", "inspect"):
            r = args[2].split(":")[-1]
            iid = ops.PARENT if r == ops.BASE else NEW
            return f"{iid} linux/amd64 /app/frontend {r} standalone-v1"
        if args[0] == "network":
            return "true"
        if args[:3] == ("exec", ops.FRONT, "sha256sum"):
            if state.get("bad_page") and state["rev"] == REV:
                return "wrong"
            return hashlib.sha256(b"page").hexdigest() if state["rev"] == REV else "original"
        if args[0] == "exec":
            r = state["rev"]
            return json.dumps(
                dict(
                    status="healthy",
                    scope="website_and_portal_api_entry",
                    revision=r,
                    deployment=dict(
                        frontend_revision=r,
                        backend_revision=ops.BASE[:12],
                        backend_source_dirty=False,
                        release="119-candidate",
                        backend_release="119-candidate",
                    ),
                )
            )
        if args[:2] == ("image", "ls"):
            return NEW if state["built"] else ""
        if args[:2] == ("buildx", "inspect"):
            return "Driver: docker"
        if args[:2] == ("buildx", "build"):
            assert {"--network=none", "--pull=false", "memory=4g", "cpu-quota=200000"} <= set(args)
            assert {p.name for p in Path(args[-1]).iterdir()} == {"page.tsx", "Dockerfile"}
            if state.get("fail_build"):
                raise subprocess.CalledProcessError(1, "build")
            if state.get("drift"):
                state["stopped"] = True
            state["built"] = True
            return ""
        assert args[0] == "compose"
        assert args[-7:] == ("up", "-d", "--no-deps", "--no-build", "--pull", "never", "frontend")
        assert (rev is None and args.count("-f") == 3) or (rev == REV and args.count("-f") == 4)
        state["rev"] = rev or ops.BASE
        state["health"] = "unhealthy" if rev and state.get("fail_probe") else "healthy"
        state["up"].append(state["rev"])
        return ""

    monkeypatch.setattr(ops, "docker", fake)
    yield state
    assert not list(tmp_path.glob(".front-*"))


def sync():
    ops.execute(
        dict(
            action="sync",
            current=ops.BASE,
            target=REV,
            overlay=b"overlay",
            page=b"page",
            page_hash=hashlib.sha256(b"page").hexdigest(),
            recipe=b"build",
        )
    )


def test_switch_then_rollback(engine):
    sync()
    assert engine["built"] and engine["up"] == [REV]
    ops.execute(
        dict(
            action="rollback",
            current=REV,
            target=ops.BASE,
            overlay=b"overlay",
            page_hash="original",
        )
    )
    assert engine["up"] == [REV, ops.BASE]


@pytest.mark.parametrize("key", ["stopped", "fail_build", "built", "drift"])
def test_no_switch_on_failure(engine, key):
    engine[key] = True
    ops.execute({"action": "status"})
    with pytest.raises((ops.Stop, subprocess.CalledProcessError)):
        sync()
    assert not engine["up"]


def test_failed_health_restores_original(engine):
    engine["fail_probe"] = True
    with pytest.raises(ops.Stop, match="不健康"):
        sync()
    assert engine["up"] == [REV, ops.BASE]


def test_wrong_page_restores_original(engine):
    engine["bad_page"] = True
    with pytest.raises(ops.Stop, match="首页源码摘要不符"):
        sync()
    assert engine["up"] == [REV, ops.BASE]


def test_prebuild_only():
    dockerfile = (cli.ROOT / cli.RECIPE).read_text()
    assert "FROM " + ops.TAG + ops.BASE + "\n" in dockerfile
    build, launch = dockerfile.split("COPY <<'START'")
    assert "target=/app/frontend/.next/cache,sharing=locked" in build
    assert "next build --webpack" in build and "build" not in launch
    assert "cp -R .next/static" in build and "cp -R public" in build
    assert "exec node .next/standalone/frontend/server.js" in launch
    subprocess.run(
        ["sh", "-n"], input=launch.split("\n", 1)[1].rsplit("START", 1)[0], text=True, check=True
    )
