# Plugin Observability E2E Acceptance
> 当前决策见 [V18 插件观测退役](paused-capabilities/plugin-observation-retirement.md)。下文独立看板与人工提醒处置仅供历史回溯。


Status: historical checklist (2026-06-02), not current acceptance instructions.

The original LocalWP flush, seed and dashboard checks are archived at
`bdc4a3bd:docs/plugin-observability-e2e-acceptance.md`. They are not authorized
for shared environments. See [current contract](plugin-observability-v1.md),
[offline checks](paused-capabilities/engineering-closeout-v39.md) and
[119 access](119-development-migration-v1.md). The trigger lists below describe
former coverage, not a requirement to upload all local events.

## Boundary

Plugin observability is metadata-only.

Cloud may store and display event counts, status, latency, stable error codes,
site ids, plugin slugs, event kinds, and bounded attention summaries.

Cloud must not store or display prompts, generated content, raw ability
definitions, raw callback payloads, raw HTTP bodies, API keys, cookies, nonces,
authorization headers, signatures, tokens, or WordPress content bodies.

The WordPress plugins remain the local truth for abilities, governance,
approval, OpenClaw projection, routing decisions, and WordPress writes. Cloud is
only an observability read surface and operator workflow detail.

## Required Components

WordPress side:

- `npcink-cloud-addon`
- `npcink-abilities-toolkit`
- `npcink-governance-core`
- `npcink-ai-client-adapter`

Cloud side:

- API, frontend, proxy, Postgres, Redis, and workers running.
- Latest Alembic migration applied.
- A provisioned active site and active Cloud API key.
- Cloud Addon installed, verified, and monitoring enabled.

Local Cloud smoke URLs:

```text
http://127.0.0.1:8010/admin/dev-entry?redirect=%2Fadmin%2Fplugin-observability
http://127.0.0.1:8010/portal/dev-entry?redirect=%2Fportal
```

## WordPress Addon Gate

Verify these states first:

1. Cloud Addon is installed and connected to the expected Cloud base URL.
2. Cloud API key verifies successfully.
3. Monitoring is enabled.
4. The WordPress site id shown by the addon matches the Portal site selector.

Expected when the addon is absent, unverified, or monitoring is disabled:

- No plugin events are uploaded.
- Portal may show an empty monitoring state.
- Admin may show no events for that site.

## Emitter Trigger Checklist

### npcink-abilities-toolkit

Trigger:

- Activate the plugin.
- Run the manual ability catalog refresh if available.
- Change the ability catalog in a way that changes the catalog hash.
- Execute one ability callback successfully.
- Execute or simulate one ability callback failure.

Expected event families:

- `abilities.catalog.changed`
- `abilities.callback.completed`
- `abilities.callback.failed`

Expected Cloud evidence:

- Admin plugin breakdown includes `npcink-abilities-toolkit`.
- Admin site-filtered view includes `npcink-abilities-toolkit`.
- Success callbacks increase event totals and success rate inputs.
- Failed callbacks create a stable error code and a recent metadata-only error.

Registration-class acceptance:

- Repeated page refreshes must not upload one registration event per ability.
- Repeating the same catalog hash should not create a new registration burst.
- A catalog hash change, plugin activation, plugin version change, or manual
  refresh may create a sparse registration-class event.

### npcink-governance-core

Trigger:

- Create one proposal.
- Approve one proposal.
- Reject one proposal where the local workflow supports it.
- Run one commit preflight that completes.
- Run or simulate one commit preflight that is blocked.
- Confirm audit metadata is emitted without raw proposal payloads.

Expected event families:

- `core.proposal.create`
- `core.proposal.approve`
- `core.proposal.reject`
- `core.proposal.plan_ingest` where plan intake is exercised
- `core.commit.preflight` with `status=ok` for success and `status=warning` or
  `status=error` for blocked/failed paths

Expected Cloud evidence:

- Admin plugin breakdown includes `npcink-governance-core`.
- Admin site-filtered view includes `npcink-governance-core`.
- Blocked or failed states appear as warning/error metadata, not as local
  approval controls.
- Cloud does not expose raw proposal payloads or mutate local approval state.

### npcink-ai-client-adapter

Trigger:

- Dispatch one OpenClaw adapter request successfully.
- Dispatch or simulate one adapter failure.
- Trigger one Core API request path from the adapter.

Expected event families:

- `adapter.openclaw.dispatch.completed`
- `adapter.openclaw.dispatch.failed`
- `adapter.core.request`
- `adapter.proposal.create`

Expected Cloud evidence:

- Admin plugin breakdown includes `npcink-ai-client-adapter`.
- Admin site-filtered view includes `npcink-ai-client-adapter`.
- Adapter failures influence health, attention, error ranking, and recent
  errors.
- Cloud does not expose raw OpenClaw requests, raw responses, or WordPress write
  payloads.

### npcink-cloud-addon

Trigger:

- Verify connection.
- Upload a batch that contains accepted events.
- Temporarily make Cloud unavailable, then restore it and flush the local
  buffer if the addon supports buffering.

Expected event families:

- `addon.batch.uploaded`
- optional bounded upload failure/retry metadata

Expected Cloud evidence:

- Addon upload telemetry stays sparse.
- Upload success/failure is metadata-only.
- Addon does not become a second plugin registry or local control plane.

## Deduplication and Rate-Limit Acceptance

Run this after the WordPress emitters are wired:

1. Record current admin event totals for the site and plugin.
2. Refresh the WordPress admin page five times without changing the ability
   catalog.
3. Refresh the selected site record in Portal.
4. Record event totals again.

Expected:

- Registration-class totals do not grow by one event per ability per request.
- Same catalog hash does not create a burst.
- Callback, preflight, adapter dispatch, and addon upload events may grow only
  when the corresponding real action occurred.

Then force a catalog hash change or manual refresh.

Expected:

- A sparse `abilities.catalog.changed` event appears.
- Health does not degrade from registration noise alone.
