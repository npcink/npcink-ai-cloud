# Admin、模型接入、审计与 Portal 四批交付收尾（2026-12-03）

这是 2026-12-03（北京时间）的历史索引。四个任务的源码均通过各自六项必需 CI 后合入 `master`，
对应的本地任务分支、GitHub 分支和任务 worktree 均已移除。历史问题并未全部解决；本批未部署生产，
本记录也不授权部署、真实交易或生产数据变更。接续前以实际 Git 引用、PR、工单和环境回执为准。

## 合并与验收

| 交付 | GitHub `master` | 实际验证及其边界 |
| --- | --- | --- |
| Admin 客户与套餐 | [#1472](https://github.com/npcink/npcink-ai-cloud/pull/1472) · `95a82888` | A-03 额度、A-01 临期、A-02 初始化。早期 PC 回归 21/24，三条在未修改的 `master` 也复现，本批未修；后续 M4 的 7 项定向浏览器检查通过，并有合并版 [M4 签收](https://github.com/npcink/npcink-ai-cloud/pull/1472#issuecomment-7373884096)。两次测试范围不同，不能把 21/24 改记为全过。 |
| 模型接入与运行一致性 | [#1473](https://github.com/npcink/npcink-ai-cloud/pull/1473) · `c53769f6` | 重复启用 Provider ID、不兼容 Key 更换和运行候选筛选已修；隔离 PostgreSQL 并发通过。隔离 Cloud 数据用真实 M4 本地 Ollama 验证：不兼容 Key 被拒前后，两次签名标题请求都命中原模型且未回退。[合并版 M4 签收及冒烟](https://github.com/npcink/npcink-ai-cloud/pull/1473#issuecomment-7374540225)不代表真实 WordPress 草稿操作、真人采纳或生产历史数据已盘点。 |
| 12 月审计修复 | [#1468](https://github.com/npcink/npcink-ai-cloud/pull/1468) · `f8700e9a` | S-01、S-02、S-04 已修。M4 复验发现并修复正常隧道的开发入口回归；验证 Admin／Portal 入口、响应头及 `/open` 查询参数保留，并记录[合并版 M4 签收](https://github.com/npcink/npcink-ai-cloud/pull/1468#issuecomment-7374180660)。不代表生产路径实测。 |
| Portal PC 走查 | [#1470](https://github.com/npcink/npcink-ai-cloud/pull/1470) · `bd8956cd` | 11 项模拟数据浏览器用例验证 M4 候选，合并树与受测候选一致。U-06／U-07 按原设计保留，U-08 由 #1468 验证。本 PR 未单独切换合并版 M4；后续 #1473 的合并版包含本 PR 并通过 Portal 冒烟，不等于重跑 11 项或真实邮件、交易验收。见 [#1470 收尾回执](https://github.com/npcink/npcink-ai-cloud/pull/1470#issuecomment-7368357662)。 |

## 未完事项与接续条件

| 范围 | 保留结论与下次复核点 |
| --- | --- |
| Admin／模型历史项 | A-04～A-08 暂缓；三个既有 PC 失败（两条额度对话框读回时序、一条订阅明细下钻）在对应页面维护时用干净基线重跑。生产历史 Provider ID 重复未盘点；有具体异常或获准的生产只读核查窗口时，再按运维手册确认，不按候选夹具推断或改写历史数据。 |
| WordPress 编辑器 | 既有一次真人标题采纳、保存并回读是历史样本；本批没有新增自然样本，未签收 Phase 1。接续正常写稿时按实际版本和 `run_id` 对证，分别记录生成、采纳、保存回读与使用反馈；不为凑样本发起付费请求。见[编辑器闭环清单](../../../wordpress-ai-loop-verification-checklist-2026-09-22.md)。 |
| 12 月外部审计 | S-03 CSP 强化延后，P-01 等生产模式构建的实测数据；该审计的 U-01 移动端不在当前 PC 范围，U-02 和 Portal 导航文档偏差未处理。此处 U 编号不同于 #1470；相应维护重新获准时，用当前版本证据重新定范围。 |
| 11 月 R01–R28 | [#1457](https://github.com/npcink/npcink-ai-cloud/pull/1457) 已关闭，未整包合并；WordPress 只读探测、编辑器输出保真、支付宝回调分类、Portal QQ 返回目标分别经 [#1461](https://github.com/npcink/npcink-ai-cloud/pull/1461)、[#1462](https://github.com/npcink/npcink-ai-cloud/pull/1462)、[#1463](https://github.com/npcink/npcink-ai-cloud/pull/1463)、[#1464](https://github.com/npcink/npcink-ai-cloud/pull/1464) 合入。Cookie 删除属性、旧邮箱通知、OAuth 凭证消费时序未纳入，待当前版本有独立证据再处置；真实支付、退款、QQ 回调及编辑器业务验收在获准的场景中验证。 |
| 生产公开接口 503 | [#1469](https://github.com/npcink/npcink-ai-cloud/issues/1469) 在本次收尾时仍开放，不阻塞本批开发。等获准的生产发布窗口及数据库启用后，按同一运行版本复查存活、公开套餐、合规和聚合健康；沿用该工单，不把 M4 结果当作生产恢复。 |

## 开发经验与保留边界

- **用现有规范承接经验。** [Admin 落实台账](../../../admin-information-hierarchy-implementation-ledger.md)
  区分正常用满、实际告警和未知；[模型连接运维手册](../../../provider-connection-production-runbook-2026-06-30.md#model-onboarding-change-verification-non-production)
  把并发、凭据替换、模型命中和 `run_id` 对证分开。
- **按真实入口验证，不扩大环境权限。** [M4 预览手册](../../../m4-preview-development-v1.md)与
  [前端开发指南](../../../../frontend/DEVELOPMENT.md)记录两套允许名单独立配置；
  [Portal UI 规范](../../../portal-ui-spec.md#8x-失败空态与未知)及[走查复盘](../../portal/2026/portal-pc-walk-followup-2026-12-03.md)
  区分未知、空态和读取失败，验证入口、键盘操作和恢复路径，而不是只看截图。
- **清理前先证明归属和成果保全。** 按[工作树生命周期](../../../single-session-worktree-lifecycle-v1.md)
  只退休已合并且无独有交付的任务资源。原主检出的未提交内容、M4 运维检出和其他任务不在清理范围。
  `review/r01-r28-fixes-20261125` 的本地与远端分支及锁定工作树特意保留；其
  [审计交接复盘（历史提交 `b5ed8427`）](https://github.com/npcink/npcink-ai-cloud/blob/b5ed8427d21c9ee0dc7893858f2f7e8c19707d8a/docs/history/engineering/2026/r01-r28-audit-remediation-handoff-2026-11-26.md)
  总结外部审计如何复证、如何分开夹具和真实支付，以及如何保留失败回执。该复盘不在 `master`，
  其中较早的 PR 状态是当日快照；不因四个任务已退休而删除它，也不把私有原始回执纳入 Git。
