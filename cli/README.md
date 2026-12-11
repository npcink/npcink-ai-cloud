# npcink CLI

Read-only command-line client for the Npcink AI Cloud admin API. It exists so a
local AI can fetch Cloud data without holding any write credential.

## Install

```bash
python -m pip install -e cli
# or
uv pip install -e cli
```

The package has no third-party runtime dependencies.

## Configuration

Set the API base URL explicitly. The CLI appends `/internal/service` to every
command path, so point the base URL at the API root (not the Next.js frontend):

```bash
export NPCINK_CLOUD_API_BASE_URL=http://127.0.0.1:8000
# or pass --base-url on every command
```

Import a read-only token issued from `Admin → Service settings → CLI tokens`.
The token plaintext is shown once.

```bash
# environment variable
export NPCINK_CLOUD_TOKEN=npcink_cli_ro_...

# macOS keychain (recommended; keeps the token out of shell history)
security add-generic-password -U -s npcink-cloud-cli -a "$NPCINK_CLOUD_API_BASE_URL" -w
```

Resolution order: `NPCINK_CLOUD_TOKEN`, then the macOS keychain. Tokens are
never accepted as command-line arguments, so they do not appear in `ps`.

## Usage

```bash
npcink overview
npcink --format table accounts list --limit 20
npcink accounts get acc_123
npcink audit events --event-kind account.suspended --limit 50
npcink advisor ops-summary --view history
npcink support attachment req_1 att_1 --output-file ./attachment.bin
```

Common options:

- `--base-url`: API base URL (or `NPCINK_CLOUD_API_BASE_URL`).
- `--format json|table|raw`: `json` prints `data` (default), `raw` prints the
  full envelope, `table` is for humans.
- `--timeout`: request timeout in seconds.
- `--param KEY=VALUE`: extra query parameter for forward compatibility.

Run `npcink <domain> --help` for command-specific filters.

## Commands

- `overview`
- `diagnostics runtime|runs`
- `usage runtime|quality`
- `observability plugin|plugin-history|media|vector`
- `feedback agent|workflow-metadata`
- `audit events|summary`
- `accounts list|get|quota|credit-ledger|subscription|payment-orders`
- `access list|audit`
- `sites list|get`
- `support list|get|attachment`
- `subscriptions list|get`
- `coverage queue`
- `plans list|get`
- `credit-packs list`
- `economics usage|revenue`
- `ai-resources status`
- `providers list|preflight`
- `models references`
- `runtime-profiles list|probes`
- `vector profile`
- `settings get`
- `compliance get`
- `advisor runtime|commercial|routing|site-diagnostics|operations|ops-summary`
- `media audio-jobs|image-source-metrics`

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | Success |
| 2 | Usage or credential configuration error |
| 3 | Authentication or authorization rejected |
| 4 | Rate limited |
| 5 | Upstream or network failure |

## Boundaries

- Every request is a GET. The package contains no write method.
- Attachment downloads only write bytes to `--output-file`; the body is never
  printed to the terminal or included in JSON output.
- Secret fields are rendered exactly as the server's masked projections return
  them.
