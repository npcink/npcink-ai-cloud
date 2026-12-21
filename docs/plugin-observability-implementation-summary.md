# Plugin Observability Implementation Summary

> 历史说明：告警代码、评分和全量转发不再适用。当前见[采集边界](paused-capabilities/plugin-event-facts.md)和[门户决策](paused-capabilities/observation-reduction-v23.md)。
> 当前决策见 [V18 插件观测退役](paused-capabilities/plugin-observation-retirement.md)。下文独立看板与人工提醒处置仅供历史回溯。


Status: historical implementation snapshot (2026-06-02), not a runbook.

## What Shipped

Plugin observability now has a practical v1 read model for:

- cross-site Cloud admin monitoring
- site-scoped Portal monitoring for end users
- hourly event and error trend charts
- plugin comparison charts
- site health tables
- error-code ranking and recent metadata-only errors
- health score and bounded attention items
- acknowledgement, mute, resolve, and clear-state workflow for attention items
- daily or weekly digest text derived from the same metadata summary

The Cloud monitoring surface remains read-only. It does not create a second
ability registry, second approval plane, second router, or WordPress write
owner.

## Key Contracts

- `docs/plugin-observability-v1.md` defines the metadata-only event contract,
  forbidden data, read model, health states, and attention item shape.
- `docs/plugin-observability-event-catalog.md` defines the current event
  families, error codes, and attention codes.
- `docs/plugin-observability-emitter-examples.md` gives concrete emitter
  examples for Abilities, Core, Adapter, and Cloud Addon.
- `docs/plugin-observability-e2e-acceptance.md` gives the real WordPress to
  Cloud acceptance checklist for Cloud Addon plus Abilities, Core, and Adapter.
- `docs/plugin-observability-plugin-side-handoff.md` gives copy-ready prompts
  for the plugin-side AI sessions that need to finish real trigger coverage.
- `history/trials/2026/plugin-observability-dedupe-smoke-2026-06-03.md` records the real Cloud
  Addon flush evidence and the stable `event_id` dedupe rule that ignores
  timestamp drift when `event_id` is present.

Any new emitter event should be added to the event catalog before a plugin
starts sending it.

## Backend Entry Points

- `app/domain/observability/plugin_events.py`
  - Ingests plugin events.
  - Deduplicates events.
  - Builds portal and admin summaries.
  - Adds hourly `timeline` buckets.
  - Adds top-level `health` and `attention`.
  - Adds top-level `attention_workflow` and `digest`.
  - Adds per-site `health` in admin summaries.
  - Cleans up raw plugin observability events after the configured retention
    window, defaulting to 180 days.
  - Stores operator workflow state in
    `plugin_observability_attention_states`.

- `app/api/routes/service.py`
  - Admin-facing summary route:
    `GET /internal/admin/v1/plugin-observability`
  - Supports `window_hours`, `site_id`, and `plugin_slug` filters.

- `app/api/routes/portal.py`
  - Portal-facing site route:
    `GET /portal/v1/sites/{site_id}/monitoring-overview`
  - Requires portal site access.
  - Returns only the authorized site's metadata summary.

## Frontend Entry Points

- `frontend/src/app/admin/plugin-observability/page.tsx`
  - Admin dashboard.
  - Shows health score, attention queue, event trend, plugin comparison, plugin
    breakdown, site health table, error-code ranking, and recent errors.
  - Lets operators filter watch items and mark them acknowledged, muted,
    resolved, or active again.

- `frontend/src/hooks/usePortalSiteMonitoring.ts` reads the authorized site's
  monitoring overview. The dedicated plugin summary, client and panel were
  [retired](paused-capabilities/observability-and-operations-review.md).

## Health and Attention Rules

Current health inputs:

- event count
- error count and error rate
- average latency
- last received event timestamp
- expected plugin reporting coverage
- ability catalog churn
- top error pressure

Current attention codes:

- `plugin_observability.inactive`
- `plugin_observability.error_rate_high`
- `plugin_observability.error_rate_elevated`
- `plugin_observability.plugin_error`
- `plugin_observability.plugin_missing`
- `plugin_observability.reporting_stale`
- `plugin_observability.latency_high`
- `plugin_observability.catalog_churn`
- `plugin_observability.top_error`

Attention items are capped so the dashboard stays usable. They are diagnostic
signals, not control-plane decisions.

## Verification today

The LocalWP buffer flush, demo seeder, dashboard checks and proposed alert
workflow are historical only. See [retirement evidence and offline checks](paused-capabilities/engineering-closeout-v39.md).
Use [current development access](119-development-migration-v1.md) only under separate authorization.

## Guardrails For Future Agents

- Do not expose `payload_json` in summary responses.
- Do not add prompt text, generated content, raw request bodies, raw responses,
  auth headers, API keys, tokens, cookies, signatures, or secrets to events.
- Do not make Cloud mutate local plugin configuration from this monitoring
  surface.
- Do not make Portal show cross-site admin data.
- Keep registration-class events sparse. Emit only when the ability catalog
  changes, a plugin activates, a plugin version changes, or a manual refresh is
  requested.
- Keep raw plugin observability retention bounded. The default retention window
  is 180 days and should not be replaced by indefinite raw event storage.
- Prefer new stable `event_kind`, `error_code`, or `attention` entries over
  ad-hoc display-only strings when adding high-value signals.
