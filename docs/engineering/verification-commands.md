# Verification Commands (Cloud)

Status: active command pointer. Only lists entry points that exist in this
repository’s `package.json`, `Makefile`, or named scripts. Prefer the narrowest
gate for the changed seam.

If a command’s environment is unclear, open its `owner_doc` via
[engineering-command-inventory-standard-v1.md](../engineering-command-inventory-standard-v1.md)
and `config/engineering-command-inventory-v1.json`. Do not invent aliases.

## 按影响验证，避免重复交付成本

业务复杂度决定实现，实际风险决定验证范围。临时分析优先让本地 AI 通过只读 CLI 完成；无需改代码时不启动开发验收。先看变更计划，选能发现本次回归的最小检查。沿用[现有分级](../ai-development-validation-tiers-v1.md)，不另建一套等级。下列时间是本地反馈目标，不是超时跳过条件，也不是 CI 耗时承诺。

| 风险 | 本地默认检查 | 反馈目标 |
| --- | --- | --- |
| 文档说明 | 差异与相关链接；先排除可执行指令和契约变化 | 10 秒 |
| L0 局部外观 | 相关静态检查、受影响 PC 页面与宽度 | 30 秒 |
| L1 独立页面、只读交互 | 相关单测与页面行为，含错误和空状态 | 1–3 分钟 |
| L2 共享组件、跨模块接口 | 受影响消费者与集成测试；范围不明扩大检查 | 3–8 分钟 |
| L2 权限、凭据、费用、数据写入、发布 | 保留相关风险门禁和授权 | 不限时 |

一次连贯变更集中验证，不逐项叠加整套流程。相同版本已有可信结果时，不为凑数在本地复制 CI；不同环境、真实数据和人工验收不能互相代替。前端细则见 [PC 选择检查](../frontend-pc-scope-and-selective-verification-v1.md)。保留快速单测和真实缺陷回归。新增长期检查须说明能捕获什么、为何现有检查不足；移除前核实替代覆盖。优化慢路径先看实际步骤耗时，再考虑缓存或并行，不新建测试平台。不得绕过 required checks 或生产门禁。

### Vector-fast lane boundary

`pnpm run check:vector-fast` is a narrow, reproducible internal-development
feedback lane for the vector/native Site Knowledge seam. It covers the focused
article, media, runtime, metrics, backend, and native Zilliz tests listed in
`scripts/check-vector-fast.sh`, plus Ruff on the touched vector files. It is
not a required-backend replacement, does not authorize deployment or external
provider calls, and does not replace full coverage of high-risk
`app/core/config.py` or `app/domain/runtime/service.py` changes. The existing
full backend shards remain the release/merge gate.

## 模型开发验证：联通与效果分开

- 分支逻辑、权限、费用和错误路径先用离线测试。需要证明真实文本推理时，获准后用 [119 隔离验证](../119-ollama-smoke.md)；不要为了联通调用付费模型。小模型不承担效果验收，任务完成度另用获授权的目标模型和真实工作流验证。
- 单次选择不改共享默认路由。使用合成内容、明确零价、单次尝试、无付费回退，保留权限、数据和写入边界。验证时同时检查成功、停机失败和资源释放。遇锁忙或资源不足就停，不能改门禁、抢占其他会话或新增常驻依赖。
- 记录实际源码、镜像及覆盖范围。固定镜像只证明对应版本；模拟响应、真实推理、编辑器采用、人工验收及生产发布不得相互替代。

## Routine local verification

```bash
pnpm run check:changed
```

Add `-- --plan` to preview the selected gates or `-- --doctor` to check local
prerequisites. Use the commands below directly only when a plan, runbook, or
specific verification need calls for them. Browser and 119 follow-up is reported
separately; this command does not publish or mutate a shared environment.

Implementation: `scripts/check_changed.py` (also uses
`config/ai-development-validation-rules-v1.json`).

## Specialized local gates (real scripts)

| Intent | Command | Notes |
| --- | --- | --- |
| Fast contract + domain | `pnpm run check:fast` | Docker compose `test:contract` + `test:domain` |
| Vector/native Site Knowledge fast lane | `pnpm run check:vector-fast` | Internal-development feedback only: focused vector/native tests plus Ruff. It does not replace the required full backend gate or high-risk `app/core/config.py` / runtime-service coverage. |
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

- Shared preview: [119 commands and authorization](../119-development-migration-v1.md)
- Cross-repo matrix: owned by Workflow Toolbox (`composer quality:matrix`); not
  duplicated here
- Live-site / production smoke scripts under `scripts/live-site-*.py` and
  `deploy/*smoke*`: use only with explicit targets and secrets; not default
  Phase 1 agent work
