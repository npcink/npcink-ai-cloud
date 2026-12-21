# H · 管理与门户分析精简（2026-12-21）

> 历史快照。后续变更见 [I 批](feedback-slimming.md)：门户上报和专项汇总已移除，冒烟预期已修正。

适用范围：内部开发候选，非生产变更。继 [G 批盘点](admin-portal-caller-review.md) 复核。OpenAPI 方法数 265 → 262，管理 104 → 103，门户 85 → 83。未改站点签名 API、数据库、授权策略、计费或 WordPress 写入。证据取自源码和本地测试，不代表线上流量。

## 已删除：三个 GET，不做转发

| 旧路径 | 原实现与决定 | 仍可查的事实 |
| --- | --- | --- |
| `/internal/admin/v1/image-source-metrics` | 按图片来源任务与供应商汇总调用、时延、快速返回及延后补充。复核 12 月 2 日暂留决定：未发现产品调用，删除独立服务、路由和专用 EXPLAIN。 | 保留图片搜索、原始调用和通用用量窗口；累计成本不等价于旧专项报表。零价、未知、微额、混合样本改由 `tests/domain/test_provider_cny_reads.py` 验证。 |
| `/portal/v1/sites/{site_id}/plugin-observability` | 曾按插件过滤事件、错误、时间线、关注项与摘要。客户端方法无上层调用，旧组件未挂载。移除方法、类型、组件、独占文案和模拟响应。 | 站点 `monitoring-overview` 的 `activity.plugin_events_total`、`plugin_errors_total` 与健康提示。插件细节由有权限的 Admin 查看。 |
| `/portal/v1/sites/{site_id}/media-observability` | 曾按目标格式返回任务、交付与工作流详情。与插件明细一样，不再保留孤立客户端和面板。 | 总览保留 `activity.media_jobs_total`、`media_failed_total`；Admin 保留传输、接收确认及交付分组，接收不等于 WordPress 已写入。 |

`usePortalSiteMonitoring.ts` → `getMonitoringOverview` → `SiteMonitoringOverviewService` 仍使用插件、媒体、向量服务。不能为减接口数删除共享查询，也不能让门户改用管理凭证。`tests/api/test_removed_surfaces.py` 验证旧入口 404 且不在 OpenAPI；两个 `test_*_observability_portal.py` 保留总览跨站拒绝、共享数据过滤和交付样本。没有用旧明细结构伪装总览。

## 保留例外：站点诊断不是总览的别名

`app/domain/commercial/mixins/_site_mixin.py:get_portal_site_diagnostics` 从最多 100 条凭证与最近 20 条审计中，单列最近使用时间、14 天内到期的 active 状态条数及最多 5 条失败记录。`latest_auth_failure_at` 来源是失败/拒绝审计，不保证全部属于认证失败。`site_monitoring_overview.py` 则排除撤销和已过期凭证，以最近到期日做 7 天提醒，最后使用时间还参与活动判断。两种口径不可互换。没有找到 `getSiteDiagnostics` 的页面调用，但本批保留只读入口及权限测试，不新增面板。移除前先核对故障排查是否需要独立时间戳、失败样本和到期计数。

## 四条运营链路：仅审查，未改实现

| 模块 | 实际生产、读取与动作 | 建议 |
| --- | --- | --- |
| 用户旅程 | `PortalSessionBoundary`、`PortalSiteConnectPanel` 在登录和接入成功时上报，后者等待上限 300 ms。Addon `class-cloud-customer-journey.php` 缓冲生成与保存步骤并随定时任务发送。Cloud `customer_journey/service.py` 按会话汇总重试、慢交互、采纳后未保存；配置默认保留 180 天。Addon 有 summary 包装，未在所查产品页面找到读取。 | 优先复核两个门户成功事件是否支持具体决策，不要先删共用接收端。对照 [最小遥测约定](../early-product-validation-and-minimal-telemetry-standard-v1.md) 保留生成→采纳→保存证据。先同步发送方，再收窄接口；历史清理另议。 |
| 编辑质量 | `editor_assist_quality.py` 由事件元数据按站点、会话和任务组合，比较前后窗口并生成问题候选。统计页质量面板、运维命令与 CLI `editor-adoption` 的计数用到不同层次；`ops_cadence.py` 的 168 小时检测是手动任务。 | 保留采纳、失败、样本量和时间范围。优先比较运维命令与面板导出的真正差异，再减重复排行；不把编辑提示词或最终保存迁到 Cloud。 |
| Agent 反馈 | `agent_feedback/service.py` 读事件生成多个分组，Web 读媒体、推荐等，CLI `feedback` 共用管理查询，另有站点读取。仍计算 `nightly_inspection`，并不代表巡检执行已恢复。 | 优先核实 Toolbox 反馈来源、站点消费者与 CLI 输出，再删旧巡检专用聚合；保留原始反馈和通用失败标签。Web 用于发现异常，CLI 深入定位。 |
| Coverage | `_admin_mixin.py:get_admin_coverage_work_queue` 先读取账户、订阅与站点，再按身份冲突、未覆盖、到期、缺凭证、账单异常等原因分类、过滤和分页。页面可跳到相应账户处置；页面 limit 不等于数据库只读一页。 | 先保留身份、权益和账单异常入口。若未来确有规模问题，先测查询量，再考虑仅查询异常；不另造任务系统，不改商业读取。 |

## 账户与站点：避免第二套计算，也避免扩大权限

检查 `app/api/routes/portal.py` 中 `/portal/v1/account/*` 与 `/portal/v1/sites/{site_id}/*`：

- **用量**：两端已共用 `UsageService.get_usage_summary`。账户先核验可访问站点列表和可选筛选，返回 `site_ids`；站点单独校验 `VIEW_USAGE` 并返回 `site_id`。不能把空授权范围当成全站。站点路径有本地与部署冒烟依赖。
- **权益**：账户配额与当前订阅不同于站点 `inspect_commercial_policy` 的策略、宽限期和预算。**积分**同用 `get_portal_account_credit_ledger`，但分别校验账户筛选和站点 `VIEW_BILLING`。均保留。
- **审计**：`getAuditBundle` 走账户范围的近期活动；站点摘要用 `summarize_service_audit_events(limit=200)`，并要求 `VIEW_AUDIT`。不要直接互换或合并数字。
- **账单及支付**：`deploy/remote-portal-smoke.sh` 明确要求站点用量、权益、快照对账返回 200。该脚本与 `scripts/local-alpha-smoke.sh` 另有旧 `api-keys` 成功预期，与现有 404 契约冲突，不能把脚本存在当成已跑通；应另行修正冒烟，不恢复密钥管理。购买、退款、账本、登录和安全未改。

## 恢复条件

原始实现可用 `git show 3a8a5449:app/domain/image_sources/metrics.py`、同一基线的 `app/api/routes/{service,portal}.py`、`frontend/src/lib/portal-client.ts` 和 `frontend/src/components/portal/` 追溯。旧管理前缀已迁移。只有明确使用者、总览无法解决的故障样本及可控查询成本才重开。按需还原单项查询、权限、类型与测试，不整文件回退；跨站拒绝、脱敏与人民币精度须重验。
