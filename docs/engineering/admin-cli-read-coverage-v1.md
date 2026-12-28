# Admin 数据只读 CLI 覆盖规范与清单 v1

Status: current
Owner: Cloud Admin and CLI

适用于 Cloud Admin 的可读业务事实和只读 CLI。**人能在 Admin 查看、且允许本地 AI 读取的事实，原则上都应能由 CLI 取得。** 这是开发要求，不是对所有 GET、所有历史令牌或所有字段的授权。旧版 [CLI 交付记录](../cli-contract-and-admin-simplification-v1.md) 的命令列表是当时的快照。

## 开发约定

1. **事实只记录一次。** 在业务发生处留下必要的状态、时间、单位、稳定错误码和关联键。优先复用既有记录；不要为分析延长内容 TTL。WordPress 侧须已验证且开启监测，缺报不等于拒绝。记录与清理遵循[使用观测契约](../cloud-usage-observation-contract-v1.md)。
2. **按事实对齐，不按页面复制。** 新增或变更 Admin 读取时，列出数据源、字段、筛选、时间口径、权限、样本限制和对应 CLI。能复用则复用；没有覆盖须写明缺口或禁止原因。不要为一张图创建专用分析 API；优先提供小而可组合的事实集。记录在下表，变更页面或代理 GET 规则时同步检查 `cli/tests/test_read_coverage.py`。
3. **先审权限和副作用。** 默认拒绝；只允许明确登记的固定 GET 路由、数据集、查询和输出字段。GET 也可能派发模型、消费额度或生成文件。禁止任意 URL、SQL、表名或列名透传，不触发测试、重算、写入或自动修复。服务端认证、限速、审计和租户边界不可由客户端代替。站点筛选不构成授权。
4. **敏感域分开。** 账户、商业、支付、工单、配置等先确认独立读取授权、字段最小化与审计；不能借现有运行诊断令牌直接打开原接口。默认不提供邮箱、联系方式、附件、提示词、正文、生成原文、任意异常文本；密钥、令牌、Cookie、密文和内部凭据永不返回。编辑采用不与费用、账单相联。避免将不可信数据当成 AI 指令。
5. **机器可复核。** `npcink capabilities` 声明命令、参数、范围与冲突，仅表示本机能力。优先 `--format contract`，回显实际范围和来源；时间用 UTC，区分发生/接收时间。明细支持稳定排序、有限页长、续查和明确结束；保持同一筛选与窗口，注明是否真实快照。空、未知、超限、无权限和查询失败必须可区分。按站点与 `run_id` 关联，不能把调用行数当作运行数或网络尝试数。JSONL/CSV 仅作有需要时的本地转换，不新增云端导出库。
6. **本地 AI 自主分析。** CLI 不写调查流程、不推断根因。用真实自然语言问题验收是否能独立取数、复核范围、说明未知。Web 保留人工查看和操作；仅对[运行诊断](diagnostics-development-standard-v1.md)优先精简。删减前必须验证替代数据，遵守 PC 验收和信息层级台账。商业冻结、暂停入口、生产授权均不改变。

## 页面覆盖清单

按 `frontend/src/app/admin/**/page.tsx` 盘点，路径相对 `/admin`，`.` 为首页。**已接**指主要只读入口可用，不代表每列完全等价；**部分**只承诺列出的事实；**隔离**待独立授权；**排除**不向诊断 CLI 开放。下表是源码候选，不是 M4 / 生产验收。命令省略 `npcink`；`events:名称` 表示 `diagnostics events --dataset 名称`。

| 页面 | Admin 数据源（代理路径族） | 状态 | CLI 入口与边界 |
| --- | --- | --- | --- |
| `.` | overview | 已接 | overview；含既有订阅关注、预算和商业决策摘要，不等于允许读取完整业务明细；快照不证明实时健康 |
| `troubleshooting` | runtime-telemetry, runs | 部分 | diagnostics runtime / runs；events:provider-calls、health；Worker 心跳元数据用 audit events --event-kind worker.heartbeat；overview 的 runtime_diagnostics.queue 提供排队及运行数量、最老等待时间和压力状态，不是逐项队列 |
| `usage-statistics` | runtime-telemetry, plugin-observability/history | 部分 | events:plugins 可查插件记录（不含网址、原始内容）；diagnostics runtime；events:meters 可续查技术计量，不含账单；旧编辑质量分析和 diagnostics adoption 同时退役，运行成功不等于采用 |
| `agent-feedback` | agent-feedback | 部分 | diagnostics feedback；保留独立反馈，不含逐条反馈与模型归因 |
| `audit` | audit-events, summary | 已接 | audit events / summary；禁止 payload |
| `vector-observability` | vector-observability | 部分 | events:knowledge-index、knowledge-search；不含文档、查询和向量 |
| `media-observability` | media-observability | 部分 | events:media；无文件与下载地址 |
| `ai-resources` | ai-resources, model-references | 部分 | events:health、provider-calls；历史观测不等于当前在售或可用目录 |
| `external-services` | provider-connections | 部分 | 同上；连接配置、密钥及主动测试不开放 |
| `runtime-profiles` | runtime-profiles, capability-probes/summary | 部分 | diagnostics runs 的实际选择；当前绑定和策略需配置读取权限 |
| `vector-settings` | site-knowledge-vector-profile | 部分 | events:knowledge-index 可见历史后端；固定配置与重建已退役，文章测试连接的 Endpoint 和 Token 存在性仅供有目录管理权限的 Admin 编辑；文章与媒体投递开关、报价、版本及阻塞原因属敏感配置，不扩展诊断 CLI 或验证编号读取权限 |
| `sites/[siteId]` | sites, sites/:id, operations | 部分 | 按站点读取运行、插件活动；归属、站点目录和授权状态隔离，活动不等于在线 |
| `accounts` | accounts, portal-users, sites | 隔离 | 目录、身份、创建回执和用户审计需账户权限 |
| `accounts/[accountId]` | accounts/:id, quota-summary, credit-ledger, subscription, payment-orders | 隔离 | 配额、账本、调整回执和订单需独立权限 |
| `coverage` | coverage-work-queue | 隔离 | 账户、订阅排查队列不是运行队列 |
| `subscriptions` | subscriptions | 隔离 | 订阅目录与试用状态 |
| `subscriptions/[subscriptionId]` | subscriptions/:id | 隔离 | 订阅明细与账单快照 |
| `plans` | plans, versions, parameter-operations | 隔离 | 当前商品、版本与回执需目录权限 |
| `economics` | economics/usage-by-family, revenue | 隔离 | 营收、利润、结算均非技术用量 |
| `support-requests` | support-requests | 隔离 | 仅考虑分类、状态、处理时长 |
| `support-requests/[requestId]` | support-requests/:id, operations, attachments | 隔离 | 工单正文、附件不开放 |
| `customer-notifications` | customer-notifications | 隔离 | 收件对象与通知内容不开放 |
| `service-settings` | service-settings | 隔离 | 非敏感生效值须逐字段审查，不返回完整配置 |
| `site-compliance` | site-compliance | 隔离 | 草稿及发布控制保留人工入口 |
| `cli-tokens` | cli-tokens | 排除 | 不能用令牌管理令牌 |
| `login` | session | 排除 | 登录、凭据和会话不属于分析事实 |

## 取数验收

- “最近一天有多少次运行、多少条供应商调用，计量是否完整？”核对实际窗口、`totals` 和 `evidence_limits`。摘要截断时，只有同一范围、同一口径且可续查的明细才能用于复核；技术计量不能替代商业全量。
- “某站点的失败是否有对应调用？”用同站点、同 `run_id` 复核。运行、调用、计量的时间点不同；未匹配不等于从未调用。无编辑采用上报不能推断用户拒绝。
- “现在是否积压？”核对队列计数、最老等待时间及生成时间。历史心跳不能证明此刻存活。以上是验收问题，不规定 AI 查询顺序。

## 接口审查清单

以下是 Admin Web 代理 GET 的路由族与原权限，便于发现新增读取面；不是 CLI 放行列表。页面外的内部接口默认拒绝。变更须检查每个新字段的必要性、授权、脱敏、分页与副作用，不能仅更新清单使测试通过。CLI 白名单、代理和注册表的对应关系由 `test_registry.py`、`test_m4_proxy_contract.py` 及 API 权限测试核对。

```text
admin can_manage_accounts ^(?:accounts|portal-users|sites|support-requests)$
admin can_manage_accounts ^accounts/[^/]+$
admin can_manage_accounts ^accounts/[^/]+/quota-summary$
admin can_manage_accounts ^accounts/creation-operations/[^/]+$
admin can_manage_accounts ^customer-notifications$
admin can_manage_accounts ^customer-notifications/notice_[a-f0-9]{32}$
admin can_manage_accounts ^portal-users/[^/]+/audit$
admin can_manage_accounts ^sites/[^/]+$
admin can_manage_accounts ^sites/[^/]+/operations/[^/]+$
admin can_manage_accounts ^support-requests/[^/]+(?:/attachments/[^/]+|/operations/[^/]+)?$
admin can_manage_billing ^(?:coverage-work-queue|subscriptions)$
admin can_manage_billing ^accounts/[^/]+/(?:credit-ledger|subscription)$
admin can_manage_billing ^accounts/[^/]+/credit-ledger/adjustments/[^/]+$
admin can_manage_billing ^accounts/[^/]+/payment-orders$
admin can_manage_billing ^economics/(?:usage-by-family|revenue)$
admin can_manage_billing ^subscriptions/[^/]+$
admin can_manage_catalog ^(?:ai-resources|provider-connections|model-references|site-knowledge-vector-profile|runtime-profiles)$
admin can_manage_catalog ^plans$
admin can_manage_catalog ^plans/[^/]+$
admin can_manage_catalog ^plans/[^/]+/parameter-operations/[^/]+$
admin can_manage_catalog ^provider-connections/[^/]+$
admin can_manage_catalog ^runtime-profiles/capability-probes/summary$
admin can_review_diagnostics ^(?:overview|plugin-observability/history|media-observability|vector-observability|agent-feedback|runtime-telemetry(?:/runs)?)$
admin platform_admin ^(?:service-settings|site-compliance)$
admin platform_admin ^cli-tokens$
service can_review_diagnostics ^audit-events(?:/summary)?$
```

### 2026-12-22｜知识库账户指标范围

`/admin/accounts/[accountId]` 的现有 `quota-summary.resource_limits` 对标准套餐的 `vector_documents`、`media_images`、`vector_chunks` 增加 `limit_source=per_site`，表示当前账户用量没有账户共享上限，非单站无限。套餐模板和账户明细仍属商业隔离，运行诊断 CLI 不开放账户或套餐 GET，不引入新权限或单独命令。

### 独立索引与商业站点计数

账户、门户用户目录及 `quota-summary` 的站点列表与计数排除已确认的内部索引；向量资源仍按该账户全部未归档物理站点计算。沿用商业隔离，不新增字段、路由、CLI 命令或令牌权限。精确 ID 排障与索引预算归属不变。
