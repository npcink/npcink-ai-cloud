# Cloud Usage Observation Contract v1

Status: active implementation contract; production enablement remains separately human-gated.

## Purpose

Record the minimum metadata needed to understand how Cloud capabilities are used,
where they fail, and whether the reviewed WordPress editor loop is being adopted.
This is a passive, payload-free operational evidence contract. It is not a
product analytics platform and does not authorize automatic product mutation.

## Evidence sources

Cloud uses existing records as the primary evidence chain:

1. `run_records` — one logical Cloud execution, its site, ability, profile,
   status, bounded error code, timing and selected execution metadata.
2. `provider_call_records` — a recorded Provider execution (not a wire-attempt counter), including Provider,
   model, latency, token counts, cost, retries, fallback and bounded error code.
3. `customer_journey_events` — optional WordPress editor journey transitions,
   uploaded only under the existing verified monitoring consent boundary.
4. `plugin_observability_events` — metadata-only adapter/plugin health events,
   uploaded only by the verified Addon under the existing consent boundary.
5. `editor_assist_quality.v2` and `cloud_agent_feedback.v1` — bounded adoption
   evidence, never subjective satisfaction or writing-quality proof.
6. `usage_rollups` — read-only aggregated snapshots for bounded trend reporting.

The stable correlation key is the authenticated site's Cloud `run_id` where a
run exists. A Provider call is not a logical usage event: retries and fallback
attempts must remain distinguishable from the parent run.

## Coverage audit: what a CLI reader can conclude

| Path | Observable evidence | Limit |
| --- | --- | --- |
| Text, Smart Ask model steps, WordPress connector, image generation/vision | `RuntimeService.execute` → durable Run; associated Provider rows if recorded | An idempotent replay is not a new Run. A chain of model steps is not a count of user questions. |
| Formatting, managed web search, knowledge sync/search and image source | Special handlers create Runs, even where an external model is not required | Successful direct searches expose a nonnegative result count when supported. Filtered results may also be zero. No query text or source URLs. |
| Execution admission | `authorize_runtime_request` records `execute` denials separately, even if a provisional run ID never becomes a Run | Do not count `resolve`, `status`, allowed decisions or rejections as Run failures. Capability filters cannot be applied reliably. |
| Public authentication | `record_runtime_guard_rejection` writes multiple scopes. CLI global counts use only `public_post_site` for POST `/v1/runtime/execute` | Claimed sites are not verified; no site attribution, no keys, traces, IPs or guard payload. Missing scope and failure to persist are gaps. |
| WordPress connector output | Only known failed-output reasons in `wordpress_ai_connector_quality.v1` | Null does not imply usable output. There is no universal raw finish-reason record. |
| Addon delivery and editor actions | Verified opt-in collector, editor quality and bounded feedback | A local transport error may occur before or after dispatch. No universal transport receipt was found in the Addon request path. Missing server evidence is inconclusive. |

Schema validation, site mismatch, routing or pricing errors before admission are not
universally represented by these sources. No new request-body logging, new UI,
or independent tracking store. Existing `RuntimeAnomalyTable` and `DiagnosticAiCopy`
provide human discovery and context handoff; that is source review, not browser acceptance.

## Normalized observation fields

Read models may expose only the following bounded dimensions:

- occurrence time and bounded time window;
- authenticated `site_id` where site scope is authorized;
- `run_id`, ability name/family, task key and client surface;
- Addon/WordPress version buckets when provided;
- status, stable error category and stable error code;
- duration, retry count and fallback state;
- Provider/model identity, token counts and cost where the caller is allowed to
  see operational economics;
- adoption state: `unknown`, `presented`, `accepted`, `rejected`, or `saved`;
- sample size, evidence completeness and sample stage.

`unknown` is a valid state. A successful Cloud run does not imply adoption, and
missing adoption evidence does not imply rejection.

## Forbidden data

This contract must not add or expose:

- prompts, source text, generated text or WordPress content;
- post/comment IDs, URLs, DOM state, email addresses or WordPress user IDs;
- raw request/response bodies, arbitrary exception messages or stack traces;
- credentials, cookies, nonces, authorization headers or internal paths;
- automatic approval, preflight, routing, prompt, model or WordPress write
  authority.

Existing runtime result/input storage remains governed by its separate result TTL.
Operational observation retention must not be used as a reason to retain those
payloads longer.

## Retention

The initial retention contract is:

- raw plugin and editor-observation events: 180 days;
- global `runtime_daily_v1` snapshots: 270 completed UTC days by default, keyed
  by run start day. The existing hourly rollup records yesterday, refreshing
  pending counts during the following day. No historical backfill; omitted days
  are unknown. Cleanup selects only this global scope by day, never shared
  summary/profile/instance snapshots or WordPress delivery buffers;
- runtime input/result payloads: existing, separate short TTL;
- Cloud production activation/configuration: separate human authorization.

Daily snapshot cleanup must report the cutoff, deleted count and whether a bounded batch
was full. Historical evidence states must remain explicit after cleanup; absence
of a retained row is not evidence that an operation never happened. Retention
does not by itself expand every read surface: the current Customer Journey API
and editor-quality read models have shorter bounded query windows. A six-month
read view requires a separate scale and evidence review; it is not implied by
retaining the raw rows.

Runtime telemetry and run diagnostics reject exact windows starting more than
180 days ago. The retention worker physically deletes completed Run and Provider
records together, oldest finish first, in a single transaction per batch. Run
start, finish and every call must be strictly older than 180 days. No deletion
of pending callbacks, unresolved budget reservations, unexpired results, parents
with retries, or runs referenced by media assets, batch items or dependent
metrics. These rows remain until their dependencies clear. The worker reports
`runtime_details` counts and cutoff separately from result-payload purges.
Deletion ends Run idempotency replay for the deleted key. Independent billing,
usage, audit and daily aggregate records are not deleted by this policy; historical
identifiers may no longer resolve. No historical data is reconstructed.
Never infer missing calls from expired detail. No extension of content TTL, no
joining editor adoption to costs. Current bounded detail reads remain at most
90 days per exact window. [CLI examples](../cli/README.md) distinguish those
reads from the global day series. Site-specific detail cannot be recovered from it.

The read-only `diagnostics adoption` projection reuses the editor quality session
cohort, without loading model attribution, billing or individual session IDs into
the response. The full Web quality endpoint stays outside the CLI allowlist.
A cohort over the event limit returns unknown totals, never a partial rate.

## CLI-first read boundary

See the [Admin-to-CLI coverage standard](engineering/admin-cli-read-coverage-v1.md) for permissions, exclusions and the per-page inventory. [Paged event reads](../cli/README.md#015按固定窗口续查运行事件) cover retained operational projections, not complete billing or editor histories.

Cloud is the fact source; the existing read-only Admin CLI is the primary
consumer for investigation. Local AI may retrieve bounded runtime, run, feedback,
Provider and audit evidence through the CLI, correlate it by `run_id`, and make
its own comparison or diagnosis. Cloud must not encode a fixed investigation
sequence or replicate that analysis as another dashboard.

Admin Web remains a compact human-facing problem finder: current scope, overall
status, recent anomaly, affected object/count, sample limitation, and the CLI or
run entry point. It is not the primary analysis surface. New fields should be
added to an existing read contract when possible; do not add a dedicated chart,
analysis page, or one-command diagnosis merely to mirror local AI reasoning.

The retained data contract therefore prioritizes machine-readable, bounded,
correlatable evidence over presentation-specific summaries.

## Read-only improvement loop

The intended loop is:

```text
passive Cloud use
  -> run/provider evidence
  -> bounded error and latency summary
  -> optional consented editor adoption evidence
  -> one reproducible issue candidate
  -> narrow fix and regression test
  -> separate M4/production/human evidence
```

No summary, threshold or issue candidate may automatically change a Prompt,
Provider, model, router, preset, workflow, approval state or WordPress content.
