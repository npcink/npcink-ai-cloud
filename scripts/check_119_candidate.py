"""Offline P1 checks. No Docker daemon, SSH, credentials, builds or lifecycle commands."""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROJECT = "npcink-cloud-119-candidate-p21"
WORKERS = {"worker": "runtime", "callback-worker": "callback", "ops-worker": "ops"}
INFRA = {"postgres": "postgres", "redis": "redis", "proxy": "nginx"}
IMAGES = {"uv", "python", "node", *INFRA.values()}


def require(ok: bool, message: str) -> None:
    if not ok:
        raise ValueError(message)


def image_lock(receipt: Path | None = None) -> dict:
    lock = json.loads((ROOT / "deploy/119-amd64-images.json").read_text())
    require(set(lock) == IMAGES, "unexpected image set")
    for key, row in lock.items():
        for field in ("source_index", "amd64_manifest", "archive_sha256"):
            require(bool(re.fullmatch("sha256:[0-9a-f]{64}", row[field])), f"{key}: invalid digest")
    if receipt is not None:
        data = json.loads(receipt.read_text())
        require(
            data["platform"] == "linux/amd64" and set(data["images"]) == IMAGES,
            "receipt platform or image set mismatch",
        )
        for key, row in lock.items():
            require(
                all(data["images"][key][k] == v for k, v in row.items()),
                f"{key}: receipt mismatch; review the snapshot before proceeding",
            )
    return lock


def ref(row: dict) -> str:
    return row["source"] + "@" + row["amd64_manifest"]


def recipes(lock: dict) -> dict[str, str]:
    """Derive amd64-only build inputs; never edit the originals or drop a digest."""
    backend = (ROOT / "Dockerfile").read_text()
    frontend = (ROOT / "frontend/Dockerfile.dev").read_text()
    for key, count in [("uv", 1), ("python", 2), ("node", 1)]:
        row = lock[key]
        old = row["source"].removeprefix("public.ecr.aws/docker/library/")
        if key != "node":
            old += "@" + row["source_index"]
        pattern = rf"^FROM {re.escape(old)}(?= AS |$)"
        text, changes = re.subn(
            pattern, "FROM " + ref(row), frontend if key == "node" else backend, flags=re.M
        )
        require(changes == count, f"{key}: Dockerfile input changed; refresh the lock")
        if key == "node":
            frontend = text
        else:
            backend = text
    for text in (backend, frontend):
        for image in re.findall(r"^FROM (\S+)", text, re.M | re.I):
            require(
                image == "runtime" or image in {ref(row) for row in lock.values()},
                "unmapped build stage",
            )
    base = (ROOT / "docker-compose.dev.yml").read_text()
    for service, key in INFRA.items():
        tag = lock[key]["source"].removeprefix("public.ecr.aws/docker/library/")
        require(f"  {service}:\n    image: {tag}\n" in base, f"{service}: dev tag drift")
    return {"backend": backend, "frontend": frontend}


def render(lock: dict) -> tuple[dict, dict]:
    # Never consult the operator's Docker context, env files or exported Cloud secrets.
    inputs = {"C119_REVISION": "a" * 40, "C119_DB": secrets.token_hex(32)}
    for key in ("SETTINGS", "RUNTIME", "SESSION", "PORTAL", "INTERNAL", "ADMIN"):
        inputs["C119_" + key] = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
    for key in INFRA.values():
        inputs["C119_" + key.upper()] = ref(lock[key])
    return render_compose(inputs), inputs


def render_compose(
    inputs: dict, *, access: bool = False, frontend_revision: str | None = None
) -> dict:
    """Render offline only; the optional last overlay belongs to P3.1."""
    extra = []
    if frontend_revision is not None:
        require(access, "frontend override requires P3.1")
        require(bool(re.fullmatch(r"[0-9a-f]{40}", frontend_revision)), "invalid frontend revision")
        inputs = {**inputs, "C119_FRONTEND_REVISION": frontend_revision}
        extra = ["-f", "docker-compose.119-frontend.yml"]
    with tempfile.TemporaryDirectory() as temp:
        # Docker Desktop installs the CLI plugin under the user config directory.
        plugin = Path.home() / ".docker/cli-plugins/docker-compose"
        if plugin.is_file():
            plugin_dir = Path(temp) / "cli-plugins"
            plugin_dir.mkdir()
            (plugin_dir / plugin.name).symlink_to(plugin)
        result = subprocess.run(
            [
                "docker",
                "compose",
                "--env-file",
                os.devnull,
                "-f",
                "docker-compose.dev.yml",
                "-f",
                "docker-compose.119-candidate.yml",
                *(["-f", "docker-compose.119-access.yml"] if access else []),
                *extra,
                "--profile",
                "*",
                "config",
                "--no-env-resolution",
                "--format",
                "json",
            ],
            cwd=ROOT,
            timeout=30,
            capture_output=True,
            check=False,
            env={
                "PATH": os.environ["PATH"],
                "DOCKER_CONFIG": temp,
                "DOCKER_HOST": f"unix://{temp}/no-engine.sock",
                **inputs,
            },
        )
    # Do not echo Compose output, including on failure.
    require(result.returncode == 0, "offline Compose render failed; check CLI and overlay syntax")
    return json.loads(result.stdout)


def validate(model: dict, inputs: dict) -> None:
    services = model["services"]
    require(
        model["name"] == PROJECT and set(services) == {"api", "frontend", *WORKERS, *INFRA},
        "unexpected project or services",
    )
    networks = model["networks"]
    require(
        set(networks) == {"default"}
        and networks["default"].get("internal") is True
        and networks["default"]["name"] == PROJECT + "_default"
        and not networks["default"].get("external"),
        "network is not isolated",
    )
    volumes = model["volumes"]
    require(
        set(volumes) == {"cloud-postgres-dev", "cloud-redis-dev", "cloud-artifacts-dev"},
        "unexpected volumes",
    )
    for name, spec in volumes.items():
        require(
            spec["name"] == PROJECT + "_" + name
            and not spec.get("external")
            and not spec.get("driver_opts"),
            "volume isolation failed",
        )
    artifacts = ("cloud-artifacts-dev", "/var/lib/npcink-ai-cloud/artifacts")
    mounts = {
        "api": artifacts,
        "worker": artifacts,
        "ops-worker": artifacts,
        "postgres": ("cloud-postgres-dev", "/var/lib/postgresql/data"),
        "redis": ("cloud-redis-dev", "/data"),
    }
    cpu = memory = 0.0
    for name, svc in services.items():
        for forbidden in (
            "ports",
            "privileged",
            "network_mode",
            "env_file",
            "build",
            "devices",
            "cgroup_parent",
            "cap_add",
            "extra_hosts",
            "pid",
            "ipc",
            "volumes_from",
            "secrets",
            "configs",
            "container_name",
            "use_api_socket",
        ):
            require(not svc.get(forbidden), f"{name}: forbidden {forbidden}")
        require(
            set(svc["networks"]) == {"default"}
            and svc["platform"] == "linux/amd64"
            and svc["pull_policy"] == "never"
            and svc["restart"] == "no",
            f"{name}: runtime policy drift",
        )
        require(
            svc.get("profiles", []) == ([WORKERS[name]] if name in WORKERS else []),
            f"{name}: worker profile drift",
        )
        require(
            0 < float(svc["cpus"])
            and 0 < int(svc["mem_limit"])
            and 0 < int(svc["pids_limit"]) <= 256,
            f"{name}: missing resource bounds",
        )
        cpu += float(svc["cpus"])
        memory += int(svc["mem_limit"])
        actual = svc.get("volumes", [])
        require(
            len(actual) == int(name in mounts or name == "proxy"), f"{name}: unexpected mount count"
        )
        for mount in actual:
            if mount["type"] == "volume":
                require(
                    (mount["source"], mount["target"]) == mounts.get(name),
                    f"{name}: unexpected volume",
                )
            else:
                require(
                    name == "proxy"
                    and mount["type"] == "bind"
                    and mount.get("read_only")
                    and mount["source"] == str(ROOT / "deploy/nginx.m4-preview.conf")
                    and mount["target"] == "/etc/nginx/conf.d/default.conf",
                    f"{name}: unexpected host mount",
                )
        if name in INFRA:
            image = inputs["C119_" + INFRA[name].upper()]
        else:
            kind = "frontend" if name == "frontend" else "runtime"
            image = "npcink-cloud-119-" + kind + ":" + inputs["C119_REVISION"]
        require(svc["image"] == image, f"{name}: wrong image")
        # Check the final merged environment, not just the overlay's YAML text.
        for key in svc.get("environment", {}):
            require(
                not key.endswith(("_API_KEY", "_ACCESS_KEY", "_PROXY"))
                and not key.startswith(("NPCINK_CLOUD_SMTP_", "NPCINK_CLOUD_PAYMENT_")),
                f"{name}: external integration input",
            )
        if name in WORKERS:
            require(svc.get("stop_grace_period") == "1m15s", f"{name}: stop grace drift")
        if name == "api" or name in WORKERS:
            env = svc["environment"]
            require(
                env["NPCINK_CLOUD_ENVIRONMENT"] == "development"
                and env["NPCINK_CLOUD_DATABASE_URL"]
                == "postgresql+psycopg://npcink:"
                + inputs["C119_DB"]
                + "@postgres:5432/npcink_ai_cloud"
                and env["NPCINK_CLOUD_REDIS_URL"] == "redis://redis:6379/0"
                and env["NPCINK_CLOUD_SERVICE_SETTINGS_SECRET"] == inputs["C119_SETTINGS"]
                and env["NPCINK_CLOUD_RUNTIME_DATA_ENCRYPTION_SECRET"] == inputs["C119_RUNTIME"],
                f"{name}: candidate environment mismatch",
            )
    api = services["api"]["environment"]
    frontend = services["frontend"]["environment"]
    require(
        frontend.get("CIRCLE_NODE_TOTAL") == frontend.get("RAYON_NUM_THREADS") == "2",
        "frontend build parallelism drift",
    )
    require(
        frontend.get("NPCINK_CLOUD_DEPLOYMENT_RELEASE")
        == api.get("NPCINK_CLOUD_DEPLOYMENT_RELEASE")
        == "119-candidate"
        and frontend.get("NEXT_PUBLIC_ENV") == "development",
        "candidate setup scope drift",
    )
    require("NPCINK_CLOUD_SETUP_STATE_OVERRIDE" not in frontend, "setup state override forbidden")
    for key, value in {
        "NPCINK_CLOUD_INTERNAL_AUTH_TOKEN": inputs["C119_INTERNAL"],
        "NPCINK_CLOUD_DEV_ADMIN_KEY": inputs["C119_ADMIN"],
    }.items():
        require(api[key] == frontend[key] == value, "candidate auth drift")
    require(
        api["NPCINK_CLOUD_ADMIN_SESSION_SECRET"] == inputs["C119_SESSION"]
        and api["NPCINK_CLOUD_PORTAL_JWT_SECRET"] == inputs["C119_PORTAL"]
        and services["postgres"]["environment"]["POSTGRES_PASSWORD"] == inputs["C119_DB"],
        "candidate secret drift",
    )
    require(cpu <= 8 and memory <= 16 * 1024**3, "aggregate resource limits exceed slice")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--receipt", type=Path, help="optional local image inventory JSON")
    parser.add_argument(
        "--dockerfile",
        choices=("backend", "frontend"),
        help="print one mapped Dockerfile after checks; never build it",
    )
    args = parser.parse_args()
    try:
        lock = image_lock(args.receipt)
        files = recipes(lock)
        validate(*render(lock))
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as exc:
        print(
            "119 P1 failed:",
            exc if type(exc) is ValueError else type(exc).__name__,
            file=sys.stderr,
        )
        return 1
    if args.dockerfile:
        sys.stdout.write(files[args.dockerfile])
    else:
        print("119 P1 offline: 8 services, 3 private volumes, 0 published ports, 6 image mappings.")
        print("Receipt:", "matched" if args.receipt else "not checked")
        print("No build, deployment, remote access or migration performed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
