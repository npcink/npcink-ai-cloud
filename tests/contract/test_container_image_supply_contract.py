from __future__ import annotations

import base64
import hashlib
import importlib.util
import io
import json
import re
import subprocess
import sys
import tarfile
from argparse import Namespace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]
LOCK_PATH = ROOT / "deploy" / "image-lock" / "production-images.json"
LAYER_DIGEST = "sha256:" + "b" * 64
CONFIG_BYTES = json.dumps(
    {
        "architecture": "amd64",
        "os": "linux",
        "rootfs": {"type": "layers", "diff_ids": [LAYER_DIGEST]},
    },
    separators=(",", ":"),
).encode()
SHA256 = "sha256:" + hashlib.sha256(CONFIG_BYTES).hexdigest()
SYFT_MANIFEST_BYTES = json.dumps(
    {
        "schemaVersion": 2,
        "mediaType": "application/vnd.docker.distribution.manifest.v2+json",
        "config": {
            "mediaType": "application/vnd.docker.container.image.v1+json",
            "size": len(CONFIG_BYTES),
            "digest": SHA256,
        },
        "layers": [
            {
                "mediaType": "application/vnd.docker.image.rootfs.diff.tar.gzip",
                "size": 1,
                "digest": LAYER_DIGEST,
            }
        ],
    },
    separators=(",", ":"),
).encode()
SUBJECT_SHA256 = "sha256:" + hashlib.sha256(SYFT_MANIFEST_BYTES).hexdigest()
OTHER_SHA256 = "sha256:" + "d" * 64


def _utc_text(value: datetime) -> str:
    return value.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _fresh_db_built() -> str:
    return _utc_text(datetime.now(UTC) - timedelta(hours=1))


def _supply_module() -> ModuleType:
    path = ROOT / "scripts" / "production-image-supply.py"
    spec = importlib.util.spec_from_file_location("production_image_supply", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _compose_protocol_module() -> ModuleType:
    path = ROOT / "scripts" / "check-production-compose-protocols.py"
    spec = importlib.util.spec_from_file_location("check_production_compose_protocols", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _lock() -> dict[str, object]:
    return json.loads(LOCK_PATH.read_text())


def _write_json(path: Path, payload: object) -> None:
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")


def _add_tar_bytes(archive: tarfile.TarFile, name: str, payload: bytes) -> None:
    member = tarfile.TarInfo(name)
    member.size = len(payload)
    member.mode = 0o600
    archive.addfile(member, io.BytesIO(payload))


def _write_image_archive(
    path: Path,
    *,
    archive_reference: str,
    repo_tags: list[str] | None = None,
    layer_sources: object | None = None,
    config_labels: dict[str, str] | None = None,
) -> None:
    config_payload = json.loads(CONFIG_BYTES)
    if config_labels is not None:
        config_payload["config"] = {"Labels": config_labels}
    config_bytes = json.dumps(config_payload, separators=(",", ":")).encode()
    config_name = f"blobs/sha256/{hashlib.sha256(config_bytes).hexdigest()}"
    layer_name = "blobs/sha256/" + "e" * 64
    manifest_entry: dict[str, object] = {
        "Config": config_name,
        "RepoTags": repo_tags if repo_tags is not None else [archive_reference],
        "Layers": [layer_name],
    }
    if layer_sources is not None:
        manifest_entry["LayerSources"] = layer_sources
    manifest = json.dumps([manifest_entry], separators=(",", ":")).encode()
    with tarfile.open(path, mode="w") as archive:
        _add_tar_bytes(archive, "manifest.json", manifest)
        _add_tar_bytes(archive, config_name, config_bytes)
        _add_tar_bytes(archive, layer_name, b"x")


def _syft_native(image_key: str) -> dict[str, object]:
    return {
        "source": {
            "id": SUBJECT_SHA256.split(":", 1)[1],
            "name": f"/input/{image_key}.image.tar",
            "version": SUBJECT_SHA256,
            "type": "image",
            "metadata": {
                "userInput": f"/input/{image_key}.image.tar",
                "imageID": SHA256,
                "manifestDigest": SUBJECT_SHA256,
                "mediaType": "application/vnd.docker.distribution.manifest.v2+json",
                "config": base64.b64encode(CONFIG_BYTES).decode(),
                "manifest": base64.b64encode(SYFT_MANIFEST_BYTES).decode(),
            },
        },
        "descriptor": {"name": "syft", "version": "1.33.0"},
    }


def _grype_configuration() -> dict[str, object]:
    supply = _supply_module()
    return {
        "ignore": supply.GRYPE_BUILTIN_IGNORE_RULES,
        "exclude": [],
        "only-fixed": False,
        "only-notfixed": False,
        "ignore-wontfix": "",
        "vex-documents": [],
        "vex-add": [],
        "show-suppressed": False,
        "search": {
            "scope": "squashed",
            "unindexed-archives": False,
            "indexed-archives": True,
        },
        "db": {
            "auto-update": False,
            "validate-by-hash-on-start": True,
            "validate-age": True,
        },
    }


def _scan_report(
    *, severity: str = "medium", built: str | None = None, image_key: str = "api"
) -> dict[str, object]:
    built = built or _fresh_db_built()
    return {
        "descriptor": {
            "name": "grype",
            "version": "0.98.0",
            "configuration": _grype_configuration(),
            "db": {
                "status": {
                    "schemaVersion": "v6.1.9",
                    "built": built,
                    "from": (
                        "https://grype.anchore.io/databases/v6/"
                        "vulnerability-db_v6.1.9.tar.zst?checksum=sha256%3A" + "c" * 64
                    ),
                    "valid": True,
                },
                "providers": {
                    "nvd": {
                        "captured": built,
                        "input": "xxh64:50726faea9716bd9",
                    },
                    "alpine": {
                        "captured": built,
                        "input": "xxh64:34ae38de8c990548",
                    },
                },
            },
        },
        "source": {
            "type": "image",
            "target": {
                "userInput": f"/input/{image_key}.image.tar",
                "imageID": "fixture-bom-ref",
                "manifestDigest": SUBJECT_SHA256,
            },
        },
        "distro": {"name": "alpine", "version": "3.24.1", "idLike": ["alpine"]},
        "ignoredMatches": None,
        "matches": [
            {
                "vulnerability": {
                    "id": "CVE-2999-0001",
                    "severity": severity,
                    "fix": {"versions": [], "state": ""},
                },
                "artifact": {"name": "demo", "version": "1.0.0"},
            }
        ],
    }


def _evaluate_args(
    tmp_path: Path,
    *,
    allowlist: dict[str, object],
    severity: str,
    built: str | None = None,
    source_daemon_image_id: str = SHA256,
) -> Namespace:
    tmp_path.mkdir(parents=True, exist_ok=True)
    inspect_path = tmp_path / "inspect.json"
    sbom_path = tmp_path / "sbom.json"
    syft_path = tmp_path / "syft.json"
    report_path = tmp_path / "grype.json"
    archive_path = tmp_path / "api.image.tar"
    allowlist_path = tmp_path / "allowlist.json"
    receipt_path = tmp_path / "receipt.json"
    _write_json(
        inspect_path,
        [
            {
                "Id": source_daemon_image_id,
                "RepoDigests": ["demo@" + SHA256],
                "Os": "linux",
                "Architecture": "amd64",
            }
        ],
    )
    archive_reference = "npcink-ai-cloud-api:test"
    _write_image_archive(archive_path, archive_reference=archive_reference)
    _write_json(syft_path, _syft_native("api"))
    _write_json(
        sbom_path,
        {
            "bomFormat": "CycloneDX",
            "metadata": {
                "tools": {
                    "components": [{"type": "application", "name": "syft", "version": "1.33.0"}]
                },
                "component": {
                    "bom-ref": "fixture-bom-ref",
                    "type": "container",
                    "name": "sha256",
                    "version": SUBJECT_SHA256,
                },
            },
        },
    )
    _write_json(report_path, _scan_report(severity=severity, built=built))
    _write_json(allowlist_path, allowlist)
    return Namespace(
        lock=str(LOCK_PATH),
        allowlist=str(allowlist_path),
        image_key="api",
        source_daemon_image_id=source_daemon_image_id,
        requested_reference=archive_reference,
        archive_reference=archive_reference,
        scope="focused",
        expected_platform="linux/amd64",
        docker_context="test-local-unix",
        inspect_json=str(inspect_path),
        archive=str(archive_path),
        syft_json=str(syft_path),
        sbom=str(sbom_path),
        report=str(report_path),
        receipt=str(receipt_path),
    )


def test_production_image_lock_matches_every_dockerfile_and_deploy_compose() -> None:
    supply = _supply_module()
    receipt = supply.validate_lock(LOCK_PATH, online=False)
    lock = _lock()
    inputs = {record["key"]: record for record in lock["production_inputs"]}

    assert receipt["status"] == "passed"
    assert inputs["python_runtime"]["tag"] == "python:3.15.2-alpine3.24"
    assert inputs["uv_builder"]["reference"].startswith("ghcr.io/astral-sh/uv:0.12.10@sha256:")
    assert "postgres_base" not in inputs
    assert not (ROOT / "Dockerfile.postgres").exists()
    assert inputs["node_frontend"]["tag"] == "node:22-alpine"
    assert inputs["nginx_base"]["source_file"] == "Dockerfile.nginx"
    assert inputs["redis_base"]["source_file"] == "Dockerfile.redis"
    compose_external_keys = {
        record["key"]
        for record in lock["production_inputs"]
        if record["kind"] == "compose_external"
    }
    assert compose_external_keys == set()
    assert {"caddy", "otel_collector", "jaeger"}.isdisjoint(compose_external_keys)
    for record in lock["production_inputs"]:
        if record["kind"] == "compose_external":
            assert record["release_reference"].startswith("npcink-ai-cloud-external-")
            assert record["release_reference"].endswith(":prod")
            assert "@" not in record["release_reference"]

    outputs = {record["key"]: record for record in lock["application_outputs"]}
    assert "postgres" not in outputs
    for key, service in (("external_redis", "redis"), ("external_nginx", "proxy")):
        assert outputs[key]["scan_by_default"] is True
        assert outputs[key]["compose_references"] == [
            {"source_file": path, "services": [service]}
            for path in ("docker-compose.prod.yml", "docker-compose.runtime.yml")
        ]

    for record in [*lock["production_inputs"], *lock["scanner_images"]]:
        assert re.fullmatch(r"sha256:[0-9a-f]{64}", record["digest"])
        assert record["reference"] == f"{record['tag']}@{record['digest']}"
        assert {"linux/amd64", "linux/arm64"}.issubset(record["required_platforms"])


def test_compose_release_image_variables_resolve_to_governed_defaults(
    tmp_path: Path,
) -> None:
    supply = _supply_module()
    compose_path = tmp_path / "docker-compose.yml"
    compose_path.write_text(
        """services:
  api:
    image: ${NPCINK_CLOUD_API_RELEASE_IMAGE:-npcink-ai-cloud-api:prod}
  worker:
    image: "${NPCINK_CLOUD_WORKER_RELEASE_IMAGE:-npcink-ai-cloud-worker:prod}"
  release-one-off:
    image: ${NPCINK_CLOUD_API_RELEASE_IMAGE:-npcink-ai-cloud-api:prod}
"""
    )

    assert supply._compose_images(compose_path) == {
        "api": "npcink-ai-cloud-api:prod",
        "worker": "npcink-ai-cloud-worker:prod",
    }


@pytest.mark.parametrize(
    ("image", "error"),
    [
        (
            "${RELEASE_IMAGE:-npcink-ai-cloud-api:prod}",
            "must use the exact",
        ),
        (
            "${NPCINK_CLOUD_API_RELEASE_IMAGE}",
            "must use the exact",
        ),
        (
            "${NPCINK_CLOUD_UNGOVERNED_RELEASE_IMAGE:-npcink-ai-cloud-api:prod}",
            "must use the governed NPCINK_CLOUD_API_RELEASE_IMAGE",
        ),
        (
            "${NPCINK_CLOUD_API_RELEASE_IMAGE:-}",
            "must use the exact",
        ),
    ],
)
def test_compose_release_image_variables_reject_ungoverned_forms(
    tmp_path: Path, image: str, error: str
) -> None:
    supply = _supply_module()
    compose_path = tmp_path / "docker-compose.yml"
    compose_path.write_text(f"services:\n  api:\n    image: {image}\n")

    with pytest.raises(supply.SupplyError, match=error):
        supply._compose_images(compose_path)


@pytest.mark.parametrize(
    ("service", "literal_image"),
    [
        ("api", "npcink-ai-cloud-api:prod"),
        ("callback-worker", "npcink-ai-cloud-callback-worker:prod"),
        ("frontend", "npcink-ai-cloud-frontend:prod"),
        ("ops-worker", "npcink-ai-cloud-ops-worker:prod"),
        ("proxy", "npcink-ai-cloud-external-nginx:prod"),
        ("redis", "npcink-ai-cloud-external-redis:prod"),
        ("release-one-off", "npcink-ai-cloud-api:prod"),
        ("worker", "npcink-ai-cloud-worker:prod"),
    ],
)
def test_governed_compose_services_reject_literal_mutable_images(
    tmp_path: Path, service: str, literal_image: str
) -> None:
    supply = _supply_module()
    compose_path = tmp_path / "docker-compose.yml"
    compose_path.write_text(f"services:\n  {service}:\n    image: {literal_image}\n")

    with pytest.raises(supply.SupplyError, match="must use the exact"):
        supply._compose_images(compose_path)


def test_full_release_compose_requires_release_one_off_image_seam(tmp_path: Path) -> None:
    supply = _supply_module()
    compose_path = tmp_path / "docker-compose.yml"
    compose_path.write_text(
        "services:\n"
        + "".join(
            f"  {service}:\n    image: ${{{variable}:-governed-{service}:prod}}\n"
            for service, variable in supply.COMPOSE_RELEASE_IMAGE_VARIABLES.items()
            if service != "release-one-off"
        )
    )

    with pytest.raises(
        supply.SupplyError,
        match="missing governed release image seams.*release-one-off",
    ):
        supply._compose_images(compose_path, require_all_governed_services=True)


def test_compose_release_one_off_rejects_api_image_drift(tmp_path: Path) -> None:
    supply = _supply_module()
    compose_path = tmp_path / "docker-compose.yml"
    compose_path.write_text(
        """services:
  api:
    image: ${NPCINK_CLOUD_API_RELEASE_IMAGE:-npcink-ai-cloud-api:prod}
  release-one-off:
    image: ${NPCINK_CLOUD_API_RELEASE_IMAGE:-npcink-ai-cloud-worker:prod}
"""
    )

    with pytest.raises(supply.SupplyError, match="exact governed alias of api"):
        supply._compose_images(compose_path)


def test_python_lock_and_extras_smoke_use_the_same_interpreter_line() -> None:
    lock = _lock()
    inputs = {record["key"]: record for record in lock["production_inputs"]}
    smoke = (ROOT / "scripts" / "production-python-extras-smoke.sh").read_text()

    python_tag = inputs["python_runtime"]["tag"]
    version_match = re.fullmatch(r"python:(\d+\.\d+)(?:\.\d+)?-alpine(?:\d+\.\d+)?", python_tag)
    assert version_match is not None
    assert f'PYTHON_VERSION="{version_match.group(1)}"' in smoke
    assert '--python "${PYTHON_VERSION}"' in smoke
    assert "--python 3.12" not in smoke


def test_application_runtime_identity_is_stable_and_verified_in_built_images() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text()
    smoke = (ROOT / "scripts" / "production-python-extras-smoke.sh").read_text()

    assert 'test "$(getent group 999)" = "ping:x:999:"' in dockerfile
    assert 'test -z "$(getent passwd 999 || true)"' in dockerfile
    assert "sed -i 's/^ping:x:999:$/app:x:999:/' /etc/group" in dockerfile
    assert "--uid 999 --ingroup app" in dockerfile
    assert "getent passwd app | cut -d: -f3-4" in dockerfile
    assert "getent group app | cut -d: -f3" in dockerfile
    assert "stat -c '%u:%g' /var/lib/npcink-ai-cloud/artifacts" in dockerfile
    assert "docker image inspect --format '{{.Config.User}}'" in smoke
    assert '[ "$(id -u)" = "999" ]' in smoke
    assert '[ "$(id -g)" = "999" ]' in smoke


def test_python_runtime_requires_alpine_openssl_security_update() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text()
    runtime = dockerfile.split(" AS runtime\n", 1)[1].split("\nFROM ", 1)[0]
    for package in ("libcrypto3", "libssl3"):
        assert f"'{package}>=3.5.10-r0'" in runtime


def test_python_runtime_requires_alpine_busybox_security_update() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text()
    runtime = dockerfile.split(" AS runtime\n", 1)[1].split("\nFROM ", 1)[0]
    for package in ("busybox", "busybox-binsh", "ssl_client"):
        assert f"'{package}>=1.37.0-r32'" in runtime


def test_sqlite_removal_is_production_only_and_has_runtime_smoke() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text()
    before, production = dockerfile.split("FROM runtime AS production\n", 1)
    smoke = (ROOT / "scripts" / "production-python-extras-smoke.sh").read_text()

    assert "FROM runtime AS development" in before
    assert "apk del --no-network .python-rundeps sqlite-libs" not in before
    assert "apk add --no-network --virtual .python-production-rundeps" in production
    assert "apk del --no-network .python-rundeps sqlite-libs" in production
    assert "--force-broken-world" not in production
    assert production.rstrip().endswith("USER app")
    assert 'importlib.util.find_spec("sqlite3") is None' in smoke
    assert 'PGDialect_psycopg.import_dbapi().__name__ == "psycopg"' in smoke
    assert 'scripts/scan-production-images.sh"' in smoke
    assert 'scan_image "${DEFAULT_TAG}"' in smoke
    assert 'scan_image "${ZILLIZ_TAG}"' in smoke


def test_scan_policy_is_fail_closed_and_canonical_allowlist_is_exact() -> None:
    lock = _lock()
    policy = lock["scan_policy"]
    allowlist = json.loads((ROOT / policy["allowlist_file"]).read_text())
    schema = json.loads((ROOT / "deploy" / "image-lock" / "cve-allowlist.schema.json").read_text())

    assert policy == {
        "sbom_format": "cyclonedx-json",
        "severity_threshold": "high",
        "unfixed_policy": "block",
        "unknown_severity_policy": "block",
        "max_scan_age_hours": 24,
        "max_database_age_hours": 72,
        "max_exception_days": 30,
        "allowlist_file": "deploy/image-lock/cve-allowlist.json",
        "authoritative_not_affected_file": "deploy/image-lock/authoritative-not-affected.json",
        "authoritative_not_affected_sha256": hashlib.sha256(
            (ROOT / "deploy/image-lock/authoritative-not-affected.json").read_bytes()
        ).hexdigest(),
        "generated_artifacts_must_not_be_committed": True,
    }
    assert allowlist["schema_version"] == "npcink.production-image-cve-allowlist.v1"
    entries = allowlist["entries"]
    assert len(entries) == 5
    assert {(e["vulnerability_id"], e["package"], e["package_version"]) for e in entries} == {
        ("CVE-2026-120664", "libcrypto3", "3.5.10-r0"),
        ("CVE-2026-120664", "libssl3", "3.5.10-r0"),
        ("CVE-2026-157324", "busybox", "1.37.0-r35"),
        ("CVE-2026-157324", "busybox-binsh", "1.37.0-r35"),
        ("CVE-2026-157324", "ssl_client", "1.37.0-r35"),
    }
    for entry in entries:
        assert entry["image"] == "api"
        assert entry["owner"] == "release-security"
        assert entry["expires_on"] == "2027-01-30"
        assert "Internal development only" in entry["reason"]
    required = schema["properties"]["entries"]["items"]["required"]
    assert {"image", "vulnerability_id", "package", "package_version"}.issubset(required)
    assert {"owner", "reason", "expires_on"}.issubset(required)
    assert schema["properties"]["entries"]["items"]["additionalProperties"] is False


def test_release_policy_uses_normalized_compose_protocol_guard() -> None:
    policy = (ROOT / "scripts" / "check-release-policy.sh").read_text()

    for marker in ("quic", "http3", "http_v3", "/udp"):
        assert f'reject_marker_case_insensitive "${{production_path}}" \'{marker}\'' in policy
    assert "deploy/magick-domain-nginx.conf.template" in policy
    assert 'python3 "${ROOT_DIR}/scripts/check-production-compose-protocols.py"' in policy


def test_normalized_compose_protocol_guard_rejects_every_udp_shape() -> None:
    module = _compose_protocol_module()

    assert module.udp_publications(
        {
            "services": {
                "short": {"ports": ["443:443/udp"]},
                "block": {"ports": [{"target": 443, "published": 443, "protocol": "UDP"}]},
                "flow": {"ports": [{"target": 8443, "published": 8443, "protocol": "udp"}]},
            }
        }
    ) == ["short.ports[0]", "block.ports[0]", "flow.ports[0]"]
    assert module.udp_publications(
        {
            "services": {
                "short": {"ports": ["127.0.0.1:${PORT:-8010}:8080"]},
                "long": {"ports": [{"target": 443, "published": 443, "protocol": "tcp"}]},
                "none": {},
            }
        }
    ) == []


def test_compose_protocol_guard_defaults_to_repository_paths_from_outside_checkout(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    module = _compose_protocol_module()
    commands: list[list[str]] = []

    def fake_run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, '{"services": {}}', "")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(module.subprocess, "run", fake_run)
    monkeypatch.setattr(sys, "argv", ["check-production-compose-protocols.py"])

    assert module.main() == 0
    assert [Path(command[3]) for command in commands] == [
        ROOT / "docker-compose.prod.yml",
        ROOT / "docker-compose.runtime.yml",
    ]


def test_active_release_contract_records_retired_openssl_exceptions() -> None:
    policy = (ROOT / "docs" / "cloud-production-release-policy-v1.md").read_text()
    checklist = (ROOT / "deploy" / "RELEASE_CHECKLIST.md").read_text()

    for surface in (policy, checklist):
        assert "CVE-2026-14456" in surface
        assert "2026-09-19" in surface
        assert "libcrypto3" in surface
        assert "libssl3" in surface
        assert "3.5.7-r0" in surface
        assert "QUIC" in surface
        assert "HTTP/3" in surface
        assert "UDP" in surface
    for surface in (policy, checklist):
        assert "Do not promote or deploy to production with these entries" in surface
        assert surface.count("Active image CVE exception: api ") == 5
        assert "`CVE-2026-119170` (#1439) expired on 2026-11-22 (UTC)" in surface
        assert "2026-10-25" in surface
        assert "2026-10-27" in surface
    assert "images are active from 2026-10-11 until 2026-10-25" not in policy
    assert "quoted and unquoted Compose UDP protocols" in checklist


def test_high_unfixed_finding_blocks_and_exact_temporary_exception_is_audited(
    tmp_path: Path,
) -> None:
    supply = _supply_module()
    empty = {"schema_version": "npcink.production-image-cve-allowlist.v1", "entries": []}
    blocked_args = _evaluate_args(tmp_path / "blocked", allowlist=empty, severity="high")

    assert supply.evaluate_scan(blocked_args) == 1
    blocked = json.loads(Path(blocked_args.receipt).read_text())
    assert blocked["status"] == "failed"
    assert blocked["unallowlisted_blocking_finding_count"] == 1
    assert blocked["unallowlisted_blocking_findings"][0]["fix_state"] == "unknown"
    assert blocked["grype_database"]["schema_version"] == "v6.1.9"
    assert "checksum=sha256%3A" in blocked["grype_database"]["source"]
    assert blocked["lock_sha256"] == hashlib.sha256(LOCK_PATH.read_bytes()).hexdigest()
    assert blocked["syft_version"] == "1.33.0"

    exception = {
        "schema_version": "npcink.production-image-cve-allowlist.v1",
        "entries": [
            {
                "image": "api",
                "vulnerability_id": "CVE-2999-0001",
                "package": "demo",
                "package_version": "1.0.0",
                "owner": "security-team",
                "reason": "Confirmed upstream false positive pending database correction.",
                "expires_on": (supply._utc_now().date() + timedelta(days=10)).isoformat(),
            }
        ],
    }
    allowed_dir = tmp_path / "allowed"
    allowed_dir.mkdir()
    allowed_args = _evaluate_args(allowed_dir, allowlist=exception, severity="high")
    assert supply.evaluate_scan(allowed_args) == 0
    allowed = json.loads(Path(allowed_args.receipt).read_text())
    assert allowed["status"] == "passed"
    assert allowed["allowlisted_blocking_finding_count"] == 1


@pytest.mark.parametrize("package", ["libcrypto3", "libssl3"])
def test_retired_python_and_openssl_findings_block_with_canonical_allowlist(
    tmp_path: Path, package: str
) -> None:
    supply = _supply_module()
    allowlist_path = ROOT / _lock()["scan_policy"]["allowlist_file"]
    args = _evaluate_args(
        tmp_path, allowlist=json.loads(allowlist_path.read_text()), severity="high"
    )
    args.allowlist = str(allowlist_path)
    report = json.loads(Path(args.report).read_text())
    active = json.loads(allowlist_path.read_text())["entries"]
    for entry in active:
        report["matches"].append({
            "vulnerability": {"id": entry["vulnerability_id"], "severity": "high"},
            "artifact": {"name": entry["package"], "version": entry["package_version"]},
        })
    report["matches"].append({
        "vulnerability": {"id": "CVE-2026-119170", "severity": "high"},
        "artifact": {"name": "python", "version": "3.14.10"},
    })
    report["matches"][0]["vulnerability"]["id"] = "CVE-2026-14456"
    report["matches"][0]["artifact"] = {"name": package, "version": "3.5.7-r0"}
    _write_json(Path(args.report), report)

    assert supply.evaluate_scan(args) == 1
    receipt = json.loads(Path(args.receipt).read_text())
    assert receipt["status"] == "failed"
    assert receipt["allowlisted_blocking_finding_count"] == len(active)
    assert {
        finding["vulnerability_id"] for finding in receipt["unallowlisted_blocking_findings"]
    } == {"CVE-2026-14456", "CVE-2026-119170"}


def test_expired_or_stale_allowlist_entry_fails_closed(tmp_path: Path) -> None:
    supply = _supply_module()
    expired = {
        "schema_version": "npcink.production-image-cve-allowlist.v1",
        "entries": [
            {
                "image": "api",
                "vulnerability_id": "CVE-2999-0001",
                "package": "demo",
                "package_version": "1.0.0",
                "owner": "security-team",
                "reason": "Expired exception must never be accepted.",
                "expires_on": "2000-01-01",
            }
        ],
    }
    args = _evaluate_args(tmp_path, allowlist=expired, severity="high")
    with pytest.raises(supply.SupplyError, match="expired"):
        supply.evaluate_scan(args)

    too_long = json.loads(json.dumps(expired))
    too_long["entries"][0]["expires_on"] = (
        supply._utc_now().date() + timedelta(days=31)
    ).isoformat()
    too_long_args = _evaluate_args(tmp_path / "too-long", allowlist=too_long, severity="high")
    with pytest.raises(supply.SupplyError, match="30-day maximum"):
        supply.evaluate_scan(too_long_args)


def test_grype_database_age_boundary_and_future_time_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    supply = _supply_module()
    now = datetime(2030, 1, 4, 12, 0, tzinfo=UTC)
    monkeypatch.setattr(supply, "_utc_now", lambda: now)
    empty = {"schema_version": "npcink.production-image-cve-allowlist.v1", "entries": []}

    boundary = _evaluate_args(
        tmp_path / "boundary",
        allowlist=empty,
        severity="medium",
        built=_utc_text(now - timedelta(hours=72)),
    )
    assert supply.evaluate_scan(boundary) == 0

    stale = _evaluate_args(
        tmp_path / "stale-db",
        allowlist=empty,
        severity="medium",
        built=_utc_text(now - timedelta(hours=72, seconds=1)),
    )
    with pytest.raises(supply.SupplyError, match="database is stale"):
        supply.evaluate_scan(stale)

    future = _evaluate_args(
        tmp_path / "future-db",
        allowlist=empty,
        severity="medium",
        built=_utc_text(now + timedelta(seconds=1)),
    )
    with pytest.raises(supply.SupplyError, match="timestamp is in the future"):
        supply.evaluate_scan(future)


def test_evaluator_rejects_wrong_release_reference_repo_digest_and_lock_override(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    supply = _supply_module()
    # Preserve the old upstream-digest guard even when the current lock builds
    # patched service outputs. Old release bundles still need that guard.
    scan_targets = supply._scan_targets

    def legacy_targets(lock):
        targets = scan_targets(lock)
        upstream = next(item for item in lock["production_inputs"] if item["key"] == "redis_base")
        targets["redis"] = {
            "reference": upstream["reference"],
            "archive_reference": "npcink-ai-cloud-external-redis:prod",
            "kind": "compose_external",
        }
        return targets

    monkeypatch.setattr(supply, "_scan_targets", legacy_targets)
    built = _fresh_db_built()
    _write_release_receipt(supply, tmp_path, "redis", built=built)
    lock = _lock()
    reference = supply._scan_targets(lock)["redis"]["reference"]
    args = Namespace(
        lock=str(LOCK_PATH),
        allowlist=str(ROOT / lock["scan_policy"]["allowlist_file"]),
        image_key="redis",
        source_daemon_image_id=SHA256,
        requested_reference="redis:7-alpine@" + OTHER_SHA256,
        archive_reference=supply._scan_targets(lock)["redis"]["archive_reference"],
        scope="release",
        expected_platform="linux/amd64",
        docker_context="test-local-unix",
        inspect_json=str(tmp_path / "redis.image-inspect.json"),
        archive=str(tmp_path / "redis.image.tar"),
        syft_json=str(tmp_path / "redis.syft.json"),
        sbom=str(tmp_path / "redis.sbom.cdx.json"),
        report=str(tmp_path / "redis.grype.json"),
        receipt=str(tmp_path / "wrong.receipt.json"),
    )
    with pytest.raises(supply.SupplyError, match="reference mismatch"):
        supply.evaluate_scan(args)

    args.requested_reference = reference
    inspect_payload = json.loads(Path(args.inspect_json).read_text())
    inspect_payload[0]["RepoDigests"] = ["redis@" + OTHER_SHA256]
    _write_json(Path(args.inspect_json), inspect_payload)
    with pytest.raises(supply.SupplyError, match="do not bind requested digest"):
        supply.evaluate_scan(args)

    copied_lock = tmp_path / "production-images.json"
    copied_lock.write_bytes(LOCK_PATH.read_bytes())
    args.lock = str(copied_lock)
    with pytest.raises(supply.SupplyError, match="canonical repository image lock"):
        supply.evaluate_scan(args)


def test_evaluator_rejects_sbom_or_grype_target_for_another_image(tmp_path: Path) -> None:
    supply = _supply_module()
    empty = {"schema_version": "npcink.production-image-cve-allowlist.v1", "entries": []}
    args = _evaluate_args(tmp_path, allowlist=empty, severity="medium")
    sbom = json.loads(Path(args.sbom).read_text())
    sbom["metadata"]["component"]["version"] = OTHER_SHA256
    _write_json(Path(args.sbom), sbom)
    with pytest.raises(supply.SupplyError, match="CycloneDX component"):
        supply.evaluate_scan(args)

    sbom["metadata"]["component"]["version"] = SUBJECT_SHA256
    _write_json(Path(args.sbom), sbom)
    syft = json.loads(Path(args.syft_json).read_text())
    syft["source"]["metadata"]["imageID"] = OTHER_SHA256
    _write_json(Path(args.syft_json), syft)
    with pytest.raises(supply.SupplyError, match="source imageID"):
        supply.evaluate_scan(args)

    syft["source"]["metadata"]["imageID"] = SHA256
    _write_json(Path(args.syft_json), syft)
    report = json.loads(Path(args.report).read_text())
    report["source"]["target"]["manifestDigest"] = OTHER_SHA256
    _write_json(Path(args.report), report)
    with pytest.raises(supply.SupplyError, match="Syft subject manifest"):
        supply.evaluate_scan(args)


def test_evaluator_rejects_extra_docker_archive_repo_tag(tmp_path: Path) -> None:
    supply = _supply_module()
    empty = {"schema_version": "npcink.production-image-cve-allowlist.v1", "entries": []}
    args = _evaluate_args(tmp_path, allowlist=empty, severity="medium")
    _write_image_archive(
        Path(args.archive),
        archive_reference=args.archive_reference,
        repo_tags=[args.archive_reference, "attacker.example/undeclared:latest"],
    )

    with pytest.raises(supply.SupplyError, match="exact singleton archive reference"):
        supply.evaluate_scan(args)


def test_normalize_archive_removes_classic_store_layer_sources(tmp_path: Path) -> None:
    supply = _supply_module()
    archive_path = tmp_path / "api.image.tar"
    archive_reference = "npcink-ai-cloud-api:prod"
    _write_image_archive(
        archive_path,
        archive_reference=archive_reference,
        layer_sources={
            "sha256:" + "e" * 64: {"mediaType": "application/vnd.docker.image.rootfs.diff.tar"}
        },
    )

    args = Namespace(archive=str(archive_path), archive_reference=archive_reference)
    assert supply.normalize_archive(args) == 0
    with tarfile.open(archive_path, mode="r:") as archive:
        manifest = json.loads(archive.extractfile("manifest.json").read())
    assert set(manifest[0]) == {"Config", "RepoTags", "Layers"}
    assert (
        supply._docker_archive_subject(archive_path, archive_reference=archive_reference)[
            "config_image_id"
        ]
        == SHA256
    )


def test_normalize_archive_rejects_invalid_layer_sources(tmp_path: Path) -> None:
    supply = _supply_module()
    archive_path = tmp_path / "api.image.tar"
    archive_reference = "npcink-ai-cloud-api:prod"
    _write_image_archive(
        archive_path,
        archive_reference=archive_reference,
        layer_sources=["unexpected"],
    )

    args = Namespace(archive=str(archive_path), archive_reference=archive_reference)
    with pytest.raises(supply.SupplyError, match="LayerSources"):
        supply.normalize_archive(args)


def test_application_image_cache_binds_fingerprint_platform_and_archive(
    tmp_path: Path,
) -> None:
    supply = _supply_module()
    fingerprint = "1" * 64
    archive_path = tmp_path / "api.image.tar"
    _write_image_archive(
        archive_path,
        archive_reference="npcink-ai-cloud-api:prod",
        config_labels={
            supply.APPLICATION_IMAGE_KEY_LABEL: "api",
            supply.APPLICATION_IMAGE_FINGERPRINT_LABEL: fingerprint,
        },
    )
    cache_dir = tmp_path / "cache" / "api"
    write_args = Namespace(
        lock=str(LOCK_PATH),
        image_key="api",
        application_fingerprint=fingerprint,
        expected_platform="linux/amd64",
        archive=str(archive_path),
        output_dir=str(cache_dir),
    )

    assert supply.write_application_cache(write_args) == 0
    manifest = json.loads((cache_dir / "manifest.json").read_text())
    assert manifest["schema"] == supply.APPLICATION_IMAGE_CACHE_CONTRACT
    assert manifest["application_fingerprint"] == fingerprint
    assert (
        manifest["archive_sha256"]
        == hashlib.sha256((cache_dir / "image.tar").read_bytes()).hexdigest()
    )

    verify_args = Namespace(
        lock=str(LOCK_PATH),
        image_key="api",
        application_fingerprint=fingerprint,
        expected_platform="linux/amd64",
        cache_dir=str(cache_dir),
    )
    assert supply.verify_application_cache(verify_args) == 0


def test_application_image_cache_rejects_wrong_label_or_tampered_archive(
    tmp_path: Path,
) -> None:
    supply = _supply_module()
    fingerprint = "2" * 64
    archive_path = tmp_path / "api.image.tar"
    _write_image_archive(
        archive_path,
        archive_reference="npcink-ai-cloud-api:prod",
        config_labels={
            supply.APPLICATION_IMAGE_KEY_LABEL: "api",
            supply.APPLICATION_IMAGE_FINGERPRINT_LABEL: "3" * 64,
        },
    )
    args = Namespace(
        lock=str(LOCK_PATH),
        image_key="api",
        application_fingerprint=fingerprint,
        expected_platform="linux/amd64",
        archive=str(archive_path),
        output_dir=str(tmp_path / "wrong-label"),
    )
    with pytest.raises(supply.SupplyError, match="source label mismatch"):
        supply.write_application_cache(args)

    _write_image_archive(
        archive_path,
        archive_reference="npcink-ai-cloud-api:prod",
        config_labels={
            supply.APPLICATION_IMAGE_KEY_LABEL: "api",
            supply.APPLICATION_IMAGE_FINGERPRINT_LABEL: fingerprint,
        },
    )
    args.output_dir = str(tmp_path / "valid")
    assert supply.write_application_cache(args) == 0
    cached_archive = Path(args.output_dir) / "image.tar"
    cached_archive.write_bytes(cached_archive.read_bytes() + b"tampered")
    verify_args = Namespace(
        lock=str(LOCK_PATH),
        image_key="api",
        application_fingerprint=fingerprint,
        expected_platform="linux/amd64",
        cache_dir=args.output_dir,
    )
    with pytest.raises(supply.SupplyError, match="archive_size mismatch"):
        supply.verify_application_cache(verify_args)


def test_receipt_separates_portable_config_id_from_multiarch_daemon_id(tmp_path: Path) -> None:
    supply = _supply_module()
    empty = {"schema_version": "npcink.production-image-cve-allowlist.v1", "entries": []}
    args = _evaluate_args(
        tmp_path,
        allowlist=empty,
        severity="medium",
        source_daemon_image_id=OTHER_SHA256,
    )
    assert supply.evaluate_scan(args) == 0
    receipt = json.loads(Path(args.receipt).read_text())
    assert receipt["config_image_id"] == SHA256
    assert receipt["syft_subject_manifest_digest"] == SUBJECT_SHA256
    assert receipt["source_daemon_image_id"] == OTHER_SHA256


def test_evaluator_rejects_grype_suppressions_and_mutable_result_policy(tmp_path: Path) -> None:
    supply = _supply_module()
    empty = {"schema_version": "npcink.production-image-cve-allowlist.v1", "entries": []}
    args = _evaluate_args(tmp_path, allowlist=empty, severity="medium")
    report = json.loads(Path(args.report).read_text())
    report["ignoredMatches"] = [
        {
            "vulnerability": {"id": "CVE-2999-9999"},
            "artifact": {"name": "hidden", "version": "1"},
        }
    ]
    _write_json(Path(args.report), report)
    with pytest.raises(supply.SupplyError, match="suppressed vulnerability matches"):
        supply.evaluate_scan(args)

    report["ignoredMatches"] = None
    report["descriptor"]["configuration"]["exclude"] = ["/app"]
    _write_json(Path(args.report), report)
    with pytest.raises(supply.SupplyError, match="can suppress governed findings"):
        supply.evaluate_scan(args)

    report["descriptor"]["configuration"]["exclude"] = []
    report["descriptor"]["configuration"]["db"]["auto-update"] = True
    _write_json(Path(args.report), report)
    with pytest.raises(supply.SupplyError, match="database runtime configuration"):
        supply.evaluate_scan(args)

    report["descriptor"]["configuration"]["db"]["auto-update"] = False
    report["descriptor"]["name"] = "not-grype"
    _write_json(Path(args.report), report)
    with pytest.raises(supply.SupplyError, match="locked Grype scanner descriptor"):
        supply.evaluate_scan(args)


def _write_release_receipt(
    supply: ModuleType,
    directory: Path,
    key: str,
    *,
    built: str,
    severity: str = "medium",
) -> str:
    lock = _lock()
    target = supply._scan_targets(lock)[key]
    reference = target["reference"]
    archive_reference = target["archive_reference"]
    repo_digests: list[str] = []
    if target["kind"] == "compose_external":
        repo_digests = [
            f"{supply._repository_from_reference(reference)}@{reference.rsplit('@', 1)[1]}"
        ]

    inspect_path = directory / f"{key}.image-inspect.json"
    archive_path = directory / f"{key}.image.tar"
    syft_path = directory / f"{key}.syft.json"
    sbom_path = directory / f"{key}.sbom.cdx.json"
    report_path = directory / f"{key}.grype.json"
    receipt_path = directory / f"{key}.receipt.json"
    _write_json(
        inspect_path,
        [
            {
                "Id": SHA256,
                "RepoDigests": repo_digests,
                "Os": "linux",
                "Architecture": "amd64",
            }
        ],
    )
    _write_image_archive(archive_path, archive_reference=archive_reference)
    _write_json(syft_path, _syft_native(key))
    _write_json(
        sbom_path,
        {
            "bomFormat": "CycloneDX",
            "metadata": {
                "tools": {
                    "components": [{"type": "application", "name": "syft", "version": "1.33.0"}]
                },
                "component": {
                    "bom-ref": "fixture-bom-ref",
                    "type": "container",
                    "name": "sha256",
                    "version": SUBJECT_SHA256,
                },
            },
        },
    )
    report = _scan_report(severity=severity, built=built, image_key=key)
    canonical_allowlist = json.loads((ROOT / lock["scan_policy"]["allowlist_file"]).read_text())
    matches = report["matches"]
    assert isinstance(matches, list)
    for entry in canonical_allowlist["entries"]:
        if entry["image"] == key:
            matches.append(
                {
                    "vulnerability": {
                        "id": entry["vulnerability_id"],
                        "severity": "high",
                        "fix": {"versions": [], "state": ""},
                    },
                    "artifact": {
                        "name": entry["package"],
                        "version": entry["package_version"],
                    },
                }
            )
    _write_json(report_path, report)
    args = Namespace(
        lock=str(LOCK_PATH),
        allowlist=str(ROOT / lock["scan_policy"]["allowlist_file"]),
        image_key=key,
        source_daemon_image_id=SHA256,
        requested_reference=reference,
        archive_reference=archive_reference,
        scope="release",
        expected_platform="linux/amd64",
        docker_context="test-local-unix",
        inspect_json=str(inspect_path),
        archive=str(archive_path),
        syft_json=str(syft_path),
        sbom=str(sbom_path),
        report=str(report_path),
        receipt=str(receipt_path),
    )
    expected_result = 0 if severity == "medium" else 1
    assert supply.evaluate_scan(args) == expected_result
    return str(receipt_path)


def _equivalence(lock: dict[str, object]) -> dict[str, object]:
    outputs = {record["key"]: record for record in lock["application_outputs"]}
    return {
        "contract_version": "npcink.production-image-equivalence.v1",
        "status": "passed",
        "generated_at_utc": _utc_text(datetime.now(UTC)),
        "images": [
            {
                "key": key,
                "reference": record["reference"],
                "representative_key": record["scan_equivalent_to"],
                "representative_reference": outputs[record["scan_equivalent_to"]]["reference"],
                "image_id": SHA256,
                "representative_image_id": SHA256,
                "status": "passed",
            }
            for key, record in outputs.items()
            if record.get("scan_equivalent_to")
        ],
    }


def test_equivalence_inspects_the_selected_platform(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    supply = _supply_module()
    commands: list[list[str]] = []

    def fake_run(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, stdout=f"{SHA256}\n", stderr="")

    monkeypatch.setattr(supply.subprocess, "run", fake_run)
    output = tmp_path / "equivalence.json"
    args = Namespace(
        lock=str(LOCK_PATH),
        output=str(output),
        expected_platform="linux/amd64",
        docker_platform_inspect="platform",
    )

    assert supply.verify_equivalence(args) == 0
    assert commands
    assert all(command[3:5] == ["--platform", "linux/amd64"] for command in commands)
    assert json.loads(output.read_text())["status"] == "passed"


def test_equivalence_uses_plain_inspect_for_classic_docker_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    supply = _supply_module()
    commands: list[list[str]] = []

    def fake_run(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, stdout=f"{SHA256}\n", stderr="")

    monkeypatch.setattr(supply.subprocess, "run", fake_run)
    args = Namespace(
        lock=str(LOCK_PATH),
        output=str(tmp_path / "equivalence.json"),
        expected_platform="linux/amd64",
        docker_platform_inspect="classic",
    )

    assert supply.verify_equivalence(args) == 0
    assert commands
    assert all(command[0:3] == ["docker", "image", "inspect"] for command in commands)
    assert all("--platform" not in command for command in commands)


def test_release_scan_index_requires_complete_deploy_set_and_real_id_equivalence(
    tmp_path: Path,
) -> None:
    supply = _supply_module()
    lock = _lock()
    required_keys = sorted(
        {record["key"] for record in lock["application_outputs"] if record.get("scan_by_default")}
        | {
            record["key"]
            for record in lock["production_inputs"]
            if record["kind"] == "compose_external"
        }
    )
    receipt_paths: list[str] = []
    db_built = _fresh_db_built()
    for key in required_keys:
        receipt_paths.append(_write_release_receipt(supply, tmp_path, key, built=db_built))

    equivalence_path = tmp_path / "equivalence.json"
    equivalence = _equivalence(lock)
    _write_json(equivalence_path, equivalence)
    output = tmp_path / "index.json"
    args = Namespace(
        lock=str(LOCK_PATH),
        output=str(output),
        scope="release",
        expected_platform="linux/amd64",
        equivalence_json=str(equivalence_path),
        receipts=receipt_paths,
    )
    assert supply.write_index(args) == 0
    index = json.loads(output.read_text())
    assert index["release_gate"] is True
    assert index["required_image_keys"] == required_keys
    assert all(re.fullmatch(r"[0-9a-f]{64}", image["receipt_sha256"]) for image in index["images"])

    args.receipts = receipt_paths[:-1]
    with pytest.raises(supply.SupplyError, match="incomplete"):
        supply.write_index(args)

    args.receipts = receipt_paths
    bad_equivalence = json.loads(json.dumps(equivalence))
    bad_equivalence["images"][0]["image_id"] = OTHER_SHA256
    bad_equivalence["images"][0]["representative_image_id"] = OTHER_SHA256
    _write_json(equivalence_path, bad_equivalence)
    with pytest.raises(supply.SupplyError, match="representative scan receipt"):
        supply.write_index(args)

    _write_json(equivalence_path, equivalence)
    api_path = Path(
        _write_release_receipt(supply, tmp_path, "api", built=db_built, severity="high")
    )
    forged = json.loads(api_path.read_text())
    forged["status"] = "passed"
    forged["blocking_finding_count"] = 0
    forged["allowlisted_blocking_finding_count"] = 0
    forged["allowlisted_blocking_findings"] = []
    forged["unallowlisted_blocking_finding_count"] = 0
    forged["unallowlisted_blocking_findings"] = []
    _write_json(api_path, forged)
    with pytest.raises(supply.SupplyError, match="Grype report"):
        supply.write_index(args)

    forged["blocking_finding_count"] = 1
    forged["authoritatively_not_affected_blocking_finding_count"] = 1
    forged["authoritatively_not_affected_blocking_findings"] = [
        {
            "vulnerability_id": "CVE-2099-9999",
            "package": "python",
            "package_version": "3.14.7",
            "severity": "high",
            "fix_state": "not-fixed",
            "adjudication": "authoritatively_not_affected",
        }
    ]
    _write_json(api_path, forged)
    with pytest.raises(supply.SupplyError, match="absent from the governed adjudications"):
        supply.write_index(args)


def test_release_index_rejects_mixed_grype_database_identities(tmp_path: Path) -> None:
    supply = _supply_module()
    lock = _lock()
    required_keys = sorted(supply._release_scan_targets(lock))
    db_built = _fresh_db_built()
    receipt_paths = [
        _write_release_receipt(supply, tmp_path, key, built=db_built) for key in required_keys
    ]
    receipt_paths[-1] = _write_release_receipt(
        supply,
        tmp_path,
        required_keys[-1],
        built=_utc_text(datetime.now(UTC) - timedelta(hours=2)),
    )
    equivalence_path = tmp_path / "equivalence.json"
    _write_json(equivalence_path, _equivalence(lock))
    args = Namespace(
        lock=str(LOCK_PATH),
        output=str(tmp_path / "index.json"),
        scope="release",
        expected_platform="linux/amd64",
        equivalence_json=str(equivalence_path),
        receipts=receipt_paths,
    )
    with pytest.raises(supply.SupplyError, match="one Grype database identity"):
        supply.write_index(args)


def _reuse_args(
    *, reuse_dir: Path, output_dir: Path, source_daemon_image_id: str = SHA256
) -> Namespace:
    supply = _supply_module()
    target = supply._scan_targets(_lock())["api"]
    return Namespace(
        lock=str(LOCK_PATH),
        image_key="api",
        source_daemon_image_id=source_daemon_image_id,
        requested_reference=target["reference"],
        archive_reference=target["archive_reference"],
        scope="release",
        expected_platform="linux/amd64",
        reuse_dir=str(reuse_dir),
        output_dir=str(output_dir),
    )


def test_scan_reuse_copies_only_fresh_exact_complete_evidence(tmp_path: Path) -> None:
    supply = _supply_module()
    reuse_dir = tmp_path / "reuse"
    reuse_dir.mkdir()
    _write_release_receipt(supply, reuse_dir, "api", built=_fresh_db_built())
    output_dir = tmp_path / "output"

    assert supply.reuse_scan_evidence(_reuse_args(reuse_dir=reuse_dir, output_dir=output_dir)) == 0
    expected_names = {
        "api.image.tar",
        "api.image-inspect.json",
        "api.syft.json",
        "api.sbom.cdx.json",
        "api.grype.json",
        "api.receipt.json",
    }
    assert {path.name for path in output_dir.iterdir()} == expected_names
    assert all(
        (output_dir / name).read_bytes() == (reuse_dir / name).read_bytes()
        for name in expected_names
    )


def test_scan_reuse_rejects_image_drift_staleness_and_artifact_tampering(
    tmp_path: Path,
) -> None:
    supply = _supply_module()
    reuse_dir = tmp_path / "reuse"
    reuse_dir.mkdir()
    receipt_path = Path(_write_release_receipt(supply, reuse_dir, "api", built=_fresh_db_built()))

    with pytest.raises(supply.SupplyError, match="image ID changed"):
        supply.reuse_scan_evidence(
            _reuse_args(
                reuse_dir=reuse_dir,
                output_dir=tmp_path / "image-drift",
                source_daemon_image_id=OTHER_SHA256,
            )
        )
    assert not (tmp_path / "image-drift").exists() or not any((tmp_path / "image-drift").iterdir())

    receipt = json.loads(receipt_path.read_text())
    receipt["generated_at_utc"] = _utc_text(datetime.now(UTC) - timedelta(hours=25))
    _write_json(receipt_path, receipt)
    with pytest.raises(supply.SupplyError, match="evidence is stale"):
        supply.reuse_scan_evidence(_reuse_args(reuse_dir=reuse_dir, output_dir=tmp_path / "stale"))

    receipt["generated_at_utc"] = _utc_text(datetime.now(UTC))
    _write_json(receipt_path, receipt)
    (reuse_dir / "api.sbom.cdx.json").write_text("{}\n")
    with pytest.raises(supply.SupplyError, match="artifact hash mismatch"):
        supply.reuse_scan_evidence(
            _reuse_args(reuse_dir=reuse_dir, output_dir=tmp_path / "tampered")
        )

    receipt_path.unlink()
    receipt_path.symlink_to(reuse_dir / "api.grype.json")
    with pytest.raises(supply.SupplyError, match="must not be a symbolic link"):
        supply.reuse_scan_evidence(
            _reuse_args(reuse_dir=reuse_dir, output_dir=tmp_path / "symlink")
        )


def test_cached_scan_materials_can_be_re_evaluated_with_a_new_database(
    tmp_path: Path,
) -> None:
    supply = _supply_module()
    lock = _lock()
    target = supply._scan_targets(lock)["api"]
    old_built = _utc_text(datetime.now(UTC) - timedelta(hours=2))
    new_built = _fresh_db_built()
    receipt_path = Path(_write_release_receipt(supply, tmp_path, "api", built=old_built))
    stable_paths = [
        tmp_path / "api.image.tar",
        tmp_path / "api.image-inspect.json",
        tmp_path / "api.syft.json",
        tmp_path / "api.sbom.cdx.json",
    ]
    stable_hashes = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in stable_paths
    }

    report = _scan_report(built=new_built, image_key="api")
    canonical_allowlist = json.loads((ROOT / lock["scan_policy"]["allowlist_file"]).read_text())
    matches = report["matches"]
    assert isinstance(matches, list)
    for entry in canonical_allowlist["entries"]:
        if entry["image"] == "api":
            matches.append(
                {
                    "vulnerability": {
                        "id": entry["vulnerability_id"],
                        "severity": "high",
                        "fix": {"versions": [], "state": ""},
                    },
                    "artifact": {
                        "name": entry["package"],
                        "version": entry["package_version"],
                    },
                }
            )
    _write_json(tmp_path / "api.grype.json", report)
    args = Namespace(
        lock=str(LOCK_PATH),
        allowlist=str(ROOT / lock["scan_policy"]["allowlist_file"]),
        image_key="api",
        source_daemon_image_id=SHA256,
        requested_reference=target["reference"],
        archive_reference=target["archive_reference"],
        scope="release",
        expected_platform="linux/amd64",
        docker_context="test-local-unix",
        inspect_json=str(tmp_path / "api.image-inspect.json"),
        archive=str(tmp_path / "api.image.tar"),
        syft_json=str(tmp_path / "api.syft.json"),
        sbom=str(tmp_path / "api.sbom.cdx.json"),
        report=str(tmp_path / "api.grype.json"),
        receipt=str(receipt_path),
    )

    assert supply.evaluate_scan(args) == 0
    refreshed = json.loads(receipt_path.read_text())
    assert refreshed["grype_database"]["built"] == new_built
    assert refreshed["grype_database"]["built"] != old_built
    assert {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in stable_paths
    } == stable_hashes


@pytest.mark.parametrize("with_equivalence", [False, True])
@pytest.mark.parametrize("index_exit_code", [0, 42])
def test_scan_index_handles_optional_arguments_and_propagates_failure(
    tmp_path: Path,
    with_equivalence: bool,
    index_exit_code: int,
) -> None:
    source = (ROOT / "scripts" / "scan-production-images.sh").read_text()
    function = (
        "write_scan_index() {"
        + source.split("write_scan_index() {", 1)[1].split("\n}", 1)[0]
        + "\n}"
    )
    # /bin/bash is macOS's 3.2 shell on the authoring host and Bash 5 in CI.
    # Exercise the real function with no Docker or vulnerability feed calls.
    harness = """
set -euo pipefail
ROOT_DIR=/source
LOCK_FILE=/source/lock.json
INDEX_SCOPE=focused
RELEASE_PLATFORM=linux/arm64
OUTPUT_DIR=/reports
EQUIVALENCE_ARGS=()
RECEIPTS=("/reports/api receipt.json")
if [ "$1" = True ]; then EQUIVALENCE_ARGS=(--equivalence /reports/equivalence.json); fi
"""
    harness += f"python3() {{ printf '<%s>\\n' \"$@\"; return {index_exit_code}; }}\n"
    result = subprocess.run(
        [
            "/bin/bash",
            "-c",
            harness + function + "\nwrite_scan_index",
            "proof",
            str(with_equivalence),
        ],
        capture_output=True,
        text=True,
        check=False,
        cwd=tmp_path,
    )
    assert result.returncode == index_exit_code, result.stderr
    assert "</reports/api receipt.json>" in result.stdout
    assert ("<--equivalence>" in result.stdout) is with_equivalence


def test_scanner_binds_sbom_and_cve_report_to_exact_local_image_id() -> None:
    source = (ROOT / "scripts" / "scan-production-images.sh").read_text()

    assert "configure_docker_platform_archive_support" in source
    assert "USE_DOCKER_PLATFORM_ARCHIVE_FLAGS=0" in source
    assert "Docker server API ${server_api} uses the single-platform archive fallback" in source
    assert "requires docker image inspect --platform support with Docker server API" in source
    assert "requires docker image save --platform support with Docker server API" in source
    assert ('image_id="$(docker_image_inspect "${reference}" --format \'{{.Id}}\')"') in source
    assert 'docker_image_inspect "${reference}" >"${inspect_path}"' in source
    assert '"docker-archive:/input/${key}.image.tar"' in source
    assert "docker image save" in source
    assert '"syft-json=/output/${key}.syft.json"' in source
    assert 'archive_path="${OUTPUT_DIR}/${key}.image.tar"' in source
    assert 'rm -f "${archive_path}"' not in source
    assert "/var/run/docker.sock:/var/run/docker.sock" not in source
    assert '"sbom:/output/${key}.sbom.cdx.json"' in source
    assert "GRYPE_DB_VALIDATE_BY_HASH_ON_START=true" in source
    assert "GRYPE_DB_AUTO_UPDATE=false" in source
    assert '"${GRYPE_IMAGE}" db update' in source
    assert "DOCKER_HOST is forbidden" in source
    assert 'docker pull --platform "${RELEASE_PLATFORM}"' in source
    assert '--expected-platform "${RELEASE_PLATFORM}"' in source
    assert '--docker-platform-inspect "${DOCKER_PLATFORM_INSPECT_MODE}"' in source
    assert 'docker image tag "${reference}" "${archive_reference}"' in source
    assert 'docker_image_save --output "${archive_path}" "${archive_reference}"' in source
    assert 'docker image inspect --platform "${RELEASE_PLATFORM}" "$@"' in source
    assert 'docker image save --platform "${RELEASE_PLATFORM}" "$@"' in source
    assert 'docker image inspect "$@"' in source
    assert 'docker image save "$@"' in source
    assert source.count('--user "$(id -u):$(id -g)"') >= 2
    assert 'GRYPE_TMP="${GRYPE_CACHE}/tmp"' in source
    assert 'mkdir -p "${GRYPE_TMP}"' in source
    assert source.count("-e TMPDIR=/.cache/grype/tmp") >= 2
    assert 'production-image-supply.py" normalize-archive' in source
    assert "npcink-ai-cloud-scan-${CUSTOM_KEYS[${custom_index}]}" in source
    assert "APPLICATIONS_ONLY=0" in source
    assert 'if image["kind"] == "compose_external"' in source
    assert 'RELEASE_SCOPE="1"' not in source
    assert "RELEASE_SCOPE=1" in source
    assert "--only-fixed" not in source
    assert "--ignore" not in source
    assert "scan output must stay outside the Git worktree" in source
    assert "--reuse-dir" in source
    assert 'production-image-supply.py" reuse' in source
    assert "[reuse-refresh] cached Grype database differs" in source
    assert "refreshing vulnerability evaluation for reused images only" in source
    assert "refresh_target_evaluation" in source
    assert 'clear_target_evaluation_artifacts "${key}"' in source
    assert 'evaluate_target "${index}"' in source
    refresh_function = source.split("refresh_target_evaluation() {", 1)[1].split("\n}", 1)[0]
    assert "prepare_target_materials" not in refresh_function
    assert "docker_image_save" not in refresh_function
    assert "${SYFT_IMAGE}" not in refresh_function
    assert (
        'echo "[scan-summary] reused=${#REUSED_INDICES[@]} '
        "refreshed=${#REFRESHED_INDICES[@]} scanned=${#SCANNED_INDICES[@]} "
        'total=${#TARGET_KEYS[@]}"'
    ) in source


def test_formal_bundle_inspects_the_requested_platform_in_multi_platform_stores() -> None:
    source = (ROOT / "deploy" / "bundle-images.sh").read_text()

    assert "configure_docker_platform_archive_support" in source
    assert "USE_DOCKER_PLATFORM_ARCHIVE_FLAGS=0" in source
    assert "Docker server API ${server_api} uses the single-platform archive fallback" in source
    assert "requires docker image inspect --platform support with Docker server API" in source
    assert "requires docker image save --platform support with Docker server API" in source
    assert 'docker image inspect --platform "${MANIFEST_IMAGE_PLATFORM}" "$@"' in source
    assert 'docker image inspect "$@"' in source
    assert "docker_image_inspect --format '{{.Id}}' \"$1\"" in source
    assert ("docker_image_inspect --format '{{.Os}}/{{.Architecture}}' \"$1\"") in source


def test_authoritative_findings_are_reincluded_when_binding_receipt_to_report() -> None:
    supply = _supply_module()
    finding = {
        "vulnerability_id": "CVE-2026-1234",
        "package": "python",
        "package_version": "3.14.1",
        "severity": "high",
        "fix_state": "not-fixed",
    }
    authoritative = [dict(finding, adjudication="authoritatively_not_affected")]

    assert supply._receipt_report_blockers([], [], authoritative) == [finding]


def test_evaluator_rejects_allowlist_authoritative_overlap(tmp_path: Path) -> None:
    supply = _supply_module()
    lock = _lock()
    policy = lock["scan_policy"]
    allowlist_path = tmp_path / "allowlist.json"
    authoritative_path = ROOT / policy["authoritative_not_affected_file"]
    authoritative = json.loads(authoritative_path.read_text())
    entry = authoritative["entries"][0]
    _write_json(
        allowlist_path,
        {
            "schema_version": "npcink.production-image-cve-allowlist.v1",
            "entries": [
                {
                    "image": entry["image"],
                    "vulnerability_id": entry["vulnerability_id"],
                        "package": entry["package"],
                        "package_version": entry["package_version"],
                        "owner": "release-security",
                        "reason": "fixture overlap is intentionally covered",
                        "expires_on": (supply._utc_now().date() + timedelta(days=1)).isoformat(),
                }
            ],
        },
    )
    args = _evaluate_args(
        tmp_path, allowlist=json.loads(allowlist_path.read_text()), severity="medium"
    )
    args.allowlist = str(allowlist_path)
    with pytest.raises(supply.SupplyError, match="overlap"):
        supply.evaluate_scan(args)
