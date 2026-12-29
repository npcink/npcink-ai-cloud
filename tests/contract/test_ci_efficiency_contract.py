from __future__ import annotations

import json
import os
import re
import runpy
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CLASSIFIER = ROOT / "scripts" / "classify-ci-changes.sh"
DOCS_GATE = ROOT / "scripts" / "check-docs-only.sh"
BACKEND_GATE = ROOT / "scripts" / "check-pr-backend-gate.sh"
BACKEND_SELECTOR = ROOT / "scripts" / "select-pr-backend-tests.py"
CONTRACT_SELECTOR = ROOT / "scripts" / "select-pr-contract-tests.py"
PR_WAITER = ROOT / "scripts" / "wait-pr-readiness.py"
WEIGHT_REFRESH = ROOT / "scripts" / "refresh-pytest-duration-weights.sh"
BALANCE_REPORT = ROOT / "scripts" / "report-pytest-shard-balance.py"
CHANGED_COVERAGE_REPORT = ROOT / "scripts" / "report-changed-code-coverage.py"
PRODUCTION_CI_EVIDENCE = ROOT / "scripts" / "production-ci-evidence.py"
PRODUCTION_RELEASE_PLAN = ROOT / "scripts" / "production-release-plan.py"
CI_WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
UBUNTU_ARCHIVE = ROOT / "scripts" / "ci-configure-ubuntu-archive.py"
CODEQL_WORKFLOW = ROOT / ".github" / "workflows" / "codeql.yml"


def _classify(*paths: str) -> dict[str, str]:
    completed = subprocess.run(
        ["bash", str(CLASSIFIER), *paths],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=True,
    )
    return dict(line.split("=", 1) for line in completed.stdout.splitlines())


# runner-images ubuntu24/20261012.334 configure-apt-sources.sh creates this
# mirrorlist and replaces the archive URI in ubuntu.sources with mirror+file.
RUNNER_MIRRORS = (
    "http://azure.archive.ubuntu.com/ubuntu/\tpriority:1\n"
    "https://archive.ubuntu.com/ubuntu/\tpriority:2\n"
    "https://security.ubuntu.com/ubuntu/\tpriority:3\n"
)
ARCHIVE_STANZA = (
    "Types: deb\n"
    "URIs: mirror+file:/etc/apt/apt-mirrors.txt\n"
    "Suites: noble noble-updates noble-backports\n"
    "Components: main universe restricted multiverse\n"
    "Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg\n"
)
SECURITY_STANZA = (
    "Types: deb\n"
    "URIs: http://security.ubuntu.com/ubuntu/\n"
    "Suites: noble-security\n"
    "Components: main universe restricted multiverse\n"
    "Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg\n"
)


def _archive_fixture(tmp_path: Path, archive: str, security: str = SECURITY_STANZA) -> Path:
    sources = tmp_path / "sources.list.d"
    sources.mkdir()
    (sources / "ubuntu.sources").write_text(archive + "\n" + security)
    (sources / "microsoft-prod.list").write_text(
        "deb [arch=amd64 signed-by=/usr/share/keyrings/microsoft-prod.gpg] "
        "https://packages.microsoft.com/ubuntu/24.04/prod noble main\n"
    )
    (tmp_path / "apt-mirrors.txt").write_text(RUNNER_MIRRORS)
    return sources / "ubuntu.sources"


def _configure_archive(apt_root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [shutil.which("python3") or "python3", str(UBUNTU_ARCHIVE), "--apt-root", str(apt_root)],
        text=True,
        capture_output=True,
        check=False,
    )


@pytest.mark.parametrize(
    "uri",
    [
        "mirror+file:/etc/apt/apt-mirrors.txt",
        "http://azure.archive.ubuntu.com/ubuntu/",
        "http://us-east-2.ec2.archive.ubuntu.com/ubuntu/",
        "http://us-east-1.ec2.archive.ubuntu.com/ubuntu/",
        "https://us-west-2.ec2.archive.ubuntu.com/ubuntu",
        "http://archive.ubuntu.com/ubuntu/",
        "https://archive.ubuntu.com/ubuntu",
    ],
)
@pytest.mark.parametrize("shared_security_mirrorlist", [False, True])
@pytest.mark.parametrize(
    "cloud_mirror",
    ["azure.archive", "us-east-2.ec2.archive", "us-east-1.ec2.archive", "us-west-2.ec2.archive"],
)
def test_ci_ubuntu_archive_preserves_security_and_other_sources(
    tmp_path: Path, uri: str, shared_security_mirrorlist: bool, cloud_mirror: str
) -> None:
    archive = ARCHIVE_STANZA.replace("mirror+file:/etc/apt/apt-mirrors.txt", uri)
    security = SECURITY_STANZA
    if shared_security_mirrorlist:
        security = security.replace(
            "http://security.ubuntu.com/ubuntu/", "mirror+file:/etc/apt/apt-mirrors.txt"
        )
    source = _archive_fixture(tmp_path, archive, security)
    (tmp_path / "apt-mirrors.txt").write_text(
        RUNNER_MIRRORS.replace("azure.archive", cloud_mirror)
    )
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    result = _configure_archive(tmp_path)
    assert result.returncode == 0, result.stderr
    assert source.read_text() == archive.replace(uri, "https://archive.ubuntu.com/ubuntu") + (
        "\n" + security
    )
    for path, content in before.items():
        if path != source:
            assert path.read_bytes() == content
    once = source.read_bytes()
    assert _configure_archive(tmp_path).returncode == 0
    assert source.read_bytes() == once


@pytest.mark.parametrize(
    "archive,mirrors",
    [
        (
            ARCHIVE_STANZA.replace("mirror+file:/etc/apt/apt-mirrors.txt", "https://unknown.test"),
            RUNNER_MIRRORS,
        ),
        (ARCHIVE_STANZA.replace("noble-backports", "noble-security"), RUNNER_MIRRORS),
        (ARCHIVE_STANZA.replace("URIs:", "URIs: x\nURIs:"), RUNNER_MIRRORS),
        (ARCHIVE_STANZA.replace("Suites:", " Suites:"), RUNNER_MIRRORS),
        (ARCHIVE_STANZA.replace("Signed-By:", "Unknown-Key:"), RUNNER_MIRRORS),
        (ARCHIVE_STANZA, RUNNER_MIRRORS + "https://unknown.test/ubuntu priority:0\n"),
        (
            ARCHIVE_STANZA,
            RUNNER_MIRRORS.replace(
                "azure.archive.ubuntu.com", "us-west-2.ec2.archive.ubuntu.com.test"
            ),
        ),
        (ARCHIVE_STANZA, RUNNER_MIRRORS.replace("priority:1", "priority:1 suite:noble")),
        (
            ARCHIVE_STANZA.replace(
                "mirror+file:/etc/apt/apt-mirrors.txt",
                "https://us-west-2.ec2.archive.ubuntu.com/ubuntu?alternate=yes",
            ),
            RUNNER_MIRRORS,
        ),
        (ARCHIVE_STANZA, "http://azure.archive.ubuntu.com/ubuntu/ priority:1\n"),
        (SECURITY_STANZA, RUNNER_MIRRORS),
        # Validate every stanza before writing even when the first was supported.
        (ARCHIVE_STANZA + "\n" + ARCHIVE_STANZA.replace("URIs:", "Other:"), RUNNER_MIRRORS),
    ],
)
def test_ci_ubuntu_archive_unknown_layout_fails_without_writes(
    tmp_path: Path, archive: str, mirrors: str
) -> None:
    _archive_fixture(tmp_path, archive)
    (tmp_path / "apt-mirrors.txt").write_text(mirrors)
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    result = _configure_archive(tmp_path)
    assert result.returncode == 1
    assert "Ubuntu archive selection failed" in result.stderr
    assert {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()} == before


def test_ci_ubuntu_archive_rejection_redacts_untrusted_values(tmp_path: Path) -> None:
    _archive_fixture(tmp_path, ARCHIVE_STANZA)
    (tmp_path / "apt-mirrors.txt").write_text(
        RUNNER_MIRRORS + "https://user:test-secret@example.test/ubuntu priority:4 arch:private\n"
    )
    result = _configure_archive(tmp_path)
    assert result.returncode == 1
    assert "line 4 (origin=redacted, path=other, attributes=['priority:numeric', 'arch'])" in (
        result.stderr
    )
    assert all(value not in result.stderr for value in ("test-secret", "example.test", "private"))


def test_ci_ubuntu_archive_is_scoped_to_original_e2e_install_step() -> None:
    workflow = CI_WORKFLOW.read_text()
    step = workflow.split("      - name: Install Playwright Chromium\n", 1)[1].split(
        "      # The admin operator-path", 1
    )[0]
    assert "if: needs.classify.outputs.frontend_e2e_required == 'true'" in step
    assert "PLAYWRIGHT_BROWSERS_PATH: ${{ runner.temp }}/playwright-browsers" in step
    assert step.index("sudo python3 scripts/ci-configure-ubuntu-archive.py") < step.index(
        "pnpm --dir frontend exec playwright install --with-deps chromium"
    )
    assert workflow.count("sudo python3 scripts/ci-configure-ubuntu-archive.py") == 1


def test_ci_ubuntu_archive_missing_deb822_layout_fails(tmp_path: Path) -> None:
    # Legacy/unknown layouts must not be rewritten by a broad sources.list sed.
    legacy = tmp_path / "sources.list"
    legacy.write_text("deb http://azure.archive.ubuntu.com/ubuntu noble main\n")
    result = _configure_archive(tmp_path)
    assert result.returncode == 1
    assert legacy.read_text() == "deb http://azure.archive.ubuntu.com/ubuntu noble main\n"
    assert list(tmp_path.iterdir()) == [legacy]


def test_ci_change_classifier_is_fail_closed_without_paths() -> None:
    assert _classify() == {
        "deploy_required": "true",
        "authoritative_cve_required": "true",
        "static_terms_only": "false",
        "docs_only": "false",
        "frontend_only": "false",
        "frontend_required": "true",
        "frontend_backend_contracts_required": "false",
        "frontend_e2e_required": "true",
    }


def test_ci_change_classifier_selects_only_safe_documentation_paths() -> None:
    assert _classify(
        "AGENTS.md",
        "docs/m4-preview-development-v1.md",
        "deploy/OPS_PLAYBOOK.md",
    ) == {
        "deploy_required": "false",
        "authoritative_cve_required": "false",
        "static_terms_only": "false",
        "docs_only": "true",
        "frontend_only": "false",
        "frontend_required": "false",
        "frontend_backend_contracts_required": "false",
        "frontend_e2e_required": "false",
    }

    assert (
        _classify(
            "docs/m4-preview-development-v1.md",
            "tests/contract/test_ci_efficiency_contract.py",
        )["docs_only"]
        == "false"
    )


def test_ci_change_classifier_preserves_static_terms_and_runtime_boundaries() -> None:
    assert _classify("site/terms/index.html", "site/terms/styles.css") == {
        "deploy_required": "true",
        "authoritative_cve_required": "false",
        "static_terms_only": "true",
        "docs_only": "false",
        "frontend_only": "false",
        "frontend_required": "false",
        "frontend_backend_contracts_required": "false",
        "frontend_e2e_required": "false",
    }

    assert _classify("app/main.py") == {
        "deploy_required": "true",
        "authoritative_cve_required": "true",
        "static_terms_only": "false",
        "docs_only": "false",
        "frontend_only": "false",
        "frontend_required": "false",
        "frontend_backend_contracts_required": "false",
        "frontend_e2e_required": "false",
    }
    assert _classify(".github/workflows/ci.yml") == {
        "deploy_required": "true",
        "authoritative_cve_required": "true",
        "static_terms_only": "false",
        "docs_only": "false",
        "frontend_only": "false",
        "frontend_required": "true",
        "frontend_backend_contracts_required": "false",
        "frontend_e2e_required": "true",
    }


def test_ci_change_classifier_selects_only_frontend_tree_changes() -> None:
    assert (
        _classify(
            "frontend/src/app/admin/ai-resources/page.tsx",
            "frontend/tests/admin-ai-resources.test.tsx",
        )["frontend_only"]
        == "true"
    )
    assert (
        _classify(
            "frontend/src/app/admin/ai-resources/page.tsx",
            "app/main.py",
        )["frontend_only"]
        == "false"
    )
    assert (
        _classify(
            "frontend/src/app/admin/ai-resources/page.tsx",
            "pnpm-lock.yaml",
        )["frontend_only"]
        == "false"
    )
    assert _classify(".github/workflows/ci.yml")["frontend_only"] == "false"


def test_ci_change_classifier_runs_frontend_only_for_changed_frontend_seams() -> None:
    assert _classify("app/domain/sites.py")["frontend_required"] == "false"
    assert _classify("deploy/deploy-to-ssh-host.sh")["frontend_required"] == "false"
    assert _classify("tests/api/test_sites.py")["frontend_required"] == "false"
    assert _classify("frontend/src/app/portal/page.tsx")["frontend_required"] == "true"
    assert _classify("package.json")["frontend_required"] == "true"
    assert _classify("pnpm-lock.yaml")["frontend_required"] == "true"
    assert _classify("pnpm-workspace.yaml")["frontend_required"] == "true"
    assert _classify(".github/workflows/ci.yml")["frontend_required"] == "true"
    assert _classify("scripts/classify-ci-changes.sh")["frontend_required"] == "true"
    assert _classify("scripts/report-release-timing.py")["frontend_required"] == "false"
    assert _classify("scripts/check-release-policy.sh")["frontend_required"] == "false"
    assert _classify("scripts/check-cloud-frontend-scope.js")["frontend_required"] == "true"
    assert _classify("unknown-shared-tooling.toml")["frontend_required"] == "true"


def test_ci_change_classifier_keeps_cross_layer_frontend_contracts() -> None:
    for path in (
        "app/domain/commercial/mixins/_account_mixin.py",
        "app/domain/commercial/mixins/_admin_mixin.py",
    ):
        classification = _classify(path)
        assert classification["frontend_required"] == "false"
        assert classification["frontend_backend_contracts_required"] == "true"

    assert _classify("app/domain/sites.py")["frontend_backend_contracts_required"] == "false"


def test_codeql_runs_for_master_and_production_pull_requests() -> None:
    workflow = CODEQL_WORKFLOW.read_text(encoding="utf-8")

    assert "push:\n    branches: [master, production]" in workflow
    assert "pull_request:\n    branches: [master, production]" in workflow


def test_production_push_reuses_tree_bound_production_pr_ci_evidence() -> None:
    workflow = CI_WORKFLOW.read_text(encoding="utf-8")
    evidence_script = PRODUCTION_CI_EVIDENCE.read_text(encoding="utf-8")
    production_push_guard = "github.event_name != 'push' || github.ref != 'refs/heads/production'"

    assert "production-promotion-evidence:" in workflow
    assert "production-pr-base-precheck:" in workflow
    assert "PRODUCTION_PR_BASE_RESULT" in workflow
    assert "GITHUB_BASE_REF: ${{ github.base_ref }}" in workflow
    assert "production PR base precheck did not pass" in workflow
    assert "run: python3 scripts/check-authoritative-cve-ranges.py" in workflow
    assert "run: python3 scripts/check-dockerfile-copy-contract.py" in workflow
    assert "run: pnpm run check:authoritative-cve-ranges" not in workflow
    assert "run: pnpm run check:dockerfile-copy-contract" not in workflow
    assert "Verify production PR base, head, and approval contract" in workflow
    assert "Production PR CI evidence" in workflow
    assert "commits/${GITHUB_SHA}/pulls" in workflow
    assert "gh api graphql" in workflow
    assert "associatedPullRequests" in workflow
    assert "headRefOid" in workflow
    assert "associated-pulls-graphql-api" in workflow
    assert "associated-pulls-graphql-shape" in workflow
    assert "production-pr-ci-evidence-${pr_number}-${pr_head_sha}" in workflow
    assert "python3 scripts/production-ci-evidence.py verify" in workflow
    assert 'PRODUCTION_EVIDENCE_MAX_ATTEMPTS: "5"' in workflow
    assert 'PRODUCTION_EVIDENCE_MAX_EXTERNAL_FAILURES: "2"' in workflow
    assert 'PRODUCTION_EVIDENCE_RETRY_DELAY_SECONDS: "10"' in workflow
    assert "for ((attempt = 1; attempt <= PRODUCTION_EVIDENCE_MAX_ATTEMPTS; attempt++))" in workflow
    assert 'sleep "${PRODUCTION_EVIDENCE_RETRY_DELAY_SECONDS}"' in workflow
    assert "production PR CI evidence artifact is not visible" in workflow
    assert "consecutive times with signature" in workflow
    assert "Downloaded production PR CI evidence failed identity" in workflow
    assert "production commit tree does not match the tree tested" in evidence_script
    assert "exactly one merged same-repository production PR" in evidence_script
    assert workflow.count(production_push_guard) >= 8
    production_bundle_needs = (
        "needs: [authoritative-cve-precheck, dockerfile-copy-precheck, "
        "production-release-plan, production-promotion-evidence]"
    )
    assert production_bundle_needs in workflow
    assert "Create production PR CI evidence receipt" in workflow
    assert "Upload production PR CI evidence receipt" in workflow
    assert "production-pr-ci-evidence-${{ github.event.pull_request.number }}" in workflow
    assert "REQUIRES_FULL_BACKEND" in workflow
    assert '--full-backend "${full_backend}"' in workflow
    cna_job_header = (
        "authoritative-cve-precheck:\n"
        "    name: Authoritative CVE range precheck\n"
        "    needs: [classify]"
    )
    assert cna_job_header in workflow
    assert "github.base_ref == 'production'" in workflow
    assert "needs.classify.outputs.authoritative_cve_required == 'true'" in workflow
    assert (
        "AUTHORITATIVE_CVE_REQUIRED: "
        "${{ needs.classify.outputs.authoritative_cve_required }}" in workflow
    )
    assert "CLASSIFY_RESULT: ${{ needs.classify.result }}" in workflow
    classifier_failure_guard = 'if [ "${CLASSIFY_RESULT}" != "success" ]; then'
    assert classifier_failure_guard in workflow
    assert "CI change classification did not pass" in workflow
    assert workflow.index(classifier_failure_guard) < workflow.index(
        'if [ "${GITHUB_REF}" = "refs/heads/production" ]'
    )
    assert "authoritative CVE precheck should be skipped for non-release changes" in workflow


def test_production_push_creates_exact_release_plan_evidence() -> None:
    workflow = CI_WORKFLOW.read_text(encoding="utf-8")
    release_plan = PRODUCTION_RELEASE_PLAN.read_text(encoding="utf-8")

    assert "production-release-plan:" in workflow
    assert "Create exact production release plan" in workflow
    assert "scripts/resolve-production-deployed-baseline.py" in workflow
    release_job = workflow.split("  production-release-plan:", 1)[1].split(
        "  production-promotion-evidence:", 1
    )[0]
    assert "BEFORE_SHA" not in release_job
    assert 'git merge-base --is-ancestor "${base_sha}" "${GITHUB_SHA}"' in workflow
    assert "git diff --no-renames --name-only --diff-filter=ACMRD" in workflow
    assert '"${base_sha}" "${GITHUB_SHA}"' in workflow
    assert '"${base_sha}...${GITHUB_SHA}"' not in workflow
    assert "production-release-plan-${{ github.sha }}" in workflow
    assert "Download exact production release plan" in workflow
    assert "${{ runner.temp }}/production-release-plan" in workflow
    assert "release_action: ${{ steps.release_plan.outputs.action }}" in workflow
    assert "python3 scripts/resolve-production-release-action.py" in workflow
    assert "needs.production-release-plan.outputs.release_action == 'runtime'" in workflow
    assert "no_deploy|static)" in workflow
    assert "NPCINK_CLOUD_RELEASE_BUNDLE_SCHEMA_VERSION" in workflow
    assert "NPCINK_CLOUD_PRODUCTION_RELEASE_PLAN_FILE" in workflow
    assert "python3 scripts/production-release-plan.py" in workflow
    assert "PRODUCTION_RELEASE_PLAN_RESULT" in workflow
    assert "npcink.production_release_plan.v2" in release_plan
    assert '"head_tree"' in release_plan
    assert '"backend_image_required"' in release_plan
    assert '"migration_required"' in release_plan
    assert "Resolve exact application image fingerprints" in workflow
    assert "production-application-image-v1-linux-amd64-api-" in workflow
    assert "production-application-image-v1-linux-amd64-frontend-" in workflow
    assert "NPCINK_CLOUD_IMAGE_PLATFORM: linux/amd64" in workflow
    assert "steps.build_bundle.outputs.api_cache_save == 'true'" in workflow
    assert "steps.build_bundle.outputs.frontend_cache_save == 'true'" in workflow


def test_ci_change_classifier_selects_only_relevant_frontend_e2e_paths() -> None:
    for path in (
        "frontend/src/app/portal/page.tsx",
        "frontend/tests/e2e/admin-operator-path.spec.ts",
        "frontend/playwright.config.ts",
        "package.json",
        "pnpm-lock.yaml",
        "scripts/run-cloud-frontend-playwright.js",
    ):
        assert _classify(path)["frontend_e2e_required"] == "true"

    assert _classify("app/api/routes/service.py")["frontend_e2e_required"] == "false"
    assert _classify("tests/api/test_service_routes.py")["frontend_e2e_required"] == "false"
    assert _classify("docs/portal-boundary.md")["frontend_e2e_required"] == "false"


def test_ci_change_classifier_scopes_online_cna_checks_to_release_image_seams() -> None:
    for path in (
        ".github/workflows/ci.yml",
        ".github/workflows/deploy-production.yml",
        "Dockerfile",
        ".dockerignore",
        "README.md",
        "alembic.ini",
        "app/api/routes/health.py",
        "frontend/Dockerfile",
        "docker-compose.prod.yml",
        "Makefile",
        "deploy/bundle-images.sh",
        "deploy/wait-for-install.sh",
        "deploy/image-lock/production-images.json",
        "pyproject.toml",
        "uv.lock",
        "ci/pytest-backend-durations.json",
        "migrations/versions/0069_example.py",
        "app/core/config.py",
        "app/core/db.py",
        "app/core/models.py",
        "app/api/auth.py",
        "scripts/classify-ci-changes.sh",
        "scripts/check-authoritative-cve-ranges.py",
        "scripts/check-first-install-cve-gate.py",
        "scripts/check-pr-backend-gate.sh",
        "scripts/check-release-policy.sh",
        "scripts/production-application-image-inputs.py",
        "scripts/production-image-supply.py",
        "scripts/production-python-extras-smoke.sh",
        "scripts/production-release-plan.py",
        "scripts/live-site-runtime-smoke.py",
        "scripts/release-readiness-summary.py",
        "scripts/resolve-production-release-action.py",
        "scripts/scan-production-images.sh",
        "scripts/verify-production-images.sh",
        "scripts/verify-production-python-lock.py",
        "scripts/verify-release-bundle-manifest.py",
        "tests/conftest.py",
        "tests/fixtures/runtime.py",
    ):
        assert _classify(path)["authoritative_cve_required"] == "true"

    for path in (
        "frontend/src/app/page.tsx",
        "tests/api/test_health.py",
    ):
        assert _classify(path)["authoritative_cve_required"] == "false"


def test_docs_only_scripts_and_workflow_are_fail_closed() -> None:
    subprocess.run(["bash", "-n", str(CLASSIFIER)], cwd=ROOT, check=True)
    subprocess.run(["bash", "-n", str(DOCS_GATE)], cwd=ROOT, check=True)

    docs_gate = DOCS_GATE.read_text(encoding="utf-8")
    workflow = CI_WORKFLOW.read_text(encoding="utf-8")

    assert "git -C" in docs_gate
    assert "mapfile" not in docs_gate
    assert 'changed_files+=("${changed_file}")' in docs_gate
    assert "--diff-filter=ACMRD" in docs_gate
    assert "diff --check" in docs_gate
    assert "check-release-policy.sh" in docs_gate
    assert "NPCINK_CLOUD_RELEASE_POLICY_COMPOSE_GUARD=skip" in docs_gate
    assert "docs_only=true" in docs_gate
    assert "received a non-documentation change" in docs_gate

    assert "docs_only: ${{ steps.changed.outputs.docs_only }}" in workflow
    assert "frontend_only: ${{ steps.changed.outputs.frontend_only }}" in workflow
    assert "frontend_required: ${{ steps.changed.outputs.frontend_required }}" in workflow
    assert (
        "frontend_backend_contracts_required: "
        "${{ steps.changed.outputs.frontend_backend_contracts_required }}" in workflow
    )
    assert "frontend_e2e_required: ${{ steps.changed.outputs.frontend_e2e_required }}" in workflow
    assert (
        "specialized_quality_required: "
        "${{ steps.changed.outputs.specialized_quality_required }}" in workflow
    )
    assert workflow.count("--diff-filter=ACMRD") == 4
    assert "bash scripts/classify-ci-changes.sh" in workflow
    assert "bash scripts/check-docs-only.sh" in workflow
    assert (
        "NPCINK_CLOUD_RELEASE_POLICY_COMPOSE_GUARD=skip bash scripts/check-release-policy.sh"
        in workflow
    )
    assert "specialized-quality:" in workflow
    assert "python3 scripts/check_changed.py" in workflow
    assert "--specialized-only" in workflow
    assert "specialized changed-domain quality gates did not pass" in workflow
    assert "specialized changed-domain quality gates must stay PR-only" in workflow
    assert "Unchanged frontend acknowledgement" in workflow
    frontend_gate_condition = (
        "github.event_name != 'pull_request' || github.base_ref == 'production' || "
        "needs.classify.outputs.frontend_required == 'true'"
    )
    assert workflow.count(frontend_gate_condition) == 8
    assert (
        workflow.count("needs.classify.outputs.frontend_backend_contracts_required == 'true'") == 4
    )
    assert "Backend-owned frontend contracts" in workflow
    assert "node frontend/tests/unit/admin-accounts-queue-v2-contract.mjs" in workflow
    assert "node frontend/tests/unit/admin-coverage-workspace-contract.mjs" in workflow
    assert (
        "github.event_name == 'pull_request' && github.base_ref != 'production' && "
        "needs.classify.outputs.frontend_required != 'true' && "
        "needs.classify.outputs.frontend_backend_contracts_required != 'true'"
    ) in workflow
    assert (
        "python dependency audit should be skipped for docs-only or frontend-only changes"
        in workflow
    )
    assert "targeted backend gate should be skipped for frontend-only changes" in workflow
    assert "Select frontend-only backend gate" in workflow
    assert "pnpm --dir frontend exec playwright install --with-deps chromium" in workflow
    assert "node scripts/run-cloud-frontend-playwright.js" in workflow
    assert "tests/e2e/admin-operator-path.spec.ts" in workflow
    assert "tests/e2e/portal-workspace-path.spec.ts" in workflow
    assert (
        "portal workspace interaction path|Alipay return polls|"
        "account projections remain available|account-level support stays available"
    ) in workflow
    for name, condition in (
        ("Read-only observation paths", "=="),
        ("Critical frontend paths", "!="),
        ("TOTP activation contracts and compiled BFF", "!="),
    ):
        step = workflow.split(f"- name: {name}\n", 1)[1].split("- name:", 1)[0]
        assert "PLAYWRIGHT_BROWSERS_PATH: ${{ runner.temp }}/playwright-browsers" in step
        assert (
            "if: needs.classify.outputs.frontend_e2e_required == 'true' && "
            f"needs.classify.outputs.observation_only {condition} 'true'"
        ) in step


def test_observation_pr_scope(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("EVENT_NAME", "pull_request")
    monkeypatch.setenv("GITHUB_BASE_REF", "master")
    page = "frontend/src/app/admin/media-observability/page.tsx"
    docs = "docs/admin-information-hierarchy-implementation-ledger.md"
    result = _classify(page, docs, "AGENTS.md")
    assert result["frontend_only"] == result["frontend_with_docs"] == "true"
    assert result["observation_only"] == result["frontend_e2e_required"] == "true"
    assert _classify(docs)["frontend_only"] == "false"
    for path in (
        "frontend/src/app/portal/page.tsx",
        "frontend/src/app/admin/layout.tsx",
        "frontend/src/app/admin/accounts/page.tsx",
        "frontend/src/lib/i18n.ts",
        "frontend/tests/e2e/helpers/admin-operator-fixture.ts",
        "frontend/package.json",
        "app/api/auth.py",
        "migrations/versions/change.py",
        "unknown",
    ):
        mixed = _classify(page, docs, path)
        assert mixed.get("observation_only") != "true"
        if not path.startswith("frontend/src/") and not path.startswith("frontend/tests/"):
            assert mixed["frontend_only"] == "false"

    # Check real Git hunks without depending on repository history or a network fetch.
    def git(*args: str) -> str:
        return subprocess.check_output(["git", *args], cwd=tmp_path, text=True).strip()

    git("init", "-q")
    dictionary = "frontend/src/lib/i18n.ts"
    file = tmp_path / dictionary
    file.parent.mkdir(parents=True)
    monkeypatch.setenv("GIT_DIR", str(tmp_path / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(tmp_path))
    for key in ("media_obs.old", "vector_obs.new", "portal.fee"):
        file.write_text(f"    'admin.{key}': 'label',\n")
        git("add", dictionary)
        git(
            "-c",
            "commit.gpgSign=false",
            "-c",
            "user.name=CI",
            "-c",
            "user.email=ci@example.org",
            "commit",
            "-qm",
            key,
        )
        if key == "media_obs.old":
            monkeypatch.setenv("BASE_SHA", git("rev-parse", "HEAD"))
            continue
        monkeypatch.setenv("HEAD_SHA", git("rev-parse", "HEAD"))
        narrow = _classify(page, dictionary).get("observation_only") == "true"
        assert narrow == (key == "vector_obs.new")

    monkeypatch.setenv("NPCINK_CLOUD_CI_BASE_SHA", git("rev-parse", "HEAD^"))
    rejected = subprocess.run(["/bin/bash", str(DOCS_GATE)], capture_output=True, text=True)
    assert rejected.returncode and "non-documentation change" in rejected.stderr

    for event, base in (("push", "master"), ("pull_request", "production")):
        monkeypatch.setenv("EVENT_NAME", event)
        monkeypatch.setenv("GITHUB_BASE_REF", base)
        result = _classify(page, docs)
        assert result.get("observation_only") != "true"
        assert result["frontend_only"] == "false"


def test_critical_frontend_paths_run_admin_operator_spec_without_title_filter() -> None:
    workflow = CI_WORKFLOW.read_text(encoding="utf-8")
    section = workflow.split("Critical frontend paths", 1)[1]
    admin_lines = [
        line.strip()
        for line in section.splitlines()
        if "tests/e2e/admin-operator-path.spec.ts" in line
    ]
    assert admin_lines, "the critical e2e lane must invoke the admin operator-path spec"
    # The admin operator-path spec runs in full. A --grep title filter on this
    # invocation hid return-context link drift from CI for seven weeks until
    # #1020 aligned the assertions.
    assert all("--grep" not in line for line in admin_lines)


def test_portal_workspace_critical_grep_alternatives_match_real_test_titles() -> None:
    workflow = CI_WORKFLOW.read_text(encoding="utf-8")
    grep_lines = [
        line for line in workflow.splitlines() if "portal workspace interaction path|" in line
    ]
    assert grep_lines, "the portal workspace spec must stay behind a title grep"
    pattern_match = re.search(r"'([^']*portal workspace interaction path[^']*)'", grep_lines[0])
    assert pattern_match is not None
    spec = (ROOT / "frontend" / "tests" / "e2e" / "portal-workspace-path.spec.ts").read_text(
        encoding="utf-8"
    )
    titles = re.findall(r"^test\('([^']+)'", spec, re.MULTILINE)
    for alternative in pattern_match.group(1).split("|"):
        assert any(alternative in title for title in titles), (
            f"portal critical grep alternative {alternative!r} matches no test title"
        )


def test_portal_quota_recovery_runs_without_a_title_filter() -> None:
    workflow = CI_WORKFLOW.read_text(encoding="utf-8")
    section = workflow.split("Critical frontend paths", 1)[1].split("- name:", 1)[0]
    quota_lines = [
        line for line in section.splitlines() if "tests/e2e/portal-quota-recovery.spec.ts" in line
    ]
    assert quota_lines, "quota boundary regressions must run in frontend CI"
    assert all("--grep" not in line for line in quota_lines)


@pytest.mark.skipif(
    not (ROOT / ".git").exists(),
    reason="CI-only Git diff contract requires repository metadata omitted from M4 bundles",
)
def test_docs_only_gate_runs_fail_closed_with_system_bash() -> None:
    environment = os.environ.copy()
    # Use a deterministic empty diff, not the developer's current branch contents.
    environment["NPCINK_CLOUD_CI_BASE_SHA"] = "HEAD"
    environment["NPCINK_CLOUD_CI_HEAD_SHA"] = "HEAD"

    completed = subprocess.run(
        ["/bin/bash", str(DOCS_GATE)],
        cwd=ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )

    assert completed.returncode != 0
    assert "docs-only gate received no changed files" in completed.stderr
    assert "command not found" not in completed.stderr


def test_targeted_backend_gate_parallelizes_contracts_and_selects_impacted_tests() -> None:
    source = BACKEND_GATE.read_text(encoding="utf-8")
    selector = BACKEND_SELECTOR.read_text(encoding="utf-8")
    contract_selector = CONTRACT_SELECTOR.read_text(encoding="utf-8")
    workflow = CI_WORKFLOW.read_text(encoding="utf-8")

    assert 'pytest "${contract_tests[@]}" -q --durations=25' in source
    assert "--targeted-contract-shard" in source
    assert "--shards 3" in source
    assert "--collected-item-floor-seconds 1.0" in workflow
    assert "mapfile" not in source
    assert '$(<"${TMP_CONTRACTS}")' not in source
    assert source.count("--diff-filter=ACMRD") == 6
    # The targeted static lane must lint the whole repository with full ruff
    # rules; the changed-file correctness subset alone let style debt merge
    # unseen (#991) and block every later PR.
    targeted_static_body = source.split("run_targeted_static() {", 1)[1].split("}", 1)[0]
    assert ".venv/bin/ruff check ." in targeted_static_body
    assert source.count("--no-renames") == 6
    assert "--diff-filter=ACMR " not in source
    assert "select-pr-backend-tests.py" in source
    assert "select-pr-contract-tests.py" in source
    # service.py route changes must pull in the cross-module observation window
    # contract tests: #1012 widened the window limits, the impacted selection
    # missed these two files, and the deterministic failures only surfaced on
    # full master push runs (#1023).
    assert '"tests/api/test_admin_observation_windows.py"' in selector
    assert '"tests/api/test_plugin_event_history.py"' in selector
    service_mapping = selector.split('"app/api/routes/service.py"', 1)[1].split("),", 1)[0]
    assert "test_admin_observation_windows.py" in service_mapping
    assert "test_plugin_event_history.py" in service_mapping
    assert "selected contract lanes cover contract impacts" in source
    assert "GLOBAL_APP_SCAN_CONTRACTS" in contract_selector
    assert "non-ordinary backend path requires all contracts" in contract_selector
    assert "changed application source is missing or deleted" in contract_selector
    assert "ci/pytest-backend-durations.json" in source
    assert "load_node_duration_weights" in (ROOT / "scripts" / "select-pytest-shard.py").read_text(
        encoding="utf-8"
    )
    assert "discover_static_test_nodes" in (ROOT / "scripts" / "select-pytest-shard.py").read_text(
        encoding="utf-8"
    )
    assert '"app/api/routes/portal.py"' in selector
    assert '"tests/api/test_portal_routes.py"' in selector
    assert '"app/domain/customer_journey/service.py"' in selector
    assert '"tests/api/test_customer_journey_routes.py"' in selector
    assert "selecting all tests/api" in selector
    for lane in ("static", "contract-1", "contract-2", "contract-3", "impacted"):
        assert f"lane: {lane}" in workflow
    assert "matrix.needs_node" in workflow
    assert "backend-docs:" in workflow
    assert "docs-only backend gate did not pass" in workflow


def test_pytest_scheduler_changes_force_the_complete_backend_gate() -> None:
    source = BACKEND_GATE.read_text(encoding="utf-8")

    assert (
        ".github/workflows/ci.yml|ci/pytest-backend-durations.json|"
        "scripts/select-pytest-shard.py|tests/conftest.py" in source
    )


def test_production_promotion_pr_forces_the_complete_backend_gate(
    tmp_path: Path,
) -> None:
    workflow = CI_WORKFLOW.read_text(encoding="utf-8")
    github_output = tmp_path / "github-output"
    environment = {
        **os.environ,
        "GITHUB_EVENT_NAME": "pull_request",
        "GITHUB_BASE_REF": "production",
        "GITHUB_OUTPUT": str(github_output),
    }

    completed = subprocess.run(
        ["bash", str(BACKEND_GATE), "--classify-only"],
        cwd=ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=True,
    )

    assert "Production-promotion PR; full backend gate required." in completed.stdout
    assert "requires_full_backend=1" in completed.stdout
    assert github_output.read_text(encoding="utf-8") == "requires_full_backend=1\n"
    production_scope_condition = (
        "github.base_ref == 'production' || "
        "(needs.classify.outputs.docs_only != 'true' && "
        "needs.classify.outputs.frontend_only != 'true')"
    )
    assert workflow.count(production_scope_condition) == 2
    assert (
        "if: github.base_ref != 'production' && needs.classify.outputs.docs_only == 'true'"
    ) in workflow
    assert (
        "if: github.base_ref != 'production' && needs.classify.outputs.frontend_only == 'true'"
    ) in workflow
    assert (
        "needs.classify.outputs.docs_only == 'true' && "
        "needs['backend-scope'].outputs.requires_full_backend != '1'"
    ) in workflow


def test_pr_wait_command_monitors_checks_and_review_threads_together() -> None:
    waiter = PR_WAITER.read_text(encoding="utf-8")
    package = (ROOT / "package.json").read_text(encoding="utf-8")
    workflow_standard = (ROOT / "docs" / "single-session-ai-workflow-standard-v1.md").read_text(
        encoding="utf-8"
    )

    assert "reviewThreads(first:100)" in waiter
    assert 'readiness.state == "review_required"' in waiter
    assert "settle-polls" in waiter
    assert '"pr:wait": "python3 scripts/wait-pr-readiness.py"' in package
    assert "pnpm run pr:wait -- --pr <number>" in workflow_standard


def test_pytest_weight_refresh_is_reproducible_and_fail_closed(
    tmp_path: Path,
) -> None:
    subprocess.run(["bash", "-n", str(WEIGHT_REFRESH)], cwd=ROOT, check=True)
    dirname_binary = shutil.which("dirname")
    assert dirname_binary is not None
    (tmp_path / "dirname").symlink_to(dirname_binary)
    environment_without_gh = {
        **os.environ,
        "PATH": str(tmp_path),
    }
    help_result = subprocess.run(
        ["bash", str(WEIGHT_REFRESH), "--", "--help"],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=True,
    )
    too_few_result = subprocess.run(
        ["/bin/bash", str(WEIGHT_REFRESH), "--", "123"],
        cwd=ROOT,
        env=environment_without_gh,
        text=True,
        capture_output=True,
        check=False,
    )
    valid_args_without_gh_result = subprocess.run(
        ["/bin/bash", str(WEIGHT_REFRESH), "--", "123", "456", "789"],
        cwd=ROOT,
        env=environment_without_gh,
        text=True,
        capture_output=True,
        check=False,
    )
    source = WEIGHT_REFRESH.read_text(encoding="utf-8")
    package = (ROOT / "package.json").read_text(encoding="utf-8")

    assert "ci:pytest:weights:refresh" in help_result.stdout
    assert too_few_result.returncode == 2
    assert "at least 3 run ids are required" in too_few_result.stderr
    assert valid_args_without_gh_result.returncode == 1
    assert "GitHub CLI (gh) is required" in valid_args_without_gh_result.stderr
    assert "EXPECTED_SHARDS=4" in source
    assert "MINIMUM_RUNS=3" in source
    assert "gh run download" in source
    assert "validate_master_run" in source
    assert "success\\tpush\\tmaster" in source
    assert "--recent-master" in source
    assert "--event push" in source
    assert "--status success" in source
    assert "pytest-backend-timing-shard-*" in source
    assert "write-pytest-duration-weights.py" in source
    assert "expected ${EXPECTED_SHARDS} pytest shard reports" in source
    assert "--aggregation mean-plus-stddev" in source
    assert 'mv "${OUTPUT_TEMP}" "${ROOT_DIR}/ci/pytest-backend-durations.json"' in source
    assert '"ci:pytest:weights:refresh"' in package


def test_pytest_balance_observability_is_advisory_and_uses_complete_artifacts() -> None:
    workflow = CI_WORKFLOW.read_text(encoding="utf-8")
    report = BALANCE_REPORT.read_text(encoding="utf-8")

    assert "Summarize pytest shard balance" in workflow
    assert "gh run download" in workflow
    assert "report-pytest-shard-balance.py" in workflow
    assert "Pytest shard balance summary was unavailable" in workflow
    assert "::warning title=Pytest shard balance drift::" in report
    assert "actual_max_min_ratio" in report
    assert "file_drift_seconds" in report


def test_changed_code_coverage_reuses_shards_and_remains_advisory() -> None:
    workflow = CI_WORKFLOW.read_text(encoding="utf-8")
    report = CHANGED_COVERAGE_REPORT.read_text(encoding="utf-8")

    assert workflow.count("pytest-backend-coverage-shard-${{ matrix.shard }}") == 1
    assert 'git diff --name-only --diff-filter=ACMR "${BASE_SHA}...${HEAD_SHA}"' in workflow
    assert '--include="${coverage_include_arg}"' in workflow
    assert 'coverage_include_paths=("app/__init__.py" "${changed_app_files[@]}")' in workflow
    assert 'if [ "${#changed_app_files[@]}" -gt 0 ]' in workflow
    assert "coverage combine" in workflow
    assert '--coverage-data "${combine_dir}/.coverage"' in workflow
    assert "report-changed-code-coverage.py" in workflow
    assert "changed-code-coverage.json" in workflow
    assert "changed-code-coverage.md" in workflow
    assert "expected 4 backend coverage shard files" in workflow
    assert "github.event_name == 'pull_request'" in workflow
    assert "HEAD_SHA: ${{ github.sha }}" in workflow
    assert "--fail-under" not in workflow
    assert '"advisory": True' in report
    assert '"threshold": None' in report
    assert '"scope": "app/**/*.py"' in report
    assert "does not block merging" in report


def test_window_capability_owners_select_frontend_contracts_without_browser_lane() -> None:
    registry = json.loads(
        (ROOT / "frontend/src/features/admin/observability/window-capabilities.json").read_text()
    )
    owners = {entry["runtimeSource"] for entry in registry.values()}
    owners.update({"app/api/routes/service.py", "scripts/check-admin-window-capabilities.py"})
    for path in sorted(owners):
        result = _classify(path)
        assert result["frontend_backend_contracts_required"] == "true"
        assert result["frontend_e2e_required"] == "false"
    assert "python3 scripts/check-admin-window-capabilities.py" in CI_WORKFLOW.read_text()


def test_navigation_and_route_matrix_are_executed_without_title_filters_in_ci() -> None:
    section = CI_WORKFLOW.read_text().split("Critical frontend paths", 1)[1]
    for spec in ("admin-navigation.spec.ts", "admin-acceptance-matrix.spec.ts"):
        lines = [line for line in section.splitlines() if f"tests/e2e/{spec}" in line]
        assert lines and all("--grep" not in line for line in lines)
        assert _classify(f"frontend/tests/e2e/{spec}")["frontend_e2e_required"] == "true"


def test_manifest_visual_selection_paths_are_executed() -> None:
    section = CI_WORKFLOW.read_text().split("Critical frontend paths", 1)[1]
    assert "node scripts/run-admin-visual-checks.mjs --ci-changed" in section
    for path in ("scripts/admin-visual-plan.mjs", "scripts/run-admin-visual-checks.mjs"):
        assert _classify(path)["frontend_e2e_required"] == "true"


def test_totp_activation_contract_runs_after_build_with_private_artifacts() -> None:
    workflow = CI_WORKFLOW.read_text(encoding="utf-8")
    section = workflow.split("- name: TOTP activation contracts and compiled BFF", 1)[1].split(
        "- name:", 1
    )[0]
    assert "if: needs.classify.outputs.frontend_e2e_required == 'true'" in section
    assert "PLAYWRIGHT_NO_COPY_PROMPT: '1'" in section
    bff = section.index("node frontend/tests/compiled/portal-totp-bff.mjs")
    browser = section.index(
        "tests/e2e/portal-totp-activation.spec.ts --grep '@contract' --retries=0 --workers=1"
    )
    assert browser < bff
    assert "pnpm --dir frontend run build" not in section
    config = (ROOT / "frontend/playwright.config.ts").read_text(encoding="utf-8")
    assert "`pnpm run build &&" in config
    assert "reuseExistingServer: false" in config


@pytest.mark.parametrize(
    "changed",
    [
        "frontend/tests/compiled/portal-totp-bff.mjs",
        "frontend/tests/e2e/portal-totp-activation.spec.ts",
        "app/api/main.py",
        "app/api/routes/portal_totp.py",
    ],
)
def test_totp_public_composition_selects_actual_frontend_lane(changed: str) -> None:
    result = _classify(changed)
    assert result["frontend_required"] == "true"
    assert result["frontend_e2e_required"] == "true"
    assert result["docs_only"] == "false"


def test_complete_backend_shards_cover_real_collection(monkeypatch: pytest.MonkeyPatch) -> None:
    roots = ["tests/core", "tests/api", "tests/contract", "tests/domain", "tests/workers"]
    workflow = CI_WORKFLOW.read_text()
    gate = BACKEND_GATE.read_text()
    assert " ".join(roots) in workflow
    assert " ".join(roots) in gate
    scheduler = runpy.run_path(str(ROOT / "scripts/select-pytest-shard.py"))
    monkeypatch.chdir(ROOT)
    files = scheduler["discover_test_files"]([Path(root) for root in roots])
    shards = scheduler["assign_files"](files, {}, 4)
    selectors = [selector for shard in shards for selector in shard.selectors]
    assert len(selectors) == len(set(selectors))
    assert set(selectors) == {path.as_posix() for path in files}
    collected = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", *roots],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    nodes = [
        line.split("::", 1)[0]
        for line in collected.stdout.splitlines()
        if line.startswith("tests/") and "::" in line
    ]
    assert nodes
    assert set(nodes) <= set(selectors)
    assert any(path.startswith("tests/core/") for path in nodes)
    assert any(path.startswith("tests/workers/") for path in nodes)


@pytest.mark.parametrize(
    "source, suite",
    [
        ("app/core/secrets.py", "tests/core"),
        ("app/workers/runtime_queue.py", "tests/workers"),
        ("tests/workers/test_runtime_queue_worker_schedule.py", "tests/workers"),
    ],
)
def test_core_and_worker_changes_select_executable_tests(source: str, suite: str) -> None:
    selected = subprocess.run(
        [sys.executable, str(BACKEND_SELECTOR), source],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    assert selected and any(path.startswith(suite + "/") for path in selected)
    assert all((ROOT / path).is_file() for path in selected)


def test_critical_build_reuse_is_step_local_and_checks_identity() -> None:
    workflow = CI_WORKFLOW.read_text()
    critical = workflow.split("- name: Critical frontend paths", 1)[1].split("- name:", 1)[0]
    marker = "export NPCINK_CLOUD_CI_BUILD_ID="
    assert workflow.count("NPCINK_CLOUD_CI_BUILD_ID") == 1
    assert (
        critical.index("admin-operator-path.spec.ts")
        < critical.index("cat frontend/.next/BUILD_ID")
        < critical.index('test -n "$build_id"')
        < critical.index(marker)
        < critical.index("run-admin-visual-checks.mjs")
        < critical.index("portal-workspace-path.spec.ts")
    )
    config = (ROOT / "frontend/playwright.config.ts").read_text()
    assert "process.env.CI && process.env.NPCINK_CLOUD_CI_BUILD_ID" in config
    expected = (
        'test "$(cat .next/standalone/frontend/.next/BUILD_ID)"'
        ' = "$NPCINK_CLOUD_CI_BUILD_ID" &&'
    )
    assert expected in config


def test_frontend_dependency_preflight_replays_checked_out_inputs(monkeypatch, capsys) -> None:
    import textwrap

    frontend = CI_WORKFLOW.read_text().split("\n  frontend:\n", 1)[1]
    step = frontend.split("- name: Check reviewed 119 frontend inputs", 1)[1].split("- name:", 1)[0]
    assert frontend.index(step) < frontend.index("- name: Setup pnpm")
    assert "github.event_name == 'pull_request'" in step
    assert "github.base_ref != 'production'" in step
    code = textwrap.dedent(step.split("python3 - <<'PY'\n", 1)[1].split("\n          PY", 1)[0])
    from scripts import cloud119

    inputs = {f"HEAD:{path}": (ROOT / path).read_bytes() for path in cloud119.FRONTEND_INPUTS}
    monkeypatch.setattr(cloud119, "git", lambda cmd, spec: inputs[spec])
    exec(code, {})
    assert not capsys.readouterr().out
    inputs["HEAD:pnpm-lock.yaml"] += b"\n# changed\n"
    with pytest.raises(SystemExit) as error:
        exec(code, {})
    assert error.value.code == 1
    assert "::error::" in capsys.readouterr().out
