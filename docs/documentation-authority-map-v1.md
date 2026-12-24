# Documentation Authority Map v1

Status: active engineering standard.

Owner: repository engineering and AI development workflow.
Authority: self; referenced by `AGENTS.md` for documentation changes.

Purpose: give each major Cloud domain one short navigation contract so readers
can find the current authority, execution entry, verification evidence, and
historical records without treating every linked document as equally current.
This map is a navigation layer; it does not replace the linked contracts.

## Reading rule

Use the first applicable row as the current source of truth. Treat plans,
acceptance records, closeouts, observations, and retrospectives as evidence
unless the row explicitly names them as an active runbook or plan. When a
linked record conflicts with current source or a newer decision, re-check the
current authority and record the discrepancy instead of silently merging the
claims.

## Domain map

| Domain | Current authority | Execution / operator entry | Verification / evidence | History and pause boundary |
| --- | --- | --- | --- | --- |
| Phase 1 product scope | [Phase 1 Scope](engineering/phase-1-scope.md) | [Closed-loop runbook](engineering/phase-1-closed-loop-runbook-2026-10-19.md) | [WordPress AI loop checklist](wordpress-ai-loop-verification-checklist-2026-09-22.md) | [System simplification](engineering/system-simplification.md) and [paused capabilities](paused-capabilities/README.md) |
| Runtime and provider | [Cloud Runtime Ownership](engineering/cloud-runtime-ownership-v1.md) | [Runtime simplification](engineering/runtime-simplification.md) | [Verification commands](engineering/verification-commands.md) and current task receipts | [Provider simplification](engineering/provider-simplification.md) and [runtime history](history/engineering/2026/) |
| WordPress AI | [Cloud content-generation boundary](cloud-content-generation-boundary-v1.md) | [WordPress AI request path](wordpress-ai-request-path-map-v1.md) | [WordPress AI loop checklist](wordpress-ai-loop-verification-checklist-2026-09-22.md) and [standard text connector contract](wordpress-ai-standard-text-connector-contract-v1.md) | [WordPress AI history](history/engineering/2026/) and [capability pauses](reversible-feature-pauses-v1.md) |
| Admin and Portal | [Cloud Admin visual information architecture review standard](cloud-admin-visual-information-architecture-review-standard-v1.md) | [Admin UI delivery playbook](cloud-admin-ui-review-and-delivery-playbook-v1.md) | [PC selective verification scope](frontend-pc-scope-and-selective-verification-v1.md) | [Admin history](history/admin/2026/) and [Portal history](history/portal/2026/) |
| Commercial and entitlement | [Commercial development next stage](engineering/commercial-development-next-stage-v1.md) | [Customer trial and package policy](customer-trial-commercial-package-policy-v1.md) | [Compatibility matrix](compatibility-matrix.md) and transaction-specific receipts | [Commercial history](history/engineering/2026/) |
| Documentation lifecycle | [Repository hygiene and documentation lifecycle standard](repository-hygiene-and-documentation-lifecycle-standard-v1.md) | `pnpm run check:docs` | [Documentation reachability check](../scripts/check_doc_reachability.py) and [documentation asset check](../scripts/check_documentation_assets.py) | [History index](history/README.md) |

## Lifecycle metadata

New or materially revised documents should declare a `Status:` line near the
top. Use one of four values:

- `current` — current authority, contract, boundary, or bounded runbook;
- `plan` — approved direction, not proof of delivery;
- `history` — dated evidence or a retained negative decision;
- `draft` — proposal not authorized as current behavior.

Add `Owner:` for new documents. Add `Successor:` only when a document has been
replaced. Missing metadata in older documents is a migration backlog, not
permission to delete or rewrite them.

## History rule

Do not move or delete historical documents solely because they are old or
unreferenced by a topic map. First classify their evidence value, update
inbound links, and preserve a recovery path. A current root-level dated record
must remain explicitly listed in the `Dated Active-document Review` section of
[`docs/README.md`](README.md) until it is intentionally moved to
`docs/history/`.

## Maintenance boundary

This map should stay short. Add a row only for a durable business or engineering
domain. Add individual documents to the domain's current authority or history
index rather than expanding the top-level documentation index with another
large chronological list.
