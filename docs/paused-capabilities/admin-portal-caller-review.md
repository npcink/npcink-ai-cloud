# 管理与门户接口调用盘点（2026-12-21，本地候选）

> V15 更新：工作流总表已退役，保留媒体等运行详情中的单项元数据。以下为原审查快照。

> 历史快照。后续变更见 [I 批](feedback-slimming.md)：门户上报和专项汇总已移除，冒烟预期已修正。

> 本文是删除前快照。[H 批处置与新增冒烟证据](observability-and-operations-review.md) 优先；原 189 项现保留 186 项。

按 OpenAPI 方法与路径分别盘点，管理 104、门户 85，均未删除。用于判断责任边界，不代表生产访问量、人工验收或授权删改。

## 建议与依据

1. **优先复核图片来源分析。** `image-source-metrics` 只有专用汇总、测试及 SQL 计划工具，未找到 Web、CLI 或其他产品调用。12 月 2 日曾决定先留内部 API。建议下一批只删除这条读接口和专用计算，保留图片搜索、原始供应商调用、人民币零价与缺价证据，勿新建页面。
2. **管理端保留异常发现与按需取证。** `runtime-telemetry` 在用量统计与排障视图共用；`useRuntimeRunEvidence.ts` 按需查 runs，`PluginHistory.tsx` 查历史。CLI 的 `commands/diagnostics.py` 复用运行数据并读取 diagnostic-events、editor-adoption 和 agent-feedback；后二者分别用于采纳与反馈证据。共享读接口不等于重复统计。不要为 CLI 已能查的明细再建页面，也不要仅因 CLI 在用就删除 Web 的异常样本和定位入口。
3. **有页面的运营功能先审决策价值。** coverage 工作队列有管理页，编辑辅助质量面板由 usage-statistics 挂载，反馈页也有读取。后续按“看完能采取什么动作”复核，不以存在组件证明价值。agent-workflow-metadata 另有隔离检查脚本依赖。
4. **门户优先复核 3 条站点只读明细。** diagnostics、plugin-observability、media-observability 仅找到客户端封装；`usePortalSiteMonitoring.ts` 读 monitoring-overview，`app/domain/observability/site_monitoring_overview.py` 仍调用插件、媒体和向量服务。若移除只删独立入口与封装，不删共享统计；诊断字段需先对照是否有独有故障证据。`usePortalSiteKnowledge.ts` 直接读向量明细，保留。
5. **不混淆账户与站点范围。** `getAuditBundle` 组合账户审计，不能据此判定站点审计可删。站点 usage-summary、账单快照及对账虽缺少明显上层调用，仍需核对权限、导出、历史追溯。登录、安全、绑定、订阅、购买、退款、积分与账务不作删减。旅程上报有登录边界和接入面板调用，后续先确认实际使用哪项漏斗数据，再决定是否停止采集。

## 证据读法

前端路径相对 `frontend/src/`。URL 只标一处同路径线索，不证明 HTTP 方法、可达性或实际调用；排除代理、测试和单纯白名单。门户按 `lib/portal-client.ts` 的方法与路径匹配，再查同名调用和一层组合。CLI 路径相对 `cli/npcink_cli/commands/`。动态拼接、常量、间接调用及外部消费者可能漏检；“待查”不是零调用。所有行均为保留观察，非删除清单。

## 管理 API（104）

路径或调用线索 92，仅见封装 0，待查 12。

| 方法与路径 | 静态线索 |
| --- | --- |
| `GET /internal/admin/v1/accounts` | URL app/admin/accounts/page.tsx |
| `GET /internal/admin/v1/accounts/creation-operations/{operation_id}` | URL features/admin/accounts/account-create-confirmation.ts |
| `GET /internal/admin/v1/accounts/{account_id}` | URL app/admin/accounts/[accountId]/page.tsx |
| `POST /internal/admin/v1/accounts/{account_id}/agency-quotes` | 待查 |
| `POST /internal/admin/v1/accounts/{account_id}/agency-trial` | 待查 |
| `GET /internal/admin/v1/accounts/{account_id}/credit-ledger` | URL features/admin/accounts/account-credit-evidence.ts |
| `POST /internal/admin/v1/accounts/{account_id}/credit-ledger/adjustments` | URL features/admin/accounts/account-credit-adjustment.ts |
| `GET /internal/admin/v1/accounts/{account_id}/credit-ledger/adjustments/{operation_id}` | URL features/admin/accounts/account-credit-adjustment.ts |
| `PATCH /internal/admin/v1/accounts/{account_id}/operator-profile` | URL features/admin/accounts/account-operator-profile.ts |
| `GET /internal/admin/v1/accounts/{account_id}/payment-orders` | URL features/admin/accounts/AccountPaymentOrders.tsx |
| `POST /internal/admin/v1/accounts/{account_id}/payment-orders/{order_id}/refunds` | 动态 features/admin/accounts/AccountPaymentOrders.tsx |
| `GET /internal/admin/v1/accounts/{account_id}/quota-summary` | URL features/admin/accounts/account-credit-evidence.ts |
| `POST /internal/admin/v1/accounts/{account_id}/restore` | 待查 |
| `PATCH /internal/admin/v1/accounts/{account_id}/subscription` | URL app/admin/accounts/[accountId]/page.tsx |
| `POST /internal/admin/v1/accounts/{account_id}/subscription` | URL app/admin/accounts/[accountId]/page.tsx |
| `GET /internal/admin/v1/accounts/{account_id}/subscription` | URL app/admin/accounts/[accountId]/page.tsx |
| `POST /internal/admin/v1/accounts/{account_id}/subscription/cancel` | 待查 |
| `POST /internal/admin/v1/accounts/{account_id}/subscription/suspend` | 待查 |
| `POST /internal/admin/v1/accounts/{account_id}/suspend` | 待查 |
| `GET /internal/admin/v1/agent-feedback` | CLI diagnostics.py；URL app/admin/agent-feedback/page.tsx |
| `GET /internal/admin/v1/agent-workflow-metadata` | 脚本 run-cloud-isolated-channels.cjs |
| `GET /internal/admin/v1/ai-resources` | URL features/admin/ai-resources/directory.ts |
| `GET /internal/admin/v1/coverage-work-queue` | URL app/admin/coverage/page.tsx |
| `GET /internal/admin/v1/customer-notifications` | URL features/admin/customer-notifications/use-notices.ts |
| `POST /internal/admin/v1/customer-notifications` | URL features/admin/customer-notifications/use-notices.ts |
| `GET /internal/admin/v1/customer-notifications/{dispatch_id}` | 动态 features/admin/customer-notifications/use-notices.ts |
| `POST /internal/admin/v1/customer-notifications/{dispatch_id}/send` | 动态 features/admin/customer-notifications/use-notices.ts |
| `GET /internal/admin/v1/diagnostic-events` | CLI diagnostics.py |
| `GET /internal/admin/v1/economics/revenue` | URL app/admin/economics/page.tsx |
| `GET /internal/admin/v1/economics/usage-by-family` | URL app/admin/economics/page.tsx |
| `GET /internal/admin/v1/editor-adoption` | CLI diagnostics.py |
| `GET /internal/admin/v1/editor-assist-quality` | URL components/admin/EditorAssistQualityPanel.tsx |
| `GET /internal/admin/v1/image-source-metrics` | 待查 |
| `GET /internal/admin/v1/media-observability` | URL app/admin/media-observability/page.tsx |
| `GET /internal/admin/v1/model-references` | URL app/admin/ai-resources/page.tsx |
| `POST /internal/admin/v1/model-references/sync` | URL app/admin/ai-resources/page.tsx |
| `GET /internal/admin/v1/overview` | CLI overview.py；URL app/admin/page.tsx |
| `GET /internal/admin/v1/plans` | URL app/admin/accounts/[accountId]/page.tsx |
| `GET /internal/admin/v1/plans/{plan_id}` | URL features/admin/plans/use-plan-editor.ts |
| `PATCH /internal/admin/v1/plans/{plan_id}` | URL features/admin/plans/use-plan-editor.ts |
| `GET /internal/admin/v1/plans/{plan_id}/parameter-operations/{operation_id}` | URL features/admin/plans/use-plan-editor.ts |
| `PATCH /internal/admin/v1/plans/{plan_id}/sales` | URL components/admin/PlanSalesControl.tsx |
| `GET /internal/admin/v1/plugin-observability` | URL app/admin/plugin-observability/page.tsx |
| `POST /internal/admin/v1/plugin-observability/attention-state` | URL app/admin/plugin-observability/page.tsx |
| `GET /internal/admin/v1/plugin-observability/history` | URL features/admin/observability/PluginHistory.tsx |
| `GET /internal/admin/v1/portal-users` | 待查 |
| `POST /internal/admin/v1/portal-users/batch-disable` | 待查 |
| `GET /internal/admin/v1/portal-users/{principal_id}/audit` | URL features/admin/accounts/CustomerAccessPanel.tsx |
| `POST /internal/admin/v1/portal-users/{principal_id}/disable` | URL features/admin/accounts/CustomerAccessPanel.tsx |
| `GET /internal/admin/v1/provider-connections` | URL app/admin/ai-resources/page.tsx |
| `POST /internal/admin/v1/provider-connections` | URL app/admin/ai-resources/page.tsx |
| `POST /internal/admin/v1/provider-connections/preview-catalog` | URL app/admin/ai-resources/page.tsx |
| `PATCH /internal/admin/v1/provider-connections/{connection_id}` | URL app/admin/ai-resources/page.tsx |
| `DELETE /internal/admin/v1/provider-connections/{connection_id}` | URL app/admin/ai-resources/page.tsx |
| `POST /internal/admin/v1/provider-connections/{connection_id}/approve-image-host` | URL app/admin/ai-resources/page.tsx |
| `GET /internal/admin/v1/provider-connections/{connection_id}/delete-preflight` | URL app/admin/ai-resources/page.tsx |
| `POST /internal/admin/v1/provider-connections/{connection_id}/image-delivery-probes` | 待查 |
| `PUT /internal/admin/v1/provider-connections/{connection_id}/image-price` | 待查 |
| `POST /internal/admin/v1/provider-connections/{connection_id}/model-tests` | URL features/admin/ai-resources/ModelTestDialog.tsx |
| `POST /internal/admin/v1/provider-connections/{connection_id}/test` | URL app/admin/ai-resources/page.tsx |
| `PUT /internal/admin/v1/provider-connections/{connection_id}/text-price` | URL features/admin/ai-resources/TextPriceDialog.tsx |
| `GET /internal/admin/v1/runtime-profiles` | URL app/admin/runtime-profiles/page.tsx |
| `PUT /internal/admin/v1/runtime-profiles` | URL app/admin/runtime-profiles/page.tsx |
| `PATCH /internal/admin/v1/runtime-profiles` | URL app/admin/runtime-profiles/page.tsx |
| `POST /internal/admin/v1/runtime-profiles/capability-probe` | URL app/admin/runtime-profiles/page.tsx |
| `GET /internal/admin/v1/runtime-profiles/capability-probes/summary` | URL app/admin/runtime-profiles/page.tsx |
| `GET /internal/admin/v1/runtime-telemetry` | CLI diagnostics.py；URL app/admin/troubleshooting/page.tsx |
| `GET /internal/admin/v1/runtime-telemetry/runs` | CLI diagnostics.py；URL features/admin/observability/useRuntimeRunEvidence.ts |
| `GET /internal/admin/v1/service-settings` | URL app/admin/runtime-profiles/page.tsx |
| `PATCH /internal/admin/v1/service-settings/alipay-payment` | URL app/admin/service-settings/page.tsx |
| `POST /internal/admin/v1/service-settings/alipay-payment/test` | URL app/admin/service-settings/page.tsx |
| `PATCH /internal/admin/v1/service-settings/email` | URL app/admin/service-settings/page.tsx |
| `POST /internal/admin/v1/service-settings/email/preview` | URL app/admin/service-settings/page.tsx |
| `POST /internal/admin/v1/service-settings/email/test` | URL app/admin/service-settings/page.tsx |
| `PATCH /internal/admin/v1/service-settings/media-recognition-policy` | URL app/admin/runtime-profiles/page.tsx |
| `PATCH /internal/admin/v1/service-settings/platform-preferences` | URL app/admin/service-settings/page.tsx |
| `PATCH /internal/admin/v1/service-settings/portal-public` | URL app/admin/service-settings/page.tsx |
| `PATCH /internal/admin/v1/service-settings/portal-registration` | URL app/admin/service-settings/page.tsx |
| `PATCH /internal/admin/v1/service-settings/provider-account-spend-budget` | URL app/admin/service-settings/page.tsx |
| `PATCH /internal/admin/v1/service-settings/qq-login` | URL app/admin/service-settings/page.tsx |
| `POST /internal/admin/v1/service-settings/qq-login/test` | URL app/admin/service-settings/page.tsx |
| `PATCH /internal/admin/v1/service-settings/site-relink-policy` | URL app/admin/service-settings/page.tsx |
| `GET /internal/admin/v1/site-compliance` | URL app/admin/site-compliance/page.tsx |
| `PUT /internal/admin/v1/site-compliance/draft` | URL app/admin/site-compliance/page.tsx |
| `POST /internal/admin/v1/site-compliance/publish` | URL app/admin/site-compliance/page.tsx |
| `GET /internal/admin/v1/site-knowledge-vector-profile` | URL app/admin/vector-settings/page.tsx |
| `PUT /internal/admin/v1/site-knowledge-vector-profile` | URL app/admin/vector-settings/page.tsx |
| `POST /internal/admin/v1/site-knowledge-vector-profile/index-rebuilds` | URL app/admin/vector-settings/page.tsx |
| `PUT /internal/admin/v1/site-knowledge-vector-profile/vector-store` | URL app/admin/vector-settings/page.tsx |
| `GET /internal/admin/v1/sites` | 待查 |
| `GET /internal/admin/v1/sites/{site_id}` | URL app/admin/sites/[siteId]/page.tsx |
| `GET /internal/admin/v1/sites/{site_id}/operations/{operation_id}` | URL features/admin/sites/site-operations.ts |
| `PATCH /internal/admin/v1/sites/{site_id}/relink-cooldown` | 动态 features/admin/sites/site-operations.ts |
| `GET /internal/admin/v1/subscriptions` | URL app/admin/subscriptions/page.tsx |
| `GET /internal/admin/v1/subscriptions/{subscription_id}` | URL app/admin/subscriptions/[subscriptionId]/page.tsx |
| `POST /internal/admin/v1/subscriptions/{subscription_id}/billing-snapshots/rebuild` | URL app/admin/subscriptions/[subscriptionId]/page.tsx |
| `GET /internal/admin/v1/support-requests` | URL features/admin/support-requests/api.ts |
| `GET /internal/admin/v1/support-requests/{request_id}` | 动态 features/admin/support-requests/use-support-detail.ts |
| `PATCH /internal/admin/v1/support-requests/{request_id}` | 动态 features/admin/support-requests/use-support-detail.ts |
| `POST /internal/admin/v1/support-requests/{request_id}/attachments` | 动态 features/admin/support-requests/use-support-detail.ts |
| `GET /internal/admin/v1/support-requests/{request_id}/attachments/{attachment_id}` | URL app/admin/support-requests/[requestId]/page.tsx |
| `POST /internal/admin/v1/support-requests/{request_id}/messages` | 动态 features/admin/support-requests/use-support-detail.ts |
| `GET /internal/admin/v1/support-requests/{request_id}/operations/{operation_id}` | 动态 features/admin/support-requests/use-support-detail.ts |
| `GET /internal/admin/v1/vector-observability` | URL app/admin/vector-observability/page.tsx |

## 门户（85）

路径或调用线索 70，仅见封装 14，待查 1。

| 方法与路径 | 静态线索 |
| --- | --- |
| `GET /portal/v1/account/audit-events` | listAccountAuditEvents → getAuditBundle → app/portal/audit/PortalAuditClient.tsx |
| `GET /portal/v1/account/audit-summary` | getAccountAuditSummary → getAuditBundle → app/portal/audit/PortalAuditClient.tsx |
| `GET /portal/v1/account/credit-event-buckets` | getAccountCreditEventBuckets → components/portal/PortalSiteUsageDialog.tsx |
| `GET /portal/v1/account/credit-event-days` | getAccountCreditEventDays → components/portal/PortalSiteUsageDialog.tsx |
| `GET /portal/v1/account/credit-events` | getAccountCreditEvents → components/portal/PortalSiteUsageDialog.tsx |
| `GET /portal/v1/account/credit-ledger` | getAccountCreditLedger → components/portal/PortalCreditSourcesDialog.tsx |
| `POST /portal/v1/account/credit-orders` | createAccountCreditPurchaseOrder → components/portal/PortalAccountCommercePanels.tsx |
| `GET /portal/v1/account/credit-trend` | getAccountCreditTrend → components/portal/PortalSiteUsageDialog.tsx |
| `POST /portal/v1/account/data-export/code` | 动态 lib/portal-client.ts |
| `POST /portal/v1/account/data-export/confirm` | 动态 lib/portal-client.ts |
| `POST /portal/v1/account/deletion/confirm` | confirmAccountDeletion → app/portal/account/page.tsx |
| `POST /portal/v1/account/deletion/request` | requestAccountDeletionCode → app/portal/account/page.tsx |
| `POST /portal/v1/account/email-change/request` | requestEmailChangeCode → app/portal/account/page.tsx |
| `POST /portal/v1/account/email-change/verify` | verifyEmailChangeCode → app/portal/account/page.tsx |
| `GET /portal/v1/account/entitlements` | getAccountEntitlements → app/portal/page.tsx |
| `POST /portal/v1/account/free-downgrade` | scheduleFreeDowngrade → components/portal/PortalAccountCommercePanels.tsx |
| `GET /portal/v1/account/payment-orders` | listAccountPaymentOrders → hooks/usePortalPaymentOrders.ts |
| `GET /portal/v1/account/payment-orders/{order_id}` | getAccountPaymentOrder → components/portal/PortalPaymentReturnNotice.tsx |
| `POST /portal/v1/account/payment-orders/{order_id}/cancellation` | cancelAccountPaymentOrder → hooks/usePortalPaymentOrders.ts |
| `GET /portal/v1/account/plan-offers` | listAccountPlanOffers → getAccountCommercialBundle → hooks/usePortalCommercialCatalog.ts |
| `POST /portal/v1/account/plan-trials` | startPlanTrial → components/portal/PortalAccountCommercePanels.tsx |
| `GET /portal/v1/account/site-knowledge-usage` | getAccountSiteKnowledgeUsage → components/portal/PortalEntitlementUsage.tsx；getAccountSiteKnowledgeUsageByType → components/portal/PortalEntitlementUsage.tsx |
| `POST /portal/v1/account/subscription-orders` | createSubscriptionOrder → components/portal/PortalAccountCommercePanels.tsx |
| `DELETE /portal/v1/account/subscription-orders/{subscription_order_id}` | 仅封装 cancelSubscriptionOrder |
| `GET /portal/v1/account/usage-summary` | 仅封装 getAccountUsageSummary |
| `GET /portal/v1/addon-connection-accounts` | listAddonConnectionAccounts → components/portal/PortalSitesWorkspace.tsx |
| `POST /portal/v1/addon-connections` | createAddonConnection → components/portal/PortalSiteConnectPanel.tsx |
| `POST /portal/v1/addon-connections/exchange` | Addon class-cloud-settings-actions.php |
| `POST /portal/v1/addon-connections/preview` | previewAddonConnection → components/portal/PortalSiteConnectPanel.tsx |
| `POST /portal/v1/auth/code/request` | requestLoginCode → hooks/useSession.ts |
| `POST /portal/v1/auth/code/verify` | verifyLoginCode → hooks/useSession.ts |
| `GET /portal/v1/auth/identity-providers` | getIdentityProviders → app/portal/account/page.tsx |
| `GET /portal/v1/auth/login-options` | getLoginOptions → components/portal/QqLoginButton.tsx |
| `POST /portal/v1/auth/qq/bind` | 待查 |
| `GET /portal/v1/auth/qq/start` | startQqBind → app/portal/account/page.tsx；startQqLogin → components/portal/QqLoginButton.tsx |
| `POST /portal/v1/auth/qq/unbind` | unbindQqLogin → app/portal/account/page.tsx |
| `POST /portal/v1/logout` | logout → hooks/useSession.ts |
| `GET /portal/v1/notifications` | getNotifications → app/portal/notifications/page.tsx |
| `POST /portal/v1/notifications/read-all` | markAllNotificationsRead → app/portal/notifications/page.tsx |
| `POST /portal/v1/notifications/{notification_id}/read` | markNotificationRead → app/portal/notifications/page.tsx |
| `POST /portal/v1/register/code/request` | requestRegistrationCode → app/portal/register/page.tsx |
| `POST /portal/v1/register/verify` | verifyRegistration → app/portal/register/page.tsx |
| `GET /portal/v1/session` | getSession → components/portal/PortalRevokeSessions.tsx |
| `POST /portal/v1/session/revoke` | revokeSession → components/portal/PortalRevokeSessions.tsx |
| `POST /portal/v1/session/site` | selectSite → hooks/useSession.ts |
| `GET /portal/v1/sessions` | URL proxy.ts；listOwnSessions → components/portal/PortalSessions.tsx |
| `POST /portal/v1/sessions/revoke-others` | 动态 lib/portal-client.ts |
| `POST /portal/v1/sessions/{session_id}/revoke` | 动态 lib/portal-client.ts |
| `GET /portal/v1/site-relink-policy` | getSiteRelinkPolicy → app/portal/sites/[siteId]/page.tsx |
| `GET /portal/v1/sites/{site_id}/audit-events` | 仅封装 listAuditEvents |
| `GET /portal/v1/sites/{site_id}/audit-summary` | 仅封装 getAuditSummary |
| `GET /portal/v1/sites/{site_id}/billing-snapshots` | 仅封装 listBillingSnapshots |
| `GET /portal/v1/sites/{site_id}/billing-snapshots/reconciliation` | 仅封装 getBillingReconciliation |
| `GET /portal/v1/sites/{site_id}/credit-ledger` | 仅封装 getCreditLedger |
| `POST /portal/v1/sites/{site_id}/credit-orders` | 仅封装 createCreditPurchaseOrder |
| `POST /portal/v1/sites/{site_id}/customer-journey/events` | recordCustomerJourney → lib/portal-customer-journey.ts |
| `GET /portal/v1/sites/{site_id}/diagnostics` | 仅封装 getSiteDiagnostics |
| `GET /portal/v1/sites/{site_id}/entitlements` | 仅封装 getEntitlements |
| `PATCH /portal/v1/sites/{site_id}/lifecycle` | updateSiteLifecycle → components/portal/PortalSitesWorkspace.tsx |
| `GET /portal/v1/sites/{site_id}/media-observability` | 仅封装 getMediaObservability |
| `GET /portal/v1/sites/{site_id}/monitoring-overview` | getMonitoringOverview → hooks/usePortalSiteMonitoring.ts |
| `GET /portal/v1/sites/{site_id}/payment-orders` | 仅封装 listPaymentOrders |
| `GET /portal/v1/sites/{site_id}/plugin-observability` | 仅封装 getPluginObservability |
| `PATCH /portal/v1/sites/{site_id}/profile` | updateSiteName → app/portal/sites/[siteId]/page.tsx |
| `POST /portal/v1/sites/{site_id}/remove` | removeSite → app/portal/sites/[siteId]/page.tsx |
| `GET /portal/v1/sites/{site_id}/summary` | getSiteSummary → app/portal/sites/[siteId]/page.tsx |
| `GET /portal/v1/sites/{site_id}/usage-summary` | 仅封装 getUsageSummary |
| `GET /portal/v1/sites/{site_id}/vector-observability` | getVectorObservability → hooks/usePortalSiteKnowledge.ts |
| `GET /portal/v1/support-requests` | listSupportRequests → app/portal/support/page.tsx |
| `POST /portal/v1/support-requests` | createSupportRequest → app/portal/support/page.tsx |
| `GET /portal/v1/support-requests/{request_id}` | getSupportRequest → app/portal/support/[requestId]/page.tsx |
| `POST /portal/v1/support-requests/{request_id}/attachments` | createSupportRequestAttachment → app/portal/support/[requestId]/page.tsx |
| `GET /portal/v1/support-requests/{request_id}/attachments/{attachment_id}` | getSupportRequestAttachment → app/portal/support/[requestId]/page.tsx |
| `DELETE /portal/v1/support-requests/{request_id}/attachments/{attachment_id}` | deleteSupportRequestAttachment → app/portal/support/[requestId]/page.tsx |
| `POST /portal/v1/support-requests/{request_id}/feedback` | submitSupportRequestFeedback → app/portal/support/[requestId]/page.tsx |
| `POST /portal/v1/support-requests/{request_id}/messages` | createSupportRequestMessage → app/portal/support/[requestId]/page.tsx |
| `POST /portal/v1/totp/challenge/complete` | 常量 lib/portal-auth-wire.ts |
| `GET /portal/v1/totp/challenge/status` | 常量 lib/portal-auth-wire.ts |
| `POST /portal/v1/totp/disable/confirm` | 动态 lib/portal-totp-client.ts |
| `POST /portal/v1/totp/disable/start` | 动态 lib/portal-totp-client.ts |
| `POST /portal/v1/totp/recovery-reset/confirm` | 动态 lib/portal-totp-client.ts |
| `POST /portal/v1/totp/recovery-reset/start` | 动态 lib/portal-totp-client.ts |
| `POST /portal/v1/totp/setup/confirm` | 动态 lib/portal-totp-client.ts |
| `POST /portal/v1/totp/setup/start` | 动态 lib/portal-totp-client.ts |
| `GET /portal/v1/totp/status` | 动态 lib/portal-totp-client.ts |
