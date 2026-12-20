from pathlib import Path

import pytest

from scripts import check_119_rehearsal as rehearsal


def test_read_only_probe_rejects_another_account(monkeypatch: pytest.MonkeyPatch) -> None:
    def wrong_user(*args: str) -> str:
        assert args[0] == "id"
        return "operator"

    monkeypatch.setattr(rehearsal, "run", wrong_user)
    with pytest.raises(SystemExit, match="identity"):
        rehearsal.check_identity()


def test_probe_checks_exited_project_without_inspecting_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rev = "a" * 40
    root = tmp_path / "npcink" / ("p2-" + rev)
    deploy = root / "src/deploy"
    deploy.mkdir(parents=True)
    lock = "119-amd64-images.json"
    (deploy / lock).write_bytes((Path(__file__).parents[2] / "deploy" / lock).read_bytes())
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    for key in ("frontend", "runtime"):
        (root / f"{key}.id").write_text("id amd64")
    project = rehearsal.PROJECT
    network = project + "_default"
    port_count = 0

    def metadata(*args: str) -> str:
        assert not any("Env" in arg or "logs" in arg or "exec" in arg for arg in args)
        if args[0] == "ps":
            return "\n".join(rehearsal.SERVICES)
        if args[:2] == ("volume", "ls"):
            return "\n".join(f"{project}_cloud-{v}-dev" for v in ("postgres", "redis", "artifacts"))
        if args[:2] == ("network", "ls"):
            return network
        if args[:2] == ("network", "inspect"):
            return "true"
        if args[:2] == ("image", "inspect"):
            return rev if "revision" in args[-1] else "id"
        assert args[:3] == ("inspect", "--type", "container")
        return (
            f"exited|0|id|false|{port_count}|{network}|1|1000000000|1073741824|{project}||0|false|no|256|[]"
        )

    monkeypatch.setattr(rehearsal, "check_mounts", lambda *args: None)
    monkeypatch.setattr(rehearsal, "docker", metadata)
    rehearsal.check_project(rev, "exited")
    with pytest.raises(SystemExit, match="unexpected image or state"):
        rehearsal.check_project(rev, "running")
    port_count = 1
    with pytest.raises(SystemExit, match="isolation drift"):
        rehearsal.check_project(rev, "exited")


def test_probe_rejects_foreign_volume_and_host_socket(tmp_path: Path) -> None:
    mount = {
        "Type": "volume",
        "Destination": "/data",
        "RW": True,
        "Name": f"{rehearsal.PROJECT}_cloud-redis-dev",
    }
    rehearsal.check_mounts("redis", tmp_path, [mount])
    with pytest.raises(SystemExit, match="mount drift"):
        rehearsal.check_mounts("redis", tmp_path, [{**mount, "Name": "foreign"}])
    with pytest.raises(SystemExit, match="mount drift"):
        rehearsal.check_mounts(
            "frontend",
            tmp_path,
            [
                {
                    "Type": "bind",
                    "Source": "/var/run/docker.sock",
                    "Destination": "/sock",
                    "RW": False,
                }
            ],
        )
