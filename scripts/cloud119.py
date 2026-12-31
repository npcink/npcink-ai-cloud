"""Sync only committed Cloud app sources into the existing 119 development project."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import subprocess
import sys
from pathlib import Path

if __package__:
    from . import cloud119_remote as ops
    from .dev119 import git, transport
else:
    import cloud119_remote as ops
    from dev119 import git, transport

PATHS = {
    "api": ["app", *ops.MIGRATIONS],
    "frontend": [
        "frontend/src",
        "frontend/public",
        "frontend/next.config.mjs",
        "frontend/next-env.d.ts",
        "frontend/postcss.config.mjs",
        "frontend/tailwind.config.ts",
        "frontend/tsconfig.json",
    ],
}
FRONTEND_INPUTS = ("frontend/package.json", "pnpm-lock.yaml", "pnpm-workspace.yaml")
# Previous inputs are permitted only on the running side of the offline image transition.
PREVIOUS_INPUTS = "9a17a634c45f49a6207182d30d59cbaed8d49301d16b4c487aaa03291b43be67"
IMAGE_INPUTS = "5438e7d6dedd5d3baab14ca6318f850e66286287a9996bc428bfe199f94fdf41"
FIXED = [
    "Dockerfile",
    "pyproject.toml",
    "uv.lock",
    "migrations",
    "alembic.ini",
    *FRONTEND_INPUTS,
    "frontend/scripts",
    "frontend/Dockerfile",
    "frontend/Dockerfile.dev",
    "deploy/nginx.m4-preview.conf",
    "docker-compose.dev.yml",
    "docker-compose.m4-preview.yml",
    ".dockerignore",
]


PROXY = "deploy/nginx.m4-preview.conf"
PROXY_TEMPLATE_SHA = "9cae3d68f35ea38327e19ddd02e6ad5a1021c1466bfc312bc51243c6193e3c47"
PRIOR_TEMPLATE_SHA = "7c6aab61f36698d3ca53c887748bec218165504307582beb337ccfcea53851bf"
API_RECIPE = "deploy/Dockerfile.119-sync-api"
RUNTIME_DOCKERFILE_SHA = "b3fbfd0bafc6fecc84885727d1281e995ff6bd40c180b46b2109669311394168"


def require_paired_templates(*revisions):
    for rev in set(revisions):
        if (
            not ops.valid(rev)
            or hashlib.sha256(git("show", rev + ":" + PROXY)).hexdigest() != PROXY_TEMPLATE_SHA
        ):
            raise ValueError("代理版本不匹配，需单独处理，不能只切换应用")


def proxy_delta(head, current):
    if current != ops.PRE_CUTOVER:
        raise ValueError("119 运行版本变化，请重新审查")
    old, new = (git("show", rev + ":" + PROXY) for rev in (ops.DEPLOYED_REVISION, head))
    if [hashlib.sha256(data).hexdigest() for data in (old, new)] != [
        PRIOR_TEMPLATE_SHA,
        PROXY_TEMPLATE_SHA,
    ]:
        raise ValueError("代理模板不是已审查的版本")
    token = b"|diagnostic-events)"
    replacement = b"|diagnostic-events|cli-resources)"
    if old.count(token) != 1 or old.replace(token, replacement) != new:
        raise ValueError("专项仅允许新增 cli-resources")
    before = next(line for line in old.splitlines(True) if token in line)
    return before, before.replace(token, replacement)


def require_current_master(head):
    """Only the reviewed GitHub master commit may replace the shared development stack."""
    origin = git("remote", "get-url", "origin").decode().strip().removesuffix(".git")
    if origin not in {
        "https://github.com/npcink/npcink-ai-cloud",
        "git@github.com:npcink/npcink-ai-cloud",
        "ssh://git@github.com/npcink/npcink-ai-cloud",
    }:
        raise ValueError("常驻同步仅接受 Cloud GitHub origin")
    ref = "refs/heads/master"
    if git("ls-remote", "--exit-code", "--refs", "origin", ref).splitlines() != [
        f"{head}\t{ref}".encode()
    ]:
        raise ValueError("目标不是 GitHub 最新 master；请重新核对主线和同步计划")
    if git("rev-parse", "HEAD").decode().strip() != head or git("status", "--porcelain", "-uall"):
        raise ValueError("同步目录或提交已变化，请重新核对")


def frontend_inputs(rev):
    hashes = (hashlib.sha256(git("show", rev + ":" + path)).digest() for path in FRONTEND_INPUTS)
    return hashlib.sha256(b"".join(hashes)).hexdigest()


def check_source(head, current, *, preparing=False):
    if git("status", "--porcelain", "-uall"):
        raise ValueError("当前工作树不干净；先在独立工作树提交本次改动")
    for prev in set(current.values()) | {ops.BASE}:
        if not ops.valid(prev):
            raise ValueError("版本格式不符")
        git("merge-base", "--is-ancestor", prev, head)
    fixed = git("diff", "--name-only", ops.BASE, head, "--", *FIXED)
    deployed = frontend_inputs(current["frontend"])
    if frontend_inputs(head) != IMAGE_INPUTS or deployed not in (PREVIOUS_INPUTS, IMAGE_INPUTS):
        raise ValueError("前端依赖与已审核镜像不匹配，需单独处理")
    rebuild_frontend = deployed != IMAGE_INPUTS
    paths = set(fixed.decode().splitlines()) - set(FRONTEND_INPUTS)
    if paths != {PROXY, *ops.MIGRATIONS}:
        raise ValueError("依赖、迁移或运行配置变化，需单独处理，不执行局部同步")
    for path, digest in ops.MIGRATIONS.items():
        if hashlib.sha256(git("show", head + ":" + path)).hexdigest() != digest:
            raise ValueError("迁移文件与审核版本不符")
    if preparing or current == ops.PRE_CUTOVER:
        proxy_delta(head, current)
        recipes = git(
            "diff", "--name-only", current["api"], head, "--", "deploy/Dockerfile.119-sync-*"
        )
        if (
            recipes != (API_RECIPE + "\n").encode()
            or hashlib.sha256(git("show", head + ":" + API_RECIPE)).hexdigest()
            != RUNTIME_DOCKERFILE_SHA
        ):
            raise ValueError("专项准备仅允许已审核的 API 构建配方")
    else:
        require_paired_templates(head, *current.values())

    def package(rev):
        pkg = json.loads(git("show", rev + ":package.json"))
        pkg.pop("scripts", None)
        return pkg

    if package(ops.BASE) != package(head):
        raise ValueError("工作区依赖变化，需单独处理")
    return [
        k
        for k, paths in PATHS.items()
        if (k == "frontend" and rebuild_frontend)
        or git("diff", "--name-only", current[k], head, "--", *paths)
    ]


def archive(head, kind):
    paths = [s for s in PATHS[kind] if git("ls-tree", head, "--", s)]
    if kind == "frontend":
        paths += ["package.json", "frontend/package.json"]
    data = git("archive", "--format=tar.gz", head, "--", *paths)
    ops.validate_archive(data, kind)
    return base64.b64encode(data).decode()


def remote(req, read=False):
    program = Path(ops.__file__).read_text() + "\nmain(" + repr(req) + ")\n"
    return transport(program, capture=read, shared=req["action"] == "status")


def sync_plan_id(head, status, change, reuse):
    # Bind the reviewed switch, not transient free capacity (checked independently).
    data = [head, status, sorted(change), sorted(set(change).intersection(reuse))]
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = p.add_subparsers(dest="action", required=True)
    sub.add_parser("status").add_argument("--live", action="store_true", help="兼容参数；始终只读")
    prep = sub.add_parser("prepare-proxy", allow_abbrev=False)
    prep.add_argument("--build-only", action="store_true", help="仅保存恢复点和构建，不切换")
    prep.set_defaults(apply=False)
    for name in ("sync", "rollback"):
        a = sub.add_parser(name, allow_abbrev=False)
        group = a.add_mutually_exclusive_group()
        group.add_argument("--apply", action="store_true")
        if name == "sync":
            a.add_argument("--plan-id", help="只读同步计划输出的摘要，仅与 --apply 同用")
            group.add_argument(
                "--build-only", action="store_true", help="仅验证有变化的镜像，不切换"
            )
    argv = sys.argv[1:] if argv is None else argv
    args = p.parse_args(argv[:1] + argv[2:] if argv[1:2] == ["--"] else argv)
    if args.action == "sync" and args.plan_id is not None and not args.apply:
        p.error("--plan-id 仅与 --apply 同用")
    query = {"action": "status"}
    if args.action != "status":
        head = git("rev-parse", "HEAD").decode().strip()
        if args.action != "rollback":
            query["target"] = head
    status = json.loads(remote(query, True))
    current = status["current"]
    print("119", current, flush=True)
    blocked = status.pop("blocked", None)
    if blocked:
        print("构建受阻：", blocked, flush=True)
    else:
        capacity = status.pop("budget")
        print(capacity["summary"], flush=True)
    if args.action == "status":
        print("previous", status["previous"])
        return
    req = {"action": args.action, "expected": status}
    if args.action == "rollback":
        if not status["previous"]:
            raise ValueError("没有上一个已验证版本")
        require_paired_templates(*current.values(), *status["previous"].values())
        print("rollback →", status["previous"])
    else:
        preparing = args.action == "prepare-proxy"
        change = check_source(head, current, preparing=preparing)
        if preparing:
            req["delta"] = proxy_delta(head, current)
            if not args.build_only:
                print("仅计划：保存代理恢复点并构建两端，不切换；获准后加 --build-only")
                return
            change = list(PATHS)
        if args.build_only:
            req["action"] = "prepare-proxy" if preparing else "build"
        if not change:
            print("运行源码一致，未构建、未重启")
            return
        print("→", head, ", ".join(change), flush=True)
        plan = not args.apply and req["action"] == "sync"
        mainline = False
        if plan:
            print("回退基线：上述 119 当前版本（不是 previous）", flush=True)
            try:
                require_current_master(head)
            except (OSError, subprocess.SubprocessError):
                print("只读计划：无法核实 GitHub 主线，不能更新常驻 119", flush=True)
            except ValueError as exc:
                print(f"只读计划：{exc}；不能更新常驻 119", flush=True)
            else:
                mainline = True
                print("只读计划：已核对 GitHub master", flush=True)
        if blocked:
            raise ValueError("请先处理构建限制，未打包或切换")
        reuse = capacity["reuse"]
        for kind in change:
            print(kind, "复用镜像" if kind in reuse else "需要构建", flush=True)
        ops.require_capacity(capacity, change, reuse)
        if req["action"] == "sync":
            plan_id = sync_plan_id(head, status, change, reuse)
            if plan:
                if mainline:
                    print("另核查 CI、镜像安全、在途和授权后执行：")
                    print(f"pnpm run dev119:sync --apply --plan-id {plan_id}")
                return
            if args.plan_id != plan_id:
                raise ValueError("缺少计划摘要或现场、目标、构建范围已变化；重新查看并核对同步计划")
        req.update(
            target=head,
            archives={k: archive(head, k) for k in change},
            recipes={
                k: git("show", head + ":deploy/Dockerfile.119-sync-" + k).decode() for k in change
            },
        )
    if not args.apply and req["action"] not in ("build", "prepare-proxy"):
        print("只读计划；确认后加 --apply")
        return
    for f in [Path(__file__), Path(ops.__file__), Path(__file__).with_name("dev119.py")]:
        if f.read_bytes() != git("show", head + ":scripts/" + f.name):
            raise ValueError("请先提交同步工具")
    if req["action"] == "sync":
        require_current_master(head)
    remote(req)


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.SubprocessError, KeyError, json.JSONDecodeError):
        raise SystemExit("STOP: 检查 SSH、Git 历史和当前版本；不能覆盖其他分支或缺失提交") from None
    except ValueError as exc:
        raise SystemExit(f"STOP: {exc}") from None
