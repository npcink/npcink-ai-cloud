from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _write(path: Path, content: str, *, executable: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    if executable:
        path.chmod(0o755)


def _copy_fixture(tmp_path: Path, *relative_paths: str) -> Path:
    fixture = tmp_path / "fixture"
    for relative_path in relative_paths:
        target = fixture / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / relative_path, target)
    return fixture


def _install_fake_curl(fake_bin: Path) -> None:
    _write(
        fake_bin / "curl",
        r'''#!/usr/bin/env python3
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
from urllib.parse import urlparse

args = sys.argv[1:]
log_path = Path(os.environ["CURL_ARGV_LOG"])
with log_path.open("a", encoding="utf-8") as handle:
    handle.write("curl\t" + "\t".join(args) + "\n")

for key in os.environ.get("FORBIDDEN_CURL_ENV_KEYS", "").split(","):
    if key and os.environ.get(key):
        raise SystemExit(97)

output_path = None
headers_path = None
request_header_path = None
request_body_path = None
write_status = False
url = ""
index = 0
while index < len(args):
    value = args[index]
    if value in {"-o", "-D", "-w", "--header", "--data-binary"} and index + 1 < len(args):
        selected = args[index + 1]
        if value == "-o":
            output_path = selected
        elif value == "-D":
            headers_path = selected
        elif value == "-w":
            write_status = True
        elif value == "--header" and selected.startswith("@"):
            request_header_path = selected[1:]
        elif value == "--data-binary" and selected.startswith("@"):
            request_body_path = selected[1:]
        index += 2
        continue
    if value.startswith(("http://", "https://")):
        url = value
    index += 1

request_header_capture = os.environ.get("CURL_REQUEST_HEADER_CAPTURE", "")
if request_header_path and request_header_capture:
    Path(request_header_capture).write_text(
        Path(request_header_path).read_text(encoding="utf-8"),
        encoding="utf-8",
    )

if not output_path and not write_status:
    raise SystemExit(0)

request_headers = ""
if request_header_path:
    request_headers = Path(request_header_path).read_text(encoding="utf-8")
request_body = ""
if request_body_path:
    request_body = Path(request_body_path).read_text(encoding="utf-8")

origin_headers = {}
for line in request_headers.splitlines():
    key, _, value = line.partition(":")
    if key.lower() in {"host", "x-forwarded-host", "x-forwarded-proto"}:
        origin_headers[key.lower()] = value.strip()
origin_log = os.environ.get("SMOKE_ORIGIN_LOG")
if origin_log:
    with open(origin_log, "a") as handle:
        handle.write(json.dumps({"url": url, "headers": origin_headers}) + "\n")

path = urlparse(url).path
status = "200"
body: object = {"status": "ok", "data": {}}
response_headers = ["HTTP/1.1 200 OK"]

if path in {"/docs", "/redoc"}:
    status = "404"
    body = {"status": "error"}
elif path == "/health/ready":
    if "X-Npcink-Internal-Token:" not in request_headers:
        status = "401"
        body = {"status": "error"}
    else:
        body = {"status": "ok", "data": {}}
elif path == "/internal/catalog/refresh":
    status = "401"
    body = {"status": "error"}
elif path == "/health/operational-ready":
    body = {"status": "ok", "data": {"required_workers": ["runtime_queue"]}}
elif path == "/internal/service/observability/summary":
    observability_failure_mode = os.environ.get("OBSERVABILITY_FAILURE_MODE", "")
    if observability_failure_mode == "transport_timeout":
        raise SystemExit(28)
    sequence = [
        int(value)
        for value in os.environ.get("OBSERVABILITY_CADENCE_SEQUENCE", "0").split(",")
    ]
    state_value = 0
    state_location = os.environ.get("OBSERVABILITY_CADENCE_STATE_PATH", "")
    if state_location:
        observability_state = Path(state_location)
        if observability_state.exists():
            state_value = int(observability_state.read_text(encoding="utf-8") or "0")
        observability_state.write_text(str(state_value + 1), encoding="utf-8")
    non_fresh_total = sequence[min(state_value, len(sequence) - 1)]
    is_fresh = non_fresh_total == 0
    diagnostic_secret = os.environ.get("OBSERVABILITY_DIAGNOSTIC_SECRET", "")
    malicious_diagnostics = (
        os.environ.get("OBSERVABILITY_MALICIOUS_DIAGNOSTICS", "") == "1"
    )
    diagnostic_item = {
        "task_id": (
            diagnostic_secret
            if malicious_diagnostics
            else "payment_order_expiration"
        ),
        "freshness": (
            diagnostic_secret
            if malicious_diagnostics
            else ("fresh" if is_fresh else "attention")
        ),
        "age_seconds": (
            diagnostic_secret
            if malicious_diagnostics
            else (0 if is_fresh else 61)
        ),
        "interval_seconds": True if malicious_diagnostics else 60,
        "last_outcome": (
            diagnostic_secret if malicious_diagnostics else "succeeded"
        ),
        "last_error_message": diagnostic_secret,
        "payload": {"private": diagnostic_secret},
    }
    body = {
        "status": "ok",
        "data": {
            "workers": {"totals": {"missing_total": 0 if is_fresh else 9}},
            "cadence": {
                "totals": {
                    "tasks_total": 1,
                    "non_fresh_total": non_fresh_total,
                },
                "items": [diagnostic_item] * (11 if malicious_diagnostics else 1),
            },
            "providers": {"freshness": "fresh" if is_fresh else "stale"},
            "runtime": {
                "summary": {
                    "callback": {
                        "pressure_state": "healthy" if is_fresh else "critical"
                    }
                }
            },
            "tracing": {
                "otlp_configured": is_fresh,
                "otlp_endpoint": "https://otel.example.test",
                "trace_query_configured": is_fresh,
                "trace_query_url": "https://trace.example.test",
            },
        },
    }
    if observability_failure_mode == "http_non_200":
        status = "503"
    elif observability_failure_mode == "malformed_json":
        body = "{"
    elif observability_failure_mode == "missing_field":
        del body["data"]["cadence"]["totals"]["non_fresh_total"]
    elif observability_failure_mode == "wrong_type":
        body["data"]["cadence"]["totals"]["non_fresh_total"] = {
            "unexpected": True
        }
elif path == "/v1/catalog/models":
    body = {"status": "ok", "data": {"items": [{"id": "model"}]}}
elif path == "/v1/runtime/execute":
    body = {
        "status": "ok",
        "data": {
            "status": "succeeded",
            "run_id": "run_1",
            "provider_id": "provider",
            "model_id": "model",
            "instance_id": "instance",
        },
    }
elif path == "/v1/runs/run_1/result":
    body = {"status": "ok", "data": {"result": {"output_text": "ok"}}}
elif path == "/v1/runs/run_1":
    body = {"status": "ok", "data": {"run_id": "run_1"}}
elif path.startswith("/v1/stats/profiles/"):
    body = {"status": "ok", "data": {"profile_id": path.rsplit("/", 1)[-1]}}
elif path == "/v1/usage/summary":
    body = {
        "status": "ok",
        "data": {"windows": {"rolling_24h": {"provider_calls_total": 1}}},
    }
elif path == "/admin/service-settings":
    status = "303"
    response_headers.append("Location: /admin/login")
elif path == "/open/payments/alipay/return":
    status = "303"
    response_headers.append("Location: /portal/account?payment_return=alipay#payment-orders")
elif path == "/open/payments/alipay/notify":
    status = "400"
elif path == "/portal/v1/auth/code/request":
    body = {"status": "ok", "data": {"delivery": "email"}}
elif path == "/portal/v1/auth/code/verify":
    body = {"status": "ok", "data": {"email": "member@example.test"}}
elif path == "/portal/v1/session":
    body = {
        "status": "ok",
        "data": {
            "email": "member@example.test",
            "selected_context": {"site": {"site_id": "site_runtime"}},
        },
    }
elif path == "/admin/auth/login":
    state_path = Path(os.environ["CURL_STATE_PATH"])
    count = int(state_path.read_text(encoding="utf-8") or "0") if state_path.exists() else 0
    state_path.write_text(str(count + 1), encoding="utf-8")
    if count == 0:
        status = "401"
        body = {"status": "error"}
    else:
        response_headers.append("Set-Cookie: npcink_admin_session_token=session")
        body = {"status": "ok", "data": {}}
elif path == "/admin/session":
    body = {"status": "ok", "data": {"principal_id": "admin_1"}}
elif path.endswith("/summary") and "/portal/v1/sites/" in path:
    body = {"status": "ok", "data": {"site_id": "site_runtime"}}
elif path.endswith("/usage-summary"):
    body = {"status": "ok", "data": {"windows": {"today": {"runs_total": 1}}}}
elif path.endswith("/entitlements"):
    body = {"status": "ok", "data": {"site": {"site_id": "site_runtime"}}}
elif path.endswith("/billing-snapshots/reconciliation"):
    body = {"status": "ok", "data": {"snapshot": {"totals": {"runs": 1}}}}
elif path.endswith("/api-keys"):
    status = "404"
    body = {"detail": "Not Found"}

# Model the production perimeter: an internal token never overrides the edge ACL.
internal_path = path.startswith("/internal/") or path in {
    "/health/ready", "/health/operational-ready",
}
if os.environ.get("FAKE_EDGE_DENY") == "1" and internal_path:
    if urlparse(url).hostname != "127.0.0.1":
        status = "403"
        body = "<html>Forbidden</html>"
    elif os.environ.get("FAKE_PRIVATE_DOWN") == "1":
        status = "503"
        body = {"status": "error"}

if (os.environ.get("FAKE_REQUIRE_CANONICAL_ORIGIN") == "1" and internal_path
        and urlparse(url).hostname == "127.0.0.1"):
    public = urlparse(os.environ.get("FAKE_PUBLIC_ORIGIN", "https://cloud.example.test"))
    expected_headers = {"host": public.netloc, "x-forwarded-host": public.netloc,
                        "x-forwarded-proto": public.scheme}
    if origin_headers != expected_headers:
        status = "400"
        body = {"status": "error", "error_code": "request.forwarded_origin_invalid"}
if (path == "/internal/service/observability/summary"
        and os.environ.get("FAKE_TRACE_UNCONFIGURED") == "1" and status == "200"):
    body["data"]["tracing"] = {"otlp_configured": False, "otlp_endpoint": "",
                               "trace_query_configured": False, "trace_query_url": ""}

# Lightweight fixtures reject every write and verify the actual HMAC rather
# than accepting any request that happens to contain a signature header.
if os.environ.get("FAKE_LIGHTWEIGHT") == "1":
    import hashlib
    import hmac
    method = args[args.index("-X") + 1] if "-X" in args else "GET"
    if method != "GET":
        raise SystemExit(98)
    headers = dict((key.lower(), value.strip()) for key, _, value in
                   (line.partition(":") for line in request_headers.splitlines()))
    if path == "/v1/catalog/models":
        canonical = "\n".join([
            method, path, headers.get("x-npcink-site-id", ""),
            headers.get("x-npcink-key-id", ""), headers.get("x-npcink-timestamp", ""),
            headers.get("x-npcink-nonce", ""), headers.get("idempotency-key", ""),
            headers.get("traceparent", ""), hashlib.sha256(b"").hexdigest(),
        ])
        expected = "sha256=" + hmac.new(
            b"fake-hmac", canonical.encode(), hashlib.sha256).hexdigest()
        if (not hmac.compare_digest(headers.get("x-npcink-signature", ""), expected)
                or headers.get("x-npcink-site-id") != "site_runtime"
                or headers.get("x-npcink-key-id") != "key_runtime"):
            status, body = "401", {"status": "error"}
    # Simulate case-insensitive HTTP/2 headers on the real public endpoint.
    response_headers = [line.replace("Location:", "location:") for line in response_headers]
    if path == "/admin/service-settings":
        status = "307"
        response_headers = ["", "location: https://cloud.example.test/admin/login?redirect=%2Fadmin%2Fservice-settings"]
    failure = os.environ.get("LIGHTWEIGHT_FAILURE", "")
    if (failure == "public_ready_open" and path == "/health/ready"
            and urlparse(url).hostname != "127.0.0.1"):
        status = "200"
    elif (failure == "private_auth_open" and path == "/health/ready"
            and urlparse(url).hostname == "127.0.0.1"):
        status = "200"
    elif failure == "worker_down" and path == "/health/operational-ready":
        status = "503"
    elif failure == "workers_empty" and path == "/health/operational-ready":
        body["data"]["required_workers"] = []
    elif failure == "page_down" and path == "/portal/login":
        status = "502"
    elif failure == "admin_open" and path == "/admin/service-settings":
        status = "200"
    elif failure == "admin_wrong_redirect" and path == "/admin/service-settings":
        response_headers = ["", "location: https://other.example.test/admin/login"]
    elif failure == "unsigned_catalog_open" and path == "/v1/catalog/models":
        status = "200"
    elif failure == "catalog_empty" and path == "/v1/catalog/models" and status == "200":
        body["data"]["items"] = []
    elif failure == "transport_timeout" and path == "/health/live":
        raise SystemExit(28)

response_headers[0] = f"HTTP/1.1 {status} Fixture"
if output_path:
    serialized = body if isinstance(body, str) else json.dumps(body, separators=(",", ":"))
    Path(output_path).write_text(serialized, encoding="utf-8")
if headers_path:
    Path(headers_path).write_text("\r\n".join(response_headers) + "\r\n\r\n", encoding="utf-8")
if write_status:
    sys.stdout.write(status)
''',
        executable=True,
    )


def test_production_workflows_serialize_host_mutation_and_confirm_prune() -> None:
    deploy = (ROOT / ".github/workflows/deploy-production.yml").read_text(encoding="utf-8")
    maintenance = (ROOT / ".github/workflows/production-maintenance.yml").read_text(
        encoding="utf-8"
    )

    assert "group: production-host-mutation" in deploy
    assert "group: production-host-mutation" in maintenance
    assert "group: production-deploy" not in deploy
    deploy_script = (ROOT / "deploy/deploy-to-ssh-host.sh").read_text(encoding="utf-8")
    assert "ControlMaster=auto" in deploy_script
    assert "ControlPersist=60" in deploy_script
    assert "npcink-cloud-ssh.XXXXXX" in deploy_script
    assert "cleanup_ssh_control" in deploy_script
    assert "group: production-maintenance" not in maintenance
    assert 'certificate-readiness' in maintenance
    assert 'certificate-readiness-refresh' in maintenance
    assert "Refresh production certificate readiness evidence." in maintenance
    assert '"${readiness_script}" generate' in maintenance
    assert '--certificate-path /etc/letsencrypt/live/cloud.npc.ink/fullchain.pem' in maintenance
    assert (
        '--evidence-path /var/lib/npcink-ai-cloud/edge/certificate-renewal-readiness.json'
        in maintenance
    )
    assert (
        'current release changed while acquiring the certificate readiness refresh lock'
        in maintenance
    )
    assert 'readiness is not passed for cloud.npc.ink' in maintenance
    assert 'current_link="${remote_dir}/current"' in maintenance
    assert 'if [ -L "${current_link}" ]; then' in maintenance
    assert (
        'current_release="$(readlink -f -- "${current_link}" 2>/dev/null || true)"'
    ) in maintenance
    assert 'current release symlink is broken' in maintenance
    assert 'elif [ -e "${current_link}" ]; then' in maintenance
    assert (
        '[certificate-preflight:info] no current release; validating host readiness '
        'for first install'
    ) in maintenance
    assert 'current_release="$(readlink -f -- "${remote_dir}/current")"' not in maintenance
    assert 'Preflight certificate readiness receipt' in deploy
    assert 'current_link="${remote_dir}/current"' in deploy
    assert 'if [ -L "${current_link}" ]; then' in deploy
    assert 'current_release="$(readlink -f -- "${current_link}" 2>/dev/null || true)"' in deploy
    assert 'elif [ -e "${current_link}" ]; then' in deploy
    assert (
        '[certificate-preflight:info] no current release; validating host readiness '
        'for first install'
    ) in deploy
    assert 'current_release="$(readlink -f -- "${remote_dir}/current")"' not in deploy
    assert 'current release symlink is broken or not a directory' in deploy
    assert 'current release must be a direct managed release child' in deploy
    assert 'current release must be a direct managed release child' in maintenance
    assert deploy.count('if type(generated) is not int:') == 1
    assert maintenance.count('if type(generated) is not int:') == 1
    assert "permissions:\n      contents: read" in maintenance
    assert "safe_prune_confirmation:" in maintenance
    assert "Prune production images and old releases." in maintenance
    assert 'MAINTENANCE_ACTION}" = "safe-prune"' in maintenance
    assert '[[ ! "${PROD_REMOTE_DIR}" =~ ^/[A-Za-z0-9._/-]+$ ]]' in maintenance
    assert "remote_shell_arg() {" in maintenance
    assert "printf '%q' \"$1\"" in maintenance
    assert '"${ssh_target}" "${remote_command}"' in maintenance
    assert '"${ssh_target}" bash -s --' not in maintenance
    assert 'mkdir -m 0700 -- "${remote_dir}/.deploy-lock"' in maintenance
    assert 'rmdir -- "${remote_dir}/.deploy-lock"' in maintenance
    assert "Production deploy or another mutating operation holds the lock." in maintenance
    assert 'exec 9<>"${install_lock_file}"' not in maintenance
    assert 'stat -c \'%u:%g:%a\'' in maintenance
    assert '"0:0:700"' in maintenance
    assert "npcink_ai_cloud_start_install_lock_broker" in maintenance
    assert 'release_tool_python="/usr/bin/python3.11"' in maintenance
    assert "validate-installation-complete.py" in maintenance
    assert '"${remote_dir}/.installation-complete"' in maintenance
    assert '"${remote_dir}/.first-install-pending.json"' in maintenance
    assert "explicit first-install finalize acceptance" in maintenance
    assert maintenance.index("validate_completed_installation") < maintenance.index(
        "docker image prune -af"
    )


def test_secret_bearing_cli_and_http_argv_patterns_are_retired() -> None:
    deploy = (ROOT / "deploy/deploy-to-ssh-host.sh").read_text(encoding="utf-8")
    release = (ROOT / "deploy/release-smoke.sh").read_text(encoding="utf-8")
    remote = (ROOT / "deploy/remote-smoke.sh").read_text(encoding="utf-8")
    seed = (ROOT / "deploy/remote-seed-runtime.sh").read_text(encoding="utf-8")
    portal = (ROOT / "deploy/remote-portal-smoke.sh").read_text(encoding="utf-8")
    bootstrap = (ROOT / "deploy/remote-bootstrap-portal-site.sh").read_text(
        encoding="utf-8"
    )
    bootstrap_ssh = (ROOT / "deploy/bootstrap-portal-site-to-ssh-host.sh").read_text(
        encoding="utf-8"
    )
    operational = (ROOT / "deploy/remote-operational-ready.sh").read_text(
        encoding="utf-8"
    )
    readme = (ROOT / "README.md").read_text(encoding="utf-8")

    assert '"${SECRET}"' not in "\n".join(
        line for line in deploy.splitlines() if "REMOTE_SEQUENCE_VALUES" in line
    )
    assert '--secret "${SECRET}"' not in deploy
    assert '--secret "${RUNTIME_SECRET}"' not in release
    assert '-hmac "${SECRET}"' not in remote
    assert '--secret "${SECRET}"' not in seed
    assert '--secret "${SECRET}"' not in bootstrap
    assert 'SECRET="${NPCINK_CLOUD_SECRET:-}"' in remote
    assert "npcink-cloud-test-secret" not in remote
    assert "NPCINK_CLOUD_SECRET is required for signed runtime smoke" in remote
    assert "--secret npcink-cloud-test-secret" not in readme
    assert "IFS= read -r -s NPCINK_CLOUD_SECRET" in readme
    assert "NPCINK_CLOUD_SECRET is required with --issue-key" in bootstrap
    assert "Remote portal bootstrap does not support --issue-key" in bootstrap_ssh
    assert "--secret is forbidden" in bootstrap_ssh
    assert bootstrap_ssh.index("--secret)") < bootstrap_ssh.index('REMOTE_CMD="')
    assert bootstrap_ssh.index("--issue-key)") < bootstrap_ssh.index('REMOTE_CMD="')
    for script in (release, remote, portal):
        assert '--data "${body}"' not in script
        assert '--data-binary "@${request_body}"' in script
        assert '--header "@${request_headers}"' in script
    assert '-H "X-Npcink-Internal-Token:' not in operational
    assert '--header "@${REQUEST_HEADERS}"' in operational
    assert "deploy-input.json" in deploy
    assert "mode-0600" in deploy


def test_full_deploy_keeps_secret_out_of_local_and_remote_argv(tmp_path: Path) -> None:
    fixture = _copy_fixture(
        tmp_path,
        "deploy/deploy-to-ssh-host.sh",
        "deploy/common.sh",
    )
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    temp_root = tmp_path / "tmp"
    temp_root.mkdir()
    bundle = fixture / "dist/deploy-bundle.tgz"
    bundle.parent.mkdir()
    bundle.write_bytes(b"fixture\n")
    bundle.with_suffix(bundle.suffix + ".sha256").write_text(
        f"{'a' * 64}  deploy-bundle.tgz\n", encoding="utf-8"
    )
    _write(
        fixture / "deploy/verify-release-bundle.sh",
        "#!/usr/bin/env bash\nset -euo pipefail\nexit 0\n",
        executable=True,
    )
    _write(
        fixture / "scripts/verify-release-bundle-manifest.py",
        """from __future__ import annotations
import sys
if sys.argv[1:2] == ["archive-platform"]:
    print("linux/amd64")
    raise SystemExit(0)
raise SystemExit(64)
""",
    )
    _write(
        fake_bin / "ssh",
        r'''#!/bin/bash
set -euo pipefail
if [ -n "${NPCINK_CLOUD_SECRET:-}" ]; then
    exit 97
fi
if [ -n "${SECRET:-}" ]; then
    exit 98
fi
{
    printf 'ssh'
    for arg in "$@"; do printf '\t%s' "${arg}"; done
    printf '\n'
} >>"${SSH_ARGV_LOG}"
command_line="$*"
if [[ "${command_line}" == *"id -u"* ]]; then printf '0\n'; exit 0; fi
if [[ "${command_line}" == *"version_info"* ]]; then printf '3.11.9\n'; exit 0; fi
if [[ "${command_line}" == *"uname -m"* ]]; then printf 'x86_64\n'; exit 0; fi
if [[ "${command_line}" == *"bash -s --"* ]]; then cat >/dev/null; fi
exit 0
''',
        executable=True,
    )
    _write(
        fake_bin / "scp",
        r'''#!/usr/bin/env bash
set -euo pipefail
if [ -n "${NPCINK_CLOUD_SECRET:-}" ]; then
    exit 97
fi
if [ -n "${SECRET:-}" ]; then
    exit 98
fi
{
    printf 'scp'
    for arg in "$@"; do printf '\t%s' "${arg}"; done
    printf '\n'
} >>"${SCP_ARGV_LOG}"
''',
        executable=True,
    )

    secret = "deploy-runtime-secret-sentinel"
    environment = os.environ.copy()
    environment.update(
        {
            "PATH": f"{fake_bin}{os.pathsep}{environment['PATH']}",
            "TMPDIR": str(temp_root),
            "SSH_ARGV_LOG": str(log_dir / "ssh.log"),
            "SCP_ARGV_LOG": str(log_dir / "scp.log"),
            "NPCINK_CLOUD_SECRET": secret,
            "SECRET": "ambient-exported-secret-sentinel",
        }
    )
    completed = subprocess.run(
        [
            "/bin/bash",
            str(fixture / "deploy/deploy-to-ssh-host.sh"),
            "--skip-bundle-build",
            "--skip-seed",
            "--skip-smoke",
            "--ssh-host",
            "fixture.invalid",
            "--remote-dir",
            "/srv/npcink-cloud",
            "--bundle-path",
            str(bundle),
        ],
        cwd=fixture,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )

    evidence = "\n".join(
        (
            completed.stdout,
            completed.stderr,
            (log_dir / "ssh.log").read_text(encoding="utf-8"),
            (log_dir / "scp.log").read_text(encoding="utf-8"),
        )
    )
    assert completed.returncode == 0, evidence
    assert secret not in evidence
    assert "bash\t-s\t--\tdeploy" in evidence
    assert "deploy-input.json" in evidence
    assert list(temp_root.iterdir()) == []


def test_release_and_remote_smoke_keep_http_credentials_out_of_argv(
    tmp_path: Path,
) -> None:
    fixture = _copy_fixture(
        tmp_path,
        "deploy/common.sh",
        "deploy/release-smoke.sh",
        "deploy/remote-smoke.sh",
    )
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _install_fake_curl(fake_bin)
    _write(
        fake_bin / "bash",
        r'''#!/bin/bash
set -euo pipefail
{
    printf 'bash'
    for arg in "$@"; do printf '\t%s' "${arg}"; done
    printf '\n'
} >>"${BASH_ARGV_LOG}"
if [[ "${1:-}" == */deploy/remote-smoke.sh ]]; then
    exit 0
fi
exec /bin/bash "$@"
''',
        executable=True,
    )
    curl_log = tmp_path / "curl.log"
    bash_log = tmp_path / "bash.log"
    state_path = tmp_path / "curl-state"
    temp_root = tmp_path / "request-tmp"
    temp_root.mkdir()
    credentials = tmp_path / "release-credentials.json"
    sentinels = {
        "NPCINK_CLOUD_INTERNAL_AUTH_TOKEN": "internal-token-sentinel",
        "NPCINK_CLOUD_ADMIN_KEY": "admin-key-sentinel",
        "NPCINK_CLOUD_RELEASE_MEMBER_EMAIL": "member@example.test",
        "NPCINK_CLOUD_PORTAL_LOGIN_CODE": "login-code-sentinel",
        "NPCINK_CLOUD_RELEASE_SITE_ID": "site_runtime",
        "NPCINK_CLOUD_RELEASE_KEY_ID": "key_runtime",
        "NPCINK_CLOUD_RELEASE_KEY_SECRET": "runtime-secret-sentinel",
    }
    credentials.write_text(json.dumps(sentinels), encoding="utf-8")
    credentials.chmod(0o600)
    environment = os.environ.copy()
    environment.update(
        {
            "PATH": f"{fake_bin}{os.pathsep}{environment['PATH']}",
            "TMPDIR": str(temp_root),
            "CURL_ARGV_LOG": str(curl_log),
            "BASH_ARGV_LOG": str(bash_log),
            "CURL_STATE_PATH": str(state_path),
            "FORBIDDEN_CURL_ENV_KEYS": ",".join(
                (
                    "NPCINK_CLOUD_INTERNAL_AUTH_TOKEN",
                    "NPCINK_CLOUD_ADMIN_KEY",
                    "NPCINK_CLOUD_PORTAL_LOGIN_CODE",
                    "NPCINK_CLOUD_RELEASE_KEY_SECRET",
                    "NPCINK_CLOUD_SECRET",
                )
            ),
        }
    )
    completed = subprocess.run(
        [
            "/bin/bash",
            str(fixture / "deploy/release-smoke.sh"),
            "--base-url",
            "http://cloud.example.test",
            "--credentials-file",
            str(credentials),
        ],
        cwd=fixture,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )
    evidence = "\n".join(
        (
            completed.stdout,
            completed.stderr,
            curl_log.read_text(encoding="utf-8"),
            bash_log.read_text(encoding="utf-8") if bash_log.exists() else "",
        )
    )
    assert completed.returncode == 0, evidence
    for key, value in sentinels.items():
        if key.endswith(("TOKEN", "LOGIN_CODE", "KEY_SECRET")):
            assert value not in evidence
    curl_argv = curl_log.read_text(encoding="utf-8")
    assert "--header\t@" in curl_argv
    assert "--data-binary\t@" in curl_argv
    assert "X-Npcink-Internal-Token:" not in curl_argv
    assert list(temp_root.iterdir()) == []

    curl_log.unlink()
    state_path.unlink(missing_ok=True)

    missing_remote_secret_environment = environment.copy()
    missing_remote_secret_environment.update(
        {
            "NPCINK_CLOUD_INTERNAL_AUTH_TOKEN": "remote-internal-token-sentinel",
            "NPCINK_CLOUD_SKIP_FRONTEND_IMAGE": "1",
        }
    )
    missing_remote_secret_environment.pop("NPCINK_CLOUD_SECRET", None)
    missing_remote_secret = subprocess.run(
        [
            "/bin/bash",
            str(fixture / "deploy/remote-smoke.sh"),
            "--base-url",
            "http://cloud.example.test",
        ],
        cwd=fixture,
        env=missing_remote_secret_environment,
        text=True,
        capture_output=True,
        check=False,
    )
    assert missing_remote_secret.returncode == 1
    assert "NPCINK_CLOUD_SECRET is required for signed runtime smoke" in (
        missing_remote_secret.stderr
    )
    assert not curl_log.exists()

    remote_environment = environment.copy()
    remote_environment.update(
        {
            "NPCINK_CLOUD_INTERNAL_AUTH_TOKEN": "remote-internal-token-sentinel",
            "NPCINK_CLOUD_SECRET": "remote-runtime-secret-sentinel",
            "NPCINK_CLOUD_SKIP_FRONTEND_IMAGE": "1",
            "FORBIDDEN_CURL_ENV_KEYS": "NPCINK_CLOUD_INTERNAL_AUTH_TOKEN,NPCINK_CLOUD_SECRET",
        }
    )
    remote = subprocess.run(
        [
            "/bin/bash",
            str(fixture / "deploy/remote-smoke.sh"),
            "--base-url",
            "http://cloud.example.test",
            "--site-id",
            "site_runtime",
            "--key-id",
            "key_runtime",
            "--skip-terms-checks",
        ],
        cwd=fixture,
        env=remote_environment,
        text=True,
        capture_output=True,
        check=False,
    )
    remote_evidence = "\n".join(
        (remote.stdout, remote.stderr, curl_log.read_text(encoding="utf-8"))
    )
    assert remote.returncode == 0, remote_evidence
    assert "remote-internal-token-sentinel" not in remote_evidence
    assert "remote-runtime-secret-sentinel" not in remote_evidence
    assert "X-Npcink-Signature:" not in curl_log.read_text(encoding="utf-8")
    assert list(temp_root.iterdir()) == []


def test_remote_smoke_waits_for_final_fresh_observability_response(
    tmp_path: Path,
) -> None:
    fixture = _copy_fixture(
        tmp_path,
        "deploy/common.sh",
        "deploy/remote-smoke.sh",
    )
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _install_fake_curl(fake_bin)
    curl_log = tmp_path / "curl.log"
    observability_state = tmp_path / "observability-state"
    temp_root = tmp_path / "request-tmp"
    temp_root.mkdir()
    diagnostic_secret = "observability-private-payload-sentinel"
    environment = os.environ.copy()
    environment.update(
        {
            "PATH": f"{fake_bin}{os.pathsep}{environment['PATH']}",
            "TMPDIR": str(temp_root),
            "CURL_ARGV_LOG": str(curl_log),
            "CURL_STATE_PATH": str(tmp_path / "curl-state"),
            "OBSERVABILITY_CADENCE_SEQUENCE": "1,0",
            "OBSERVABILITY_CADENCE_STATE_PATH": str(observability_state),
            "OBSERVABILITY_DIAGNOSTIC_SECRET": diagnostic_secret,
            "NPCINK_CLOUD_ENVIRONMENT": "test",
            "NPCINK_CLOUD_INTERNAL_AUTH_TOKEN": "remote-internal-token-sentinel",
            "NPCINK_CLOUD_SECRET": "remote-runtime-secret-sentinel",
            "NPCINK_CLOUD_SKIP_FRONTEND_IMAGE": "1",
            "NPCINK_CLOUD_OBSERVABILITY_CADENCE_WAIT_ATTEMPTS": "2",
            "NPCINK_CLOUD_OBSERVABILITY_CADENCE_WAIT_DELAY_SECONDS": "0",
            "FORBIDDEN_CURL_ENV_KEYS": (
                "NPCINK_CLOUD_INTERNAL_AUTH_TOKEN,NPCINK_CLOUD_SECRET"
            ),
        }
    )

    completed = subprocess.run(
        [
            "/bin/bash",
            str(fixture / "deploy/remote-smoke.sh"),
            "--base-url",
            "http://cloud.example.test",
            "--site-id",
            "site_runtime",
            "--key-id",
            "key_runtime",
            "--skip-terms-checks",
        ],
        cwd=fixture,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )

    curl_argv = curl_log.read_text(encoding="utf-8")
    evidence = "\n".join((completed.stdout, completed.stderr, curl_argv))
    assert completed.returncode == 0, evidence
    assert observability_state.read_text(encoding="utf-8") == "2"
    assert curl_argv.count("/internal/service/observability/summary") == 2
    observability_requests = [
        line
        for line in curl_argv.splitlines()
        if "/internal/service/observability/summary" in line
    ]
    assert all("\t--connect-timeout\t3" in line for line in observability_requests)
    assert all("\t--max-time\t10" in line for line in observability_requests)
    for unbounded_request_path in ("/v1/catalog/models", "/v1/runtime/execute"):
        matching_requests = [
            line
            for line in curl_argv.splitlines()
            if unbounded_request_path in line
        ]
        assert matching_requests
        assert all(
            "--connect-timeout" not in line and "--max-time" not in line
            for line in matching_requests
        )
    assert "/v1/catalog/models" in curl_argv
    assert "cadence_diagnostic=" not in evidence
    assert diagnostic_secret not in evidence
    assert list(temp_root.iterdir()) == []


def test_remote_smoke_cadence_timeout_is_fail_closed_and_redacted(
    tmp_path: Path,
) -> None:
    fixture = _copy_fixture(
        tmp_path,
        "deploy/common.sh",
        "deploy/remote-smoke.sh",
    )
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _install_fake_curl(fake_bin)
    curl_log = tmp_path / "curl.log"
    observability_state = tmp_path / "observability-state"
    temp_root = tmp_path / "request-tmp"
    temp_root.mkdir()
    diagnostic_secret = "a" * 64
    environment = os.environ.copy()
    environment.update(
        {
            "PATH": f"{fake_bin}{os.pathsep}{environment['PATH']}",
            "TMPDIR": str(temp_root),
            "CURL_ARGV_LOG": str(curl_log),
            "CURL_STATE_PATH": str(tmp_path / "curl-state"),
            "OBSERVABILITY_CADENCE_SEQUENCE": "1,1",
            "OBSERVABILITY_CADENCE_STATE_PATH": str(observability_state),
            "OBSERVABILITY_DIAGNOSTIC_SECRET": diagnostic_secret,
            "OBSERVABILITY_MALICIOUS_DIAGNOSTICS": "1",
            "NPCINK_CLOUD_ENVIRONMENT": "test",
            "NPCINK_CLOUD_INTERNAL_AUTH_TOKEN": "remote-internal-token-sentinel",
            "NPCINK_CLOUD_SECRET": "remote-runtime-secret-sentinel",
            "NPCINK_CLOUD_SKIP_FRONTEND_IMAGE": "1",
            "NPCINK_CLOUD_OBSERVABILITY_CADENCE_WAIT_ATTEMPTS": "2",
            "NPCINK_CLOUD_OBSERVABILITY_CADENCE_WAIT_DELAY_SECONDS": "0",
            "FORBIDDEN_CURL_ENV_KEYS": (
                "NPCINK_CLOUD_INTERNAL_AUTH_TOKEN,NPCINK_CLOUD_SECRET"
            ),
        }
    )

    completed = subprocess.run(
        [
            "/bin/bash",
            str(fixture / "deploy/remote-smoke.sh"),
            "--base-url",
            "http://cloud.example.test",
            "--site-id",
            "site_runtime",
            "--key-id",
            "key_runtime",
            "--skip-terms-checks",
        ],
        cwd=fixture,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )

    curl_argv = curl_log.read_text(encoding="utf-8")
    evidence = "\n".join((completed.stdout, completed.stderr, curl_argv))
    assert completed.returncode == 1, evidence
    assert observability_state.read_text(encoding="utf-8") == "2"
    assert curl_argv.count("/internal/service/observability/summary") == 2
    assert "/v1/catalog/models" not in curl_argv
    diagnostic_lines = [
        line
        for line in completed.stderr.splitlines()
        if line.startswith("cadence_diagnostic=")
    ]
    assert len(diagnostic_lines) == 10
    expected_diagnostic = {
        "task_id": "unknown",
        "freshness": "unknown",
        "age_seconds": -1,
        "interval_seconds": -1,
        "last_outcome": "unknown",
    }
    assert [
        json.loads(diagnostic_line.split("=", 1)[1])
        for diagnostic_line in diagnostic_lines
    ] == [expected_diagnostic] * 10
    assert "bounded wait expired" in completed.stderr
    assert diagnostic_secret not in evidence
    assert "last_error_message" not in completed.stderr
    assert '"payload"' not in completed.stderr
    assert list(temp_root.iterdir()) == []


@pytest.mark.parametrize(
    ("failure_mode", "expected_error"),
    (
        pytest.param(
            "transport_timeout",
            "HTTP request failed",
            id="transport-timeout",
        ),
        pytest.param(
            "http_non_200",
            "observability summary with internal token should succeed",
            id="http-non-200",
        ),
        pytest.param(
            "malformed_json",
            "observability summary should expose cadence non-fresh total",
            id="malformed-json",
        ),
        pytest.param(
            "missing_field",
            "observability summary should expose cadence non-fresh total",
            id="missing-field",
        ),
        pytest.param(
            "wrong_type",
            "observability cadence non-fresh total must be a non-negative integer",
            id="wrong-type",
        ),
    ),
)
def test_remote_smoke_observability_failures_stop_before_runtime(
    tmp_path: Path,
    failure_mode: str,
    expected_error: str,
) -> None:
    fixture = _copy_fixture(
        tmp_path,
        "deploy/common.sh",
        "deploy/remote-smoke.sh",
    )
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _install_fake_curl(fake_bin)
    curl_log = tmp_path / "curl.log"
    temp_root = tmp_path / "request-tmp"
    temp_root.mkdir()
    environment = os.environ.copy()
    environment.update(
        {
            "PATH": f"{fake_bin}{os.pathsep}{environment['PATH']}",
            "TMPDIR": str(temp_root),
            "CURL_ARGV_LOG": str(curl_log),
            "CURL_STATE_PATH": str(tmp_path / "curl-state"),
            "OBSERVABILITY_FAILURE_MODE": failure_mode,
            "NPCINK_CLOUD_ENVIRONMENT": "test",
            "NPCINK_CLOUD_INTERNAL_AUTH_TOKEN": "remote-internal-token-sentinel",
            "NPCINK_CLOUD_SECRET": "remote-runtime-secret-sentinel",
            "NPCINK_CLOUD_SKIP_FRONTEND_IMAGE": "1",
            "NPCINK_CLOUD_OBSERVABILITY_CADENCE_WAIT_ATTEMPTS": "2",
            "NPCINK_CLOUD_OBSERVABILITY_CADENCE_WAIT_DELAY_SECONDS": "0",
            "FORBIDDEN_CURL_ENV_KEYS": (
                "NPCINK_CLOUD_INTERNAL_AUTH_TOKEN,NPCINK_CLOUD_SECRET"
            ),
        }
    )

    completed = subprocess.run(
        [
            "/bin/bash",
            str(fixture / "deploy/remote-smoke.sh"),
            "--base-url",
            "http://cloud.example.test",
            "--site-id",
            "site_runtime",
            "--key-id",
            "key_runtime",
            "--skip-terms-checks",
        ],
        cwd=fixture,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )

    curl_argv = curl_log.read_text(encoding="utf-8")
    observability_requests = [
        line
        for line in curl_argv.splitlines()
        if "/internal/service/observability/summary" in line
    ]
    assert completed.returncode == 1
    assert expected_error in completed.stderr
    assert len(observability_requests) == 1
    assert "\t--connect-timeout\t3" in observability_requests[0]
    assert "\t--max-time\t10" in observability_requests[0]
    assert "/v1/catalog/models" not in curl_argv
    assert "/v1/runtime/execute" not in curl_argv
    assert list(temp_root.iterdir()) == []


@pytest.mark.parametrize(
    ("attempts", "delay_seconds", "expected_error"),
    (
        pytest.param(
            "7",
            "5",
            "wait window must cover at least 35 seconds",
            id="short-production-window",
        ),
        pytest.param(
            "08",
            "5",
            "WAIT_ATTEMPTS must be a canonical integer between 1 and 20",
            id="non-canonical-attempts",
        ),
        pytest.param(
            "21",
            "5",
            "WAIT_ATTEMPTS must be a canonical integer between 1 and 20",
            id="attempts-above-bound",
        ),
        pytest.param(
            "8",
            "00",
            "WAIT_DELAY_SECONDS must be a canonical integer between 0 and 10",
            id="non-canonical-delay",
        ),
        pytest.param(
            "8",
            "11",
            "WAIT_DELAY_SECONDS must be a canonical integer between 0 and 10",
            id="delay-above-bound",
        ),
    ),
)
def test_remote_smoke_rejects_invalid_observability_wait_configuration(
    tmp_path: Path,
    attempts: str,
    delay_seconds: str,
    expected_error: str,
) -> None:
    fixture = _copy_fixture(
        tmp_path,
        "deploy/common.sh",
        "deploy/remote-smoke.sh",
    )
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _install_fake_curl(fake_bin)
    curl_log = tmp_path / "curl.log"
    temp_root = tmp_path / "request-tmp"
    temp_root.mkdir()
    environment = os.environ.copy()
    environment.update(
        {
            "PATH": f"{fake_bin}{os.pathsep}{environment['PATH']}",
            "TMPDIR": str(temp_root),
            "CURL_ARGV_LOG": str(curl_log),
            "CURL_STATE_PATH": str(tmp_path / "curl-state"),
            "NPCINK_CLOUD_ENVIRONMENT": "production",
            "NPCINK_CLOUD_INTERNAL_AUTH_TOKEN": "remote-internal-token-sentinel",
            "NPCINK_CLOUD_SECRET": "remote-runtime-secret-sentinel",
            "NPCINK_CLOUD_SKIP_FRONTEND_IMAGE": "1",
            "NPCINK_CLOUD_OBSERVABILITY_CADENCE_WAIT_ATTEMPTS": attempts,
            "NPCINK_CLOUD_OBSERVABILITY_CADENCE_WAIT_DELAY_SECONDS": delay_seconds,
            "FORBIDDEN_CURL_ENV_KEYS": (
                "NPCINK_CLOUD_INTERNAL_AUTH_TOKEN,NPCINK_CLOUD_SECRET"
            ),
        }
    )

    completed = subprocess.run(
        [
            "/bin/bash",
            str(fixture / "deploy/remote-smoke.sh"),
            "--base-url",
            "http://cloud.example.test",
            "--site-id",
            "site_runtime",
            "--key-id",
            "key_runtime",
            "--skip-terms-checks",
        ],
        cwd=fixture,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )

    assert completed.returncode == 1
    assert expected_error in completed.stderr
    assert not curl_log.exists()
    assert list(temp_root.iterdir()) == []


def test_seed_bootstrap_operational_and_portal_children_hide_secrets(
    tmp_path: Path,
) -> None:
    fixture = _copy_fixture(
        tmp_path,
        "deploy/common.sh",
        "deploy/remote-seed-runtime.sh",
        "deploy/remote-bootstrap-portal-site.sh",
        "deploy/remote-operational-ready.sh",
        "deploy/remote-portal-smoke.sh",
    )
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    docker_log = tmp_path / "docker.log"
    exact_api_image_id = f"sha256:{'a' * 64}"
    (tmp_path / ".release-state").mkdir(mode=0o700)
    (fixture / "docker-compose.prod.yml").write_text(
        "services: {}\n", encoding="utf-8"
    )
    _write(
        fixture / "scripts/verify-release-bundle-manifest.py",
        r'''from __future__ import annotations

import os
import sys

arguments = sys.argv[1:]
if (
    len(arguments) != 5
    or arguments[0] != "loaded-role-daemon-id"
    or arguments[1] != "--root"
    or arguments[3:] != ["--role", "api"]
):
    raise SystemExit(64)
print(os.environ["EXACT_API_IMAGE_ID"])
''',
    )
    _write(
        fake_bin / "docker",
        r'''#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

arguments = sys.argv[1:]
with open(os.environ["DOCKER_ARGV_LOG"], "a", encoding="utf-8") as handle:
    handle.write("docker\t" + "\t".join(arguments) + "\n")

candidate = Path(os.environ["ONE_OFF_CANDIDATE"])
started = Path(os.environ["ONE_OFF_STARTED"])
container_id = "secret-proof-container"
exact_id = os.environ["EXACT_API_IMAGE_ID"]

if arguments[:1] == ["compose"]:
    if "config" in arguments and arguments[-1] == "release-one-off":
        print(json.dumps({"services": {"release-one-off": {"image": exact_id}}}))
        raise SystemExit(0)
    if "ps" in arguments and arguments[-1] == "release-one-off":
        if candidate.exists():
            print(container_id)
        raise SystemExit(0)
    if "up" in arguments and arguments[-1] == "release-one-off":
        candidate.touch()
        started.unlink(missing_ok=True)
        raise SystemExit(0)
    if "rm" in arguments and arguments[-1] == "release-one-off":
        candidate.unlink(missing_ok=True)
        started.unlink(missing_ok=True)
        raise SystemExit(0)
    raise SystemExit(64)

if arguments[:2] == ["container", "ls"]:
    if candidate.exists():
        print(container_id)
    raise SystemExit(0)
if arguments[:2] == ["image", "inspect"]:
    print(exact_id)
    raise SystemExit(0)
if arguments[:2] == ["inspect", "--format"]:
    if arguments[2] == "{{.Image}}":
        print(exact_id)
    elif arguments[2] == "{{.State.Status}} {{.RestartCount}}":
        print("running 0" if started.exists() else "created 0")
    elif arguments[2] == "{{.State.Running}}":
        print("true" if started.exists() else "false")
    else:
        raise SystemExit(64)
    raise SystemExit(0)
if arguments[:2] == ["start", container_id]:
    started.touch()
    raise SystemExit(0)
if arguments[:1] == ["exec"]:
    sys.stdin.buffer.read()
    raise SystemExit(0)
if arguments[:2] == ["rm", "-f"]:
    candidate.unlink(missing_ok=True)
    started.unlink(missing_ok=True)
    raise SystemExit(0)
raise SystemExit(64)
''',
        executable=True,
    )
    _install_fake_curl(fake_bin)
    curl_log = tmp_path / "curl.log"
    temp_root = tmp_path / "tmp"
    temp_root.mkdir()
    base_environment = os.environ.copy()
    base_environment.update(
        {
            "PATH": f"{fake_bin}{os.pathsep}{base_environment['PATH']}",
            "DOCKER_ARGV_LOG": str(docker_log),
            "CURL_ARGV_LOG": str(curl_log),
            "CURL_STATE_PATH": str(tmp_path / "curl-state"),
            "EXACT_API_IMAGE_ID": exact_api_image_id,
            "ONE_OFF_CANDIDATE": str(tmp_path / "one-off-candidate"),
            "ONE_OFF_STARTED": str(tmp_path / "one-off-started"),
            "NPCINK_CLOUD_RELEASE_TOOL_PYTHON": sys.executable,
            "TMPDIR": str(temp_root),
        }
    )

    missing_bootstrap_environment = base_environment.copy()
    missing_bootstrap_environment.update(
        {
            "NPCINK_CLOUD_SITE_ID": "site_runtime",
            "NPCINK_CLOUD_MEMBER_EMAIL": "member@example.test",
        }
    )
    missing_bootstrap_environment.pop("NPCINK_CLOUD_SECRET", None)
    missing_bootstrap = subprocess.run(
        [
            "/bin/bash",
            str(fixture / "deploy/remote-bootstrap-portal-site.sh"),
            "--issue-key",
        ],
        cwd=fixture,
        env=missing_bootstrap_environment,
        text=True,
        capture_output=True,
        check=False,
    )
    assert missing_bootstrap.returncode == 1
    assert "NPCINK_CLOUD_SECRET is required with --issue-key" in missing_bootstrap.stderr
    assert not docker_log.exists()

    seed_environment = base_environment.copy()
    seed_environment["NPCINK_CLOUD_SECRET"] = "seed-secret-sentinel"
    seed = subprocess.run(
        ["/bin/bash", str(fixture / "deploy/remote-seed-runtime.sh")],
        cwd=fixture,
        env=seed_environment,
        text=True,
        capture_output=True,
        check=False,
    )
    assert seed.returncode == 0, f"{seed.stdout}\n{seed.stderr}"

    bootstrap_environment = base_environment.copy()
    bootstrap_environment.update(
        {
            "NPCINK_CLOUD_SECRET": "bootstrap-secret-sentinel",
            "NPCINK_CLOUD_SITE_ID": "site_runtime",
            "NPCINK_CLOUD_MEMBER_EMAIL": "member@example.test",
        }
    )
    bootstrap = subprocess.run(
        ["/bin/bash", str(fixture / "deploy/remote-bootstrap-portal-site.sh")],
        cwd=fixture,
        env=bootstrap_environment,
        text=True,
        capture_output=True,
        check=False,
    )
    assert bootstrap.returncode == 0, f"{bootstrap.stdout}\n{bootstrap.stderr}"
    docker_argv = docker_log.read_text(encoding="utf-8")
    assert "seed-secret-sentinel" not in docker_argv
    assert "bootstrap-secret-sentinel" not in docker_argv
    assert "--env\tNPCINK_CLOUD_SEED_RUNTIME_SECRET" in docker_argv
    assert "--env\tNPCINK_CLOUD_BOOTSTRAP_SITE_SECRET" in docker_argv
    assert "--user-email\tmember@example.test" in docker_argv
    assert "--member-role" not in docker_argv

    operational_environment = base_environment.copy()
    operational_header_capture = tmp_path / "operational-headers"
    operational_environment.update(
        {
            "NPCINK_CLOUD_INTERNAL_AUTH_TOKEN": "operational-token-sentinel",
            "NPCINK_CLOUD_BASE_URL": "https://cloud.npc.ink",
            "NPCINK_CLOUD_DOMAIN_NAME": "cloud.npc.ink",
            "NPCINK_CLOUD_TRUSTED_HOST_ALLOWLIST": "wrong.example",
            "CURL_REQUEST_HEADER_CAPTURE": str(operational_header_capture),
            "FORBIDDEN_CURL_ENV_KEYS": "NPCINK_CLOUD_INTERNAL_AUTH_TOKEN",
        }
    )
    operational = subprocess.run(
        [
            "/bin/bash",
            str(fixture / "deploy/remote-operational-ready.sh"),
            "--base-url",
            "http://127.0.0.1:8010",
        ],
        cwd=fixture,
        env=operational_environment,
        text=True,
        capture_output=True,
        check=False,
    )
    assert operational.returncode == 0, f"{operational.stdout}\n{operational.stderr}"
    operational_headers = operational_header_capture.read_text(
        encoding="utf-8"
    ).splitlines()
    assert operational_headers[:2] == [
        "Host: cloud.npc.ink",
        "X-Forwarded-Proto: https",
    ]

    portal_environment = base_environment.copy()
    portal_environment.update(
        {
            "NPCINK_CLOUD_PORTAL_LOGIN_CODE": "portal-code-sentinel",
            "NPCINK_CLOUD_SITE_ID": "site_runtime",
            "NPCINK_CLOUD_MEMBER_EMAIL": "member@example.test",
            "FORBIDDEN_CURL_ENV_KEYS": "NPCINK_CLOUD_PORTAL_LOGIN_CODE",
        }
    )
    portal = subprocess.run(
        [
            "/bin/bash",
            str(fixture / "deploy/remote-portal-smoke.sh"),
            "--base-url",
            "http://cloud.example.test",
        ],
        cwd=fixture,
        env=portal_environment,
        text=True,
        capture_output=True,
        check=False,
    )
    evidence = "\n".join(
        (
            operational.stdout,
            operational.stderr,
            portal.stdout,
            portal.stderr,
            curl_log.read_text(encoding="utf-8"),
        )
    )
    assert portal.returncode == 0, evidence
    calls = curl_log.read_text(encoding="utf-8")
    assert "/portal/v1/auth/code/request" not in calls
    assert "/portal/v1/sites/site_runtime/api-keys" in calls
    assert "/portal/keys" not in calls and "/portal/overview" not in calls
    wrong_account = subprocess.run(
        portal.args,
        cwd=fixture,
        env={**portal_environment, "NPCINK_CLOUD_MEMBER_EMAIL": "other@example.test"},
        text=True,
        capture_output=True,
        check=False,
    )
    assert wrong_account.returncode != 0
    assert "portal session identity mismatch" in wrong_account.stderr
    for value in ("member@example.test", "other@example.test", "portal-code-sentinel"):
        assert value not in wrong_account.stdout + wrong_account.stderr
    assert "operational-token-sentinel" not in evidence
    assert "portal-code-sentinel" not in evidence
    assert "--header\t@" in curl_log.read_text(encoding="utf-8")
    assert "--data-binary\t@" in curl_log.read_text(encoding="utf-8")
    assert list(temp_root.iterdir()) == []


@pytest.mark.parametrize("script", ["release-smoke.sh", "remote-smoke.sh"])
@pytest.mark.parametrize("private_down", [False, True])
def test_smoke_splits_private_diagnostics_from_public_execution(
    tmp_path: Path, script: str, private_down: bool,
) -> None:
    fixture = _copy_fixture(
        tmp_path, "deploy/common.sh", "deploy/release-smoke.sh", "deploy/remote-smoke.sh",
    )
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _install_fake_curl(fake_bin)
    log = tmp_path / "curl.log"
    temp_root = tmp_path / "requests"
    temp_root.mkdir()
    environment = os.environ.copy()
    environment.update({
        "PATH": f"{fake_bin}{os.pathsep}{environment['PATH']}",
        "TMPDIR": str(temp_root),
        "CURL_ARGV_LOG": str(log),
        "CURL_STATE_PATH": str(tmp_path / "state"),
        "FAKE_EDGE_DENY": "1",
        "FAKE_PRIVATE_DOWN": "1" if private_down else "0",
        "FAKE_REQUIRE_CANONICAL_ORIGIN": "1",
        "NPCINK_CLOUD_INTERNAL_BASE_URL": "http://127.0.0.1:18011",
        "NPCINK_CLOUD_INTERNAL_AUTH_TOKEN": "private-token-sentinel",
        "NPCINK_CLOUD_ADMIN_KEY": "admin-sentinel",
        "NPCINK_CLOUD_RELEASE_MEMBER_EMAIL": "member@example.test",
        "NPCINK_CLOUD_PORTAL_LOGIN_CODE": "otp-sentinel",
        "NPCINK_CLOUD_RELEASE_SITE_ID": "site_runtime",
        "NPCINK_CLOUD_RELEASE_KEY_ID": "key_runtime",
        "NPCINK_CLOUD_RELEASE_KEY_SECRET": "runtime-sentinel",
        "NPCINK_CLOUD_SECRET": "runtime-sentinel",
        "NPCINK_CLOUD_SKIP_FRONTEND_IMAGE": "1",
        "NPCINK_CLOUD_SKIP_TERMS_CHECKS": "1",
        "NPCINK_CLOUD_OPERATIONAL_READY_WAIT_ATTEMPTS": "1",
    })
    result = subprocess.run(
        ["/bin/bash", str(fixture / "deploy" / script),
         "--base-url", "https://cloud.example.test"],
        env=environment, text=True, capture_output=True, check=False, timeout=20,
    )
    evidence = result.stdout + result.stderr
    calls = log.read_text()
    assert (result.returncode != 0) == private_down, evidence
    assert "http://127.0.0.1:18011/health/ready" in calls
    assert calls.count("https://cloud.example.test/v1/runtime/execute") == (
        0 if private_down else 1
    )
    assert "http://127.0.0.1:18011/v1/" not in calls
    private_calls = [line for line in calls.splitlines() if "http://127.0.0.1:18011/" in line]
    assert private_calls and all("--noproxy\t127.0.0.1" in line for line in private_calls)
    assert "/portal/v1/auth/code/request" not in calls
    if private_down:
        assert "/portal/v1/auth/code/verify" not in calls
    for secret in ("private-token-sentinel", "admin-sentinel", "otp-sentinel", "runtime-sentinel"):
        assert secret not in calls + evidence
    assert list(temp_root.iterdir()) == []


def test_release_preflight_never_executes_runtime_or_uses_otp(tmp_path: Path) -> None:
    fixture = _copy_fixture(
        tmp_path, "deploy/common.sh", "deploy/release-smoke.sh",
        "deploy/small-customer-trial-preflight.sh",
    )
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _install_fake_curl(fake_bin)
    log = tmp_path / "curl.log"
    environment = os.environ.copy()
    environment.update({
        "PATH": f"{fake_bin}{os.pathsep}{environment['PATH']}",
        "CURL_ARGV_LOG": str(log), "CURL_STATE_PATH": str(tmp_path / "state"),
        "FAKE_EDGE_DENY": "1",
        "NPCINK_CLOUD_INTERNAL_BASE_URL": "http://127.0.0.1:18011",
        "NPCINK_CLOUD_INTERNAL_AUTH_TOKEN": "private-token-sentinel",
        "FAKE_REQUIRE_CANONICAL_ORIGIN": "1",
        "SMOKE_ORIGIN_LOG": str(tmp_path / "origins.jsonl"),
        "NPCINK_CLOUD_PORTAL_COOKIE_JAR": str(tmp_path / "untouched-portal-cookie"),
    })
    for key in ("NPCINK_CLOUD_PORTAL_LOGIN_CODE", "NPCINK_CLOUD_ADMIN_KEY",
                "NPCINK_CLOUD_RELEASE_MEMBER_EMAIL", "NPCINK_CLOUD_RELEASE_SITE_ID",
                "NPCINK_CLOUD_RELEASE_KEY_ID", "NPCINK_CLOUD_RELEASE_KEY_SECRET"):
        environment.pop(key, None)
    result = subprocess.run(
        ["/bin/bash", str(fixture / "deploy/small-customer-trial-preflight.sh"),
         "--base-url", "https://cloud.example.test", "--run-release-smoke",
         "--require-smoke-env", "--require-alipay-enabled", "--preflight-only"],
        env=environment, text=True, capture_output=True, check=False, timeout=20,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "NOT a formal smoke pass" in result.stdout
    calls = log.read_text()
    assert "/internal/service/observability/summary" in calls
    assert "/v1/runtime/execute" not in calls
    assert "/auth/" not in calls
    assert not (tmp_path / "untouched-portal-cookie").exists()

    from app.core.db import dispose_engine
    from tests.api.test_web_routes import _build_client

    origins = [json.loads(line) for line in (tmp_path / "origins.jsonl").read_text().splitlines()]
    internal = next(x["headers"] for x in origins if x["url"].startswith("http://127.0.0.1:"))
    assert all(not x["headers"] for x in origins if x["url"].startswith("https://"))
    database_url, client = _build_client(tmp_path, settings_overrides={
        "environment": "production",
        "browser_origin_allowlist": "https://cloud.example.test",
        "trusted_host_allowlist": "cloud.example.test,127.0.0.1",
    })
    try:
        rejected = client.get("/health/live", headers={
            "host": "127.0.0.1", "x-forwarded-host": "127.0.0.1", "x-forwarded-proto": "http",
        })
        assert rejected.status_code == 400
        assert rejected.json()["error_code"] == "request.forwarded_origin_invalid"
        assert client.get("/health/live", headers=internal).status_code == 200
    finally:
        dispose_engine(database_url)


@pytest.mark.parametrize("origin", [
    "https://evil.example.test", "http://127.0.0.1:18011@evil.example.test",
    "http://127.0.0.1:18011/redirect", "http://127.0.0.1:18011?x=y",
])
def test_smoke_rejects_nonlocal_internal_origin(tmp_path: Path, origin: str) -> None:
    environment = os.environ.copy()
    environment["NPCINK_CLOUD_INTERNAL_BASE_URL"] = origin
    result = subprocess.run(
        ["/bin/bash", str(ROOT / "deploy/release-smoke.sh"), "--preflight-only"],
        env=environment, text=True, capture_output=True, check=False, timeout=20,
    )
    assert result.returncode != 0
    assert "HTTP IPv4 loopback origin" in result.stderr


@pytest.mark.parametrize("tunnel_fails,command_fails,revision_failure", [
    (True, False, ""), (False, False, ""), (False, True, ""),
    (False, False, "before"), (False, False, "after"),
])
def test_smoke_tunnel_is_loopback_only_fail_closed_and_cleaned(
    tmp_path: Path, tunnel_fails: bool, command_fails: bool, revision_failure: str,
) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _write(fake_bin / "ssh", r'''#!/usr/bin/env python3
import os
import socket
import sys
from pathlib import Path
args = sys.argv[1:]
assert not os.environ.get("NPCINK_CLOUD_INTERNAL_AUTH_TOKEN")
with open(os.environ["SSH_LOG"], "a") as log:
    log.write(" ".join(args) + "\n")
control = args[args.index("-S") + 1]
if "-O" in args:
    Path(control).unlink()
elif "-M" not in args:
    sys.stdin.read()
    state = Path(os.environ["VERIFY_STATE"])
    count = int(state.read_text()) + 1 if state.exists() else 1
    state.write_text(str(count))
    if (os.environ["REVISION_FAILURE"], count) in {("before", 1), ("after", 2)}:
        raise SystemExit(1)
elif os.environ["FAKE_SSH_FAIL"] == "1":
    raise SystemExit(255)
else:
    listener = socket.socket(socket.AF_UNIX)
    listener.bind(control)
''', executable=True)
    _write(fake_bin / "smoke-command", r'''#!/usr/bin/env python3
import os
from pathlib import Path
Path(os.environ["COMMAND_LOG"]).write_text(os.environ["NPCINK_CLOUD_INTERNAL_BASE_URL"])
raise SystemExit(int(os.environ["FAKE_COMMAND_FAIL"]))
''', executable=True)
    key, hosts = tmp_path / "identity", tmp_path / "known_hosts"
    key.touch()
    hosts.touch()
    temp_root = tmp_path / "temporary"
    temp_root.mkdir()
    ssh_log, command_log = tmp_path / "ssh.log", tmp_path / "command.log"
    environment = os.environ.copy()
    environment.update({
        "PATH": f"{fake_bin}{os.pathsep}{environment['PATH']}",
        "TMPDIR": str(temp_root), "SSH_LOG": str(ssh_log), "COMMAND_LOG": str(command_log),
        "NPCINK_CLOUD_EXPECTED_DEPLOYED_SHA": "a" * 40,
        "NPCINK_CLOUD_DEPLOY_SSH_HOST": "host.example.test",
        "NPCINK_CLOUD_DEPLOY_SSH_USER": "root",
        "NPCINK_CLOUD_DEPLOY_IDENTITY_FILE": str(key),
        "NPCINK_CLOUD_DEPLOY_KNOWN_HOSTS_FILE": str(hosts),
        "NPCINK_CLOUD_INTERNAL_AUTH_TOKEN": "private-token-sentinel",
        "FAKE_SSH_FAIL": "1" if tunnel_fails else "0",
        "FAKE_COMMAND_FAIL": "1" if command_fails else "0",
        "REVISION_FAILURE": revision_failure,
        "VERIFY_STATE": str(tmp_path / "verify-state"),
    })
    result = subprocess.run(
        ["/bin/bash", str(ROOT / "deploy/with-smoke-internal-tunnel.sh"), "--", "smoke-command"],
        env=environment, text=True, capture_output=True, check=False, timeout=20,
    )
    assert (result.returncode != 0) == bool(tunnel_fails or command_fails or revision_failure)
    started = not tunnel_fails and revision_failure != "before"
    assert command_log.exists() == started
    calls = ssh_log.read_text()
    assert "StrictHostKeyChecking=yes" in calls and "ExitOnForwardFailure=yes" in calls
    assert ("-L 127.0.0.1:18011:127.0.0.1:8010" in calls) == (revision_failure != "before")
    assert ("-O exit" in calls) == started
    assert "private-token-sentinel" not in calls + result.stdout + result.stderr
    assert list(temp_root.iterdir()) == []


@pytest.mark.parametrize("missing", [
    "NPCINK_CLOUD_INTERNAL_AUTH_TOKEN", "NPCINK_CLOUD_ADMIN_KEY",
    "NPCINK_CLOUD_RELEASE_MEMBER_EMAIL", "NPCINK_CLOUD_RELEASE_SITE_ID",
    "NPCINK_CLOUD_RELEASE_KEY_ID", "NPCINK_CLOUD_RELEASE_KEY_SECRET",
])
def test_full_release_still_requires_credentials_before_any_request(
    tmp_path: Path, missing: str,
) -> None:
    fixture = _copy_fixture(tmp_path, "deploy/common.sh", "deploy/release-smoke.sh")
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _install_fake_curl(fake_bin)
    log = tmp_path / "curl.log"
    environment = os.environ.copy()
    environment.update({
        "PATH": f"{fake_bin}{os.pathsep}{environment['PATH']}",
        "CURL_ARGV_LOG": str(log),
        "NPCINK_CLOUD_INTERNAL_AUTH_TOKEN": "fake-internal",
        "NPCINK_CLOUD_ADMIN_KEY": "fake-admin",
        "NPCINK_CLOUD_RELEASE_MEMBER_EMAIL": "member@example.test",
        "NPCINK_CLOUD_RELEASE_SITE_ID": "site_runtime",
        "NPCINK_CLOUD_RELEASE_KEY_ID": "key_runtime",
        "NPCINK_CLOUD_RELEASE_KEY_SECRET": "fake-hmac",
    })
    environment.pop(missing, None)
    result = subprocess.run(
        ["/bin/bash", str(fixture / "deploy/release-smoke.sh"),
         "--base-url", "https://cloud.example.test"],
        env=environment, text=True, capture_output=True, check=False, timeout=20,
    )
    assert result.returncode != 0
    assert not log.exists()


def test_preflight_keeps_trace_gate_and_requires_internal_token(tmp_path: Path) -> None:
    fixture = _copy_fixture(tmp_path, "deploy/common.sh", "deploy/release-smoke.sh")
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _install_fake_curl(fake_bin)
    log = tmp_path / "curl.log"
    environment = os.environ.copy()
    for key in tuple(environment):
        if key.startswith("NPCINK_CLOUD_"):
            environment.pop(key)
    environment.update({
        "PATH": f"{fake_bin}{os.pathsep}{environment['PATH']}",
        "CURL_ARGV_LOG": str(log), "CURL_STATE_PATH": str(tmp_path / "state"),
        "FAKE_EDGE_DENY": "1", "FAKE_REQUIRE_CANONICAL_ORIGIN": "1",
        "FAKE_TRACE_UNCONFIGURED": "1",
        "NPCINK_CLOUD_INTERNAL_BASE_URL": "http://127.0.0.1:18011",
        "NPCINK_CLOUD_INTERNAL_AUTH_TOKEN": "fake-internal",
    })
    args = ["/bin/bash", str(fixture / "deploy/release-smoke.sh"),
            "--base-url", "https://cloud.example.test", "--preflight-only"]
    missing_token = environment.copy()
    missing_token.pop("NPCINK_CLOUD_INTERNAL_AUTH_TOKEN")
    denied = subprocess.run(
        args, env=missing_token, text=True, capture_output=True, check=False, timeout=20,
    )
    assert denied.returncode != 0
    assert "INTERNAL_AUTH_TOKEN" in denied.stderr
    assert not log.exists()
    result = subprocess.run(
        args, env=environment, text=True, capture_output=True, check=False, timeout=20,
    )
    assert result.returncode != 0
    assert "external OTLP exporter" in result.stderr
    assert "/internal/service/observability/summary" in log.read_text()
    assert "/v1/runtime/execute" not in log.read_text()
    assert "/auth/" not in log.read_text()


@pytest.mark.parametrize("public_origin", [
    "https://user:password@cloud.example.test", "https://cloud.example.test/extra",
    "https://cloud.example.test\r\nX-Injected: value", "file:///etc/passwd",
])
def test_smoke_rejects_unsafe_public_header_origin(public_origin: str) -> None:
    environment = os.environ.copy()
    environment["NPCINK_CLOUD_INTERNAL_BASE_URL"] = "http://127.0.0.1:18011"
    result = subprocess.run(
        ["/bin/bash", str(ROOT / "deploy/release-smoke.sh"),
         "--base-url", public_origin, "--preflight-only"],
        env=environment, text=True, capture_output=True, check=False, timeout=20,
    )
    assert result.returncode != 0
    assert "public must be an HTTP(S) origin" in result.stderr
    assert "password" not in result.stderr


def _lightweight_environment(tmp_path: Path) -> tuple[Path, dict[str, str], Path]:
    fixture = _copy_fixture(tmp_path, "deploy/common.sh", "deploy/release-smoke.sh",
                            "deploy/remote-smoke.sh")
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _install_fake_curl(fake_bin)
    temporary = tmp_path / "temporary"
    temporary.mkdir()
    log = tmp_path / "curl.log"
    environment = {key: value for key, value in os.environ.items()
                   if not key.startswith("NPCINK_CLOUD_")}
    environment.update({
        "PATH": f"{fake_bin}{os.pathsep}{environment['PATH']}",
        "TMPDIR": str(temporary), "CURL_ARGV_LOG": str(log),
        "FAKE_LIGHTWEIGHT": "1", "FAKE_TRACE_UNCONFIGURED": "1",
        "FAKE_EDGE_DENY": "1", "FAKE_REQUIRE_CANONICAL_ORIGIN": "1",
        "NPCINK_CLOUD_INTERNAL_BASE_URL": "http://127.0.0.1:18011",
        "NPCINK_CLOUD_INTERNAL_AUTH_TOKEN": "fake-internal",
        "NPCINK_CLOUD_RELEASE_SITE_ID": "site_runtime",
        "NPCINK_CLOUD_RELEASE_KEY_ID": "key_runtime",
        "NPCINK_CLOUD_RELEASE_KEY_SECRET": "fake-hmac",
        "FORBIDDEN_CURL_ENV_KEYS": ("NPCINK_CLOUD_INTERNAL_AUTH_TOKEN,NPCINK_CLOUD_SECRET,"
                                    "NPCINK_CLOUD_ADMIN_KEY,NPCINK_CLOUD_PORTAL_LOGIN_CODE,"
                                    "NPCINK_CLOUD_RELEASE_KEY_SECRET"),
    })
    return fixture, environment, log


@pytest.mark.parametrize("from_env_file", [False, True])
def test_lightweight_smoke_needs_no_trace_login_or_model_and_cleans_credentials(
    tmp_path: Path, from_env_file: bool,
) -> None:
    fixture, environment, log = _lightweight_environment(tmp_path)
    if from_env_file:
        credentials = tmp_path / "smoke.env"
        keys = ("NPCINK_CLOUD_INTERNAL_AUTH_TOKEN", "NPCINK_CLOUD_RELEASE_SITE_ID",
                "NPCINK_CLOUD_RELEASE_KEY_ID", "NPCINK_CLOUD_RELEASE_KEY_SECRET")
        credentials.write_text("\n".join(f"{key}={environment.pop(key)}" for key in keys)
                               + "\nNPCINK_CLOUD_PORTAL_LOGIN_CODE=unused-otp-sentinel\n")
        credentials.chmod(0o600)
        environment["NPCINK_CLOUD_ENV_FILE"] = str(credentials)
        environment["NPCINK_CLOUD_ADMIN_KEY"] = "unused-admin-sentinel"
    cookie = tmp_path / "persisted-cookie"
    cookie.write_text("existing-cookie-must-survive")
    environment["NPCINK_CLOUD_PORTAL_COOKIE_JAR"] = str(cookie)
    result = subprocess.run(
        ["bash", str(fixture / "deploy/release-smoke.sh"), "--lightweight",
         "--base-url", "https://cloud.example.test"], env=environment,
        text=True, capture_output=True, check=False, timeout=20,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Lightweight release smoke passed" in result.stdout
    assert "NOT a formal smoke pass" in result.stdout
    calls = log.read_text().splitlines()
    assert len(calls) == 11
    assert all("\t-X\tGET\t" in call for call in calls)
    assert all("--connect-timeout\t3" in call and "--max-time\t10" in call for call in calls)
    assert sum("/v1/catalog/models" in call for call in calls) == 2
    for forbidden in ("observability", "/runtime/", "/auth/", "alipay",
                      "fake-hmac", "fake-internal", "unused-admin-sentinel",
                      "unused-otp-sentinel"):
        assert forbidden not in log.read_text() + result.stdout + result.stderr
    assert cookie.read_text() == "existing-cookie-must-survive"
    assert list((tmp_path / "temporary").iterdir()) == []


@pytest.mark.parametrize("missing", ["NPCINK_CLOUD_INTERNAL_AUTH_TOKEN",
    "NPCINK_CLOUD_RELEASE_SITE_ID", "NPCINK_CLOUD_RELEASE_KEY_ID",
    "NPCINK_CLOUD_RELEASE_KEY_SECRET"])
def test_lightweight_missing_credentials_fails_before_network(tmp_path: Path, missing: str) -> None:
    fixture, environment, log = _lightweight_environment(tmp_path)
    environment.pop(missing)
    result = subprocess.run(
        ["bash", str(fixture / "deploy/release-smoke.sh"), "--lightweight",
         "--base-url", "https://cloud.example.test"], env=environment,
        text=True, capture_output=True, check=False, timeout=20,
    )
    assert result.returncode != 0
    assert not log.exists()


@pytest.mark.parametrize("failure", ["public_ready_open", "private_auth_open", "worker_down",
    "workers_empty", "page_down", "admin_open", "admin_wrong_redirect",
    "unsigned_catalog_open", "catalog_empty",
    "transport_timeout", "wrong_secret", "wrong_key"])
def test_lightweight_smoke_fails_closed(tmp_path: Path, failure: str) -> None:
    fixture, environment, log = _lightweight_environment(tmp_path)
    environment["LIGHTWEIGHT_FAILURE"] = failure
    if failure == "wrong_secret":
        environment["NPCINK_CLOUD_RELEASE_KEY_SECRET"] = "wrong-hmac-sentinel"
    if failure == "wrong_key":
        environment["NPCINK_CLOUD_RELEASE_KEY_ID"] = "wrong-key"
    result = subprocess.run(
        ["bash", str(fixture / "deploy/release-smoke.sh"), "--lightweight",
         "--base-url", "https://cloud.example.test"], env=environment,
        text=True, capture_output=True, check=False, timeout=20,
    )
    assert result.returncode != 0
    assert "Lightweight release smoke passed" not in result.stdout
    assert "wrong-hmac-sentinel" not in log.read_text() + result.stdout + result.stderr
    assert list((tmp_path / "temporary").iterdir()) == []


def test_lightweight_cannot_be_mixed_with_full_preflight(tmp_path: Path) -> None:
    fixture, environment, log = _lightweight_environment(tmp_path)
    result = subprocess.run(
        ["bash", str(fixture / "deploy/release-smoke.sh"), "--lightweight", "--preflight-only"],
        env=environment, text=True, capture_output=True, check=False, timeout=20,
    )
    assert result.returncode != 0 and not log.exists()


@pytest.mark.parametrize("marker", ["", ".deploy-lock", ".cutover-failed",
                                   ".release-state/.release-one-off.lock", "wrong_sha"])
def test_smoke_transport_remote_revision_check_rejects_dirty_terminal_state(
    tmp_path: Path, marker: str,
) -> None:
    # Execute the actual read-only SSH payload against a disposable managed root.
    wrapper = (ROOT / "deploy/with-smoke-internal-tunnel.sh").read_text()
    script = wrapper.split("<<'REMOTE'\n", 1)[1].split("\nREMOTE\n", 1)[0]
    current = tmp_path / "current"
    current.mkdir()
    (current / "release-bundle-manifest.json").write_text(
        json.dumps({"source": {"revision": "a" * 40}}))
    if marker and marker != "wrong_sha":
        target = tmp_path / marker
        target.parent.mkdir(parents=True, exist_ok=True)
        target.symlink_to(tmp_path / "missing-target")  # Broken links must also block.
    result = subprocess.run(
        ["bash", "-s", "--", str(tmp_path), "b" * 40 if marker == "wrong_sha" else "a" * 40],
        input=script, text=True, capture_output=True, check=False, timeout=10,
    )
    assert (result.returncode != 0) == bool(marker)


def test_deploy_default_lightweight_smoke_does_not_need_full_acceptance_secrets() -> None:
    workflow = (ROOT / ".github/workflows/deploy-production.yml").read_text()
    step = workflow.split("      - name: Lightweight release smoke\n", 1)[1]
    step = step.split("      - name:", 1)[0]
    assert "inputs.run_formal_release_smoke == false" in step
    assert "timeout-minutes: 3" in step
    assert "with-smoke-internal-tunnel.sh" in step and "release-smoke.sh --lightweight" in step
    for forbidden in ("NPCINK_CLOUD_ADMIN_KEY", "NPCINK_CLOUD_RELEASE_MEMBER_EMAIL",
                      "NPCINK_CLOUD_PORTAL_LOGIN_CODE", "alipay"):
        assert forbidden not in step
    assert "Small-customer preflight" not in workflow
