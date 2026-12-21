# V19 预审：哪些 WordPress 插件事件值得发给 Cloud？

**只读调查，尚未移除。** Cloud `93890d83`，Addon `607e20e`，Toolkit `801bae7`，Governance `8599113`，Adapter `4204370`，Toolbox `5950f6d6`。这是源码快照，不是实际站点流量或启用状态。实施前在各仓核对最新基线，先提交退役说明，再删实现。

## 原实现

Addon `includes/class-cloud-observability-collector.php` 注册 `npcink_observability_event` 和 Toolkit、Core、Adapter 三个具名动作。`capture_event` 和 `persist_pending_events` 在接收和持久化时分别检查监测授权。关停时不再沉淀待上报数据。`flush_buffer` 先检查连接验证和监测开关，按批读取队列，追加具有稳定小时身份的 `addon.monitoring.state_projected`，由签名客户端发送。即使没有其他活动，批次仍可投影开关状态；关闭投影和独立 Agent 反馈不是普通行为事件。

Cloud `plugin_events.py` 接收元数据并去重。`plugin_event_history.py` 用接收时间、站点、插件、状态和类别分页。`cli_events.py` 提供受限的只读事件；`feedback_status/service.py` 区分状态投影和其他上报。门户通过 `site_monitoring_overview.py` 直接取站点汇总，未经过 Addon 的 GET 包装器。不要根据旧看板截图恢复数据分析。

## 来源与建议

| 生产者 | 样例与取舍 | 实施前须证明 |
| --- | --- | --- |
| Toolkit `includes/Registry/Ability_Registrar.php` | `abilities.catalog.changed`、成功回调和重复注册主要是本地生命周期。优先停止向 Cloud 转发普通成功行为。`abilities.callback.denied` 是本地权限拒绝，不能直接算作 Cloud 故障。 | 注册和实际回调、权限拒绝与 WP_Error 返回不变；检查目录变化告警及本地监听者。 |
| Governance `includes/Rest/Proposals_Controller.php` | 提案、批准、拒绝、预检、执行回执属于 WordPress 治理。部分预检拒绝是 warning，不是服务错误。优先移除云端镜像而非本地审计。 | 保留本地审批、审计和写入边界，不改变授权。 |
| Adapter `includes/Rest/Controller.php`、`includes/Plugin.php` | 区分配对、读取、提案动作与实际派发失败。只保留可证明影响 Cloud 连接且未被现有运行覆盖的必要故障。 | 先找未到达 Cloud 的故障样本，不能把任意 Adapter 错误当 Cloud 故障；不用正文或请求体补证据。 |
| Addon `includes/class-cloud-runtime-client.php` | `get_observability_summary` 仅查到方法和端点策略，未见产品调用。候选成对退役 GET `/v1/observability/plugin-summary` 和客户端声明。 | 核对外部调用契约及跨仓测试；不连带删除门户调用的共享服务或 POST。 |

## 首要阻塞：错误率分母

`PluginObservabilityService.get_summary` 目前用窗口内所有收到的事件作分母，`error` / `failed` 作分子，并参与门户健康计算。仅上传失败、保留旧公式会造成误报。例如同一组 99 次成功与 1 次失败，若只发送失败，忽略其他事件时报告比例会从 1% 变成 100%，实际情况没有改变。状态同步也不等于业务尝试次数。

因此先把连接状态、收到的失败数与可计算的失败率分开。分母未知时只说“收到 N 条异常”，不要给成功率，不把主动关闭、无流量或未知说成中断。然后在 Addon 收集边界做减法，先不删其他插件对本地监听者发布的动作；确认不再有消费者才删专用发射代码。必须验证：正常开关和中途撤回、签名与去重、失败重试、不丢历史队列、跨站隔离、错误无运行编号、技术验证分流、门户健康不误报、独立 Agent 反馈。分仓回退，不自动重放。只有可复现缺口和明确决策用途才重开。

## 已复现：改变采样就能改变健康结论

在 `cb427700` 使用临时 SQLite，给四个隔离站点写入相同时间的模拟元数据，直接调用 `PluginObservabilityService.get_summary(expected_plugin_slugs=PORTAL_BASELINE_PLUGIN_SLUGS)`；不是实际站点、门户整站评分或生产数据。错误为 Toolkit `abilities.callback.failed`，成功为 `abilities.callback.completed`，状态为 Addon `addon.monitoring.state_projected`。

| 收到的事件 | 错误占比 | 插件组件状态 | 分数 |
| --- | --- | --- | --- |
| 99 成功 + 1 失败 + 1 状态 | 1/101 | warning | 85 |
| 同样的业务，仅保留 1 失败 + 1 状态 | 1/2 | error | 50 |
| 只有 1 条状态 | 0/1 | ok | 100 |
| 没有事件 | 无分母 | inactive | 0 |

前两行的实际业务结果没有变化；分数因采样变化下跌 35。第三行只证明收到了状态，不能推断业务 100% 可用。建议先取消插件事件的综合评分，改用最后接收时间、授权状态和异常事实；不要把稀疏上报与 Cloud 运行成功率混起来。先验证门户汇总与文案、无数据/已关闭、仅状态、有错误四类回归，再减少发送端。

## 2026-12-21 实施前决策（取代 V18 的评分保留方案）

- V19 基线 Cloud `a9d6a102`。旧实现按接收时间查总量、分组、事件类型、错误、最近错误和时间线，错误占比达到 5% 扣 50 分，延迟达到 3000 ms 扣 15 分。门户取组件最低分，不能用零分占位。改为一次站点、窗口和可选插件过滤的聚合；保留签名 GET，响应显式升级为 `magick-plugin-observability-summary-v2`，仅返回时间范围、生成时间和接收数、异常数、最后接收时间。移除评分、告警、排行、摘要及时间线；历史明细走已有记录和只读 CLI。门户只读活动事实，连接以密钥与授权为准。外部依赖旧字段的客户端需调整，内部未发现使用者。
- V20 基线 Addon `607e20e`。仅收窄三个外部插件的新采集，保留 error/failed 异常，排除正常拒绝与预检；不改已有缓冲、授权状态、独立反馈和本地监听。先更新 Cloud，回退先恢复 Addon；不得跨采样窗口恢复旧评分。
- V21/V22 核查媒体、向量与运行统计消费方。独有的队列、索引、配置、费用、异常范围和排障证据没有替代前不得移除；单独记录重复计算和验证结果后再处置。上述决定不是已部署证明。

### V19 本地验证

归档提交 `4e669f1e` 后移除派生分析。插件域、门户概览、签名 API、历史与 CLI 定向套件 126 项通过；Ruff 与三个域文件 mypy 通过。覆盖窗口外、仅状态、异常、慢事件、跨站拒绝、旧静音与去重。未运行 PostgreSQL 集成、真实站点或生产验收。

## V21–22 概览取数决策（实施前基线 `74635ac2`）

- V21：`SiteMonitoringOverviewService` 调用 `media_derivatives/metrics.py` 与 `site_knowledge/metrics.py` 的完整 `get_summary`，只消费 totals 和 health。媒体仍额外查交付三种分组、格式、站点、错误、最近失败、队列及批次；向量仍查意图、站点、错误并构建时间线。改为内部概览在共用 totals 计算后返回，不为门户生成这些明细。保留分位数用的样本、快照和计量。独立页提供交付确认与批次、索引快照和失败分组，未确认 CLI 完整替代，不取消入口。
- V22：`app/api/routes/service.py` 管理首页取完整 `RuntimeService.get_runtime_telemetry_diagnostics` 后只保留 filters、generated_at、totals、alert_summary、boundary。首页不需站点名称、使用统计、失败列表和额外显示分组，跳过这些工作。保留完整能力集合、按天异常、计量覆盖及费用证据；独立用量页、诊断和 CLI 继续共用完整服务。`history_days` 使用每日汇总，不能删后台维护。
- 验证同窗口精简与完整结果等价、概览查询减少、完整路径与跨站隔离不退化。若概览新增明确消费者，先核对所需字段；异常时分阶段撤销对应调用参数即可回退，无数据迁移。

### V21–22 本地验证

归档 `53e0572e` 后，V21 媒体、向量、站点概览 19 项通过，带样本对照验证 totals 与 health 相同且 SQL 次数下降。V22 运行、诊断、计量与授权相关 74 项通过，比较相同窗口的汇总与告警；未跑 PostgreSQL。没有取消独立页面或调整浏览器接口，未做真实环境验收。
