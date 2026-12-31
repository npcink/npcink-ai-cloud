# AGENTS.md — Npcink AI Cloud

Npcink 功能简化必须遵循[先归档、再移除、后验证](docs/engineering/system-simplification.md)，先提交技术归档再删实现。

完成启动检查后、动手前，先读 Toolbox 的[AI 产品核心开发原则（12 条）](https://github.com/npcink/npcink-workflow-toolbox/blob/master/docs/development-workflow.md#ai-产品核心开发原则)。
本地优先查 `npcink-workflow-toolbox/docs/development-workflow.md` 同名章节；本仓权限、冻结和发布要求不变。

> 中文：本文件约束**所有** AI 编码代理（工具无关）。人类只做验收与生产授权。先读本文件，再按需打开链接细则。

**Read this file first** before editing. Tool-agnostic. Humans accept; agents implement.

For any documentation change, also read [Documentation Authoring Standard](docs/documentation-authoring-standard-v1.md) and [Documentation Authority Map](docs/documentation-authority-map-v1.md). New or materially revised documents must follow that standard; run `pnpm run check:docs` before handoff.

## Current goal (Phase 1)

Prove the WordPress editor loop with real evidence:

`WordPress Ability → Cloud Addon → Cloud runtime → hosted model → reviewed editor adoption → bounded feedback`

Keep only usage, error, provider, and quality evidence needed for that loop.
The operator-approved 2026-10-27
[value-first development decision](docs/engineering/phase-1-scope.md#value-first-development-decision-2026-10-27)
freezes further ecosystem, workflow, adaptive-routing, analytics and platform expansion.
Prioritize title and summary value through existing WordPress workflows.
Do not duplicate or schedule new work for WordPress Content Resizing; see the
[reuse decision](docs/engineering/phase-1-scope.md#wordpress-content-resizing).
Retain existing services, security/correctness maintenance and the approved
sales/trial exception.
Details: [phase-1-scope.md](docs/engineering/phase-1-scope.md),
[README Current Focus](README.md#current-focus),
[early-product-validation-and-minimal-telemetry-standard-v1.md](docs/early-product-validation-and-minimal-telemetry-standard-v1.md),
[wordpress-ai-loop-verification-checklist-2026-09-22.md](docs/wordpress-ai-loop-verification-checklist-2026-09-22.md).

For operator-approved removals follow the [batch record](docs/paused-capabilities/README.md).
Remaining paused product entrypoints (do not re-enable via settings):
[reversible-feature-pauses-v1.md](docs/reversible-feature-pauses-v1.md),
[seo-specialist-pause-v1.md](docs/seo-specialist-pause-v1.md).

Commercial freeze (Phase 1) remains in effect outside the bounded existing-sales
exception below. Do not start new commercial features, customer notification
expansion, or broad Admin operations outside the operator-approved
[2026-11-03 bounded manual service-notice scope](docs/customer-service-notifications-v1.md).
Keep existing commercial reads and
credit/entitlement paths operational; do not delete or disable existing code.
Follow [commercial-development-next-stage-v1.md](docs/engineering/commercial-development-next-stage-v1.md).

Operator decision on 2026-10-23 permits all eligible normal accounts to buy
existing Plus/Pro monthly packages and AI credits by quantity, and to start the existing
shared 14-day Plus/Pro trial. No invitation, account-age gate, or three-user
allowlist is required. Preserve current prices and one-trial-per-customer rules.
For the 2026-12-20 simplification, follow [early-user principles](docs/engineering/early-user-growth.md): standard tiers differ only in active sites and cycle credits. Do not restore fixed bundles or duplicate official WordPress AI features.
The three-user Free validation runs separately and does not gate this rollout.
Operator approval on 2026-11-05 adds an optional public-registration switch and
email allowlist for new accounts only; existing-account access and commercial
eligibility are unchanged. See [registration access](docs/portal-registration-access-v1.md).
See the bounded rollout contract in the commercial next-stage document;
production deployment/configuration and real transaction tests remain separate
operations requiring explicit authorization.

## Follow-on (Phase 2–3)

Select follow-on work under the value-first decision above; technical loop
evidence alone does not activate the entire backlog. Maintain applicable gates
and fix core-path, safety and correctness failures. Phase 2 includes portal e2e
triage (assertion
batches through #1196 merged; screenshot baseline + residual failures need a
fresh master re-scan — see follow-on §2.1), watch the bounded auto-fail for
orphan `running` inline runs (the lease prevents lockout; the worker fails a
row after a per-run grace of at least 30 minutes), and polish Portal 502/busy
UX. Production Deploy stays human-gated.
Details: [phase-2-3-follow-on-v1.md](docs/engineering/phase-2-3-follow-on-v1.md).
Deferred orphan root-cause remains trigger-gated in
[deferred-engineering-triggers-v1.md](docs/deferred-engineering-triggers-v1.md)
Reviewed Item 8.

## Product boundary

Cloud owns hosted runtime execution, providers, usage/entitlement evidence,
health, Site Knowledge runtime/detail, artifacts, and read-only projections.

Cloud must **not** become a second WordPress control plane, ability/workflow
registry, approval/preflight/audit truth, prompt/router/preset owner, or
WordPress write owner. See [cloud-content-generation-boundary-v1.md](docs/cloud-content-generation-boundary-v1.md).

For simplification, follow the [current P0–P7 plan](docs/engineering/system-simplification.md#当前计划p0p7).
The operator confirmed the project is in development with no real users to migrate.
Check actual dependencies before removing internal contracts; this does not change cross-repo release rules, commercial and feature pauses, or authorization for shared environments and data rebuilds.
Before adding or restoring a provider integration, policy switch, route, fallback,
compatibility layer, or workflow, read the
[system simplification decisions and do-not-rebuild list](docs/engineering/simplification-decisions.md).
Record each deliberate removal and its evidence, retained boundary, trade-off,
verification and authorized restoration conditions in the same change.

Before changing the runtime request or execution path, read and update the
[runtime simplification decisions](docs/engineering/runtime-simplification.md).

Before changing provider connections, pricing or model selection, read the
[provider simplification decisions](docs/engineering/provider-simplification.md).
Record removals and changed behavior there with rationale, replacement and verification.

## 知识库、向量处理与资源预算（改动前必读）

涉及知识库索引、向量处理、单站容量或建库预算时，先读[实施计划与决策依据](docs/engineering/site-knowledge-budget-plan.md)。
先核对现有调用链，复用图片缩放、索引计量、供应商预算和容量保护，不另建向量钱包、平行账本或复杂防刷系统。
计划中的金额和容量是待验证参数，不是已生效配置；仅在真实使用证据表明有缺口时扩大范围。

## 运行观测与诊断（改动前必读）

遵守[运行观测与诊断开发规范](docs/engineering/diagnostics-development-standard-v1.md)。
Cloud 提供事实，CLI 负责只读取数，Web 供人发现异常和确认操作，本地 AI 自主分析。
已有数据能回答时，不新增分析面板、专用分析命令或固定排障流程。此规则不泛化到其他业务页。

## Cross-repo floors (最低配)

跨仓发版/联调以 [docs/compatibility-matrix.md](docs/compatibility-matrix.md) 为单一真相源；Cloud 发版须更新该表一行；不做运行时硬拒。
决策摘要见同文档「决策摘要」节（一人开发不做运行时硬拒；契约变更默认旧契约保留约 3 个 Cloud 小版本后硬切、不做长期双契约；边界 Toolbox/编排门户/Addon；联调：Cloud 走 119 + M5 隧道 `127.0.0.1:18010`，Addon/Toolbox 本机 symlink 不进 M4，纯 PHP 默认不同步 M4；有痛再完善）。

跨仓联调排障从 Cloud/门户往下时，优先用 `run_id` 关联；勿用 Toolbox/Addon 本地可读 trace（如 `web_search_*`）直接搜 Cloud（会与 Cloud 侧 `traceparent` hex/hash 对不上）。后续有痛再完善；不改 runtime/trace 代码。

## 119 共享开发服务器（当前）

用户要求“更新到 119”时，默认目标是常驻 Cloud 18010 和涉及的 WordPress 18020，
不默认另起测试站。按[日常整合分工](docs/development-validation-operating-model-v1.md#119-daily-integration)
先核对 PR、部署差异和现场；受阻时明确报告原因，不能以页面模拟代替联调或把主线身份当成安全放行。

WordPress 开发网关变更前先读[职责、现有授权及退出条件](docs/engineering/wp119-edge.md#119-开发网关职责与退出条件2026-12-24变更前归档)。比对实际挂载与主线，复用正式契约，不按功能加特例。`node tests/contract/wp119-edge.mjs` 必须同时证明原有通道可用和未授权请求被拒；离线通过不授权切换。

仅在含 `scripts/cloud119.py` 的干净工作树使用 `pnpm run dev119:sync` 查看计划，仅整合会话获准后可从与 GitHub `origin/master` 最新 SHA 一致的干净检出执行计划输出的 `--apply --plan-id <摘要>` 更新常驻服务。候选和历史目录不得更新常驻；闲置工作树不构成 119 独占理由。缺少工具不要回退到 M4。
119 迁移任务从[极简落地方案](docs/119-development-migration-v1.md)开始，不重跑历史演练。
涉及 Docker、构建或测试，先读[共享机操作指南](docs/119-rootless-development-pilot-v1.md)，获准后按指南只读复核。仅使用 `dxy` 专用 SSH 配置和 `docker --context rootless`；
不得使用管理账户、操作共享 Docker、其他项目或宿主机全局配置。
M4 已退役。仅用 [119 隔离 Ollama](docs/119-model-retirement.md) 验证连通性，不接业务路由。不要运行旧同步、晋升或复活旧栈；复核不授权部署或切换。

## Hard stops (ask a human)

- No production Deploy, host mutation, or `production` promotion unless a human
  explicitly authorizes that exact action.
- No secrets in Git, PR bodies, logs, or chat.
- No paid Provider spend solely to manufacture observation data.
- No second CMS (Typecho/Hexo/Astro) in Phase 1.
- Do not treat 119 / CI / local green as production proof.
- Do not `git reset --hard` / wipe mixed worktrees unless the human names that
  exact operation.

## Session start (minimum)

1. `git status --short --branch`
2. Read this file and [README.md](README.md)
3. Open only the seam docs for the change; route with
   `pnpm run check:changed -- --plan <expected-files...>` when useful
4. State focused module, non-goals, and verification gate before editing

Default: one session, one module. Multi-session only when the operator declares
it: [parallel-ai-collaboration-standard-v1.md](docs/parallel-ai-collaboration-standard-v1.md).
Worktrees: [single-session-worktree-lifecycle-v1.md](docs/single-session-worktree-lifecycle-v1.md).
Lanes (development / merge / release):
[development-validation-operating-model-v1.md](docs/development-validation-operating-model-v1.md).

An image security blocker is not a development freeze. Continue independent
work from current `origin/master` with local checks and separate PRs. Never
replace the shared runtime with a blocked image or bypass merge or release checks.

## Definition of Done

[docs/engineering/definition-of-done.md](docs/engineering/definition-of-done.md)

## PR contract

Required human headings (CI-enforced): **Scope**, **Boundary**, **Verification**,
**Risk**. See [docs/engineering/pr-contract.md](docs/engineering/pr-contract.md),
[docs/pr-and-dependency-update-policy.md](docs/pr-and-dependency-update-policy.md),
[`.github/pull_request_template.md`](.github/pull_request_template.md).
Prefer `pnpm run pr:publish` over ad-hoc bodies that drop headings.

## Admin 开发成本

后台以完成任务为准，能用就停。复用现有表格、表单和状态提示；无实际操作障碍或明确要求，不为美观重排、换组件、加图表或反复微调。新分析需求优先由本地 AI 通过只读 CLI 完成。必要的权限、数据正确性、错误反馈、可读性、键盘操作和验证门禁不省略。详见[按影响检查](docs/frontend-pc-scope-and-selective-verification-v1.md)。

## Admin read coverage

新增或修改 Admin 可读数据时，核对并维护[只读 CLI 覆盖规范与清单](docs/engineering/admin-cli-read-coverage-v1.md)。记录同范围 CLI 入口或明确的隔离原因；不自动扩展令牌权限。

## Verification commands

先按[风险分级选择最小有效验证](docs/engineering/verification-commands.md)，同一改动不在本地机械重复整套 CI；范围不明或高风险时扩大。

Admin 内容、版式或交互改动前，必读
[信息层级评审规范](docs/cloud-admin-visual-information-architecture-review-standard-v1.md#admin-content-priority-contract)。
先列出「常显 / 按需 / 技术证据 / 删除重复」清单；核心结论、阻塞原因、
当前范围、样本限制和高频动作不得只放 hover 或折叠内。页面说明可收起，
但不得把动态状态当说明传入标题帮助。PR 必须记录被移走内容的入口和相关
PC 浏览器证据；文档或静态契约通过不等于视觉验收。
逐页整改同时维护[落实台账](docs/admin-information-hierarchy-implementation-ledger.md)，
每条建议记录处置、入口和证据；后续改动先核对既有取舍，不能把已审查写成已整改。
新增字段、TAB、弹窗或 drawer 也须核对规范第 8–11 节的页面场景、历史功能修复约束、
来源和布局选型；既有未知/陈旧/待确认、草稿保护及暂停边界不得在视觉整理时回退。
不得恢复已去重的内容、隐藏判断事实，或以更新截图基线代替视觉审查。
表格先声明「短比较 / 记录目录 / 配置编辑」用途，按信息层级规范第 13 节核对
重复文案与逐列阅读距离；禁止为填满页面拉宽短表或全局收窄记录表。截图须覆盖
实际修改区域与相关 PC 宽度，路由扫描/空态/有数据/失败/M4/人工验收分别记账。
连续折叠与 Tab 选型按同规范第 14 节先核对任务归属；配置摘要区分已保存值和草稿，
详情关闭后仍须保留异常、待确认及草稿恢复入口。

当前项目仅做 **PC 端开发与界面验收**（公共站点、Portal、登录及 Admin）；
移动端和平板端不在当前适配/优化/验收范围。PC 窄窗口仍属 PC 范围。
前端检查按改动影响选择：纯文案/间距/列宽通常只查当前页面与相关 PC 宽度；
涉及颜色/主题才补明暗检查，交互变化查对应行为，共享变更再扩大页面矩阵。
不为局部外观调整反复跑全后台；保留已有代码、测试及强制 CI 门禁。
执行细则与旧文档范围优先级见
[PC 范围与选择检查规范](docs/frontend-pc-scope-and-selective-verification-v1.md)。

[docs/engineering/verification-commands.md](docs/engineering/verification-commands.md) —
only repository-real entry points. Prefer the narrowest gate for the seam.
Inventory governance: [engineering-command-inventory-standard-v1.md](docs/engineering-command-inventory-standard-v1.md).

## Evidence / receipts

Report local, CI, 119 candidate, merged, 119 accepted, production, and human
evidence as **separate** states. Do not collapse them.
Closeout and runbooks live under `docs/` and `docs/history/`; dated closeouts
are not automatic present truth unless an active standard names them.

## AI Production Operation Rules

Normative detail: [cloud-production-release-policy-v1.md](docs/cloud-production-release-policy-v1.md)
and [agents-session-protocol-detail.md](docs/engineering/agents-session-protocol-detail.md).

- Production source branch is `production`; development integration branch is
  `master`.
- New work branches must start from the latest `master`; never branch off an
  unmerged branch. Keep at most 1 unmerged branch per repo (exception: changes
  with zero file overlap may each branch from `master`).
- Do not directly edit production application code on the server.
- Any emergency server fix must be backported to Git before the next deploy.
- Do not commit SMTP passwords, provider keys, database credentials, internal
  tokens, SSH keys, or `.env.deploy`.
- Do not push or deploy to Gitee. Current project source control is GitHub-only.
- After changing release policy, run `pnpm run check:release-policy`.
- Never Deploy Production unless a human explicitly authorizes that exact action.

## Security review anti-false-positive checklist

When reporting security / system findings, follow this to avoid overstating risk:

1. **Label scope before severity** — each finding must say production / local-dev /
   smoke-only / default-value-only. Call **严重** only when the public surface is
   exploitable without misconfiguration theater.
2. **Compare same-repo counterexamples** — if another compose/path already binds
   loopback or uses strong secrets, treat the weak copy as debt, not “全线裸奔”.
3. **Secrets need two-step evidence** — (a) tracked in the current tree, and
   (b) present in full Git history (or `gitleaks --all`). Without (b), do not claim
   “可能泄密”. Host/IP/`root` in a public repo is **target exposure**, not key leak.
4. **Defaults ≠ live prod** — weak `config` defaults or empty `${VAR:-}` passthrough
   are misconfig footguns unless prod `env_file` / ops is shown to use them.
5. **Severity table** — **严重**: public exploit or confirmed real secret/private key
   in history; **中等**: needs LAN / misconfig / rolling window; **改进**: defense-in-depth,
   doc drift, missing non-secret keys.
6. **Tone** — if tests/prod login were not run, write “未核实”. Do not say “沦陷” /
   “裸奔” unless production entry is internet-facing and unauthenticated.
7. **Remediation scope** — by default land only **public-surface exposure** and
   **local-dev / smoke footgun** fixes (e.g. real SSH targets out of Git, bind
   loopback). Do **not** treat hardening (prod healthchecks, per-secret hash salts,
   CSP enforce, rejecting `*_API_KEY` env, Next security headers, weak-default
   startup guards, etc.) as the same default action; propose them separately and
   implement only after explicit user approval.

## Local deploy target and loopback conventions

Keep workstation UX easy without putting real SSH targets in Git:

- Real `NPCINK_CLOUD_DEPLOY_SSH_*` / domain values live in
  `.deploy-secrets/workspace-target.env.sh` (gitignored). One-time:
  copy `deploy/workspace-target.env.example` there, then keep using
  `source deploy/workspace-target.env.sh`.
- Tracked `deploy/workspace-target.env.sh` is a loader + placeholders only.
  Details: [deploy/WORKSPACE_TARGET.md](deploy/WORKSPACE_TARGET.md).
- Local `docker-compose.dev.yml` publishes Postgres/Redis/proxy on `127.0.0.1`
  only; URLs stay `http://127.0.0.1:8010`. Optional
  `NPCINK_CLOUD_DEV_POSTGRES_PASSWORD` in `.env`.
- Deploy-bundle smoke Postgres must bind loopback
  (`NPCINK_CLOUD_DEPLOY_SMOKE_POSTGRES_BIND`, default `127.0.0.1`).
- Do not commit real host IPs into docs or tracked env files; public product
  origin `https://cloud.npc.ink` in ops docs is fine. Dated `docs/history/**`
  may mention retired hosts — do not copy them into `.deploy-secrets/`.

## Detailed procedures (do not duplicate here)

Long session, 119, and gate procedures:
[docs/engineering/agents-session-protocol-detail.md](docs/engineering/agents-session-protocol-detail.md)

Docs index: [docs/README.md](docs/README.md)
