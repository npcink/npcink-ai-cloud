# Plugin Observability v1

Status: active event input v1 and site summary v2. See [retired analysis](paused-capabilities/plugin-event-facts.md).

Original: 2026-06-03 · Read model reviewed: 2026-12-21

Scope: `npcink-abilities-toolkit`, `npcink-governance-core`, `npcink-ai-client-adapter`,
`npcink-cloud-addon`, and the Cloud plugin observability read surfaces.

## Boundary

Plugin observability is a metadata-only monitoring contract. Local WordPress
plugins remain the source of truth for abilities, governance, approval,
OpenClaw projection, routing decisions, and WordPress writes. Cloud only
receives bounded metadata from `npcink-cloud-addon` after the addon is
installed, verified, and monitoring is enabled.

Cloud must not use this stream to create a second plugin registry, second
approval plane, second router truth, or second WordPress write owner.

## Transport

- WordPress plugins emit local events through `npcink_observability_event`.
- `npcink-cloud-addon` is the only WordPress-side uploader.
- If the addon is absent, unverified, or monitoring is disabled, events stay
  local and are not uploaded.
- Cloud receives signed `magick-plugin-observability-v1` batches at `POST /v1/observability/plugin-events` with `stats:read` and idempotency.
- Portal reads only the current site administrator's authorized site.
- Admin reads may aggregate across sites through internal service auth.

## Envelope

Every uploaded event should include:

- `schema_version`: current value `2026-06-01`.
- `plugin_slug`: one of `npcink-abilities-toolkit`, `npcink-governance-core`,
  `npcink-ai-client-adapter`, or `npcink-cloud-addon`.
- `plugin_version`: emitter plugin version.
- `source`: normally `local`.
- `event_kind`: stable dotted event name.
- `status`: `ok`, `warning`, or `error`.
- `emitted_at`: UTC timestamp from the emitting plugin when available.
- `captured_at`: UTC timestamp from the addon collector when available.

Recommended fields:

- `event_id`: stable event id when the emitter can provide one.
- `latency_ms`: non-negative integer latency for completed operations.
- `error_code`: stable dotted error code when `status` is `error`.
- `status_detail`: short redacted diagnostic label.
- `ability_id`, `proposal_id`, `correlation_id`, `adapter_request_id`.
- `method`, `route`, `status_code` for redacted HTTP-style adapter events.
- Count fields such as `proposal_count`, `blocked_count`, `executed_count`,
  and `failed_count` for batch summaries.

## Forbidden Data

Events must not include:

- prompts, completions, generated content, or WordPress post/comment bodies
- raw ability definitions, raw callback payloads, raw requests, or raw responses
- API keys, secrets, cookies, nonces, authorization headers, signatures, tokens
- customer PII beyond stable ids already required for routing and support
- database connection strings, filesystem paths, or server environment dumps

Cloud summary responses must not expose `payload_json` or any raw event payload.

## Event Naming

Use lowercase dotted names:

`<domain>.<object>.<action>[.<outcome>]`

Naming examples only; local event names do not authorize forwarding. See [sampling boundaries](paused-capabilities/plugin-event-facts.md).

- `abilities.catalog.changed`
- `abilities.callback.completed`
- `core.preflight.completed`
- `core.preflight.blocked`
- `adapter.openclaw.dispatch.completed`
- `adapter.openclaw.dispatch.failed`
- `addon.batch.uploaded`

Registration-class events must be aggregated and rate-limited. Do not emit a
per-ability registration event for every ability on every request.

## Deduplication and Rate Limits

Cloud deduplication prefers stable `event_id` semantics. When `event_id` is
present, Cloud hashes `site_id`, `key_id`, `plugin_slug`, `event_kind`, and
`event_id`; timestamp drift must not create a second stored event. When
`event_id` is absent, Cloud falls back to `site_id`, `key_id`, `plugin_slug`,
`event_kind`, `emitted_at`, `captured_at`, `correlation_id`, and
`adapter_request_id`.

Emitters should provide `event_id` where practical. Stable IDs should represent
the semantic operation being reported, not the collector upload attempt.

Registration-class events should emit only when:

- the ability catalog hash changes
- the plugin is activated
- a manual refresh explicitly asks for it
- the plugin version changes

Same catalog hash emissions should be limited to at most once per plugin version
per 24 hours unless a version-change rule requires a fresh event.

## Read Model

Signed `GET /v1/observability/plugin-summary` requires `stats:read`. The authenticated
site is fixed; optional `plugin_slug` narrows it. `window_hours` accepts 1–168
(default 24), based on receipt time. The response data contains:

- `contract_version`: `magick-plugin-observability-summary-v2`;
- `generated_at` and `window` (`hours`, `start_at`, `end_at`);
- `totals`: `events_total`, `error_total` (error or failed), `last_seen_at`.

These are reports, not a denominator for task success. No score, attention
workflow, ranking, digest or raw payload is returned. Authorized operators
can inspect [scoped event history](paused-capabilities/plugin-observation-retirement.md)
without editing plugin state. The [old implementation](plugin-observability-implementation-summary.md)
is not a client contract.

## Retention

Raw `plugin_observability_events` rows are retained for 180 days by default,
based on Cloud `received_at`. The ops cadence worker may purge rows older than
that cutoff. Portal and Admin summaries are read models over retained
metadata-only events; they do not require indefinite raw event storage.

Retention cleanup must not call back into WordPress, mutate local plugin
settings, or change local approval/router/write state.
