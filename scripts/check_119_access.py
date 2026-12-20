"""P3.1 offline model comparison only. No SSH, Docker engine, or live listener."""

from __future__ import annotations

import copy
import subprocess
import sys

if __package__:
    from . import check_119_candidate as base
else:
    import check_119_candidate as base

PROJECT = "npcink-cloud-119-candidate-p31"
CONFIG = base.ROOT / "deploy/nginx.119-access.conf"
ENTRY = base.ROOT / ".runtime/119-p31/entry"
LISTENER = "unix:/run/npcink-119-p31/preview.sock"
UPSTREAM = "http://127.0.0.1:8080"


def validate(original: dict, inputs: dict, access: dict) -> None:
    """Allow only project namespacing and two specific mounts, not a new runtime."""
    base.validate(original, inputs)
    expected = copy.deepcopy(original)
    expected["name"] = PROJECT
    for group in ("networks", "volumes"):
        for key, spec in expected[group].items():
            spec["name"] = f"{PROJECT}_{key}"
    expected["services"]["proxy"]["volumes"].extend(
        [
            {
                "type": "bind",
                "source": str(CONFIG),
                "target": "/etc/nginx/conf.d/119-access.conf",
                "read_only": True,
                "bind": {"create_host_path": False},
            },
            {
                "type": "bind",
                "source": str(ENTRY),
                "target": "/run/npcink-119-p31",
                "bind": {"create_host_path": False},
            },
        ]
    )
    base.require(access == expected, "P3.1 differs beyond approved names and proxy mounts")
    services = access["services"]
    origin = "http://127.0.0.1:18011"
    for name in ("api", *base.WORKERS):
        env = services[name]["environment"]
        base.require(
            env["NPCINK_CLOUD_BASE_URL"] == origin
            and env["NPCINK_CLOUD_DEPLOYMENT_SOURCE_REVISION"] == inputs["C119_REVISION"],
            f"{name}: candidate origin or revision drift",
        )
    api = services["api"]["environment"]
    frontend = services["frontend"]["environment"]
    base.require(
        api["NPCINK_CLOUD_BROWSER_ORIGIN_ALLOWLIST"] == origin
        and api["NPCINK_CLOUD_TRUSTED_HOST_ALLOWLIST"]
        == "127.0.0.1,127.0.0.1:18011,api,api:8000,proxy,proxy:8080"
        and frontend["CLOUD_PUBLIC_BASE_URL"] == origin
        and frontend["CLOUD_API_BASE_URL"] == "http://api:8000"
        and frontend["NPCINK_CLOUD_FRONTEND_REVISION"] == inputs["C119_REVISION"],
        "candidate browser scope drift",
    )


def entry_config() -> str:
    text = CONFIG.read_text()
    lines = [line.strip() for line in text.splitlines()]
    for directive, value in [("listen", LISTENER), ("proxy_pass", UPSTREAM)]:
        matches = [line for line in lines if line.split()[:1] == [directive]]
        base.require(matches == [f"{directive} {value};"], f"unexpected {directive}")
    return text


def main() -> int:
    try:
        original, inputs = base.render(base.image_lock())
        validate(original, inputs, base.render_compose(inputs, access=True))
        entry_config()
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as exc:
        print("P3.1 offline check failed:", type(exc).__name__, file=sys.stderr)
        return 1
    print(f"{PROJECT}: isolated model, 8 services, 3 private volumes, no published ports.")
    print("Unix entry configuration only; SSH, permissions and live access NOT verified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
