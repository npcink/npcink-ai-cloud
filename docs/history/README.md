# Historical Evidence Index

Status: active historical navigation index; not product, runtime, release, or
production authority.

Purpose: keep dated evidence searchable without mixing it with current Cloud
boundaries, engineering standards, runbooks, and plans in the `docs/` root.

## Collections

- [Profile 合同迁移发布前回归交接（2027-01-02）](engineering/2027/pre-release-profile-contract-regression-handoff-2027-01-02.md) — 统一文本/视觉运行边界后的本地回归证据、限制和下一步。
- [工程整改复盘（2026-09-22）](engineering-remediation-retrospective-2026-09-22.md)
  — 12 个整改 PR 的经验：子会话实现+主会话发布模式、fail-closed 翻转扫全
  消费面、CI 车道不收窄廉价检查、工作树覆盖事故与确定性重放、契约体系两次
  实战拦截。

- [运行诊断与编辑器推荐验收（2026-09-21）](trials/2026/diagnostics-and-editor-acceptance-2026-09-21.md)
  — 当前诊断页浏览器证据、编辑器请求超时与旧验收命令误报问题。

- [运行与观测开发复盘与试用交接（2026-09-11）](admin/2026/runtime-observation-closeout-2026-09-11.md)
  — 页面定位、插件上报接通、部署与浏览器证据、历史问题处理边界。

- [Admin CLI 与运行观测收尾复盘（2026-12-14）](admin/2026/admin-cli-observability-closeout-2026-12-14.md)
  — 历史问题处置、Web 与 AI 分工、验收和清理边界。
- [Admin acceptance evidence](admin/2026/) - dated route and interaction
  acceptance records, grouped by delivery phase.
- [Portal evidence](portal/2026/) - dated Portal implementation histories,
  closeouts, and workspace retrospectives.
- [Media evidence](media/2026/) - dated site-media recognition and
  recommendation implementation closeouts, acceptance evidence, and lessons.
- [Production evidence](production/2026/) - dated release audits, closeouts,
  and development retrospectives that do not authorize future deployment.
- [Repository hygiene evidence](repository-hygiene/2026/) - dated cleanup,
  worktree consolidation, preservation, and rollback records from 2026.
- [Refactor evidence](refactor/2026/) - dated P5 engineering closeouts,
  acceptance records, and expired exceptions from 2026.
- [M4 preview evidence](m4/2026/) - dated M4 preview transfer, routing,
  and package-cache validation records.
- [Cloud 复杂度治理收尾与复盘（2026-12-14）](engineering/2026/cloud-simplification-closeout-2026-12-14.md)
  — 审计项对账、完成与延后边界，以及下一轮的启动条件。
- [Engineering development evidence](engineering/2026/) - dated
  engineering retrospectives, closeouts, and session syntheses migrated
  from the `docs/` root on 2026-09-22.
  The latest WordPress AI unified text-routing gate is [recorded here](engineering/2026/wordpress-ai-unified-text-routing-gate-2026-12-11.md).
  The M4 read-only Text route inspection and zero-cost local qualification are [recorded here](engineering/2026/wordpress-ai-text-route-qualification-m4-readonly-2026-12-11.md).
  The minimal WordPress Ability text/vision/fallback loop closeout is [recorded here](engineering/2026/wordpress-ai-minimal-loop-closeout-2026-12-11.md).
- [Trial and rehearsal evidence](trials/2026/) - dated external-trial,
  live-site, Nightly Inspection, and real-site rehearsal records from 2026.

Historical records preserve the revision, environment, commands, decisions,
and limitations observed at their stated date. Before acting, return to the
[current documentation index](../README.md) and recheck current source, active
standards, open pull requests, worktrees, runtime state, and operator authority.

Moving a record here does not weaken its evidence value and does not authorize
repeating its cleanup candidate list. Active ADRs, migrations, negative guards,
boundaries, standards, and runbooks remain outside this history namespace.
