"""Read only the dxy P2 project's metadata. No env, logs, exec, lifecycle or cleanup."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
from pathlib import Path

PROJECT = "npcink-cloud-119-candidate"
SERVICES = {
    "postgres",
    "redis",
    "proxy",
    "api",
    "frontend",
    "worker",
    "callback-worker",
    "ops-worker",
}
INFRA = {"postgres": "postgres", "redis": "redis", "proxy": "nginx"}


def require(ok: bool, message: str) -> None:
    if not ok:
        raise SystemExit(f"STOP: {message}")


def run(*args: str) -> str:
    result = subprocess.run(
        args, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15
    )
    require(result.returncode == 0, "metadata unavailable; verify the approved personal context")
    return result.stdout.strip()


def docker(*args: str) -> str:
    return run("docker", "--context", "rootless", *args)


def check_identity() -> None:
    require(run("id", "-un") == run("id", "-Gn") == "dxy", "wrong identity or groups")
    require(not os.access("/var/run/docker.sock", os.W_OK), "host socket writable")
    endpoint = docker("context", "inspect", "rootless", "-f", "{{.Endpoints.docker.Host}}")
    require(endpoint == f"unix:///run/user/{os.getuid()}/docker.sock", "unexpected endpoint")
    require("name=rootless" in docker("info", "-f", "{{.SecurityOptions}}"), "not rootless")
    require(
        docker("info", "-f", "{{.DockerRootDir}}") == str(Path.home() / ".local/share/docker"),
        "unexpected data root",
    )
    require(run("loginctl", "show-user", "dxy", "-p", "Linger", "--value") == "yes", "no linger")
    for key, value in [("CPUQuotaPerSecUSec", "8s"), ("MemoryMax", "17179869184")]:
        require(
            run("systemctl", "--user", "show", "npcink.slice", "-p", key, "--value") == value,
            "slice limit changed",
        )


def check_mounts(name: str, root: Path, mounts: list[dict]) -> None:
    volumes = {
        "postgres": ("postgres", "/var/lib/postgresql/data"),
        "redis": ("redis", "/data"),
        **{
            service: ("artifacts", "/var/lib/npcink-ai-cloud/artifacts")
            for service in ("api", "worker", "ops-worker")
        },
    }
    expected = []
    if name in volumes:
        key, target = volumes[name]
        expected = [("volume", f"{PROJECT}_cloud-{key}-dev", target, True)]
    elif name == "proxy":
        source = str(root / "src/deploy/nginx.m4-preview.conf")
        expected = [("bind", source, "/etc/nginx/conf.d/default.conf", False)]
    actual = [
        (m["Type"], m["Name"] if m["Type"] == "volume" else m["Source"], m["Destination"], m["RW"])
        for m in mounts
    ]
    require(actual == expected, f"{name}: mount drift")


def check_project(revision: str, expected: str) -> None:
    require(bool(re.fullmatch("[0-9a-f]{40}", revision)), "full source SHA required")
    root = Path.home() / "npcink" / f"p2-{revision}"
    lock = json.loads((root / "src/deploy/119-amd64-images.json").read_text())
    label = f"label=com.docker.compose.project={PROJECT}"
    names = docker(
        "ps", "-a", "--filter", label, "--format", '{{.Label "com.docker.compose.service"}}'
    ).splitlines()
    require(set(names) == SERVICES and len(names) == len(SERVICES), "missing or duplicate service")
    volumes = docker("volume", "ls", "--filter", label, "-q").splitlines()
    require(
        set(volumes) == {f"{PROJECT}_cloud-{v}-dev" for v in ("postgres", "redis", "artifacts")},
        "unexpected volume set",
    )
    network = PROJECT + "_default"
    require(
        docker("network", "ls", "--filter", label, "--format", "{{.Name}}") == network,
        "unexpected project network set",
    )
    require(
        docker("network", "inspect", network, "--format", "{{.Internal}}") == "true",
        "network not internal",
    )
    fmt = (
        "{{.State.Status}}|{{.State.Pid}}|{{.Image}}|{{.HostConfig.Privileged}}|"
        "{{len .HostConfig.PortBindings}}|{{.HostConfig.NetworkMode}}|"
        "{{len .NetworkSettings.Networks}}|{{.HostConfig.NanoCpus}}|{{.HostConfig.Memory}}|"
        '{{index .Config.Labels "com.docker.compose.project"}}|'
        '{{with index .State "Health"}}{{.Status}}{{end}}|'
        "{{.State.ExitCode}}|{{.State.OOMKilled}}|"
        "{{.HostConfig.RestartPolicy.Name}}|{{.HostConfig.PidsLimit}}|{{json .Mounts}}"
    )
    cpu = memory = 0
    for name in sorted(SERVICES):
        fields = docker("inspect", "--type", "container", f"{PROJECT}-{name}-1", "-f", fmt).split(
            "|"
        )
        (
            state,
            pid,
            image,
            privileged,
            ports,
            net,
            count,
            nanos,
            limit,
            project,
            health,
            exit_code,
            oom,
            restart,
            pids,
            mounts,
        ) = fields
        require(int(nanos) > 0 and int(limit) > 0, f"{name}: missing CPU or memory cap")
        cpu += int(nanos)
        memory += int(limit)
        require(int(count) == 1, f"{name}: network count drift")
        require(
            (privileged, ports, net, project) == ("false", "0", network, PROJECT),
            f"{name}: isolation drift",
        )
        require(oom == "false", f"{name}: OOM killed")
        require((restart, pids) == ("no", "256"), f"{name}: restart or PID limit drift")
        check_mounts(name, root, json.loads(mounts) or [])
        if name in INFRA:
            item = lock[INFRA[name]]
            reference = item["source"] + "@" + item["amd64_manifest"]
            wanted = docker("image", "inspect", reference, "--format", "{{.Id}}")
        else:
            kind = "frontend" if name == "frontend" else "runtime"
            wanted = (root / (kind + ".id")).read_text().split()[0]
            require(
                docker(
                    "image",
                    "inspect",
                    image,
                    "--format",
                    '{{index .Config.Labels "org.opencontainers.image.revision"}}',
                )
                == revision,
                f"{name}: source revision drift",
            )
        require(image == wanted and state == expected, f"{name}: unexpected image or state")
        if state == "running":
            require(name.endswith("worker") or health == "healthy", f"{name}: not healthy")
            group = Path(f"/proc/{int(pid)}/cgroup").read_text().strip().split("::")[-1]
            require("/npcink.slice/" in group, f"{name}: unexpected cgroup")
            peak = int((Path("/sys/fs/cgroup") / group.lstrip("/") / "memory.peak").read_text())
            print(name, state, health or "no-healthcheck", "peak_MiB", round(peak / 1024**2))
        else:
            if PROJECT.endswith("-p21") and name.endswith("worker"):
                require(exit_code == "0", f"{name}: unclean shutdown")
            print(name, state, "exit_code", exit_code, "oom", oom)
    require(cpu <= 8_000_000_000 and memory <= 16 * 1024**3, "aggregate limit drift")
    print("CPU cap sum", cpu / 1e9, "memory cap sum GiB", memory / 1024**3)
    print("119 candidate metadata OK; no application or migration acceptance implied")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision")
    parser.add_argument("state", choices=["running", "exited"])
    parser.add_argument("--p21", action="store_true", help="inspect the separate P2.1 project")
    args = parser.parse_args()
    if args.p21:
        PROJECT += "-p21"
    check_identity()
    check_project(args.revision, args.state)
