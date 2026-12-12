# Verification Commands (Cloud)

Status: active command pointer. Only lists entry points that exist in this
repository’s `package.json`, `Makefile`, or named scripts. Prefer the narrowest
gate for the changed seam.

If a command’s environment is unclear, open its `owner_doc` via
[engineering-command-inventory-standard-v1.md](../engineering-command-inventory-standard-v1.md)
and `config/engineering-command-inventory-v1.json`. Do not invent aliases.

## Routine local verification

```bash
pnpm run check:changed
```

Add `-- --plan` to preview the selected gates or `-- --doctor` to check local
prerequisites. Use the commands below directly only when a plan, runbook, or
specific verification need calls for them. Browser and M4 follow-up is reported
separately; this command does not publish or mutate a shared environment.

Implementation: `scripts/check_changed.py` (also uses
`config/ai-development-validation-rules-v1.json`).

## Specialized local gates (real scripts)

| Intent | Command | Notes |
| --- | --- | --- |
| Fast contract + domain | `pnpm run check:fast` | Docker compose `test:contract` + `test:domain` |
| API / perimeter | `pnpm run check:seam` | `test:api` then `check:perimeter` |
| Perimeter only | `pnpm run check:perimeter` | `make perimeter` |
| Anti-drift | `pnpm run check:anti-drift` | Node scripts under `scripts/` |
| Local verification wrapper | `pnpm run verify:local` | Retained for existing callers; ordinary mode delegates to the same router, and named modes have separate runbooks |
| Doc links | `pnpm run check:doc-reachability` | `scripts/check_doc_reachability.py` |
| PR body contract tests | `pnpm run test:pr-body-contract` | `scripts/test-pr-body-contract.py` |
| Release policy check | `pnpm run check:release-policy` | `scripts/check-release-policy.sh` |
| Frontend typecheck | `pnpm run frontend:type-check` | frontend `tsc` |
| Frontend unit (vitest) | `pnpm --dir frontend run test:unit` | requires frontend deps |
| Worktree inventory | `pnpm run worktree:audit` | read-only |

Python lint/type via Docker: `pnpm run lint` (ruff + mypy through compose).

## Isolated historical browser channels

For pending/complete installation, retained metadata, and optional mobile
observation, use [the isolated channel runbook](isolated-excluded-playwright-channels.md).
The local Mock login POST is explicit; no real installation or Provider is used.
Mobile remains outside PC acceptance, and a snapshot mismatch remains a failure.

```bash
pnpm --dir frontend run test:e2e:isolated-channels
node scripts/test-cloud-isolated-channel-guard.cjs
```

## Admin UI (only when Admin surfaces change)

Apply [PC scope and selective verification](../frontend-pc-scope-and-selective-verification-v1.md)
before choosing browser coverage. Current development/acceptance is PC only;
theme and interaction checks follow impact. These commands have different scopes:

Focused target-route browser check (customer-directory example):

```bash
pnpm --dir frontend run test:e2e tests/e2e/admin-accounts-queue-v2.spec.ts
```

Governed structural/type/lint gate (including the existing publish requirement):

```bash
pnpm run check:admin-ui
```

Complete registered cross-route visual matrix, when shared impact or the
stage/PR policy requires it; not a per-edit default:

```bash
pnpm run check:admin-ui:visual
```

## Publish / production (authorization required)

```bash
pnpm run pr:publish -- --title "<title>" --body-file <path>
pnpm run production:release:preflight -- --sha <production-sha>
```

Production Deploy remains a separate human-approved workflow. See
[cloud-production-release-policy-v1.md](../cloud-production-release-policy-v1.md)
and [deploy/RELEASE_CHECKLIST.md](../../deploy/RELEASE_CHECKLIST.md).

## WordPress editor readiness (when that seam changes)

```bash
pnpm run wordpress:editor:readiness -- --json
```

Follow [wordpress-editor-readiness-runbook-v1.md](../wordpress-editor-readiness-runbook-v1.md).
Do not treat readiness alone as adoption-quality proof.

## TODO / look elsewhere

- Full M4 preview and slot procedures: root
  [agents-session-protocol-detail.md](agents-session-protocol-detail.md) and
  [m4-preview-ai-development-standard-v1.md](../m4-preview-ai-development-standard-v1.md)
- Cross-repo matrix: owned by Workflow Toolbox (`composer quality:matrix`); not
  duplicated here
- Live-site / production smoke scripts under `scripts/live-site-*.py` and
  `deploy/*smoke*`: use only with explicit targets and secrets; not default
  Phase 1 agent work
