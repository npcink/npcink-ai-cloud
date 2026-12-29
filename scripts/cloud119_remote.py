"""Run via the dxy-only SSH transport under the existing exclusive project lock."""

from __future__ import annotations

import base64
import copy
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

BASE = "88dbfc0d72919bbd33a52a30cfa1a25269c5bf63"
SCHEMA = "20261229_0098"
MIGRATIONS = {
    "migrations/versions/20261222_0097_index_claim_scope.py": (
        "1a4aedc9384b3aa95accd0e2d1564f4f8089326d7c01f4aa69270f10c532e196"
    ),
    "migrations/versions/20261229_0098_admin_cli_resource_read.py": (
        "30065c15a4bd204154af6f1cd170c929d532b071126fd8f0b0bd3495d7a1b97f"
    ),
}
PROJECT = "npcink-cloud-119-dev"
DIR = Path.home() / "npcink/dev119"
CONF = DIR / "cloud.json"
HISTORY = DIR / "last-code.json"
GROUPS = {"api": ["api", "worker", "callback-worker", "ops-worker"], "frontend": ["frontend"]}
CLOUD_SERVICES = {"model", "postgres", "redis", "proxy", *GROUPS["api"], "frontend"}
TAGS = {"api": "npcink-cloud-119-runtime:", "frontend": "npcink-cloud-119-frontend:"}
KEYS = {
    "api": "NPCINK_CLOUD_DEPLOYMENT_SOURCE_REVISION",
    "frontend": "NPCINK_CLOUD_FRONTEND_REVISION",
}
PARENTS = {
    "api": (BASE, "77d4f080074be99925d5956206bee3bf182dc8af76023bb6abc50d6daf8378a1"),
    "frontend": (
        "d095eb1b344249aad5ee043d890d83e8a7b6aaa2",
        "92bed716a299193b3c79212d3a97b99670a55bf21ea45d747fb5f5a437835a55",
    ),
}


def valid(s):
    return isinstance(s, str) and bool(re.fullmatch("[0-9a-f]{40}", s))


class Stop(ValueError):
    pass


def check(ok, msg):
    if not ok:
        raise Stop(msg)


def validate_archive(blob, kind):
    check(len(blob) < 16 * 1024**2, "源码包过大")
    pending = dict(MIGRATIONS)
    total = 0
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as files:
        for f in files:
            path = Path(f.name)
            total += f.size
            allowed = path.parts[0] == ("app" if kind == "api" else "frontend") or (
                kind == "frontend" and f.name == "package.json"
            )
            if kind == "api" and f.isdir() and f.name in ("migrations", "migrations/versions"):
                allowed = True
            if kind == "api" and f.name in pending and f.isfile():
                allowed = f.size < 65536 and hashlib.sha256(
                    files.extractfile(f).read()
                ).hexdigest() == pending.pop(f.name)
            check(
                allowed
                and not path.is_absolute()
                and not any(s.startswith(".") and s != ".well-known" for s in path.parts)
                and (f.isdir() or f.isfile())
                and path.suffix not in (".pem", ".key", ".p12")
                and total < 64 * 1024**2,
                "拒绝非源码、隐藏文件、链接或异常归档",
            )
    check(kind != "api" or not pending, "迁移文件缺失")
    check(total > 0, "空源码包")


def docker(*args, timeout=30):
    return subprocess.check_output(
        ["docker", "--context", "rootless", *args],
        cwd=DIR,
        stdin=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        text=True,
        timeout=timeout,
    ).strip()


def compose(*args):
    return docker("compose", "-f", "model.yml", "-f", "cloud.json", *args, timeout=210)


def version(config):
    result = {}
    for key, names in GROUPS.items():
        for n in names:
            svc = config["services"][n]
            rev = svc["environment"][KEYS[key]]
            check(
                valid(rev)
                and result.setdefault(key, rev) == rev
                and svc["image"] == TAGS[key] + rev,
                "服务版本不一致",
            )
    return result


def changed_config(config, target):
    new = copy.deepcopy(config)
    for key, rev in target.items():
        check(valid(rev), "非法版本")
        for service in GROUPS[key]:
            svc = new["services"][service]
            svc["image"] = TAGS[key] + rev
            svc["environment"][KEYS[key]] = rev
    return new


def snapshot(config):
    vs = version(config)
    names = set(config["services"]) | {"model"}
    check(
        names == CLOUD_SERVICES,
        "项目服务集合不符",
    )
    fmt = (
        "{{.Name}} {{.Id}} {{.State.Running}} "
        '{{with index .State "Health"}}{{.Status}}{{else}}none{{end}} '
        "{{.HostConfig.Privileged}} {{len .HostConfig.PortBindings}} "
        '{{.Image}} {{index .Config.Labels "com.docker.compose.project.working_dir"}}'
    )
    rows = docker(
        "inspect", "-f", fmt, *[PROJECT + "-" + n + "-1" for n in sorted(names)]
    ).splitlines()
    ids = {}
    check(len(rows) == len(names), "容器缺失")
    for n, line in zip(sorted(names), rows, strict=True):
        x = line.split()
        check(
            len(x) == 8
            and x[0] == "/" + PROJECT + "-" + n + "-1"
            and x[2] == "true"
            and x[3] in ("healthy", "none")
            and x[4:6] == ["false", "0"]
            and x[7] == str(DIR),
            "容器未就绪或项目边界变化",
        )
        if n in config["services"]:
            check(
                x[6] == docker("image", "inspect", "-f", "{{.Id}}", config["services"][n]["image"]),
                "镜像漂移",
            )
        ids[n] = x[1]
    return vs, ids


def state(config):
    current, ids = snapshot(config)
    prev = None
    if HISTORY.exists():
        record = json.loads(HISTORY.read_bytes())
        if record["after"] == current:
            prev = record["before"]
    return dict(current=current, previous=prev, ids=ids)


# CPU cores and MiB; serial builds reserve only the step that actually runs.
BUILD_LIMITS = {"api": (2, 2880), "frontend": (4, 6144)}


PREVIEW_IMAGES = {
    "wp": "sha256:cbb5592372c7128bcd9cc29cf306a1e56f52a0e6df367e947e9c7514bcd09710",
    "db": "sha256:539c92df902f18a8128404ed8f13ed30a5fb12ae6b0849187aafaa0e278cf7c0",
}


def check_preview(cid, project, service, *, generic=False):
    # Inspect only isolation metadata, never the container's environment.
    fmt = (
        "{{.Name}} {{.Image}} {{.HostConfig.Privileged}} {{.HostConfig.PidsLimit}} "
        "{{len .HostConfig.PortBindings}} {{len .HostConfig.CapAdd}} "
        "{{len .HostConfig.Devices}} {{len .HostConfig.SecurityOpt}} "
        "{{.HostConfig.IpcMode}} {{if .HostConfig.PidMode}}pid{{else}}private{{end}} "
        "{{range $name, $_ := .NetworkSettings.Networks}}{{$name}} {{end}}{{json .Mounts}}"
    )
    meta = docker("inspect", "-f", fmt, cid).split(maxsplit=11)
    net = project + "_default"
    if generic:
        root = DIR.parent / "preview" / project.removeprefix("preview-")
        fmt = (
            '{{index .Config.Labels "com.docker.compose.project.working_dir"}} '
            "{{.HostConfig.ReadonlyRootfs}} {{len .HostConfig.DeviceRequests}} "
            "{{if .HostConfig.UTSMode}}shared{{else}}private{{end}} {{.Config.Image}}"
        )
        details = docker("inspect", "-f", fmt, cid).split()
        check(
            len(details) == 5
            and details[:4] == [str(root), "true", "0", "private"]
            and re.fullmatch(r"[a-z0-9][a-z0-9./:_-]*@sha256:[0-9a-f]{64}", details[4]),
            "预览目录、权限或镜像摘要不符",
        )
        image = docker("image", "inspect", "-f", "{{.Id}}", details[4])
    else:
        image = PREVIEW_IMAGES[service]
    check(
        len(meta) == 12
        and meta[:11]
        == [
            f"/{project}-{service}-1",
            image,
            "false",
            "128",
            "0",
            "0",
            "0",
            "0",
            "private",
            "private",
            net,
        ]
        and docker("network", "inspect", "-f", "{{.Internal}}", net) == "true",
        "预览容器隔离不符",
    )
    mounts = json.loads(meta[-1])
    if generic:
        for mount in mounts:
            source = Path(mount["Source"])
            check(
                mount["Type"] == "bind"
                and mount["RW"] is False
                and source.parent == root
                and re.fullmatch(r"[a-z][a-z0-9_-]*", source.name)
                and source.resolve(strict=True) == source
                and source.is_dir(),
                "预览挂载不符",
            )
        return
    root = DIR.parent / "wp-preview" / project.removeprefix("npcink-preview-")
    allowed = {"/run/secrets/db_pass": root / "private/db_pass"}
    if service == "db":
        allowed["/run/secrets/root_pass"] = root / "private/root_pass"
    else:
        allowed["/opt/wp-cli.phar"] = DIR.parent / "wp119/wp-cli.phar"
    for mount in mounts:
        dest = mount["Destination"]
        if service == "wp" and dest == "/run/wp119-connect.sock":
            # Only the narrow listener, never the WP or Cloud preview socket/directory.
            sock = DIR.parent / "wp119/web/connect.sock"
            check(sock.resolve() == sock and sock.is_socket(), "预览连接入口无效")
            allowed[dest] = sock
        if service == "wp" and re.fullmatch(
            r"/var/www/html/wp-content/plugins/npcink-[a-z0-9-]+", dest
        ):
            allowed[dest] = root / "plugins" / Path(dest).name
        check(
            mount["Type"] == "bind"
            and mount["RW"] is False
            and allowed.get(dest) == Path(mount["Source"]),
            "预览挂载不符",
        )


def slice_limits(group):
    cpu = (group / "cpu.max").read_text().strip()
    memory = (group / "memory.max").read_text().strip()
    for cores, gib in ((12, 24), (16, 32)):
        if cpu == f"{cores * 100000} 100000" and memory == str(gib * 1024**3):
            return cores, gib
    raise Stop("个人资源上限变化")


def budget():
    group = Path("/sys/fs/cgroup/user.slice/user-1001.slice/user@1001.service/npcink.slice")
    limits = slice_limits(group)
    check(
        os.getloadavg()[0] < 8
        and shutil.disk_usage(DIR).free >= 100 * 1024**3
        and int(Path("/proc/meminfo").read_text().split("MemAvailable:")[1].split()[0])
        >= 32 * 1024**2,
        "共享机繁忙或空间不足",
    )
    ids = docker("ps", "-q").splitlines()
    check(ids, "未找到运行中的容器")
    return check_limits(
        docker(
            "inspect",
            "-f",
            '{{index .Config.Labels "com.docker.compose.project"}} '
            '{{index .Config.Labels "com.docker.compose.service"}} '
            "{{.State.Running}} {{.HostConfig.NanoCpus}} {{.HostConfig.Memory}}",
            *ids,
        ).splitlines(),
        ids,
        limits=limits,
    )


def check_limits(rows, ids=None, *, limits=(12, 24)):
    expected = {
        PROJECT: CLOUD_SERVICES,
        "npcink-wp119-rehearsal": {"wp", "db", "edge"},
        "npcink-article-milvus-dev": {"milvus"},
    }
    remaining = {
        (project, service) for project, services in expected.items() for service in services
    }
    qa = {("ndi119qa-rev", name) for name in ("wp", "db")}
    cpu = memory = cloud_memory = qa_cpu = qa_memory = 0
    previews = {}
    temporary = set()
    check(ids is None or len(ids) == len(rows), "容器清单不完整")
    for i, row in enumerate(rows):
        fields = row.split()
        check(len(fields) == 5, "容器缺少项目或服务标签")
        project, service, running, cores, size = fields
        key = (project, service)
        if re.fullmatch(r"preview-[0-9a-f]{32}", project):
            check(
                ids
                and running == "true"
                and re.fullmatch(r"[a-z][a-z0-9_-]*", service)
                and key not in temporary
                and 0 < int(cores) <= 2 * 10**9
                and 0 < int(size) <= 4 * 1024**3,
                "通用预览服务重复或规格不符",
            )
            check_preview(ids[i], project, service, generic=True)
            temporary.add(key)
            qa.add(key)
        elif re.fullmatch(r"npcink-preview-[0-9a-f]{32}", project):
            seen = previews.setdefault(project, set())
            check(
                ids
                and service in PREVIEW_IMAGES
                and service not in seen
                and running == "true"
                and int(cores) == 10**9
                and int(size) == (1 if service == "wp" else 2) * 1024**3,
                "预览服务重复或规格不符",
            )
            check_preview(ids[i], project, service)
            seen.add(service)
            qa.add(key)
        check(running == "true" and (key in remaining or key in qa), "未知、重复或已停止的服务")
        cores, size = int(cores), int(size)
        check(cores > 0 and size > 0, "容器未设置 CPU 或内存上限")
        if key in qa:
            qa.remove(key)
            qa_cpu += cores
            qa_memory += size
        else:
            remaining.remove(key)
            cpu += cores
            memory += size
            if project == PROJECT:
                cloud_memory += size
    check(all(pair == PREVIEW_IMAGES.keys() for pair in previews.values()), "预览组不完整")
    check(not remaining, "共享开发服务缺失")
    summary = f"常驻上限 {cpu / 10**9:g} 核 / {memory / 1024**3:g} GiB"
    check(cpu <= 7_500_000_000 and memory <= 17 * 1024**3, "构建余量不足：" + summary)
    check(cloud_memory <= 13 * 1024**3, "Cloud 内存上限超过 13 GiB")
    # Leave 0.5 CPU and 1 GiB for overhead even when both images are cached.
    free_cpu = limits[0] * 10**9 - 500_000_000 - cpu - qa_cpu
    free_memory = (limits[1] - 1) * 1024**3 - memory - qa_memory
    check(min(free_cpu, free_memory) >= 0, "临时验收占用超过可用额度")
    fits = [
        kind
        for kind, (cores, mib) in BUILD_LIMITS.items()
        if free_cpu >= cores * 10**9 and free_memory >= mib * 1024**2
    ]
    summary += f"，可用 {free_cpu / 10**9:g} 核 / {free_memory / 1024**3:g} GiB"
    return {"summary": summary, "fits": fits}


def cached(kind, rev):
    check(valid(rev), "版本格式不符")
    tag = TAGS[kind] + rev
    if not docker("image", "ls", "-q", tag):
        return False
    check(
        docker(
            "image",
            "inspect",
            "-f",
            '{{index .Config.Labels "org.opencontainers.image.revision"}}',
            tag,
        )
        == rev,
        "同名镜像版本异常",
    )
    return True


def require_capacity(capacity, kinds, reuse):
    for kind in kinds:
        check(
            kind in reuse or kind in capacity["fits"],
            f"{kind} 构建余量不足：" + capacity["summary"],
        )


def build(kind, rev, blob, recipe):
    capacity = budget()
    validate_archive(blob, kind)
    tag = TAGS[kind] + rev
    parent, digest = PARENTS[kind]
    check(
        docker("image", "inspect", "-f", "{{.Id}}", TAGS[kind] + parent) == "sha256:" + digest,
        "依赖镜像漂移",
    )
    check(
        re.search(r"(?m)^Driver:\s+docker\s*$", docker("buildx", "inspect", "rootless")),
        "构建器不符",
    )
    if cached(kind, rev):
        print("reuse", kind, rev)
        return
    require_capacity(capacity, [kind], [])
    cores, mib = BUILD_LIMITS[kind]
    start = time.monotonic()
    print("build", kind, rev)
    with tempfile.TemporaryDirectory(dir=DIR) as tmp:
        ctx = Path(tmp)
        with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as files:
            for f in files:
                if f.isfile():
                    out = ctx / f.name
                    out.parent.mkdir(parents=True, exist_ok=True)
                    out.write_bytes(files.extractfile(f).read())
                    out.chmod(0o755 if f.mode & 0o111 else 0o644)
        for directory in ctx.rglob("*"):
            if directory.is_dir():
                directory.chmod(0o755)
        (ctx / "Dockerfile").write_text(recipe)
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
            f"memory={mib}m",
            "--resource",
            f"cpu-quota={cores * 100000}",
            "--resource",
            "cpu-period=100000",
            "--build-arg",
            "NPCINK_CLOUD_FRONTEND_REVISION=" + rev,
            "--label",
            "org.opencontainers.image.revision=" + rev,
            "-t",
            tag,
            tmp,
            timeout=1200,
        )
    print("built", kind, round(time.monotonic() - start, 1), "s")


def write(path, value):
    with tempfile.NamedTemporaryFile(dir=DIR, delete=False) as tmp:
        tmp.write(json.dumps(value).encode())
        tmp.flush()
        os.fsync(tmp.fileno())
    os.replace(tmp.name, path)


def idle():
    for service, cmd, expected in [
        ("redis", ["redis-cli", "DBSIZE"], "0"),
        (
            "postgres",
            [
                "psql",
                "-X",
                "-w",
                "-U",
                "npcink",
                "-d",
                "npcink_ai_cloud",
                "-Atc",
                "SELECT count(*) FROM run_records "
                "WHERE status IN ('queued','running') OR "
                "(callback_next_attempt_at IS NOT NULL AND callback_delivered_at IS NULL)",
            ],
            "0",
        ),
    ]:
        check(
            docker("exec", PROJECT + "-" + service + "-1", *cmd) == expected,
            "运行或队列非空，稍后再同步",
        )


def check_schema(target):
    label = docker(
        "image",
        "inspect",
        "-f",
        '{{index .Config.Labels "ink.npc.schema"}}',
        TAGS["api"] + target["api"],
    )
    check(label == SCHEMA, "API 镜像未通过迁移头检查，禁止切换或回退")
    version = docker(
        "exec",
        PROJECT + "-postgres-1",
        "psql",
        "-X",
        "-w",
        "-U",
        "npcink",
        "-d",
        "npcink_ai_cloud",
        "-Atc",
        "SELECT version_num FROM alembic_version",
    )
    check(version == label, "数据库与镜像迁移头不一致，禁止切换或回退")


def switch(config, names, original):
    write(CONF, config)
    compose(
        "up",
        "--no-deps",
        "--pull",
        "never",
        "--no-build",
        "--wait",
        "--wait-timeout",
        "100",
        "-d",
        *names,
    )
    revisions, now = snapshot(config)
    check(all(now[k] == v for k, v in original.items() if k not in names), "非目标服务已变化")
    probe = (
        "import http.client,json;"
        "a=http.client.HTTPConnection('api',8000,timeout=5);"
        "a.request('GET','/setup/v1/state');"
        "state=json.load(a.getresponse())['data']['installation_state'];"
        "c=http.client.HTTPConnection('proxy',8080,timeout=8);"
        "c.request('GET','/api/health',headers={'Host':'127.0.0.1'});"
        "d=json.load(c.getresponse());"
        "c.request('GET','/portal/connect',headers={'Host':'127.0.0.1'});"
        "r=c.getresponse();from urllib.parse import urlsplit;"
        "print(state,r.status,urlsplit(r.getheader('Location','')).path,d['status'],"
        "d['deployment']['frontend_revision'],d['deployment']['backend_revision'])"
    )
    # Nginx can retain the previous upstream address for ten seconds.
    expected = (
        "complete 307 /portal/login healthy " + revisions["frontend"] + " " + revisions["api"][:12]
    )
    for attempt in range(5):
        if attempt:
            time.sleep(3)
        try:
            if docker("exec", PROJECT + "-api-1", "python", "-c", probe) == expected:
                return
        except subprocess.CalledProcessError:
            continue
    raise Stop("代理健康、Portal 登录跳转或版本检查失败")


def apply(config, target, original):
    current = version(config)
    new = changed_config(config, target)
    names = [n for k in GROUPS if target[k] != current[k] for n in GROUPS[k]]
    check(names, "无可切换服务")
    for k in GROUPS:
        check(
            docker(
                "image",
                "inspect",
                "-f",
                '{{index .Config.Labels "org.opencontainers.image.revision"}}',
                TAGS[k] + target[k],
            )
            == target[k],
            "目标镜像版本不符",
        )
    check_schema(target)
    if "api" in names:
        idle()
    print("update", *names)
    try:
        switch(new, names, original)
        write(HISTORY, dict(before=current, after=target))
    except Exception:
        print("切换失败，恢复先前镜像")
        switch(config, names, original)
        print("已恢复")
        raise
    print("healthy", target)


DEPLOYED_REVISION = "0f173e8e7580d955022650508502bda4af14d04c"
PRE_CUTOVER = {"api": DEPLOYED_REVISION, "frontend": "2f9683cfc563b97ff1d41ae6929003a49b6a1a1c"}
OLD_PROXY = "23b27b4c0bfa3829077e94719a5faed9ed1dd71de774a9894e749371dcceae78"
NEW_PROXY = "2c9abf411acb3c9aba0009c267e3b85df09ed9bd04036e5040e1135eff44b9b2"
MOUNT = "/etc/nginx/conf.d/default.conf"


def proxy_pair(original, delta):
    old, new = delta
    check(hashlib.sha256(original).hexdigest() == OLD_PROXY, "现场代理配置漂移")
    check(original.count(old) == 1 and new not in original, "代理规则不唯一")
    candidate = original.replace(old, new)
    check(
        hashlib.sha256(candidate).hexdigest() == NEW_PROXY
        and candidate.replace(new, old) == original,
        "代理变更或回退不匹配",
    )
    return candidate


def mounted_proxy(container):
    path = DIR / "cloud.conf"
    fmt = (
        '{{range .Mounts}}{{if eq .Destination "' + MOUNT + '"}}'
        "{{.Type}} {{.Source}} {{.RW}}{{end}}{{end}}"
    )
    check(
        path.is_file()
        and not path.is_symlink()
        and path.stat().st_mode & 0o777 == 0o600
        and docker("inspect", "-f", fmt, container) == f"bind {path} false",
        "代理挂载或权限变化",
    )
    raw = path.read_bytes()
    check(
        docker("exec", container, "sha256sum", MOUNT).split()[0] == hashlib.sha256(raw).hexdigest(),
        "挂载内容与磁盘不一致",
    )
    return raw


def prepare_proxy(req, config, raw, before):
    # No compose, live config write, or switch in this lane. Only a final receipt is usable.
    rev = req["target"]
    check(valid(rev) and before["current"] == PRE_CUTOVER, "版本变化")
    check(set(req["archives"]) == set(req["recipes"]) == set(GROUPS), "需要两端构建")
    budget()
    idle()
    ids = before["ids"]
    original = mounted_proxy(ids["proxy"])
    candidate = proxy_pair(original, req["delta"])
    images = {
        k: docker("inspect", "-f", "{{.Image}}", ids[k]) for k in ("api", "frontend", "proxy")
    }
    recovery = Path(tempfile.mkdtemp(prefix="proxy-prep-", dir=DIR))
    for name, data in (("original.conf", original), ("candidate.conf", candidate)):
        path = recovery / name
        path.write_bytes(data)
        check(path.read_bytes() == data, "配置副本校验失败")
    write(
        recovery / "before.json",
        dict(
            state=before,
            images=images,
            config_sha256=hashlib.sha256(raw).hexdigest(),
            mount=MOUNT,
            source="cloud.conf",
            original=OLD_PROXY,
            candidate=NEW_PROXY,
            target=rev,
        ),
    )
    print("recovery", recovery.name)
    docker(
        "run",
        "--rm",
        "--pull=never",
        "--network=none",
        "--cpus=0.5",
        "--memory=128m",
        # The Unix listener needs a directory, never the active proxy socket.
        "--tmpfs",
        "/entry:rw,noexec,nosuid,size=1m",
        "--mount",
        f"type=bind,src={recovery / 'candidate.conf'},dst={MOUNT},readonly",
        "--entrypoint",
        "nginx",
        images["proxy"],
        "-t",
    )
    built = {}
    for k in GROUPS:
        build(k, rev, base64.b64decode(req["archives"][k], validate=True), req["recipes"][k])
        tag = TAGS[k] + rev
        check(
            docker(
                "image",
                "inspect",
                "-f",
                '{{index .Config.Labels "org.opencontainers.image.revision"}}',
                tag,
            )
            == rev,
            "候选镜像版本不符",
        )
        built[k] = docker("image", "inspect", "-f", "{{.Id}}", tag)
    check(
        raw == CONF.read_bytes()
        and before == state(config)
        and original == mounted_proxy(ids["proxy"]),
        "准备期间现场变化",
    )
    check(
        (recovery / "original.conf").read_bytes() == original
        and (recovery / "candidate.conf").read_bytes() == candidate,
        "副本发生变化",
    )
    write(recovery / "ready.json", dict(target=rev, images=built))
    print("prepared; running services unchanged", rev)


def check_live_proxy(before):
    data = mounted_proxy(before["ids"]["proxy"])
    check(hashlib.sha256(data).hexdigest() == NEW_PROXY, "代理配置变化，禁止单独更新应用")


def run(req):
    check(
        os.getuid() == 1001
        and Path.cwd() == DIR.parent
        and DIR.resolve() == DIR
        and CONF.is_file()
        and not CONF.is_symlink()
        and CONF.stat().st_mode & 0o777 == 0o600,
        "用户、路径或权限不符",
    )
    check("name=rootless" in docker("info", "-f", "{{json .SecurityOptions}}"), "非 rootless")
    raw = CONF.read_bytes()
    config = json.loads(raw)
    check(config["name"] == PROJECT, "非正式开发项目")
    before = state(config)
    if req["action"] == "status":
        try:
            capacity = budget()
            if "target" in req:
                capacity["reuse"] = [k for k in GROUPS if cached(k, req["target"])]
            before["budget"] = capacity
        except Stop as exc:
            before["blocked"] = str(exc)
        except (OSError, ValueError, IndexError, subprocess.SubprocessError):
            before["blocked"] = "无法完整核实资源上限"
        print(json.dumps(before))
        return
    check(before == req["expected"], "现场已变化，请重新规划")
    if req["action"] == "prepare-proxy":
        return prepare_proxy(req, config, raw, before)
    check_live_proxy(before)
    if req["action"] == "rollback":
        target = before["previous"]
        check(target and set(target) == set(GROUPS), "无可回退版本")
    else:
        check(req["action"] in ("sync", "build") and valid(req["target"]), "请求不合法")
        target = dict(before["current"])
        for k, b64 in req["archives"].items():
            target[k] = req["target"]
            build(k, target[k], base64.b64decode(b64, validate=True), req["recipes"][k])
    check(raw == CONF.read_bytes() and before == state(config), "构建期间现场变化，未切换")
    if req["action"] != "build":
        if req["action"] == "sync":
            budget()
        check_live_proxy(before)
        apply(config, target, before["ids"])


def main(req):
    os.umask(0o077)
    os.environ.clear()
    os.environ.update(
        HOME=str(Path.home()), PATH="/usr/bin:/bin", XDG_RUNTIME_DIR="/run/user/1001", LC_ALL="C"
    )
    try:
        run(req)
    except Exception as exc:
        print("STOP", str(exc) if isinstance(exc, Stop) else type(exc).__name__)
        sys.exit(1)
