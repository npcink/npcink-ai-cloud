# Cloud Runtime Slimming Inventory — 2026-12-21

Status: pre-removal snapshot at `3a8a5449`. See [batch record](../paused-capabilities/README.md) for subsequent changes.

Scope: Phase 1 internal development cleanup for `npcink-ai-cloud`. The current
worktree is a clean isolated worktree based on `master`; the original dirty
worktree is not part of this change.

## Decision context

There are no external users or production compatibility commitments for the
paused development capabilities. The approved direction is therefore:

- remove paused capability implementation code after caller verification;
- preserve useful design history and recovery context as technical documents;
- keep shared runtime, Provider, usage, entitlement, authentication, run and
  artifact primitives when they serve active paths;
- make WordPress AI / Ability responsible for editor task semantics;
- keep Cloud responsible for generic model execution and bounded evidence.

This document is an inventory, not permission to delete code outside the
approved scope. It records the evidence to use in the next implementation
steps.

## Target ownership

| Concern | Owner | Cloud treatment |
| --- | --- | --- |
| Editor button, task name, prompt, schema and final save | WordPress AI / Ability | Do not recreate as Cloud product features |
| Site connection and request relay | Cloud Addon | Cloud accepts the bounded runtime contract |
| Generic model execution | Cloud Runtime | Keep `/v1/runtime/resolve` and `/v1/runtime/execute` |
| Provider account and model availability | Cloud Provider Gateway | Keep, but avoid adaptive-routing expansion |
| Usage, entitlement, run and provider-call evidence | Cloud | Keep for the Phase 1 loop |
| Paused specialist/advisor/nightly/media product behavior | No active owner | Remove implementation after caller scan; document history |
| Final WordPress content write | WordPress | Must not move into Cloud |

## Cloud inventory

### Core paths to keep

- `app/api/routes/runtime.py` — generic runtime resolve/execute boundary.
- `app/api/routes/catalog.py` — consumer-facing model catalog boundary.
- `app/api/routes/runs.py` — run/result reads needed by maintained runtime paths.
- `app/api/routes/entitlements.py` — usage and entitlement checks.
- `app/api/routes/agent_feedback.py` — bounded quality feedback boundary.
- Provider adapters and catalog services used by active text/image execution.
- Site authentication, idempotency, quota and common evidence services.

### Paused or candidate-for-removal domains

| Domain | Current evidence | Initial disposition |
| --- | --- | --- |
| SEO/AEO/GEO specialist | `tests/domain/test_discoverability_pause.py`, pause docs, runtime contract guards | Remove specialist execution paths; retain design note and generic runtime |
| Operations Advisor | `app/domain/advisor/*`, `/internal/service/advisor/*`, `frontend/src/app/admin/ai-advisor` | Remove execution, write/review flow and page unless a shared diagnostic primitive is found |
| Nightly inspection / site operations | `app/domain/cloud_batch_runtime/*`, `app/domain/site_ops_analysis/*`, `/v1/runs/nightly-inspection/recent`, diagnostic route | Remove product execution and retry paths; retain only shared run primitives |
| Article audio | `app/domain/audio_generation/*`, admin audio routes, provider speech capability | Remove product execution path; keep provider abstraction only if active image/text paths use it |
| Media derivative batch | `app/domain/media_derivatives/*`, `app/domain/media_batch_plans/*`, `/v1/runtime/media/*` | Remove batch/product execution after Addon and Toolkit caller migration |
| Media governance audit | `app/domain/media_governance/*`, related tests and runtime contracts | Remove product path unless the inventory proves a shared read-only safety primitive |
| Broad media observability | Admin/Portal media observability projections | Retain only if it reports active shared artifact/runtime facts; remove feature-specific empty-state/actions |

## Route inventory

Current route families observed in `app/api/routes`:

- `/v1/runtime` — active generic runtime boundary plus media-specific routes that
  need to be separated during cleanup.
- `/v1/catalog` — active consumer model catalog.
- `/v1/runs` — active run reads mixed with nightly inspection history.
- `/v1/entitlements` — active entitlement boundary.
- `/v1/observability` — retain only evidence needed by active runtime and support.
- `/internal/service` — internal service and Admin projection boundary; currently
  also contains Advisor, audio and other legacy product routes.
- `/portal/v1` — customer surface; remove paused product actions, not the whole
  Portal.

The `admin_model_tests` router is mounted into the internal service router. The
frontend page paths such as `/admin/runtime-profiles` are UI routes and should
not be confused with cross-repository `/v1/*` contracts.

## Cross-repository caller scan

The scan found implementation or test references outside Cloud. They are not
proof of active product use; they are migration blockers to verify before
removal.

### `npcink-cloud-addon`

Relevant implementation/test families include:

- `class-cloud-media-derivative-transport.php`
- `class-cloud-media-batch-transport.php`
- `class-cloud-discoverability-pause.php`
- `class-cloud-runtime-client.php`
- `class-cloud-runtime-request-guards.php`
- `behavior-media-derivative.php`
- `behavior-media-batch-transport.php`
- `behavior-media-governance.php`
- `behavior-feature-pauses.php`
- `behavior-wordpress-ai-connector-runtime.php`

The Addon README also documents nightly inspection submit/read/retry and media
transport methods. These callers must be classified as maintained generic
transport, removable paused transport, or documentation-only before Cloud code
is deleted.

### `npcink-workflow-toolbox`

The scan found active-looking implementation and test families for:

- Nightly Inspection modules and Cloud batch result merging.
- Site Operations panels and browser smoke tests.
- Article Audio service/playback.
- Media derivative and media optimization batches.
- Media governance and conversion-review contracts.
- Provider client and REST bridges.

This is the largest cross-repository cleanup surface and should be handled only
after a named caller matrix is produced.

### `npcink-abilities-toolkit`

The scan found media, article audio, media governance and Cloud media write/read
traits. These may be ability definitions rather than Cloud callers, but they
must be checked so the Cloud cleanup does not leave stale Ability registration
or broken package references.

### `npcink-ai-client-adapter`

The scan found media replacement plan and execution profile references. It is
not currently a primary Cloud paused-feature caller based on the initial scan,
but the relevant contracts should be checked before changing shared names.

### `npcink-governance-core`

The scan found media replacement and proposal/approval contracts. These are
potentially shared governance primitives, not automatically removable paused
Cloud code. They remain out of the first deletion batch unless a direct Cloud
caller is demonstrated.

### `npcink-eval-lab`

Nightly inspection evaluation exporters and judges exist. They should be
preserved as historical/offline evaluation evidence or explicitly archived;
they are not Cloud runtime implementation by themselves.

## API namespace direction

The target direction is:

```text
Cross-repository runtime contract:
  /v1/runtime/*
  /v1/catalog/*
  /v1/runs/*
  /v1/entitlements/*
  /v1/agent-feedback/*

Cloud internal operator API:
  /internal/admin/v1/*

Browser pages:
  /admin/*
  /portal/*
```

This is a direction for a later compatibility slice, not an immediate route
rename. The next implementation step must identify callers of duplicate or
legacy names such as `platform-models` before removing aliases.

## Detailed file and caller matrix

See the [Cloud Runtime Slimming Detail Matrix — 2026-12-21](cloud-runtime-slimming-detail-matrix-2026-12-21.md) for the file-level routes, imports, tests and cross-repository blockers.

## Required next inventory before code deletion

1. Produce an exact file and symbol matrix for each paused domain.
2. Identify cross-repository callers that execute, read, retry or only document
   the paused capability.
3. Separate shared primitives from feature-specific implementations.
4. Decide which historical data needs to remain readable during internal
   development.
5. Update the affected compatibility and contract documents before deletion.

## Verification boundary

This inventory does not prove that any current source is deployed, accepted in
M4, or production-ready. It is based on the clean `master` snapshot used by the
isolated planning worktree and read-only source scans.
