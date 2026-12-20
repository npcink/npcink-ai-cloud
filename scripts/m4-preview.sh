#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"

M4_SSH_HOST="${NPCINK_CLOUD_M4_SSH_HOST:-muze@172.16.3.35}"
M4_LAN_SSH_HOST="${NPCINK_CLOUD_M4_LAN_SSH_HOST:-muze@192.168.10.200}"
M4_TAILSCALE_SSH_HOST="${NPCINK_CLOUD_M4_TAILSCALE_SSH_HOST:-muze@100.102.170.79}"
M4_REMOTE_DIR="${NPCINK_CLOUD_M4_REMOTE_DIR:-/Users/muze/docker-workspaces/npcink-ai-cloud-m4-dev}"
M4_PROJECT_NAME="${NPCINK_CLOUD_M4_PROJECT_NAME:-npcink-ai-cloud-m4-dev}"
M4_PORT="${NPCINK_CLOUD_M4_PORT:-8010}"
M4_POSTGRES_PORT="${NPCINK_CLOUD_M4_POSTGRES_PORT:-15433}"
M4_REDIS_PORT="${NPCINK_CLOUD_M4_REDIS_PORT:-16380}"
M4_TUNNEL_LOCAL_PORT="${NPCINK_CLOUD_M4_TUNNEL_LOCAL_PORT:-18010}"
M4_OLLAMA_PORT="${NPCINK_CLOUD_M4_OLLAMA_PORT:-11434}"
M4_OLLAMA_LABEL="top.mqzj.npcink-ollama-preview"
M4_OLLAMA_PLIST="${ROOT_DIR}/deploy/${M4_OLLAMA_LABEL}.plist"
M4_SOURCE_TRANSFER_MODE="${NPCINK_CLOUD_M4_SOURCE_TRANSFER_MODE:-direct}"
M4_RELAY_SSH_HOST="${NPCINK_CLOUD_M4_RELAY_SSH_HOST:-root@100.90.87.36}"
M4_RELAY_SSH_IDENTITY_FILE="${NPCINK_CLOUD_M4_RELAY_SSH_IDENTITY_FILE:-}"
M4_RELAY_TAILSCALE_IP="${NPCINK_CLOUD_M4_RELAY_TAILSCALE_IP:-100.90.87.36}"
M4_RELAY_HTTP_PORT="${NPCINK_CLOUD_M4_RELAY_HTTP_PORT:-18080}"
M4_RELAY_HTTP_MODE="${NPCINK_CLOUD_M4_RELAY_HTTP_MODE:-transient}"
M4_RELAY_HTTP_GROUP="${NPCINK_CLOUD_M4_RELAY_HTTP_GROUP:-nginx}"
if [ "${M4_RELAY_HTTP_MODE}" = "nginx" ]; then
	M4_RELAY_BASE_DIR="/var/lib/npcink-ai-cloud-m4-source-relay"
else
	M4_RELAY_BASE_DIR="/var/tmp/npcink-ai-cloud-m4-source-relay"
fi
M4_TUNNEL_READY_TIMEOUT_SECONDS="${NPCINK_CLOUD_M4_TUNNEL_READY_TIMEOUT_SECONDS:-120}"
M4_BROWSER_PREFLIGHT_SAMPLE_BYTES=262144
M4_BROWSER_PREFLIGHT_MIN_BYTES_PER_SECOND=65536
M4_ALLOW_NON_MASTER_CANDIDATE="${NPCINK_CLOUD_M4_ALLOW_NON_MASTER_CANDIDATE:-0}"
M4_ALLOW_DIRTY_CANDIDATE="${NPCINK_CLOUD_M4_ALLOW_DIRTY_CANDIDATE:-0}"
M4_FRONTEND_MODE="${NPCINK_CLOUD_M4_FRONTEND_MODE:-production}"
# Docker Hub's DaoCloud mirror is the primary M4 source today.  Keep the
# fallback digest-locked and configurable so a mirror outage does not require
# changing the canonical Dockerfiles or source image digests.
M4_DOCKER_HUB_FALLBACK_REGISTRY="${NPCINK_CLOUD_M4_DOCKER_HUB_FALLBACK_REGISTRY:-dockerproxy.net}"

DRY_RUN=0
TMP_DIR=""
REMOTE_SOURCE_BUNDLE=""
SOURCE_BUNDLE_PATH=""
SOURCE_STAGE_PATH=""
SOURCE_RELAY_ACTIVE=0
SOURCE_RELAY_DIR=""
SOURCE_RELAY_BUNDLE=""
SOURCE_RELAY_LOCK_DIR="${M4_RELAY_BASE_DIR}/operation.lock"
SOURCE_RELAY_UNIT=""
SOURCE_RELAY_URL=""
TUNNEL_PID=""
RUN_ID="$(date -u +%Y%m%dT%H%M%SZ)-$$"
SSH_ARGS=(-o BatchMode=yes -o StrictHostKeyChecking=accept-new -o ConnectTimeout=10 -o ConnectionAttempts=3)
SCP_ARGS=(-o BatchMode=yes -o StrictHostKeyChecking=accept-new -o ConnectTimeout=10 -o ConnectionAttempts=3)
RELAY_SSH_ARGS=("${SSH_ARGS[@]}")
RELAY_SCP_ARGS=("${SCP_ARGS[@]}")
TUNNEL_PROBE_SSH_ARGS=(-o BatchMode=yes -o StrictHostKeyChecking=accept-new)
ALLOWED_SERVICES="postgres redis api frontend proxy worker callback-worker ops-worker"

usage() {
	cat <<'EOF'
Usage:
  scripts/m4-preview.sh prepare [--dry-run]
  scripts/m4-preview.sh deploy [--dry-run]
  scripts/m4-preview.sh sync [--dry-run]
  scripts/m4-preview.sh promote --pr N [--deploy] [--dry-run]
  scripts/m4-preview.sh tunnel [--auto] [--browser-preflight] [--dry-run] [--local-port N]
  scripts/m4-preview.sh status
  scripts/m4-preview.sh logs [--follow] [--tail N] <service> [...]
  scripts/m4-preview.sh test [--dry-run] [--full|--contract|--domain]
  scripts/m4-preview.sh test [--dry-run] --focused <tests/path.py[::test]> [...]
  scripts/m4-preview.sh recover
  scripts/m4-preview.sh ollama-install [--dry-run]
  scripts/m4-preview.sh ollama-configure
  scripts/m4-preview.sh ollama-status
  scripts/m4-preview.sh ollama-restart
  scripts/m4-preview.sh restart <service> [...]
  scripts/m4-preview.sh stop

The local worktree remains source and Git truth. Source is packaged on the
local machine, synchronized to the M4, and built/run only by M4 Docker.

Environment overrides:
  NPCINK_CLOUD_M4_SSH_HOST
  NPCINK_CLOUD_M4_LAN_SSH_HOST
  NPCINK_CLOUD_M4_TAILSCALE_SSH_HOST
  NPCINK_CLOUD_M4_REMOTE_DIR
  NPCINK_CLOUD_M4_PROJECT_NAME
  NPCINK_CLOUD_M4_PORT
  NPCINK_CLOUD_M4_POSTGRES_PORT
  NPCINK_CLOUD_M4_REDIS_PORT
  NPCINK_CLOUD_M4_TUNNEL_LOCAL_PORT
  NPCINK_CLOUD_M4_TUNNEL_READY_TIMEOUT_SECONDS
  NPCINK_CLOUD_M4_OLLAMA_PORT
  NPCINK_CLOUD_M4_SOURCE_TRANSFER_MODE
  NPCINK_CLOUD_M4_RELAY_SSH_HOST
  NPCINK_CLOUD_M4_RELAY_SSH_IDENTITY_FILE
  NPCINK_CLOUD_M4_RELAY_TAILSCALE_IP
  NPCINK_CLOUD_M4_RELAY_HTTP_PORT
  NPCINK_CLOUD_M4_RELAY_HTTP_MODE
  NPCINK_CLOUD_M4_RELAY_HTTP_GROUP
  NPCINK_CLOUD_M4_ALLOW_NON_MASTER_CANDIDATE=1 (explicit feature-branch candidate preview)
  NPCINK_CLOUD_M4_ALLOW_DIRTY_CANDIDATE=1 (explicit dirty-worktree candidate preview)
  NPCINK_CLOUD_M4_FRONTEND_MODE=production|development (default: production)
  NPCINK_CLOUD_M4_DOCKER_HUB_FALLBACK_REGISTRY (default: dockerproxy.net)
EOF
}

log() {
	printf '[m4-preview] %s\n' "$*"
}

fail() {
	printf '[m4-preview] fail: %s\n' "$*" >&2
	exit 1
}

require_cmd() {
	command -v "$1" >/dev/null 2>&1 || fail "missing required command: $1"
}

validate_number() {
	case "$2" in
		''|*[!0-9]*) fail "$1 must be numeric" ;;
	esac
}

validate_port() {
	validate_number "$1" "$2"
	if [ "$2" -lt 1 ] || [ "$2" -gt 65535 ]; then
		fail "$1 must be between 1 and 65535"
	fi
}

validate_ssh_host() {
	local label="$1"
	local host="$2"
	case "${host}" in
		''|-*|*[!A-Za-z0-9._@:-]*)
			fail "${label} contains unsupported characters"
			;;
	esac
}

validate_target() {
	case "${M4_FRONTEND_MODE}" in
		production|development) ;;
		*) fail "M4 frontend mode must be production or development" ;;
	esac
	case "${M4_PROJECT_NAME}" in
		npcink-ai-cloud-m4-preview)
			fail "legacy project name is forbidden"
			;;
		npcink-ai-cloud-m4-*)
			;;
		*)
			fail "project name must start with npcink-ai-cloud-m4-"
			;;
	esac
	case "${M4_PROJECT_NAME}" in
		*[!a-z0-9_-]*) fail "project name contains unsupported characters" ;;
	esac

	case "${M4_REMOTE_DIR}" in
		/Users/muze/docker-workspaces/npcink-ai-cloud-m4-*)
			;;
		*)
			fail "remote dir must stay under /Users/muze/docker-workspaces/npcink-ai-cloud-m4-*"
			;;
	esac
	case "${M4_REMOTE_DIR}" in
		*'/../'*|*'/./'*|*'//'*|*/..|*/.|*[!A-Za-z0-9._/-]*)
			fail "remote dir must be a canonical path"
			;;
	esac

	validate_port "M4 port" "${M4_PORT}"
	validate_port "M4 PostgreSQL port" "${M4_POSTGRES_PORT}"
	validate_port "M4 Redis port" "${M4_REDIS_PORT}"
	validate_port "M4 Ollama port" "${M4_OLLAMA_PORT}"
	validate_ssh_host "M4 SSH host" "${M4_SSH_HOST}"
	validate_ssh_host "M4 LAN SSH host" "${M4_LAN_SSH_HOST}"
	validate_ssh_host "M4 Tailscale SSH host" "${M4_TAILSCALE_SSH_HOST}"
	case "${M4_SOURCE_TRANSFER_MODE}" in
		relay|direct)
			;;
		*)
			fail "M4 source transfer mode must be relay or direct"
			;;
	esac
	case "${M4_RELAY_TAILSCALE_IP}" in
		''|*[!0-9.]*) fail "M4 relay Tailscale IP must contain only digits and dots" ;;
	esac
	case "${M4_RELAY_SSH_HOST}" in
		''|-*|*[!A-Za-z0-9._@:-]*)
			fail "M4 relay SSH host contains unsupported characters"
			;;
	esac
	if [ -n "${M4_RELAY_SSH_IDENTITY_FILE}" ]; then
		case "${M4_RELAY_SSH_IDENTITY_FILE}" in
		/*)
			;;
		*)
			fail "M4 relay SSH identity file must be an absolute path"
			;;
		esac
		[ -f "${M4_RELAY_SSH_IDENTITY_FILE}" ] ||
			fail "M4 relay SSH identity file must be a regular file"
		[ ! -L "${M4_RELAY_SSH_IDENTITY_FILE}" ] ||
			fail "M4 relay SSH identity file must not be a symlink"
		RELAY_SSH_ARGS+=(-o IdentitiesOnly=yes -i "${M4_RELAY_SSH_IDENTITY_FILE}")
		RELAY_SCP_ARGS+=(-o IdentitiesOnly=yes -i "${M4_RELAY_SSH_IDENTITY_FILE}")
	fi
	case "${M4_RELAY_HTTP_MODE}" in
		transient|nginx)
			;;
		*)
			fail "M4 relay HTTP mode must be transient or nginx"
			;;
	esac
	case "${M4_RELAY_HTTP_GROUP}" in
		''|*[!A-Za-z0-9_-]*)
			fail "M4 relay HTTP group contains unsupported characters"
			;;
	esac
	validate_port "M4 relay HTTP port" "${M4_RELAY_HTTP_PORT}"
}

cleanup_source_relay() {
	if [ "${SOURCE_RELAY_ACTIVE}" != "1" ]; then
		return 0
	fi
	if ssh "${RELAY_SSH_ARGS[@]}" "${M4_RELAY_SSH_HOST}" bash -s -- \
		"${M4_RELAY_HTTP_MODE}" \
		"${SOURCE_RELAY_UNIT}" \
		"${SOURCE_RELAY_BUNDLE}" \
		"${SOURCE_RELAY_DIR}" \
		"${SOURCE_RELAY_LOCK_DIR}" \
		"${M4_RELAY_BASE_DIR}" <<'REMOTE_RELAY_CLEANUP' >/dev/null 2>&1
set -euo pipefail
http_mode="$1"
unit="$2"
bundle="$3"
run_dir="$4"
lock_dir="$5"
base_dir="$6"
if [ "${http_mode}" = "transient" ] && [ -n "${unit}" ]; then
	systemctl stop "${unit}" >/dev/null 2>&1 || true
fi
if [ -n "${bundle}" ]; then
	rm -f "${bundle}"
fi
if [ -n "${run_dir}" ]; then
	rmdir "${run_dir}"
fi
rm -f "${lock_dir}/owner.txt"
rmdir "${lock_dir}"
if [ "${http_mode}" = "transient" ]; then
	rmdir "${base_dir}"
fi
test ! -e "${bundle}"
test ! -e "${run_dir}"
test ! -e "${lock_dir}"
REMOTE_RELAY_CLEANUP
	then
		:
	else
		return 1
	fi
	SOURCE_RELAY_ACTIVE=0
	SOURCE_RELAY_DIR=""
	SOURCE_RELAY_BUNDLE=""
	SOURCE_RELAY_UNIT=""
	SOURCE_RELAY_URL=""
}

cleanup() {
	local status=$?
	trap - EXIT INT TERM
	if [ -n "${TUNNEL_PID}" ] && kill -0 "${TUNNEL_PID}" 2>/dev/null; then
		kill "${TUNNEL_PID}" >/dev/null 2>&1 || true
		wait "${TUNNEL_PID}" >/dev/null 2>&1 || true
	fi
	TUNNEL_PID=""
	cleanup_source_relay || true
	if [ -n "${REMOTE_SOURCE_BUNDLE}" ]; then
		ssh "${SSH_ARGS[@]}" "${M4_SSH_HOST}" \
			"rm -f $(printf '%q' "${REMOTE_SOURCE_BUNDLE}") $(printf '%q' "${REMOTE_SOURCE_BUNDLE}.partial")" \
			>/dev/null 2>&1 || true
	fi
	if [ -n "${TMP_DIR}" ] && [ -d "${TMP_DIR}" ]; then
		find "${TMP_DIR}" -depth -delete
	fi
	exit "${status}"
}

trap cleanup EXIT INT TERM

is_allowed_service() {
	local requested="$1"
	local service=""
	for service in ${ALLOWED_SERVICES}; do
		if [ "${requested}" = "${service}" ]; then
			return 0
		fi
	done
	return 1
}

validate_services() {
	local service=""
	[ "$#" -gt 0 ] || fail "at least one service is required"
	for service in "$@"; do
		is_allowed_service "${service}" || fail "unsupported service: ${service}"
	done
}

validate_test_target() {
	local target="$1"
	case "${target}" in
		tests/*)
			;;
		*)
			fail "focused test target must stay under tests/: ${target}"
			;;
	esac
	case "${target}" in
		*..*|*$'\n'*|*$'\r'*)
			fail "focused test target contains unsupported traversal or control characters: ${target}"
			;;
	esac
}

parse_dry_run() {
	local arg=""
	for arg in "$@"; do
		case "${arg}" in
			--dry-run)
				DRY_RUN=1
				;;
			--)
				;;
			*)
				fail "unknown argument: ${arg}"
				;;
		esac
	done
}

verify_promotion_preconditions() {
	local pr_number="$1"
	local source_branch=""
	local source_dirty=""
	local local_revision=""
	local remote_revision=""
	local pr_state=""
	local pr_base=""
	local pr_merged_at=""
	local pr_url=""
	local pr_data=""

	require_cmd git
	require_cmd gh
	validate_number "PR number" "${pr_number}"

	source_branch="$(git -C "${ROOT_DIR}" symbolic-ref --quiet --short HEAD || true)"
	[ "${source_branch}" = "master" ] ||
		fail "promotion requires the master branch; current branch is ${source_branch:-detached}"

	source_dirty="$(source_dirty_state)"
	[ "${source_dirty}" = "false" ] ||
		fail "promotion requires a clean master worktree"

	log "fetching origin/master before promotion"
	git -C "${ROOT_DIR}" fetch origin master
	local_revision="$(git -C "${ROOT_DIR}" rev-parse HEAD)"
	remote_revision="$(git -C "${ROOT_DIR}" rev-parse refs/remotes/origin/master)"
	[ "${local_revision}" = "${remote_revision}" ] ||
		fail "promotion requires HEAD to equal origin/master (${local_revision} != ${remote_revision})"

	pr_data="$(
		cd "${ROOT_DIR}"
		gh pr view "${pr_number}" --json state,baseRefName,mergedAt,url \
			--jq '[.state, .baseRefName, (.mergedAt // ""), .url] | join("|")'
	)"
	IFS='|' read -r pr_state pr_base pr_merged_at pr_url <<<"${pr_data}"

	[ "${pr_state}" = "MERGED" ] ||
		fail "PR #${pr_number} is not merged"
	[ "${pr_base}" = "master" ] ||
		fail "PR #${pr_number} targets ${pr_base}, not master"
	[ -n "${pr_merged_at}" ] ||
		fail "PR #${pr_number} has no merged timestamp"

	log "promotion PR: ${pr_url}"
	log "accepted source: master ${local_revision}"
}

promote_accepted_master() {
	local pr_number=""
	local mode="sync"
	local ollama_preflight_pid=""

	while [ "$#" -gt 0 ]; do
		case "$1" in
			--)
				shift
				;;
			--pr)
				[ "$#" -ge 2 ] || fail "--pr requires a value"
				pr_number="$2"
				shift 2
				;;
			--deploy)
				mode="deploy"
				shift
				;;
			--dry-run)
				DRY_RUN=1
				shift
				;;
			*)
				fail "unknown argument: $1"
				;;
		esac
	done

	[ -n "${pr_number}" ] || fail "promote requires --pr N"
	verify_promotion_preconditions "${pr_number}"
	if [ "${mode}" = "deploy" ] && [ "${DRY_RUN}" = "0" ]; then
		remote_ollama_preflight
		ollama_preflight_pid="${OLLAMA_PREFLIGHT_PID}"
	fi
	upload_and_apply "${mode}" accepted "${pr_number}"
	if [ "${mode}" = "deploy" ] && [ "${DRY_RUN}" = "0" ]; then
		remote_ollama_postflight "${ollama_preflight_pid}"
	fi
}

probe_tunnel_host() {
	local ssh_host="$1"
	local connect_timeout="$2"
	local connection_attempts="$3"
	ssh "${TUNNEL_PROBE_SSH_ARGS[@]}" \
		-o ConnectTimeout="${connect_timeout}" \
		-o ConnectionAttempts="${connection_attempts}" \
		"${ssh_host}" \
		"/usr/bin/curl --fail --silent --show-error --max-time 5 http://127.0.0.1:${M4_PORT}/health/live >/dev/null" \
		>/dev/null 2>&1
}

select_auto_tunnel_host() {
	log "checking preview route: lan (${M4_LAN_SSH_HOST})"
	if probe_tunnel_host "${M4_LAN_SSH_HOST}" 2 1; then
		TUNNEL_SELECTED_ROUTE="lan"
		TUNNEL_SELECTED_HOST="${M4_LAN_SSH_HOST}"
		return 0
	fi

	log "LAN preview route unavailable; checking Pgy (${M4_SSH_HOST})"
	if probe_tunnel_host "${M4_SSH_HOST}" 5 3; then
		TUNNEL_SELECTED_ROUTE="pgy"
		TUNNEL_SELECTED_HOST="${M4_SSH_HOST}"
		return 0
	fi

	log "Pgy preview route unavailable; checking Tailscale (${M4_TAILSCALE_SSH_HOST})"
	if probe_tunnel_host "${M4_TAILSCALE_SSH_HOST}" 5 3; then
		TUNNEL_SELECTED_ROUTE="tailscale"
		TUNNEL_SELECTED_HOST="${M4_TAILSCALE_SSH_HOST}"
		return 0
	fi

	fail "M4 preview is unavailable through LAN, Pgy, and Tailscale; verify M4 power, SSH, Docker, Pgy, and Tailscale"
}

ensure_local_tunnel_port_available() {
	local local_port="$1"
	local health_url="http://127.0.0.1:${local_port}/health/live"

	require_cmd curl
	if command -v lsof >/dev/null 2>&1; then
		if lsof -nP -iTCP:"${local_port}" -sTCP:LISTEN >/dev/null 2>&1; then
			fail "local tunnel port ${local_port} is already in use; choose another --local-port"
		fi
		return 0
	fi
	if command -v nc >/dev/null 2>&1; then
		if nc -z -w 1 127.0.0.1 "${local_port}" >/dev/null 2>&1; then
			fail "local tunnel port ${local_port} is already in use; choose another --local-port"
		fi
		return 0
	fi
	if curl --silent --show-error --max-time 1 "${health_url}" >/dev/null 2>&1; then
		fail "local tunnel port ${local_port} already serves health; choose another --local-port"
	fi
}

wait_for_local_tunnel() {
	local local_port="$1"
	local deadline=0
	local health_url="http://127.0.0.1:${local_port}/health/live"

	require_cmd curl
	validate_number "M4 tunnel ready timeout" "${M4_TUNNEL_READY_TIMEOUT_SECONDS}"
	[ "${M4_TUNNEL_READY_TIMEOUT_SECONDS}" -gt 0 ] ||
		fail "M4 tunnel ready timeout must be greater than zero"
	deadline=$((SECONDS + M4_TUNNEL_READY_TIMEOUT_SECONDS))

	while true; do
		if ! kill -0 "${TUNNEL_PID}" 2>/dev/null; then
			wait "${TUNNEL_PID}" >/dev/null 2>&1 || true
			TUNNEL_PID=""
			fail "SSH tunnel exited before local health became usable"
		fi
		if curl --fail --silent --show-error --max-time 3 "${health_url}" >/dev/null 2>&1; then
			if ! kill -0 "${TUNNEL_PID}" 2>/dev/null; then
				wait "${TUNNEL_PID}" >/dev/null 2>&1 || true
				TUNNEL_PID=""
				fail "SSH tunnel exited before local health became usable"
			fi
			log "local_health_url=${health_url}"
			log "tunnel_ready=true"
			return 0
		fi
		if [ "${SECONDS}" -ge "${deadline}" ]; then
			fail "SSH tunnel did not expose local health within ${M4_TUNNEL_READY_TIMEOUT_SECONDS}s"
		fi
		sleep 1
	done
}

classify_tailscale_path() {
	local ssh_host="$1"
	local tailscale_target="${ssh_host#*@}"
	local selected_route="${TUNNEL_SELECTED_ROUTE:-configured}"
	local ping_output=""

	if [ "${selected_route}" != "tailscale" ] &&
		[ "${ssh_host}" != "${M4_TAILSCALE_SSH_HOST}" ]; then
		printf 'not-applicable\n'
		return 0
	fi
	if ! command -v tailscale >/dev/null 2>&1; then
		printf 'unknown\n'
		return 0
	fi
	if ! ping_output="$(tailscale ping --c 3 --timeout 5s "${tailscale_target}" 2>&1)"; then
		printf 'unknown\n'
		return 0
	fi
	ping_output="${ping_output##*$'\n'}"
	case "${ping_output}" in
		*peer-relay*|*DERP*|*"direct connection not established"*)
			printf 'peer-relay\n'
			;;
		*)
			printf 'direct\n'
			;;
	esac
}

run_browser_preflight() {
	local local_port="$1"
	local ssh_host="$2"
	local tailscale_path=""
	local metrics=""
	local curl_status=0
	local speed_raw=""
	local speed_bytes=0
	local size_bytes=0
	local http_code=0
	local reasons=""
	local sample_url="http://127.0.0.1:${local_port}/_next/static/chunks/main-app.js"

	tailscale_path="$(classify_tailscale_path "${ssh_host}")"
	log "tailscale_path=${tailscale_path}"
	if metrics="$(
		curl \
			--fail \
			--silent \
			--show-error \
			--max-time 15 \
			--max-filesize "${M4_BROWSER_PREFLIGHT_SAMPLE_BYTES}" \
			--range "0-$((M4_BROWSER_PREFLIGHT_SAMPLE_BYTES - 1))" \
			--header "Accept-Encoding: identity" \
			--output /dev/null \
			--write-out '%{speed_download} %{size_download} %{http_code}' \
			"${sample_url}" 2>/dev/null
	)"; then
		curl_status=0
	else
		curl_status=$?
	fi
	read -r speed_raw size_bytes http_code <<<"${metrics:-0 0 0}"
	speed_bytes="${speed_raw%%.*}"
	case "${speed_bytes}" in
		''|*[!0-9]*) speed_bytes=0 ;;
	esac
	case "${size_bytes}" in
		''|*[!0-9]*) size_bytes=0 ;;
	esac
	case "${http_code}" in
		''|*[!0-9]*) http_code=0 ;;
	esac

	log "browser_sample_bytes=${size_bytes}"
	log "browser_sample_bytes_per_second=${speed_bytes}"
	if [ "${tailscale_path}" = "peer-relay" ]; then
		reasons="peer-relay"
	fi
	if [ "${curl_status}" -ne 0 ] ||
		[ "${http_code}" -ne 206 ] ||
		[ "${size_bytes}" -lt "${M4_BROWSER_PREFLIGHT_SAMPLE_BYTES}" ]; then
		reasons="${reasons:+${reasons},}sample-unavailable"
	fi
	if [ "${speed_bytes}" -lt "${M4_BROWSER_PREFLIGHT_MIN_BYTES_PER_SECOND}" ]; then
		reasons="${reasons:+${reasons},}low-throughput"
	fi

	if [ -n "${reasons}" ]; then
		log "browser_transport=degraded"
		log "browser_transport_reason=${reasons}"
		log "browser_evidence=not_counted"
		log "browser_guidance=Use the same revision with local production Playwright, or use an existing-authenticated Cloudflare browser for manual evidence."
		return 0
	fi

	log "browser_transport=ready"
	log "browser_evidence=requires_actual_browser_assertions"
}

open_tunnel() {
	local local_port="${M4_TUNNEL_LOCAL_PORT}"
	local tunnel_dry_run=0
	local auto_route=0
	local browser_preflight=0
	local tunnel_status=0
	local forward=""
	local ssh_host="${M4_SSH_HOST}"

	while [ "$#" -gt 0 ]; do
		case "$1" in
			--auto)
				auto_route=1
				shift
				;;
			--dry-run)
				tunnel_dry_run=1
				shift
				;;
			--browser-preflight)
				browser_preflight=1
				shift
				;;
			--local-port)
				[ "$#" -ge 2 ] || fail "--local-port requires a value"
				local_port="$2"
				shift 2
				;;
			--)
				shift
				;;
			*)
				fail "unknown argument: $1"
				;;
		esac
	done

	validate_port "local tunnel port" "${local_port}"
	forward="127.0.0.1:${local_port}:127.0.0.1:${M4_PORT}"

	log "local_url=http://127.0.0.1:${local_port}"
	if [ "${auto_route}" = "1" ]; then
		log "route_order=lan:${M4_LAN_SSH_HOST},pgy:${M4_SSH_HOST},tailscale:${M4_TAILSCALE_SSH_HOST}"
		if [ "${tunnel_dry_run}" = "1" ]; then
			ssh_host="${M4_LAN_SSH_HOST}"
			log "dry-run uses the first candidate; no network probe is performed"
		else
			require_cmd ssh
			select_auto_tunnel_host
			ssh_host="${TUNNEL_SELECTED_HOST}"
			log "selected_route=${TUNNEL_SELECTED_ROUTE}"
		fi
	else
		log "selected_route=configured"
	fi
	log "ssh_target=${ssh_host}"

	if [ "${tunnel_dry_run}" = "1" ]; then
		printf '[m4-preview] dry-run: ssh'
		printf ' %q' \
			"${SSH_ARGS[@]}" \
			-o ExitOnForwardFailure=yes \
			-o ServerAliveInterval=15 \
			-o ServerAliveCountMax=3 \
			-N \
			-L "${forward}" \
			"${ssh_host}"
		printf '\n'
		return 0
	fi

	require_cmd ssh
	ensure_local_tunnel_port_available "${local_port}"
	ssh \
		"${SSH_ARGS[@]}" \
		-o ExitOnForwardFailure=yes \
		-o ServerAliveInterval=15 \
		-o ServerAliveCountMax=3 \
		-N \
		-L "${forward}" \
		"${ssh_host}" &
	TUNNEL_PID=$!
	wait_for_local_tunnel "${local_port}"
	if [ "${browser_preflight}" = "1" ]; then
		run_browser_preflight "${local_port}" "${ssh_host}"
	fi
	log "the tunnel stays in the foreground; press Ctrl+C to close it"
	if wait "${TUNNEL_PID}"; then
		tunnel_status=0
	else
		tunnel_status=$?
	fi
	TUNNEL_PID=""
	if [ "${tunnel_status}" = "0" ]; then
		return 0
	fi
	return "${tunnel_status}"
}

remote_ollama_status() {
	require_cmd ssh
	ssh "${SSH_ARGS[@]}" "${M4_SSH_HOST}" bash -s -- \
		"${M4_OLLAMA_LABEL}" \
		"${M4_OLLAMA_PORT}" <<'REMOTE_OLLAMA_STATUS'
set -euo pipefail
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"

label="$1"
port="$2"
uid="$(id -u)"
job="gui/${uid}/${label}"
plist="${HOME}/Library/LaunchAgents/${label}.plist"

echo '[m4-preview] Ollama'
if [ -f "${plist}" ]; then
	echo "managed_plist=${plist}"
else
	echo 'managed_plist=missing'
fi

managed_pid=""
if launchctl print "${job}" >/dev/null 2>&1; then
	state="$(
		launchctl print "${job}" |
			awk -F ' = ' '/^[[:space:]]*state = / { print $2; exit }'
	)"
	managed_pid="$(
		launchctl print "${job}" |
			awk -F ' = ' '/^[[:space:]]*pid = / { print $2; exit }'
	)"
	echo "launchd_state=${state:-unknown}"
	echo "launchd_pid=${managed_pid:-none}"
else
	echo 'launchd_state=not_loaded'
	echo 'launchd_pid=none'
fi

listener="$(
	lsof -nP -iTCP:"${port}" -sTCP:LISTEN -Fpctn 2>/dev/null |
		tr '\n' ' ' |
		sed 's/[[:space:]]*$//' || true
)"
echo "listener=${listener:-missing}"
listener_pid="$(printf '%s\n' "${listener}" | sed -n 's/^p\([0-9][0-9]*\) .*/\1/p')"
if [ -n "${managed_pid}" ] && [ "${listener_pid}" = "${managed_pid}" ]; then
	echo 'listener_owner=managed'
elif [ -n "${listener_pid}" ]; then
	echo 'listener_owner=unmanaged'
else
	echo 'listener_owner=missing'
fi

version="$(
	curl --fail --silent --show-error --max-time 3 \
		"http://127.0.0.1:${port}/api/version" 2>/dev/null |
		python3 -c 'import json,sys; print(str(json.load(sys.stdin).get("version") or "unknown"))' \
		2>/dev/null || true
)"
echo "api_version=${version:-unavailable}"

if [ -x /usr/local/bin/ollama ] && [ -n "${version}" ]; then
	/usr/local/bin/ollama list |
		awk 'NR == 1 { print "models:"; next } NR <= 9 { print "  " $1 " " $3 " " $4 }'
fi
REMOTE_OLLAMA_STATUS
}

remote_ollama_preflight() {
	local output=""
	require_cmd ssh
	output="$(ssh "${SSH_ARGS[@]}" "${M4_SSH_HOST}" bash -s -- \
		"${M4_OLLAMA_LABEL}" \
		"${M4_OLLAMA_PORT}" <<'REMOTE_OLLAMA_PREFLIGHT'
set -euo pipefail
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"

label="$1"
port="$2"
uid="$(id -u)"
job="gui/${uid}/${label}"
plist="${HOME}/Library/LaunchAgents/${label}.plist"

if [ ! -f "${plist}" ]; then
	echo '[m4-preview] managed Ollama is not installed; skipping ownership preflight'
	echo 'ollama_preflight_pid=not-installed'
	exit 0
fi

managed_pid="$(
	launchctl print "${job}" 2>/dev/null |
		awk -F ' = ' '/^[[:space:]]*pid = / { print $2; exit }' || true
)"
listener_pid="$(
	lsof -nP -iTCP:"${port}" -sTCP:LISTEN -Fp 2>/dev/null |
		sed -n 's/^p//p' |
		head -n 1 || true
)"

if [ -z "${listener_pid}" ]; then
	echo '[m4-preview] managed Ollama ownership preflight passed; waiting for LaunchAgent KeepAlive recovery'
	echo 'ollama_preflight_pid=missing'
	exit 0
fi
if [ -n "${managed_pid}" ] && [ "${listener_pid}" = "${managed_pid}" ]; then
	echo "[m4-preview] managed Ollama ownership preflight passed; pid=${managed_pid}"
	echo "ollama_preflight_pid=${managed_pid}"
	exit 0
fi

echo '[m4-preview] Ollama ownership preflight failed before source transfer' >&2
echo "[m4-preview] port ${port} is not owned by ${label}" >&2
echo '[m4-preview] inspect with: pnpm run m4:preview:ollama:status' >&2
echo '[m4-preview] after operator approval, hand off standard Ollama.app with: pnpm run m4:preview:ollama:install' >&2
exit 65
REMOTE_OLLAMA_PREFLIGHT
)" || return $?
	printf '%s\n' "${output}"
	OLLAMA_PREFLIGHT_PID="$(
		printf '%s\n' "${output}" |
			sed -n 's/^ollama_preflight_pid=//p' |
			tail -n 1
	)"
	[ -n "${OLLAMA_PREFLIGHT_PID}" ] || fail "Ollama preflight did not return a PID state"
}

remote_ollama_postflight() {
	local expected_pid="$1"
	[ -n "${expected_pid}" ] || fail "Ollama postflight requires the preflight PID state"
	require_cmd ssh
	ssh "${SSH_ARGS[@]}" "${M4_SSH_HOST}" bash -s -- \
		"${M4_OLLAMA_LABEL}" \
		"${M4_OLLAMA_PORT}" \
		"${expected_pid}" <<'REMOTE_OLLAMA_POSTFLIGHT'
set -euo pipefail
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"

label="$1"
port="$2"
expected_pid="$3"
uid="$(id -u)"
job="gui/${uid}/${label}"
plist="${HOME}/Library/LaunchAgents/${label}.plist"

if [ ! -f "${plist}" ]; then
	if [ "${expected_pid}" = "not-installed" ]; then
		echo '[m4-preview] managed Ollama is not installed; skipping postflight verification'
		exit 0
	fi
	echo '[m4-preview] managed Ollama disappeared during deployment' >&2
	exit 65
fi

for _ in $(seq 1 15); do
	if curl --fail --silent --show-error --max-time 2 \
		"http://127.0.0.1:${port}/api/version" >/dev/null 2>&1; then
		break
	fi
	sleep 1
done
curl --fail --silent --show-error --max-time 3 \
	"http://127.0.0.1:${port}/api/version" >/dev/null

binding="$(
	lsof -nP -iTCP:"${port}" -sTCP:LISTEN 2>/dev/null |
		awk 'NR == 2 { print $9 }'
)"
case "${binding}" in
	127.0.0.1:"${port}") ;;
	*)
		echo "[m4-preview] invalid Ollama binding after deployment: ${binding:-missing}" >&2
		exit 65
		;;
esac

managed_pid="$(
	launchctl print "${job}" 2>/dev/null |
		awk -F ' = ' '/^[[:space:]]*pid = / { print $2; exit }' || true
)"
listener_pid="$(
	lsof -nP -iTCP:"${port}" -sTCP:LISTEN -Fp 2>/dev/null |
		sed -n 's/^p//p' |
		head -n 1 || true
)"
[ -n "${managed_pid}" ] && [ "${listener_pid}" = "${managed_pid}" ] || {
	echo '[m4-preview] Ollama listener is not owned by the managed LaunchAgent after deployment' >&2
	exit 65
}
if [ "${expected_pid}" != "missing" ] && [ "${expected_pid}" != "not-installed" ] && \
	[ "${managed_pid}" != "${expected_pid}" ]; then
	echo "[m4-preview] managed Ollama PID changed during deployment: before=${expected_pid} after=${managed_pid}" >&2
	exit 65
fi

echo "[m4-preview] managed Ollama postflight passed; pid=${managed_pid}; preflight_pid=${expected_pid}; binding=${binding}"
REMOTE_OLLAMA_POSTFLIGHT
}

remote_ollama_install() {
	local install_dry_run=0
	local remote_plist="/tmp/${M4_OLLAMA_LABEL}.${RUN_ID}.plist"

	while [ "$#" -gt 0 ]; do
		case "$1" in
			--dry-run)
				install_dry_run=1
				shift
				;;
			--)
				shift
				;;
			*)
				fail "unknown argument: $1"
				;;
		esac
	done

	test -f "${M4_OLLAMA_PLIST}" || fail "missing Ollama LaunchAgent: ${M4_OLLAMA_PLIST}"
	python3 -c \
		'import plistlib,sys; plistlib.load(open(sys.argv[1], "rb"))' \
		"${M4_OLLAMA_PLIST}"

	if [ "${install_dry_run}" = "1" ]; then
		log "dry-run: install ${M4_OLLAMA_LABEL} on ${M4_SSH_HOST}"
		log "Ollama will remain bound to 127.0.0.1:${M4_OLLAMA_PORT}"
		return 0
	fi

	require_cmd scp
	require_cmd ssh
	scp "${SCP_ARGS[@]}" "${M4_OLLAMA_PLIST}" "${M4_SSH_HOST}:${remote_plist}"
	ssh "${SSH_ARGS[@]}" "${M4_SSH_HOST}" bash -s -- \
		"${M4_OLLAMA_LABEL}" \
		"${M4_OLLAMA_PORT}" \
		"${remote_plist}" <<'REMOTE_OLLAMA_INSTALL'
set -euo pipefail
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"

label="$1"
port="$2"
incoming_plist="$3"
uid="$(id -u)"
job="gui/${uid}/${label}"
plist="${HOME}/Library/LaunchAgents/${label}.plist"
log_dir="${HOME}/Library/Logs/npcink-ai-cloud"

cleanup() {
	rm -f "${incoming_plist}"
}
trap cleanup EXIT INT TERM

test -x /usr/local/bin/ollama || {
	echo '[m4-preview] /usr/local/bin/ollama is required on M4' >&2
	exit 66
}
/usr/bin/plutil -lint "${incoming_plist}" >/dev/null
configured_host="$(/usr/libexec/PlistBuddy -c 'Print :EnvironmentVariables:OLLAMA_HOST' "${incoming_plist}")"
[ "${configured_host}" = "127.0.0.1:${port}" ] || {
	echo '[m4-preview] Ollama LaunchAgent must stay loopback-only' >&2
	exit 65
}

mkdir -p "${HOME}/Library/LaunchAgents" "${log_dir}"

listener_pid="$(
	lsof -nP -iTCP:"${port}" -sTCP:LISTEN -Fp 2>/dev/null |
		sed -n 's/^p//p' |
		head -n 1 || true
)"
managed_pid="$(
	launchctl print "${job}" 2>/dev/null |
		awk -F ' = ' '/^[[:space:]]*pid = / { print $2; exit }' || true
)"
if [ -n "${listener_pid}" ] && [ "${listener_pid}" != "${managed_pid:-}" ]; then
	listener_command="$(ps -p "${listener_pid}" -o command=)"
	case "${listener_command}" in
		*/ollama\ serve)
			/usr/bin/osascript -e 'tell application id "com.electron.ollama" to quit' \
				>/dev/null 2>&1 || true
			listener_parent="$(ps -p "${listener_pid}" -o ppid= | tr -d ' ')"
			parent_command="$(
				if [ -n "${listener_parent}" ]; then
					ps -p "${listener_parent}" -o command=
				fi
			)"
			case "${parent_command}" in
				/Applications/Ollama.app/Contents/MacOS/Ollama)
					kill -TERM "${listener_parent}"
					;;
				'') ;;
				*)
					echo '[m4-preview] Ollama listener has an unexpected parent process' >&2
					exit 65
					;;
			esac
			for _ in $(seq 1 20); do
				if ! kill -0 "${listener_pid}" 2>/dev/null; then
					break
				fi
				sleep 0.5
			done
			if kill -0 "${listener_pid}" 2>/dev/null; then
				kill -TERM "${listener_pid}"
			fi
			;;
		*)
			echo "[m4-preview] port ${port} is owned by an unexpected process" >&2
			exit 65
			;;
	esac
fi

launchctl bootout "${job}" >/dev/null 2>&1 || true
install -m 600 "${incoming_plist}" "${plist}"
launchctl bootstrap "gui/${uid}" "${plist}"
launchctl enable "${job}"
launchctl kickstart -k "${job}"

for _ in $(seq 1 60); do
	if curl --fail --silent --show-error --max-time 2 \
		"http://127.0.0.1:${port}/api/version" >/dev/null 2>&1; then
		break
	fi
	sleep 1
done
curl --fail --silent --show-error --max-time 3 \
	"http://127.0.0.1:${port}/api/version" >/dev/null

binding="$(
	lsof -nP -iTCP:"${port}" -sTCP:LISTEN 2>/dev/null |
		awk 'NR == 2 { print $9 }'
)"
case "${binding}" in
	127.0.0.1:"${port}") ;;
	*)
		echo "[m4-preview] invalid Ollama binding: ${binding:-missing}" >&2
		exit 65
		;;
esac
managed_pid="$(
	launchctl print "${job}" |
		awk -F ' = ' '/^[[:space:]]*pid = / { print $2; exit }'
)"
listener_pid="$(
	lsof -nP -iTCP:"${port}" -sTCP:LISTEN -Fp |
		sed -n 's/^p//p' |
		head -n 1
)"
[ -n "${managed_pid}" ] && [ "${listener_pid}" = "${managed_pid}" ] || {
	echo '[m4-preview] Ollama listener is not owned by the managed LaunchAgent' >&2
	exit 65
}
echo "[m4-preview] installed ${label}; binding=${binding}"
REMOTE_OLLAMA_INSTALL
	remote_ollama_status
}

remote_ollama_restart() {
	local if_installed="${1:-0}"
	require_cmd ssh
	ssh "${SSH_ARGS[@]}" "${M4_SSH_HOST}" bash -s -- \
		"${M4_OLLAMA_LABEL}" \
		"${M4_OLLAMA_PORT}" \
		"${if_installed}" <<'REMOTE_OLLAMA_RESTART'
set -euo pipefail
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"

label="$1"
port="$2"
if_installed="$3"
uid="$(id -u)"
job="gui/${uid}/${label}"
plist="${HOME}/Library/LaunchAgents/${label}.plist"

if [ ! -f "${plist}" ]; then
	if [ "${if_installed}" = "1" ]; then
		echo '[m4-preview] managed Ollama is not installed; skipping preview recovery'
		exit 0
	fi
	echo "[m4-preview] managed Ollama is not installed; run m4:preview:ollama:install" >&2
	exit 66
fi

if ! launchctl print "${job}" >/dev/null 2>&1; then
	launchctl bootstrap "gui/${uid}" "${plist}"
fi
launchctl enable "${job}"
launchctl kickstart -k "${job}"

for _ in $(seq 1 60); do
	if curl --fail --silent --show-error --max-time 2 \
		"http://127.0.0.1:${port}/api/version" >/dev/null 2>&1; then
		break
	fi
	sleep 1
done
curl --fail --silent --show-error --max-time 3 \
	"http://127.0.0.1:${port}/api/version" >/dev/null
managed_pid="$(
	launchctl print "${job}" |
		awk -F ' = ' '/^[[:space:]]*pid = / { print $2; exit }'
)"
listener_pid="$(
	lsof -nP -iTCP:"${port}" -sTCP:LISTEN -Fp |
		sed -n 's/^p//p' |
		head -n 1
)"
[ -n "${managed_pid}" ] && [ "${listener_pid}" = "${managed_pid}" ] || {
	echo '[m4-preview] Ollama listener is not owned by the managed LaunchAgent' >&2
	exit 65
}
echo '[m4-preview] managed Ollama restarted'
REMOTE_OLLAMA_RESTART
}

image_fingerprint() {
	local recipe_name="$1"
	shift
	local files=("$@")
	local file=""
	(
		cd "${ROOT_DIR}"
		for file in "${files[@]}"; do
			test -f "${file}" || fail "missing ${recipe_name} image input: ${file}"
			shasum -a 256 "${file}"
		done
		awk \
			-v begin_marker="# BEGIN M4 ${recipe_name} image build recipe" \
			-v end_marker="# END M4 ${recipe_name} image build recipe" '
			$0 == begin_marker {
				if (inside || found) exit 65
				inside = 1
				found = 1
			}
			inside { print }
			$0 == end_marker {
				if (!inside) exit 65
				inside = 0
			}
			END {
				if (!found || inside) exit 65
			}
		' scripts/m4-preview.sh | shasum -a 256
	) | shasum -a 256 | awk '{print $1}'
}

runtime_image_fingerprint() {
	image_fingerprint runtime \
		Dockerfile \
		pyproject.toml \
		uv.lock \
		.dockerignore
}

frontend_image_fingerprint() {
	image_fingerprint frontend \
		frontend/Dockerfile.dev \
		frontend/package.json \
		package.json \
		pnpm-lock.yaml \
		pnpm-workspace.yaml \
		.dockerignore
}

deployment_orchestration_fingerprint() {
	(
		cd "${ROOT_DIR}"
		awk '
			$0 == "# BEGIN M4 runtime image build recipe" {
				if (inside || runtime_found) exit 65
				inside = 1
				runtime_found = 1
				next
			}
			$0 == "# END M4 runtime image build recipe" {
				if (!inside || !runtime_found) exit 65
				inside = 0
				next
			}
			$0 == "# BEGIN M4 frontend image build recipe" {
				if (inside || frontend_found) exit 65
				inside = 1
				frontend_found = 1
				next
			}
			$0 == "# END M4 frontend image build recipe" {
				if (!inside || !frontend_found) exit 65
				inside = 0
				next
			}
			!inside { print }
			END {
				if (inside || !runtime_found || !frontend_found) exit 65
			}
		' scripts/m4-preview.sh | shasum -a 256
	) | shasum -a 256 | awk '{print $1}'
}

config_fingerprint() {
	local files=(
		docker-compose.dev.yml
		docker-compose.m4-preview.yml
		docker-compose.m4-frontend-slot.yml
		deploy/nginx.m4-preview.conf
		deploy/nginx.m4-frontend-slot.conf.template
		scripts/redact-m4-preview-logs.py
	)
	local file=""
	(
		cd "${ROOT_DIR}"
		for file in "${files[@]}"; do
			test -f "${file}" || fail "missing preview config input: ${file}"
			shasum -a 256 "${file}"
		done
	) | shasum -a 256 | awk '{print $1}'
}

frontend_source_fingerprint() {
	python3 - "${ROOT_DIR}" <<'PY'
from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path

root = Path(sys.argv[1]).resolve()
completed = subprocess.run(
    [
        "git",
        "ls-files",
        "-z",
        "--cached",
        "--others",
        "--exclude-standard",
        "--",
        "package.json",
        "pnpm-lock.yaml",
        "pnpm-workspace.yaml",
        "frontend",
    ],
    cwd=root,
    check=True,
    stdout=subprocess.PIPE,
)
paths = sorted(
    path.decode("utf-8")
    for path in completed.stdout.split(b"\0")
    if path
)
if not paths:
    raise SystemExit("[m4-preview] frontend source input set is empty")
digest = hashlib.sha256()
for relative in paths:
    path = root / relative
    if not path.exists():
        continue
    if path.is_symlink() or not path.is_file():
        raise SystemExit(
            f"[m4-preview] frontend source input is not a regular file: {relative}"
        )
    mode = "100755" if os.access(path, os.X_OK) else "100644"
    content = path.read_bytes()
    digest.update(relative.encode("utf-8") + b"\0")
    digest.update(mode.encode("ascii") + b"\0")
    digest.update(hashlib.sha256(content).hexdigest().encode("ascii") + b"\0")
print(digest.hexdigest())
PY
}

scoped_source_fingerprint() {
	local scope_name="$1"
	shift
	[ -n "${SOURCE_STAGE_PATH}" ] && [ -d "${SOURCE_STAGE_PATH}" ] ||
		fail "staged source is unavailable for ${scope_name} fingerprint"
	python3 - "${SOURCE_STAGE_PATH}" "${scope_name}" "$@" <<'PY'
from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path

root = Path(sys.argv[1]).resolve()
scope_name = sys.argv[2]
selectors = sys.argv[3:]
if not selectors:
    raise SystemExit(f"[m4-preview] {scope_name} source selectors are empty")
paths: list[str] = []
for selector in selectors:
    candidate = root / selector
    if candidate.is_symlink():
        raise SystemExit(
            f"[m4-preview] {scope_name} source input is a symlink: {selector}"
        )
    if candidate.is_file():
        paths.append(candidate.relative_to(root).as_posix())
    elif candidate.is_dir():
        paths.extend(
            path.relative_to(root).as_posix()
            for path in candidate.rglob("*")
            if path.is_file() or path.is_symlink()
        )
    else:
        raise SystemExit(
            f"[m4-preview] {scope_name} source selector is missing: {selector}"
        )
paths = sorted(set(paths))
if not paths:
    raise SystemExit(f"[m4-preview] {scope_name} source input set is empty")
digest = hashlib.sha256()
for relative in paths:
    path = root / relative
    if not path.exists():
        continue
    if path.is_symlink() or not path.is_file():
        raise SystemExit(
            f"[m4-preview] {scope_name} source input is not a regular file: {relative}"
        )
    mode = "100755" if os.access(path, os.X_OK) else "100644"
    content = path.read_bytes()
    digest.update(relative.encode("utf-8") + b"\0")
    digest.update(mode.encode("ascii") + b"\0")
    digest.update(hashlib.sha256(content).hexdigest().encode("ascii") + b"\0")
print(digest.hexdigest())
PY
}

worker_source_fingerprint() {
	scoped_source_fingerprint worker app
}

migration_source_fingerprint() {
	scoped_source_fingerprint migration alembic.ini migrations
}

source_path_allowed() {
	local path="$1"
	case "${path}" in
		.env.example)
			return 0
			;;
		.env|.env.*|*/.env|*/.env.*)
			return 1
			;;
		.git|.git/*|*/.git|*/.git/*)
			return 1
			;;
		node_modules|node_modules/*|*/node_modules|*/node_modules/*)
			return 1
			;;
		.next|.next/*|*/.next|*/.next/*)
			return 1
			;;
		.venv|.venv/*|*/.venv|*/.venv/*)
			return 1
			;;
		.runtime|.runtime/*|*/.runtime|*/.runtime/*)
			return 1
			;;
		.pytest_cache|.pytest_cache/*|*/.pytest_cache|*/.pytest_cache/*)
			return 1
			;;
		.mypy_cache|.mypy_cache/*|*/.mypy_cache|*/.mypy_cache/*)
			return 1
			;;
		.ruff_cache|.ruff_cache/*|*/.ruff_cache|*/.ruff_cache/*)
			return 1
			;;
		__pycache__|__pycache__/*|*/__pycache__|*/__pycache__/*)
			return 1
			;;
		build|build/*|*/build|*/build/*)
			return 1
			;;
		dist|dist/*|*/dist|*/dist/*)
			return 1
			;;
		.tmp|.tmp/*|*/.tmp|*/.tmp/*)
			return 1
			;;
		.deploy-secrets|.deploy-secrets/*|*/.deploy-secrets|*/.deploy-secrets/*)
			return 1
			;;
		frontend/test-results|frontend/test-results/*)
			return 1
			;;
		frontend/playwright-report|frontend/playwright-report/*)
			return 1
			;;
	esac
	return 0
}

package_source() {
	require_cmd git
	require_cmd rsync
	require_cmd tar
	require_cmd shasum

	TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/npcink-m4-preview.XXXXXX")"
	local source_stage="${TMP_DIR}/source"
	local source_list="${TMP_DIR}/source-files"
	local source_bundle="${TMP_DIR}/source.tgz"
	local path=""
	mkdir -p "${source_stage}"

	log "packaging tracked files and allowed non-ignored files"
	while IFS= read -r -d '' path; do
		if ! source_path_allowed "${path}"; then
			continue
		fi
		if [ ! -e "${ROOT_DIR}/${path}" ] && [ ! -L "${ROOT_DIR}/${path}" ]; then
			continue
		fi
		printf '%s\0' "${path}"
	done < <(
		cd "${ROOT_DIR}"
		git ls-files -z --cached --others --exclude-standard
	) > "${source_list}"

	test -s "${source_list}" || fail "source file list is empty"
	rsync -a --from0 --files-from="${source_list}" "${ROOT_DIR}/" "${source_stage}/"
	COPYFILE_DISABLE=1 tar -czf "${source_bundle}" -C "${source_stage}" .
	SOURCE_BUNDLE_PATH="${source_bundle}"
	SOURCE_STAGE_PATH="${source_stage}"
}

source_dirty_state() {
	if git -C "${ROOT_DIR}" diff --quiet &&
		git -C "${ROOT_DIR}" diff --cached --quiet &&
		[ -z "$(git -C "${ROOT_DIR}" ls-files --others --exclude-standard)" ]; then
		printf 'false\n'
	else
		printf 'true\n'
	fi
}

source_dirty_count() {
	git -C "${ROOT_DIR}" status --porcelain=v1 --untracked-files=all | wc -l | tr -d ' '
}

prepare_source_relay() {
	local source_bundle="$1"
	local source_sha="$2"
	local source_bytes=""
	local upload_started="${SECONDS}"

	require_cmd scp
	require_cmd ssh
	source_bytes="$(wc -c < "${source_bundle}" | tr -d ' ')"
	SOURCE_RELAY_DIR="${M4_RELAY_BASE_DIR}/${RUN_ID}"
	SOURCE_RELAY_BUNDLE="${SOURCE_RELAY_DIR}/source-${source_sha}.tgz"
	if [ "${M4_RELAY_HTTP_MODE}" = "nginx" ]; then
		# SSH flattens remote argv; use a non-empty sentinel so later args keep position.
		SOURCE_RELAY_UNIT="none"
		SOURCE_RELAY_URL="http://${M4_RELAY_TAILSCALE_IP}:${M4_RELAY_HTTP_PORT}/${RUN_ID}/$(basename "${SOURCE_RELAY_BUNDLE}")"
	else
		SOURCE_RELAY_UNIT="npcink-m4-source-${RUN_ID}.service"
		SOURCE_RELAY_URL="http://${M4_RELAY_TAILSCALE_IP}:${M4_RELAY_HTTP_PORT}/$(basename "${SOURCE_RELAY_BUNDLE}")"
	fi

	log "acquiring private source-relay lock at ${M4_RELAY_SSH_HOST}"
	ssh "${RELAY_SSH_ARGS[@]}" "${M4_RELAY_SSH_HOST}" bash -s -- \
		"${M4_RELAY_BASE_DIR}" \
		"${SOURCE_RELAY_LOCK_DIR}" \
		"${SOURCE_RELAY_DIR}" \
		"${RUN_ID}" \
		"${M4_RELAY_HTTP_MODE}" \
		"${M4_RELAY_HTTP_GROUP}" <<'REMOTE_RELAY_PREPARE'
set -euo pipefail
base_dir="$1"
lock_dir="$2"
run_dir="$3"
run_id="$4"
http_mode="$5"
http_group="$6"
lock_acquired=0

cleanup_prepare() {
	status=$?
	trap - EXIT
	if [ "${status}" -ne 0 ] && [ "${lock_acquired}" = "1" ]; then
		rm -f "${lock_dir}/owner.txt"
		rmdir "${lock_dir}" >/dev/null 2>&1 || true
		rmdir "${run_dir}" >/dev/null 2>&1 || true
		if [ "${http_mode}" = "transient" ]; then
			rmdir "${base_dir}" >/dev/null 2>&1 || true
		fi
	fi
	exit "${status}"
}
trap cleanup_prepare EXIT

command -v sha256sum >/dev/null
if [ "${http_mode}" = "nginx" ]; then
	command -v getent >/dev/null
	getent group "${http_group}" >/dev/null
	if [ -e "${base_dir}" ] || [ -L "${base_dir}" ]; then
		test -d "${base_dir}"
		test ! -L "${base_dir}"
	fi
	install -d -m 710 -o root -g "${http_group}" "${base_dir}"
else
	command -v curl >/dev/null
	command -v python3 >/dev/null
	command -v systemd-run >/dev/null
	install -d -m 700 "${base_dir}"
fi
if ! mkdir "${lock_dir}" 2>/dev/null; then
	echo "[m4-preview] another source transfer holds ${lock_dir}" >&2
	if [ -f "${lock_dir}/owner.txt" ]; then
		cat "${lock_dir}/owner.txt" >&2
	fi
	exit 75
fi
lock_acquired=1
{
	printf 'run_id=%s\n' "${run_id}"
	printf 'started_at_utc=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
} > "${lock_dir}/owner.txt"
if [ "${http_mode}" = "nginx" ]; then
	test ! -e "${run_dir}"
	test ! -L "${run_dir}"
	install -d -m 700 -o root -g root "${run_dir}"
else
	mkdir "${run_dir}"
	chmod 700 "${run_dir}"
fi
REMOTE_RELAY_PREPARE
	SOURCE_RELAY_ACTIVE=1

	log "uploading source bundle to the private Tailscale relay"
	upload_started="${SECONDS}"
	scp "${RELAY_SCP_ARGS[@]}" "${source_bundle}" \
		"${M4_RELAY_SSH_HOST}:${SOURCE_RELAY_BUNDLE}"
	log "source relay upload complete in $((SECONDS - upload_started))s"

	ssh "${RELAY_SSH_ARGS[@]}" "${M4_RELAY_SSH_HOST}" bash -s -- \
		"${SOURCE_RELAY_BUNDLE}" \
		"${source_bytes}" \
		"${source_sha}" \
		"${M4_RELAY_HTTP_MODE}" \
		"${M4_RELAY_HTTP_GROUP}" \
		"${SOURCE_RELAY_UNIT}" \
		"${M4_RELAY_HTTP_PORT}" \
		"${M4_RELAY_TAILSCALE_IP}" \
		"${SOURCE_RELAY_DIR}" \
		"${SOURCE_RELAY_URL}" <<'REMOTE_RELAY_SERVE'
set -euo pipefail
bundle="$1"
expected_bytes="$2"
expected_sha="$3"
http_mode="$4"
http_group="$5"
unit="$6"
port="$7"
bind_ip="$8"
run_dir="$9"
url="${10}"

actual_bytes="$(stat -c '%s' "${bundle}")"
actual_sha="$(sha256sum "${bundle}" | awk '{print $1}')"
if [ "${actual_bytes}" != "${expected_bytes}" ] || [ "${actual_sha}" != "${expected_sha}" ]; then
	echo '[m4-preview] source relay bundle integrity mismatch' >&2
	exit 65
fi
if [ "${http_mode}" = "nginx" ]; then
	chown root:"${http_group}" "${bundle}"
	chmod 640 "${bundle}"
	chown root:"${http_group}" "${run_dir}"
	chmod 710 "${run_dir}"
	if ! systemctl is-active --quiet nginx; then
		echo '[m4-preview] managed relay Nginx service is not active' >&2
		exit 69
	fi
	exit 0
fi
systemd-run --quiet --collect --unit="${unit}" --property=Restart=no \
	/usr/bin/python3 -m http.server "${port}" --bind "${bind_ip}" --directory "${run_dir}"
for readiness_attempt in 1 2 3 4 5; do
	if curl -fsSI --connect-timeout 2 "${url}" >/dev/null 2>&1; then
		exit 0
	fi
	if ! systemctl is-active --quiet "${unit}"; then
		echo '[m4-preview] source relay HTTP service exited before readiness' >&2
		exit 69
	fi
	sleep 1
done
echo '[m4-preview] source relay HTTP service did not become ready' >&2
exit 69
REMOTE_RELAY_SERVE
	log "source relay ${M4_RELAY_HTTP_MODE} service ready on its Tailscale-only address"
}

upload_and_apply() {
	local mode="$1"
	local acceptance_state="${2:-candidate}"
	local promotion_pr="${3:-none}"
	local source_bundle=""
	local source_sha=""
	local source_revision=""
	local source_branch=""
	local source_dirty=""
	local dirty_count=""
	local runtime_image_input_sha=""
	local frontend_image_input_sha=""
	local deployment_orchestration_sha=""
	local config_input_sha=""
	local frontend_source_sha=""
	local worker_source_sha=""
	local migration_source_sha=""

	package_source
	source_bundle="${SOURCE_BUNDLE_PATH}"
	source_sha="$(shasum -a 256 "${source_bundle}" | awk '{print $1}')"
	source_revision="$(git -C "${ROOT_DIR}" rev-parse HEAD)"
	source_branch="$(git -C "${ROOT_DIR}" symbolic-ref --quiet --short HEAD || printf 'detached')"
	source_dirty="$(source_dirty_state)"
	dirty_count="$(source_dirty_count)"
	if [ "${acceptance_state}" = "candidate" ]; then
		if [ "${source_branch}" != "master" ] && [ "${M4_ALLOW_NON_MASTER_CANDIDATE}" != "1" ]; then
			fail "candidate source branch is ${source_branch}; set NPCINK_CLOUD_M4_ALLOW_NON_MASTER_CANDIDATE=1 for an explicit feature-branch preview"
		fi
		if [ "${source_dirty}" = "true" ] && [ "${M4_ALLOW_DIRTY_CANDIDATE}" != "1" ]; then
			fail "candidate source worktree is dirty (${dirty_count} paths); set NPCINK_CLOUD_M4_ALLOW_DIRTY_CANDIDATE=1 for an explicit dirty preview"
		fi
	fi
	runtime_image_input_sha="$(runtime_image_fingerprint)"
	frontend_image_input_sha="$(frontend_image_fingerprint)"
	deployment_orchestration_sha="$(deployment_orchestration_fingerprint)"
	config_input_sha="$(config_fingerprint)"
	frontend_source_sha="$(frontend_source_fingerprint)"
	worker_source_sha="$(worker_source_fingerprint)"
	migration_source_sha="$(migration_source_fingerprint)"

	log "source revision: ${source_revision}"
	log "source branch: ${source_branch}"
	log "source dirty: ${source_dirty} (${dirty_count} paths)"
	log "acceptance state: ${acceptance_state}"
	log "promotion PR: ${promotion_pr}"
	log "source bundle SHA256: ${source_sha}"
	log "runtime image input SHA256: ${runtime_image_input_sha}"
	log "frontend image input SHA256: ${frontend_image_input_sha}"
	log "deployment orchestration SHA256: ${deployment_orchestration_sha}"
	log "config input SHA256: ${config_input_sha}"
	log "frontend source SHA256: ${frontend_source_sha}"
	log "worker source SHA256: ${worker_source_sha}"
	log "migration source SHA256: ${migration_source_sha}"
	log "source transfer mode: ${M4_SOURCE_TRANSFER_MODE}"
	log "frontend mode: ${M4_FRONTEND_MODE}"

	if [ "${DRY_RUN}" = "1" ]; then
		if [ "${M4_SOURCE_TRANSFER_MODE}" = "relay" ]; then
			log "dry-run: would stage source through ${M4_RELAY_SSH_HOST} and ${M4_RELAY_TAILSCALE_IP}:${M4_RELAY_HTTP_PORT}"
		else
			log "dry-run: would upload source directly to M4"
		fi
		log "dry-run: would ${mode} ${M4_PROJECT_NAME} at ${M4_SSH_HOST}:${M4_REMOTE_DIR}"
		return 0
	fi

	require_cmd scp
	require_cmd ssh
	REMOTE_SOURCE_BUNDLE="/tmp/npcink-ai-cloud-m4-source-${RUN_ID}.tgz"
	if [ "${M4_SOURCE_TRANSFER_MODE}" = "relay" ]; then
		prepare_source_relay "${source_bundle}" "${source_sha}"
	else
		log "uploading source bundle directly to M4 via primary direct path"
		scp "${SCP_ARGS[@]}" "${source_bundle}" "${M4_SSH_HOST}:${REMOTE_SOURCE_BUNDLE}"
		SOURCE_RELAY_URL="none"
	fi

	log "applying source and ${mode} operation under the remote deployment lock"
	ssh "${SSH_ARGS[@]}" "${M4_SSH_HOST}" bash -s -- \
		"${M4_REMOTE_DIR}" \
		"${M4_PROJECT_NAME}" \
		"${REMOTE_SOURCE_BUNDLE}" \
		"${source_sha}" \
		"${source_revision}" \
		"${source_branch}" \
		"${source_dirty}" \
		"${dirty_count}" \
		"${runtime_image_input_sha}" \
		"${frontend_image_input_sha}" \
		"${deployment_orchestration_sha}" \
		"${config_input_sha}" \
		"${frontend_source_sha}" \
		"${worker_source_sha}" \
		"${migration_source_sha}" \
		"${mode}" \
		"${RUN_ID}" \
		"${M4_PORT}" \
		"${M4_POSTGRES_PORT}" \
		"${M4_REDIS_PORT}" \
		"${acceptance_state}" \
		"${promotion_pr}" \
		"${M4_SOURCE_TRANSFER_MODE}" \
		"${SOURCE_RELAY_URL}" \
		"${M4_FRONTEND_MODE}" \
		"${M4_DOCKER_HUB_FALLBACK_REGISTRY}" <<'REMOTE_APPLY'
set -euo pipefail

export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"

remote_dir="$1"
project_name="$2"
source_bundle="$3"
source_sha="$4"
source_revision="$5"
source_branch="$6"
source_dirty="$7"
dirty_count="$8"
runtime_image_input_sha="$9"
frontend_image_input_sha="${10}"
deployment_orchestration_sha="${11}"
config_input_sha="${12}"
frontend_source_sha="${13}"
worker_source_sha="${14}"
migration_source_sha="${15}"
mode="${16}"
run_id="${17}"
preview_port="${18}"
postgres_port="${19}"
redis_port="${20}"
acceptance_state="${21}"
promotion_pr="${22}"
source_transfer_mode="${23}"
source_relay_url="${24}"
export NPCINK_CLOUD_M4_FRONTEND_MODE="${25}"
M4_DOCKER_HUB_FALLBACK_REGISTRY="${26}"

case "${acceptance_state}" in
	candidate)
		[ "${promotion_pr}" = "none" ] || {
			echo '[m4-preview] candidate deployment cannot record a promotion PR' >&2
			exit 64
		}
		;;
	accepted)
		[ "${source_branch}" = "master" ] &&
			[ "${source_dirty}" = "false" ] || {
			echo '[m4-preview] accepted deployment requires clean master source' >&2
			exit 64
		}
		case "${promotion_pr}" in
			''|*[!0-9]*)
				echo '[m4-preview] accepted deployment requires a numeric promotion PR' >&2
				exit 64
				;;
		esac
		;;
	*)
		echo '[m4-preview] invalid acceptance state' >&2
		exit 64
		;;
esac

case "${project_name}" in
	npcink-ai-cloud-m4-preview)
		echo '[m4-preview] legacy project name is forbidden' >&2
		exit 64
		;;
	npcink-ai-cloud-m4-*)
		;;
	*)
		echo '[m4-preview] invalid project name' >&2
		exit 64
		;;
esac
case "${project_name}" in
	*[!a-z0-9_-]*)
		echo '[m4-preview] invalid project-name characters' >&2
		exit 64
		;;
esac

case "${remote_dir}" in
	/Users/muze/docker-workspaces/npcink-ai-cloud-m4-*)
		;;
	*)
		echo '[m4-preview] invalid remote directory' >&2
		exit 64
		;;
esac
case "${remote_dir}" in
	*'/../'*|*'/./'*|*'//'*|*/..|*/.|*[!A-Za-z0-9._/-]*)
		echo '[m4-preview] invalid remote-directory characters' >&2
		exit 64
		;;
esac

cache_dir="$HOME/.cache/${project_name}"
lock_dir="${cache_dir}/operation.lock"
staging="${remote_dir}.incoming.${run_id}"
built_runtime_image_marker="${cache_dir}/built-runtime-image-input.sha256"
built_frontend_image_marker="${cache_dir}/built-frontend-image-input.sha256"
deployed_runtime_image_marker="${cache_dir}/deployed-runtime-image-input.sha256"
deployed_frontend_image_marker="${cache_dir}/deployed-frontend-image-input.sha256"
deployed_orchestration_marker="${cache_dir}/deployed-orchestration-input.sha256"
deployed_config_marker="${cache_dir}/deployed-config-input.sha256"
deployed_frontend_source_marker="${cache_dir}/deployed-frontend-source.sha256"
deployed_frontend_revision_marker="${cache_dir}/deployed-frontend-revision.txt"
deployed_frontend_config_marker="${cache_dir}/deployed-frontend-config.sha256"
deployed_worker_source_marker="${cache_dir}/deployed-worker-source.sha256"
deployed_migration_source_marker="${cache_dir}/deployed-migration-source.sha256"
state_file="${cache_dir}/last-deploy.txt"
docker_config="${cache_dir}/docker-config"
frontend_volume_marker="${cache_dir}/frontend-volume-image.txt"
source_bundle_partial="${source_bundle}.partial"
stack_touched=0
lock_acquired=0
frontend_slot_locks_acquired=0
nginx_config_incoming=""
nginx_config_changed=0
config_changed=1
frontend_source_changed=1
frontend_runtime_revision="${source_revision}"
frontend_recreate_required=0
previous_frontend_revision=""
frontend_resolved_config_sha=""
frontend_config_changed=1
worker_restart_required=1
migration_required=1
runtime_image_needs_build=1
frontend_image_needs_build=1
runtime_image_needs_deploy=1
frontend_image_needs_deploy=1
deployment_orchestration_changed=1
prefetch_archive=""
package_proxy_pid=""
package_proxy_ready=""
package_proxy_port="18081"
package_proxy_cache_dir="${cache_dir}/package-proxy"
package_proxy_cache_max_bytes="2147483648"
package_proxy_cache_max_age_seconds="1209600"
pip_index_secret=""
pip_trusted_host_secret=""

if [ -f "${deployed_config_marker}" ] &&
	[ "$(cat "${deployed_config_marker}")" = "${config_input_sha}" ]; then
	config_changed=0
fi
if [ -f "${deployed_worker_source_marker}" ] &&
	[ ! -L "${deployed_worker_source_marker}" ] &&
	[ "$(cat "${deployed_worker_source_marker}")" = "${worker_source_sha}" ]; then
	worker_restart_required=0
fi
if [ -f "${deployed_migration_source_marker}" ] &&
	[ ! -L "${deployed_migration_source_marker}" ] &&
	[ "$(cat "${deployed_migration_source_marker}")" = "${migration_source_sha}" ]; then
	migration_required=0
fi
if [ -f "${deployed_frontend_source_marker}" ] &&
	[ ! -L "${deployed_frontend_source_marker}" ] &&
	[ "$(cat "${deployed_frontend_source_marker}")" = "${frontend_source_sha}" ] &&
	[ -f "${deployed_frontend_revision_marker}" ] &&
	[ ! -L "${deployed_frontend_revision_marker}" ]; then
	previous_frontend_revision="$(cat "${deployed_frontend_revision_marker}")"
	if [[ "${previous_frontend_revision}" =~ ^[0-9a-f]{40}$ ]]; then
		frontend_source_changed=0
		frontend_runtime_revision="${previous_frontend_revision}"
	fi
fi
export NPCINK_CLOUD_FRONTEND_REVISION="${frontend_runtime_revision}"
export NPCINK_CLOUD_DEPLOYMENT_SOURCE_REVISION="${source_revision}"
export NPCINK_CLOUD_DEPLOYMENT_SOURCE_DIRTY="${source_dirty}"
export NPCINK_CLOUD_DEPLOYMENT_RELEASE="m4-preview"
export NPCINK_CLOUD_DEPLOYMENT_CREATED_AT="$(date -u +%Y-%m-%dT%H:%M:%SZ)"

release_frontend_slot_operation_locks() {
	local slot=""
	local slot_lock_dir=""
	while [ "${frontend_slot_locks_acquired}" -gt 0 ]; do
		slot="${frontend_slot_locks_acquired}"
		slot_lock_dir="${frontend_slot_state_base}/slot-${slot}/operation.lock"
		rm -f "${slot_lock_dir}/owner.txt"
		rmdir "${slot_lock_dir}" >/dev/null 2>&1 || true
		frontend_slot_locks_acquired=$((frontend_slot_locks_acquired - 1))
	done
}

cleanup_remote() {
	status=$?
	trap - EXIT INT TERM
	if [ -n "${package_proxy_pid}" ]; then
		kill "${package_proxy_pid}" >/dev/null 2>&1 || true
		wait "${package_proxy_pid}" >/dev/null 2>&1 || true
	fi
	rm -f "${source_bundle}" "${source_bundle_partial}"
	if [ -n "${prefetch_archive}" ]; then
		rm -f "${prefetch_archive}"
	fi
	for runtime_file in "${package_proxy_ready}" "${pip_index_secret}" "${pip_trusted_host_secret}"; do
		if [ -n "${runtime_file}" ]; then
			rm -f "${runtime_file}"
		fi
	done
	if [ -d "${staging}" ]; then
		find "${staging}" -depth -delete
	fi
	if [ -n "${nginx_config_incoming}" ]; then
		rm -f "${nginx_config_incoming}"
	fi
	if [ "${status}" -ne 0 ] && [ "${stack_touched}" = "1" ]; then
		for cleanup_service in api frontend proxy worker callback-worker ops-worker; do
			for container_id in $(
				docker ps -q \
					--filter "label=com.docker.compose.project=${project_name}" \
					--filter "label=com.docker.compose.service=${cleanup_service}"
			); do
				observed_project="$(
					docker inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' \
						"${container_id}" 2>/dev/null || true
				)"
				observed_service="$(
					docker inspect -f '{{index .Config.Labels "com.docker.compose.service"}}' \
						"${container_id}" 2>/dev/null || true
				)"
				if [ "${observed_project}" = "${project_name}" ] &&
					[ "${observed_service}" = "${cleanup_service}" ]; then
					docker stop "${container_id}" >/dev/null 2>&1 || true
				fi
			done
		done
	fi
	release_frontend_slot_operation_locks
	if [ "${lock_acquired}" = "1" ]; then
		rm -f "${lock_dir}/owner.txt"
		rmdir "${lock_dir}" >/dev/null 2>&1 || true
	fi
	exit "${status}"
}
trap cleanup_remote EXIT INT TERM

mkdir -p "${cache_dir}"
if ! mkdir "${lock_dir}" 2>/dev/null; then
	echo "[m4-preview] another operation holds ${lock_dir}" >&2
	if [ -f "${lock_dir}/owner.txt" ]; then
		cat "${lock_dir}/owner.txt" >&2
	fi
	exit 75
fi
lock_acquired=1
{
	printf 'pid=%s\n' "$$"
	printf 'run_id=%s\n' "${run_id}"
	printf 'started_at_utc=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
} > "${lock_dir}/owner.txt"

command -v docker >/dev/null
command -v cmp >/dev/null
command -v install >/dev/null
command -v mv >/dev/null
command -v rsync >/dev/null
command -v shasum >/dev/null

# BEGIN frontend dependency volume consumer guard
read_preview_state_value() {
	local key="$1"
	local file="$2"
	sed -n "s/^${key}=//p" "${file}" | head -n 1
}

normalize_preview_label() {
	local value="$1"
	local sanitized=""
	case "${value}" in
		''|'<no value>') printf 'unknown\n' ;;
		*)
			sanitized="$(
				printf '%s' "${value}" | LC_ALL=C tr -cd '[:alnum:]._:@/+-'
			)"
			if [ "${sanitized}" = "${value}" ]; then
				printf '%s\n' "${value}"
			else
				printf 'invalid\n'
			fi
			;;
	esac
}

acquire_frontend_slot_operation_locks() {
	local slot=""
	local slot_state_dir=""
	local slot_lock_dir=""
	for slot in 1 2 3; do
		slot_state_dir="${frontend_slot_state_base}/slot-${slot}"
		slot_lock_dir="${slot_state_dir}/operation.lock"
		mkdir -p "${slot_state_dir}"
		if ! mkdir "${slot_lock_dir}" 2>/dev/null; then
			echo "[m4-preview] another operation holds frontend slot ${slot}; dependency-volume refresh refused" >&2
			if [ -f "${slot_lock_dir}/owner.txt" ]; then
				cat "${slot_lock_dir}/owner.txt" >&2
			fi
			release_frontend_slot_operation_locks
			return 75
		fi
		frontend_slot_locks_acquired="${slot}"
		{
			printf 'pid=%s\n' "$$"
			printf 'run_id=%s\n' "${run_id}"
			printf 'owner=primary-dependency-volume-refresh\n'
			printf 'started_at_utc=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
		} > "${slot_lock_dir}/owner.txt"
	done
}

verify_frontend_dependency_volume_labels() {
	local frontend_volume="$1"
	local volume_project=""
	local volume_key=""
	if ! volume_project="$(
		docker volume inspect -f '{{index .Labels "com.docker.compose.project"}}' \
			"${frontend_volume}"
	)"; then
		return 1
	fi
	if ! volume_key="$(
		docker volume inspect -f '{{index .Labels "com.docker.compose.volume"}}' \
			"${frontend_volume}"
	)"; then
		return 1
	fi
	if [ "${volume_project}" != "${project_name}" ] ||
		[ "${volume_key}" != "cloud-frontend-node-modules-dev" ]; then
		return 1
	fi
	return 0
}

resolve_current_primary_frontend_id() {
	local primary_ids=""
	local primary_count=0
	local primary_id=""
	if ! primary_ids="$("${primary_compose[@]}" ps -a -q frontend)"; then
		echo '[m4-preview] unable to resolve the current primary frontend container' >&2
		return 75
	fi
	primary_ids="$(printf '%s\n' "${primary_ids}" | sed '/^$/d')"
	if [ -n "${primary_ids}" ]; then
		primary_count="$(printf '%s\n' "${primary_ids}" | wc -l | tr -d ' ')"
	fi
	case "${primary_count}" in
		0) return 0 ;;
		1)
			if ! primary_id="$(docker inspect -f '{{.Id}}' "${primary_ids}")" ||
				[ -z "${primary_id}" ]; then
				echo '[m4-preview] unable to canonicalize the current primary frontend container ID' >&2
				return 75
			fi
			printf '%s\n' "${primary_id}"
			;;
		*)
			echo "[m4-preview] multiple current primary frontend containers found (${primary_count}); deploy refused" >&2
			return 75
			;;
	esac
}

guard_frontend_dependency_volume_consumers() {
	local frontend_volume="$1"
	local volume_names=""
	local volume_name=""
	local exact_volume_found=0
	local expected_primary_id=""
	local consumer_ids=""
	local external_consumer_found=0
	local consumer_id=""
	local consumer_record=""
	local consumer_canonical_id=""
	local consumer_name=""
	local consumer_project=""
	local consumer_service=""
	local consumer_oneoff=""
	local consumer_kind=""
	local consumer_slot=""
	local consumer_owner=""
	local consumer_expires=""
	local consumer_revision=""
	local lease_status=""
	local backend_lease_status=""
	local slot_state_file=""
	local slot_owner=""
	local slot_expiry=""
	local slot_primary=""
	local primary_acceptance=""
	local primary_revision=""
	local consumer_status=""
	if ! volume_names="$(
		docker volume ls --quiet --filter "name=${frontend_volume}"
	)"; then
		echo "[m4-preview] unable to enumerate the exact frontend dependency volume ${frontend_volume}" >&2
		return 75
	fi
	for volume_name in ${volume_names}; do
		if [ "${volume_name}" = "${frontend_volume}" ]; then
			exact_volume_found=1
			break
		fi
	done
	if [ "${exact_volume_found}" = "0" ]; then
		return 0
	fi
	if ! verify_frontend_dependency_volume_labels "${frontend_volume}"; then
		echo "[m4-preview] unable to verify labels for frontend dependency volume ${frontend_volume}" >&2
		return 75
	fi
	if ! expected_primary_id="$(resolve_current_primary_frontend_id)"; then
		return 75
	fi
	if ! consumer_ids="$(
		docker ps -a -q --filter "volume=${frontend_volume}"
	)"; then
		echo "[m4-preview] unable to enumerate consumers of ${frontend_volume}" >&2
		return 75
	fi

	for consumer_id in ${consumer_ids}; do
		if ! consumer_record="$(
			docker inspect -f \
				'{{.Id}}|{{.Name}}|{{index .Config.Labels "com.docker.compose.project"}}|{{index .Config.Labels "com.docker.compose.service"}}|{{index .Config.Labels "com.docker.compose.oneoff"}}|{{index .Config.Labels "top.mqzj.npcink.preview.kind"}}|{{index .Config.Labels "top.mqzj.npcink.preview.slot"}}|{{index .Config.Labels "top.mqzj.npcink.preview.owner"}}|{{index .Config.Labels "top.mqzj.npcink.preview.expires-at"}}|{{index .Config.Labels "top.mqzj.npcink.preview.source-revision"}}' \
				"${consumer_id}"
		)"; then
			echo "[m4-preview] unable to inspect a consumer of ${frontend_volume}" >&2
			return 75
		fi
		IFS='|' read -r \
			consumer_canonical_id consumer_name consumer_project consumer_service consumer_oneoff \
			consumer_kind consumer_slot consumer_owner consumer_expires consumer_revision \
			<<<"${consumer_record}"
		if [ -z "${consumer_canonical_id}" ]; then
			echo "[m4-preview] unable to canonicalize a consumer of ${frontend_volume}" >&2
			return 75
		fi
		consumer_name="$(normalize_preview_label "${consumer_name#/}")"
		consumer_project="$(normalize_preview_label "${consumer_project}")"
		consumer_service="$(normalize_preview_label "${consumer_service}")"
		consumer_oneoff="$(normalize_preview_label "${consumer_oneoff}")"
		consumer_kind="$(normalize_preview_label "${consumer_kind}")"
		consumer_slot="$(normalize_preview_label "${consumer_slot}")"
		consumer_owner="$(normalize_preview_label "${consumer_owner}")"
		consumer_expires="$(normalize_preview_label "${consumer_expires}")"
		consumer_revision="$(normalize_preview_label "${consumer_revision}")"

		lease_status="not_applicable"
		backend_lease_status="not_applicable"
		if [ "${consumer_kind}" = "frontend-slot" ]; then
			lease_status="unknown"
			backend_lease_status="unknown"
			case "${consumer_slot}" in
				1|2|3)
					slot_state_file="${frontend_slot_state_base}/slot-${consumer_slot}/state.txt"
					if [ -f "${slot_state_file}" ]; then
						slot_owner="$(read_preview_state_value owner "${slot_state_file}")"
						slot_expiry="$(
							read_preview_state_value expires_at_epoch "${slot_state_file}"
						)"
						slot_primary="$(
							read_preview_state_value primary_source_revision "${slot_state_file}"
						)"
						if [ "${consumer_owner}" = "unknown" ] && [ -n "${slot_owner}" ]; then
							consumer_owner="${slot_owner}"
						fi
						case "${slot_expiry}" in
							''|*[!0-9]*) lease_status="unknown" ;;
							*)
								if [ "${slot_expiry}" -gt "$(date +%s)" ]; then
									lease_status="active"
								else
									lease_status="expired"
								fi
								;;
						esac
						primary_acceptance=""
						primary_revision=""
						if [ -f "${state_file}" ]; then
							primary_acceptance="$(
								read_preview_state_value acceptance_state "${state_file}"
							)"
							primary_revision="$(
								read_preview_state_value source_revision "${state_file}"
							)"
						fi
						if [ "${primary_acceptance}" = "accepted" ] &&
							[ -n "${slot_primary}" ] &&
							[ "${slot_primary}" = "${primary_revision}" ]; then
							backend_lease_status="stable"
						else
							backend_lease_status="drifted"
						fi
					fi
					;;
			esac
		fi

		if [ -n "${expected_primary_id}" ] &&
			[ "${consumer_canonical_id}" = "${expected_primary_id}" ] &&
			[ "${consumer_project}" = "${project_name}" ] &&
			[ "${consumer_service}" = "frontend" ] &&
			[ "${consumer_oneoff}" = "False" ]; then
			consumer_status="primary_expected"
		else
			consumer_status="external_blocking"
			external_consumer_found=1
		fi
		printf '%s\n' \
			"[m4-preview] frontend_volume_consumer=${consumer_name}|status=${consumer_status}|project=${consumer_project}|service=${consumer_service}|owner=${consumer_owner}|slot=${consumer_slot}|lease_status=${lease_status}|backend_lease_status=${backend_lease_status}|expires_at=${consumer_expires}|source_revision=${consumer_revision}" \
			>&2
		if [ "${consumer_status}" = "external_blocking" ]; then
			case "${consumer_slot}" in
				1|2|3)
					printf '%s\n' \
						"[m4-preview] inspect with: pnpm run m4:frontend:status -- --slot ${consumer_slot}" \
						>&2
					if [ "${consumer_owner}" != "unknown" ]; then
						printf '%s\n' \
							"[m4-preview] after owner coordination, release only with: pnpm run m4:frontend:release -- --slot ${consumer_slot} --owner ${consumer_owner}" \
							>&2
					else
						printf '%s\n' \
							"[m4-preview] resolve the slot owner through m4:frontend:status before any controlled release" \
							>&2
					fi
					;;
			esac
		fi
	done

	if [ "${external_consumer_found}" = "1" ]; then
		echo "[m4-preview] external consumer holds ${frontend_volume}; deploy refused before live source sync, build, or primary runtime mutation" >&2
		echo '[m4-preview] active, expired, and drifted leases are never released automatically' >&2
		return 75
	fi
	return 0
}
# END frontend dependency volume consumer guard

case "${source_transfer_mode}" in
	relay)
		command -v curl >/dev/null
		rm -f "${source_bundle_partial}"
		download_started="${SECONDS}"
		curl --fail --location --silent --show-error \
			--retry 3 \
			--retry-all-errors \
			--retry-delay 1 \
			--continue-at - \
			--connect-timeout 10 \
			--max-time 900 \
			--speed-limit 1024 \
			--speed-time 20 \
			--output "${source_bundle_partial}" \
			"${source_relay_url}"
		mv "${source_bundle_partial}" "${source_bundle}"
		echo "[m4-preview] source relay download complete in $((SECONDS - download_started))s"
		;;
	direct)
		test -f "${source_bundle}" || {
			echo '[m4-preview] direct source bundle is missing' >&2
			exit 66
		}
		;;
	*)
		echo '[m4-preview] invalid source transfer mode' >&2
		exit 64
		;;
esac

actual_sha="$(shasum -a 256 "${source_bundle}" | awk '{print $1}')"
if [ "${actual_sha}" != "${source_sha}" ]; then
	echo '[m4-preview] source bundle checksum mismatch' >&2
	exit 65
fi

test -d "${remote_dir}" || {
	echo "[m4-preview] remote directory missing: ${remote_dir}" >&2
	exit 66
}
test ! -L "${remote_dir}" || {
	echo "[m4-preview] remote directory must not be a symlink: ${remote_dir}" >&2
	exit 66
}
resolved_remote_dir="$(cd "${remote_dir}" && pwd -P)"
test "${resolved_remote_dir}" = "${remote_dir}" || {
	echo "[m4-preview] remote directory is not canonical: ${remote_dir}" >&2
	exit 66
}
test -f "${remote_dir}/.env" || {
	echo "[m4-preview] protected ${remote_dir}/.env is missing" >&2
	exit 66
}
test -f "${remote_dir}/.env.local" || {
	echo "[m4-preview] protected ${remote_dir}/.env.local is missing" >&2
	exit 66
}
chmod 600 "${remote_dir}/.env" "${remote_dir}/.env.local"

mkdir -p "${docker_config}"
if [ ! -e "${docker_config}/cli-plugins" ] && [ -d "$HOME/.docker/cli-plugins" ]; then
	ln -s "$HOME/.docker/cli-plugins" "${docker_config}/cli-plugins"
fi
if [ ! -f "${docker_config}/config.json" ]; then
	printf '{}\n' > "${docker_config}/config.json"
fi
export DOCKER_CONFIG="${docker_config}"
export COMPOSE_PARALLEL_LIMIT=1
export NPCINK_CLOUD_M4_PORT="${preview_port}"
export NPCINK_CLOUD_M4_POSTGRES_PORT="${postgres_port}"
export NPCINK_CLOUD_M4_REDIS_PORT="${redis_port}"

runtime_image='npcink-ai-cloud-runtime:m4-dev'
frontend_image='npcink-ai-cloud-frontend:m4-dev'
frontend_volume="${project_name}_cloud-frontend-node-modules-dev"
frontend_slot_state_base="${HOME}/.cache/npcink-ai-cloud-m4-frontend-slots"
primary_compose=(
	docker compose
	-p "${project_name}"
	--env-file "${remote_dir}/.env"
	--env-file "${remote_dir}/.env.local"
	--profile runtime
	--profile callback
	--profile ops
	-f "${remote_dir}/docker-compose.dev.yml"
	-f "${remote_dir}/docker-compose.m4-preview.yml"
)

if [ -e "${staging}" ] || [ -L "${staging}" ]; then
	echo "[m4-preview] staging path already exists: ${staging}" >&2
	exit 66
fi
mkdir -p "${staging}"
tar -xzf "${source_bundle}" -C "${staging}"
test -f "${staging}/docker-compose.dev.yml"
test -f "${staging}/docker-compose.m4-preview.yml"
test -f "${staging}/deploy/nginx.m4-preview.conf"
test -f "${staging}/scripts/m4-package-proxy.py"
test -f "${staging}/scripts/redact-m4-preview-logs.py"

# BEGIN staged runtime input validation
validate_staged_runtime_inputs() {
	local candidate_compose=()
	ln -s "${remote_dir}/.env" "${staging}/.env"
	ln -s "${remote_dir}/.env.local" "${staging}/.env.local"
	candidate_compose=(
		docker compose
		-p "${project_name}"
		--env-file "${staging}/.env"
		--env-file "${staging}/.env.local"
		--profile runtime
		--profile callback
		--profile ops
		-f "${staging}/docker-compose.dev.yml"
		-f "${staging}/docker-compose.m4-preview.yml"
	)
	"${candidate_compose[@]}" config --quiet
	docker run --rm --pull never --network none \
		--mount "type=bind,src=${staging}/deploy/nginx.m4-preview.conf,dst=/etc/nginx/conf.d/default.conf,readonly" \
		nginx:1.27-alpine nginx -t >/dev/null
}
# END staged runtime input validation

validate_staged_runtime_inputs

# Prepared and deployed markers stay separate so prepare can cache one image
# without allowing sync to activate it before a successful deploy.
if [ -f "${built_runtime_image_marker}" ] &&
	[ ! -L "${built_runtime_image_marker}" ] &&
	[ "$(cat "${built_runtime_image_marker}")" = "${runtime_image_input_sha}" ] &&
	docker image inspect "${runtime_image}" >/dev/null 2>&1; then
	runtime_image_needs_build=0
fi
if [ -f "${built_frontend_image_marker}" ] &&
	[ ! -L "${built_frontend_image_marker}" ] &&
	[ "$(cat "${built_frontend_image_marker}")" = "${frontend_image_input_sha}" ] &&
	docker image inspect "${frontend_image}" >/dev/null 2>&1; then
	frontend_image_needs_build=0
fi
if [ -f "${deployed_runtime_image_marker}" ] &&
	[ ! -L "${deployed_runtime_image_marker}" ] &&
	[ "$(cat "${deployed_runtime_image_marker}")" = "${runtime_image_input_sha}" ]; then
	runtime_image_needs_deploy=0
fi
if [ -f "${deployed_frontend_image_marker}" ] &&
	[ ! -L "${deployed_frontend_image_marker}" ] &&
	[ "$(cat "${deployed_frontend_image_marker}")" = "${frontend_image_input_sha}" ]; then
	frontend_image_needs_deploy=0
fi
if [ -f "${deployed_orchestration_marker}" ] &&
	[ ! -L "${deployed_orchestration_marker}" ] &&
	[ "$(cat "${deployed_orchestration_marker}")" = "${deployment_orchestration_sha}" ]; then
	deployment_orchestration_changed=0
fi

echo "[m4-preview] image-plan runtime_build=${runtime_image_needs_build} frontend_build=${frontend_image_needs_build} runtime_deploy=${runtime_image_needs_deploy} frontend_deploy=${frontend_image_needs_deploy} orchestration_changed=${deployment_orchestration_changed}"

if [ "${mode}" = "sync" ]; then
	if [ "${runtime_image_needs_build}" = "1" ] ||
		[ "${frontend_image_needs_build}" = "1" ]; then
		if [ "${acceptance_state}" = "accepted" ]; then
			echo "[m4-preview] dependency inputs changed; rerun m4:preview:promote -- --pr ${promotion_pr} --deploy" >&2
		else
			echo '[m4-preview] dependency inputs changed; run m4:preview:deploy' >&2
		fi
		exit 42
	fi
	if [ "${runtime_image_needs_deploy}" = "1" ] ||
		[ "${frontend_image_needs_deploy}" = "1" ]; then
		if [ "${acceptance_state}" = "accepted" ]; then
			echo "[m4-preview] prepared image inputs are not deployed; rerun m4:preview:promote -- --pr ${promotion_pr} --deploy" >&2
		else
			echo '[m4-preview] prepared image inputs are not deployed; run m4:preview:deploy' >&2
		fi
		exit 42
	fi
	if [ "${deployment_orchestration_changed}" = "1" ]; then
		if [ "${acceptance_state}" = "accepted" ]; then
			echo "[m4-preview] deployment orchestration changed; rerun m4:preview:promote -- --pr ${promotion_pr} --deploy" >&2
		else
			echo '[m4-preview] deployment orchestration changed; run m4:preview:deploy' >&2
		fi
		exit 44
	fi
	if [ ! -f "${deployed_config_marker}" ] ||
		[ "$(cat "${deployed_config_marker}")" != "${config_input_sha}" ]; then
		if [ "${acceptance_state}" = "accepted" ]; then
			echo "[m4-preview] Compose or proxy inputs changed; rerun m4:preview:promote -- --pr ${promotion_pr} --deploy" >&2
		else
			echo '[m4-preview] Compose or proxy inputs changed; run m4:preview:deploy' >&2
		fi
		exit 43
	fi
fi

frontend_volume_refresh_required=0
if [ "${mode}" = "deploy" ]; then
	if [ "${frontend_image_needs_build}" = "1" ]; then
		frontend_volume_refresh_required=1
	elif docker image inspect "${frontend_image}" >/dev/null 2>&1; then
		current_frontend_descriptor="$(
			docker image inspect -f '{{.Id}}' "${frontend_image}"
		)"
		previous_frontend_descriptor=""
		if [ -f "${frontend_volume_marker}" ]; then
			previous_frontend_descriptor="$(cat "${frontend_volume_marker}")"
		fi
		if [ "${current_frontend_descriptor}" != "${previous_frontend_descriptor}" ]; then
			frontend_volume_refresh_required=1
		fi
	fi
	if [ "${frontend_volume_refresh_required}" = "1" ]; then
		acquire_frontend_slot_operation_locks
		guard_frontend_dependency_volume_consumers "${frontend_volume}"
	fi
fi

if [ "${mode}" = "prepare" ]; then
	work_dir="${staging}"
else
	if ! cmp -s \
		"${staging}/deploy/nginx.m4-preview.conf" \
		"${remote_dir}/deploy/nginx.m4-preview.conf"; then
		nginx_config_changed=1
	fi
	stack_touched=1
	# BEGIN atomic M4 source commit
	rsync -a --delay-updates --delete-delay \
		--exclude '.env' \
		--exclude '.env.local' \
		--exclude '.env.deploy' \
		--exclude '.git' \
		--exclude '.runtime' \
		--exclude '.venv' \
		--exclude '.pytest_cache' \
		--exclude '.mypy_cache' \
		--exclude '.ruff_cache' \
		--exclude '__pycache__' \
		--exclude 'build' \
		--exclude 'dist' \
		--exclude 'node_modules' \
		--exclude 'frontend/.next' \
		--exclude 'frontend/node_modules' \
		--exclude 'frontend/playwright-report' \
		--exclude 'frontend/test-results' \
		--exclude 'deploy/nginx.m4-preview.conf' \
		"${staging}/" "${remote_dir}/"
	if [ "${nginx_config_changed}" = "1" ]; then
		nginx_config_incoming="${remote_dir}/deploy/.nginx.m4-preview.conf.${run_id}.incoming"
		test ! -e "${nginx_config_incoming}"
		install -m 644 \
			"${staging}/deploy/nginx.m4-preview.conf" \
			"${nginx_config_incoming}"
		test "$(shasum -a 256 "${nginx_config_incoming}" | awk '{print $1}')" = \
			"$(shasum -a 256 "${staging}/deploy/nginx.m4-preview.conf" | awk '{print $1}')"
		mv -f "${nginx_config_incoming}" \
			"${remote_dir}/deploy/nginx.m4-preview.conf"
		nginx_config_incoming=""
	fi
	# END atomic M4 source commit
	work_dir="${remote_dir}"
fi

cd "${work_dir}"
compose=(
	docker compose
	-p "${project_name}"
	--env-file .env
	--env-file .env.local
	--profile runtime
	--profile callback
	--profile ops
	-f docker-compose.dev.yml
	-f docker-compose.m4-preview.yml
)

"${compose[@]}" config --quiet

proxy_id="$("${compose[@]}" ps -a -q proxy)"
if [ -n "${proxy_id}" ]; then
	proxy_state="$(docker inspect -f '{{.State.Status}}' "${proxy_id}")"
	if [ "${proxy_state}" != "running" ] ||
		! docker exec "${proxy_id}" test -f /etc/nginx/conf.d/default.conf; then
		nginx_config_changed=1
		echo '[m4-preview] proxy config mount is unavailable; recreate required'
	fi
fi
frontend_resolved_config_sha="$(
	"${compose[@]}" config --format json |
		python3 -c '
import hashlib
import json
import sys

payload = json.load(sys.stdin)
frontend = payload.get("services", {}).get("frontend")
if not isinstance(frontend, dict):
    raise SystemExit("[m4-preview] resolved frontend service config is missing")
encoded = json.dumps(
    frontend,
    ensure_ascii=True,
    sort_keys=True,
    separators=(",", ":"),
).encode("utf-8")
print(hashlib.sha256(encoded).hexdigest())
'
)"
if [ -f "${deployed_frontend_config_marker}" ] &&
	[ ! -L "${deployed_frontend_config_marker}" ] &&
	[ "$(cat "${deployed_frontend_config_marker}")" = "${frontend_resolved_config_sha}" ]; then
	frontend_config_changed=0
fi

if [ "${mode}" != "prepare" ] && [ "${migration_required}" = "0" ]; then
	if "${compose[@]}" exec --interactive=false -T api sh -ec '
expected="$(alembic heads 2>/dev/null)"
current="$(alembic current 2>/dev/null)"
[ -n "${expected}" ] && [ "${current}" = "${expected}" ]
'; then
		echo '[m4-preview] live database revision matches the expected Alembic head'
	else
		migration_required=1
		echo '[m4-preview] live database revision drifted; Alembic upgrade required'
	fi
fi

if [ "${mode}" != "prepare" ]; then
	if [ "${frontend_source_changed}" = "1" ] ||
		[ "${frontend_config_changed}" = "1" ] ||
		[ "${frontend_volume_refresh_required}" = "1" ] ||
		[ -z "$("${compose[@]}" ps -q frontend)" ]; then
		frontend_recreate_required=1
	fi
	echo "[m4-preview] service-plan migration=${migration_required} worker_restart=${worker_restart_required} frontend_recreate=${frontend_recreate_required} frontend_source_changed=${frontend_source_changed} frontend_config_changed=${frontend_config_changed} config_changed=${config_changed} frontend_volume_refresh=${frontend_volume_refresh_required}"
fi

python_base_image='npcink-ai-cloud-base-python:m4-pinned'
uv_base_image='npcink-ai-cloud-base-uv:m4-pinned'
node_base_image='npcink-ai-cloud-base-node:m4-current'
base_cache_dir="${cache_dir}/base-images"
mkdir -p "${base_cache_dir}/layers"
package_proxy_url=""

# Upstream registries are slow/unreachable from M4 without the VPN. Route the
# package proxy's upstream fetches through the VPN HTTP proxy when it is up;
# fall back to direct fetches otherwise. Set to "off" to force direct.
m4_upstream_proxy_setting="${NPCINK_CLOUD_M4_UPSTREAM_PROXY:-auto}"
m4_upstream_proxy_default="http://127.0.0.1:7890"

resolve_upstream_proxy() {
	local candidate="${m4_upstream_proxy_setting}"
	case "${candidate}" in
		off|none|direct|"") return 0 ;;
		auto) candidate="${m4_upstream_proxy_default}" ;;
	esac
	if curl -fsS -o /dev/null --max-time 5 -x "${candidate}" https://pypi.org/simple/ >/dev/null 2>&1; then
		printf '%s\n' "${candidate}"
	else
		echo "[m4-preview] upstream proxy ${candidate} unreachable; package proxy fetches upstream directly" >&2
	fi
}

start_package_proxy() {
	package_proxy_ready="${cache_dir}/package-proxy-${run_id}.port"
	rm -f "${package_proxy_ready}"
	local upstream_proxy
	upstream_proxy="$(resolve_upstream_proxy)"
	[ -z "${upstream_proxy}" ] || echo "[m4-preview] package proxy upstream via ${upstream_proxy}"
	python3 scripts/m4-package-proxy.py \
		--upstream-proxy "${upstream_proxy}" \
		--bind 127.0.0.1 \
		--port "${package_proxy_port}" \
		--cache-dir "${package_proxy_cache_dir}" \
		--cache-max-bytes "${package_proxy_cache_max_bytes}" \
		--cache-max-age-seconds "${package_proxy_cache_max_age_seconds}" \
		--ready-file "${package_proxy_ready}" &
	package_proxy_pid=$!

	proxy_port=""
	for attempt in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do
		if ! kill -0 "${package_proxy_pid}" 2>/dev/null; then
			echo '[m4-preview] M4 package proxy exited before readiness' >&2
			return 1
		fi
		if [ -s "${package_proxy_ready}" ]; then
			proxy_port="$(cat "${package_proxy_ready}")"
			if curl -fsS "http://127.0.0.1:${proxy_port}/health" >/dev/null; then
				break
			fi
		fi
		sleep 0.2
	done
	case "${proxy_port}" in
		''|*[!0-9]*)
			echo '[m4-preview] M4 package proxy did not publish a valid port' >&2
			return 1
			;;
	esac

	package_proxy_url="http://host.docker.internal:${proxy_port}"
	docker run --rm --pull never "${python_base_image}" \
		python -c \
		"import urllib.request; assert urllib.request.urlopen('${package_proxy_url}/health', timeout=5).status == 200"

	pip_index_secret="${cache_dir}/pip-index-${run_id}.txt"
	pip_trusted_host_secret="${cache_dir}/pip-trusted-host-${run_id}.txt"
	printf '%s\n' "${package_proxy_url}/pypi/simple/" > "${pip_index_secret}"
	printf '%s\n' 'host.docker.internal' > "${pip_trusted_host_secret}"
	chmod 600 "${pip_index_secret}" "${pip_trusted_host_secret}"
	echo "[m4-preview] loopback package proxy ready on M4 (${proxy_port})"
}

stop_package_proxy() {
	if [ -n "${package_proxy_pid}" ]; then
		kill "${package_proxy_pid}" >/dev/null 2>&1 || true
		wait "${package_proxy_pid}" >/dev/null 2>&1 || true
		package_proxy_pid=""
	fi
	for runtime_file in "${package_proxy_ready}" "${pip_index_secret}" "${pip_trusted_host_secret}"; do
		if [ -n "${runtime_file}" ]; then
			rm -f "${runtime_file}"
		fi
	done
	package_proxy_ready=""
	pip_index_secret=""
	pip_trusted_host_secret=""
}

prefetch_base_image() {
	remote_ref="$1"
	local_ref="$2"
	marker_name="$3"
	expected_digest="$4"
	fallback_ref="${5:-}"
	marker_file="${base_cache_dir}/${marker_name}.txt"

	command -v crane >/dev/null 2>&1 || {
		echo '[m4-preview] crane is required on M4; install it with: HOMEBREW_NO_AUTO_UPDATE=1 brew install crane' >&2
		return 1
	}

	local_descriptor_current=""
	if docker image inspect "${local_ref}" >/dev/null 2>&1; then
		local_descriptor_current="$(docker image inspect -f '{{.Id}}' "${local_ref}")"
	fi
	if [ -n "${local_descriptor_current}" ] &&
		[ -f "${marker_file}" ] &&
		[ -n "${expected_digest}" ] &&
		grep -Fqx "remote_digest=${expected_digest}" "${marker_file}" &&
		grep -Fqx "local_descriptor=${local_descriptor_current}" "${marker_file}" &&
		grep -Eq '^config_digest=sha256:[0-9a-f]{64}$' "${marker_file}"; then
		echo "[m4-preview] base image cached locally: ${marker_name} (${expected_digest})"
		return 0
	fi

	remote_digest=""
	remote_config_digest=""
	remote_ref_used=""
	for candidate_ref in "${remote_ref}" "${fallback_ref}"; do
		[ -n "${candidate_ref}" ] || continue
		candidate_digest=""
		if ! candidate_digest="$(crane digest "${candidate_ref}" 2>/dev/null)"; then
			if [ "${candidate_ref}" = "${remote_ref}" ] && [ -n "${fallback_ref}" ]; then
				echo "[m4-preview] primary base-image source unavailable; trying digest-locked fallback for ${marker_name}" >&2
			fi
			continue
		fi
		if [ -n "${expected_digest}" ] && [ "${candidate_digest}" != "${expected_digest}" ]; then
			echo "[m4-preview] base-image digest mismatch: ${marker_name}" >&2
			continue
		fi
		candidate_config_digest=""
		if ! candidate_config_digest="$(
			crane manifest --platform linux/arm64 "${candidate_ref}" |
				python3 -c 'import json, sys; print(json.load(sys.stdin)["config"]["digest"])'
		)"; then
			continue
		fi
		remote_digest="${candidate_digest}"
		remote_config_digest="${candidate_config_digest}"
		remote_ref_used="${candidate_ref}"
		break
	done
	if [ -z "${remote_ref_used}" ]; then
		echo "[m4-preview] no verified registry source available for ${marker_name}" >&2
		return 1
	fi

	prefetch_archive="$(mktemp "${base_cache_dir}/${marker_name}.XXXXXX")"
	echo "[m4-preview] prefetching base image on M4: ${marker_name} (${remote_digest})"
	crane pull \
		--platform linux/arm64 \
		--format tarball \
		--cache_path "${base_cache_dir}/layers" \
		"${remote_ref_used}" \
		"${prefetch_archive}" 2>&1 |
		python3 -u scripts/redact-m4-preview-logs.py --env-file .env --env-file .env.local
	archive_config_file="$(
		tar -xOf "${prefetch_archive}" manifest.json |
			python3 -c 'import json, sys; print(json.load(sys.stdin)[0]["Config"])'
	)"
	archive_config_digest="sha256:$(
		tar -xOf "${prefetch_archive}" "${archive_config_file}" |
			shasum -a 256 |
			awk '{print $1}'
	)"
	if [ "${archive_config_digest}" != "${remote_config_digest}" ]; then
		echo "[m4-preview] prefetched base-image config mismatch: ${marker_name}" >&2
		return 1
	fi

	docker load --input "${prefetch_archive}" 2>&1 |
		python3 -u scripts/redact-m4-preview-logs.py --env-file .env --env-file .env.local
	rm -f "${prefetch_archive}"
	prefetch_archive=""

	loaded_ref="${remote_ref_used}"
	if ! docker image inspect "${loaded_ref}" >/dev/null 2>&1; then
		without_digest="${remote_ref_used%@*}"
		repository="${without_digest%:*}"
		loaded_ref="${repository}:i-was-a-digest"
	fi
	test "$(docker image inspect -f '{{.Os}}/{{.Architecture}}' "${loaded_ref}")" = 'linux/arm64'
	docker tag "${loaded_ref}" "${local_ref}"
	local_descriptor="$(docker image inspect -f '{{.Id}}' "${local_ref}")"
	{
		printf 'remote_ref=%s\n' "${remote_ref_used}"
		printf 'remote_digest=%s\n' "${remote_digest}"
		printf 'config_digest=%s\n' "${remote_config_digest}"
		printf 'local_descriptor=%s\n' "${local_descriptor}"
	} > "${marker_file}"
	echo "[m4-preview] base image ready: ${marker_name} (${remote_digest})"
}

# BEGIN M4 runtime image build recipe
prefetch_python_base_image() {
	prefetch_base_image \
		'm.daocloud.io/docker.io/library/python:3.15.2-alpine3.24@sha256:0f9552bb28711333da16915ec146f5e6bb44a7fdac9ced15dc17c2e0206346dd' \
		"${python_base_image}" \
		python \
		'sha256:0f9552bb28711333da16915ec146f5e6bb44a7fdac9ced15dc17c2e0206346dd' \
		"${M4_DOCKER_HUB_FALLBACK_REGISTRY}/library/python:3.15.2-alpine3.24@sha256:0f9552bb28711333da16915ec146f5e6bb44a7fdac9ced15dc17c2e0206346dd"
}

prefetch_runtime_base_images() {
	prefetch_python_base_image
	prefetch_base_image \
		'ghcr.nju.edu.cn/astral-sh/uv:0.12.10@sha256:2bb3ebca0a796a155094a27773d290c4b074572e6107f171d88d086682fd2500' \
		"${uv_base_image}" \
		uv \
		'sha256:2bb3ebca0a796a155094a27773d290c4b074572e6107f171d88d086682fd2500'
}

build_runtime_image() {
	first_line="$(sed -n '1p' Dockerfile)"
	case "${first_line}" in
		'# syntax=docker/dockerfile:'*)
			;;
		*)
			echo '[m4-preview] unexpected Dockerfile frontend declaration' >&2
			return 1
			;;
	esac
	grep -Fq 'FROM ghcr.io/astral-sh/uv:0.12.10@sha256:2bb3ebca0a796a155094a27773d290c4b074572e6107f171d88d086682fd2500 AS uv' Dockerfile
	grep -Fq 'FROM python:3.15.2-alpine3.24@sha256:0f9552bb28711333da16915ec146f5e6bb44a7fdac9ced15dc17c2e0206346dd AS builder' Dockerfile
	grep -Fq 'FROM python:3.15.2-alpine3.24@sha256:0f9552bb28711333da16915ec146f5e6bb44a7fdac9ced15dc17c2e0206346dd AS runtime' Dockerfile
	echo '[m4-preview] using verified M4-local base aliases; pinned source digests remain unchanged'
	tail -n +2 Dockerfile |
		sed \
			-e "s#ghcr.io/astral-sh/uv:0.12.10@sha256:2bb3ebca0a796a155094a27773d290c4b074572e6107f171d88d086682fd2500#${uv_base_image}#" \
			-e "s#python:3.15.2-alpine3.24@sha256:0f9552bb28711333da16915ec146f5e6bb44a7fdac9ced15dc17c2e0206346dd#${python_base_image}#" \
			-e 's#--timeout 60#--timeout 300#' |
		docker build \
			--pull=false \
			--target development \
			--build-arg 'PACKAGE_EXTRAS=[dev,zilliz]' \
			--secret "id=pip_index_url,src=${pip_index_secret}" \
			--secret "id=pip_trusted_host,src=${pip_trusted_host_secret}" \
			--tag "${runtime_image}" \
			--file - \
		. 2>&1 |
		python3 -u scripts/redact-m4-preview-logs.py --env-file .env --env-file .env.local
}
# END M4 runtime image build recipe

# BEGIN M4 frontend image build recipe
prefetch_frontend_base_image() {
	prefetch_base_image \
		'm.daocloud.io/docker.io/library/node:22-alpine@sha256:fe4f6d74e20370acb04ad889077d14d0f64a9c8ea6a42bc60cddf1e844699914' \
		"${node_base_image}" \
		node \
		'sha256:fe4f6d74e20370acb04ad889077d14d0f64a9c8ea6a42bc60cddf1e844699914' \
		"${M4_DOCKER_HUB_FALLBACK_REGISTRY}/library/node:22-alpine@sha256:fe4f6d74e20370acb04ad889077d14d0f64a9c8ea6a42bc60cddf1e844699914"
}

build_frontend_image() {
	first_line="$(sed -n '1p' frontend/Dockerfile.dev)"
	test "${first_line}" = 'FROM node:22-alpine' || {
		echo '[m4-preview] unexpected frontend base-image declaration' >&2
		return 1
	}
	grep -Fqx 'RUN corepack enable && corepack install' frontend/Dockerfile.dev
	grep -Fqx 'RUN pnpm install --frozen-lockfile --filter frontend...' frontend/Dockerfile.dev
	{
		printf 'FROM %s\n' "${node_base_image}"
		printf 'ARG NPCINK_CLOUD_M4_NPM_REGISTRY\n'
		tail -n +2 frontend/Dockerfile.dev |
			awk '
				$0 == "RUN corepack enable && corepack install" {
					print "RUN corepack enable && COREPACK_NPM_REGISTRY=\"${NPCINK_CLOUD_M4_NPM_REGISTRY}\" corepack install"
					next
				}
				$0 == "RUN pnpm install --frozen-lockfile --filter frontend..." {
					print "RUN --mount=type=cache,id=npcink-ai-cloud-m4-pnpm-store,target=/pnpm/store npm_config_registry=\"${NPCINK_CLOUD_M4_NPM_REGISTRY}\" npm_config_fetch_timeout=300000 npm_config_fetch_retries=4 npm_config_network_concurrency=8 pnpm install --frozen-lockfile --filter frontend... --store-dir=/pnpm/store"
					next
				}
				{ print }
			'
	} |
		docker build \
			--pull=false \
			--build-arg "NPCINK_CLOUD_M4_NPM_REGISTRY=${package_proxy_url}/npm" \
			--tag "${frontend_image}" \
			--file - \
			. 2>&1 |
		python3 -u scripts/redact-m4-preview-logs.py --env-file .env --env-file .env.local
}
# END M4 frontend image build recipe

if [ "${mode}" != "sync" ] &&
	{ [ "${runtime_image_needs_build}" = "1" ] ||
		[ "${frontend_image_needs_build}" = "1" ]; }; then
	if [ "${runtime_image_needs_build}" = "1" ]; then
		prefetch_runtime_base_images
	elif [ "${frontend_image_needs_build}" = "1" ]; then
		# The package-proxy container reachability probe uses this pinned image.
		prefetch_python_base_image
	fi
	if [ "${frontend_image_needs_build}" = "1" ]; then
		prefetch_frontend_base_image
	fi
	start_package_proxy
	if [ "${runtime_image_needs_build}" = "1" ]; then
		echo '[m4-preview] building runtime image on M4'
		build_runtime_image
		printf '%s\n' "${runtime_image_input_sha}" > "${built_runtime_image_marker}"
	fi
	if [ "${frontend_image_needs_build}" = "1" ]; then
		echo '[m4-preview] building frontend image on M4'
		build_frontend_image
		printf '%s\n' "${frontend_image_input_sha}" > "${built_frontend_image_marker}"
	fi
	stop_package_proxy
fi

refresh_frontend_dependency_volume() {
	current_frontend_descriptor="$(docker image inspect -f '{{.Id}}' "${frontend_image}")"
	previous_frontend_descriptor=""
	if [ -f "${frontend_volume_marker}" ]; then
		previous_frontend_descriptor="$(cat "${frontend_volume_marker}")"
	fi
	if [ "${current_frontend_descriptor}" = "${previous_frontend_descriptor}" ]; then
		return 0
	fi

	# Re-check after any image build so a slot claimed during the build window
	# cannot make the following primary frontend stop unsafe.
	guard_frontend_dependency_volume_consumers "${frontend_volume}"
	if docker volume inspect "${frontend_volume}" >/dev/null 2>&1; then
		verify_frontend_dependency_volume_labels "${frontend_volume}"
	fi
	stack_touched=1
	"${compose[@]}" stop frontend >/dev/null 2>&1 || true
	"${compose[@]}" rm -f frontend >/dev/null 2>&1 || true
	if docker volume inspect "${frontend_volume}" >/dev/null 2>&1; then
		verify_frontend_dependency_volume_labels "${frontend_volume}"
		docker volume rm "${frontend_volume}" >/dev/null
	fi
	release_frontend_slot_operation_locks
	echo '[m4-preview] frontend dependency volume is ready for image copy-up'
}

# BEGIN inline run drain before API recreate
# Inline runs execute inside the API request. Recreating the API mid-call used to
# orphan them in `running` with no provider evidence (2026-10-21: two orphans,
# each holding a max_active_runs=1 slot until the 180 s admission lease).
# Wait, capped, until no inline run started within the in-flight window is still
# running.
inline_drain_timeout_seconds="${NPCINK_CLOUD_M4_INLINE_DRAIN_TIMEOUT_SECONDS:-90}"
inline_inflight_window_seconds="${NPCINK_CLOUD_M4_INLINE_INFLIGHT_WINDOW_SECONDS:-60}"

count_inflight_inline_runs() {
	"${compose[@]}" exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -At -v ON_ERROR_STOP=1' <<SQL 2>/dev/null
select count(*) from run_records
where status = 'running'
  and execution_pattern = 'inline'
  and processing_started_at > now() - interval '${inline_inflight_window_seconds} seconds';
SQL
}

drain_inline_runs_before_api_recreate() {
	local waited=0 inflight
	while :; do
		if ! inflight="$(count_inflight_inline_runs)" || ! [[ "${inflight}" =~ ^[0-9]+$ ]]; then
			echo '[m4-preview] inline drain: run_records is not readable; recreating without drain' >&2
			return 0
		fi
		if [ "${inflight}" = "0" ]; then
			echo "[m4-preview] inline drain: no inline run in flight (waited ${waited}s)"
			return 0
		fi
		if [ "${waited}" -ge "${inline_drain_timeout_seconds}" ]; then
			echo "[m4-preview] inline drain: ${inflight} inline run(s) still in flight after ${waited}s; recreating anyway (graceful shutdown still applies)" >&2
			return 0
		fi
		echo "[m4-preview] inline drain: waiting for ${inflight} in-flight inline run(s) (${waited}/${inline_drain_timeout_seconds}s)"
		sleep 3
		waited=$((waited + 3))
	done
}

prepare_api_recreate() {
	drain_inline_runs_before_api_recreate
}
# END inline run drain before API recreate

if [ "${mode}" = "prepare" ]; then
	echo "[m4-preview] prepare complete: images and Compose config are ready; no containers were changed"
	stack_touched=0
	exit 0
elif [ "${mode}" = "deploy" ]; then
	refresh_frontend_dependency_volume
	stack_touched=1
	"${compose[@]}" up -d --pull never postgres redis
	if [ "${migration_required}" = "1" ]; then
		"${compose[@]}" run --interactive=false -T --rm --pull never api alembic upgrade head
	else
		echo '[m4-preview] migration source is unchanged; Alembic upgrade skipped'
	fi
	prepare_api_recreate
	"${compose[@]}" up -d --no-build --pull never \
		postgres redis api worker callback-worker ops-worker
	if [ "${worker_restart_required}" = "1" ]; then
		"${compose[@]}" restart worker callback-worker ops-worker
	elif [ "${worker_restart_required}" = "0" ]; then
		echo '[m4-preview] worker source is unchanged; worker restart skipped'
	fi
	if [ "${frontend_recreate_required}" = "1" ]; then
		"${compose[@]}" up -d --no-build --pull never --force-recreate frontend
	else
		echo '[m4-preview] frontend source, image, and config are unchanged; recreate skipped'
	fi
	if [ "${nginx_config_changed}" = "1" ]; then
		"${compose[@]}" up -d --no-build --pull never --force-recreate proxy
	else
		"${compose[@]}" up -d --no-build --pull never proxy
	fi
else
	# BEGIN selective M4 source sync
	if [ "${migration_required}" = "1" ]; then
		stack_touched=1
		"${compose[@]}" run --interactive=false -T --rm --no-deps api alembic upgrade head
	else
		echo '[m4-preview] migration source is unchanged; Alembic upgrade skipped'
	fi
	# Source sync and promotion update deployment identity through Compose
	# environment values, so the API must be recreated even when its image is
	# unchanged. Uvicorn source reload cannot refresh a container environment.
	stack_touched=1
	prepare_api_recreate
	"${compose[@]}" up -d --no-build --pull never --force-recreate api
	if [ "${frontend_recreate_required}" = "1" ]; then
		stack_touched=1
		"${compose[@]}" up -d --no-build --pull never --force-recreate frontend
	else
		echo '[m4-preview] frontend source, image, and config are unchanged; recreate skipped'
	fi
	if [ "${worker_restart_required}" = "1" ]; then
		stack_touched=1
		"${compose[@]}" restart worker callback-worker ops-worker
	else
		echo '[m4-preview] worker source is unchanged; worker restart skipped'
	fi
	if [ "${nginx_config_changed}" = "1" ]; then
		stack_touched=1
		"${compose[@]}" up -d --no-build --pull never --force-recreate proxy
	else
		echo '[m4-preview] proxy config is unchanged; proxy reload skipped'
	fi
	# END selective M4 source sync
fi

wait_for_http() {
	url="$1"
	expected="$2"
	max_attempts="${3:-60}"
	attempt=0
	while [ "${attempt}" -lt "${max_attempts}" ]; do
		code="$(curl -sS --connect-timeout 2 --max-time 5 -o /dev/null -w '%{http_code}' "${url}" || true)"
		if [ "${code}" = "${expected}" ]; then
			return 0
		fi
		attempt=$((attempt + 1))
		sleep 2
	done
	echo "[m4-preview] ${url} did not return ${expected}" >&2
	return 1
}

wait_for_http "http://127.0.0.1:${preview_port}/health/live" 200
# A compiled preview needs a bounded build window before serving its first page.
wait_for_http "http://127.0.0.1:${preview_port}/" 200 150

for service in postgres redis api frontend proxy worker callback-worker ops-worker; do
	container_id="$("${compose[@]}" ps -q "${service}")"
	test -n "${container_id}" || {
		echo "[m4-preview] missing service: ${service}" >&2
		exit 1
	}
	state="$(docker inspect -f '{{.State.Status}}' "${container_id}")"
	test "${state}" = "running" || {
		echo "[m4-preview] service is not running: ${service} (${state})" >&2
		exit 1
	}
	restart_policy="$(docker inspect -f '{{.HostConfig.RestartPolicy.Name}}' "${container_id}")"
	test "${restart_policy}" = "unless-stopped" || {
		echo "[m4-preview] invalid restart policy: ${service} (${restart_policy})" >&2
		exit 1
	}
done

verify_port() {
	service="$1"
	container_port="$2"
	expected="$3"
	container_id="$("${compose[@]}" ps -q "${service}")"
	actual="$(docker port "${container_id}" "${container_port}")"
	test "${actual}" = "${expected}" || {
		echo "[m4-preview] invalid ${service} binding: ${actual}" >&2
		exit 1
	}
}

verify_port proxy 8080/tcp "127.0.0.1:${preview_port}"
verify_port postgres 5432/tcp "127.0.0.1:${postgres_port}"
verify_port redis 6379/tcp "127.0.0.1:${redis_port}"

"${compose[@]}" exec --interactive=false -T proxy nginx -t >/dev/null
alembic_revision="$(
	"${compose[@]}" exec --interactive=false -T api alembic current 2>/dev/null |
		tail -n 1
)"
runtime_image_id="$(docker image inspect -f '{{.Id}}' "${runtime_image}")"
runtime_image_created="$(docker image inspect -f '{{.Created}}' "${runtime_image}")"
frontend_image_id="$(docker image inspect -f '{{.Id}}' "${frontend_image}")"
frontend_image_created="$(docker image inspect -f '{{.Created}}' "${frontend_image}")"
printf '%s\n' "$(docker image inspect -f '{{.Id}}' "${frontend_image}")" > "${frontend_volume_marker}"
printf '%s\n' "${runtime_image_input_sha}" > "${deployed_runtime_image_marker}"
printf '%s\n' "${frontend_image_input_sha}" > "${deployed_frontend_image_marker}"
printf '%s\n' "${deployment_orchestration_sha}" > "${deployed_orchestration_marker}"
printf '%s\n' "${config_input_sha}" > "${deployed_config_marker}"
printf '%s\n' "${frontend_source_sha}" > "${deployed_frontend_source_marker}"
printf '%s\n' "${frontend_runtime_revision}" > "${deployed_frontend_revision_marker}"
printf '%s\n' "${frontend_resolved_config_sha}" > "${deployed_frontend_config_marker}"
printf '%s\n' "${worker_source_sha}" > "${deployed_worker_source_marker}"
printf '%s\n' "${migration_source_sha}" > "${deployed_migration_source_marker}"

{
	printf 'acceptance_state=%s\n' "${acceptance_state}"
	printf 'promotion_pr=%s\n' "${promotion_pr}"
	printf 'source_revision=%s\n' "${source_revision}"
	printf 'source_branch=%s\n' "${source_branch}"
	printf 'source_dirty=%s\n' "${source_dirty}"
	printf 'source_dirty_paths=%s\n' "${dirty_count}"
	printf 'source_bundle_sha256=%s\n' "${source_sha}"
	printf 'source_transfer_mode=%s\n' "${source_transfer_mode}"
	printf 'runtime_image_input_sha256=%s\n' "${runtime_image_input_sha}"
	printf 'frontend_image_input_sha256=%s\n' "${frontend_image_input_sha}"
	printf 'deployment_orchestration_sha256=%s\n' "${deployment_orchestration_sha}"
	printf 'config_input_sha256=%s\n' "${config_input_sha}"
	printf 'frontend_source_sha256=%s\n' "${frontend_source_sha}"
	printf 'frontend_source_revision=%s\n' "${frontend_runtime_revision}"
	printf 'frontend_config_sha256=%s\n' "${frontend_resolved_config_sha}"
	printf 'frontend_mode=%s\n' "${NPCINK_CLOUD_M4_FRONTEND_MODE}"
	printf 'worker_source_sha256=%s\n' "${worker_source_sha}"
	printf 'migration_source_sha256=%s\n' "${migration_source_sha}"
	printf 'runtime_image_id=%s\n' "${runtime_image_id}"
	printf 'runtime_image_created=%s\n' "${runtime_image_created}"
	printf 'frontend_image_id=%s\n' "${frontend_image_id}"
	printf 'frontend_image_created=%s\n' "${frontend_image_created}"
	printf 'alembic_revision=%s\n' "${alembic_revision}"
	printf 'deployed_at_utc=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
} > "${state_file}"

"${compose[@]}" ps
stack_touched=0
REMOTE_APPLY
	REMOTE_SOURCE_BUNDLE=""
	cleanup_source_relay ||
		fail "source relay cleanup failed; inspect ${SOURCE_RELAY_LOCK_DIR}"
}

remote_status() {
	require_cmd ssh
	ssh "${SSH_ARGS[@]}" "${M4_SSH_HOST}" bash -s -- \
		"${M4_REMOTE_DIR}" \
		"${M4_PROJECT_NAME}" \
		"${M4_PORT}" \
		"${M4_POSTGRES_PORT}" \
		"${M4_REDIS_PORT}" <<'REMOTE_STATUS'
set -euo pipefail
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"

remote_dir="$1"
project_name="$2"
preview_port="$3"
postgres_port="$4"
redis_port="$5"
state_file="$HOME/.cache/${project_name}/last-deploy.txt"
docker_config="$HOME/.cache/${project_name}/docker-config"

test -d "${remote_dir}" || {
	echo "[m4-preview] remote directory is not initialized: ${remote_dir}" >&2
	exit 66
}
export DOCKER_CONFIG="${docker_config}"
export NPCINK_CLOUD_M4_PORT="${preview_port}"
export NPCINK_CLOUD_M4_POSTGRES_PORT="${postgres_port}"
export NPCINK_CLOUD_M4_REDIS_PORT="${redis_port}"
cd "${remote_dir}"
compose=(
	docker compose
	-p "${project_name}"
	--env-file .env
	--env-file .env.local
	--profile runtime
	--profile callback
	--profile ops
	-f docker-compose.dev.yml
	-f docker-compose.m4-preview.yml
)

service_container_id() {
	local service="$1"
	docker ps -a \
		--filter "label=com.docker.compose.project=${project_name}" \
		--filter "label=com.docker.compose.service=${service}" \
		--filter "label=com.docker.compose.oneoff=False" \
		--format '{{.ID}}' |
		head -n 1
}

echo '[m4-preview] deployment state'
if [ -f "${state_file}" ]; then
	cat "${state_file}"
else
	echo 'state=not_deployed'
fi

echo '[m4-preview] compose services'
"${compose[@]}" ps

echo '[m4-preview] container runtime'
for service in postgres redis api frontend proxy worker callback-worker ops-worker; do
	container_id="$(service_container_id "${service}")"
	if [ -z "${container_id}" ]; then
		printf '%s|missing\n' "${service}"
		continue
	fi
	docker inspect "${container_id}" \
		--format "${service}|status={{.State.Status}}|health={{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}|restart={{.HostConfig.RestartPolicy.Name}}|started={{.State.StartedAt}}|finished={{.State.FinishedAt}}"
done

echo '[m4-preview] published ports'
for service in proxy postgres redis; do
	container_id="$(service_container_id "${service}")"
	if [ -n "${container_id}" ]; then
		docker port "${container_id}"
	fi
done

echo '[m4-preview] HTTP'
for endpoint in / /health/live /docs /health/ready /internal/health; do
	code="$(curl -sS -o /dev/null -w '%{http_code}' "http://127.0.0.1:${preview_port}${endpoint}" || true)"
	printf '%s=%s\n' "${endpoint}" "${code}"
done

api_id="$(service_container_id api)"
if [ -n "${api_id}" ] &&
	[ "$(docker inspect -f '{{.State.Status}}' "${api_id}")" = "running" ]; then
	echo '[m4-preview] Alembic'
	"${compose[@]}" exec --interactive=false -T api alembic current
fi
REMOTE_STATUS
}

remote_logs() {
	local follow="$1"
	local tail_lines="$2"
	shift 2
	validate_services "$@"
	require_cmd ssh
	ssh "${SSH_ARGS[@]}" "${M4_SSH_HOST}" bash -s -- \
		"${M4_REMOTE_DIR}" \
		"${M4_PROJECT_NAME}" \
		"${M4_PORT}" \
		"${M4_POSTGRES_PORT}" \
		"${M4_REDIS_PORT}" \
		"${follow}" \
		"${tail_lines}" \
		"$@" <<'REMOTE_LOGS'
set -euo pipefail
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
remote_dir="$1"
project_name="$2"
preview_port="$3"
postgres_port="$4"
redis_port="$5"
follow="$6"
tail_lines="$7"
shift 7
docker_config="$HOME/.cache/${project_name}/docker-config"
export DOCKER_CONFIG="${docker_config}"
export NPCINK_CLOUD_M4_PORT="${preview_port}"
export NPCINK_CLOUD_M4_POSTGRES_PORT="${postgres_port}"
export NPCINK_CLOUD_M4_REDIS_PORT="${redis_port}"
cd "${remote_dir}"
compose=(
	docker compose
	-p "${project_name}"
	--env-file .env
	--env-file .env.local
	--profile runtime
	--profile callback
	--profile ops
	-f docker-compose.dev.yml
	-f docker-compose.m4-preview.yml
)
log_args=(logs --no-color --tail "${tail_lines}")
if [ "${follow}" = "1" ]; then
	log_args+=(-f)
fi
"${compose[@]}" "${log_args[@]}" "$@" 2>&1 |
	python3 -u scripts/redact-m4-preview-logs.py --env-file .env --env-file .env.local
REMOTE_LOGS
}

remote_locked_operation() {
	local operation="$1"
	shift
	require_cmd ssh
	ssh "${SSH_ARGS[@]}" "${M4_SSH_HOST}" bash -s -- \
		"${M4_REMOTE_DIR}" \
		"${M4_PROJECT_NAME}" \
		"${M4_PORT}" \
		"${M4_POSTGRES_PORT}" \
		"${M4_REDIS_PORT}" \
		"${operation}" \
		"$@" <<'REMOTE_OPERATION'
set -euo pipefail
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
remote_dir="$1"
project_name="$2"
preview_port="$3"
postgres_port="$4"
redis_port="$5"
operation="$6"
shift 6
cache_dir="$HOME/.cache/${project_name}"
lock_dir="${cache_dir}/operation.lock"
docker_config="${cache_dir}/docker-config"
mkdir -p "${cache_dir}"
if ! mkdir "${lock_dir}" 2>/dev/null; then
	echo "[m4-preview] another operation holds ${lock_dir}" >&2
	exit 75
fi
trap 'rmdir "${lock_dir}" >/dev/null 2>&1 || true' EXIT INT TERM
export DOCKER_CONFIG="${docker_config}"
export NPCINK_CLOUD_M4_PORT="${preview_port}"
export NPCINK_CLOUD_M4_POSTGRES_PORT="${postgres_port}"
export NPCINK_CLOUD_M4_REDIS_PORT="${redis_port}"
cd "${remote_dir}"
compose=(
	docker compose
	-p "${project_name}"
	--env-file .env
	--env-file .env.local
	--profile runtime
	--profile callback
	--profile ops
	-f docker-compose.dev.yml
	-f docker-compose.m4-preview.yml
)

service_container_id() {
	local service="$1"
	docker ps -a \
		--filter "label=com.docker.compose.project=${project_name}" \
		--filter "label=com.docker.compose.service=${service}" \
		--filter "label=com.docker.compose.oneoff=False" \
		--format '{{.ID}}' |
		head -n 1
}

case "${operation}" in
	test)
		test_scope="${1:-full}"
		if [ "$#" -gt 0 ]; then
			shift
		fi
		test_runner='
import os
import sys

import pytest

portal_pg_targets = (
    "tests/integration/test_portal_postgres_acceptance.py",
    "tests/integration/test_portal_self_service_postgres.py",
    "tests/integration/test_admin_economics_postgres.py",
)
explicit_portal_pg = any(
    argument.split("::", 1)[0] == target
    or argument.split("::", 1)[0].endswith("/" + target)
    for argument in sys.argv[1:]
    if not argument.startswith("-")
    for target in portal_pg_targets
)
portal_pg_url = os.environ.get("NPCINK_CLOUD_DATABASE_URL", "")
portal_environment = os.environ.get("NPCINK_CLOUD_ENVIRONMENT", "")
for key in tuple(os.environ):
    if key.startswith("NPCINK_CLOUD_"):
        os.environ.pop(key, None)
os.environ.pop("NPCINK_TEST_PORTAL_POSTGRES_URL", None)
os.environ.pop("NPCINK_TEST_PORTAL_ENVIRONMENT", None)
if explicit_portal_pg:
    if not portal_pg_url or not portal_environment:
        print("Explicit Portal PostgreSQL targets require a database URL and runtime environment", file=sys.stderr)
        raise SystemExit(64)
    os.environ["NPCINK_TEST_PORTAL_POSTGRES_URL"] = portal_pg_url
    os.environ["NPCINK_TEST_PORTAL_ENVIRONMENT"] = portal_environment

raise SystemExit(pytest.main(sys.argv[1:]))
'
		case "${test_scope}" in
			focused)
				[ "$#" -gt 0 ] || {
					echo '[m4-preview] focused test scope requires at least one target' >&2
					exit 64
				}
				echo '[m4-preview] test_scope=focused'
				"${compose[@]}" run --interactive=false -T --rm --no-deps \
					api python -c "${test_runner}" "$@"
				;;
			contract)
				[ "$#" -eq 0 ] || {
					echo '[m4-preview] contract test scope does not accept targets' >&2
					exit 64
				}
				echo '[m4-preview] test_scope=contract'
				"${compose[@]}" run --interactive=false -T --rm --no-deps \
					api python -c "${test_runner}" tests/contract
				;;
			domain)
				[ "$#" -eq 0 ] || {
					echo '[m4-preview] domain test scope does not accept targets' >&2
					exit 64
				}
				echo '[m4-preview] test_scope=domain'
				"${compose[@]}" run --interactive=false -T --rm --no-deps \
					api python -c "${test_runner}" tests/domain
				;;
			full)
				[ "$#" -eq 0 ] || {
					echo '[m4-preview] full test scope does not accept targets' >&2
					exit 64
				}
				echo '[m4-preview] test_scope=full'
				echo '[m4-preview] equivalent_gate=pnpm run check:fast'
				"${compose[@]}" run --interactive=false -T --rm --no-deps \
					api python -c "${test_runner}" tests/contract
				"${compose[@]}" run --interactive=false -T --rm --no-deps \
					api python -c "${test_runner}" tests/domain
				;;
			*)
				echo "[m4-preview] unsupported test scope: ${test_scope}" >&2
				exit 64
				;;
		esac
		;;
	ollama-configure)
		"${compose[@]}" exec --interactive=false -T api \
			env PYTHONPATH=/app python scripts/configure_m4_ollama_preview.py
		;;
	recover)
		all_services=(postgres redis api frontend proxy worker callback-worker ops-worker)
		for service in "${all_services[@]}"; do
			container_id="$(service_container_id "${service}")"
			[ -n "${container_id}" ] || {
				echo "[m4-preview] recovery requires existing container: ${service}; run m4:preview:deploy" >&2
				exit 66
			}
		done

		"${compose[@]}" start postgres redis
		for service in postgres redis; do
			attempt=0
			while [ "${attempt}" -lt 60 ]; do
				container_id="$(service_container_id "${service}")"
				state="$(docker inspect -f '{{.State.Status}}' "${container_id}")"
				health="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "${container_id}")"
				if [ "${state}" = "running" ] && [ "${health}" = "healthy" ]; then
					break
				fi
				attempt=$((attempt + 1))
				sleep 2
			done
			[ "${attempt}" -lt 60 ] || {
				echo "[m4-preview] recovery timed out waiting for ${service}" >&2
				exit 1
			}
		done

		"${compose[@]}" start api frontend proxy worker callback-worker ops-worker
		for endpoint in /health/live /; do
			attempt=0
			while [ "${attempt}" -lt 60 ]; do
				code="$(curl -sS -o /dev/null -w '%{http_code}' "http://127.0.0.1:${preview_port}${endpoint}" || true)"
				if [ "${code}" = "200" ]; then
					break
				fi
				attempt=$((attempt + 1))
				sleep 2
			done
			[ "${attempt}" -lt 60 ] || {
				echo "[m4-preview] recovery timed out waiting for ${endpoint}" >&2
				exit 1
			}
		done

		for service in "${all_services[@]}"; do
			container_id="$(service_container_id "${service}")"
			state="$(docker inspect -f '{{.State.Status}}' "${container_id}")"
			restart_policy="$(docker inspect -f '{{.HostConfig.RestartPolicy.Name}}' "${container_id}")"
			[ "${state}" = "running" ] || {
				echo "[m4-preview] recovery left ${service} in ${state}" >&2
				exit 1
			}
			[ "${restart_policy}" = "unless-stopped" ] || {
				echo "[m4-preview] recovery found invalid restart policy for ${service}: ${restart_policy}" >&2
				exit 1
			}
		done
		echo '[m4-preview] recovery complete'
		"${compose[@]}" ps
		;;
	restart)
		[ "$#" -gt 0 ] || {
			echo '[m4-preview] restart requires at least one service' >&2
			exit 64
		}
		"${compose[@]}" restart "$@"
		"${compose[@]}" ps "$@"
		;;
	stop)
		"${compose[@]}" stop
		"${compose[@]}" ps
		;;
	*)
		echo "[m4-preview] unsupported operation: ${operation}" >&2
		exit 64
		;;
esac
REMOTE_OPERATION
}

main() {
	validate_target
	local command="${1:-}"
	if [ -z "${command}" ]; then
		usage
		exit 64
	fi
	shift

	if [[ -f "${HOME}/Library/LaunchAgents/com.npcink.cloud-119-dev-tunnel.plist" ]]; then
		case "${command}" in
			prepare|sync|deploy|promote|tunnel|test|recover|restart|stop)
				[[ " $* " == *" --dry-run "* ]] || fail "Cloud 已迁至 119，请用 pnpm run dev119:sync"
				;;
		esac
	fi

	case "${command}" in
		--help|-h|help)
			usage
			;;
		prepare|sync)
			parse_dry_run "$@"
			upload_and_apply "${command}" candidate none
			;;
		deploy)
			local ollama_preflight_pid=""
			parse_dry_run "$@"
			if [ "${DRY_RUN}" = "0" ]; then
				remote_ollama_preflight
				ollama_preflight_pid="${OLLAMA_PREFLIGHT_PID}"
			fi
			upload_and_apply "${command}" candidate none
			if [ "${DRY_RUN}" = "0" ]; then
				remote_ollama_postflight "${ollama_preflight_pid}"
			fi
			;;
		promote)
			promote_accepted_master "$@"
			;;
		tunnel)
			open_tunnel "$@"
			;;
		status)
			[ "$#" -eq 0 ] || fail "status does not accept arguments"
			remote_status
			remote_ollama_status
			;;
		logs)
			local follow=0
			local tail_lines=200
			local services=()
			while [ "$#" -gt 0 ]; do
				case "$1" in
					--)
						shift
						;;
					--follow|-f)
						follow=1
						shift
						;;
					--tail)
						[ "$#" -ge 2 ] || fail "--tail requires a value"
						tail_lines="$2"
						shift 2
						;;
					*)
						services+=("$1")
						shift
						;;
				esac
			done
			validate_number "tail lines" "${tail_lines}"
			remote_logs "${follow}" "${tail_lines}" "${services[@]}"
			;;
		test)
			if [ "${1:-}" = "--" ]; then
				shift
			fi
			local test_scope="full"
			local test_scope_set=0
			local test_targets=()
			while [ "$#" -gt 0 ]; do
				case "$1" in
					--dry-run)
						DRY_RUN=1
						shift
						;;
					--full|--contract|--domain)
						[ "${test_scope_set}" = "0" ] ||
							fail "test accepts exactly one scope"
						test_scope="${1#--}"
						test_scope_set=1
						shift
						;;
					--focused)
						[ "${test_scope_set}" = "0" ] ||
							fail "test accepts exactly one scope"
						test_scope="focused"
						test_scope_set=1
						shift
						;;
					--*)
						fail "unknown test argument: $1"
						;;
					*)
						[ "${test_scope}" = "focused" ] ||
							fail "test targets require --focused"
						validate_test_target "$1"
						test_targets+=("$1")
						shift
						;;
				esac
			done
			if [ "${test_scope}" = "focused" ] && [ "${#test_targets[@]}" -eq 0 ]; then
				fail "--focused requires at least one tests/ target"
			fi
			if [ "${DRY_RUN}" = "1" ]; then
				log "dry-run: test_scope=${test_scope}"
				if [ "${#test_targets[@]}" -gt 0 ]; then
					printf '[m4-preview] dry-run: test_target=%s\n' "${test_targets[@]}"
				fi
			else
				if [ "${#test_targets[@]}" -gt 0 ]; then
					remote_locked_operation test "${test_scope}" "${test_targets[@]}"
				else
					remote_locked_operation test "${test_scope}"
				fi
			fi
			;;
		recover)
			[ "$#" -eq 0 ] || fail "recover does not accept arguments"
			remote_ollama_restart 1
			remote_locked_operation recover
			;;
		ollama-install)
			remote_ollama_install "$@"
			;;
		ollama-configure)
			[ "$#" -eq 0 ] || fail "ollama-configure does not accept arguments"
			remote_locked_operation ollama-configure
			;;
		ollama-status)
			[ "$#" -eq 0 ] || fail "ollama-status does not accept arguments"
			remote_ollama_status
			;;
		ollama-restart)
			[ "$#" -eq 0 ] || fail "ollama-restart does not accept arguments"
			remote_ollama_restart
			remote_ollama_status
			;;
		restart)
			if [ "${1:-}" = "--" ]; then
				shift
			fi
			validate_services "$@"
			remote_locked_operation restart "$@"
			;;
		stop)
			[ "$#" -eq 0 ] || fail "stop does not accept arguments"
			remote_locked_operation stop
			;;
		*)
			fail "unknown command: ${command}"
			;;
	esac
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then
	main "$@"
fi
