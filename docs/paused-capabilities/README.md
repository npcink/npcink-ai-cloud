# Paused Capability Archive

These documents preserve design context for capabilities that are being removed
from the internal development implementation. They are reference material for
future AI agents and engineers, not current product entrypoints.

The current cleanup direction is:

- remove feature-specific execution code because there are no external users;
- retain generic runtime, Provider, usage, entitlement and authentication
  primitives when active paths still use them;
- do not restore a paused capability by merely reading this archive;
- any future restoration requires a new scope decision and a fresh caller/value
  review.

Documents:

- [SEO/AEO/GEO Specialist](seo-specialist.md)
- [Operations Advisor](operations-advisor.md)
- [Nightly Inspection and Site Operations](nightly-inspection-site-operations.md)
- [Media Batch, Audio and Governance](media-batch-audio-governance.md)

## 后续简化决策

- V15–26：[反馈与编辑质量](feedback-slimming.md) · [看板](plugin-observation-retirement.md) · [插件事件](plugin-event-facts.md) · [门户和用量](observation-reduction-v23.md)
- V27–38：[普通请求](runtime-request-reduction-v27.md) · [模型目录](runtime-catalog-reduction-v31.md) · [积分批次](credit-grant-reconciliation-v35.md)
- V39–42：[工具、测试与验证记录](engineering-closeout-v39.md) · [停止与重开条件](../engineering/system-simplification.md#simplification-stop)

## 内部开发批次记录

| 批次 | 当前处置 | 不能误删的边界 |
| --- | --- | --- |
| A | Cloud 运营顾问、Portal AI Insights 及专项暂停机制已从本地候选移除；Addon 不再改写官方功能开关 | 旧专项 task 仍拒绝，不能借 task_contract 绕过；Toolbox 自有暂停项没有解冻 |
| B | 巡检与站点分析执行、重试、专用诊断及三仓历史列表已删除 | 通用队列、重试、运行证据及本地站点检查 |
| C | 已删除文章朗读、音频摘要、Admin 工作台、Addon 提交、生成落盘、音频验证和专用适配器 | 历史结果投影和计量 |
| D | 已删除 Cloud 批次规划、治理审计与试算、批处理 API 和 worker、Addon 对应提交 | 单图另存、视觉 ALT、文件交付、旧数据清理；未删除 Toolbox 自身代码 |
| E | 管理 API 已切至 `/internal/admin/v1/*`，目录别名已删除 | [实际命名空间及迁移要求](../engineering/cloud-api-namespace-v1.md)；页面 URL 不变 |
| F | [移除 8 个没有产品调用的分析与重复目录接口](analytics-read-paths.md) | 用量与必要诊断 |
| G | [退役三项定时分析、一项手动快照和四条 GET](analytics-read-paths.md) | 通用健康、计量、运行回调与审计 |
| 盘点 | [管理与门户 189 条接口](admin-portal-caller-review.md) | G 批快照，后续以 H 批为准 |
| H | [移除图片来源统计与门户两条明细，复核运营和账户范围](observability-and-operations-review.md) | 保留独有诊断、共享统计、商业与安全 |
| I | [移除门户行为上报、巡检专项汇总及编辑质量路由分组](feedback-slimming.md) | 编辑采纳和保存、通用反馈、模型与配置证据 |

基线：Cloud `3a8a5449`、Addon `23e9e43`、Toolbox `8feea387`。查原始设计用
`git show <基线>:<文件>`，不要通过打开旧开关恢复。当前没有数据库删除或生产部署。

## 2026-12-21 三仓收口复核

- Cloud `3a8a5449` → `fc870922` → `ff2159aa`：第一轮 10 个文件重叠，第二轮仅两份文档重叠，已在隔离工作树快进基线并应用整合补丁。`run_lifecycle.py` 两处冲突按[停机边界](../engineering/runtime-simplification.md)处理；上游新增的 `test_worker_shutdown.py` 已改为普通任务。不能只选冲突一侧。对照两次 OpenAPI 的 261 个方法与路径，未发现差异。未比较全部请求和返回字段。
- Addon `23e9e43`：用站点方法与样例 ID 对照打包后的签名策略，15 个操作匹配；另外 8 个为目录三项、取消、修复、解析、统计和用量，不因此扩大白名单。接入交换使用独立的 `POST /portal/v1/addon-connections/exchange`。发布清单移除旧批次传输，补原生媒体传输，快速测试校验启动依赖。解压加载入口只用了钩子替身，不代表真实 WordPress 激活。
- Toolbox `8feea387`：移除文章音频、站点专项分析、巡检提交和重试四处旧 Addon 调用及专用请求组装。保留暂停前置检查，不再提示重连，不能自动改走其他模型。剩余 29 个直接调用的不同 Addon 函数名，都已在解压后的 Addon ZIP 中用钩子替身加载确认；这不验证所有参数、权限和返回值。未删除本地计划、预览、已知 ID 读取或第三方扩展。移除依赖旧传输的三条手动冒烟命令，原始夹具及边界见 Toolbox `docs/development-workflow.md` 的 Retired Cloud transport checks。
- 实际联调前重新核对三仓基线。仅在授权测试环境用草稿检查生成、拒绝、采纳、手动保存与费用；静态检查、历史记录和模拟返回不能代替联调。
