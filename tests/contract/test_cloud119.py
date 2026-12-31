import io
import json
import tarfile

import pytest

from scripts import cloud119 as cli
from scripts import cloud119_remote as op

HEAD = "a" * 40
CURRENT = dict.fromkeys(op.GROUPS, op.BASE)
ROOT = cli.Path(cli.__file__).parents[1]
FIXED_FILES = ("\n".join([cli.PROXY, *op.MIGRATIONS]) + "\n").encode()


def reviewed(path):
    return (ROOT / path).read_bytes()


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
        if args[0] == "diff" and cli.PROXY in args:
            return FIXED_FILES
        if args[0] == "show":
            if args[1].split(":")[-1] in op.MIGRATIONS:
                return reviewed(args[1].split(":")[-1])
            return b"{}"
        if args[0] == "rev-parse":
            return HEAD.encode()
        if kind and args[0] == "diff" and args[5] == cli.PATHS[kind][0]:
            return b"x"
        return b""

    def remote(req, read):
        calls.append(req["action"])
        return json.dumps(
            {"current": CURRENT, "budget": {"summary": "ok", "fits": list(op.GROUPS), "reuse": []}}
        )

    monkeypatch.setattr(cli, "frontend_inputs", lambda _: cli.IMAGE_INPUTS)
    monkeypatch.setattr(cli, "git", git)
    monkeypatch.setattr(cli, "remote", remote)
    monkeypatch.setattr(cli, "archive", lambda *_: pytest.fail("read-only plan packaged sources"))
    monkeypatch.setattr(cli, "require_paired_templates", lambda *_: None)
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
            op.SCHEMA
            if "ink.npc.schema" in str(args) or "psql" in args
            else args[-1][-40:]
            if args[0] == "image"
            else f"complete 307 /portal/login healthy {versions['frontend']} {versions['api'][:12]}"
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

    monkeypatch.setattr(op, "check_schema", lambda _: None)
    monkeypatch.setattr(op, "switch", switch)
    monkeypatch.setattr(op, "docker", lambda *args: args[-1][-40:])
    target = {**CURRENT, "frontend": HEAD}
    with pytest.raises(op.Stop, match="probe"):
        op.apply(config(), target, {})
    assert seen == [target, CURRENT]


def test_only_current_development_commands_are_available():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    commands = json.loads((root / "package.json").read_text())["scripts"]
    assert not any(name.startswith("m4:") for name in commands)
    for action in ("status", "sync", "rollback"):
        assert commands[f"dev119:{action}"] == f"python3 scripts/cloud119.py {action}"
    for script in ("m4-preview.sh", "m4-frontend-slot.sh"):
        assert not (root / "scripts" / script).exists()


def test_proxy_route_change_requires_separate_cutover(monkeypatch):
    """Ordinary sync must not deploy only the application half of a CLI migration."""
    calls = []

    def git(*args):
        if args[0] == "rev-parse":
            return HEAD.encode()
        if args[0] == "show":
            if args[1].split(":")[-1] in op.MIGRATIONS:
                return reviewed(args[1].split(":")[-1])
            return b"{}"
        if args[:5] == ("diff", "--name-only", op.BASE, HEAD, "--"):
            if "deploy/nginx.m4-preview.conf" in args[5:]:
                return b"deploy/nginx.m4-preview.conf\n"
        return b""

    def remote(req, read):
        calls.append(req["action"])
        return json.dumps(
            {"current": CURRENT, "budget": {"summary": "ok", "fits": list(op.GROUPS), "reuse": []}}
        )

    monkeypatch.setattr(cli, "frontend_inputs", lambda _: cli.IMAGE_INPUTS)
    monkeypatch.setattr(cli, "git", git)
    monkeypatch.setattr(cli, "remote", remote)
    for args in ([], ["--build-only"], ["--apply"]):
        with pytest.raises(ValueError, match="需单独处理"):
            cli.main(["sync", *args])
    assert calls == ["status"] * 3
    monkeypatch.setattr(cli, "git", lambda *_: b"")
    with pytest.raises(ValueError, match="需单独处理"):
        cli.check_source(HEAD, CURRENT)


def test_prepare_has_no_apply_and_rejects_other_fixed_changes(monkeypatch):
    with pytest.raises(SystemExit) as exc:
        cli.main(["prepare-proxy", "--apply"])
    assert exc.value.code == 2
    monkeypatch.setattr(cli, "git", lambda cmd, *_: b"Dockerfile\n" if cmd == "diff" else b"")
    monkeypatch.setattr(cli, "frontend_inputs", lambda _: cli.IMAGE_INPUTS)
    with pytest.raises(ValueError, match="需单独处理"):
        cli.check_source(HEAD, op.PRE_CUTOVER, preparing=True)
    with pytest.raises(ValueError, match="运行版本变化"):
        cli.proxy_delta(HEAD, CURRENT)


@pytest.mark.parametrize("failure", ["nginx", "frontend", "drift", None])
def test_prepare_never_switches_and_requires_complete_receipt(tmp_path, monkeypatch, failure):
    import hashlib

    old, new = b"prefix\nold\nsuffix", b"prefix\nnew\nsuffix"
    monkeypatch.setattr(op, "OLD_PROXY", hashlib.sha256(old).hexdigest())
    monkeypatch.setattr(op, "NEW_PROXY", hashlib.sha256(new).hexdigest())
    with pytest.raises(op.Stop):
        op.proxy_pair(old, (b"old", b"other"))
    with pytest.raises(op.Stop):
        op.proxy_pair(old + b"!", (b"old", b"new"))
    monkeypatch.setattr(op, "DIR", tmp_path)
    monkeypatch.setattr(op, "CONF", tmp_path / "cloud.json")
    op.CONF.write_bytes(b"original")
    live = tmp_path / "cloud.conf"
    live.write_bytes(old)
    before = dict(current=op.PRE_CUTOVER, ids=dict(api="a", frontend="f", proxy="p"))
    monkeypatch.setattr(op, "state", lambda _: {} if failure == "drift" else before)
    monkeypatch.setattr(op, "mounted_proxy", lambda _: live.read_bytes())
    monkeypatch.setattr(op, "budget", lambda: None)
    monkeypatch.setattr(op, "idle", lambda: None)
    monkeypatch.setattr(op, "apply", lambda *_: pytest.fail("unexpected apply"))

    def docker(*args):
        assert args[0] in ("run", "inspect", "image")
        if args[0] == "run":
            assert args[-1] == "-t" and "--network=none" in args
            assert args[args.index("--tmpfs") + 1].startswith("/entry:")
            assert args.count("--mount") == 1
            if failure == "nginx":
                raise op.Stop("nginx")
        return HEAD

    def build(kind, *_):
        if failure == kind:
            raise op.Stop(kind)

    monkeypatch.setattr(op, "docker", docker)
    monkeypatch.setattr(op, "build", build)
    req = dict(
        target=HEAD,
        delta=(b"old", b"new"),
        archives=dict.fromkeys(op.GROUPS, ""),
        recipes=dict.fromkeys(op.GROUPS, ""),
    )
    if failure:
        with pytest.raises(op.Stop):
            op.prepare_proxy(req, {}, b"original", before)
    else:
        op.prepare_proxy(req, {}, b"original", before)
    [saved] = tmp_path.glob("proxy-prep-*")
    assert (saved / "ready.json").exists() == (failure is None)
    assert op.CONF.read_bytes() == b"original" and live.read_bytes() == old
    assert (saved / "candidate.conf").read_bytes() == new
    assert (saved / "original.conf").read_bytes() == old
    assert json.loads((saved / "before.json").read_bytes())["state"] == before


def test_after_cutover_all_revisions_and_mount_must_match(monkeypatch):
    import hashlib

    template = b"approved"
    monkeypatch.setattr(cli, "PROXY_TEMPLATE_SHA", hashlib.sha256(template).hexdigest())

    def git(*args):
        if args[0] == "show":
            if args[1].split(":")[-1] in op.MIGRATIONS:
                return reviewed(args[1].split(":")[-1])
            if args[1].endswith(":package.json"):
                return b"{}"
            return template if args[1].startswith(HEAD + ":") else b"other"
        if args[0] == "diff" and cli.PROXY in args:
            return FIXED_FILES
        return b""

    monkeypatch.setattr(cli, "frontend_inputs", lambda _: cli.IMAGE_INPUTS)
    monkeypatch.setattr(cli, "git", git)
    assert cli.check_source(HEAD, dict.fromkeys(op.GROUPS, HEAD)) == []
    with pytest.raises(ValueError, match="代理版本"):
        cli.check_source(HEAD, {"api": HEAD, "frontend": op.BASE})
    monkeypatch.setattr(op, "mounted_proxy", lambda _: b"unreviewed")
    with pytest.raises(op.Stop, match="代理配置变化"):
        op.check_live_proxy({"ids": {"proxy": "p"}})


def shared_rows():
    names = {
        op.PROJECT: "api worker callback-worker ops-worker frontend proxy model postgres redis",
        "npcink-wp119-rehearsal": "wp db edge",
        "npcink-article-milvus-dev": "milvus",
    }
    return [
        f"{project} {service} true 500000000 {1024**3}"
        for project, services in names.items()
        for service in services.split()
    ]


def test_only_paired_slice_limits_and_preserved_reserve(tmp_path):
    rows = shared_rows()
    rows[-1] = f"npcink-article-milvus-dev milvus true 1500000000 {4992 * 1024**2}"
    for cores, gib, expected in [(12, 24, "4 核 / 6.125 GiB"), (16, 32, "8 核 / 14.125 GiB")]:
        (tmp_path / "cpu.max").write_text(f"{cores * 100000} 100000\n")
        (tmp_path / "memory.max").write_text(str(gib * 1024**3))
        limits = op.slice_limits(tmp_path)
        assert expected in op.check_limits(rows, limits=limits)["summary"]
    for cpu, gib in [
        ("1200000 100000", 32),
        ("1600000 100000", 24),
        ("max 100000", 32),
        ("1600000 50000", 32),
        ("2000000 100000", 40),
    ]:
        (tmp_path / "cpu.max").write_text(cpu)
        (tmp_path / "memory.max").write_text(str(gib * 1024**3))
        with pytest.raises(op.Stop, match="个人资源上限变化"):
            op.slice_limits(tmp_path)


def test_shared_budget_boundary():
    rows = shared_rows()
    rows[-1] = f"npcink-article-milvus-dev milvus true 1500000000 {5 * 1024**3}"
    assert "7.5 核 / 17 GiB" in op.check_limits(rows)["summary"]
    for cpu, memory in [(1500000001, 5 * 1024**3), (1500000000, 5 * 1024**3 + 1)]:
        rows[-1] = f"npcink-article-milvus-dev milvus true {cpu} {memory}"
        with pytest.raises(op.Stop, match="构建余量不足"):
            op.check_limits(rows)


def test_shared_budget_rejects_drift():
    rows = shared_rows()
    for invalid in [
        rows[:9],
        rows + ["  true 0 0"],
        rows + [rows[0]],
        rows[:-1] + [rows[0]],
        rows[:-1] + [rows[-1].replace("milvus ", "other ")],
        rows[:-1] + [rows[-1].replace("true", "false")],
        rows[:-1] + [rows[-1].replace("500000000", "0")],
    ]:
        with pytest.raises(op.Stop):
            op.check_limits(invalid)


@pytest.mark.parametrize("args", [[], ["--apply"], ["--build-only"]])
def test_blocked_before_packaging(monkeypatch, args):
    def remote(req, read):
        assert read and req == {"action": "status", "target": HEAD}
        return json.dumps({"current": CURRENT, "blocked": "容量不足"})

    monkeypatch.setattr(cli, "remote", remote)
    monkeypatch.setattr(cli, "git", lambda *_: HEAD.encode())
    monkeypatch.setattr(cli, "check_source", lambda *a, **kw: ["frontend"])
    monkeypatch.setattr(cli, "archive", lambda *_: pytest.fail("unexpected archive"))
    with pytest.raises(ValueError, match="未打包"):
        cli.main(["sync", *args])


def test_bounded_qa_only_reserves_actual_serial_step():
    rows = shared_rows() + [f"ndi119qa-rev {n} true 1000000000 {1024**3}" for n in ("wp", "db")]
    rows[-3] = f"npcink-article-milvus-dev milvus true 1500000000 {4 * 1024**3}"
    cap = op.check_limits(rows)
    assert cap["fits"] == ["api"]
    op.require_capacity(cap, ["api", "frontend"], ["frontend"])
    with pytest.raises(op.Stop, match="frontend"):
        op.require_capacity(cap, ["api", "frontend"], ["api"])
    rows[-1] = rows[-1].replace("1000000000", "1000000001")
    cap = op.check_limits(rows)
    assert not cap["fits"]
    op.require_capacity(cap, ["api", "frontend"], ["api", "frontend"])


def test_preview_group_is_bounded_and_counted(monkeypatch):
    rows = shared_rows() + [
        "npcink-preview-" + "a" * 32 + " wp true 1000000000 " + str(1024**3),
        "npcink-preview-" + "a" * 32 + " db true 1000000000 " + str(2 * 1024**3),
    ]
    rows[12] = f"npcink-article-milvus-dev milvus true 1500000000 {4992 * 1024**2}"
    seen = []
    monkeypatch.setattr(
        op, "check_preview", lambda cid, project, service: seen.append((cid, project, service))
    )
    cap = op.check_limits(rows, ["id"] * len(rows))
    assert seen == [
        ("id", "npcink-preview-" + "a" * 32, "wp"),
        ("id", "npcink-preview-" + "a" * 32, "db"),
    ]
    assert cap["fits"] == ["api"]
    assert "可用 2 核 / 3.125 GiB" in cap["summary"]
    second = [row.replace("a" * 32, "b" * 32) for row in rows[-2:]]
    assert not op.check_limits(rows + second, ["id"] * (len(rows) + 2))["fits"]


def test_generic_preview_boundaries(tmp_path, monkeypatch):
    monkeypatch.setattr(op, "DIR", tmp_path / "dev119")
    project = "preview-" + "b" * 32
    root = tmp_path / "preview" / ("b" * 32)
    site = root / "site"
    site.mkdir(parents=True)
    mount = {"Source": str(site), "Type": "bind", "RW": False}
    image = "sha256:" + "a" * 64
    name = f"/{project}-web-1 {image} false 128 0 0 0 0 private private {project}_default "
    info = f"{root} true 0 private example@{image}"

    def docker(*args):
        if args[0] == "network":
            return "true"
        if args[0] == "image":
            return image
        if "working_dir" in args[2]:
            return details
        return name + json.dumps([bind])

    monkeypatch.setattr(op, "docker", docker)
    rows = shared_rows()
    rows[-1] = f"npcink-article-milvus-dev milvus true 1500000000 {4992 * 1024**2}"
    row = f"{project} web true 250000000 134217728"

    def capacity(*extra):
        return op.check_limits(rows + list(extra), ["id"] * (len(rows) + len(extra)))

    details, bind = info, mount
    assert capacity(row)["fits"] == ["api"]
    assert "3.75 核 / 6 GiB" in capacity(row)["summary"]
    for extra in [
        (row, row),
        (row.replace("250000000", "0"),),
        (row.replace("250000000", "2000000001"),),
    ]:
        with pytest.raises(op.Stop):
            capacity(*extra)
    for case in [
        (info.replace("true", "false"), mount),
        (info.replace(str(root), "/tmp"), mount),
        (info.replace("@" + image, ":latest"), mount),
        (info, dict(mount, RW=True)),
        (info, dict(mount, Source="/var/run/docker.sock")),
    ]:
        details, bind = case
        with pytest.raises(op.Stop):
            capacity(row)


def test_shared_lock_only_for_status(monkeypatch):
    monkeypatch.setattr(cli, "transport", lambda program, **kwargs: kwargs["shared"])
    assert cli.remote({"action": "status"}, True)
    for action in ("sync", "build", "rollback", "prepare-proxy"):
        assert not cli.remote({"action": action}, True)


def test_preview_isolation(monkeypatch):
    project = "npcink-preview-" + "a" * 32
    prefix = f"/{project}-wp-1 {op.PREVIEW_IMAGES['wp']} false 128 "
    prefix += f"0 0 0 0 private private {project}_default "
    mount = {
        "Type": "bind",
        "Source": str(op.DIR.parent / "wp119/wp-cli.phar"),
        "Destination": "/opt/wp-cli.phar",
        "RW": False,
    }

    def docker(*args):
        return network if args[0] == "network" else meta

    monkeypatch.setattr(op, "docker", docker)
    valid = prefix + json.dumps([mount])
    network, meta = "true", valid
    op.check_preview("id", project, "wp")
    for case in [
        ("false", valid),
        ("true", valid.replace("false 128", "true 128")),
        ("true", valid.replace("128 0", "128 1")),
        ("true", valid.replace(op.PREVIEW_IMAGES["wp"], "other")),
        ("true", prefix + json.dumps([dict(mount, RW=True)])),
        ("true", prefix + json.dumps([dict(mount, Source="/var/run/docker.sock")])),
    ]:
        network, meta = case
        with pytest.raises(op.Stop):
            op.check_preview("id", project, "wp")


def test_preview_group_rejects_partial_duplicate_or_wrong_limit(monkeypatch):
    monkeypatch.setattr(op, "check_preview", lambda *args: None)
    base = shared_rows()
    wp = "npcink-preview-" + "a" * 32 + " wp true 1000000000 " + str(1024**3)
    db = "npcink-preview-" + "a" * 32 + " db true 1000000000 " + str(2 * 1024**3)
    with pytest.raises(op.Stop):
        op.check_limits(base + [wp], ["id"] * len(base + [wp]))
    with pytest.raises(op.Stop):
        op.check_limits(base + [wp, wp, db], ["id"] * len(base + [wp, wp, db]))
    with pytest.raises(op.Stop):
        op.check_limits(
            base + [wp.replace("1000000000", "1000000001"), db], ["id"] * len(base + [wp, db])
        )


def test_qa_memory_boundary_and_rejection():
    rows = shared_rows()

    def qa(m):
        return f"ndi119qa-rev wp true 500000000 {m}"

    limit = 10 * 1024**3 - 2880 * 1024**2
    assert op.check_limits(rows + [qa(limit)])["fits"] == ["api"]
    assert not op.check_limits(rows + [qa(limit + 1)])["fits"]
    for extra in [
        [qa(0)],
        [qa(1), qa(1)],
        [qa(10 * 1024**3 + 1)],
        [qa(1).replace(" wp ", " other ")],
        [qa(1).replace("ndi119qa-rev", "unknown")],
    ]:
        with pytest.raises(op.Stop):
            op.check_limits(rows + extra)


def test_build_rechecks_cache_and_headroom(monkeypatch):
    monkeypatch.setattr(op, "budget", lambda: {"fits": [], "summary": "busy"})
    monkeypatch.setattr(op, "validate_archive", lambda *_: None)

    def docker(*args):
        if args[:2] == ("buildx", "inspect"):
            return "Driver: docker"
        if args[:2] == ("image", "ls"):
            return present
        assert args[:2] == ("image", "inspect")
        return revision if args[-1].endswith(HEAD) else "sha256:" + op.PARENTS["api"][1]

    monkeypatch.setattr(op, "docker", docker)
    present, revision = "image", HEAD
    op.build("api", HEAD, b"", "")
    revision = "bad"
    with pytest.raises(op.Stop, match="同名镜像"):
        op.build("api", HEAD, b"", "")
    present = ""
    with pytest.raises(op.Stop, match="构建余量不足"):
        op.build("api", HEAD, b"", "")


@pytest.mark.parametrize("changed", [[], ["api"], ["frontend"], ["api", "frontend"]])
def test_build_only_skips_unchanged_sources(monkeypatch, changed):
    sent = []

    def remote(req, read=False):
        if read:
            return json.dumps(
                {"current": CURRENT, "budget": {"summary": "ok", "fits": changed, "reuse": []}}
            )
        assert req["action"] == "build" and req["expected"] == {"current": CURRENT}
        sent.append(list(req["archives"]))

    def git(*args):
        if args[0] == "rev-parse":
            return HEAD.encode()
        assert args[0] == "show"
        path = args[1].split(":", 1)[1]
        if path.startswith("scripts/"):
            return (cli.Path(cli.__file__).parents[1] / path).read_bytes()
        return b"recipe"

    monkeypatch.setattr(cli, "git", git)
    monkeypatch.setattr(cli, "check_source", lambda *a, **kw: changed)
    monkeypatch.setattr(cli, "archive", lambda *_: "test")
    monkeypatch.setattr(cli, "remote", remote)
    cli.main(["sync", "--build-only"])
    assert sent == ([changed] if changed else [])


def test_proxy_preparation_only_adds_resources(monkeypatch):
    new = reviewed(cli.PROXY)
    assert new.count(b"|cli-resources") == 1 and b"editor-adoption" not in new
    old = new.replace(b"|cli-resources", b"")
    files = {op.DEPLOYED_REVISION: old, HEAD: new}
    monkeypatch.setattr(cli, "git", lambda cmd, path: files[path.split(":")[0]])
    before, after = cli.proxy_delta(HEAD, op.PRE_CUTOVER)
    assert old.replace(before, after) == new and new.replace(after, before) == old
    with pytest.raises(ValueError, match="代理版本"):
        cli.require_paired_templates(HEAD, op.DEPLOYED_REVISION)
    files[HEAD] = new.replace(b"|agent-feedback", b"")
    with pytest.raises(ValueError, match="代理模板"):
        cli.proxy_delta(HEAD, op.PRE_CUTOVER)


@pytest.mark.parametrize(
    "label,db",
    [
        ("", "20261222_0097"),
        ("20261220_0096", op.SCHEMA),
        (op.SCHEMA, "20261220_0096"),
        (op.SCHEMA, op.SCHEMA + "\nother"),
    ],
)
def test_schema_drift_blocks_before_switch(monkeypatch, label, db):
    def docker(*args):
        if "psql" in args:
            return db
        return label if "ink.npc.schema" in str(args) else args[-1][-40:]

    monkeypatch.setattr(op, "docker", docker)
    monkeypatch.setattr(op, "switch", lambda *_: pytest.fail("changed live config"))
    with pytest.raises(op.Stop, match="迁移头"):
        op.apply(config(), {**CURRENT, "api": HEAD}, {})


def test_health_alone_is_not_readiness(monkeypatch):
    monkeypatch.setattr(op, "write", lambda *_: None)
    monkeypatch.setattr(op, "compose", lambda *_: None)
    monkeypatch.setattr(op, "snapshot", lambda _: (CURRENT, {}))
    monkeypatch.setattr(op.time, "sleep", lambda _: None)

    def docker(*args):
        assert "/portal/connect" in args[-1]
        return f"complete 503  healthy {op.BASE} {op.BASE[:12]}"

    monkeypatch.setattr(op, "docker", docker)
    with pytest.raises(op.Stop, match="Portal"):
        op.switch(config(), [], {})


@pytest.mark.parametrize("bad", [None, *op.MIGRATIONS, "missing", "duplicate"])
def test_only_reviewed_migration_allowed(bad):
    out = io.BytesIO()
    paths = list(op.MIGRATIONS)
    if bad == "missing":
        paths.pop()
    if bad == "duplicate":
        paths.append(paths[0])
    with tarfile.open(fileobj=out, mode="w:gz") as archive:
        for path in paths:
            data = b"changed" if bad == path else reviewed(path)
            f = tarfile.TarInfo(path)
            f.size = len(data)
            archive.addfile(f, io.BytesIO(data))
    if bad:
        with pytest.raises(op.Stop):
            op.validate_archive(out.getvalue(), "api")
    else:
        op.validate_archive(out.getvalue(), "api")


@pytest.mark.parametrize("bad", ["none", "content", "extra"])
def test_exact_schema_delta_triggers_api_build(monkeypatch, bad):

    def git(*args):
        if args[0] == "diff" and cli.PROXY in args:
            extra = "migrations/extra.py\n" if bad == "extra" else ""
            return FIXED_FILES + extra.encode()
        if args[0] == "show":
            if (path := args[1].split(":")[-1]) in op.MIGRATIONS:
                return b"changed" if bad == "content" else reviewed(path)
            return b"{}"
        if args[0] == "diff" and set(op.MIGRATIONS).issubset(args):
            return FIXED_FILES
        return b""

    monkeypatch.setattr(cli, "frontend_inputs", lambda _: cli.IMAGE_INPUTS)
    monkeypatch.setattr(cli, "git", git)
    monkeypatch.setattr(cli, "require_paired_templates", lambda *_: None)
    if bad == "none":
        assert cli.check_source(HEAD, CURRENT) == ["api"]
    else:
        with pytest.raises(ValueError, match="迁移"):
            cli.check_source(HEAD, CURRENT)


@pytest.mark.parametrize(
    "drift",
    [
        None,
        "upgrade",
        "scripts",
        "dependencies",
        "deployed",
        "migration",
        "proxy",
        "lock",
        "workspace",
        "prepare",
        "revert",
    ],
)
def test_reviewed_frontend_manifest_requires_both_revisions(monkeypatch, drift):
    import hashlib

    reviewed = b'{"scripts":{"test":"reviewed"}}'

    def fingerprint(data):
        return hashlib.sha256(hashlib.sha256(data).digest() * 3).hexdigest()

    monkeypatch.setattr(cli, "IMAGE_INPUTS", fingerprint(reviewed))
    monkeypatch.setattr(cli, "PREVIOUS_INPUTS", fingerprint(b"old"))
    monkeypatch.setattr(cli, "PROXY_TEMPLATE_SHA", hashlib.sha256(b"proxy").hexdigest())
    monkeypatch.setattr(
        op, "MIGRATIONS", dict.fromkeys(op.MIGRATIONS, hashlib.sha256(b"migration").hexdigest())
    )

    def git(cmd, *args):
        if cmd == "diff" and cli.PROXY in args:
            files = [cli.PROXY, cli.FRONTEND_INPUTS[0], *op.MIGRATIONS, *cli.FRONTEND_INPUTS[1:]]
            return ("\n".join(files) + "\n").encode()
        if cmd == "diff" and "app" in args:
            return b"app/runtime.py\n"
        if cmd == "show":
            rev, path = args[0].split(":")
            if path in cli.FRONTEND_INPUTS:
                if (
                    drift == "upgrade"
                    and rev == CURRENT["frontend"]
                    or drift == "revert"
                    and rev == HEAD
                ):
                    return b"old"
                if (
                    drift == "lock"
                    and path == "pnpm-lock.yaml"
                    or drift == "workspace"
                    and path == "pnpm-workspace.yaml"
                ):
                    return b"unexpected"
                if rev == HEAD and drift in ("scripts", "dependencies"):
                    return json.dumps({drift: {"new": "1"}}).encode()
                return b"{}" if rev == CURRENT["frontend"] and drift == "deployed" else reviewed
            if path in op.MIGRATIONS:
                return b"changed" if drift == "migration" else b"migration"
            if path == cli.PROXY:
                return b"changed" if drift == "proxy" else b"proxy"
            return b"{}"
        return b""

    monkeypatch.setattr(cli, "git", git)
    if drift == "upgrade":
        assert cli.check_source(HEAD, CURRENT) == ["api", "frontend"]
    elif drift is None:
        assert cli.check_source(HEAD, CURRENT) == ["api"]
    else:
        with pytest.raises(ValueError):
            cli.check_source(HEAD, CURRENT, preparing=drift == "prepare")


def test_optional_preview_connection_mount(monkeypatch, tmp_path):
    import socket

    monkeypatch.setattr(op, "DIR", tmp_path / "dev119")
    project = "npcink-preview-" + "a" * 32
    path = tmp_path / "wp119/web/connect.sock"
    path.parent.mkdir(parents=True)
    mount = dict(Type="bind", Source=str(path), Destination="/run/wp119-connect.sock", RW=False)

    def verify(item, service="wp"):
        prefix = f"/{project}-{service}-1 {op.PREVIEW_IMAGES[service]} false 128 "
        meta = prefix + f"0 0 0 0 private private {project}_default " + json.dumps([item])
        monkeypatch.setattr(op, "docker", lambda *a: "true" if a[0] == "network" else meta)
        op.check_preview("id", project, service)

    with pytest.raises(op.Stop):
        verify(mount)
    with socket.socket(socket.AF_UNIX) as listener:
        monkeypatch.chdir(path.parent)
        listener.bind(path.name)
        verify(mount)
        for bad in [
            dict(mount, Source=str(path.parent)),
            dict(mount, Source=str(path.with_name("preview.sock"))),
            dict(mount, RW=True),
            dict(mount, Destination="/run/other.sock"),
        ]:
            with pytest.raises(op.Stop):
                verify(bad)
        with pytest.raises(op.Stop):
            verify(mount, "db")
        path.rename("preview.sock")
        path.symlink_to("preview.sock")
        with pytest.raises(op.Stop):
            verify(mount)


@pytest.mark.parametrize("case", ["match", "stale", "missing", "dirty", "moved", "fork", "offline"])
def test_shared_sync_mainline_gate(monkeypatch, case):
    def git(*args):
        if args == ("remote", "get-url", "origin"):
            if case == "fork":
                return b"https://github.com/fork/npcink-ai-cloud.git"
            return b"https://github.com/npcink/npcink-ai-cloud.git\n"
        if args == ("ls-remote", "--exit-code", "--refs", "origin", "refs/heads/master"):
            if case == "offline":
                raise OSError()
            if case == "missing":
                return b""
            rev = op.BASE if case == "stale" else HEAD
            return f"{rev}\trefs/heads/master\n".encode()
        if args == ("rev-parse", "HEAD"):
            return (op.BASE if case == "moved" else HEAD).encode()
        assert args == ("status", "--porcelain", "-uall")
        return b"?? screenshot.png" if case == "dirty" else b""

    monkeypatch.setattr(cli, "git", git)
    if case == "match":
        cli.require_current_master(HEAD)
    else:
        with pytest.raises(OSError if case == "offline" else ValueError):
            cli.require_current_master(HEAD)


def test_apply_must_pass_mainline_gate_before_remote_write(monkeypatch):
    def remote(req, read=False):
        assert read and req["action"] == "status"
        return json.dumps(
            {"current": CURRENT, "budget": {"summary": "ok", "fits": ["api"], "reuse": []}}
        )

    def git(*args):
        if args[0] == "rev-parse":
            return HEAD.encode()
        if args[0] == "show":
            return (cli.Path(cli.__file__).parents[1] / args[1].split(":")[1]).read_bytes()
        assert args[0] == "remote"
        return b"wrong-origin"

    monkeypatch.setattr(cli, "git", git)
    monkeypatch.setattr(cli, "check_source", lambda *a, **kw: ["api"])
    monkeypatch.setattr(cli, "archive", lambda *_: "test")
    monkeypatch.setattr(cli, "remote", remote)
    with pytest.raises(ValueError, match="GitHub origin"):
        plan_id = cli.sync_plan_id(HEAD, {"current": CURRENT}, ["api"], [])
        cli.main(["sync", "--apply", "--plan-id", plan_id])


def test_checked_in_frontend_matches_offline_parent(monkeypatch):
    root = cli.Path(cli.__file__).parents[1]
    monkeypatch.setattr(cli, "git", lambda cmd, spec: (root / spec.split(":", 1)[1]).read_bytes())
    assert cli.frontend_inputs(HEAD) == cli.IMAGE_INPUTS
    recipe = (root / "deploy/Dockerfile.119-sync-frontend").read_text().splitlines()
    assert "FROM " + op.TAGS["frontend"] + op.PARENTS["frontend"][0] in recipe


@pytest.mark.parametrize("drift", [None, "recipe", "frontend", "revision"])
def test_paired_resource_transition(monkeypatch, drift):
    def git(cmd, *args):
        if cmd == "diff":
            if cli.PROXY in args:
                return FIXED_FILES
            if "deploy/Dockerfile.119-sync-*" in args:
                return (cli.API_RECIPE + "\n").encode() + (
                    b"frontend\n" if drift == "frontend" else b""
                )
            return b"changed"
        if cmd == "show":
            rev, path = args[0].split(":")
            if path == "package.json":
                return b"{}"
            if path == cli.PROXY and rev != HEAD:
                return reviewed(path).replace(b"|cli-resources", b"")
            if path == cli.API_RECIPE and drift == "recipe":
                return b"changed"
            return reviewed(path)
        return b""

    monkeypatch.setattr(cli, "git", git)
    monkeypatch.setattr(cli, "frontend_inputs", lambda _: cli.IMAGE_INPUTS)
    current = dict(op.PRE_CUTOVER)
    if drift == "revision":
        current["frontend"] = op.BASE
    for preparing in (True, False):
        if drift:
            with pytest.raises(ValueError):
                cli.check_source(HEAD, current, preparing=preparing)
        else:
            assert cli.check_source(HEAD, current, preparing=preparing) == ["api", "frontend"]


@pytest.mark.parametrize("case", ["master", "candidate", "offline"])
@pytest.mark.parametrize("fits", [[], ["api"]])
def test_sync_plan_checks_mainline_without_packaging(monkeypatch, capsys, case, fits):
    def remote(req, read):
        assert read and req == {"action": "status", "target": HEAD}
        return json.dumps(
            {"current": CURRENT, "budget": {"summary": "ok", "fits": fits, "reuse": []}}
        )

    def verify(head):
        assert head == HEAD
        if case == "candidate":
            raise ValueError("版本不一致")
        if case == "offline":
            raise OSError()

    monkeypatch.setattr(cli, "remote", remote)
    monkeypatch.setattr(cli, "git", lambda *_: HEAD.encode())
    monkeypatch.setattr(cli, "check_source", lambda *a, **kw: ["api"])
    monkeypatch.setattr(cli, "require_current_master", verify)
    monkeypatch.setattr(cli, "archive", lambda *_: pytest.fail("unexpected archive"))
    if fits:
        cli.main(["sync"])
    else:
        with pytest.raises(op.Stop, match="构建余量不足"):
            cli.main(["sync"])
    output = capsys.readouterr().out
    assert "api 需要构建" in output and "回退基线" in output
    assert ("--apply" in output) == (case == "master" and bool(fits))
    assert ("不能更新常驻" in output) == (case != "master")


@pytest.mark.parametrize(
    "drift", ["missing", "target", "current", "ids", "previous", "reuse", "scope", "none"]
)
def test_sync_handoff_rechecks_plan_before_packaging(monkeypatch, capsys, drift):
    status = {"current": CURRENT, "previous": None, "ids": {"api": "original"}}
    budget = {"summary": "ok", "fits": list(op.GROUPS), "reuse": []}
    target = HEAD
    change = ["api"]
    writes = []

    def remote(req, read=False):
        if read:
            return json.dumps({**status, "budget": budget})
        writes.append(req)

    def git(cmd, spec):
        return target.encode() if cmd == "rev-parse" else reviewed(spec.split(":")[1])

    def archive(*_):
        assert drift == "none"
        return "test"

    monkeypatch.setattr(cli, "remote", remote)
    monkeypatch.setattr(cli, "git", git)
    monkeypatch.setattr(cli, "check_source", lambda *a, **kw: change)
    monkeypatch.setattr(cli, "require_current_master", lambda *_: None)
    monkeypatch.setattr(cli, "archive", archive)
    cli.main(["sync"])
    args = capsys.readouterr().out.splitlines()[-1].split()[3:]
    assert args[:2] == ["--apply", "--plan-id"]
    if drift == "missing":
        args = ["--apply"]
    elif drift == "target":
        target = "b" * 40
    elif drift in status:
        status[drift] = {"api": "b" * 40, "frontend": "b" * 40}
    elif drift == "reuse":
        budget["reuse"] = ["api"]
    elif drift == "scope":
        change.append("frontend")
    else:
        budget["summary"] = "more capacity"
        cli.main(["sync", *args])
        assert len(writes) == 1 and writes[0]["expected"] == status
        return
    with pytest.raises(ValueError, match="计划摘要"):
        cli.main(["sync", *args])
    assert not writes
