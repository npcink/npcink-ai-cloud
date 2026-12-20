"""Sent over stdin by dev119.py under the existing P3.1 lock. No direct CLI."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

BASE = "b4325a902e42d5923309865fa4bb685ba5276440"
PARENT = "sha256:b7f155e6372459bbcc6d120579b958dbbdd88f22366f6c772a541949110f7c11"
PROJECT = "npcink-cloud-119-candidate-p31"
TAG = "npcink-cloud-119-frontend:"
FRONT = PROJECT + "-frontend-1"
SRC = Path.home() / "npcink/p31/src"
FILES = [
    "-f",
    "docker-compose.dev.yml",
    "-f",
    "docker-compose.119-candidate.yml",
    "-f",
    "docker-compose.119-access.yml",
]
SERVICES = {"api", "postgres", "redis", "proxy", "frontend"}


class Stop(ValueError):
    """Only fixed, public diagnostics may reach the operator."""


def require(ok, message):
    if not ok:
        raise Stop(message)


def revision(value):
    require(
        re.fullmatch("[0-9a-f]{40}", value)
        and not value.startswith(("4dab6be760e4", "7230ae18b01c")),
        "需要非演练版本的完整 SHA",
    )
    return value


def docker(*args, timeout=30, rev=None):
    env = dict(os.environ)
    if rev:
        env["C119_FRONTEND_REVISION"] = rev
    return subprocess.check_output(
        ["docker", "--context", "rootless", *args],
        env=env,
        cwd=SRC,
        timeout=timeout,
        stdin=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        text=True,
    ).strip()


def compose(*args, overlay=None, rev=BASE, timeout=30):
    extra = [] if rev == BASE else ["-f", str(overlay)]
    return docker(
        "compose",
        "--env-file",
        str(SRC.parent / "private.env"),
        *FILES,
        *extra,
        *args,
        rev=rev if extra else None,
        timeout=timeout,
    )


def verify_workspace(checks):
    uid = os.getuid()
    require(uid == 1001 and Path.cwd() == SRC.parents[1], "账户或工作目录不符")
    for path in (Path.home(), Path.cwd(), SRC.parent, SRC, SRC.parent / "private.env"):
        st = path.lstat()
        require(
            st.st_uid == uid
            and st.st_mode == (0o100600 if path.name == "private.env" else 0o40700),
            "目录或权限异常",
        )
    for name, digest in checks.items():
        path = SRC / name
        require(
            path.resolve() == path and hashlib.sha256(path.read_bytes()).hexdigest() == digest,
            "P3.1 文件漂移",
        )
    sys.path.insert(0, str(SRC / "scripts"))
    import check_119_rehearsal

    check_119_rehearsal.check_identity()
    require(
        json.loads((Path.home() / ".config/docker/daemon.json").read_text())["cgroup-parent"]
        == "npcink.slice",
        "资源组不符",
    )


def image(rev):
    fmt = (
        "{{.Id}} {{.Os}}/{{.Architecture}} {{.Config.WorkingDir}} "
        '{{index .Config.Labels "org.opencontainers.image.revision"}} '
        '{{index .Config.Labels "npcink.p31.recipe"}}'
    )
    fields = docker("image", "inspect", TAG + revision(rev), "-f", fmt).split()
    require(fields[1:4] == ["linux/amd64", "/app/frontend", rev], "镜像元数据异常")
    require(
        fields[0] == PARENT if rev == BASE else fields[4:] == ["standalone-v1"],
        "非已知基线或预编译镜像",
    )
    return fields[0]


def snapshot():
    fmt = (
        "{{.Name}} {{.Id}} {{.Config.Image}} {{.Image}} {{.State.Status}} "
        '{{with index .State "Health"}}{{.Status}}{{else}}none{{end}} '
        '{{index .Config.Labels "com.docker.compose.project"}} '
        '{{index .Config.Labels "com.docker.compose.project.working_dir"}} '
        "{{.HostConfig.NetworkMode}} {{len .HostConfig.PortBindings}} {{.HostConfig.Privileged}}"
    )
    names = {PROJECT + "-" + s + "-1" for s in SERVICES}
    actual = docker(
        "ps",
        "-a",
        "--filter",
        "label=com.docker.compose.project=" + PROJECT,
        "--format",
        "{{.Names}}",
    )
    require(set(actual.splitlines()) == names, "项目服务集合异常")
    rows = {}
    for line in docker("inspect", "--type", "container", "-f", fmt, *sorted(names)).splitlines():
        name, cid, tag, iid, state, health, *scope = line.split()
        require(
            scope == [PROJECT, str(SRC), PROJECT + "_default", "0", "false"],
            "项目归属、网络或端口不符",
        )
        rows[name.lstrip("/")] = (cid, tag, iid, state, health)
    require(rows.keys() == names, "项目容器缺失")
    return rows


def healthy(rows):
    return all(r[3:] == ("running", "healthy") for r in rows.values())


def budget():
    memory = next(
        x for x in Path("/proc/meminfo").read_text().splitlines() if x.startswith("MemAvailable:")
    )
    require(
        os.getloadavg()[0] < 8
        and int(memory.split()[1]) >= 32 * 2**20
        and shutil.disk_usage(SRC).free >= 100 * 2**30,
        "共享机负载或可用资源不符合要求",
    )


def validate_models(overlay, revisions):
    import check_119_access as access

    inputs = dict(
        line.split("=", 1) for line in (SRC.parent / "private.env").read_text().splitlines()
    )
    require(inputs["C119_REVISION"] == BASE, "原始版本漂移")
    for flags in ([], ["--profile", "*"]):
        args = [*flags, "config", "--format", "json"]
        original = json.loads(compose(*args))
        if flags:
            before = json.loads(
                docker("compose", "--env-file", str(SRC.parent / "private.env"), *FILES[:-2], *args)
            )
            access.validate(before, inputs, original)
        else:
            require(
                original["name"] == PROJECT and set(original["services"]) == SERVICES,
                "项目模型异常",
            )
        for rev in revisions:
            expected = copy.deepcopy(original)
            front = expected["services"]["frontend"]
            front["image"] = TAG + rev
            front["environment"]["NPCINK_CLOUD_FRONTEND_REVISION"] = rev
            require(
                json.loads(compose(*args, overlay=overlay, rev=rev)) == expected, "前端覆盖超出两项"
            )


def build(path, req):
    target = req["target"]
    require(not docker("image", "ls", "-q", TAG + target), "标签已存在，禁止覆盖")
    require(
        re.search(r"(?m)^Driver:\s+docker\s*$", docker("buildx", "inspect", "rootless")),
        "构建器异常",
    )
    ctx = path / "build"
    ctx.mkdir()
    (ctx / "Dockerfile").write_bytes(req["recipe"])
    (ctx / "page.tsx").write_bytes(req["page"])
    require(
        hashlib.sha256((ctx / "page.tsx").read_bytes()).hexdigest() == req["page_hash"],
        "传输摘要不符",
    )
    start = time.monotonic()
    docker(
        "buildx",
        "build",
        "--builder",
        "rootless",
        "--load",
        "--pull=false",
        "--network=none",
        "--platform",
        "linux/amd64",
        "--provenance=false",
        "--resource",
        "memory=4g",
        "--resource",
        "cpu-quota=200000",
        "--resource",
        "cpu-period=100000",
        "--build-arg",
        "NPCINK_CLOUD_FRONTEND_REVISION=" + target,
        "--label",
        "npcink.p31.recipe=standalone-v1",
        "--label",
        "org.opencontainers.image.revision=" + target,
        "-t",
        TAG + target,
        str(ctx),
        timeout=600,
    )
    print("build seconds", round(time.monotonic() - start, 1))


def probe(rev):
    # Never print health bodies or container environments.
    js = (
        "fetch('http://127.0.0.1:3000/api/health',{redirect:'error'})"
        ".then(async r=>{if(!r.ok)process.exit(1);console.log(await r.text())})"
    )
    data = json.loads(docker("exec", FRONT, "node", "-e", js, timeout=12))
    dep = data["deployment"]
    require(
        data["status"] == "healthy"
        and data["scope"] == "website_and_portal_api_entry"
        and data["revision"] == dep["frontend_revision"] == rev
        and dep["backend_revision"] == BASE[:12]
        and dep["release"] == dep["backend_release"] == "119-candidate"
        and dep["backend_source_dirty"] is False,
        "健康或版本不符",
    )


def page_hash():
    return docker("exec", FRONT, "sha256sum", "/app/frontend/src/app/page.tsx").split()[0]


def swap(overlay, rev, iid, others, expected_page):
    require(image(rev) == iid, "目标标签漂移")
    t = time.monotonic()
    compose(
        "up",
        "-d",
        "--no-deps",
        "--no-build",
        "--pull",
        "never",
        "frontend",
        overlay=overlay,
        rev=rev,
        timeout=105,
    )
    while time.monotonic() - t < 350:
        rows = snapshot()
        front = rows.pop(FRONT)
        require(rows == others and front[1:4] == (TAG + rev, iid, "running"), "服务或镜像异常")
        if front[4] == "healthy":
            probe(rev)
            require(page_hash() == expected_page, "首页源码摘要不符")
            print("healthy", rev, iid, "switch seconds", round(time.monotonic() - t, 1))
            return
        require(front[4] == "starting", "前端不健康")
        time.sleep(2)
    raise TimeoutError


def execute(req):
    rows = snapshot()
    cid, tag, iid, state, health = rows[FRONT]
    old = revision(tag.removeprefix(TAG))
    require(tag == TAG + old and image(old) == iid, "当前镜像标签漂移")
    print(
        "frontend",
        old,
        iid,
        cid,
        state,
        health,
        "healthy services",
        sum(r[3:] == ("running", "healthy") for r in rows.values()),
    )
    if req["action"] == "status":
        return
    target = revision(req["target"])
    require(
        req["action"] in ("sync", "rollback") and old == req["current"] and old != target,
        "操作或当前版本不符",
    )
    require(healthy(rows), "要求原五服务已运行且健康；不会自动启动")
    require(
        docker("network", "inspect", PROJECT + "_default", "-f", "{{.Internal}}") == "true",
        "网络异常",
    )
    image(BASE)
    probe(old)
    old_page = page_hash()
    budget()
    with tempfile.TemporaryDirectory(dir=Path.cwd(), prefix=".front-") as tmp:
        path = Path(tmp)
        overlay = path / "frontend.yml"
        overlay.write_bytes(req["overlay"])
        validate_models(overlay, (old, target))
        if req["action"] == "sync":
            image(BASE)
            build(path, req)
        new_id = image(target)
        print("target", target, new_id)
        budget()
        require(image(old) == iid and snapshot() == rows, "构建期间现场改变，未切换")
        others = {k: v for k, v in rows.items() if k != FRONT}
        try:
            swap(overlay, target, new_id, others, req["page_hash"])
        except Exception:
            now = snapshot()
            failed = now.pop(FRONT)
            if now == others and failed[1:3] == (TAG + target, new_id):
                print("切换未通过，尝试恢复原镜像")
                swap(overlay, old, iid, others, old_page)
            raise


def main(req):
    os.umask(0o077)
    os.environ.clear()
    os.environ.update(
        HOME=str(Path.home()),
        PATH="/usr/bin:/bin",
        XDG_RUNTIME_DIR=f"/run/user/{os.getuid()}",
        LC_ALL="C",
    )
    try:
        verify_workspace(req["checks"])
        execute(req)
    except Stop as exc:
        print("STOP:", exc)
        raise SystemExit(1) from None
