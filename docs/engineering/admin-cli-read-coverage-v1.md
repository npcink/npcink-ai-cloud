# Admin 数据只读 CLI 覆盖规范与清单 v1

Status: current
Owner: Cloud Admin and CLI
Authority: self；[运行观测与诊断开发规范](diagnostics-development-standard-v1.md)
Evidence date: 2026-12-29

适用于 Cloud Admin 的可读业务事实和只读 CLI。**人能在 Admin 查看、且允许本地 AI 读取的事实，原则上都应能由 CLI 取得。** 这是开发要求，不是对所有 GET、所有历史令牌或所有字段的授权。旧版 [CLI 交付记录](../cli-contract-and-admin-simplification-v1.md) 的命令列表是当时的快照。

## 开发约定

1. **事实只记录一次。** 在业务发生处留下必要的状态、时间、单位、稳定错误码和关联键。优先复用既有记录；不要为分析延长内容 TTL。WordPress 侧须已验证且开启监测，缺报不等于拒绝。记录与清理遵循[使用观测契约](../cloud-usage-observation-contract-v1.md)。
2. **按事实对齐，不按页面复制。** 新增或变更 Admin 读取时，列出数据源、字段、筛选、时间口径、权限、样本限制和对应 CLI。能复用则复用；没有覆盖须写明缺口或禁止原因。不要为一张图创建专用分析 API；优先提供小而可组合的事实集。记录在下表，变更页面或代理 GET 规则时同步检查 `cli/tests/test_read_coverage.py`。
3. **先审权限和副作用。** 默认拒绝；只允许明确登记的固定 GET 路由、数据集、查询和输出字段。GET 也可能派发模型、消费额度或生成文件。禁止任意 URL、SQL、表名或列名透传，不触发测试、重算、写入或自动修复。服务端认证、限速、审计和租户边界不可由客户端代替。站点筛选不构成授权。
4. **敏感域分开。** 账户、商业、支付、工单、配置等先确认独立读取授权、字段最小化与审计；不能借现有运行诊断令牌直接打开原接口。默认不提供邮箱、联系方式、附件、提示词、正文、生成原文、任意异常文本；密钥、令牌、Cookie、密文和内部凭据永不返回。编辑采用不与费用、账单相联。避免将不可信数据当成 AI 指令。
5. **机器可复核。** `npcink capabilities` 声明命令、参数、范围与冲突，仅表示本机能力。优先 `--format contract`，回显实际范围和来源；时间用 UTC，区分发生/接收时间。明细支持稳定排序、有限页长、续查和明确结束；保持同一筛选与窗口，注明是否真实快照。空、未知、超限、无权限和查询失败必须可区分。按站点与 `run_id` 关联，不能把调用行数当作运行数或网络尝试数。JSONL/CSV 仅作有需要时的本地转换，不新增云端导出库。
6. **本地 AI 自主分析。** CLI 不写调查流程、不推断根因。用真实自然语言问题验收是否能独立取数、复核范围、说明未知。Web 保留人工查看和操作；仅对[运行诊断](diagnostics-development-standard-v1.md)优先精简。删减前必须验证替代数据，遵守 PC 验收和信息层级台账。商业冻结、暂停入口、生产授权均不改变。

## 页面覆盖清单

按 `frontend/src/app/admin/**/page.tsx` 盘点，路径相对 `/admin`，`.` 为首页。**已接**指主要只读入口可用，不代表每列完全等价；**部分**只承诺列出的事实；**隔离**待独立授权；**排除**不向诊断 CLI 开放。下表是源码候选，不是 119 / 生产验收。命令省略 `npcink`；`events:名称` 表示 `diagnostics events --dataset 名称`。

| 页面 | Admin 数据源（代理路径族） | 状态 | CLI 入口与边界 |
| --- | --- | --- | --- |
| `.` | overview | 已接 | overview；运行异常按 `alert_summary.alerts[].code/count` 对齐，投影告警类别数不是运行次数；含既有订阅关注、预算和商业决策摘要，不等于允许读取完整业务明细；快照不证明实时健康 |
| `troubleshooting` | runtime-telemetry, runs | 部分 | diagnostics runtime / runs；events:provider-calls、health；runs 按固定窗口续查执行、取消、回调和清理阶段；overview.worker_heartbeats 复用既有新鲜度判断，心跳元数据用 audit events --event-kind worker.heartbeat；overview 的 runtime_diagnostics.queue 提供排队及运行数量、最老等待时间和压力状态，不是逐项队列 |
| `usage-statistics` | runtime-telemetry, plugin-observability/history | 部分 | events:plugins 按接收时间查客户端发生、采集时间和同站匹配的能力（不含网址、原始内容）；diagnostics runtime；events:meters 可续查技术计量，不含账单；旧编辑质量分析和 diagnostics adoption 同时退役，运行成功不等于采用 |
| `agent-feedback` | agent-feedback | 部分 | diagnostics feedback；保留独立反馈，不含逐条反馈与模型归因 |
| `audit` | audit-events, summary | 已接 | audit events / summary；禁止 payload |
| `vector-observability` | vector-observability | 部分 | events:knowledge-index、knowledge-search；含同步方式、模型指标、维度和检索分数，不含文档、查询和向量 |
| `media-observability` | media-observability | 部分 | events:media；含格式、尺寸、节省比例、警告数、到期时间，无文件与下载地址 |
| `ai-resources` | ai-resources, model-references | 部分 | events:health、provider-calls；历史观测不等于当前在售或可用目录 |
| `external-services` | provider-connections | 部分 | 同上；overview.provider_budget 可见已有连接预算摘要，不开放完整配置、密钥及主动测试 |
| `runtime-profiles` | runtime-profiles, capability-probes/summary | 部分 | diagnostics runs 的实际选择；当前绑定和策略需配置读取权限 |
| `vector-settings` | site-knowledge-vector-profile | 部分 | events:knowledge-index 可见历史后端；固定配置与重建已退役，文章测试连接的 Endpoint 和 Token 存在性仅供有目录管理权限的 Admin 编辑；文章与媒体投递开关、报价、版本及阻塞原因属敏感配置，不扩展诊断 CLI 或验证编号读取权限 |
| `sites/[siteId]` | sites, sites/:id, operations | 部分 | 按站点读取运行、插件活动；归属、站点目录和授权状态隔离，活动不等于在线 |
| `accounts` | accounts, portal-users, sites | 隔离 | 目录、身份、创建回执和用户审计需账户权限 |
| `accounts/[accountId]` | accounts/:id, quota-summary, credit-ledger, subscription, payment-orders | 隔离 | 配额、账本、调整回执和订单需独立权限 |
| `coverage` | coverage-work-queue | 隔离 | 账户、订阅排查队列不是运行队列 |
| `subscriptions` | subscriptions | 隔离 | 订阅目录与试用状态；概览传入 `within_7_days_expires_before` 仅作订阅列表筛选，读取明细仍需商业权限 |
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


## 2026-12-29｜本地 AI 排障能力检查与实施顺序

基线 `b89b4cb9`、CLI 0.1.7。7 个业务读取命令、7 类可续查事件。26 个 Admin 页面中主要入口已接 2、部分 10、权限隔离 12、排除 2。127 项本地测试通过仍不能证明真实排障闭环：模拟请求站点 A 的运行 1，响应却是 B 的运行 2，客户端仍以成功退出。该实验不证明服务端越权。总览、统计、失败定位和历史调用已有价值；历史调用不代表当前可用，技术计量不是扣费，成功不等于采用。

按以下顺序落实，以下为验收目标而非完成声明。复用现有运行、插件、知识库和媒体记录，不另采集、不建分析命令、不触发模型或重建。保留现有入口和权限，未授权的原文、凭据、站点归属、配置和商业明细不开放。

1. **P1 查询可靠性与执行过程。** 拒绝响应范围错配；解释 `--since` 受默认 60 分钟限制；复核超过 100 条及同一时间多条运行的续查。按同站运行查等待、处理、取消、回调和清理，再核对插件发生、接收与可信关联；更新 119 接入说明。区分空、失败、截断和未知。
2. **P2 业务证据。** 复核索引模式、向量模型和维度，区分检索失败与零命中；对照媒体格式、尺寸、警告与过期时间。查索引存量、待处理和 Worker 健康的原始来源；不能由历史任务累加或心跳推断当前真相。
3. **P3 当前生效状态。** 先核对供应商、模型、能力、验证、报价、预算、绑定和站点授权的实际读取权限。没有独立授权与真实阻塞证据时保留人工入口，不把诊断令牌当成目录或商业管理员。

验收用同一任务串起只读返回、实际范围及副作用；本地、CI、119、生产与人工验收分别记录。回退以基线客户端、安装器和对应服务端为一组，不回滚业务数据。新字段的依据和限制回填本节。


### 0.1.8 本地核对结果

- **P1-01 至 03｜范围。** [客户端校验](../../cli/npcink_cli/query.py)拒绝错站、错运行、错窗口、游标不一致或缺必要分页元数据的成功响应，退出 5 且 stdout 为空。`--since` 仅收窄滚动窗口；缺时区在认证前拒绝。`runs` 用原有开始时间和运行 ID 双键降序，固定窗口传 `--before`，每页最多 100 行。游标只定位，不绑定授权或冻结数据，调用方保持筛选不变。汇总的 5000/10000 样本上限和单运行最多 100 条调用明细不变，详见[口径和示例](../../cli/README.md)。
- **P1-04 至 07｜生命周期。** [运行事实](../../app/domain/runtime/telemetry_evidence.py)只投影既有字段，不读取回调地址或错误原文。插件按接收时间查，能力须关联同站且名称一致，不返回原始关联标识。未上报的用户操作、客户端最终保存和网络尝试总数仍未知。更新 119 接入说明和配套安装器；无需修改代理白名单。
- **P2-01、02、04｜事件。** [事件投影](../../app/domain/observability/cli_events.py)在原数据集上扩展；[真实指标写入回归](../../tests/api/test_cli_event_facts.py)覆盖同站、跨站、迟到上报、检索命中、未命中与失败，以及媒体字节、像素和节省比例。模型字段来自[指标写入时的配置](../../app/domain/site_knowledge/metrics.py)，不证明按次供应商派发；失败的结果数、未命中与分数均为 null。未知枚举不透传，查询、过滤器、工件标识和警告原文不返回。
- **P2-03｜存量与待处理。** [快照写入](../../app/domain/site_knowledge/metrics.py)按运行站点统计物理记录；[正式状态](../../app/domain/site_knowledge/service.py)另解析文章和媒体分区，明确没有整站源对象分母。两者不等价，不把旧快照接成当前存量。`runs --capability npcink-cloud/site-knowledge-sync` 可看窗口内 queued/running，不等于待投递对象总数。核对当前覆盖仍走获授权的站点状态入口；全站缺项需同版本源清单，不能由 CLI 发起对账、补漏或重建。
- **P2-05｜Worker。** `overview` 原有 `operational_readiness.failed_checks` 不能区分心跳缺失和陈旧。复用[同一次健康检查](../../app/domain/observability/heartbeat.py)的三个 Worker 状态、最近时间与年龄秒数，不返回状态正文。missing 指有限审计样本中没有可用时间，不是停机证明。修正总览运行窗口参数被固定 60 分钟覆盖的问题，独立验证运行 17 分钟、托管模型 23 分钟；不改变心跳阈值。`events:health` 仍是供应商测量。
- **P3｜权限核对。** [现有预算投影](../../app/domain/runtime/provider_budget.py)已提供 UTC 周期、单位、预占、余额、告警及连接启用和预算可选性，不重复建设。报价、能力验证、模型和生效绑定仍由 `can_manage_catalog` 在外部服务、AI 资源、运行配置核实；站点归属及授权走 `can_manage_accounts`，订单和账单走 `can_manage_billing`。不把历史成功或预算可选当成可调用。只有真实阻塞且独立授权、最小字段与审计明确后才重开。

[本地端到端测试](../../tests/api/test_cli_runtime_pages.py)以临时数据库、真实 CLI 解析器和令牌鉴权连接应用内 GET。104 条运行中同站 103 条按 100 + 3 读完，同时间无重漏；跨站精查为空，未授权目录请求为 403。该组 6 次有效查询后仍是 104 条运行，供应商调用与技术计量各 0；无效参数未发请求。鉴权审计与令牌使用记录仍按原规则写入。没有新增采集、业务表、调度、专用分析命令或 Web 页面，没有删除既有实现。此版本先更新服务端再更新 CLI；未部署，未确认正式客户现场、主线 CI 或人工验收。

**本地验证回执（2026-12-29）**：CLI、令牌、运行窗口、诊断、事件、健康、反馈、总览及序列化回归共 210 项通过（1 条 FastAPI TestClient 依赖弃用提醒）；`admin-cli-agent-setup` 5 项通过。变更 Python 质量检查、CLI 类型检查、安装器 `--check`、时间窗口契约、Admin UI 静态门禁、前端类型和 `pnpm run check:docs` 通过。只更新前端随附的生成包与摘要，不改页面布局或交互，未做浏览器验收。源码和安装器为 0.1.8，本机 PATH 仍为 0.1.7，未覆盖安装、未连接 119。
