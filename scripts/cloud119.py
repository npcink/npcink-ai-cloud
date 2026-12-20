"""Sync only committed Cloud app sources into the existing 119 development project."""

from __future__ import annotations

import argparse
import base64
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
    "api": ["app"],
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
FIXED = [
    "Dockerfile",
    "pyproject.toml",
    "uv.lock",
    "migrations",
    "alembic.ini",
    "frontend/package.json",
    "pnpm-lock.yaml",
    "pnpm-workspace.yaml",
    "frontend/scripts",
    "frontend/Dockerfile",
    "frontend/Dockerfile.dev",
    "deploy/nginx.m4-preview.conf",
    "docker-compose.dev.yml",
    "docker-compose.m4-preview.yml",
    ".dockerignore",
]


def check_source(head, current):
    if git("status", "--porcelain", "-uall"):
        raise ValueError("当前工作树不干净；先在独立工作树提交本次改动")
    for prev in set(current.values()) | {ops.BASE}:
        if not ops.valid(prev):
            raise ValueError("版本格式不符")
        git("merge-base", "--is-ancestor", prev, head)
    if git("diff", "--name-only", ops.BASE, head, "--", *FIXED):
        raise ValueError("依赖、迁移或运行配置变化，需单独处理，不执行局部同步")

    def package(rev):
        pkg = json.loads(git("show", rev + ":package.json"))
        pkg.pop("scripts", None)
        return pkg

    if package(ops.BASE) != package(head):
        raise ValueError("工作区依赖变化，需单独处理")
    return [
        k
        for k, paths in PATHS.items()
        if git("diff", "--name-only", current[k], head, "--", *paths)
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
    return transport(program, capture=read)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = p.add_subparsers(dest="action", required=True)
    sub.add_parser("status").add_argument("--live", action="store_true", help="兼容参数；始终只读")
    for name in ("sync", "rollback"):
        a = sub.add_parser(name, allow_abbrev=False)
        group = a.add_mutually_exclusive_group()
        group.add_argument("--apply", action="store_true")
        if name == "sync":
            group.add_argument("--build-only", action="store_true", help="验证两端镜像，不切换")
    argv = sys.argv[1:] if argv is None else argv
    args = p.parse_args(argv[:1] + argv[2:] if argv[1:2] == ["--"] else argv)
    status = json.loads(remote({"action": "status"}, True))
    current = status["current"]
    print("119", current, flush=True)
    if args.action == "status":
        print("previous", status["previous"])
        return
    head = git("rev-parse", "HEAD").decode().strip()
    req = {"action": args.action, "expected": status}
    if args.action == "rollback":
        if not status["previous"]:
            raise ValueError("没有上一个已验证版本")
        print("rollback →", status["previous"])
    else:
        change = check_source(head, current)
        if args.build_only:
            change = list(PATHS)
            req["action"] = "build"
        if not change:
            print("运行源码一致，未构建、未重启")
            return
        print("→", head, ", ".join(change), flush=True)
        req.update(
            target=head,
            archives={k: archive(head, k) for k in change},
            recipes={
                k: git("show", head + ":deploy/Dockerfile.119-sync-" + k).decode() for k in change
            },
        )
    if not args.apply and req["action"] != "build":
        print("只读计划；确认后加 --apply")
        return
    for f in [Path(__file__), Path(ops.__file__), Path(__file__).with_name("dev119.py")]:
        if f.read_bytes() != git("show", head + ":scripts/" + f.name):
            raise ValueError("请先提交同步工具")
    remote(req)


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.SubprocessError, KeyError, json.JSONDecodeError):
        raise SystemExit("STOP: 检查 SSH、Git 历史和当前版本；不能覆盖其他分支或缺失提交") from None
    except ValueError as exc:
        raise SystemExit(f"STOP: {exc}") from None
