# Cloud Admin UI Standard v1

Status: active implementation standard.

Current device scope and local check selection follow
[PC scope and selective verification](frontend-pc-scope-and-selective-verification-v1.md).
Development and UI acceptance currently target PC only; mobile/tablet work is
out of scope. Narrow PC windows remain in scope.

Purpose: keep `frontend/src/app/admin/**` a compact PC operator workspace when
human or AI contributors add and change routes. This standard turns the
accepted information architecture into reusable implementation rules and
executable gates.

This document composes with:

- [Cloud Admin Information Architecture v2](cloud-admin-information-architecture-v2.md);
- [Admin content priority contract](cloud-admin-visual-information-architecture-review-standard-v1.md#admin-content-priority-contract) — required visible/disclosed/evidence/redundant inventory before changing Admin content;
- [Cloud Admin Frontend Engineering Standard v1](cloud-admin-frontend-engineering-standard-v1.md);
- [Admin Quiet Queue Contract Index](admin-ui-spec.md);
- [Cloud Admin Customer Operations Workspace Standard v1](cloud-admin-customer-operations-workspace-standard-v1.md);
- [Cloud Admin Feedback And Layout Contract v1](cloud-admin-feedback-and-layout-contract-v1.md);
- [Cloud Content Generation Boundary v1](cloud-content-generation-boundary-v1.md).

If a visual preference conflicts with product ownership, security, audit, or
accessibility, preserve the stronger boundary first.

## 1. Reference Implementation

`/admin/ai-resources` is the accepted PC reference for a `queue` page:

1. compact title and scope;
2. one summary strip;
3. search, status filter, latest operation, and one create action;
4. one semantic comparison table;
5. Configure beside each supplier; normal connection tests in More, with failed-test retry kept visible;
6. a wide edit workbench with separate connection, account-model, and read-only
   reference tabs;
7. explicit credential replacement instead of a prefilled secret field;
8. enabled/account counts, account fetch, and search remain visible, with a
   visible unconfirmed-count filter. Optional filters start collapsed. Reference
   browsing never changes account rows or counts; source/history/timestamps
   belong in the reference tab. Account fetch independently checks source
   freshness and refreshes references after 24 hours, with separate failure and
   retry (see [model reference contract](model-reference-metadata-v1.md));
9. More operations appears only for account directories larger than one page
   and groups confirmed filtered batch mutations in flow. No manual model-add
   or disable-all shortcut. Model switches stay visible; context, price,
   source/date, and capability detail expand per row. Missing exact-ID metadata
   is explained. Hide pagination for a single page.

The reference route is a pattern, not a universal page template. Routes must
still use the page model that matches their operator job.

### Bounded model test

Supplier model rows may open **Model test / 模型测试** for a saved, enabled
text/vision model. This is an Admin integration diagnostic, not a chat,
benchmark, batch evaluation, or WordPress editor surface. The shared workbench
shows editable input, a few examples, optional image input, actual output,
dispatched provider/model, latency, input/output tokens, and a server test ID.
Return restores the supplier draft; testing never saves it. One primary action
starts the test. Failure keeps input and allows explicit retry; no duplicate toast.

The additive `POST /api/admin/provider-connections/{id}/model-tests` proxy requires
`can_manage_catalog`, with the internal route requiring token authentication,
idempotency/replay protection, and the existing Provider spend guard. It accepts
only `model_id`, `capability` (`text`/`vision`), `prompt` (1–4000 characters), and
optional `image_data_url`. There is no arbitrary endpoint, API key, routing
override, fallback, system prompt, tools, or advanced generation parameter.
The exact saved model must exist in the account catalog. A test uses the saved
connection, 60-second timeout and 2,048 output-token limit (including reasoning where supplied). Vision defaults to a
256×256 red square; uploads are PNG/JPEG/WebP up to 512 KB / 4 MP, decoded,
sanitized and resized on the server. Remote image URLs are rejected.

Output is transient Markdown rendered without raw HTML, embedded images, or
active controls. External links permit only HTTP(S) and open with isolation.
The result includes a read-only USD cost projection: supplier-reported amount
when available, otherwise tokens × complete catalog rates, or fresh exact
provider/model reference rates (same snapshot as an active source, <24 hours).
No aliases, cross-provider reference guesses, external refresh on dispatch, or
missing-price-as-zero. Cache rates are used when present; falling back to the
input rate is explicitly conservative. Missing usage or required rates means
“unable to estimate”. Details disclose per-million rates, source and timestamp;
estimates are not supplier bills, and reference rates never affect budgets,
routing or customer billing. Tiny positive amounts must not display as zero.
Only diagnostic metadata enters the existing
service audit (test ID, model/provider, kind, latency, tokens, outcome/error);
prompts, images and outputs are not persisted. Test IDs are distinct from
business `run_id`s, and tests create no customer usage or business run rows.
Provider budget claims still account for dispatch. Successful custom tests mean
**this call succeeded**, and never update capability evidence or runtime profiles.
Keep the existing explicit capability-verification path separate. Development
acceptance uses available M4 Ollama models; no paid calls solely for evidence.
Saved local connections retain their server-side `secretless` flag when preview
or edit omits it. The redacted browser projection need not expose this flag;
an explicit `false` still replaces the saved value.

The customer operations workspace provides two bounded references:

- `/admin/accounts` is the customer-directory `queue`: shared create dialog,
  dominant search, bounded filters, one semantic customer table, and one
  Detail row action;
- `/admin/accounts/[accountId]` is the customer `detail`: six task tabs,
  compact current-state summaries, semantic tables for repeated comparison,
  one outer action row per active task, shared drawers for long read-only
  evidence, and shared dialogs for bounded comparison or mutation work.

`/admin/coverage` remains the separate needs-action service queue. It is not a
second customer directory and must not be merged into the Accounts route.

`/admin/external-services` is the accepted PC reference for a
`configuration` page:

1. one readiness summary and one active service category;
2. one semantic table for scanning service role, state, credential readiness,
   and runtime enablement;
3. configure as the primary row action and connection test as the secondary
   row action;
4. one shared workbench for the active service;
5. one dense semantic configuration table for setting, value, and action/note;
6. explicit credential replacement and an object-specific confirmation before
   clearing a credential and disabling the service;
7. row-associated save and test feedback.

`/admin/runtime-profiles` is the accepted PC reference for a
candidate-chain configuration page:

1. one semantic profile table showing usage, primary model, fallback model,
   state, and one configure action; unassigned candidates stay explicit;
2. one shared wide workbench instead of a route-local dialog;
3. primary/fallback configuration above the candidate list, with timeout in
   seconds and retry policy inside advanced settings;
4. one stable supplier/search toolbar;
5. one semantic candidate table with radio columns for primary and fallback;
6. an independent dialog draft and immediate save of only the current usage;
   cancel, Escape, and close discard it from the main workbench; in the compact
   advanced view, Escape/close returns to the candidate chain and retains the
   draft; no page-level second save;
7. contract identity, revision, and other low-frequency evidence outside the
   default working table; do not duplicate Toolbox candidates already shown in
   the usage directory. Candidate order, routing rules, and actual-call
   evidence retain their existing source. Advanced parameters use the named
   text entry and compact view defined in the information-priority standard §14.

The three primary runtime-configuration routes form one visual family without
sharing an identical body layout:

- `/admin/external-services` summarizes ready services before the active
  service directory;
- `/admin/vector-settings` summarizes the fixed profile and readiness before
  its connection table;
- `/admin/runtime-profiles` summarizes configured, unconfigured, paused, and configuration-error counts
  before the candidate-chain directory.

Use `Ready` / `已就绪` for an operable runtime object, `Needs config` /
`待配置` for an incomplete object, and `Configuration saved` / `配置已保存`
only for persistence. Model onboarding instead names the proven stage:
`Connection saved`, `Catalog fetched`, `Usage configured`, and `Capability verified`.
An enabled text model absent from the account catalog is `Catalog unconfirmed`,
without an additional paid verification gate. Paused usages do not count as
configuration errors, and Cloud configuration does not establish site adoption.
Keep each route's operator-specific working
surface; visual consistency does not require wrapping all three routes in the
same extra panel or adding another shared component.

`/admin/service-settings` is the accepted PC reference for a compact
multi-group settings page:

1. one compact status summary without decorative metric pills;
2. one shared settings workbench with a stable group directory and one active
   configuration panel;
3. selected groups use a quiet background and status dot instead of a heavy
   dark card;
4. simple settings use the semantic three-column configuration table;
5. stored credentials remain concealed until the operator explicitly chooses
   replacement;
6. email preview uses the shared workbench dialog instead of route-local modal
   focus and geometry code.

It is also the first compact-density reference. Its profile directory and edit
workbench keep policy and candidate selection in continuous tables, show normal
metadata inline, and reserve secondary identifiers for tooltips or
low-frequency evidence. Other routes remain on standard density until their
own operator workflow is reviewed and accepted.

`/admin/troubleshooting` is the PC reference for a `diagnostic` page.
The operator-authorized refinement on 2026-10-07 replaces the earlier
three-card grid and nested disclosure pattern; visual acceptance of the
new candidate remains separate from this target contract:

1. a compact title/time-window/action row, followed by visible source freshness
   and scoped filters when present. Dynamic context uses the explicit `scope`
   and `freshness` header slots, never static description help;
2. the 2026-11-04 operator-approved refinement places the selected-period
   conclusion beside its historical/recovery qualification, before factual
   metrics. Completeness shows its same-source applicable run denominator;
   unknown denominators remain unknown. Do not infer current outage or recovery
   from historical counts;
3. one bounded anomaly list carrying severity, count with its unit, and scope;
4. one adjacent inspector that selects the first anomaly when no focus is
   provided. Keep explicit URL focus on refresh, including an absent-issue
   state when the returned evidence does not contain it; selecting another anomaly opens
   its overview. The inspector has one task tab row: Overview, Run records,
   and Daily trend. Overview shows current sample clues and limits, the next action and its
   investigation entry, recovery verification, then function totals;
5. Run records initially shows five returned records, loading, partial/total
   failure, empty state, and retry. Complete metadata opens in the shared
   inspector drawer with focus containment and recovery;
6. Daily trend shows only the selected anomaly with its actual calls/runs
   unit. No nested disclosure or repeated inner title;
7. auxiliary definitions use the bounded shared help tip, available by hover,
   keyboard focus, and touch click. Operational errors, empty states, recovery
   status, and next actions remain visible in their task panel. Overall trends
   and editorial quality stay in Usage Statistics. Secondary diagnostic tools
   appear as direct, wrapping links in the page footer; do not place a plain
   navigation directory behind an extra drawer. Long help and record detail
   reuse the shared inspector drawer;
8. the short anomaly list ends at its own height. Both adjacent frames start
   at the same top edge, with matched compact headers and surface boundaries.
   At desktop widths the queue uses the shared 20rem width token; below the
   desktop breakpoint the panels stack. At every PC width, next-action guidance
   precedes the function table; do not add a second wide-screen split between
   them. Limit prose reading width while allowing tables to use the evidence
   surface. Numeric columns align to the right. Recovery status belongs beside
   the inspector title; investigation export sits with the other actions. Help tips flip
   above the trigger near the viewport bottom;
9. no mutation, routing, provider, prompt, approval, or WordPress write
   authority. Function totals and anomaly counts have different denominators;
   never derive missing counts from rounded completeness percentages.

The shared `AdminActionGuidance` presents explanation, current evidence,
limitations, next step, actions and verification. Callers own business state,
severity and all effects. `BackofficePageHeader.descriptionDisplay` explicitly
chooses visible static explanation or help; existing defaults remain compatible.
Dynamic scope, freshness, unknowns and blocking facts must use visible slots.

The executable projection of the route matrix and accepted dimensions lives in
`frontend/admin-ui-manifest.json`.

Runtime observation, affected-versus-comparison evidence and recovery review
follow [Runtime Observation and Diagnostic Closure](runtime-observation-diagnostics-v1.md).

### 1.1 Diagnostic Density Tier v2 (operator-authorized 2026-09-22)

Following six operator feedback rounds on `/admin/troubleshooting`, the
operator authorized a compact density tier for every `diagnostic`
page-model route. Any diagnostic route may adopt, without a further
per-route exception:

- the shared `BackofficePageHeader` compact density — a one-line toolbar
  with the page title, inline source freshness, secondary links, and the
  refresh action — rendered by the shared primitive instead of the
  padded header card, plus the shared `BackofficePageStack` compact
  spacing;
- a compact factual metric row above the evidence surface. The current
  `/admin/troubleshooting` reference uses an adjacent bounded queue and
  inspector with Overview, Run records, and Daily trend task tabs;
- a selected-anomaly trend with a chart/table toggle and the actual calls/runs
  unit. Overall usage trends and editorial quality remain in Usage Statistics.
  Other diagnostic routes adopt only the applicable density primitives; they
  do not inherit the historical nested-card or four-tab composition.

Queue, detail, and configuration routes keep default-density typography
on the shared flat header, plus the quiet-surface rules. The tier also carries its own material tokens
(operator reference: the dash.cloudflare.com admin), emitted through
the `admin-tier-compact` scope: a neutral tight-tracked system sans,
white cards shaped by a 1px ring instead of hard borders with 8px
corners, contrast-based selection states instead of accent fills, and a
single link accent. The admin shell canvas uses the matching neutral
surface. On 2026-09-22 the operator extended the tier to every
diagnostic-model route: usage statistics, plugin, media, and vector
observability, agent feedback, the AI advisor, audit, and runtime
diagnostics. A diagnostic route joins the tier by passing
`density="compact"` (or `spacing="compact"`) to the shared primitives,
never by forking local toolbar geometry; `/admin/troubleshooting` is
the accepted reference for the tier.

## 2. PC Geometry And Density

- Primary target: desktop operator use at 1280 CSS pixels and wider.
- Expanded sidebar: `208px`; collapsed rail: `64px`.
- Wide edit workbench: no more than `1152px`.
- Compact configuration workbench: no more than `960px`.
- Comparison-heavy queues use semantic tables.
- The first working surface should begin within the first two desktop
  viewports.
- Use compact rows, one-line utility copy, dividers, and whitespace before
  adding another card.
- Shared workbench primitives expose an opt-in `density="compact"` mode for
  high-frequency PC configuration work. It uses `32px` controls, approximately
  `40px` rows, `4px` corners, flat section headers, and one-line secondary
  information. The default density remains unchanged so a pilot does not
  silently restyle unrelated routes.
- Compact density is an information-architecture choice, not a route-local
  collection of reduced padding classes. Apply it consistently to the dialog,
  configuration table, and primary data-table frame for the selected task.
- Compact controls must reduce height, vertical padding, line height, corner
  radius, and focus treatment together. Do not place the standard `44px`
  control padding inside a forced `32px` height; clipped labels are a failed
  density implementation.
- Compact tables use one structural boundary at a time. Comparison-heavy data
  tables use a quiet header and low-contrast row dividers. Short, fixed
  configuration tables use a quiet header boundary plus whitespace between
  rows. Neither restores an outer rounded frame, and interactive controls keep
  their own visible boundary.
- Preserve existing responsive implementation; mobile and tablet adaptation
  and acceptance are outside the current PC-only development scope.

Geometry values must come from the shared `--admin-*` tokens in
`frontend/src/app/globals.css`. Do not repeat equivalent width literals in
route files.

### 2.1 Typography Scale (operator-authorized 2026-11-26)

Typography values come from the shared `--admin-font-*` tokens in
`frontend/src/app/globals.css`. Do not set page titles to `32px`,
`md:text-[2rem]`, or an equivalent `text-2xl` enlargement.

- Queue and diagnostic compact page titles use `--admin-font-title-compact`
  (`20px`, semibold).
- Overview and configuration (default-density) page titles use
  `--admin-font-title` (`20–22px`, semibold; the token is `22px`).
- Section titles use `--admin-font-section` (`16px`, semibold).
- Body copy, primary table text, buttons, and form labels use
  `--admin-font-body` (`14px`).
- Helper copy, table headers, badges, freshness, and sidebar group names use
  `--admin-font-meta` with `--admin-font-meta-leading` (`12px` / `leading-5`).

`.admin-shell .glass-panel h1` must resolve through `--admin-font-title`.
`BackofficeStatusBadge` and `BackofficeTag` share the meta size; do not
restore uppercase tracking micro-type on those primitives.
Section kickers, definition labels, and `BackofficeLayer` eyebrows also
use `--admin-font-meta` without uppercase wide tracking. In-page section
titles use `--admin-font-section` (`16px`); they must not compete with the
page title by using `text-xl` or equivalent hero typography.

### 2.2 Icon System And Refresh Actions (operator-authorized 2026-11-26)

Admin icons go through the shared `AdminIcon` primitive: 24-pixel grid,
outline, `strokeWidth` 1.75–2, default sizes 16 or 20px, and `currentColor`.
Do not copy the Portal icon kit into Admin. Close and overflow affordances
use `AdminIcon` (`close`, `more`), not typographic `×`, `X`, or `⋯`.

Toolbar Refresh is an icon button (`AdminRefreshButton`,
`data-ui="admin-refresh-action"`) with a tooltip and an accessible name
(the existing “刷新” / `Refresh` label, or the surface’s existing refresh
copy). Primary actions stay labeled in text. Do not turn “清除筛选” /
Clear filters into an icon button; it remains a text link (§2.2 of the
Quiet queue contract). Support Apply / Inspect and audit Apply filters stay
visible text.

Customer-queue pages (accounts, subscriptions, coverage, tickets) default
to `BackofficePageHeader density="compact"`. When `descriptionDisplay` is
omitted, the compact header places the description in the title hint rather
than inline beside the title.

### 2.3 Layout Hierarchy (operator-authorized 2026-11-26)

Whitespace and alignment come first. Do not wrap ordinary page identity
in another card.

- `BackofficePageHeader` at default density is a flat header, not a
  `glass-panel` or other independent large card. Typography is unchanged
  from §2.1: default titles stay 20–22px, compact titles stay 20px.
- Overview todo/action rows must not stretch counts across the row with
  `justify-between` or an equivalent. Keep the count and the follow-up
  action tight to the title group (a mid-dot line or packed trailing
  cluster).
- Coverage status pills: zero-count, inactive secondary states are not
  shown as high-contrast resident pills. Put them behind a “more statuses”
  disclosure, and force the disclosure open when one of those values is
  selected. Valued categories, Needs action, and All remain discoverable.
- Diagnostic `runtime-diagnostic-metrics` is a compact factual row, not a
  large-numeral metric wall. Do not change telemetry meaning, query
  parameters, or the URL window. `AdminObservationWindow` remains the
  current-window control; destination-tab adjustment hints may stay on
  those tabs only.
- Freshness belongs in the page header `freshness` slot (or the existing
  compact freshness treatment), not as a competing summary pill.

The Phase 1 commercial freeze note is out of this batch: executable
navigation contracts retired the shell `noteKey` after commercial
development resumed, and re-hanging it would conflict with that gate.

### 2.4 Section Titles, Compact Metrics, And Brand Weight (operator-authorized 2026-11-26)

This batch sits on top of §2.1–§2.3. Do not roll back typography tokens,
flat headers, refresh icon buttons, or the layout-hierarchy density work.
Do not change “清除筛选”, Support Apply / Inspect / view-pill, or the
retired `admin.commercial_freeze_hint` contract. Do not sweep unreviewed
site-detail or observability-only layouts, or the login `text-3xl` title,
in this batch. Shared primitives may quietly tighten pages that already
use them.

- Account-detail tabs and the overview “platform usage and extended
  evidence” disclosure use section titles at `--admin-font-section` and
  kickers or definition labels at `--admin-font-meta`, without uppercase
  wide tracking. Keep alerts and actions; do not introduce a second hero
  title inside the page.
- `BackofficeMetricStrip` offers `density="compact"`: labels at the meta
  size, values at `--admin-font-body` or `--admin-font-section`, never
  `text-[1.45rem]` or `0.68rem` tracked uppercase labels. The overview
  extended-evidence block must use this density. Question titles such as
  platform health and commercial follow-up drop to `16px`. The portal
  variant is unchanged. This batch does not have to migrate every call
  site.
- Sidebar and login wordmarks use `--admin-font-meta` and must not use
  `0.24–0.3em` tracking or forced uppercase. `.brand-mark` is a quieter
  tile (less shadow and fill contrast) in the same weight family as the
  header’s linear icons. Do not redesign a colorful logo.
- The unit-economics toolbar refresh is `AdminRefreshButton`
  (`data-ui="admin-refresh-action"`) with tooltip and accessible name
  from the existing `admin.economics.refresh` copy.
- In the package directory, the active-subscription cell packs the count
  and the “all subscriptions” link without a wrapped trailing comma. The
  all-subscriptions action keeps its persistent link affordance (`›`).


### 2.5 Unstretched Page-Header Summary Rows (operator-authorized 2026-11-27)

This batch sits on top of §2.1–§2.4. The sparse default-density header is a
layout stretch, not a typography change. Do not roll back typography tokens,
flat headers, or earlier density work. Configuration pages keep default
title size (20–22px); do not switch them to queue compact titles. Do not
change “清除筛选”, Support Apply / Inspect / view-pill, or the retired
`admin.commercial_freeze_hint` contract.

- Default-density `BackofficePageHeader` summary rows must not use
  `justify-between` (or an equivalent such as `flex-1` plus end alignment)
  to stretch `summaryItems` and `summaryAside` across the full width.
  Counts and the aside belong in one left-aligned, compact wrapping group.
  Title-row secondary actions may stay on the right (for example Model
  suppliers and Technical information).
- Fix this in the shared header so similar pages inherit it.
  `BackofficeConfigurationHeader` remains a passthrough alias.
- On Runtime Profiles, the site media recognition cluster stays visible in
  the header. Do not hide it in a disclosure or move it into the table.


### 2.6 In-Card Title/Aside Rows, Overview Meta Type, Access Refresh, And Diagnostic Section Titles (operator-authorized 2026-11-27)

This batch sits on top of §2.1–§2.5. Do not roll back typography tokens,
flat headers, refresh icon buttons, metric density, or unstretched
page-header summary rows. Do not change “清除筛选”, Support Apply /
Inspect / view-pill, or the retired `admin.commercial_freeze_hint`
contract. Do not sweep the login `text-3xl` title, the subscription-detail
“刷新本期账单统计” primary CTA, or the parked table-frame chrome,
site-compliance directory tracking, plan 0.68rem badges, or audit mono IDs.

- Overview first-screen “警示” severity pills and the “直达队列” kicker
  use `--admin-font-meta` (12px) via `admin-meta-label` or equivalent,
  without uppercase wide tracking. Do not change todo logic, packed
  counts, or queue targets.
- In-card title/aside rows must not use `justify-between` (or an
  equivalent such as `flex-1` plus end alignment) to stretch a status
  badge or trailing action across the full width. Title cluster and aside
  belong in one left-aligned, compact wrapping group, landed through a
  shared primitive. This applies to the overview extended-evidence
  section headers (warning badge, “客户 →”, “服务状态 →”, “检查运行时来源 →”)
  and to customer-access / commercial rows that currently flush “缺失”,
  “暂停账户”, “打开套餐选项 / 打开 Agency 操作 / 打开订阅修复”, and the
  coverage “活跃” badge to the far right. Do not change those actions’
  visibility, labels, or meaning. Page-header title-row secondary actions
  (for example “发送通知” and “返回客户列表”) may stay on the right.
- “刷新访问证据” on customer access is `AdminRefreshButton`
  (`data-ui="admin-refresh-action"`) with tooltip and accessible name
  from the existing `admin.customer_ops.recheck_access` copy. Do not
  change “返回服务状态复核” or “暂停账户”, and do not convert
  “刷新本期账单统计” in this batch.
- Plugin, media, and vector observability, plus Agent feedback, finish
  the §2.4 / Spec §2.5 section typography: leftover eyebrow + `text-xl`
  heroes and `0.16–0.18em` tracked labels (including disclosures) use
  `admin-section-title`, `admin-section-kicker`, and `admin-meta-label`
  (16px / 12px, no wide tracking). Do not change query logic, window
  filters, or compact page titles.



### 2.7 Compact Default Page-Header Vertical Rhythm (operator-authorized 2026-11-27)

This batch sits on top of §2.1–§2.6. The remaining emptiness in default-density
headers is vertical rhythm (padding and stacked gaps among title, description
or scope, and summary), not typography size and not the left-right summary
stretch already fixed in §2.5. Do not roll back earlier typography, packing,
or refresh work. Configuration and default titles stay 20–22px
(`--admin-font-title`); do not switch them to queue compact titles. Do not
change “清除筛选”, Support Apply / Inspect / view-pill, or the retired
`admin.commercial_freeze_hint` contract. Do not sweep parked items (login
`text-3xl`, the subscription-detail billing refresh CTA, table-frame chrome,
site-compliance directory tracking, plan 0.68rem badges, audit mono IDs, or
the shared workflow-metadata 20px / plugin-drawer 18px titles).

- Default-density `BackofficePageHeader` uses a tighter vertical stack:
  tighter gaps among the title row, visible description or scope, and the
  unstretched summary row, without extra top padding on the summary that
  reopens a sparse band. Fix this in the shared header so all default-density
  pages inherit it. Compact-density queue headers keep their 20px compact
  titles and are not tightened further in this batch.
- Title-row primary and secondary actions stay on the right (for example
  “添加模型供应商”, “检查运行时遥测”, and refresh).
- On Overview, the formal readiness line and the helper beneath it
  (“部分指标未返回…”) belong in a tighter stacked group. Do not change their
  meaning or visibility.
- Page-level padding overrides that re-loosen the shared default (for
  example forcing `py-3` onto header children) should be removed when the
  shared rhythm makes them redundant.


### 2.8 Overview Default Page-Header Horizontal Composition (operator-authorized 2026-11-27)

This batch sits on top of §2.7 and changes only the Overview default header’s
horizontal composition. After the vertical-rhythm tightening, the remaining
emptiness on a wide Overview header is a left clump (conclusion, readiness,
helper, and counts) with a large empty mid band before the title-row actions
on the far right. Do not roll back §2.7 vertical rhythm (`space-y-1`,
description `leading-5`, no extra summary top padding). Do not change the
shared default-density page header for other pages. Configuration and default
titles stay 20–22px (`--admin-font-title`). Do not change “清除筛选”, Support
Apply / Inspect / view-pill, or the retired `admin.commercial_freeze_hint`
contract. Do not sweep parked items (login `text-3xl`, the subscription-detail
billing refresh CTA, table-frame chrome, site-compliance directory tracking,
plan 0.68rem badges, audit mono IDs, or the shared workflow-metadata 20px /
plugin-drawer 18px titles).

- The Overview conclusion (“平台仍在承载流量…” / `admin-overview-conclusion`)
  stays on the left as a normal prose line.
- The formal readiness check (“正式就绪检查” plus the 运营就绪 badge and time)
  and the helper beneath it (“部分指标未返回…”) stay in the tighter
  `data-ui="admin-overview-readiness"` group (`space-y-0.5`) and move together
  to the right, on the same side as the title-row actions (refresh and
  “检查运行时遥测”).
- Packed counts (活跃站点 / 活跃订阅 / Provider 调用 / 运行任务) stay
  left-aligned and wrapping. Do not stretch them with `justify-between`,
  `flex-1`, or `xl:text-right`.
- The title stays 22px. Title-row primary and secondary actions stay on the
  right.


### 2.9 Leftover In-Card Section Titles (operator-authorized 2026-11-27)

This batch sits on top of §2.3 / §2.4 / §2.6 typography and in-card packing.
A few in-card and form section titles were still 18–20px after earlier
batches. Align those leftovers to `--admin-font-section` (16px / semibold)
and leftover kickers to `admin-section-kicker` / `admin-meta-label` (12px,
no wide tracking). Do not retarget the shared default or compact page
header. Do not roll back §2.7 vertical rhythm or §2.8 Overview composition.
Do not change “清除筛选”, Support Apply / Inspect / view-pill, or the retired
`admin.commercial_freeze_hint` contract. Do not sweep parked items (login
`text-3xl`, the subscription-detail billing refresh CTA, table-frame chrome,
site-compliance directory tracking, plan 0.68rem badges, audit mono IDs,
the shared workflow-metadata 20px / plugin-drawer 18px titles, or the media
empty-state “暂无衍生处理历史” 18px title).

- Subscription detail: “预算与用量” and “关联站点” use the 16px section
  title. Kickers “当前结论” and “关联证据” use the 12px kicker with no wide
  tracking. Leave “刷新本期账单统计” as the primary recovery CTA.
- Site-compliance form section titles, including “运营主体与联系方式”, use
  `admin-section-title` (16px / semibold). Do not change “设置目录”
  tracking.
- Customer commercial / default-landing titles “付费套餐已覆盖” and
  “套餐与 Agency 操作” use the same 16px section title already used on the
  Access tab.



### 2.10 Leftover Shared and Special Titles (operator-authorized 2026-11-27)

This batch sits on top of leftover in-card section titles (§2.9 in this
document; Chinese Spec §2.10). A small set of previously parked shared or
special titles is now aligned to `--admin-font-section` (16px / semibold),
and workflow kickers to `admin-section-kicker` / `admin-meta-label` (12px,
no wide tracking and no uppercase unless an already-accepted token says
otherwise). Do not retarget the shared default or compact page header.
Do not roll back prior vertical-rhythm, overview-composition, or in-card
title rules. Do not change “清除筛选”, Support Apply / Inspect / view-pill,
or the retired `admin.commercial_freeze_hint` contract. Do not sweep other
parked items (login `text-3xl`, the subscription-detail billing refresh
CTA, table-frame chrome, site-compliance “设置目录” tracking, plan 0.68rem
badges, audit mono IDs, vector KPI figure sizes, or `AdminContextDrawer`
20px title / inspector-drawer eyebrow tracking).

- Shared `CloudWorkflowMetadataPanel`: the title (for example “媒体衍生工件生成”)
  uses `admin-section-title` (16px / semibold). Kickers such as “工作流元数据”,
  “写入姿态”, “步骤”, and “停止条件” use the 12px kicker or meta-label token
  with no wide tracking. Call sites, including the opened media-observability
  disclosure, inherit the change.
- Plugin drawer title “提醒与更多记录” comes from shared `AdminInspectorDrawer`
  title chrome and uses the 16px section token. Do not restyle drawer body,
  filters, section structure, or the drawer eyebrow.
- Media empty-state title “暂无衍生处理历史” uses the 16px section title.
  If the source is shared `BackofficeEmptyState`, fix it there without
  changing empty-state meaning or visibility.

### 2.11 Compact Header Freshness Without Scope (operator-authorized 2026-11-28)

This batch sits on top of leftover shared and special titles (§2.10 in this
document; Chinese Spec §2.11). It tightens compact page headers when
`freshness` is set and `scope` is absent, and packs the plugin-observability
header cluster. The empty right is not a missing widget: “提醒与更多记录”
already belongs on the title-row right and must stay there. Do not invent a
right-column control to fill the blank. Do not restyle default-density
headers or the accepted overview composition (Chinese Spec §2.9 / §2.8 in
this document: conclusion left, readiness right). When both `scope` and
`freshness` exist, keep scope on the left and freshness on the right
(`BackofficePageContext` / `justify-between` remains correct for
usage-statistics and troubleshooting). Do not roll back prior typography,
vertical-rhythm, overview-composition, or in-card title rules. Do not
change “清除筛选”, Support Apply / Inspect / view-pill, or the retired
`admin.commercial_freeze_hint` contract. Do not sweep other parked items
(login `text-3xl`, the subscription-detail billing refresh CTA, table-frame
chrome, site-compliance “设置目录” tracking, plan 0.68rem badges, audit
mono IDs, or vector KPI figure sizes).

- Shared compact `BackofficePageHeader`: when there is `freshness` but no
  `scope`, do not render a solo full-width context row. If `summaryItems`
  or `summaryAside` exist, place freshness on the packed metrics/summary
  row, left-aligned with the counts, as compact meta. Do not `justify-between`
  it to the far right to fill space. If there are no summary items, place
  freshness as muted meta on or near the title row (next to the title or
  immediately under it in the same tight stack), still left, not a solo
  full-width band. This shared change covers compact pages that currently
  have freshness and no scope, including at least plugin-observability,
  coverage, media-observability, and vector-observability. Do not regress
  pages that have both scope and freshness.
- Plugin observability page-local packing: fold the plugin/site filters and
  the disclaimer (“未发现上报的错误，不代表所有功能均已验证正常” and the
  no-records / has-errors variants) into the header cluster so they are not
  two extra `space-y-3` stack siblings. Filters sit immediately under the
  metrics row; the disclaimer becomes tighter auxiliary/meta text under the
  filters. All left-packed, wrapping naturally, no `justify-between` stretch.
  Keep “应用” / Apply a visible `btn` text control (not icon-only, not
  sr-only, not hover-only). Keep “提醒与更多记录” on the title-row right.
  Do not change filter behavior, URL ownership, or drawer/refresh contracts.

### 2.12 Plugin Observability Filter Row and Copy Density (operator-authorized 2026-11-28)

This batch sits on top of compact-header freshness packing (§2.11 in this
document; Chinese Spec §2.12). It is page-local to plugin observability.
Do not restyle media, vector, or coverage pages, and do not retarget the
shared compact page header. Do not roll back prior typography, header
composition, or in-card title rules. Do not change “清除筛选”, Support
Apply / Inspect / view-pill, or the retired `admin.commercial_freeze_hint`
contract. Keep “提醒与更多记录” on the title-row right. Do not sweep other
parked items (login `text-3xl`, and the previously parked typography and
chrome items).

- Filter toolbar: one row, labels inline with controls and vertically
  centered (`插件 [select]  站点 [input]  应用`). Use `inline-flex
  items-center gap-2` (or equivalent) on each label. The row may still wrap
  on narrow widths, but labels must not stack above the controls. Keep
  “应用” / Apply a visible `btn btn-secondary btn-sm` text control (not
  icon-only, not sr-only, not hover-only). Keep reset/clear when filters are
  active. Do not change filter behavior, URL ownership, datalist, or
  Enter-to-apply.
- Zero-error copy once: when the header already shows “错误记录 0”, do not
  also use a long disclaimer and a long problems empty state that both say
  there are no errors. Keep one short empty-state line in the problems table
  (for example “暂无上报错误”). The unique caveat — absence of reported
  errors does not mean all features are verified — may remain once,
  preferably as the short header meta line, without also restating “there
  are no errors.” Keep the has-errors / no-records variants accurate. Do not
  remove useful “当前线索” cell content in the site overview.
- Tighten table chrome and recent reports: the problems subtitle “按站点、
  插件、记录类型和原因归并；仅显示返回的错误分组。” must not remain
  always-visible resultLabel chrome; shorten it substantially, move it to an
  info hint on the section title, or show it only when there are grouped
  results. Remove the site-overview subtitle “当前筛选范围内返回的站点”
  or replace it with a short count (for example “1 个站点”). The
  recent-reports resultLabel is a title-adjacent count only (for example
  “5 / 50” or “最近 5 条（共 N）”), without an extra “最近 50 条以内” /
  “Latest up to 50” cap clause. The two stacked notes (report-receipt timing
  / timezone, and the unlinked-run caveat) become a single compact meta line
  (or one line plus an info hint). After that section-level caveat exists,
  do not repeat “未关联运行” on every row. A row may keep time / event /
  plugin / site; do not hide linked-run actions when a run is linked.

### 2.13 Audit Filter Inline Labels and Media Empty-State Copy (operator-authorized 2026-11-28)

This batch is page-local to two authorized leftovers (Chinese Spec §2.14).
It sits on top of the plugin filter-row and copy-density rules (§2.12 in
this document; Chinese Spec §2.13). Do not retarget the shared page header,
do not lift accounts/subscriptions footer freshness, and do not restretch
vector unused right width or packed counts. Do not move title-row actions
into the header body. Do not roll back prior typography, header
composition, in-card title, or plugin observability rules. Do not change
“清除筛选” as a text link, Support Apply / Inspect / view-pill, or the
retired `admin.commercial_freeze_hint` contract. Keep audit “应用筛选” /
Apply filters a visible labeled control (not icon-only, not sr-only, not
hover-only). Do not sweep parked items (login `text-3xl`, subscription
detail period-billing refresh, audit mono IDs, media empty-state title
scale, and other previously parked typography and chrome). Do not restyle
audit “更多筛选” secondary fields or other audit table/pagination chrome.

- Audit primary filters: on compact 审计证据, the four primary fields
  (事件类型 / 结果 / 站点 ID / 客户 ID) keep labels inline with their
  controls and vertically centered. Use `inline-flex items-center gap-2`
  (or equivalent) on each of those labels. The row may still wrap on
  narrow widths, but these four labels must not stack above the controls.
  Keep “应用筛选” / Apply filters a visible labeled Apply control. Keep
  “清除筛选” / Clear filters a text link (`<a>` / `Link`, not a
  `<button>`). Do not change filter behavior, URL ownership, or the
  more-filters disclosure rules.
- Media empty-state copy once: the media observability header/filter
  cluster already states that image derivatives are read-only history and
  that new derivative and optimization jobs are paused. The empty-state
  title may stay “暂无衍生处理历史” / “No derivative processing history”.
  The empty-state body must not repeat “新衍生任务已暂停” or the English
  equivalent “New derivative jobs are paused”. A short pointer such as
  “媒体交付证据在上方单独显示。” may remain. Do not remove or relocate
  the header caveat into the empty state.

### 2.14 Plugin Observability Recent Reports: Readable Event Names and Compact Table (operator-authorized 2026-11-28)

This batch is page-local to plugin observability “近期上报” / Recent reports
(Chinese Spec §2.15). To keep labels from drifting, use one shared helper
for human-readable event names on this list and in `PluginHistory`. Do not
retarget the shared page header, packed counts, or title-row actions. Keep
the category filter, expand/collapse, receipt-time meta, and “上报时间说明”
disclosure. Do not roll back prior typography, header, in-card title,
plugin filter-row/copy, or audit-filter rules. Do not change “清除筛选” as
a text link, Support Apply / Inspect / view-pill, audit “应用筛选”, or the
retired `admin.commercial_freeze_hint` contract. Do not sweep parked items.
Do not add more always-visible copy.

- Readable event names first: the primary event text is the human-readable
  label, not the raw event kind (for example `abilities.callback.completed`
  → “能力回调完成” / Ability callback completed, and
  `addon.monitoring.state_projected` → “插件状态同步” / Plugin state
  sync). Show the raw event kind as secondary mono/meta under the name, not
  as the title. Unknown kinds must not use the dotted English key as the
  primary title; use a short fallback such as “其他运行记录” / Other
  runtime record, and keep the raw code secondary. Known kinds must cover
  the common catalog events already named in `PluginHistory` and
  `docs/plugin-observability-event-catalog.md`.
- Compact table, not a mid-dot packed line: replace `成功 · event · plugin
  · site` plus a second-line timestamp with a compact table matching 站点
  概况. Columns include 结果 / 事件 / 插件 / 站点 / 收到上报. Linked-run
  status and “查看此运行” / Inspect this run stay a row action (or a
  compact last column), not jammed into the title line. Keep “展开本次返回
  的全部记录”, the category filter in the frame header, the existing timing
  meta, and the “上报时间说明” disclosure. Do not repeat “未关联运行” on
  every row.

### 2.15 Observability Readable Operation and Error Names, and the Media Failure Compact Table (operator-authorized 2026-11-28)

This section covers the same class of leftover as the plugin recent-reports
batch: raw technical identifiers used as the primary visible title, and
packed mid-dot failure rows. It does not retarget the shared page header,
packed counts, or title-row actions. It does not treat site IDs shown via
`BackofficeIdentifier` as this batch. Do not roll back prior typography,
header, in-card title, plugin filter-row/copy, audit-filter, or recent-
reports rules. Do not change “清除筛选” as a text link, Support Apply /
Inspect / view-pill, audit “应用筛选”, or the retired
`admin.commercial_freeze_hint` contract. Do not sweep parked items. Do not
add more always-visible copy.

- Media delivery operations: the primary 操作 text is a short
  Chinese/English label, not the raw operation code (for example
  `image.edit.v1` → “图片编辑” / Image edit, and `image.generate.v1` →
  “图片生成” / Image generation). Show the raw operation code as secondary
  mono/meta under the name. Unknown operations must not use the dotted
  English key as the primary title; use a short fallback such as
  “其他媒体操作” / Other media operation, and keep the raw code secondary.
  The delivery table structure may stay.
- Media recent failures: do not use `errorCode` as the semibold title or
  pack `site · size · time` on one mid-dot line. Use a compact table whose
  columns include 错误 / 格式 / 站点 / 大小 / 时间 / 操作 (the Result
  column may be omitted when every row is a failure). The primary error
  text is the human-readable label; the raw error code is secondary
  mono/meta. The inspector title and the advanced “错误代码” ranking follow
  the same rule and must not use mono `font-semibold` codes as titles.
  Error labels must align with `app/domain/media_derivatives/errors.py`
  and include Chinese UI wording; do not invent meanings that contradict
  that catalog. Unknown errors use “其他媒体错误” / Other media error, with
  the raw code kept secondary.
- Vector error queue: the queue and inspector titles must not pack
  “Index · raw error code” or use a dotted key as the primary title.
  Show the readable name first and the raw code secondary. Keep kind,
  count, and last seen as structured meta or compact columns, not jammed
  into the title. A missing code still uses “未提供错误码” / No error code
  provided. Unknown errors use “其他向量错误” / Other vector error.
- Plugin problems error titles: the problems table and inspector title
  must not use a raw or dotted `errorCode` as the primary title when the
  code is unknown. Add human labels for common catalog codes used on this
  surface, including `abilities.callback_timeout`. Unknown codes use a
  short fallback such as “其他运行错误” / Other runtime error, with the raw
  code kept secondary. The problems table already has columns; this is a
  label and fallback fix. Prefer a shared helper rather than a drifting
  third map.

### 2.16 Troubleshooting Period-Assessment Band and Inspector Layout (operator-authorized 2026-11-28)

This section covers two visual leftovers on the runtime diagnostics
(troubleshooting) page: a mid-gap period-assessment band, and a cramped
left issue queue with a single-column inspector overview that leaves the
right side empty on a wide frame. It does not retarget the shared page
header, packed counts, or title-row actions. Do not roll back prior
typography, header, in-card title, filter-row/copy, or observability
label rules. Do not change “清除筛选” as a text link, Support Apply /
Inspect / view-pill, audit “应用筛选”, or the retired
`admin.commercial_freeze_hint` contract. Do not sweep parked items. Do not
add more always-visible copy.

- Period-assessment band: `data-ui="runtime-period-assessment"` must not
  use `min-[1280px]:grid-cols-[minmax(0,1fr)_minmax(24rem,0.85fr)]` or an
  equivalent `1fr / 0.85fr` or `justify-between` split that leaves a mid
  gap. Keep the conclusion and “从现在开始复核”
  (`admin.troubleshooting.start_review`) on the left; place the packed
  run-count and completeness metrics immediately adjacent. Do not
  restretch packed metrics to fill the row. On a wide frame the metrics
  share the conclusion’s starting row; they may wrap below on a narrow
  frame.
- History caveat as a hint: `admin.troubleshooting.history_not_recovery`
  must not remain a solo always-visible full-width line. Move it into a
  hint beside the conclusion; do not delete the meaning. When a review
  window is active, the review-start status copy may stay visible.
  “从现在开始复核” stays a visible text action, not icon-only.
- Compact issue rows: in the left queue (about `20rem` wide), put the
  title, count, and severity on one line, and keep capabilities as meta
  on the next line. Vertical padding may be tightened. Do not stack
  title, count, and capabilities as tall cards. Keep
  `data-ui="runtime-diagnostic-issue"` and the existing count and
  capability copy used by diagnostic contracts.
- Two-column inspector overview: on a wide frame (about 1280px and up),
  `data-ui="runtime-diagnostic-overview-grid"` places “按功能拆分”
  (`data-ui="runtime-issue-evidence"`) to the right of
  `AdminActionGuidance`, instead of stacking both in one column and
  leaving a large empty right side. Do not stretch the breakdown table
  or the guidance prose just to fill space. Keep the existing
  `max-w-[100ch]` restraint on the impact copy. A narrow frame may keep
  the stacked overview.

### 2.17 Troubleshooting Inspector Guidance Copy Density (operator-authorized 2026-11-30)

This section tightens the left inspector guidance block
(`AdminActionGuidance`) on the runtime diagnostics page. It does not
retarget the shared page header, packed counts, title-row actions, the
period-assessment band, compact issue rows, or the two-column overview
from the previous troubleshooting batch. Do not roll back prior typography,
header, or observability-label rules. Do not change “清除筛选” as a text
link, Support Apply / Inspect / view-pill, audit “应用筛选”, or the retired
`admin.commercial_freeze_hint` contract. Do not sweep parked items. Do not
start a remaining-pages layout re-walk. Do not add more always-visible
copy. Do not stretch the guidance block, breakdown table, or prose just to
fill empty space on the right.

- Keep the one-line next-step instruction visible (for example “通过运行记录详情中的请求编号和发生时间检查服务日志，先定位原因。” / “Use the request ID and timestamp in the record detail to inspect service logs and establish the cause.”). Wording may be tightened slightly, but it must remain one clear visible next-step line.
- Keep the action buttons as visible labeled text, not icon-only and not hidden, including “查看失败记录” / Inspect failure records (primary), “查看供应商连接” / View supplier connections, “查看运行配置” / View runtime configuration, and “下载排查资料” / Download investigation details, when those actions apply.
- Recovery how-to (`admin.troubleshooting.verify_outcome` / `verify_evidence`, “处理后点「从现在开始复核」…”) must not remain a solo always-visible paragraph in the guidance block. Move it into a hint beside the existing “从现在开始复核” control (or a brief hint in this block). Do not delete the meaning. “从现在开始复核” stays a visible text action in the period-assessment band.
- Recovery and WordPress caveats (`verify_outcome_limits` / `verify_evidence_limits` and `verify_wordpress`) must not remain two or three stacked always-visible body paragraphs. Fold them into a title-adjacent hint or one short combined line; do not delete the meaning. Evidence-gap issues may omit the WordPress sentence, as they do today.
- The sample-scope line (“仅针对最近返回的失败样本；其他失败请逐条核查。”) may stay once and must not be repeated. Keep the queue width at about `20rem` unless a direct spacing consequence requires a small tweak.

### 2.18 Observability History and Sample-Limit Copy Density (operator-authorized 2026-11-30)

This section tightens always-visible history, scope, and sample-limit copy on
vector observability, media observability, and Agent feedback quality: those
caveats become title-adjacent hints instead of stacked body paragraphs. It
does not retarget the shared page header, restretch metric tiles, charts, or
delivery tables, or reopen runtime diagnostics except to avoid regressions.
Do not roll back prior typography, header, packed-band, or observability-label
rules. Do not change “清除筛选” as a text link, Support Apply / Inspect /
view-pill, audit “应用筛选”, or the retired `admin.commercial_freeze_hint`
contract. Do not sweep parked items, including login `text-3xl` and the parked
Agent-feedback MetricStrip typography (10.88px / 0.18em). Do not add more
always-visible copy. Do not stretch tiles, charts, tables, or prose just to
fill leftover width.

- The vector history/recovery caveat (“这是所选时段的历史汇总，未核实当前恢复状态。已索引量为最新留存快照，非时段新增。” / “Historical evidence for the selected period; current recovery is unverified. Indexed counts are latest retained snapshots, not period additions.”) must not remain a solo always-visible body line. Move it into a hint beside “所选时段信号” / Selected-period signal or “已索引” / Indexed. Do not delete the meaning.
- In non-healthy vector states, `AdminActionGuidance` (`vector-handling-guidance`) keeps one clear next-step line and the visible labeled action “查看运行诊断” / View runtime diagnostics (and “核对向量配置” / Check vector configuration when shown). Fold meaning and recovery limits such as “刷新只重读记录” / “refresh only reloads records” and “不能说明当前仍不可用” / “does not establish … current availability” into a title-adjacent hint or one short line — not stacked always-visible paragraphs, and not duplicated under the inspector (`vector-failure-guidance`). The inspector may keep one error-specific next-step line and the configuration action when it applies.
- The media-delivery scope and WordPress-adoption paragraph (“按交付开始时间统计所选时段…不证明 WordPress 保存或采纳。” / “Selected-period deliveries by start time… prove transfer, not WordPress saving or adoption.”) must not remain a long always-visible paragraph under “媒体交付” / Media delivery. Fold it into a title-adjacent hint (or one short line). Keep the pause/scope line (“图片衍生处理为只读历史；新衍生及优化任务已暂停。普通图片生成、ALT 和媒体交付保留。” / “Image derivatives are read-only history; new derivative and optimization jobs are paused…”) once. Keep the delivery table `w-auto`; do not stretch it into the empty right gap.
- Agent feedback must not restating the header MetricStrip counts in an always-visible `feedback-quality-basis` line (including empty-state 0/0). Move the sample-limit and WordPress-boundary meaning (“这些比例仅描述样本，不代表保存采纳率或质量通过” / “These describe the sample, not saved adoption or a quality pass”; “最终写入仍由 WordPress 本地负责” / “final writes remain local to WordPress”; “未上报问题标签不代表质量通过” / “absence of labels does not establish quality”) into a title-adjacent hint. Keep issue-queue rows and labels inspectable when data exists. Do not restretch or restyle the parked MetricStrip typography.

### 2.19 Site Detail and Account Overview Packed Stat Clusters (operator-authorized 2026-11-30)

This section packs the site-detail and account-overview stat rows so they no
longer stretch a mid-gap across the card. It does not restretch other blocks
to fill leftover width. Section 2.18 applies at the same time. Do not roll
back prior batches. The same MUST NOT rules continue to apply.

- On site detail, the “订阅情况 / 覆盖状态 / 费用” / “Subscription / Coverage / Spend” items must not use `md:grid-cols-3`, `justify-between`, or a `1fr` split that leaves a mid gap. Pack them as an adjacent `flex-wrap` cluster that can wrap naturally. Keep “打开覆盖” / Open coverage and the cooldown actions (“恢复默认期限”, “立即允许”, “保存解锁时间”, and their English equivalents) visible.
- On the account overview, fold the paragraph that repeats the coverage title and the “go look at other tabs” line into a title-adjacent hint; do not delete the meaning. Pack the three stats (客户访问状态 / 套餐 / 覆盖状态, or Customer access status / Package / Coverage) as a compact adjacent `flex-wrap` cluster, not a stretched mid-gap row.

### 2.20 Login Title and Plan Badge Type Scale (operator-authorized 2026-11-30)

This section brings two previously parked typography leftovers onto the
existing admin type scale. It does not roll back prior typography, header,
copy-density, or packed-cluster rules. Do not change “清除筛选” as a text
link, Support Apply / Inspect / view-pill, audit “应用筛选”, or the retired
`admin.commercial_freeze_hint` contract. Do not sweep the remaining parked
items: the subscription-detail “刷新本期账单统计” primary CTA, table-frame
chrome, site-compliance “设置目录”, audit mono IDs, the parked Agent-feedback
MetricStrip typography, inspector-drawer eyebrow and drawer title weight,
vector 18px KPI figures, accounts/subscriptions freshness under the table,
or raw site IDs. Do not stretch other blocks just to fill leftover width.

- The login title (`h1#admin-login-title` on `frontend/src/app/admin/login/page.tsx`) must not keep `text-3xl` (~30px) or a marketing-weight look. Use the same token as configuration / default admin page titles: `--admin-font-title` (1.375rem / 22px) at semibold (`font-semibold` or `--admin-font-title-weight`). `tracking-tight` may stay if default page titles already use it. Leave the subtitle, body, and button unchanged unless a leftover class on the title itself is part of the same alignment.
- On the plans catalog, status pills such as “已就绪” must not keep `text-[0.68rem]`. Size them at 12px to match other admin badges, preferring `--admin-font-meta` and `--admin-font-meta-leading` (0.75rem / 1.25rem, i.e. 12px / leading-5). The “站点上限 / 并发上限 / 批处理上限” / “Sites / Concurrency / Batch” limits row must also move to 12px and must not keep `text-[0.68rem]`. `MetricInline` labels must drop `text-[0.65rem] uppercase tracking-[0.18em]` and use 12px / leading-5, with no wide tracking and no forced uppercase. `MetricInline` values stay `text-sm font-semibold`.

### 2.21 Troubleshooting Inspector Header and Sample-Scope Hints (operator-authorized 2026-11-30)

This section tightens only the runtime-diagnostics inspector issue header and the title-adjacent hint on the guidance block: one title plus one description. Title-row status labels such as “恢复待验证” / “Recovery unverified”, and sample-scope caveats, belong in the title-adjacent hint, not as visible stacked copy. It does not roll back §2.16–§2.20 (especially the packed period-assessment band, compact issue rows, two-column overview, recovery how-to/limits hints, and visible actions). “从现在开始复核” stays a visible text action in the period-assessment band and must not be removed because it is distinct from the title-row status. Do not change “清除筛选” as a text link, Support Apply / Inspect / view-pill, audit “应用筛选”, or the retired `admin.commercial_freeze_hint` contract. Do not retouch the login or plans typography in §2.20. Do not stretch other blocks just to fill leftover width. Do not add new always-visible explanatory paragraphs.

- The inspector issue header (`data-ui="runtime-inspector-header"` plus the following description) must show one issue title and one visible description (for example `data-ui="runtime-issue-impact"`). Remaining status and caveat meaning lives in the title-adjacent hint (`AdminHelpTip`). Do not leave a status chip or status label on the title row.
- `admin.troubleshooting.recovery_pending` (“恢复待验证” / “Recovery unverified”) must not remain visible text on the inspector issue title row. If the unverified-recovery meaning is still needed, place it in that title’s existing hint (for example `admin.troubleshooting.failure_recovery_unverified`), not as body copy and not as a second title-row label. This rule removes only that superfluous title-row status; it does not delete the distinct “从现在开始复核” action in the period-assessment band.
- `admin.troubleshooting.sample_action_scope` (“仅针对最近返回的失败样本；其他失败请逐条核查。” / “Advice covers the latest returned failure sample only; inspect other failures individually.”) must not remain an always-visible body or subtitle paragraph in the guidance block (including `AdminActionGuidance`’s `limitation` slot). Move it into the “最新失败” / “Latest failure” title-adjacent hint. Do not delete the meaning.
- Keep exactly one visible next-step description under the guidance title, and keep the visible labeled actions (“查看失败记录” primary, “查看供应商连接”, “查看运行配置”, “下载排查资料”). Do not hide them or make them icon-only.

The same “one title plus one description; remaining caveats belong in the title-adjacent hint” rule is the page-wide admin header standard from §2.22; this section still only constrains the runtime-diagnostics inspector MUSTs already listed above.

### 2.22 Admin Header Hint Copy Density (operator-authorized 2026-11-30)

This section generalizes the accepted inspector rule in §2.21 into a page-wide standard for admin page and section headers: one title plus one description. Title-row status labels, and caveat / sample-scope / unverified-recovery / WordPress-boundary copy, belong in the title-adjacent hint (`AdminHelpTip`, compact `descriptionDisplay="hint"`, or `titleHint`), not as stacked always-visible body copy under the title. Keep genuine next-step sentences and labeled action buttons visible. A title row has exactly one title-adjacent ⓘ: if both `titleHint` and a hint-mode description are present (unset `descriptionDisplay` is treated as hint), combine them into that single hint rather than rendering two adjacent icons. It does not roll back §2.16–§2.21. Do not change “清除筛选” as a text link, Support Apply / Inspect / view-pill, or audit “应用筛选”. Do not re-hang or delete the retired `admin.commercial_freeze_hint` contract. Do not retouch the login or plans typography in §2.20. Do not stretch tiles, charts, or tables just to fill leftover space. Subscription-queue row reasons such as “这不代表欠费或服务已受阻” stay on the row. The account Access playbook and the single “访问操作只作用于…也不会写入 WordPress。” line stay visible.

- The header `scope` slot is only for a dynamic window, site, or object range. Do not use it for a static WordPress / read-only boundary or a count-qualifier caveat.
- Subscription detail (`frontend/src/app/admin/subscriptions/[subscriptionId]/page.tsx`): keep one next-step sentence (for example “请刷新本期用量统计” / “Refresh usage statistics”) and the visible “刷新本期账单统计” button. Fold `period_boundary`, the Free / removed-site sentences, and “does not mean payment failure or blocked Cloud access” into the conclusion title’s hint.
- Account detail commercial coverage (`#coverage-actions`): match the overview treatment — title plus packed stats; move `nextStepDescription` into the title-adjacent hint (for example `data-ui="account-commercial-posture-hint"`). Keep package actions and the payment table visible.
- Usage observability (`/admin/usage-statistics`, operator-approved 2026-12-13): show the selected period once in the period control; prioritize failures in the compact summary and default table order. Keep current unknown/empty states, scope, freshness and the 5,000-row cap visible when relevant. “统计参考” below the table is the single opt-in entry for the stable source note (`data-ui="usage-source-note"`), detailed metrics and definitions, including the plugin technical-validation link. As of the 2026-12-14 usage-only follow-up, do not render Web comparison charts or a second trend table: the existing read-only CLI returns the runtime comparison data for local AI. The active technical-validation scope and “返回运行记录” action remain directly visible.
- Plugin observability (`/admin/plugin-observability`, 2026-12-13 refinement to §§2.11–2.14): keep one conditional status line and the existing scope filters; show failure groups and sites with actual signals first. No samples, observed zero errors, stale reads and incomplete grouping remain distinguishable. Use one scope-preserving link to the Plugin records tab for all retained reports, explicitly including technical validation on arrival. The unique linked-run receipt sample, unaffected sites, trend and watch workflows remain available on demand; the source semantics and active alert count must not be hidden.
- Media observability: fold `data-ui="media-history-scope"` into the page-title hint. When a format filter is on, join “ordinary image delivery is outside this format scope” to the existing `data-ui="media-delivery-limits"` hint. Keep delivery figures and actions visible.
- Audit evidence and model suppliers: move `admin.audit_workspace.boundary` and `admin.hierarchy.supplier_scope` out of the always-visible `scope` slot and into the title-adjacent hint. `supplier_scope` must join the existing page-description hint so the title has exactly one ⓘ. Keep one page description. Do not change audit “应用筛选” / “清除筛选”, or “添加模型供应商” / “配置”.
- Unit economics: fold `admin.economics.snapshot_note` into the existing `admin.economics.scope` hint so the title has exactly one ⓘ. Leave the accounting-notes disclosure and the local-bills “仅本地估算” tip unchanged.
- Service settings current budget occupancy (`data-ui="provider-budget-runtime-state"`): fold the “not the supplier bill” caveat and the empty-state “does not establish that the supplier charged nothing” line into the subsection title hint. Keep the occupancy table or a short empty “暂无本期计数”, and keep “保存估算预算” visible. Leave the upper policy sentences as the one description for those settings blocks. Leave the Alipay return-URL field help unchanged.
- Support and subscription-list inspectors: fold `admin.support_requests_inspector_boundary` and `admin.subscriptions.inspector_boundary` into the drawer title hint. Keep Inspect, “打开会话”, “编辑处理”, and Support Apply / view-pills visible. A catalog-validation banner is a real load error and stays visible.
- Site vector service (`frontend/src/app/admin/vector-settings/page.tsx`, `data-ui="vector-configuration-next-step"`): keep the visible next-step sentence (for example “生产连接与索引验证: 请先完成连接配置和检测.”). Fold `admin.vector_settings.retrieval_pending` into that cluster’s or the page-title hint. Keep “查看向量诊断” and “保存配置” visible. Leave the lower section’s `production_validation_desc` as the one description for that block.
- Usage observability plugin events (`frontend/src/features/admin/observability/PluginHistory.tsx`): fold the sample-scope line (“每页 20 项；未上报或已清理的数据不在范围内.” / “20 per page; unreported or purged data is excluded.”) into the “插件事件” or page-title hint. Keep page position and snapshot time visible. Leave the 统计口径与测试记录 disclosure unchanged.

### 2.23 Quiet Table Rules and Hidden Technical IDs (operator-authorized 2026-11-30)

This section constrains divider chrome on shared admin data tables and same-class directories, and raw technical IDs shown by default under a human title. It does not roll back §2.22 or earlier accepted rules. Do not change “清除筛选” as a text link, Support Apply / Inspect / view-pill, or audit “应用筛选”. Do not re-hang or delete `admin.commercial_freeze_hint`. Do not reopen parked typography (login title, plans badges, 「设置目录」 uppercase tracking, and the other parked items) unless this section directly requires it.

- Shared table frames (`AdminDataTableFrame` and a filter toolbar / footer that share the same card) keep the outer frame and the hairlines between rows. Remove the extra rules under the filter toolbar and at the footer. Do not remove row separation. Do not change filter, sort, or search behavior, or the “添加客户”, row “详情”, “清除筛选”, or “应用筛选” contracts.
- Raw technical IDs shown as default secondary text under a human title (for example `acct_…` under a customer name, `pay_…` under an order title, and same-class `BackofficeIdentifier` site / account / payment-style ids) must not stay always visible. Operators who need to verify or copy them use a title-adjacent ⓘ and/or a copy control. On the account detail header, fold the account id out of the subtitle into the existing title-adjacent hint and leave the human description (email) visible. In the expanded “订单凭据与退款期限” / “Order references and deadline” block, keep the same `pay_` id once and label it “订单号” / “Order ID”. Keep the human name (and remark if present); do not force the raw id back onto the row as a disambiguator for “未命名客户”. Leave visible any audit / log id that is the actual subject of the row, if hiding it would make the row unidentifiable.


### 2.24 Column Fields and Header Dropdown Filters (operator-authorized 2026-11-30)

This section constrains useful fields hidden only in a row disclosure, and toolbar status (or equivalent) pill rows that duplicate an existing column header. It does not roll back §2.23 or earlier accepted rules. Do not change “清除筛选” as a text link, Support Apply / Inspect / view-pill, or audit “应用筛选”. Do not treat Support view pills as a same-class target. Do not re-hang or delete `admin.commercial_freeze_hint`. Do not reopen parked typography unless this section directly requires it.

- On the account commercial “支付订单与退款” / “Payment orders and refunds” table, if the “订单凭据与退款期限” / “Order references and deadline” disclosure exists only to show the order id and the refund deadline, move both into table columns and remove that disclosure. The order-id column must have a human header “订单号” / “Order ID”. Long identifiers in that column may be truncated, but must remain copyable, and should expose the full value on hover or open. Do not put an unlabeled raw `pay_` back under the plan title. Keep the existing columns (order, amount, payment status, refund) and the card refresh control. If a row has no refund deadline, leave the cell empty or use a clear placeholder; do not revive the disclosure. A payment-channel reference that differs from the order id may stay as a labeled secondary line in the order-id column. Leave refund-evidence disclosures that hold multiple raw identifiers (refund id, channel numbers, reason) unchanged.
- On the customer directory, merge the toolbar account-status pills (all / active / inactive / suspended) into a dropdown on the “账户状态” / “Account status” column header. Keep search and sort in the toolbar. Filtering semantics, URL/query ownership, and the default “全部” / “All” behavior stay intact; the header must show the current selection. Apply the same pattern to other admin lists where a toolbar status (or equivalent) pill row is aimed at an existing column header. Do not convert Support view pills into a column-header dropdown.

### 2.25 Truncated ID Columns and Header Funnel Filters (operator-authorized 2026-12-01)

This section constrains technical IDs that exist only in a row-adjacent ⓘ, and the chrome of the column-header filters introduced in §2.24. It does not roll back §2.24 or earlier accepted rules. Do not change “清除筛选” as a text link, Support Apply / Inspect / view-pill, or audit “应用筛选”. Do not treat Support view pills as a same-class target. Do not re-hang or delete `admin.commercial_freeze_hint`. Do not put an unlabeled raw id back under a human title. Do not change IDs that are the subject of an audit or log row, or the title-adjacent ⓘ on account detail headers, unless that ⓘ is clearly the same list-row leftover. Do not reopen parked typography unless this section directly requires it.

- On the customer directory, replace the row-adjacent ⓘ that reveals `acct_…` (with a copy control) with a dedicated column whose header uses the existing human label (such as “账号 ID” / “Account ID”). The column shows a fixed visible length (16 characters plus an ellipsis) by default and provides a copy button. If the full id is shorter than or equal to that cap, show it in full with no ellipsis. The full id must be available via copy, and should also be available on hover (`title`) or a compact reveal. Do not put the unlabeled full raw id back under the customer name. Keep the human name, remark, and row “详情”. Apply the same pattern to same-class lists that currently hide a technical id in a row ⓘ (subscription-queue account ids, support-list ticket ids, and any other batch-22 `reveal="hint"` row identifiers of the same class): add a labeled truncated column in a table, or a labeled fixed-length truncated id with copy in a non-table queue row. The payment-order “订单号” / “Order ID” column already has a labeled truncated value with copy from §2.24; keep that contract and align truncation/copy styling with this column if needed, but do not add a second order-id column.
- Replace the native `<select>` on the customer-directory “账户状态” / “Account status” column header with a funnel/filter icon. A click opens a compact popover of the current options (single-select 全部 / 活跃 / 未激活 / 已暂停 may use radios or exclusive checkboxes) with footer actions “重置” / “Reset” and primary “确定” / “OK”. An active filter must be visible on the icon (filled or highlighted). Filtering semantics, URL/query ownership, and the default “全部” / “All” behavior stay intact. Search and sort stay in the toolbar; “清除筛选” remains a text link when filters are on. Apply the same funnel chrome to same-class column-header dropdowns already introduced in §2.24, especially AI credit-pack “客户可见” / “Customer visible”. Do not convert Support view pills into a header funnel, and do not change Support Apply / Inspect or audit “应用筛选”.

### 2.26 Compose Service-Notice Dialog Layout (operator-authorized 2026-12-01)

This section constrains only the “编写服务通知” / “Compose service notice” dialog: its title, selected-recipient display, and footer actions. It does not roll back §2.25 or earlier accepted rules. Do not change “清除筛选” as a text link, Support Apply / Inspect / view-pill, or audit “应用筛选”. Do not treat Support view pills as a same-class target. Do not re-hang or delete `admin.commercial_freeze_hint`. Do not reopen parked typography unless this section directly requires it. Do not extend this cleanup to other dialogs unless the operator authorizes that work.

- Remove the duplicate inner heading that repeats the dialog title. Keep one modal title and the single description that notices go to the Portal inbox only and are not emailed.
- Do not prefill or show a full raw `acct_…` id in the customer search field. Selected recipients show email or name as the primary label; the account id uses the shared column helper (fixed visible length of 16 characters plus an ellipsis; ids at or under the cap show in full with no ellipsis) and must not wrap mid-id. Put “移除” / “Remove” on the same row as a compact text action, not a circular button that breaks the chip. Do not keep a separate “客户账户编号” / customer-identifier disclosure that repeats the same selected accounts. The full id must remain available via a row ℹ, hover `title`, and/or the existing copy control.
- The left column is “发给谁” / “Who to notify” (scope, search, selected list); the right column is “写什么” / “What to write” (title, body, destination). Align field spacing and vertical rhythm. Footer actions “预览收件人” / “Preview recipients” and “取消” / “Cancel”, plus any already-existing primary submit such as “发送通知” / “Send notice”, sit in one action row. Do not invent a send button that was not already in the flow.


### 2.27 Leftover Overlay Titles, Unlabeled IDs, and Mid-Token Wrap (operator-authorized 2026-12-01)

This section constrains only the three leftover surfaces the operator authorized after the batch-25 audit: the account-detail “更换客户套餐” / “Change customer package” drawer, the AI credit-pack edit dialog title row, and the plugin-observability issue inspector’s retained-record summary plus “来源 / 站点” / “Source / site” cells (including the error code on that same card). It does not roll back §2.26 or earlier accepted rules. Do not change “清除筛选” as a text link, Support Apply / Inspect / view-pill, or audit “应用筛选”. Do not treat Support view pills as a same-class target. Do not re-hang or delete `admin.commercial_freeze_hint`. Do not reopen parked typography unless this section directly requires it. Do not extend this cleanup to surfaces the audit listed as borderline or otherwise left unauthorized.

- In the change-package drawer, keep the drawer title, description, and “运营管理” / “Operator managed” badge. Do not repeat that same title, description, or badge in the drawer body. Keep the package comparison table; its table title stays visually hidden (`sr-only`).
- In the credit-pack edit dialog, do not place an unlabeled raw `pack_…` id beside the human title. If the id remains in the title chrome, use the shared column helper (fixed visible length of 16 characters plus an ellipsis; ids at or under the cap show in full with no ellipsis) with a label and copy / hover. Do not leave an unlabeled raw id in the title row.
- In the plugin issue inspector, keep diagnostic identifiers visible in the retained-record summary and the “来源 / 站点” / “Source / site” cells (and the error code on that same card), but do not wrap mid-identifier. Wrap at separators, or use the shared column helper with copy / `nowrap`. Do not hide those diagnostic identifiers.



### 2.28 Site-Detail Header Identifier (operator-authorized 2026-12-01)

This section constrains only the one leftover surface the operator authorized after the batch-26 audit: the unlabeled site id in the site-detail page header fact row, beside the human site name. It does not roll back §2.27 or earlier accepted rules. Do not change “清除筛选” as a text link, Support Apply / Inspect / view-pill, or audit “应用筛选”. Do not treat Support view pills as a same-class target. Do not re-hang or delete `admin.commercial_freeze_hint`. Do not reopen parked typography unless this section directly requires it. Do not change customer “站点” / “Sites” cards that already use a truncated `site_id` as the row’s subject link title. Do not extend this cleanup to surfaces the audit listed as borderline or otherwise left unauthorized.

- When the page title is already the human site name, do not place an unlabeled raw `site_…` id in the header fact row. If the id remains in that chrome, use a label (such as “Site ID” / “站点编号”) with the shared column helper (fixed visible length of 16 characters plus an ellipsis; ids at or under the cap show in full with no ellipsis) and copy / hover. Do not leave an unlabeled raw id beside the title.



### 2.29 Compose-Notice Title Hint and Selected IDs (operator-authorized 2026-12-01)

This section constrains only the compose-service-notice follow-up the operator authorized after batch 27. It tightens §2.26 on this same dialog’s helper-copy density and selected-id presentation. It does not roll back §2.28 or earlier accepted rules. Do not change the already-accepted footer action row or the left/right “Who to notify” / “What to write” columns. Do not invent a send button that was not already in the flow. Do not change “清除筛选” as a text link, Support Apply / Inspect / view-pill, or audit “应用筛选”. Do not treat Support view pills as a same-class target. Do not re-hang or delete `admin.commercial_freeze_hint`. Do not reopen parked typography unless this section directly requires it. Do not extend this cleanup to other dialogs or unauthorized surfaces.

- Keep one dialog title and one visible description (the Portal-inbox / no-email boundary). Fold the recipient-scope caveats (the unique-active-owner rule for selected customers, and the fixed preview-list rule for all active accounts) and the search guidance (search by name, email, or account ID) into a single ℹ beside the title. Do not leave that copy as helper text under “发送范围” / “Recipients” or the search field, and do not leave an empty hint mark after the field label. Do not place two adjacent ℹ icons. Keep the visible field labels and controls.
- In a selected recipient row, show the email by default; if there is no email, show the human name; only when both are missing, fall back to a labeled truncated id (fixed visible length of 16 characters plus an ellipsis; ids at or under the cap show in full) so the row is not blank. Fold the account id into that row’s ℹ, with copy of the full id inside the hint. Search results must not lay the id out in the visible row by default. Do not prefill the search field with a raw `acct_…` id, but searching by account id must still find the account.

### 2.30 Runtime-Profile Header Counts and Media Summary (operator-authorized 2026-12-01)

This section constrains only the Runtime Profiles header cleanup the operator authorized after batch 28: hide zero-count status chips, and restack the right-hand site media-recognition summary. It does not roll back §2.29 or earlier accepted rules. Do not move the title-row “模型供应商” / “技术信息” actions. Do not give this cluster a solo full-width row, and do not misuse scope for freshness or a static caveat. Do not change “清除筛选” as a text link, Support Apply / Inspect / view-pill, or audit “应用筛选”. Do not treat Support view pills as a same-class target. Do not re-hang or delete `admin.commercial_freeze_hint`. Do not reopen parked typography unless this section directly requires it. Do not extend this cleanup to other header counts or unauthorized surfaces. Do not change the meaning of the counts or the pages they link to, if they are links. Do not hide the same status labels in table rows.

- Show header counts “已配置” / “Configured”, “未配置” / “Unconfigured”, “暂停” / “Paused”, and “配置异常” / “Configuration error” only when the count is greater than 0; hide each chip when its count is 0. If every count is 0, do not leave an empty chip row; the title, description, and the right-hand media-recognition cluster may remain. Do not hide non-zero counts. Do not change the meaning of the counts or their destinations, if they are links.
- Restack the right-hand “站内媒体识别” / “Site media recognition” cluster so it is no longer one jammed horizontal band competing with the left counts. Keep status (name + enabled/disabled) as its own group. Combine the schedule (for example 01:00-06:00 · Asia/Shanghai) and quota (for example 100 张/日) into one lighter 12px meta line. Keep “配置” / “Configure” as a visible text action on the right of that cluster; do not turn it into an icon-only button. Keep compact header packing: do not use justify-between in a way that leaves a large empty middle or strands the action at the far edge. If this cluster lives in a compact page-header children/aside area, follow the already-accepted compact-header rules: do not give freshness or this cluster a solo full-width row; do not misuse scope for a static caveat. Use 14px body type for the status group and 12px meta for the schedule/quota line. Do not change the page title size.

### 2.31 Header Zero-Count Exception Chips (operator-authorized 2026-12-01)

This section constrains only the four page-header exception/status chips the operator authorized after batch 29: Subscription operations “严重风险” / “Critical” and “警告” / “Warning”; Plans and Model suppliers “需要关注” / “Needs attention”; and Support “等待客服” / “Waiting for support”, “已超时” / “Overdue”, and “等待客户” / “Waiting for customer”. It applies the same hide-when-zero rule as §2.30 and does not roll back §2.30 or earlier accepted rules, including the accepted Runtime Profiles header and media-recognition summary. Do not change site-detail “失败运行数”. Do not change account-detail “无商业覆盖” / “即将到期”, which already show only when greater than 0, or service-settings “需处理配置”, which already shows only when greater than 0. Do not treat overview, runtime observation, plugin observability, unit economics, or Agent feedback-quality dashboard figures, or audit “生效筛选”, as same-class targets. Do not change Service status zero-count filter pills behind “更多状态”. Do not change “清除筛选” as a text link, Support Apply / Inspect / view-pill, or audit “应用筛选”. Do not treat Support view pills as a same-class target, and do not change their contract. Do not re-hang or delete `admin.commercial_freeze_hint`. Do not reopen parked typography unless this section directly requires it. Do not extend this cleanup to unauthorized surfaces. Do not change the meaning of the counts or the pages they link to, if they are links.

- On Subscription operations, show “严重风险” / “Critical” and “警告” / “Warning” only when the count is greater than 0; hide each chip when its count is 0. If both are 0, do not leave an empty chip row; the title, description, and title-row actions may remain. Do not hide non-zero counts.
- On the Plans catalog, show “需要关注” / “Needs attention” only when the count is greater than 0; hide it when the count is 0. Keep “可管理套餐” / “Managed packages”, “活跃订阅” / “Active subscriptions”, and “更新时间” / “Updated”.
- On Model suppliers, show “需要关注” / “Needs attention” only when the count is greater than 0; hide it when the count is 0. Keep the configured and total-supplier chips and the “查看诊断” / “View diagnostics” text link. If the directory is stale and the value is an unknown placeholder, do not treat that placeholder as 0 and hide the chip.
- On Support tickets, show “等待客服” / “Waiting for support”, “已超时” / “Overdue”, and “等待客户” / “Waiting for customer” only when the count is greater than 0; hide each chip when its count is 0. Keep “当前筛选总数” / “Filtered total” and “更新时间” / “Updated”. Do not change Support view pills, Apply, or Inspect.

### 2.32 Runtime-Profile Media-Recognition Header-Right Cluster (operator-authorized 2026-12-03)

This section constrains only the Runtime Profiles layout follow-up the operator authorized after batch 30, as amended by the batch 32 and batch 37 follow-ups: after moving “站内媒体识别” / “Site media recognition” out of the page-header count / summaryAside row, do not leave it above or below the “托管配置目录” / “Hosted profile directory” table. Place it as a compact right-aligned block under the title-row “模型供应商” / “技术信息” links (batch 31 first placed it above the table; batch 32 moved it into the empty region under the directory; the operator then authorized moving it into the empty header-right region). It keeps the hide-zero header-count rule and 14px/12px type from §2.30, and the same-class header-count extensions in §2.31, and does not roll back those accepted rules. Do not put this cluster back into the page-header count row or summaryAside, back above or below the table, or inside the table chrome. Do not stretch this block across to the left header counts (do not use justify-between to open a large gutter between the counts and this cluster). Do not move the title-row “模型供应商” / “技术信息” actions; those two links stay on the title row, right side. Do not change the table itself. Do not change “清除筛选” as a text link, Support Apply / Inspect / view-pill, or audit “应用筛选”. Do not treat Support view pills as a same-class target. Do not re-hang or delete `admin.commercial_freeze_hint`. Do not reopen parked typography unless this section directly requires it. Do not extend this change to other pages. Do not change the page title size.

- The media-recognition cluster must not appear in the page-header count row or summaryAside, and must not sit above or below the hosted-profile directory table, or inside the table chrome. Place it as a compact right-aligned block under the title-row “模型供应商” / “技术信息” links.
- Line 1 is the name plus a mid-dot and the actual status (for example “站内媒体识别 · 已启用” / enabled or disabled) together with the visible text action “配置” / “Configure”; do not turn Configure into an icon-only button. Line 2 is one lighter 12px meta line for the time window (including timezone) and quota (for example `01:00-06:00 Asia/Shanghai · 100 张/日`). Pack this as a compact right-aligned block. Do not use justify-between in a way that stretches the block to the left counts or parks the action at the far edge with a void in between. Use 14px body type for the status group and 12px meta for the schedule/quota line.
- The page header otherwise stays unchanged: the title “运行配置” / “Runtime Profiles” plus its ℹ and the zero-hiding count chips on the left; the title-row “模型供应商” / “技术信息” actions on the right.

### 2.33 Provider Editor Reference-Catalog Tab (operator-authorized 2026-12-01)

This section constrains only the shared provider-editor “参考资料” / “Reference information” tab the operator authorized after batch 32: fold repeated read-only / boundary caveats into a single title-adjacent ⓘ, and shorten the labels that must stay visible. This editor is shared, so apply the same Quiet tightening for every provider, not only one supplier. Do not place two adjacent ⓘ marks. Do not change the “连接设置” / “模型管理” tabs except if a shared wrapper is required and those tabs stay visually unchanged. Keep the dialog footer “取消” / “管理…” actions. Do not invent new features. Do not start a broader leftover overlay audit. Do not change “清除筛选” as a text link, Support Apply / Inspect / view-pill, or audit “应用筛选”. Do not re-hang or delete `admin.commercial_freeze_hint`. Do not reopen parked typography unless this section directly requires it. Do not roll back the accepted runtime media-recognition bar placement in §2.32. Do not change the page title size.

- Fold “view only” / “仅浏览”, the historical “for inspection only and cannot be enabled here” / “仅供查阅，不能在此启用”, the footer “read-only; it does not change enabled models or routing” / “只读，不改变启用型号或运行配置”, and the historical-count / “enable history to view them” plus “list only, remembered in this browser” helpers into one ⓘ adjacent to the Reference information tab or section title. Do not show two adjacent ⓘ marks on this surface.
- Keep visible: the source control (short label, without the “view only” / “仅浏览” parenthesis), the update freshness time, “更新参考资料” / “Update reference information”, the current-model section title, the one empty-state sentence that no current reference data exists for the exact model, the disclosure to browse other or historical models, the filter and the checkbox (short checkbox label, no long parenthesis), and a short unmatched-filter empty line when it still applies. Keep the dialog footer actions.
- Pack freshness with the update action on one compact row (status/freshness left or packed, action immediately after). Do not use justify-between in a way that parks the action at the far edge with a large empty middle.


### 2.34 Leftover Catalog, Top-up, and Alipay Callback Copy (operator-authorized 2026-12-02)

This section constrains only the three leftovers the operator authorized after batch 33: the shared provider-editor “模型管理” / “Model management” tab, the account “加量包” / “Top-up packs” dialog, and the Service settings Payment “支付宝支付回调地址” / “Alipay payment callback URLs” block. Fold 口径 / boundary copy into a single title-adjacent ⓘ, and pack the model-management header action. Do not place two adjacent ⓘ marks on the same surface. Do not restyle the accepted Reference information tab or the Connection settings tab except as needed for a shared tab-row wrapper that stays visually unchanged when this tip is hidden. Keep the top-up pack list and “取消” / “应用加量包”. A pack-row “仅当前周期” / “Current period only” may stay as pack meta; do not also use it as the dialog footer description. Keep the live Alipay callback base URL, the two URL fields, field labels without inline 口径 descriptions, “复制” / “Copy”, and the footer “检查支付宝配置” / “保存支付宝配置” actions. Field-level 口径 on this section also belongs in that one section ⓘ; do not add a new ⓘ per field or place two tips next to each other. Do not retouch the parked page-level service-settings description or the high-risk save banner. Do not invent new features. Do not start a broader leftover audit. Do not change “清除筛选” as a text link, Support Apply / Inspect / view-pill, or audit “应用筛选”. Do not re-hang or delete `admin.commercial_freeze_hint`. Do not reopen parked typography unless this section directly requires it. Do not roll back the accepted media-recognition bar in §2.32 or the reference-catalog tab in §2.33. Do not change the page title size.

- **Model management:** Fold “目录能力有误可在详情中修正，保存供应商后生效；修改不代表已验证。” / “Capabilities can be corrected in Details. Save the supplier to apply; changes do not verify model support.” out of the body and into one ⓘ adjacent to the Model management tab. Keep the existing save ⓘ on the dialog title; do not place the two tips next to each other. Pack the enabled / account-catalog counts with “获取账户模型” / “Get account models” on one compact row (counts left or packed, action immediately after). Do not use justify-between in a way that parks the action at the far edge with a large empty middle. Keep the filter, enable/disable matching actions, table, pager, and the footer “保存连接与启用型号” plus “取消” / “保存供应商”.
- **Top-up packs:** Fold “不改变客户套餐，只给当前周期临时增加额度” / “Add temporary current-period headroom without changing the customer package.” into one title-adjacent ⓘ. Remove that body sentence and the footer repeat “仅当前周期” / “Current period only”. Keep the pack list and “取消” / “应用加量包”. If “仅当前周期” on a pack row is a pack attribute, it may stay as pack meta.
- **Alipay callback URLs:** Use one title-adjacent ⓘ for console authorization-callback guidance, notify vs return guidance, and how `notify_url` and `return_url` are generated. The same ⓘ keeps the field-level explanations: only the server-side notification confirms payment; the synchronous Portal return does not. Keep the live callback base URL visible. When it is missing, keep the prerequisite beside that status: save the public portal base URL first; the current browser address is not used. Keep the two URL fields and labels, Copy, and the footer check/save actions without per-field tips.

### 2.35 Leftover Registration, Relink, Budget, Site Unlock, and Pack-Editor Copy (operator-authorized 2026-12-02)

This section constrains only the five leftovers the operator authorized after batch 35: Service settings “注册准入” / “Registration access”, “站点重连 / 跨账号站点重连” / “Site relink / Cross-account site relink”, and “AI 估算预算” / “AI call estimated budget”; site detail “跨账号重连冷却 / 跨账号解锁时间” / “Cross-account relink cooldown / Cross-account unlock time”; and the “AI 积分包” / “AI credit pack” edit dialog. Fold 口径 / boundary copy and longer field-column notes into one title- or section-adjacent ⓘ on each surface. Do not add a new ⓘ per field, and do not place two tips next to each other on the same title or section title. Keep the existing tip on “当前预算占用” / “Current budget occupancy”; do not add a second adjacent ⓘ next to it or the section title. Keep the controls, live values, and actions: the registration toggle, allowlist field, and “保存注册策略” / “Save registration policy”; the relink toggle, default cooldown days, and “保存重连策略” / “Save relink policy”; the budget table, occupancy tip, “高级预算设置” / “Advanced budget settings” and “估算预算怎么算” / “How estimated budget is calculated” disclosures, “添加服务商” / “Add supplier”, and “保存估算预算” / “Save estimated budget”; the site-detail cooldown status (such as “冷却中” / “Cooling down” and “90 天” / “90 days”), unlock datetime field, “恢复默认期限” / “Restore default”, “立即允许” / “Allow now”, and “保存解锁时间” / “Save unlock time”; and the pack-editor labels, values, pack id plus copy, and “取消” / “保存”. Short unit-like notes such as “人民币计价” / “RMB pricing is fixed.” may stay visible. Do not retouch the accepted Alipay callback, model-management, top-up, or reference-catalog surfaces except if a shared contract must mention these new tips. Do not retouch the parked site-detail header chip “失败运行数 0”. Do not invent new features. Do not start a broader leftover audit. Do not change “清除筛选” as a text link, Support Apply / Inspect / view-pill, or audit “应用筛选”. Do not re-hang or delete `admin.commercial_freeze_hint`. Do not reopen parked typography unless this section directly requires it. Do not roll back the accepted media-recognition bar in §2.32, the reference-catalog tab in §2.33, or the model-management / top-up / Alipay tightening in §2.34. Do not change the page title size.

- **Registration access:** Fold the title 口径 “仅限制新账号开户。已有用户仍可登录、购买及开始符合条件的试用。” / “Applies to new accounts. Existing users can still sign in, purchase and start eligible trials.” and the two stacked paragraphs under “注册邮箱白名单” / “Registration email allowlist” (allowlist rules and the QQ first-open boundary) into one ⓘ adjacent to “注册准入” / “Registration access”. Keep the toggle, allowlist field, and “保存注册策略” / “Save registration policy”.
- **Site relink:** Fold the title-row 口径, the toggle 口径 under “冷却结束后允许跨账号重连” / “Allow cross-account relink after cooldown”, and the field hint under “默认冷却天数” / “Default cooldown days” into one ⓘ adjacent to “跨账号站点重连” / “Cross-account site relink”. Keep the toggle, days field, and “保存重连策略” / “Save relink policy”.
- **AI call estimated budget:** Keep one visible sentence below the title: actual charges follow the supplier bill, not a guaranteed cap. Move “Supplier limits” and “Warn at” guidance into one title-adjacent ⓘ without repeating the visible sentence. Keep the table, the existing occupancy tip (do not add a second adjacent ⓘ), the advanced-settings and calculation disclosures, “添加服务商” / “Add supplier”, and “保存估算预算” / “Save estimated budget”.
- **Site-detail cross-account relink cooldown:** Fold the section body 口径 (“当前账号已经释放该站点。同账号仍可立即恢复…” / “This site has been released by its current account…”, and the corresponding still-bound sentence) and the under-field hint on “跨账号解锁时间” / “Cross-account unlock time” (“修改日期只影响这个已释放站点…” / “Changing this date affects only this released site…”) into one ⓘ adjacent to “跨账号重连冷却” / “Cross-account relink cooldown”. Keep the cooldown status, the date field, “恢复默认期限” / “Restore default”, “立即允许” / “Allow now”, and “保存解锁时间” / “Save unlock time”. Do not retouch the header chip “失败运行数 0”.
- **Credit-pack edit dialog:** Fold the footerNotice (“本次编辑只影响未来客户购买…” / “This edit changes future customer purchases only…”) and the longer field-column 口径 (future grant, visibility, recommended-pack caveats, and similar longer Action / note copy) into one title ⓘ on the dialog. Keep the labels, values, pack id plus copy, and “取消” / “保存”. Short unit-like notes such as “人民币计价” / “RMB pricing is fixed.” may stay visible.


### 2.36 Subscription-Operations Queue Quiet Density (operator-authorized 2026-12-03; batch-38 follow-up converts the queue to a table)

This section constrains only the Subscription operations queue density cleanup the operator authorized after batch 37, including the later packing follow-up and the authorized conversion of `/admin/subscriptions` from card rows to a data table with column-header funnel filters. The earlier two-cluster pill toolbar is no longer the recorded standard. It keeps the hide-zero header-count rule from §2.31, and the accepted 20px compact title, 14px body, 12px meta, and refresh-icon rules, and does not roll those back. Do not change “清除筛选” as a text link, Support Apply / Inspect / view-pill, or audit “应用筛选”. Do not treat Support view pills as a same-class target. Do not re-hang or delete `admin.commercial_freeze_hint`. Do not reopen parked typography unless this section directly requires it. Do not change paused-feature product code, and do not extend this change to other queues except where the shared unstretched header-summary packing or the shared column-header funnel must tighten together. Do not change the page title size.

- Pack the header “严重风险” / “Critical” and “警告” / “Warning” chips (still hidden when the count is 0, per §2.31). The summary must be a compact `w-fit` / `inline-flex` group. Do not use justify-between or stretch a short summary row full-width so a lone “警告 2” faces a long empty gutter.
- Render the queue as a real data table with the existing admin table frame (`AdminDataTableFrame`). Columns, left to right: Customer (human name plus a labeled, truncatable, copyable account ID), Subscription status, Follow-up state, Package (show the plan name), Expiry, Sites and usage (a compact mid-dot line such as “站点 1 · 用量统计待刷新”), and Actions. “检查” / Inspect and “查看详情” stay visible on one horizontal row; do not stack them vertically or hide them into overflow.
- Put Subscription status, Follow-up state, Package, and Expiry filters on those column headers. Reuse and extend the shared `AdminColumnHeaderFilter` funnel (funnel icon, options, “重置” / Reset and “确定” / OK; Expiry may use a date-mode of the same control or an equivalent header filter). Remove the processing-status and subscription-status pill groups, “更多处理状态” / “更多订阅状态”, and any packing that keeps pills beside column filters. Do not invent a one-off filter popover for this page. Keep “活跃集合” / “Active set” as a grouped / cohort option in the Subscription status menu; do not drop it or treat it as a single raw status. The default landing remains “需要处理” / “Needs follow-up” so the operator queue job is not lost. URL / query-parameter ownership, back/forward, and shareable URLs stay intact. Filter by plan in the Package column; do not keep a separate “套餐 ID” field under “更多筛选”.
- “风险最高优先” is the default sort on Follow-up state (or the equivalent risk sort). Expiry is sorted from its column header. The page toolbar stays slim and packed to the start: search (name, email, or Account ID) and the text-link “清除筛选” only. Do not show “本页 n 个 · 共 n 个” in the toolbar, so the title suffix (“订阅运营 · n”) and the table footer (“第 x–y 条，共 n 条”) are the only counts, and the toolbar does not open a large empty mid-band. If plan and dates now live in columns, do not leave a leftover “更多筛选”. Keep search debounce / Enter apply; header filters apply on OK, with keyboard and focus semantics consistent with the shared header filter. “清除筛选” remains a visible text link.
- The Follow-up state cell keeps only the status or maintenance badge and the folded 口径 ⓘ (such as “这不代表欠费或服务已受阻”). Do not show the next-step sentence “本期用量统计待刷新。” in that cell. Refresh / usage-state wording appears only in the Sites and usage compact mid-dot line (such as “站点 1 · 用量统计待刷新”). Do not repeat that sentence in Follow-up state. Do not stretch metrics with justify-between.


### 2.37 Admin Count and Packing Density Follow-through (operator-authorized 2026-12-03, batch 39)

This section constrains only the same-class Quiet cleanup the operator authorized after the accepted Subscription operations density work: remove a third count, pack the model-supplier directory bar, and fold plan-catalog attention copy into a 口径 ⓘ. It keeps the hide-zero header-count rule from §2.31 and the accepted typography rules. Do not change “清除筛选” as a text link on pages that already use it. Support Apply / Inspect / view-pill and audit “应用筛选” stay visible. Do not treat Support view pills as a same-class target, and do not convert Coverage status pills into column-header funnels. Do not re-hang or delete `admin.commercial_freeze_hint`. Do not change paused-feature product code, and do not change pagination or API math for invalid Support directory rows.

- **Tickets (`/admin/support-requests`):** The page title is “工单 · n” / “Tickets · n”, where n matches the filtered total and the footer “共 n 条”. Do not show “本页 n 个 · 共 n 个” on the table header, and do not keep an always-visible “当前筛选总数” / “Filtered total” header chip. Counts remain only in the title suffix and the footer range (“第 x–y 条，共 n 条”). Waiting-for-support / overdue / waiting-for-customer chips stay hidden when the count is 0. Do not change the ticket view pills, visible Apply, Inspect, or “打开会话”.
- **Audit evidence (`/admin/audit`):** The page title may be “审计证据 · n” / “Audit evidence · n”. Drop the header “当前显示” / “Visible records” and “匹配记录” / “Matching records” chips, the mid-line “返回 n 条记录” / “n records returned”, and the table resultLabel “匹配 n 条记录”. Query duration may stay in a ⓘ or in one meta line that does not restate the count. Keep the footer range. Hide “生效筛选” / “Active filters” when the count is 0. Keep visible “应用筛选” / “Apply filters”. If “清除筛选” is already a button on this page, do not restyle it in this batch.
- **Model suppliers (`/admin/ai-resources`):** Pack “供应商目录 · n” / “Supplier directory · n”, search, and the status filter to the start of the directory bar. Do not use justify-between to open a large mid-gap between the title and the tools. Keep only one of the header “供应商总数” chip and the directory “n 个供应商” count (keep the title suffix; drop the header total). Attention chips still hide when the count is 0.
- **Service status (`/admin/coverage`):** Drop the card top-right “第 x–y 个，共 n 个客户” range and the header “总数” / “Total” chip. The page title may be “服务状态 · n” / “Service status · n”. Keep the range in the footer only. Do not convert the Needs action / Error / Warning status pills into column-header funnels in this batch.
- **Package catalog (`/admin/plans`):** When a package is missing or unpublished, the status cell keeps only the badge and a folded 口径 ⓘ. Do not render the `attentionReason` sentence under the badge. Ready rows still show the badge only.


### 2.38 Admin Count Density Follow-through (operator-authorized 2026-12-03, batch 40)

This section constrains only the same-class Quiet cleanup the operator authorized after batch 39 landed: remove a third count, and fold the unconfigured editorial-profile sentence into a 口径 ⓘ. It keeps the hide-zero header-count rule and the accepted typography rules. Do not change “清除筛选” as a text link on pages that already use it. Support Apply / Inspect / view-pill and audit “应用筛选” stay visible. Do not convert more pages to column-header funnels. Do not re-hang or delete `admin.commercial_freeze_hint`. Leave the credit-packs mild overlap, the Support waiting-line, Coverage status pills, and pagination or API math for invalid Support directory rows unchanged.

1. **Runtime profiles (`/admin/runtime-profiles`)**: Use the page title “运行配置 · n” / “Runtime Profiles · n”, where n is the usage total. Do not show the table resultLabel “n 个用途” / “n usages”. Keep hide-zero chips for Configured / Unconfigured / Paused. Keep the row “配置” / “Configure” action on one horizontal row. When the editorial usage is unconfigured, do not render “请选择模型以启用智能提问” or the duplicate “同时用于智能提问” as body copy under the name or in the primary-model cell; fold that 口径 into an ⓘ beside the Unconfigured badge.
   **2026-12-11 unified model candidate:** Editorial and other text/vision usages now read the canonical Text model. Keep Smart Ask in the applicable use summary and keep the status visible. Retire the hint asking for a separate editorial model; the count, deduplication, and single-row action rules remain.
2. **Subscription detail (`/admin/subscriptions/[subscriptionId]`)**: Keep “关联站点 n” / “Covered sites n” only in the page header. Do not repeat that count in Subscription facts, and do not show an “n 个关联站点” chip on the covered-sites card. Keep the site list/row and “打开站点” / “Open site”.
3. **Site compliance (`/admin/site-compliance`)**: Keep the blocker count only in the header chip “发布门槛 n 个阻塞项”. Keep the left-nav label “发布检查”, but do not attach “n 个阻塞项” to it. Do not show the publish-checks table resultLabel “n 个结果”. When both version zeros (“n 个历史版本” and “n 个版本”) would be visible at 0, hide-zero or keep only one.
4. **Customer detail Sites tab (`/admin/accounts/[accountId]`)**: Keep the header “站点 n”. The left-nav numeral may stay as section chrome. Do not show the in-card “活跃站点 n” metric. Do not change the product wording of “活跃站点” versus “已移除” in this section.

### 2.39 Admin Login Copy and Key Visibility (operator-authorized 2026-12-07, batch 41)

This section constrains only `/admin/login` Quiet packing and supersedes the leftover-subtitle exception in §2.20 for the two sentences below: drop the field-label duplicate under the title, and move the session-purpose sentence into a title-adjacent ⓘ.

1. **Title and description**: Keep “登录管理后台” / “Sign in to admin”. The title stays on `--admin-font-title` at semibold. Keep one short visible description only: “仅限平台管理员。” / “For platform administrators only.” Do not show “请输入当前 Cloud 管理员密钥。” / “Enter the current Cloud admin key.”
2. **Title-adjacent ⓘ**: Put `admin.login_token_help` (“管理员密钥只用于建立当前后台会话。” / “The key is used only to establish the current admin session.”) in a title-adjacent ⓘ (`BackofficeInfoHint` / equivalent titleAccessory). Do not leave that sentence visible under the field. Keep a programmatic `aria-describedby` relationship for the former `#admin-login-token-help` content (for example a sr-only element with that id).
3. **Field and primary action**: Keep the field label “管理员密钥”, placeholder “粘贴当前 Cloud 管理员密钥”, primary button “进入后台”, and footer “需要访问客户工作区？前往用户中心”. Error alerts stay visible when present.
4. **Show/hide control**: Replace the in-field text button “显示” / “隐藏” with a shared `AdminIcon` outline eye / eye-off (24-grid, strokeWidth 1.75–2, default 16 or 20px, `currentColor`). Do not leave a visible text label on that control; use `aria-label` / `title` “显示密钥” / “隐藏密钥” (EN “Show key” / “Hide key”). Keep `aria-pressed` (or equivalent). Tighten the input right padding for the icon button (do not keep `pr-20` for a text button). The primary action stays a labeled text button.

### 2.40 Toast and In-Dialog Alert Stacking (operator-authorized 2026-12-07, batch 42)

This section keeps admin toasts from covering in-dialog/drawer alerts and stops duplicate error toasts on paths that already have an in-flow error slot. English numbering stays one behind the Chinese Spec (§2.41).

1. **Runtime profile capability probe**: After a successful `verifyInstance()`, do not fire `toast.success` (the row already shows “能力已验证”). Blocked “保存用途” and failed probes use only the in-dialog `probeError` alert (`data-ui="runtime-profile-probe-error"`); failed probes must not use an error toast. The `admin.runtime_profiles.probe_success` i18n key may remain.
2. **Admin toast placement**: `ToastProvider` stays in the root layout. Only under `/admin` paths, place `ToastContainer` top-right (`data-ui="toast-container-admin"`) so toasts do not cover dialog/drawer headers or in-dialog alerts. Portal/public (non-`/admin`) keeps the centered placement (`data-ui="toast-container-public"`). Keep z-index as needed for visibility; change position only.
3. **AI resources delete failures**: On `requestProviderConnectionDelete` preflight failure and `deleteProviderConnection` delete failure, keep the error beside the affected row (`data-ui="provider-delete-error"`), including when a conflict clears confirmation, and drop the duplicate `toast.error`. Keep success toasts that fire after the dialog/confirm closes.
4. **Plugin observability attention failures**: On mute / attention-state POST failure, keep the page error banner (`setError`) and drop the duplicate `toast.error`. Leave the success toast after reload alone (placement covers stacking).
5. **Out of scope**: other success toasts; 保存用途 validation; probe API behavior; `explicit_verification_required` copy; typography/icon/density drive-bys; previously deferred density leftovers.

### 2.41 Runtime Troubleshooting: Anomaly Table and CLI Handoff

For `/admin/troubleshooting` only, this overrides the inspector layout, trend,
record, export and review-workbench requirements in §§2.16, 2.17 and 2.21.
Keep the scope, visible assessment/uncertainty and one anomaly table with a
row-local “Copy for AI” action. Explicit links retain the requested site,
capability, time window, review lower bound, anomaly focus and exact-run ID;
only a site-bound exact-run link reads and shows that run's minimal summary.
Investigation, comparison cohorts and review evidence are read through the CLI,
not duplicated in another Web panel. Other Admin routes are unaffected.

### 2.42 Audit Evidence: Compact Directory and Exact Receipts

On `/admin/audit`, keep a single event table and a compact toolbar with event,
result and site filters. Account and other exact/support filters remain under
More filters, with effective conditions visible. Keep server-owned pagination,
freshness and failure/partial states. Drop the repeated title count, duration and
internal evidence-validation paths from the browser view. Keep the existing
exact receipt destination (including operator and technical metadata); its AI
handoff carries only the Cloud origin and exact event ID, never a payload or token.
This supersedes only the affected Audit evidence instructions in batches 12 and 40.

### 2.43 Agent Feedback: Signal Table and Read-only CLI

The feedback page is for discovery: keep the current site/window, quality sample size and truncation, same-scope refresh failure, and one table of actionable signals. Distinguish runtime errors from no results and editor application from confirmed WordPress saves. Do not equate no listed signals with a quality pass. Keep URL focus and copy the scope for `npcink diagnostics feedback`; trends, scenario/source breakdowns, and full sample bases are CLI evidence, not secondary Web panels.

### Overview: an operator entry point, not another analysis surface

On `/admin`, keep platform status, formal readiness and snapshot freshness, one action table, and customer lookup. Keep blocked, unknown and stale states explicit; retain exact diagnostic links and the existing customer register. Remove duplicate KPIs and folded runtime, usage, commercial and audit evidence panels. Use the owning pages and existing read-only CLI instead. This supersedes earlier overview-only instructions about extended evidence or separate readiness/KPI composition.

## 3. Page Models

Every admin route declares exactly one model in
`frontend/admin-ui-manifest.json`:

| Model | Main working surface |
| --- | --- |
| `overview` | conclusion, compact metrics, immediate work |
| `queue` | toolbar, table or task list, contextual follow-up |
| `detail` | object identity, state, bounded follow-up, tabs |
| `configuration` | readiness, one active group, test and save |
| `diagnostic` | scope, health conclusion, anomalies, evidence |
| `authentication` | identity scope, credential, error, submit |

Do not change an API or data owner merely to make two routes look alike.

### 3.2 Overview Action List

An `overview` page leads with the current exceptions, not a directory of
destinations. Its first working surface is a data-driven action list projected
from the overview payload:

- one row per watch item, carrying severity, object, reason, current value, and
  one action that opens the queue owning that scope;
- an explicit clear state when the projection has no watch items;
- the surface states that it reads the current payload and does not create or
  change a record;
- stable destination links remain available as a compact secondary strip, not
  as the first-screen card grid;
- support lookup stays one bounded section; do not merge it into the action
  list.

The browser must not derive severity or invent rows beyond the service
projection.

### 3.1 Diagnostic Operator Density

A diagnostic page is an evidence workbench, not a raw telemetry dump. Its
default PC view must answer, in order:

1. What is the current conclusion?
2. Which anomaly should be inspected first?
3. What is its affected scope and frequency?
4. Which narrow evidence view or next step matches it?

Use these rules:

- Keep the conclusion in a dedicated, non-truncated line. A badge names the
  state; it does not replace the conclusion.
- Use a semantic table when anomalies repeat the same comparison fields.
  Keep raw evidence codes, long identifiers, affected-run counts, and
  explanatory detail in the selected inspector unless they are needed to rank
  every row.
- A queue beside an inspector must align to the start of the grid. A short
  queue must not stretch to the inspector height.
- Bound long queues with a shared `--admin-*` maximum-height token and a
  sticky header. The manifest PC viewport must not acquire page-level
  horizontal overflow.
- Keep selected-row and disclosure state local unless a shareable URL is an
  explicit operator requirement. Do not copy remote diagnostic data into
  local state merely to render it.
- When a page reads more than one remote source, preserve each source's
  loading, error, and freshness state. The page may project a composite
  refresh state, but one failed source must not erase successful evidence from
  another source or pretend that all data is current.
- Disable the composite refresh action until all required source requests are
  idle. Show partial failure separately from total failure.
- Sample sufficiency, collection stage, review-candidate count, and final
  quality conclusion are different facts. In particular, an insufficient
  sample with zero candidates is not a successful "no issue" conclusion.
- Put raw lanes, schema guidance, debug identifiers, and historical detail
  behind explicit disclosures. The closed summary must still show the state,
  key count, sample stage, and freshness needed for the next decision.
- Inspect the selected anomaly and open matching evidence is the primary
  operator path. Refresh and time-window changes are secondary actions. A
  diagnostic page has no destructive default action and must not gain mutation
  authority for visual convenience.

Focused behavior evidence must cover ready, partial-failure, total-failure,
refresh, row-to-inspector selection, default-collapsed disclosures, expansion,
and insufficient-sample semantics. PC evidence must also verify start
alignment, bounded scrolling, sticky headers, long localized text, and the
absence of page-level horizontal overflow.

## 4. Visual Hierarchy

- Use utility headings that name the object or action.
- Do not add a hero, slogan, decorative gradient, or dashboard-card mosaic to
  a routine admin route.
- Normal ready/configured state stays visually quiet.
- Warning, error, pending, inactive, and destructive states carry the stronger
  emphasis.
- Status must include text; color alone is insufficient.
- One section has one job and one primary action by default.
- A page must not repeat the same title or scope sentence in nested panels.

### 4.1 Surface, Border, And Divider Semantics

Every visible boundary must explain structure, interaction, or an incomplete
state. Do not add a border only to make ordinary content resemble a card.

| Surface | Required treatment | Dashed boundary |
| --- | --- | --- |
| Dialog or drawer shell | shadow plus one quiet solid perimeter; solid header and footer dividers | forbidden |
| Input, select, textarea, or other editable control | visible solid control boundary and focus treatment | forbidden |
| Data or comparison table | quiet header and low-contrast solid row dividers; no repeated outer frame when the parent already owns the surface | forbidden |
| Short, fixed configuration table (normally six rows or fewer) | quiet header divider and whitespace between body rows; no body row dividers or repeated outer frame | forbidden |
| Section inside an existing panel | whitespace first, then at most one solid divider when spacing is insufficient | forbidden |
| Selected or interactive row | quiet background plus text, status, or solid focus/selection treatment | forbidden |
| Success, warning, error, pending, or destructive state | state text plus tint, icon, or solid side/perimeter treatment | forbidden |
| Empty, filtered-empty, or not-yet-created target | explicit empty-state primitive with low-contrast dashed boundary | allowed |
| Upload or drag-and-drop target | explicit drop-target primitive with low-contrast dashed boundary | allowed |
| Loading state | skeleton, progress, or quiet solid in-flow status | forbidden |
| Advanced or low-frequency disclosure | whitespace, quiet background, or one solid divider | forbidden |

The default decision order is:

1. use alignment and whitespace;
2. add one solid divider when the relationship is still unclear;
3. add an outer solid frame only when the surface has independent ownership;
4. use a dashed frame only for an explicitly incomplete or insertable target.

`border-style: dashed` must not appear directly in Admin route files. Use the
shared semantic empty-state or drop-target primitive so the exception remains
reviewable. Removing a frame must not remove keyboard focus, control
boundaries, status text, or accessible table structure.

## 5. Tables And Toolbars

- Comparison-heavy queues default to a semantic `<table>`.
- Tables include a visible header row and an explicit empty or filtered-empty
  state.
- Identity, status, reason, and next action remain scannable in one pass.
- Search and filters stay in one stable toolbar above the table.
- Configure/apply is primary; test/refresh is secondary.
- A table's filter, synchronization, maintenance, and status controls must not
  open a floating panel that obscures the rows being operated on.
- Recovery-only actions appear with the failed state instead of competing with
  routine actions in the default toolbar.
- Delete, debug, raw evidence, documentation, and low-frequency reference
  links stay behind an overflow or disclosure unless they block the task.
- Transient feedback must not move the table or reset unrelated filters.

Use the accepted admin table frame and status primitives instead of creating a
new route-local table shell.

### 5.1 Support and conversation queues

A support queue ranks conversation work, not merely database status values.
For `/admin/support-requests` and any future bounded conversation queue:

- Use the full queue width for repeated comparison. Open inspection or editing
  on demand in the shared drawer, workbench, or dedicated detail route; do not
  reserve a permanently empty inspector column.
- Keep the default row answerable in one scan: priority, waiting object,
  waiting age, customer or ticket identity, workflow status, scope, freshness,
  and one clear follow-up action.
- Treat workflow status (`open`, `in_progress`, `resolved`, `closed`) and
  waiting object (`operator`, `customer`, `none`) as separate facts. Do not
  infer one from the other in the browser when the service owns a canonical
  projection.
- Rank and filter before pagination on the service. The browser must not sort
  one fetched page and present it as the global risk order.
- “Overdue” requires a server-owned waiting start and an explicit threshold.
  Generic `updated_at`, internal notes, or page-load time are not SLA clocks.
- Public customer activity may move work to the operator; public operator
  activity may move it to the customer. Internal notes do not change the
  public conversation owner. Complete work uses `none`.
- Keep URL-backed queue scope shareable and refresh-safe. A retained or
  placeholder result from a different request key remains visibly labeled and
  read-only.
- At the manifest PC viewport, the normal filter set and bounded actions use
  one stable toolbar row when their labels and controls fit. Combining closely
  related status and attention views into one selector is preferred to adding
  another row or hiding frequent filters.
- An empty queue is a bounded empty state, not a reason to preserve large
  unused page geometry. Visual acceptance of populated states uses
  deterministic fixtures or governed demo data and states exactly which one.

The durable reasoning and delivery evidence for these rules are recorded in
[Cloud Admin Support Request Queue Retrospective](history/admin/2026/records/cloud-admin-support-request-queue-retrospective-2026-08-01.md)
and [ADR-038](decisions/038-server-owned-support-waiting-state-projection.md).

### 5.2 Queue Keyboard Navigation

High-frequency queues (`/admin/support-requests`, `/admin/subscriptions`) share
`useAdminQueueKeyboard` and `AdminQueueKeyboardHint`:

- `j` / `k` move the queue selection through the rendered order, `Enter` opens
  the focused record in its detail route with the current queue URL as return
  context, and `Escape` clears the selection;
- shortcuts never fire while the operator is typing in an input, textarea,
  select, or editable surface, or when a modified key or blocking dialog is
  active;
- while keyboard navigation owns the selection the preview drawer stays closed
  and pointer use releases that mode, so `Enter` keeps its native meaning on
  focused controls;
- queue drawers keep their own `Escape` handling; the queue listener defers to
  an open drawer;
- the hint is a quiet one-line affordance in the queue header, translated in
  both locales, and must not become a permanent tutorial block.

### 5.3 Workspace Freeze Note

A workspace whose development is frozen may carry one quiet note under its tab
bar. The note must name the freeze accurately, state that existing records
still read and operate normally, and stay informational: never render it as an
error, never use it to disable existing reads, and never attach it to a
workspace that is not frozen. Phase 1 attaches it only to the commercial
workspace tabs through `navigation.ts`.

## 6. Dialogs And Configuration

- Create and edit use a dialog or drawer while the list remains the primary
  task.
- Use the shared workbench dialog; do not create another route-local modal
  overlay.
- The dialog must trap focus, close with `Escape` when safe, and return focus
  to the meaningful trigger.
- A workbench uses one vertical scroll owner for one continuous task. When a
  table, log, or preview pane owns scrolling, set the shared dialog to
  `contentMode="contained"`; the overlay and dialog body stay non-scrolling.
- Split panes may scroll independently only when they are sibling work regions
  with distinct jobs. Never put either pane inside another vertical scroller.
- Essential connection values use one dense configuration table during routine
  editing; only advanced runtime metadata starts collapsed.
- Put the main work object, such as model visibility, in the default view.
- Model maintenance uses concise in-flow rows for enabled-model mutations.
  Historical-model visibility and reference source selection are explicit
  browsing preferences inside collapsed reference browsing. Manual entry is
  discoverable in More operations and participates in save; disabling all
  enabled models requires an impact-specific confirmation.
- One stable footer contains cancel and the one save/apply action.
- Destructive actions do not share the default save footer.
- Short, fixed service configuration uses `AdminConfigurationTable` instead of
  stacked field cards or a low-frequency disclosure. Its boundary is
  `header-only`: retain the header divider, remove body row dividers, and rely
  on alignment and vertical whitespace between normally six or fewer rows.

## 7. Credentials And Capability-Specific Settings

- Stored secrets are never returned to or prefilled in the browser.
- Editing shows a neutral `credential unchanged` state.
- A credential input appears only after an explicit `replace credential`
  action.
- Cancelling replacement clears the unsaved value.
- Capability-specific fields appear only when the capability is active.
- When image generation is active, its response format and exact download hosts
  appear as concise configuration rows; explanatory detail must not become a
  dominant card.
- Text/catalog connectivity must not be presented as proof that image delivery
  works.
- Keep image delivery status and the optional, explicitly billable test beside
  the supplier settings. Distinguish unverified, failed and verified evidence;
  name the tested model rather than implying that every enabled model passed.
- Unsaved changes disable image testing and suppress stale success. Test only
  the saved configuration; do not implicitly save credentials or enable models.
- Response-format overrides and exact-host repair stay in the collapsed
  advanced disclosure. The ordinary setup remains connect, fetch models,
  enable and use; format selection is not a prerequisite.

## 8. Shared Primitives

Prefer these shared surfaces:

- `BackofficePageHeader` for the one top-level page identity, action, and
  compact summary surface;
- `BackofficeLayer`, `BackofficeSummaryStrip`, and
  `BackofficeDiagnosticNotice`;
- `AdminDataTableFrame`;
- `AdminQueueKeyboardHint` for the bounded queue shortcut affordance;
- `AdminActionMenu` for collision-aware, keyboard-accessible low-frequency row actions;
- `AdminCommandDialog` for the global quick-switcher dialog shell;
- `AdminConfigurationTable`;
- `AdminWorkbenchDialog`;
- `AdminCredentialField`;
- `AdminSettingsWorkbench`;
- `AdminSettingsDisclosure`;
- `AdminEmptyState`;
- `BackofficeStatusBadge` and `BackofficeTag`;
- `AdminIcon` and `AdminRefreshButton`;
- the global Toast and latest-operation receipt surfaces.

Page files compose route data and behavior. They must not duplicate modal
focus management, credential reveal behavior, table framing, status palette,
shared geometry, or dashed empty-state framing.

Every non-authentication Admin route uses `BackofficePageHeader` for its
ready-state top-level page header; diagnostic-model routes may pass
`density="compact"` to render the shared header as the §1.1 toolbar. Customer
queue pages listed in [Admin UI Spec §2.3](admin-ui-spec.md) also default to
that compact header; overview and configuration pages keep default-density
typography on the same flat header, without an independent glass card. `BackofficeConfigurationHeader` remains the
configuration-page compatibility alias and delegates to the same primitive.
Keep the header order stable:
one page title with an information hint, no more than one primary action plus
bounded secondary action, then one compact factual summary row. The page header
does not repeat parent context as an eyebrow; the active sidebar entry and centered workspace
tabs already carry it. Use `BackofficeLayer` only for a section inside the page;
it must not create a second page title. Loading and failure shells may use `BackofficePrimaryPanel`
when they need to retain a bounded retry surface without fabricating summary
facts.

For customer and commercial detail surfaces, use a shared inspector drawer for
long read-only records that must preserve the current page context. Use a shared
workbench dialog for bounded comparison, selection, or mutation. Use a
dedicated detail page when an object needs a durable URL and several independent
tasks. Do not nest drawers, dialogs, or multiple disclosure levels as the
routine path to evidence or action.

Existing route-local dialogs are recorded as migration debt by the executable
gate. New route-local dialogs are rejected; migrate one existing dialog at a
time instead of widening the exception list.

Existing route-local credential fields are recorded separately in the same
manifest. New credential work must use `AdminCredentialField`; migrate one
legacy credential surface at a time instead of adding another exception.

## 9. AI And Pull Request Contract

Before editing `frontend/src/app/admin/**`, an AI or human contributor must
record:

- page model;
- operator job;
- primary, secondary, and destructive actions;
- shared primitives reused;
- low-frequency detail moved behind an entry surface;
- affected UI states;
- reference route or reason the reference does not apply;
- required local and browser gates.

The pull request must contain the same information and attach focused PC
evidence for meaningful layout changes.

## 10. Required Gates

### 10.1 Risk-tiered visual enforcement

Admin visual evidence uses the risk tier declared by the changed seam:

- `low`: copy, data labels, color, iconography, or route-local spacing with no
  geometry, action-hierarchy, state, or interaction change; run the structural
  check that owns the seam plus a focused target-route PC browser check;
- `material`: route composition, table, form, responsive geometry, state,
  action hierarchy, dialog, or inspector change; local PC browser evidence and
  a structured visual receipt are mandatory;
- `shared`: Admin shell, shared primitive, geometry token, or cross-route
  interaction change; run the representative route matrix locally and gather
  M4 browser evidence before acceptance.

### 10.2 Preview-first and closeout gates

Visual direction must be reviewable before unrelated integration work obscures
the feedback loop. For an eligible `low` appearance-only change, use:

```text
focused source/static check
  -> focused target-route PC browser check
  -> visible preview
```

Do not wait for the complete Admin visual matrix, unrelated backend CI, merge,
or M4 promotion before showing that preview. The preview proves only the
rendered candidate. Required PR checks still decide merge eligibility, and M4
promotion still decides accepted runtime state when acceptance is in scope.

For `material` work, run the route-focused visual spec and write its receipt
before preview. Run `check:admin-ui` before publish, and run the complete
`check:admin-ui:visual` matrix once at closeout when the changed seam or PR
policy requires it; do not repeat the matrix after every styling edit.
Route-local appearance work does not by itself require the full matrix.
Select themes, PC widths, languages and interactions by actual impact under
the PC scope standard. Pure spacing/column-width changes with no theme impact
normally need no repeated dark-mode check.

For `shared` work, or any change involving behavior, state ownership, API/data
contracts, credentials, destructive actions, dependencies, or runtime inputs,
use the complete delivery chain in the frontend engineering standard.

Reclassify upward immediately when a supposedly `low` change causes overflow,
alters a control or state, touches a shared primitive/token, or produces an
unexplained console or network failure. A user request for merged, M4 accepted,
deployed, or production evidence also expands the requested outcome even when
the visual diff itself remains small.

The initial route pilots cover `/admin/ai-resources`, `/admin/service-settings`,
and `/admin/troubleshooting`. The first cross-route workflow pilot covers the
`/admin/support-requests` queue and `/admin/support-requests/[requestId]`
detail as one operator closure. The manifest owns every pilot's page model,
risk tier, working-surface selector, and required state matrix. Expand the
pilot only through a bounded operator workflow with stable evidence and no
excessive false positives.

Every rule result is one of `pass`, `fail`, `review_required`,
`not_applicable`, and `unmeasured`. Do not calculate a composite visual score.
A deterministic failure blocks the gate. `review_required` preserves a human
decision instead of inventing a machine judgment. No receipt means
`unmeasured`; missing evidence must not be reported as a pass.

The first rule set is:

1. route and manifest page model agree;
2. the PC evidence viewport is exactly `1440 x 1050`;
3. the document has no unintended horizontal overflow;
4. the main surface has exactly one page title;
5. the primary working surface begins in the first PC viewport;
6. each working region has no more than one primary action by default;
7. status is expressed with text instead of color alone;
8. frequent actions remain next to their object or in the same workbench;
9. selected, keyboard-focus, and disabled states remain distinguishable;
10. applicable dialogs contain focus, close safely with `Escape`, and restore
    focus to their trigger;
11. loading, feedback, failure, and retry preserve the operator's meaningful
    context instead of resetting or displacing the working surface;
12. the browser reports no unexplained console error or failed request.

The receipt schema lives at `frontend/admin-visual-receipt.schema.json`. A
receipt records route, model, exact source state, environment, viewport,
tested states, all rule results, screenshots, interactions, browser errors,
review items, and human acceptance. Local evidence, M4 candidate evidence,
M4 accepted evidence, production, and human visual acceptance remain separate.

Commit the schema, state matrix, tests, and accepted golden baselines. Keep
ordinary successful screenshots, traces, videos, and repeated receipts in the
ignored Playwright test-result directory. Commit a changed golden baseline
only after the required human visual acceptance.

Inner loop:

```bash
pnpm run check:admin-ui
```

Focused PC browser evidence (select the spec for the changed route; example):

```bash
pnpm --dir frontend run test:e2e tests/e2e/admin-accounts-queue-v2.spec.ts
```

Complete registered cross-route visual matrix (when required at closeout):

```bash
pnpm run check:admin-ui:visual
```

The structural gate verifies the route manifest, shared tokens, required
primitives, documentation/AI entry points, and the bounded legacy-dialog and
credential allowlists. The visual gate verifies the accepted queue, detail,
configuration, diagnostic, and cross-route workflow pilots at the fixed PC
viewport and writes structured receipts into Playwright test results.

Each visual pilot declares `browserSpec` next to its `requiredStates` in
`frontend/admin-ui-manifest.json`. The standard executor generates its spec
list from that registration; a missing spec is an error, not a skipped pilot.
CI uses the same registration to select changed route pilots. Shared Admin
primitives, state models, and translations select every registered pilot.
Browser fixtures reject unknown APIs by default. Successful empty responses
require an exact request allowlist; route fixtures must use real action codes
and a valid projection shape.

Also run type, lint, i18n, contract, M4, and repository gates required by the
actual changed seam. A screenshot is supporting evidence, not proof of API,
security, mutation, or merge acceptance.

## 11. Change Review

Reject a change when:

- it adds a new unclassified admin route;
- it bypasses a shared primitive without a recorded reason;
- it introduces another route-local dialog;
- it adds multiple competing primary actions to one section;
- it moves destructive action into the default row;
- it exposes or pre-populates a stored credential;
- it turns normal state into a prominent banner;
- it uses architecture explanation as the main working content;
- it adds a dashed boundary outside an approved empty or drop-target primitive;
- it nests an outer table frame inside a parent surface that already owns the
  boundary;
- it changes Cloud/WordPress ownership for visual convenience;
- it has no PC interaction evidence for a material shared-layout change.

## 12. Rollout

1. Keep `/admin/ai-resources` as the first queue reference.
2. Extract accepted patterns only after their interaction is stable.
3. Migrate one existing route or dialog at a time.
4. Keep legacy exceptions explicit and reduce them; never grow them silently.
5. Use GitHub required checks for merge authority and M4 promotion for accepted
   development-runtime evidence.

### 保存反馈与候选分层

供应商保存只弹出一次简短成功提示；自动获取目录不再追加行内测试成功。
后续引导只说明下一步操作，目录同步失败则在重试按钮旁说明，不冒充保存失败。
手动检查仅说明已经验证的阶段，不笼统称模型“就绪”。
用途候选默认显示当前目录型号；未选中的目录未确认、不可用型号折叠保留，
当前用途已选中的异常主模型和兜底保持可见并说明原因。展示分组不改变选模资格、
能力验证要求或已保存配置，不自动删除历史选择。

Model tests distinguish the requested model from the supplier-reported model; a missing report stays unknown. A token-limit response retains usage evidence even when no visible text was produced. Health cost totals expose `cost_known` and `unpriced_call_count`; missing/partial prices are not a free call, and tiny positive USD amounts remain visible.
