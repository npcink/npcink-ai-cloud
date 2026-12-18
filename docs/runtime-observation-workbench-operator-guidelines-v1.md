# Runtime Observation Workbench Operator and Development Guidelines v1

Status: active implementation guidance.

Date: 2026-09-16.

## Purpose

This guide records the decisions and lessons from the Usage Statistics,
Troubleshooting, media observability, vector observability, and editorial
quality workbench iteration. It is intended to keep future Admin changes
focused on high-frequency operator work and the Cloud read-only evidence
boundary.

## Information architecture

The operator needs two distinct jobs:

- **Runtime observation** discovers trends, distribution, and impact. Usage
  Statistics, Media Observability, Vector Observability, and Editorial Quality
  Evidence are read-only views in one TAB workbench.
- **Runtime diagnostics** handles abnormal runs, evidence inspection, and
  single-run drill-down. It remains a separate route and navigation entry.

Observation tabs must preserve URL state so a filtered view is shareable and
refresh-safe. The tab must be the single entry point for the corresponding
view. Do not retain a second “related observation” link row below the table.

The Usage Statistics page is not a billing, revenue, retention, or commercial
analytics surface. Troubleshooting is not a WordPress configuration or write
control plane.

## Layout rules

Use one shared toolbar with two distinct groups: observation TABs and the time
range. They may share a row on wide PC screens and wrap on narrow screens.
Keep refresh with the active data view, and site/function/plugin dimensions
below the common toolbar. Do not repeat time controls inside each view.

The supported ranges are `1`, `3`, `7`, `14`, and `30` days (`24`, `72`, `168`,
`336`, and `720` hours). Admin summary and runtime evidence queries accept up
to 30 days; larger requests fail validation. Runtime samples remain bounded
at 5,000 runs, 10,000 provider calls and 10,000 meter events. Plugin history queries the full retained event set in the selected window;
group and individual-record pages are each bounded to 20 items in the UI
(API maximum 100). The older summary endpoint retains its latest-50 sample
for compatibility; that sample is not the history table source. A longer window does not increase retention or imply completeness.
Public customer endpoints retain their existing query limits.

The default observation window is seven days. Diagnostics retains its one-day
standalone default; incoming observation links always supply the selected
window explicitly. Test both 10-day-old and 20-day-old records so 14/30-day
options cannot silently query a seven-day projection.

## Navigation and context ownership

The active navigation item and top context label must be derived from the exact
pathname plus its view parameter. Exactly one of the four observation TABs
is current, including `?view=quality`. Media and vector observability must not be classified as Runtime
Diagnostics. When several routes share a workbench, give them an explicit
shared parent entry or a stable active group, while preserving the page title
and TAB state for the selected route.

The URL owns the selected window and site. Transfer those two shared filters
between observation views, while dropping route-specific format, focus and
pagination state. The quality view must pass the site to its API and must not
fetch hidden runtime/plugin data. A time-only change uses the App Router's
native History API integration, preserving browser back/forward without a
server-route reload. Shareable filters must be tested after direct entry,
TAB switches, reload and browser history navigation.

Every new route must be checked at the PC reference viewport. The first
viewport should show the workbench and its primary data surface. Empty,
partial-error, stale, and truncated states must be textual and explain the
scope of the evidence.

## Evidence and disclosure boundary

Keep statistics definitions collapsed by default. When expanded, use three
short labeled definitions for runs, success rate, and duration/missing values.
Plugin history shows its own retained-report, snapshot, and test-record scope;
do not mix runtime formulas into that view. Place commonly needed metric
definitions beside their labels using the shared focusable information hint.
Use one hint mechanism per metric, without a duplicate native title tooltip.
Hints explain the existing calculation; changing explanatory copy must not
silently change the denominator, sample limit, or missing-data semantics.

Cloud surfaces expose bounded operational evidence only. They must not expose
prompts, result payloads, credentials, or raw Provider requests. Low-frequency
quality evidence belongs behind its own TAB and must remain read-only. Long
identifiers and raw technical details belong in an inspector or disclosure,
not in the primary scanning table.

## Development workflow

Before editing an Admin route:

1. Declare the change envelope, non-goals, expected files, and verification.
2. Read the active Admin UI and validation standards and inspect the route
   manifest.
3. Classify route composition changes as L1; classify shared shell, API,
   domain, or runtime changes as L2.
4. Reuse Admin primitives and `--admin-*` tokens.
5. Add a focused browser assertion for the operator-visible contract, not only
   a source-text contract.
6. Run `check:admin-ui`; run `check:admin-ui:visual` for material layout or
   table changes.
7. Sync a coherent Cloud source checkpoint to M4 when runtime evidence is in
   scope. Report candidate, merged, and accepted states separately.

When the local macOS toolchain reports an Xcode license error, use the
installed CommandLineTools explicitly for the bounded command, for example:
`DEVELOPER_DIR=/Library/Developer/CommandLineTools`. This is an environment
recovery measure; it does not change source or acceptance authority.

## Review checklist

A reviewer should confirm:

- one clear operator job per route;
- no duplicate navigation or bottom “related” entry row;
- tab and filter state survive refresh and are URL-addressable;
- navigation highlight, page title, and breadcrumb agree with pathname;
- time options match backend-supported windows;
- empty, partial, stale, and truncated states are understandable;
- no Cloud boundary violations or write controls were introduced;
- focused browser evidence and required Admin gates are recorded.

## Historical lessons

Repeated visual defects came from treating each local block as an isolated
component: duplicate links were added below tables, low-frequency controls
competed with the primary scan path, and shared navigation state was inferred
from a broad diagnostic prefix. The corrective pattern is to establish the
operator job and information hierarchy first, then implement one shared
state owner and one URL-backed entry path. Screenshots are useful review
signals, but the final decision must be checked against the rendered route,
source revision, and M4 evidence state.

## Verification ownership and closeout

A green general frontend CI job is not a current route behavior receipt.
Whenever a link, TAB, filter or disclosure changes, update the focused behavior
test in the same change. Replace obsolete assertions with the new operator
path; do not merely delete navigation coverage. API tests must prove the query
range and scope as well as HTTP success. Mocked browser tests prove rendered
behavior; focused M4 backend tests prove container integration, and neither
claims real customer usage or human acceptance.

On Plugin Observability, the default time control and the summary request both
use 24 hours. When an operator applies a site or plugin filter after choosing a
time range, merge the change into the current browser URL, not a render-time
snapshot that can lag a history update. The focused browser case checks the
selected time control, URL and request together, including the combined 72-hour,
plugin and site scope. No table or disclosure changes were needed.

Retained data may remain visible after a refresh fails in the same scope, with
an explicit stale notice. A new site/time scope clears old data while loading;
a failure must not label the old scope as the newly selected scope. Missing
runtime evidence means unknown, not healthy. A failed quality request must not
show zero rates, an insufficient sample, or a no-candidate conclusion. Render
unavailable metrics as a dash and show one localized failure notice; keep raw
transport/contract errors out of the normal working surface. Time or status filters reset history pagination and its snapshot.
A failed page request clears the previous page and preserves the requested
filters for retry; it must not label old rows as the new page.

Before merge, bind each result to the source under test. After merge, promote
clean current master and verify the merged PR and accepted revision. Never
reuse a topic-branch candidate or historical screenshot as accepted proof.

The browser-to-API proxy is part of the evidence path. Mocked page responses
can conceal a missing allowlist route. Test the real proxy handler for the
exact `GET runtime-telemetry/runs` path, diagnostic capability enforcement,
query forwarding, and rejection of writes and raw subpaths. Keep these tests
alongside browser navigation and backend range tests.

For screenshots after viewport changes, wait for the chart canvas to match its
container and the sidebar padding transition to finish. Then capture the
stable layout with CSS animations disabled. A non-overflow assertion alone
cannot prove useful width allocation or a correctly resized chart.


## Dimension comparison and retained history contracts

`usage_statistics.comparison.sites` and `.functions` contain at most five
independent daily series plus an explicit Other series. Ranking is descending
run volume with ascending identifier ties, fixed across the full window.
Empty UTC days are zero-filled. Runs and failures share membership; do not
silently replace low-volume high-failure items when the metric changes. Tables
remain available for all returned groups. The 5,000-run cap and possible
truncation notice still apply to both charts and runtime tables.

`GET /admin/plugin-observability/history` is diagnostic-authorized and
metadata-only. It accepts the time/site/plugin/event/status/record-scope
filters, `view=groups|events`, `sort=latest|failures`, and bounded page sizes.
Database grouping/counting precedes LIMIT/OFFSET. No payload column is selected,
and a run correlation joins only within the event's site. Unknown statuses
remain Other, not success.

The first page returns `snapshot.at` and `snapshot.id`. Both are supplied for
subsequent pages so the selected time interval and maximum received event ID
remain fixed. Sort order ends with unique event IDs or group keys. New reports
do not move an existing snapshot's pages; refresh starts a new snapshot.
Retention deletion can still shrink a snapshot; the server clamps obsolete
page numbers and reports its actual page. This is bounded read consistency,
not an immutable audit export or a promise that every plugin event was received.

### Exact problems, runtime links and evidence scope

Problem history fixes site (including explicitly unassigned sites), plugin,
event, failed status and `error_code` before pagination. Omitting `error_code`
means no code filter; an empty value matches both NULL and empty codes. Individual
metadata includes the code. The optional `event_category=all|activity|status`
filters before LIMIT: status covers monitoring state/health reports; activity
retains other events, including unknown types. Summary `activity_category` only
filters recent activity and does not change headline totals.

`GET /admin/runtime-telemetry/runs?run_id=...` requires diagnostic authorization
and a non-empty `site_id`. Exact lookup applies both the selected site and the
bounded time window (including its upper bound); absence never substitutes a
different run. Links preserve run, site and window. This metadata projection
does not expose request or response payloads or establish WordPress adoption.

Vector `failure_groups` adds index/search failures, including missing codes,
with total/limit/truncation metadata (25 groups). The legacy search `errors`
projection is retained. Headlines use full index/search failure totals. Site
rows union search, index activity and retained snapshots, limited to 50 with
coverage metadata. Snapshot `captured_at` and `last_indexed_at` describe retained
stock, not activity inside the selected period. Period health signals explain
the score and do not establish current recovery.

Media and vector timelines add `bucket_end_at`. Admin shows the interval counts once, in tables rather than charts. Keep
small failure counts, boundaries and units; leave ad hoc comparisons to local AI
under the [diagnostics standard](engineering/diagnostics-development-standard-v1.md). Media distinguishes paused derivative-processing history,
windowed deliveries and current unexpired artifact stock. A format filter limits
delivery evidence to derivative-linked artifacts. Client receipt proves transfer,
not WordPress saving or adoption. No paused execution is re-enabled.

## Closeout lessons

A merged PR proves source integration, not branch/worktree cleanup. A clean
working tree does not mean all task branches were removed. Check local and
remote refs, open PRs, linked worktrees, and task-created standalone clones
separately. Squash merges can leave distinct commit identities even when the
complete source trees are equal; use PR merge evidence and tree comparison.
Preserve the main checkout, protected operations worktrees, unrelated bot PRs,
and historical evidence. Delete only explicitly authorized task-owned refs
and clean disposable copies after validating their exact identity.

When a layout decision changes, update every active normative description and
the documentation index in the same PR. A new guideline does not neutralize an
older still-active contradictory rule. Human visual acceptance, retained-data
limits, current build identity, and unresolved work must remain explicit in the
final report.

For a known accepted menu rename, compare old and current golden images before
updating existing baselines. A localized text-only difference is different from
a new layout baseline: preserve the failing receipt, record its exact region,
and rerun the affected cases. Never update an image to hide an unexplained
geometry difference or treat an automatic update as human visual acceptance.
