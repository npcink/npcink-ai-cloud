# 分析接口取舍与恢复条件

本地开发候选；原实现可用 `git show 3a8a5449:app/api/routes/stats.py` 和 `git show 3a8a5449:app/domain/usage/service.py` 查阅。此处“无调用”指在本次检查的代码中未找到产品调用，不是线上流量结论。

检查范围：Cloud 前端、CLI、脚本、部署冒烟、任务与服务，Addon、Toolbox 的本地候选，以及 Toolkit、Adapter、Governance Core、Eval Lab 的本地源码。按 URL、查询方法、回调名检查；测试、文档、拒绝列表不当成消费方。内部开发无外部用户，不留兼容转发。

| GET 路径 | 证据与决定 |
| --- | --- |
| `/v1/logs/analytics/{summary,tool-latency,mcp-zone,recommendations}` | 未发现实际调用。删除四个接口和专用时间解析、按站点加载运行与调用记录、过滤、趋势、错误排行和建议生成。保留通用统计窗口及必要的错误和耗时事实。 |
| `/v1/router/recommendation` | 只消费上述建议和候选目录，删除；不影响模型选择、健康判定或重试策略。 |
| `/v1/stats/hosted/discovery`、`/v1/stats/hosted/profiles/{profile_id}/metadata`、`/v1/stats/hosted/instances/{instance_id}/metadata` | 没有产品读取。删除重复的目录、候选组合与报价区间汇总。用 `/v1/catalog/models` 查模型，Admin 运行配置查候选；二者都不是旧返回结构的兼容代理。保留报价来源隔离、明确零价和缺价测试。 |
| `/v1/stats/profiles/{profile_id}`、`/v1/usage/summary` | `deploy/remote-smoke.sh` 直接使用，后者另有 `scripts/local-alpha-smoke.sh`；保留签名和站点隔离。 |
| `/v1/stats/instances/{instance_id}`、`/v1/alerts/provider-degradation`、`/v1/router/diagnostics`、`/v1/router/performance-snapshot` | 移除四个 GET、隐藏别名 `/v1/router/diagnostics-summary` 与下列独立生产链。通用日汇总仍使用实例统计。 |

## G · 后台分析退役（2026-12-21）

按 `3a8a5449:app/workers/ops_cadence.py`、`app/workers/<任务>.py` 和 `app/domain/usage/rollup.py` 还原。下表是旧逻辑，不是当前启用项。GET 消费汇总或即时计算；不是定时器通过 HTTP 自调。

| 原入口 | 触发 | 专用汇总与交付 |
| --- | --- | --- |
| `latency_probe_summary` | 默认每小时 | 按站点找近期实例，汇总延迟到 `latency_probe_batch`，无 WordPress 回调 |
| `alert_provider_degradation` | 默认每小时 | 按窗口、最低请求量、错误率和延迟判断降级，写 `alert_evaluate_batch`，无 WordPress 回调 |
| `router_diagnostics_summary` | 默认每小时 | `router_diagnostics_batch`，可向 `/wp-json/npcink/open/v1/router/diagnostics/callback` 发送签名摘要 |
| `router_performance_snapshot` | 手动，不在定时表 | 按调用时间窗口分组，写 `router_performance_batch`，可向 `/wp-json/npcink/open/v1/router/performance-snapshot/callback` 发送签名快照 |

没有在上述仓库找到需要这两种回调的接收方。旧站点元数据 `projection_callbacks` 下的配置优先于平铺字段，缺省可能启用，空配置不能证明零投递。未核实外部订阅、线上任务或实际流量。同步移除专用签名封装、调度与健康检查项、环境配置和命令，不提供旧开关。

不迁移、不清除历史行；继续保留日用量、通用运行记录、供应商健康扫描、运行结果签名回调、目标地址校验及审计标签。若后续需恢复，先验证具体接收方和异常处理动作，检查已有运行证据能否满足；确实不足时再定义窗口、站点权限、成本上限、显式订阅、重试幂等与失败验证。不要从旧配置自动恢复发送。

回归：`tests/api/test_removed_surfaces.py` 检查 OpenAPI 与直接请求 404；`tests/workers/test_ops_cadence_worker.py` 检查定时任务集合；`tests/domain/test_usage_rollup.py` 覆盖保留汇总和历史范围隔离。
