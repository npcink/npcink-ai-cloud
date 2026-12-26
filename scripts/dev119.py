"""M5 entry point. Plans use Git only. Never bootstrap or manage a preview stack."""

from __future__ import annotations

import argparse
import hashlib
import ipaddress
import json
import subprocess
from pathlib import Path

if __package__:
    from . import dev119_remote as remote
else:
    import dev119_remote as remote

ROOT = Path(__file__).resolve().parents[1]
P31 = "d75aac14228624b110519aa144e6a0e2b40a181d"
CONTROL = "cf71c97a0c1ed5eaeb84e71babd3e6b97e2b7876"
PAGE = "frontend/src/app/page.tsx"
RECIPE = "deploy/Dockerfile.119-frontend"
OVERLAY = "docker-compose.119-frontend.yml"
FILES = [
    "docker-compose.dev.yml",
    "docker-compose.119-candidate.yml",
    "docker-compose.119-access.yml",
    "deploy/nginx.m4-preview.conf",
    "deploy/nginx.119-access.conf",
    "deploy/119-amd64-images.json",
    "scripts/bridge_119_access.py",
    "scripts/check_119_candidate.py",
    "scripts/check_119_access.py",
    "scripts/check_119_rehearsal.py",
]


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, stderr=subprocess.DEVNULL)


def page_for(rev):
    remote.revision(rev)
    # CONTROL adds only the verified P3.1 tooling to the image source. Later changes
    # outside this short list need a new review, not an implicit partial deployment.
    git("merge-base", "--is-ancestor", CONTROL, rev)
    names = set(git("diff", "--name-only", "--no-renames", "-z", CONTROL, rev).decode().split("\0"))
    allowed = {
        "",
        PAGE,
        "package.json",
        RECIPE,
        "scripts/dev119.py",
        "scripts/dev119_remote.py",
        "tests/contract/test_dev119.py",
        "config/engineering-command-inventory-v1.json",
        "docs/119-development-migration-v1.md",
    }
    if names - allowed:
        raise ValueError("仅允许首页改动；检测到其他文件变化")
    pkg = json.loads(git("show", rev + ":package.json"))
    for key in ("status", "sync", "rollback"):
        pkg["scripts"].pop("dev119:" + key, None)
    if pkg != json.loads(git("show", remote.BASE + ":package.json")):
        raise ValueError("根包配置已改变")
    if PAGE not in names:
        return None
    if not git("ls-tree", rev, "--", PAGE).startswith(b"100644 blob "):
        raise ValueError("首页必须为普通文件")
    data = git("show", rev + ":" + PAGE)
    if not 1000 < len(data) < 30000 or b"119 LIVE" in data or b"119 CHECK" in data:
        raise ValueError("拒绝测试标记或异常文件")
    return data


def transport(program, capture=False, *, shared=False):
    config = Path.home() / ".ssh/npcink-119.conf"
    ssh = [
        "/usr/bin/ssh",
        "-T",
        "-F",
        str(config),
        "-oBatchMode=yes",
        "-oStrictHostKeyChecking=yes",
        "-oHostKeyAlgorithms=ssh-ed25519",
        "-oUpdateHostKeys=no",
        "-oIdentitiesOnly=yes",
        "-oIdentityAgent=none",
        "-oClearAllForwardings=yes",
        "-oControlPath=none",
        "-oForwardAgent=no",
        "-oForwardX11=no",
        "-oConnectTimeout=6",
        "-oServerAliveInterval=10",
        "-oServerAliveCountMax=3",
    ]
    alias = "npcink-119"
    info = subprocess.check_output([*ssh, "-G", alias], text=True, stderr=subprocess.DEVNULL)
    opts = dict(line.split(" ", 1) for line in info.splitlines() if " " in line)
    try:
        private = ipaddress.ip_address(opts.get("hostname", "")).is_private
    except ValueError:
        private = False
    if (
        opts.get("user") != "dxy"
        or opts.get("port") != "22"
        or not private
        or any(k in opts for k in ("proxyjump", "proxycommand", "hostkeyalias"))
    ):
        raise ValueError("专用 SSH 配置不符")
    mode = "-s" if shared else "-x"
    command = (
        'cd "$HOME/npcink" && test "$(id -un)" = dxy && test -f .p2-cdb94abe.lock && '
        f"flock -n {mode} .p2-cdb94abe.lock /usr/bin/python3 -I -B -u -"
    )
    result = subprocess.run(
        [*ssh, alias, command],
        input=program.encode(),
        stderr=subprocess.DEVNULL,
        stdout=subprocess.PIPE if capture else None,
    )
    if result.returncode:
        if capture and result.stdout.startswith(b"STOP "):
            print(result.stdout[:200].decode(errors="replace"))
        raise SystemExit("STOP: 远端未完成。核对锁、SSH 指纹和实际状态；不要盲目重试。")

    return result.stdout


def send(request):
    if request["action"] != "status":
        raise ValueError("旧 P3.1 演练写入已停用；请用 pnpm run dev119:sync")
    transport(Path(remote.__file__).read_text() + "\nmain(" + repr(request) + ")\n")


def main(argv=None):
    parser = argparse.ArgumentParser(allow_abbrev=False, description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("status", allow_abbrev=False).add_argument("--live", action="store_true")
    for action in ("sync", "rollback"):
        p = commands.add_parser(action, allow_abbrev=False)
        p.add_argument("--apply", action="store_true")
        p.add_argument("--current", help="已确认的运行中前端完整 SHA")
        if action == "rollback":
            p.add_argument("--to", default=remote.BASE, help="保留的前端完整 SHA，默认原镜像")
    args = parser.parse_args(argv)
    head = git("rev-parse", "HEAD").decode().strip()
    dirty = bool(git("status", "--porcelain"))
    print("M5 HEAD", head, "dirty" if dirty else "clean", "| P3.1 base", remote.BASE, flush=True)
    req = {"action": args.action}
    if args.action == "status":
        live = args.live
    else:
        live = args.apply
        if args.current:
            remote.revision(args.current)
        elif live:
            parser.error("--apply 需要 --current 完整 SHA")
        target = head if args.action == "sync" else args.to
        page = page_for(target) if target != remote.BASE else None
        if not page and (args.action == "sync" or target != remote.BASE):
            if live or args.action == "rollback":
                raise ValueError("没有可发布的首页差异")
            print("离线：没有已提交的首页差异，不构建、不连接。")
            return
        print(args.action, "frontend only ->", target, flush=True)
        req.update(current=args.current, target=target)
        if live:
            req["overlay"] = git("show", CONTROL + ":" + OVERLAY)
            content = page if page is not None else git("show", remote.BASE + ":" + PAGE)
            req["page_hash"] = hashlib.sha256(content).hexdigest()
            if args.action == "sync":
                req.update(recipe=git("show", head + ":" + RECIPE), page=page)
    if not live:
        print("离线计划；未查询主机。status --live 只读，写入需单独授权及 --apply --current。")
        return
    if (
        dirty
        or git("show", head + ":scripts/dev119_remote.py") != Path(remote.__file__).read_bytes()
    ):
        raise ValueError("实机操作要求干净工作树和已提交的执行器")
    req["checks"] = {f: hashlib.sha256(git("show", P31 + ":" + f)).hexdigest() for f in FILES}
    send(req)


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.SubprocessError, UnicodeError):
        raise SystemExit("STOP: 核对本地 Git 历史、文件或专用 SSH 配置") from None
    except (ValueError, KeyError) as exc:
        raise SystemExit(f"STOP: {exc}") from None
