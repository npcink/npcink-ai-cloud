# Admin CLI 迁移盘点清单（P0）— 2026-12-10

Status: 已评审并用于 P1a/P1b（2026-12-11）。本文件是 P0 只读盘点底稿，不含代码改动；实施与放行以各阶段 PR 和人工闸门为准。

## 1. 目的与方法

目标：盘点现有管理后台全部页面与后端端点，按三类划分并给出 CLI 命令映射，
作为后续 P1（CLI 只读通道）与 P2（Web 逐页收缩）的依据。

证据来源（均为仓库内真实代码，行号基于当前 master 工作树）：

- 前端页面：`frontend/src/app/admin/**/page.tsx`，共 27 个 page.tsx
  （另含 `layout.tsx`、`loading.tsx` 两个壳文件，合计 29 个 tsx）。
- 浏览器侧端点权威白名单：
  [`frontend/src/app/api/admin/[...path]/route.ts`](../frontend/src/app/api/admin/[...path]/route.ts)
  的 `ADMIN_ROUTE_RULES`。只有显式声明的 method/path 才能拿到内部 token，
  "后端新增端点不会自动对浏览器暴露"。
- 能力位定义：`frontend/src/app/api/admin/_shared.ts:16-20`，共 4 个
  （`can_manage_accounts`、`can_manage_catalog`、`can_manage_billing`、
  `can_review_diagnostics`）。
- 后端路由：[`app/api/routes/service.py`](../app/api/routes/service.py)
  （前缀 `/internal/service`，142 个处理器）及 5 个 admin 子路由文件。
- 两阶段确认与脱敏实现：见第 6、7 节。

分类定义：

- **A 只读分析类**：GET 读取、无写入，适合 CLI + 本地 AI 分析，Web 可下线。
- **B 秘钥写入类**：含 write-only 秘钥/凭据表单，长期保留 Web 入口；其只读投影可进 CLI。
- **C 状态机写类**：改变商业/配置/运营状态的写操作，含两阶段确认，保留 Web 确认入口；
  其上的读取数据仍可先进入 CLI。

## 2. 结论摘要

> 时间边界：本盘点以 2026-12-10 的 27 个页面为基线。P1a 后 master 已新增 CLI Token 页面；当前页面数量和可用 CLI 范围以当前 master 与 `docs/admin-cli-execution-prompts-2026-12-11.md` 为准。P0 的候选映射不等于 P1b 的实现承诺。

1. 27 个页面中：纯 A 类页面 12 个（含工单列表、订阅列表两个纯读列表页），
   A/C 混合页面 10 个，B 类秘钥页 4 个，登录壳 1 个。
2. 所有秘钥字段在 GET 投影中均已脱敏（状态位或直接剔除），CLI 读取不会泄露秘钥，
   前提是 P1a 令牌体系复用现有投影而不新开查询面。
3. 6 个高风险写域全部已有两阶段确认（operation_id + 显式 confirm + 审计回执），
   后端天然支持"CLI 出草案、Web 做确认"的 P3 形态。
4. P0 时的阻断项是：**当时不存在可供远程 CLI 使用的凭证**。该阻断已由 PR #1493 的 P1a 令牌体系解决；当前剩余工作是 G1/G2 验收证据，不是重新实现令牌。浏览器走 admin key 换
   cookie JWT，后端 admin 端点只认静态内部 token（仅 Next.js 代理持有）。
5. 另有 9 个后端只读 GET 端点当前未对浏览器开放（含 6 个 advisor），CLI 可直接复用，
   无需前端改动。

## 3. 页面三类总表

"Web 去留"列为目标形态，不是立即动作；下线前置条件见第 8 节。

| # | 页面（frontend/src/app/admin/） | 主类 | 写入副类 | 能力位 | Web 去留 | 说明 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | `page.tsx` 总览 | A | — | can_review_diagnostics | 可下线 | 聚合概览，纯 GET |
| 2 | `usage-statistics/page.tsx` | A | — | can_review_diagnostics | 可下线 | 用量与质量证据，纯 GET |
| 3 | `troubleshooting/page.tsx` | A | — | can_review_diagnostics | 可下线 | 运行诊断，纯 GET |
| 4 | `media-observability/page.tsx` | A | — | can_review_diagnostics | 可下线 | 纯 GET |
| 5 | `vector-observability/page.tsx` | A | — | can_review_diagnostics | 可下线 | 纯 GET |
| 6 | `agent-feedback/page.tsx` | A | — | can_review_diagnostics | 可下线 | 纯 GET |
| 7 | `audit/page.tsx` | A | — | can_review_diagnostics | 可下线 | 审计事件查询，纯 GET |
| 8 | `economics/page.tsx` | A | — | can_manage_billing | 可下线 | 单位经济，纯 GET |
| 9 | `coverage/page.tsx` | A | — | can_manage_billing | 可下线 | 覆盖工作队列，纯 GET |
| 10 | `subscriptions/page.tsx` 列表 | A | — | can_manage_billing | 可下线 | 列表纯 GET |
| 11 | `ai-advisor/page.tsx` | A | — | can_review_diagnostics | 暂缓 | 当前 CLI 不含 advisor；扩展需单独评审 |
| 12 | `plugin-observability/page.tsx` | A | C（attention-state） | can_review_diagnostics | 读取先迁，写入口保留 | 仅 1 个 POST 标记关注状态 |
| 13 | `accounts/page.tsx` 客户列表 | A | C（创建客户） | can_manage_accounts | 读取先迁 | 创建走两阶段确认 |
| 14 | `accounts/[accountId]/page.tsx` | A | C（暂停/恢复/额度/订阅/退款） | 多能力 | 长期保留精简页 | 写操作最密集的页面 |
| 15 | `sites/[siteId]/page.tsx` | A | C（激活/暂停/冷却） | can_manage_accounts | 长期保留精简页 | 站点状态机 |
| 16 | `support-requests/page.tsx` 列表 | A | — | can_manage_accounts | 读取先迁 | 列表纯 GET |
| 17 | `support-requests/[requestId]/page.tsx` | A | C（回复/附件/状态） | can_manage_accounts | 长期保留精简页 | 工单处理需人工 |
| 18 | `subscriptions/[subscriptionId]/page.tsx` | A | C（充值/快照重建） | can_manage_billing | 长期保留精简页 | — |
| 19 | `plans/page.tsx` | A | C（套餐版本/参数/上下架） | can_manage_catalog | 长期保留精简页 | 两阶段确认，商业冻结期双层保护 |
| 20 | `credit-packs/page.tsx` | A | C（积分包目录） | can_manage_catalog | 长期保留精简页 | 两阶段确认 |
| 21 | `runtime-profiles/page.tsx` | A | C（运行时配置/探针） | can_manage_catalog | 长期保留精简页 | PUT/PATCH 配置写 |
| 22 | `site-compliance/page.tsx` | A | C（草稿/发布） | 平台管理员门 | 长期保留精简页 | 合规内容发布 |
| 23 | `ai-resources/page.tsx` 模型供应商 | A | B（供应商密钥）+ C（测试/审批/同步） | can_manage_catalog | 永久保留 | 含 API Key 录入；读取投影脱敏 |
| 24 | `external-services/page.tsx` 搜索&图片 | A | B（第三方服务密钥）+ C（连通测试） | can_manage_catalog | 永久保留 | 复用 provider-connections 端点 |
| 25 | `vector-settings/page.tsx` 向量服务 | A | B（向量库凭据）+ C（索引重建） | can_manage_catalog | 永久保留 | — |
| 26 | `service-settings/page.tsx` | A | B（QQ/邮箱/支付宝密钥）+ C（非密钥配置） | 平台管理员门 | 永久保留 | 同页混合密钥组与普通配置组 |
| 27 | `login/page.tsx` | 基础设施 | — | — | 永久保留 | admin key 登录，CLI token 也在此签发 |

## 4. A 类端点 → CLI 命令映射表

路径列均为后端完整路径（去掉 `/internal/service` 前缀即代理白名单中的相对路径）。
所有响应统一信封：`{status, message?, data, error_code?, revision}`，CLI 默认输出 `data`。
分页约定统一为 `offset`/`limit`，列表均有上限校验。

### 4.1 总览与诊断域（can_review_diagnostics）

| CLI 命令 | 方法+后端路径 | 后端位置 | 主要查询参数 | 备注/最小字段 |
| --- | --- | --- | --- | --- |
| `npcink overview` | GET `/admin/overview` | service.py:3158 | `usage_window_days`(1-90)、`audit_window_minutes`、`runtime_recent_minutes`、`hosted_model_recent_minutes` | 运营就绪、运行诊断、用量窗口汇总 |
| `npcink diagnostics runtime` | GET `/admin/runtime-telemetry` | service.py:6943 | `recent_minutes`、`limit`(≤100)、`site_id`、`capability`、`since` | 故障维度与原因码 |
| `npcink diagnostics runs` | GET `/admin/runtime-telemetry/runs` | service.py:6973 | 同上 + run 维度 | 单运行证据 |
| `npcink usage runtime` | GET `/admin/runtime-telemetry` | service.py:6943 | 页面 usage-statistics 同源 | 与 diagnostics 共用端点、不同默认参数 |
| `npcink usage quality` | GET `/admin/editor-assist-quality` | service.py:4647 | 时间窗、site | 编辑质量证据 |
| `npcink observability plugin` | GET `/admin/plugin-observability` | service.py:4618 | 窗口、插件、site | — |
| `npcink observability plugin-history` | GET `/admin/plugin-observability/history` | service.py:4580 | 同上 | — |
| `npcink observability media` | GET `/admin/media-observability` | service.py:4672 | 窗口、site | — |
| `npcink observability vector` | GET `/admin/vector-observability` | service.py:4703 | 窗口、site | — |
| `npcink feedback agent` | GET `/admin/agent-feedback` | service.py:4726 | 窗口、质量维度 | — |
| `npcink feedback workflow-metadata` | GET `/admin/agent-workflow-metadata` | service.py:4758 | — | — |
| `npcink audit events` | GET `/audit-events`（service 命名空间） | service.py:6641 | `event_id/site_id/account_id/event_kind/outcome/scope_kind/scope_id/created_from/created_to/limit(≤200)/offset/include_payload` | 时间过滤必须带时区 RFC3339 |
| `npcink audit summary` | GET `/audit-events/summary` | service.py:6722 | 同上 | 聚合计数 |

### 4.2 客户与工单域（can_manage_accounts）

| CLI 命令 | 方法+后端路径 | 后端位置 | 主要查询参数 | 备注 |
| --- | --- | --- | --- | --- |
| `npcink accounts list` | GET `/admin/accounts` | service.py:3683 | `q/status/expires_before/coverage_state/package_kind/top_plan_id/exclude_internal/sort(created_at\|display_name\|risk)/offset/limit(≤500)` | — |
| `npcink accounts get` | GET `/admin/accounts/{account_id}` | service.py:3920 | — | 客户全貌投影 |
| `npcink accounts quota` | GET `/admin/accounts/{account_id}/quota-summary` | service.py:3943 | — | 配额与用量 |
| `npcink accounts credit-ledger` | GET `/admin/accounts/{account_id}/credit-ledger` | service.py:4026 | `limit` | 积分流水 |
| `npcink accounts subscription` | GET `/admin/accounts/{account_id}/subscription` | service.py:4294 | — | 当前订阅 |
| `npcink accounts payment-orders` | GET `/admin/accounts/{account_id}/payment-orders` | commercial_payments_admin.py:33 | 分页 | 支付单 |
| `npcink access list` | GET `/admin/portal-users` | service.py:4055 | — | 门户访问主体 |
| `npcink access audit` | GET `/admin/portal-users/{principal_id}/audit` | service.py:4090 | `limit` | 访问审计 |
| `npcink sites list` | GET `/admin/sites` | service.py:4323 | 过滤/分页 | — |
| `npcink sites get` | GET `/admin/sites/{site_id}` | service.py:4356 | — | 站点详情投影 |
| `npcink support list` | GET `/admin/support-requests` | service.py:3724 | `status/topic/q/attention(\|waiting_for_operator\|overdue)/sort(risk\|updated_at)/limit(≤200)/offset` | — |
| `npcink support get` | GET `/admin/support-requests/{request_id}` | service.py:3762 | — | 含附件元数据 |
| `npcink support attachment` | GET `/admin/support-requests/{request_id}/attachments/{attachment_id}` | service.py:3868 | — | 二进制/签名资源，CLI 仅落盘不回显内容 |

### 4.3 商业与目录域（can_manage_billing / can_manage_catalog）

| CLI 命令 | 方法+后端路径 | 后端位置 | 主要查询参数 | 备注 |
| --- | --- | --- | --- | --- |
| `npcink subscriptions list` | GET `/admin/subscriptions` | commercial_subscriptions_admin.py:178 | 过滤/分页 | — |
| `npcink subscriptions get` | GET `/admin/subscriptions/{subscription_id}` | commercial_subscriptions_admin.py:220 | — | — |
| `npcink coverage queue` | GET `/admin/coverage-work-queue` | service.py:3239 | 队列过滤 | 服务状态工作队列 |
| `npcink plans list` | GET `/admin/plans` | service.py:4467 | — | 套餐目录 |
| `npcink plans get` | GET `/admin/plans/{plan_id}` | service.py:4492 | — | 含版本与参数 |
| `npcink credit-packs list` | GET `/admin/credit-packs` | service.py:2736 | — | 积分包目录 |
| `npcink economics usage` | GET `/admin/economics/usage-by-family` | economics_admin.py:231 | `month` | 按能力族用量 |
| `npcink economics revenue` | GET `/admin/economics/revenue` | economics_admin.py:318 | `month` | 收入口径 |

### 4.4 云资源配置只读域（can_manage_catalog / 平台管理员门）

| CLI 命令 | 方法+后端路径 | 后端位置 | 脱敏说明 |
| --- | --- | --- | --- |
| `npcink ai-resources status` | GET `/admin/ai-resources` | service.py:6108 | 投影自带 `boundary.secret_exposure=masked_status_only`（provider_resources.py:329） |
| `npcink providers list` | GET `/admin/provider-connections` | service.py:5578 | 秘钥键经 `sanitize_config` 剔除（projection.py:23） |
| `npcink providers preflight` | GET `/admin/provider-connections/{connection_id}/delete-preflight` | service.py:5755 | 删除影响面预览，只读 |
| `npcink models references` | GET `/admin/model-references` | service.py:6043 | 支持查询参数 |
| `npcink runtime-profiles list` | GET `/admin/runtime-profiles` | service.py:6130 | — |
| `npcink runtime-profiles probes` | GET `/admin/runtime-profiles/capability-probes/summary` | service.py:6748 | `window_minutes`、`limit` |
| `npcink vector profile` | GET `/admin/site-knowledge-vector-profile` | service.py:5367 | 凭据仅返回 configured/missing 状态 |
| `npcink settings get` | GET `/admin/service-settings` | service.py:4771 | `secrets` 只含 `{configured, display}`（service_settings_projection.py:47-53） |
| `npcink compliance get` | GET `/admin/site-compliance` | site_compliance_admin.py:87 | 合规草稿/公开态 |

### 4.5 当前未对浏览器开放、CLI 可直接复用的只读端点

以下端点不在代理白名单内，浏览器今天也访问不到；P1a 令牌体系落地后可直接纳入 CLI，
无需改动前端：

| CLI 命令 | 方法+后端路径 | 后端位置 | 备注 |
| --- | --- | --- | --- |
| `npcink advisor runtime` | GET `/advisor/runtime` | service.py:3274 | 运行顾问摘要 |
| `npcink advisor commercial` | GET `/advisor/commercial` | service.py:3307 | 商业异常顾问 |
| `npcink advisor routing` | GET `/advisor/routing` | service.py:3340 | 路由评审候选 |
| `npcink advisor site-diagnostics` | GET `/advisor/site-diagnostics` | service.py:3386 | 站点诊断 |
| `npcink advisor operations` | GET `/advisor/operations` | service.py:3419 | 运营关注项 |
| `npcink advisor ops-summary` | GET `/advisor/ops-summary` | service.py:3456 | 值班汇总（另含 preview/history/value 三个 GET，3521/3633/3657） |
| `npcink media audio-jobs` | GET `/admin/audio-jobs/recent`、`/admin/audio-jobs/{run_id}` | service.py:6537、6551 | 音频作业证据 |
| `npcink media image-source-metrics` | GET `/admin/image-source-metrics` | service.py:6576 | 图片来源指标 |

注意：`POST /advisor/ops-summary-review`（service.py:3586）是审阅留痕写操作，
不进入只读 CLI，与 `internal-ai-advisor-v1.md` 的禁止项保持一致。

## 5. B 类：秘钥写入保留清单（永久 Web 入口）

| 页面 | 秘钥/私密内容 | 写入端点 | 现有保护 |
| --- | --- | --- | --- |
| ai-resources | 供应商 API Key、凭据 | POST/PATCH/DELETE `/admin/provider-connections[/{id}]`（5596/5658/5787） | 密文信封加密存储（`app/core/secrets.py`）；GET 投影经 `projection.py:sanitize_config` 剔除秘钥键；删除有 preflight |
| external-services | 搜索/图片第三方服务密钥 | 同上（provider-connections 同一套） | 同上；连通性测试 POST `/test`（5850）不落盘明文 |
| vector-settings | 向量库连接凭据 | PUT `/admin/site-knowledge-vector-profile/vector-store`（5444） | GET 只回 configured/missing |
| service-settings | QQ 登录、邮箱 SMTP、支付宝应用私钥/凭据 | PATCH `/admin/service-settings/{qq-login,email,alipay-payment}`（5074/5148/5274） | `service_settings_projection.serialize` 仅返回状态位；各带 `/test` 验证端点（5121/5195/5321） |

约束（P1/P2 全程不变）：

- 任何 CLI/读 API 不得返回秘钥明文；本地 AI 可见字段以现有投影为白名单边界。
- 秘钥录入继续走浏览器 write-only 表单，CLI 不提供秘钥写入参数。
- service-settings 同页的非密钥组（portal-public、site-relink-policy、accounting-fx、
  platform-preferences、media-recognition-policy、provider-account-spend-budget）
  属 C 类普通配置，P3 可评估 CLI 提案，确认仍在 Web。

## 6. C 类：状态机写与两阶段确认清单

现有两阶段模式（前端证据：`features/admin/accounts/account-create-confirmation.ts`）：
客户端生成幂等键作为 `operation_id` → 写端点创建 unconfirmed 操作 → 独立 confirm 调用
提交 → 返回含 `audit_event_id` 的回执。代理对所有非 GET 请求强制注入
`Idempotency-Key`（route.ts:480-482）。

| 写域 | 创建/变更端点 | 确认端点（后端位置） | 涉及页面 |
| --- | --- | --- | --- |
| 客户创建 | POST `/accounts`（service.py:1918，service 命名空间） | GET `/admin/accounts/creation-operations/{operation_id}`（1953） | accounts 列表 |
| 套餐参数 | PATCH `/admin/plans/{plan_id}`（4530）、POST `/plans`、`/plans/{id}/versions`（2391/2443） | GET `/admin/plans/{plan_id}/parameter-operations/{operation_id}`（4512） | plans |
| 套餐上下架 | PATCH `/admin/plans/{plan_id}/sales`（commercial_subscriptions_admin.py:149） | 同域回执 | plans |
| 积分包目录 | PATCH `/admin/credit-packs`（2770） | GET `/admin/credit-packs/operations/{operation_id}`（2752） | credit-packs |
| 站点激活/暂停/冷却 | POST `/sites/{id}/activate`（2167）、`/suspend`（2192）、PATCH `/admin/sites/{id}/relink-cooldown`（4439） | GET `/admin/sites/{site_id}/operations/{operation_id}`（4421） | sites 详情 |
| 工单操作 | PATCH `/admin/support-requests/{id}`（3893）、POST `/messages`、`/attachments`（3806/3838） | GET `/admin/support-requests/{id}/operations/{operation_id}`（3782） | support 详情 |
| 积分调整 | POST `/admin/accounts/{id}/credit-ledger/adjustments`（4237） | GET 同域 `adjustments/{operation_id}`（4218） | 客户详情 |
| 账号暂停/恢复 | POST `/admin/accounts/{id}/suspend`（1993）、`/restore`（2042） | 对话框显式确认 + 审计 | 客户详情 |
| 订阅变更/暂停/取消/充值 | POST/PATCH `/admin/accounts/{id}/subscription*`（2504/2505/2568/3000）、`/subscriptions/{id}/topup`（2612） | 显式确认 | 客户/订阅详情 |
| 退款与支付对账 | POST `/admin/accounts/{id}/payment-orders/{order_id}/refunds`（commercial_payments_admin.py:52）；mark-paid/mark-succeeded/reconcile（service.py:2844/2922/2979） | 退款创建后需人工 mark-succeeded/reconcile | 客户详情 |
| 运行时配置 | PUT/PATCH `/admin/runtime-profiles`（6365/6366）、POST `/capability-probe`（6147） | 修订号校验 | runtime-profiles |
| 合规发布 | PUT `/admin/site-compliance/draft`（site_compliance_admin.py:105）、POST `/publish`（:150） | 草稿→发布两步 | site-compliance |
| 向量索引重建 | POST `/admin/site-knowledge-vector-profile/index-rebuilds`（5506） | 作业态回执 | vector-settings |
| 关注状态标记 | POST `/admin/plugin-observability/attention-state`（6599） | 单步低风险 | plugin-observability |
| 门户主体停用 | POST `/admin/portal-users/batch-disable`（4115）、`/{id}/disable`（4165） | 显式确认 | 客户详情访问面板 |

待核实项：站点 API Key 的 rotate/revoke/expire 端点（service.py:2284/2324/2356）
与 `/sites/{id}/keys`（2224）当前**不在浏览器代理白名单内**，即现有 admin 页面没有
对应入口。P1a 设计时需确认这些端点的实际调用方，禁止 CLI 令牌默认覆盖。

## 7. 认证、限速与脱敏现状（P1a 输入）

### 7.1 认证链路（两层，均不适合远程 CLI）

1. 后端 admin 端点统一经 `authorize_internal_request`（`app/api/auth.py:736`），
   只校验静态头 `X-Npcink-Internal-Token`，该 token 仅 Next.js 服务端持有
   （route.ts:477 注入），不能下发到本地机器。
2. 浏览器侧：admin key 登录 `POST /admin/auth/login`（routes/auth.py:455）换 cookie JWT，
   代理再做会话校验 + 4 能力位校验 + 显式路径白名单。cookie 通道无法被 CLI 直接使用。
3. 结论：需要新增独立 bearer 凭证体系（scoped、可吊销、短 TTL、带审计），
   并在后端新增与 `authorize_internal_request` 并列的认证依赖，对白名单 GET 端点生效；
   任何写端点收到只读凭证一律 403。

### 7.2 限速现状

- admin 面没有通用速率限制中间件；全仓限速仅存在于门户数据导出
  （`portal_data_export.py:237`）与 TOTP（`portal_totp/service.py:84`）等特定流程。
- P1a 必须为新凭证自带速率限制，不能假设现有限速可复用。

### 7.3 脱敏与秘钥边界（CLI 只读安全的基础，已就绪）

- 供应商连接：[`app/domain/provider_connections/projection.py`](../app/domain/provider_connections/projection.py)
  的 `sanitize_config` 递归剔除所有秘钥键；密文经 `app/core/secrets.py` 信封加密。
- 服务设置：[`app/domain/service_settings_projection.py`](../app/domain/service_settings_projection.py)
  的 `serialize` 对秘钥只返回 `{configured: bool, display: "configured"|"missing"}`。
- AI 资源投影显式声明 `secret_exposure: "masked_status_only"`（provider_resources.py:329）。
- 日志侧另有 `app/core/redaction.py` 全局脱敏，CLI 审计日志应复用同一规则。

## 8. 建议实施顺序与每页下线前置条件

### Wave 1｜纯只读页（G2 通过后首批，风险最低）

1. `audit`（当前 CLI 已有 `audit events` / `audit summary`，适合作为下线流程演练试点）
2. 总览 `page.tsx`（当前 CLI 已有 `overview`）
3. `economics`、`agent-feedback`、`media-observability`、`vector-observability`（需先补对应 CLI 对等范围）
4. `coverage`、`usage-statistics`、`troubleshooting`（需先补对应 CLI 对等范围）

每页前置条件：对应 CLI 命令合入 → 人工抽样比对 CLI 与 Web 数据一致 →
删除页面并同步清理 `admin-ui-manifest.json`、Playwright 配置、i18n 键、
`tests/contract/test_removed_surfaces.py` 等契约资产 → 旧路径返回规范 404。

### Wave 2｜列表页（读取迁移、写入口暂留）

5. `subscriptions` 列表、`support-requests` 列表、`accounts` 列表
6. `plugin-observability`（attention-state 写入口并入精简壳或客户详情域）

### Wave 3｜长期保留的精简 TAB 工作台（不追求全删）

7. 客户详情、站点详情、订阅详情、工单详情、plans、credit-packs、
   runtime-profiles、site-compliance：保留为"一张表格分 TAB + 两阶段确认对话框"。
8. 永久保留：login、service-settings、ai-resources、external-services、vector-settings。

后端端点在整个过程中一律保留（CLI 与精简 Web 共用），不得随页面删除；
如某端点确认无任何调用方，需在独立 PR 中列证据后单独处理。

## 9. 风险与待评审决策点

1. **P1a 已由 PR #1493 合入**：令牌表、scope 模型、签发/吊销入口、审计与限速已有实现；
   当前应补当前 master 的 G1 candidate 证据，不应复制主工作区的旧 0092 草稿。
2. **CLI 输出 schema 当前只冻结五条诊断命令**：overview、runtime、runs、audit events、audit summary。
   其余候选命令的字段级最小集需另行确认，不能因本清单存在就自动进入 P1b。
3. **代理白名单 vs CLI 白名单是两套清单**：CLI 直连后端，需维护独立的只读端点
   白名单（本文件第 4 节只是候选底稿），禁止通配。当前已批准的 CLI 白名单只有 5 条路径；advisor 等扩展另行评审。
4. **附件类二进制端点**（support attachment）CLI 只落盘、不向本地 AI 回显正文，
   避免客户私密内容进入本地模型上下文。
5. **商业冻结约束**：plans/credit-packs/退款相关 CLI 在 P3 之前只读；
   任何提案能力启动前需重新批准，且不得提供 `--yes/--force` 类跳过确认参数。
6. **未挂载端点核实**：第 6 节末的站点 Key 管理端点、audio-jobs 等后端-only 端点，
   后续扩展需先确认调用方再决定是否纳入令牌范围。
7. **测试资产规模**：现有 17 个 admin 相关测试文件与 4 套 Playwright 配置
   （critical/isolated-channels/navigation 等）随 Wave 推进逐页清理，
   后端契约测试不动。
