# Cloud Runtime Slimming Detail Matrix — 2026-12-21

Status: pre-removal snapshot at `3a8a5449`. See [batch record](../paused-capabilities/README.md) for subsequent changes.

This document refines the [Cloud Runtime Slimming Inventory](cloud-runtime-slimming-inventory-2026-12-21.md)
with the file-level evidence found in the isolated `master` worktree. “Remove
candidate” means feature-specific code that can be deleted after callers are
migrated; it does not authorize deletion in this document.

## Disposition legend

| Disposition | Meaning |
| --- | --- |
| Keep core | Required by the generic runtime or an active maintained path |
| Split first | File mixes removable feature code with shared infrastructure |
| Remove candidate | Feature-specific implementation with no planned active product owner |
| Caller blocker | Another controlled repository still has implementation/tests that must be migrated |
| Archive only | Preserve design/evaluation context as documentation; not runtime code |

## Cloud domain matrix

| Domain | Main files | Current role | Disposition | Reason / next action |
| --- | --- | --- | --- | --- |
| Advisor | `app/domain/advisor/__init__.py`, `availability.py`, `service.py` | Operations Advisor availability and summary service | Remove candidate | Remove service and product routes after confirming no shared diagnostic projection is used |
| Audio | `app/domain/audio_generation/__init__.py`, `artifacts.py`, `contracts.py`, `workbench.py` | Article audio contracts and artifact materialization | Split first | Artifact projection and capability probes import audio contracts; separate generic artifact code before removal |
| Cloud batch | `app/domain/cloud_batch_runtime/__init__.py`, `contracts.py`, `service.py` | Nightly inspection/batch runtime | Remove candidate | Remove product execution and retry; keep generic run lifecycle only |
| Media batch plans | `app/domain/media_batch_plans/*` | Media batch planning contracts/service | Remove candidate | No active Phase 1 owner; verify Addon/Toolbox callers |
| Media derivatives | `app/domain/media_derivatives/*` | Media upload, processing, derivative artifacts, delivery | Caller blocker | Addon and Toolbox contain transport and smoke tests; separate shared artifact lifecycle from derivative product flow |
| Media governance | `app/domain/media_governance/*` | Media governance audit contracts/service | Remove candidate | Check whether any governance-core contract is shared; otherwise remove runtime path |
| Site ops | `app/domain/site_ops_analysis/*` | Site-operations analysis contracts/service | Remove candidate | Remove analysis execution after Advisor/nightly caller scan |

## Shared Cloud files that must not be deleted blindly

### Runtime availability

`app/domain/runtime/availability.py` imports contracts from audio, cloud batch,
media batch, media derivatives, media governance and site operations. It
currently centralizes pause markers and fail-closed checks. During cleanup:

1. remove feature markers for deleted capabilities;
2. retain the generic `require_runtime_available` shape only if active runtime
   still uses it;
3. do not leave an empty “pause registry” that implies removed capabilities are
   still supported;
4. preserve a clear error for any intentionally retained compatibility path.

### Runtime service and contract validation

`app/domain/runtime/service.py` and
`app/domain/runtime/contract_validation.py` import all of the paused contract
families. These are the highest-risk Cloud files because they mix generic
execution with feature-specific dispatch. They require a dedicated split before
any domain directory is deleted.

Expected cleanup direction:

```text
runtime service:
  keep generic request -> Provider -> result/evidence path
  remove feature-specific service construction and dispatch branches

contract validation:
  keep generic operation validation
  remove specialist/nightly/audio/media-only contracts
```

### Artifact coordination and projections

The following files mix generic artifacts with paused media/audio shapes:

- `app/domain/runtime/artifact_coordination.py`
- `app/domain/media_artifacts/projection.py`
- `app/domain/image_generation/materialization.py`
- `app/domain/model_capabilities/probes.py`

They must be classified field-by-field. Keep generic artifact identity,
retention and evidence only when an active image/text path needs them. Remove
feature-only artifact types and delivery behavior with their callers.

### Observability

The following files should not be removed as part of the first feature deletion
without checking active evidence use:

- `app/domain/media_derivatives/metrics.py`
- `app/domain/observability/site_monitoring_overview.py`
- `app/api/routes/observability.py`
- `frontend/src/app/admin/usage-statistics/page.tsx`

The target is smaller evidence projection, not loss of the facts needed to
understand active runtime failures.

## Cloud route matrix

### Operations Advisor

Current `app/api/routes/service.py` endpoints:

```text
GET  /internal/service/advisor/runtime
GET  /internal/service/advisor/commercial
GET  /internal/service/advisor/routing
GET  /internal/service/advisor/site-diagnostics
GET  /internal/service/advisor/operations
GET  /internal/service/advisor/ops-summary
GET  /internal/service/advisor/ops-summary-preview
POST /internal/service/advisor/ops-summary-review
GET  /internal/service/advisor/ops-summary-history
GET  /internal/service/advisor/ops-summary-value
```

Disposition: remove candidate. Before removal, confirm whether any route is a
read-only projection needed by support. The current Admin page is
`frontend/src/app/admin/ai-advisor/page.tsx`, with related navigation,
translations and tests.

### Nightly / Site Operations

Current routes:

```text
GET /v1/runs/nightly-inspection/recent
GET /internal/service/runtime/diagnostics/nightly-inspection
```

Disposition: remove product-specific routes. Keep `/v1/runs/{run_id}` or the
active generic run read path only if it serves maintained runtime executions.

### Media derivative

Current `app/api/routes/media_derivatives.py` routes:

```text
POST /v1/runtime/media/uploads
POST /v1/runtime/media/jobs
POST /v1/runtime/media/batches
GET  /v1/runtime/media/batches/{run_id}
GET  /v1/runtime/media/artifacts/{artifact_id}/download
POST /v1/runtime/media/artifacts/{artifact_id}/delivery-ack
```

Disposition: caller blocker and split first. These routes are not safe to delete
until Addon/Toolbox transport and Toolkit Ability callers are classified.

### Audio

Current `app/api/routes/service.py` routes:

```text
POST /internal/service/admin/audio-jobs
GET  /internal/service/admin/audio-jobs/recent
GET  /internal/service/admin/audio-jobs/{run_id}
```

Disposition: remove candidate after verifying that no active Provider capability
probe or generic artifact projection depends on the audio contracts.

### Media observability

Current routes include:

```text
GET /internal/service/admin/media-observability
GET /portal/v1/sites/{site_id}/media-observability
```

Disposition: split. Keep only active shared artifact/runtime facts; remove
media-batch-specific actions, empty-state prompts and product-specific metrics.

## Cloud tests and scripts

### Remove-candidate test families

```text
tests/api/test_advisor_pause.py
tests/api/test_service_advisor_routes.py
tests/api/test_service_audio_routes.py
tests/api/test_cloud_batch_runtime.py
tests/api/test_site_ops_analysis_runtime.py
tests/api/test_media_batch_plan_runtime.py
tests/api/test_media_governance_audit_runtime.py
tests/domain/test_discoverability_pause.py
tests/domain/test_runtime_feature_pauses.py
tests/domain/test_media_derivative_processor.py
tests/domain/test_media_governance_audit.py
tests/workers/test_media_derivative_worker.py
```

These tests should not simply be deleted. For each file, decide whether it is:

- testing a removed product capability;
- testing a retained generic runtime safety rule;
- testing a shared artifact lifecycle;
- testing a compatibility error that should remain temporarily.

### Contract and smoke blockers

The following indicate cross-repository or artifact lifecycle coupling and need
explicit migration decisions:

```text
tests/contract/test_nightly_site_inspection_contract.py
tests/contract/test_media_derivative_wordpress_b4d_smoke_contract.py
tests/contract/test_media_artifact_lifecycle_coordination_contract.py
tests/contract/test_media_delivery_observability_contract.py
tests/contract/test_legacy_media_delivery_removal.py
scripts/media-derivative-wordpress-e2e-smoke.sh
scripts/media-derivative-batch-pilot-proof.sh
scripts/media-runtime-representative-corpus-proof.py
```

## Cross-repository matrix

### Cloud Addon — caller blocker

| File family | Likely role | Decision needed |
| --- | --- | --- |
| `includes/class-cloud-media-derivative-transport.php` | Cloud media derivative transport | Remove or migrate to no-op/archive after Toolbox callers are removed |
| `includes/class-cloud-media-batch-transport.php` | Cloud media batch transport | Remove with batch plans; verify no maintained caller |
| `includes/class-cloud-media-governance-validation.php` | Media governance validation | Remove if governance contract is not active |
| `includes/class-cloud-media-artifact-verification.php` | Artifact verification | Split shared artifact verification from derivative-only fields |
| `includes/class-cloud-discoverability-pause.php` | Specialist pause guard | Remove after specialist callers are removed |
| `includes/class-cloud-runtime-client.php` | Generic Cloud transport | Keep and remove only obsolete methods |
| `includes/class-cloud-runtime-request-guards.php` | Request boundary | Keep generic guards; delete feature-only guards |
| `includes/class-cloud-wordpress-ai-text-model.php` | WordPress AI text connector | Keep and converge on generic `text_generation` |
| `includes/class-cloud-wordpress-ai-image-model.php` | WordPress AI image connector | Keep only supported image path; remove paused editing branches |
| `tests/behavior-feature-pauses.php` | Pause contract tests | Replace with tests for removed/unsupported contract only where needed |
| `tests/behavior-media-*.php` | Media transport tests | Delete or migrate with the Cloud media route decision |

### Workflow Toolbox — caller blocker

High-risk implementation families:

```text
includes/Provider_Nightly_Inspection_Service.php
includes/Provider_Article_Audio_Service.php
includes/Media_Optimization_Batches.php
includes/Rest_Nightly_Inspection_Bridges.php
includes/Rest_Media_Derivative_Previews.php
includes/Admin_Page_Site_Ops_Panel.php
modules/local-automation-runtime/src/NightlyInspection/*
```

High-risk tests/smokes:

```text
tests/smoke-nightly-inspection-*
tests/smoke-media-derivative-*
tests/smoke-audio-cloud-addon-transport.php
tests/smoke-site-ops-*.mjs
tests/media-optimization-batches-behavior.php
```

Disposition: caller blocker. These should be migrated or removed in a
coordinated Toolbox/Add-on/Cloud slice, not by deleting Cloud routes first.

### Abilities Toolkit — possible Ability owner, not automatically removable

Relevant families:

```text
includes/Packages/Read_Traits/Article_Audio_Read_Methods.php
includes/Packages/Read_Definitions/Media_Governance_Read_Definitions.php
includes/Packages/Write_Traits/Cloud_Media_*_Methods.php
includes/Support/Cloud_Derivative_Artifact.php
```

These may be Ability definitions and WordPress write ownership rather than
Cloud implementation. First determine whether they are still registered or
whether they are historical package traits.

### Client Adapter and Governance Core

`npcink-ai-client-adapter` contains execution profile and media replacement
references. `npcink-governance-core` contains proposal/approval and media
replacement contracts. Neither should be deleted as part of Cloud-only cleanup
unless a direct active dependency is demonstrated.

### Eval Lab

`npcink-eval-lab/nightly-inspection/*` is offline evaluation tooling. Treat it
as historical evaluation evidence. It is not a Cloud runtime caller, but its
README/data-contract references should be marked archived if the capability is
retired.

## Proposed deletion batches after this matrix

1. **Batch A — Specialist and Advisor**: Cloud routes/services/Admin page,
   coordinated Addon guards and Toolbox/Cloud Advisor references.
2. **Batch B — Nightly/Site Operations**: Cloud batch/site-ops execution,
   schedulers, retry/repair, Toolbox bridges and relevant tests.
3. **Batch C — Audio**: audio jobs, audio-specific artifacts/probes and Toolbox
   article-audio transport; preserve generic Provider capability machinery only
   if still used.
4. **Batch D — Media batch/governance**: media batch/derivative product paths,
   Addon transport, Toolbox media batches and Toolkit references; split shared
   artifacts first.
5. **Batch E — Namespace cleanup**: canonicalize catalog/runtime/admin API paths
   after all controlled callers are migrated.

No batch is ready for deletion based on this matrix alone. Each batch needs a
caller migration map, a focused test plan and an explicit closeout receipt.
