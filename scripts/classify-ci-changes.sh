#!/usr/bin/env bash
set -euo pipefail

if [ "${1:-}" = "--production-image-scan" ]; then
	shift
	# Only recognized feature, test, and documentation paths may defer the
	# production API scan. New build/release inputs default to the strict lane.
	if [ "$#" -eq 0 ]; then
		printf '%s\n' true
		exit 0
	fi
	for changed_file in "$@"; do
		case "${changed_file}" in
			Dockerfile*|*/Dockerfile*|*.dockerignore|*/docker-compose*|*/compose*.y*ml|*/pyproject.toml|*/uv.lock|*/requirements*.txt|*/package.json|*/pnpm-lock.yaml|*/pnpm-workspace.yaml|*/package-lock.json|*/yarn.lock|*/.npmrc|*/.pnpmfile.*)
				;;
			app/*|migrations/*|tests/*|frontend/src/*|frontend/public/*|frontend/tests/*|site/terms/*|docs/*.md|deploy/*.md|.github/*.md|README.md|AGENTS.md|CONTRIBUTING.md|SECURITY.md)
				continue
				;;
		esac
		printf '%s\n' true
		exit 0
	done
	printf '%s\n' false
	exit 0
fi

if [ "$#" -eq 0 ]; then
	printf '%s\n' \
		'deploy_required=true' \
		'authoritative_cve_required=true' \
		'static_terms_only=false' \
		'docs_only=false' \
		'frontend_only=false' \
		'frontend_required=true' \
		'frontend_backend_contracts_required=false' \
		'frontend_e2e_required=true'
	exit 0
fi

deploy_required=false
authoritative_cve_required=false
static_terms_only=true
docs_only=true
frontend_only=true
observation_only=true
has_observation_source=false
has_markdown=false
source_or_tests=true
frontend_required=false
frontend_backend_contracts_required=false
frontend_e2e_required=false

# The dictionary is shared. Accept only literal observation entries; code,
# other keys, missing revisions and unreadable diffs select the broad lane.
observation_labels_only() {
	[[ ${BASE_SHA:-} =~ ^[0-9a-f]{40}$ && ${HEAD_SHA:-} =~ ^[0-9a-f]{40}$ ]] || return 1
	git diff --no-ext-diff --no-textconv -U0 "${BASE_SHA}...${HEAD_SHA}" -- frontend/src/lib/i18n.ts |
		python3 -c 'import re, sys
lines = [line for line in sys.stdin if line.startswith(("+", "-"))]
entry = re.compile(r"[+-] +\x27admin\.(media_obs|vector_obs)\.\w+\x27: \x27[^\x27\\]*\x27,\n")
sys.exit(not (len(lines) > 2 and all(map(entry.fullmatch, lines[2:]))))'
}

for changed_file in "$@"; do
	case "${changed_file}" in
		.github/workflows/ci.yml|.github/workflows/deploy-production.yml|Dockerfile*|*/Dockerfile*|docker-compose*.yml|Makefile|deploy/*.sh|deploy/image-lock/*|pyproject.toml|uv.lock|ci/pytest-backend-durations.json|migrations/*|migrations/**/*|app/core/config.py|app/core/db.py|app/core/models.py|app/api/auth.py|scripts/classify-ci-changes.sh|scripts/check-authoritative-cve-ranges.py|scripts/check-first-install-cve-gate.py|scripts/check-pr-backend-gate.sh|scripts/check-release-policy.sh|scripts/production-*|scripts/release-readiness-summary.py|scripts/resolve-production-*|scripts/scan-production-*|scripts/verify-production-*|scripts/verify-release-*|tests/conftest.py|tests/fixtures/*|tests/contract/test_container_image_supply_contract.py|tests/contract/test_exact_release_bundle_contract.py|tests/contract/test_production_release_preflight_contract.py)
			authoritative_cve_required=true
			;;
	esac
	if [ "${authoritative_cve_required}" != "true" ] && python3 scripts/production-application-image-inputs.py \
		--matches-image-input api --path "${changed_file}"; then
		authoritative_cve_required=true
	fi

	case "${changed_file}" in
		app/domain/commercial/mixins/_account_mixin.py|app/domain/commercial/mixins/_admin_mixin.py|app/api/routes/service.py|app/domain/runtime/service.py|app/domain/observability/plugin_event_history.py|app/domain/observability/plugin_events.py|app/domain/media_derivatives/metrics.py|app/domain/site_knowledge/metrics.py|app/domain/observability/editor_assist_quality.py|app/domain/agent_feedback/service.py|scripts/check-admin-window-capabilities.py)
			frontend_backend_contracts_required=true
			;;
	esac

	case "${changed_file}" in
		frontend/src/app/admin/media-observability/page.tsx|frontend/src/app/admin/vector-observability/page.tsx|frontend/src/app/admin/troubleshooting/page.tsx)
			has_observation_source=true ;;
		frontend/src/features/admin/observability/ObservationIntervals.tsx|frontend/src/features/admin/observability/runtimeTelemetry.ts|frontend/src/features/admin/observability/telemetry-evidence.ts|frontend/src/features/admin/observability/vector-guidance.ts)
			has_observation_source=true ;;
		frontend/src/lib/i18n.ts)
			observation_labels_only || observation_only=false ;;
		frontend/tests/e2e/admin-media-observability-v2.spec.ts|frontend/tests/e2e/admin-vector-observability-v2.spec.ts|frontend/tests/e2e/admin-observation-correctness.spec.ts|frontend/tests/e2e/admin-observation-navigation.spec.ts|frontend/tests/e2e/admin-runtime-diagnostics-v2.spec.ts|frontend/tests/e2e/admin-diagnostic-evidence-validation.spec.ts|frontend/tests/unit/*.mjs|frontend/tests/vitest/*.test.ts) ;;
		frontend/src/*|frontend/tests/*) observation_only=false ;;
		frontend/*) observation_only=false; source_or_tests=false ;;
		docs/*.md|AGENTS.md|README.md) has_markdown=true ;;
		*) frontend_only=false; observation_only=false ;;
	esac

	case "${changed_file}" in
		.github/workflows/ci.yml|app/api/main.py|app/api/routes/portal_totp.py|frontend/*|package.json|pnpm-lock.yaml|pnpm-workspace.yaml|scripts/classify-ci-changes.sh|scripts/*.js|scripts/*.mjs|scripts/*.cjs)
			frontend_required=true
			;;
		.github/*|.github/**/*|app/*|app/**/*|deploy/*|deploy/**/*|docs/*|docs/**/*|migrations/*|migrations/**/*|site/terms/*|site/terms/**/*|tests/*|tests/**/*|scripts/*.py|scripts/*.sh|Dockerfile*|docker-compose*.yml|pyproject.toml|uv.lock|README.md|AGENTS.md|CONTRIBUTING.md|SECURITY.md)
			;;
		*)
			frontend_required=true
			;;
	esac

	case "${changed_file}" in
		.github/workflows/ci.yml|app/api/main.py|app/api/routes/portal_totp.py|frontend/*|package.json|pnpm-lock.yaml|scripts/classify-ci-changes.sh|scripts/run-cloud-frontend-playwright.js|scripts/admin-visual-plan.mjs|scripts/run-admin-visual-checks.mjs)
			deploy_required=true
			static_terms_only=false
			docs_only=false
			frontend_e2e_required=true
			;;
		site/terms/*)
			deploy_required=true
			docs_only=false
			;;
		.github/workflows/deploy-production.yml|docker-compose*.yml|Dockerfile*|*/Dockerfile*|deploy/*.sh)
			deploy_required=true
			static_terms_only=false
			docs_only=false
			;;
		docs/*.md|docs/**/*.md|deploy/*.md|.github/*.md|.github/**/*.md|README.md|AGENTS.md|CONTRIBUTING.md|SECURITY.md)
			static_terms_only=false
			;;
		.github/*|.github/**/*|docs/*|docs/**/*|tests/*|tests/**/*|deploy/RELEASE_CHECKLIST.md)
			static_terms_only=false
			docs_only=false
			;;
		*)
			deploy_required=true
			static_terms_only=false
			docs_only=false
			;;
	esac
done

# Narrow only development PRs. Push, production, unknown scope and docs alone
# keep the original gates. The workflow also checks policy for mixed Markdown.
if [[ ${EVENT_NAME:-} == pull_request && ${GITHUB_BASE_REF:-} == master && $frontend_only == true && $source_or_tests == true && $frontend_e2e_required == true ]]; then
	if [[ $has_markdown == true ]]; then echo 'frontend_with_docs=true'; fi
	if [[ $observation_only == true && $has_observation_source == true ]]; then echo 'observation_only=true'; fi
elif [[ $has_markdown == true ]]; then
	frontend_only=false
fi

printf 'deploy_required=%s\n' "${deploy_required}"
printf 'authoritative_cve_required=%s\n' "${authoritative_cve_required}"
printf 'static_terms_only=%s\n' "${static_terms_only}"
printf 'docs_only=%s\n' "${docs_only}"
printf 'frontend_only=%s\n' "${frontend_only}"
printf 'frontend_required=%s\n' "${frontend_required}"
printf 'frontend_backend_contracts_required=%s\n' "${frontend_backend_contracts_required}"
printf 'frontend_e2e_required=%s\n' "${frontend_e2e_required}"
