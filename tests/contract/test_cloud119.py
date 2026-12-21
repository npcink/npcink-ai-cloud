import io
import json
import tarfile

import pytest

from scripts import cloud119 as cli
from scripts import cloud119_remote as op

HEAD = "a" * 40
CURRENT = dict.fromkeys(op.GROUPS, op.BASE)


def config():
    return op.changed_config(
        {
            "services": {
                n: {"environment": {"keep": "$$"}} for group in op.GROUPS.values() for n in group
            }
        },
        CURRENT,
    )


@pytest.mark.parametrize("name", ["app/../x", "app/.env", "app/key.pem", "frontend/x", "app/link"])
def test_reject_unsafe_archive(name):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as archive:
        f = tarfile.TarInfo(name)
        f.size = 1
        if name.endswith("link"):
            f.type = tarfile.SYMTYPE
        archive.addfile(f, io.BytesIO(b"x"))
    with pytest.raises(op.Stop):
        op.validate_archive(out.getvalue(), "api")


@pytest.mark.parametrize("kind", ["api", "frontend", None])
def test_plan_targets_only_changed_group(monkeypatch, kind):
    calls = []

    def git(*args):
        if args[0] == "show":
            return b"{}"
        if args[0] == "rev-parse":
            return HEAD.encode()
        if kind and args[0] == "diff" and args[5] == cli.PATHS[kind][0]:
            return b"x"
        return b""

    def remote(req, read):
        calls.append(req["action"])
        return json.dumps({"current": CURRENT})

    monkeypatch.setattr(cli, "git", git)
    monkeypatch.setattr(cli, "remote", remote)
    monkeypatch.setattr(cli, "archive", lambda *_: "test")
    assert cli.check_source(HEAD, CURRENT) == ([kind] if kind else [])
    cli.main(["sync"] if kind else ["sync", "--", "--apply"])
    assert calls == ["status"]


@pytest.mark.parametrize("blocked", ["status", "diff"])
def test_dirty_and_fixed_inputs_block(monkeypatch, blocked):
    monkeypatch.setattr(cli, "git", lambda cmd, *args: b"x" if cmd == blocked else b"")
    with pytest.raises(ValueError):
        cli.check_source(HEAD, CURRENT)


@pytest.mark.parametrize("kind", ["api", "frontend"])
def test_target_and_rollback(monkeypatch, tmp_path, kind):
    calls = []
    monkeypatch.setattr(op, "DIR", tmp_path)
    monkeypatch.setattr(op, "HISTORY", tmp_path / "history")
    monkeypatch.setattr(op, "CONF", tmp_path / "config")
    monkeypatch.setattr(
        op,
        "docker",
        lambda *args: (
            args[-1][-40:]
            if args[0] == "image"
            else f"healthy {versions['frontend']} {versions['api'][:12]}"
        ),
    )
    monkeypatch.setattr(op, "idle", lambda: calls.append("idle"))
    monkeypatch.setattr(op, "compose", lambda *args: calls.append(args))
    monkeypatch.setattr(op, "snapshot", lambda cfg: (op.version(cfg), {"postgres": "same"}))
    original = config()
    versions = {**CURRENT, kind: HEAD}
    op.apply(original, versions, {"postgres": "same"})
    assert ("idle" in calls) == (kind == "api")
    assert list(calls[-1][calls[-1].index("-d") + 1 :]) == op.GROUPS[kind]
    assert "--no-deps" in calls[-1]
    updated = json.loads(op.CONF.read_bytes())
    assert op.state(updated)["previous"] == CURRENT
    versions = CURRENT
    op.apply(updated, CURRENT, {"postgres": "same"})
    assert json.loads(op.CONF.read_bytes()) == original


def test_failure_recovers_original(monkeypatch):
    seen = []

    def switch(cfg, names, ids):
        seen.append(op.version(cfg))
        if len(seen) == 1:
            raise op.Stop("probe")

    monkeypatch.setattr(op, "switch", switch)
    monkeypatch.setattr(op, "docker", lambda *args: args[-1][-40:])
    target = {**CURRENT, "frontend": HEAD}
    with pytest.raises(op.Stop, match="probe"):
        op.apply(config(), target, {})
    assert seen == [target, CURRENT]


def test_old_sync_blocked_on_migrated_mac(tmp_path):
    import os
    import subprocess
    from pathlib import Path

    marker = tmp_path / "Library/LaunchAgents/com.npcink.cloud-119-dev-tunnel.plist"
    marker.parent.mkdir(parents=True)
    marker.touch()
    ssh = tmp_path / "ssh"
    ssh.write_text("#!/bin/sh\nexit 99\n")
    ssh.chmod(0o755)
    result = subprocess.run(
        ["bash", "scripts/m4-preview.sh", "sync"],
        cwd=Path(__file__).resolve().parents[2],
        env={**os.environ, "HOME": str(tmp_path), "PATH": f"{tmp_path}:{os.environ['PATH']}"},
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode and "dev119:sync" in result.stderr


def test_proxy_route_change_requires_separate_cutover(monkeypatch):
    """Ordinary sync must not deploy only the application half of a CLI migration."""
    calls = []

    def git(*args):
        if args[0] == "rev-parse":
            return HEAD.encode()
        if args[0] == "show":
            return b"{}"
        if args[:5] == ("diff", "--name-only", op.BASE, HEAD, "--"):
            if "deploy/nginx.m4-preview.conf" in args[5:]:
                return b"deploy/nginx.m4-preview.conf\n"
        return b""

    def remote(req, read):
        calls.append(req["action"])
        return json.dumps({"current": CURRENT})

    monkeypatch.setattr(cli, "git", git)
    monkeypatch.setattr(cli, "remote", remote)
    for args in ([], ["--build-only"], ["--apply"]):
        with pytest.raises(ValueError, match="需单独处理"):
            cli.main(["sync", *args])
    assert calls == ["status"] * 3
