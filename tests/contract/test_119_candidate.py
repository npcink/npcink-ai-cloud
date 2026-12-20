from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from unittest.mock import patch

import pytest

from app.core.config import Settings
from scripts import check_119_candidate as candidate


def test_amd64_recipes_keep_digests_and_reject_source_drift() -> None:
    lock = candidate.image_lock()
    files = candidate.recipes(lock)
    assert files["backend"].startswith((candidate.ROOT / "Dockerfile").read_text().splitlines()[0])
    for key in ("python", "uv", "node"):
        recipe = files["frontend" if key == "node" else "backend"]
        assert recipe.count("FROM " + candidate.ref(lock[key])) == (2 if key == "python" else 1)
    lock["python"]["source_index"] = "sha256:" + "0" * 64
    with pytest.raises(ValueError, match="Dockerfile input changed"):
        candidate.recipes(lock)


def test_receipt_requires_complete_matching_snapshot(tmp_path: Path) -> None:
    receipt = tmp_path / "inventory.json"
    data = {"platform": "linux/amd64", "images": candidate.image_lock()}
    receipt.write_text(json.dumps(data))
    assert candidate.image_lock(receipt) == data["images"]
    data["images"]["redis"]["archive_sha256"] = "sha256:" + "0" * 64
    receipt.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="redis: receipt mismatch"):
        candidate.image_lock(receipt)
    data["platform"] = "linux/arm64"
    receipt.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="platform"):
        candidate.image_lock(receipt)


@pytest.fixture(scope="module")
def rendered() -> tuple[dict, dict]:
    if not shutil.which("docker"):
        pytest.skip("offline render requires the Docker Compose CLI, not a daemon")
    with patch.dict(
        os.environ,
        {
            "C119_ADMIN": "ambient-test",
            "COMPOSE_PROJECT_NAME": "wrong",
            "NPCINK_CLOUD_INTERNAL_AUTH_TOKEN": "ambient-test",
        },
    ):
        return candidate.render(candidate.image_lock())


def test_candidate_render_and_application_settings(rendered: tuple[dict, dict]) -> None:
    model, inputs = rendered
    candidate.validate(model, inputs)
    assert "ambient-test" not in json.dumps(model)
    for name in ("api", *candidate.WORKERS):
        with patch.dict(os.environ, model["services"][name]["environment"], clear=True):
            settings = Settings(_env_file=None)
        assert settings.environment == "development"
        assert settings.deployment_source_revision == inputs["C119_REVISION"]
        assert settings.service_settings_secret != settings.runtime_data_encryption_secret
    assert model["services"]["api"]["stop_grace_period"] == "1m15s"
    assert "--timeout-graceful-shutdown" in model["services"]["api"]["command"]


@pytest.mark.parametrize(
    ("service", "key", "value"),
    [
        ("api", "ports", [{"published": "8010"}]),
        ("api", "env_file", [".env.local"]),
        ("frontend", "environment", {"NPCINK_CLOUD_OPENAI_API_KEY": "placeholder"}),
        ("postgres", "network_mode", "host"),
        ("proxy", "volumes", [{"type": "bind", "source": "/var/run/docker.sock"}]),
        ("worker", "profiles", []),
        ("ops-worker", "stop_grace_period", "10s"),
        ("worker", "cgroup_parent", "other.slice"),
        ("frontend", "mem_limit", str(16 * 1024**3)),
        ("frontend", "build", {"context": "."}),
        ("redis", "image", "redis:latest"),
        ("ops-worker", "privileged", True),
    ],
)
def test_reject_unsafe_merge(
    rendered: tuple[dict, dict],
    service: str,
    key: str,
    value: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model, inputs = rendered
    monkeypatch.setitem(model["services"][service], key, value)
    with pytest.raises(ValueError):
        candidate.validate(model, inputs)


@pytest.mark.parametrize("boundary", ["network", "volume"])
def test_reject_shared_resources(
    rendered: tuple[dict, dict], boundary: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    model, inputs = rendered
    if boundary == "network":
        monkeypatch.setitem(model["networks"]["default"], "internal", False)
    else:
        monkeypatch.setitem(model["volumes"]["cloud-postgres-dev"], "name", "unrelated")
    with pytest.raises(ValueError):
        candidate.validate(model, inputs)


def test_reject_host_sized_build_pool(
    rendered: tuple[dict, dict], monkeypatch: pytest.MonkeyPatch
) -> None:
    model, inputs = rendered
    monkeypatch.setitem(model["services"]["frontend"]["environment"], "CIRCLE_NODE_TOTAL", "96")
    with pytest.raises(ValueError, match="parallelism"):
        candidate.validate(model, inputs)


def test_reject_bypassing_installation_gate(
    rendered: tuple[dict, dict], monkeypatch: pytest.MonkeyPatch
) -> None:
    model, inputs = rendered
    frontend = model["services"]["frontend"]["environment"]
    monkeypatch.setitem(frontend, "NPCINK_CLOUD_SETUP_STATE_OVERRIDE", "complete")
    with pytest.raises(ValueError, match="setup state override"):
        candidate.validate(model, inputs)
