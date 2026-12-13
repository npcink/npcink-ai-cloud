# npcink CLI

A read-only diagnostics client for Npcink AI Cloud. It gives a local operator
or AI a narrowly scoped way to read runtime and audit metadata without an
internal admin token. It is not part of the WordPress AI connector.

## Install and configure

```bash
python -m pip install -e cli
```

Requires Python 3.12+ and has no third-party runtime dependencies. Issue a
read-only token under **Admin → Service settings → CLI tokens**. The token is
shown once and can be revoked in the same panel.

Set `NPCINK_CLOUD_API_BASE_URL` (or `--base-url`) to the final API base URL,
not the web UI. Use HTTPS for remote APIs; local loopback can use HTTP. The
client appends `/internal/service` and does not follow redirects.

The CLI reads `NPCINK_CLOUD_TOKEN` first, then the macOS Keychain. Prefer the
Keychain on macOS, or inject the environment variable from your secret store;
do not put tokens in shell history. Example for a local API:

```bash
export NPCINK_CLOUD_API_BASE_URL=http://127.0.0.1:8000
security add-generic-password -U -s npcink-cloud-cli -a "$NPCINK_CLOUD_API_BASE_URL" -w
```

## Commands

| Command | What it reads |
| --- | --- |
| `npcink overview` | Operational overview |
| `npcink diagnostics runtime` | Runtime telemetry |
| `npcink diagnostics runs` | Recent runtime evidence |
| `npcink audit events` | Audit event metadata, never stored payloads |
| `npcink audit summary` | Aggregated audit counts |

```bash
npcink --format table diagnostics runs --limit 20
npcink diagnostics runs --site-id site_example --run-id run_example --recent-minutes 1440
npcink audit events --event-kind runtime.called --limit 10
npcink audit summary --window-minutes 60
```

On M4 development preview, the existing `http://127.0.0.1:18010` tunnel
forwards only these five GET routes with a CLI bearer token; other internal
routes stay blocked. This does not change the production ingress.

For an exact run, use `--run-id` with `--site-id` and a window covering the run.
It matches on the server before the list limit is applied. Use
`audit events --site-id … --scope-kind runtime_run --scope-id …` to look for
recorded audit events for the same run.

Use `<command> --help` for supported filters. `--format json` (default) prints
`data`, `raw` prints the response envelope, and `table` is for human reading.
Exit codes: `0` success, `2` usage or credential configuration, `3` authentication
or authorization, `4` rate limited, `5` upstream or network error.

## Scope decision

The original #1494 prototype mapped a 51-command Admin inventory into a CLI
registry, including alternate paths, arbitrary query parameters, and attachment
output. That was a broader design than the five paths explicitly allowed by
#1493. Do not ship help entries that fail with the intended token, or expand the
server allowlist to make them work. Customer, billing, settings, attachments,
and advisor remain outside this slice. A GET method alone does not prove a
route is appropriate for CLI credentials: some advisor reads can dispatch a
model. The original registry can be studied at commit `cfb1b4c7` on PR #1494;
see the [server contract](../docs/cloud-admin-information-architecture-v2.md)
for the current boundary. Any expansion needs a separate scope review.

Run `python -m pytest cli/tests` from the repository root to check command
registration against the server's exact route allowlist and supported filters.
