# Admin 数据只读 CLI 覆盖规范与清单 v1

Status: current
Owner: Cloud Admin and CLI
Authority: self；[运行观测与诊断开发规范](diagnostics-development-standard-v1.md)
Evidence date: 2027-01-01

适用于 Cloud Admin 的可读业务事实和只读 CLI。**人能在 Admin 查看、且允许本地 AI 读取的事实，原则上都应能由 CLI 取得。** 这是开发要求，不是对所有 GET、所有历史令牌或所有字段的授权。旧版 [CLI 交付记录](../cli-contract-and-admin-simplification-v1.md) 的命令列表是当时的快照。

## 开发约定

1. **事实只记录一次。** 在业务发生处留下必要的状态、时间、单位、稳定错误码和关联键。优先复用既有记录；不要为分析延长内容 TTL。WordPress 侧须已验证且开启监测，缺报不等于拒绝。记录与清理遵循[使用观测契约](../cloud-usage-observation-contract-v1.md)。
2. **按事实对齐，不按页面复制。** 新增或变更 Admin 读取时，列出数据源、字段、筛选、时间口径、权限、样本限制和对应 CLI。能复用则复用；没有覆盖须写明缺口或禁止原因。不要为一张图创建专用分析 API；优先提供小而可组合的事实集。记录在下表，变更页面或代理 GET 规则时同步检查 `cli/tests/test_read_coverage.py`。
3. **先审权限和副作用。** 默认拒绝；只允许明确登记的固定 GET 路由、数据集、查询和输出字段。GET 也可能派发模型、消费额度或生成文件。禁止任意 URL、SQL、表名或列名透传，不触发测试、重算、写入或自动修复。服务端认证、限速、审计和租户边界不可由客户端代替。站点筛选不构成授权。
4. **敏感域分开。** 账户、商业、支付、工单、配置等先确认独立读取授权、字段最小化与审计；不能借现有运行诊断令牌直接打开原接口。默认不提供邮箱、联系方式、附件、提示词、正文、生成原文、任意异常文本；密钥、令牌、Cookie、密文和内部凭据永不返回。编辑采用不与费用、账单相联。避免将不可信数据当成 AI 指令。
5. **机器可复核。** `npcink capabilities` 声明命令、参数、范围与冲突，仅表示本机能力。优先 `--format contract`，回显实际范围和来源；时间用 UTC，区分发生/接收时间。明细支持稳定排序、有限页长、续查和明确结束；保持同一筛选与窗口，注明是否真实快照。空、未知、超限、无权限和查询失败必须可区分。按站点与 `run_id` 关联，不能把调用行数当作运行数或网络尝试数。JSONL/CSV 仅作有需要时的本地转换，不新增云端导出库。
6. **本地 AI 自主分析。** CLI 不写调查流程、不推断根因。用真实自然语言问题验收是否能独立取数、复核范围、说明未知。Web 保留人工查看和操作；仅对[运行诊断](diagnostics-development-standard-v1.md)优先精简。删减前必须验证替代数据，遵守 PC 验收和信息层级台账。商业冻结、暂停入口、生产授权均不改变。

## 第七条清理轨道｜先验证 CLI，再评估 Web 重复分析（只读计划）

**当前只盘点，不授权移除。** 仅限 Cloud 运行观测与诊断。下表的「已接」不是整页替代证明；以下任务仍须逐项对照。优先检查已有重复计算、转换和请求，不恢复已退役图表，不为凑齐覆盖率扩权。

1. **先固定对照范围。** 记录 Web 入口、当前消费者、服务端与客户端版本、各自权限、同站点、UTC 窗口、筛选、单位、分页结束和留存限制。用既有脱敏样本对照 Web 与 CLI 原始事实，让本地 AI 独立回答同一问题。分开标注源码、目标环境与人工 PC 证据；版本漂移或样本不全时，不判等价。
2. **按任务验证，不按命令计数。**
   - 哪些运行异常、影响多大？对照 `troubleshooting` 与 `overview`、`diagnostics runtime`、`diagnostics runs`，核对异常数与运行数、最近发生、排队和回调状态。队列摘要不能替代逐项证据。
   - 哪次检索用了什么模型？向量改动合入并在目标环境生效后，对照 `vector-observability` 与 `knowledge-search`、`knowledge-index`、`provider-calls`。搜索和索引分别按各自的站点及 `run_id` 关联调用，不假定两者是同一运行。区分未解析、已解析未调用、调用失败、成功未命中与命中；`unknown` 和过滤后的 `null` 不得解释为零调用。`resources bindings` 是配置与契约，不证明派发；检索后端名称也不证明已发请求。
   - 重放是否重复计量？对照 `usage-statistics` 与 `plugins`、`meters`、`provider-calls`，区分插件接收时间和运行时间，按运行、调用 ID 与计量项分别核数。技术计量不证明商业扣费，查询失败、无权、截断和无记录不能合并为零。
3. **再决定保留或提议移除。** Web 常显异常、影响范围、最近发生、阻塞原因与样本限制，保留精确运行定位、复制交接、必要确认及操作入口。权限隔离、独有信息、未覆盖或结果不一致的部分一律保留。只对已证明等价的重复分析列出能少维护的具体实现、剩余调用方和替代入口；没有实质收益就停止。
4. **另行批准后才实施。** 在原记录按[简化流程](system-simplification.md)先独立提交归档，写明基线、替代证据、回退点及重开条件。移除后复核旧引用、保留路径、异常和权限拒绝，按[PC 范围](../frontend-pc-scope-and-selective-verification-v1.md)回归并更新[信息层级台账](../admin-information-hierarchy-implementation-ledger.md)。不以隐藏页面或把分析搬入 CLI 代替减少维护。

### 联合验证清单与证据边界（2026-12-30）

- **本地已核对**：[事件投影测试](../../tests/api/test_cli_event_facts.py)在同站同窗放入两次不同运行。索引准入失败的模拟源值为 `unknown`、维度 0；CLI 的 `embedding_model` 保留 `unknown`，`embedding_provider` 与 `vector_backend` 不在允许值中，返回 `null`。`null` 只能说明无可用值，不能反推是未解析还是被过滤。另一次搜索超时能按 `run_id` 对齐供应商、模型及错误，不串入前一次索引。无需扩大允许值或令牌权限。
- **候选非现场**：主线基线 `016313fb` 的定向检查 6 项通过；将上述测试放入 #1676 `5cacf837` 隔离副本，与精确调用和计量过滤、原生文章签名测试合跑 13 项通过。两批有重叠。模拟的未调用、失败、成功与重放证据不等于整条 PR 通过或真实资源验收。
- **合并后待核**：固定合并 SHA 和实际服务版本，用同站新样本复核搜索、索引及调用的关联；按 `provider_call_id` 对照技术计量，比较重放前后新增的调用与计量，缺回执标未知。不为取证触发付费、重建或回填历史。无新样本时保留待验，不据此删除 Web 入口。

## 页面覆盖清单

按 `frontend/src/app/admin/**/page.tsx` 盘点，路径相对 `/admin`，`.` 为首页。**已接**指主要只读入口可用，不代表每列完全等价；**部分**只承诺列出的事实；**隔离**待独立授权；**排除**不向诊断 CLI 开放。下表是源码候选，不是 119 / 生产验收。命令省略 `npcink`；`events:名称` 表示 `diagnostics events --dataset 名称`。

| 页面 | Admin 数据源（代理路径族） | 状态 | CLI 入口与边界 |
| --- | --- | --- | --- |
| `.` | overview | 已接 | overview；运行异常按 `alert_summary.alerts[].code/count` 对齐，投影告警类别数不是运行次数；含既有订阅关注、预算和商业决策摘要，不等于允许读取完整业务明细；快照不证明实时健康 |
| `troubleshooting` | runtime-telemetry, runs | 部分 | diagnostics runtime / runs；events:provider-calls、health；runs 按固定窗口续查执行、取消、回调和清理阶段；overview.worker_heartbeats 复用既有新鲜度判断，心跳元数据用 audit events --event-kind worker.heartbeat；overview 的 runtime_diagnostics.queue 提供排队及运行数量、最老等待时间和压力状态，不是逐项队列 |
| `usage-statistics` | runtime-telemetry, plugin-observability/history | 部分 | events:plugins 按接收时间查客户端发生、采集时间和同站匹配的能力；无关联的 Toolkit 本地回调失败仅按同站上报能力在页内分组，不返回自报名称、错误详情或跨页标识；diagnostics runtime；events:meters 可续查技术计量，不含账单；旧编辑质量分析和 diagnostics adoption 同时退役，运行成功不等于采用 |
| `agent-feedback` | agent-feedback | 部分 | diagnostics feedback；保留独立反馈，不含逐条反馈与模型归因 |
| `audit` | audit-events, summary | 已接 | audit events / summary；禁止 payload |
| `vector-observability` | vector-observability | 部分 | events:knowledge-index、knowledge-search；含同步方式、模型指标、维度和检索分数；knowledge-search 的 vector_backend 为本次选择（含 milvus，并非已发 RPC），索引与快照仍为存储配置，历史行不回填，不含文档、查询和向量 |
| `media-observability` | media-observability | 部分 | events:media；含格式、尺寸、节省比例、警告数、到期时间，无文件与下载地址 |
| `ai-resources` | ai-resources, model-references | 部分 | events:health、provider-calls；另授权 resources models 读托管实例、有效期内证据和目录报价，不代表所有供应商在售模型 |
| `external-services` | provider-connections | 部分 | overview.provider_budget；另授权 resources providers 读连接状态、选择、目录交接、预算关联与来源价格，不开放完整配置、密钥及主动测试；智谱沿用此连接与预算读取，通用模型不支持不等于密钥失效。开发表单固定地址仅用于配置，不扩展令牌权限 |
| `runtime-profiles` | runtime-profiles, capability-probes/summary | 部分 | diagnostics runs 的实际选择；另授权 resources profiles 读文本来源、独立视觉配置和有效候选、策略摘要（视觉证据失效仅保留配置，不扩大读取权限），不开放探测原文 |
| `vector-settings` | site-knowledge-vector-profile | 部分 | 0.2.1 `resources bindings` 仅限另授权的全局模型和原生契约；events:knowledge-index 可见历史后端；固定配置与重建已退役，文章测试连接的 Endpoint 和 Token 存在性仅供有目录管理权限的 Admin 编辑；文章与媒体投递开关、搜索授权与可管理状态、报价、版本及阻塞原因属敏感配置，不扩展诊断 CLI 或验证编号读取权限；换钥核验是内部付费写操作，CLI 仅沿用 audit events 摘要，不开放回执载荷或派发 |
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

### 2026-12-31｜主线配套与未验项

- **版本。** `8821579f` 包含 #1672、#1677 和 #1676。安装器一致性及清单摘要通过；对比两个实际客户端的 `capabilities`，0.2.1 保留 0.2.0 的 10 个 GET 命令，仅增加 `resources bindings`。本地并行安装不改变默认入口或令牌；主线支持不等于目标服务已部署。旧服务拒绝时保留错误，不换管理接口。
- **一次检索能证明什么？** 复核独立候选 `115a8abc` 留存期内的脱敏响应，父运行仍在途，同站子运行与搜索事件 ID 一致，检索成功命中 1 条，指标为 Qwen3-VL-Embedding-8B、Milvus。父子投影各有 0 条调用，子运行没有计量标记；不能据此证明真实外发、免费、最终结算或父任务完成。该绑定依赖托管运行写入，不在上述主线，客户端升级不能补出关联。
- **有计量却没有供应商调用？** 以 12 月 23 日的 4 次同步失败为问题来源，本地合成两次运行，只对照读取口径，不模拟历史根因。同站同窗、均无调用记录，分别仅写入 `runs` 或 `vector_chunks`。4 次本地 CLI GET 均成功，两次运行的[计量标记](../../app/domain/runtime/telemetry_evidence.py)均为真，[技术明细](../../app/domain/observability/cli_events.py)分别为 1 条和 0 条。[索引计量](../../app/domain/site_knowledge/metrics.py)不在该明细范围内。不能据此推断历史 4 次的计量类型、外发或收费。已补 CLI 用法，不扩展账本权限。
- **失败阶段复核（取代仅凭适配器建议新增字段的结论）。** `cf3d1338` 上直接调用[适配器](../../app/adapters/providers/siliconflow.py)，输入含多余字段与模拟 HTTP 400 经过通用异常转换都可显示 `provider.invalid_request`。但知识库搜索的远程嵌入实际先经[预算校验](../../app/domain/runtime/provider_budget.py)，再由[分段执行器](../../app/domain/runtime/provider_execution.py)记录调用，不走该通用转换。使用搜索用途、SQLite、模拟传输及现有 CLI 事件投影复核两例：
  - 多余字段在调用前被拒绝，执行器报 `provider.budget_configuration_missing`；模拟发送、预占、调用及计量均为 0。这个错误码不单指预算缺失。
  - 合法输入收到模拟 HTTP 400，执行器报 `provider.invalid_request`；模拟发送 1 次，`provider-calls` 1 条、`meters` 中 `provider_calls` 1 条。日、月两条预算记录实际成本未知，未写 `cost_cny`，不是免费。适配器收到的 HTTP 状态未写入该路径的计量，不能从调用记录还原具体响应码。
  - 现有证据可以区分这对样本，无需新增命令或阶段字段。此为分段执行到事件投影的离线复核，不是整次搜索、真实 CLI 鉴权或历史 10 次失败的根因证明。其他路径不能从缺少调用记录倒推未发送。仅在新的实际故障确因缺少响应阶段而无法定位时重开。
- **为何未读取隔离 G2 样本？** [签发接口](../../app/api/routes/admin_cli_auth.py)只接受标签及资源读取开关；[普通令牌](../../app/api/admin_cli_auth.py)固定允许 7 个 GET，[有效期](../../app/core/config.py)由服务端统一设置（默认 30 天、最短 300 秒）。不能逐令牌限定本次两个路径、站点及短时窗口。未签发、未访问现场；旧父运行窗口已过。下次获准联调前先确认隔离构建、授权范围、撤销方式与窗口，任一不符即停。仅用 `runtime-telemetry/runs` 与 `diagnostic-events`，先核对有效父子，再按独立运行核对增量、撤回、失败与未命中、恢复及重放计量。不延长留存、不补跑。
- **Web 保留。** 26 个页面的源码清单仍为已接 2、部分 10、隔离 12、排除 2。运行诊断、用量、向量观测和反馈均只部分覆盖。优先对照运行及调用明细；[计量](../../app/domain/observability/cli_events.py)仅按同站运行和匹配的调用 ID 关联，不能替代积分账本。反馈聚合不能证明单次编辑采用或保存。未获同范围现场及人工证据，不移除页面或操作入口。

### 2026-12-31｜119 常驻验收和诊断交接

**验收范围。** 常驻 API/Web 在 `d0db2670` 时核对安装包后将本机默认 `npcink` 切至 0.2.1，保留 0.2.0 回退入口。随后按 #1682 更新至 `a1063c3e`，两端版本、健康及回退点 `d0db2670` 已核实。原授权下 `overview`、`resources bindings`、`diagnostics runs` 和 `diagnostics events` 均可读。一次同站、同 `run_id` 历史查询关联 1 条运行、1 条搜索、2 条调用和 7 条可见计量。常驻读取不补齐上面的隔离 G2 验收，也不代表生产或人工验收。

**固定窗口：2026-12-24 10:46 至 12-31 10:46 UTC。** 25 条运行、23 条供应商调用；最新运行早于本次切换。11 次搜索中 8 次有搜索事件，事件仍显示 `postgres_json` 和 `deterministic-v1`，同站同运行调用记录为 Qwen Embedding 和 Rerank；另 3 次仅见 Embedding 调用，缺搜索事件，不能判为未命中。无索引事件。用切换后的自然样本复核实际派发，不为验收重建或付费补跑。

- **先按运行归因，再判断影响。** 15 条需要供应商证据的运行中 12 条有关联计量。3 条未计量均为 `admin.article-connection-probe`；1 条运行失败与 1 条供应商错误来自同一次探测，不是两个独立事故。先核对探测的计量义务、供应商预算与用户扣费，再判断告警是否应调整；不按名称排除，不补造零费用。
- **汇总和明细不能直接相减定性。** `diagnostics runtime` 统计 105 条计量，`events --dataset meters` 仅见 83 条。先核对[明细允许的事件和计量键](../../app/domain/observability/cli_events.py)、时间、分页和留存；无法从差额认定具体类型、漏计或重复收费。
- **站点事实仍有缺口。** `resources bindings` 的 `site_binding: not_inspected` 不是未绑定。[向量交接](native-media-milvus.md)中的站点归属、文章和媒体投影就绪及积压结论另经受限只读核对，不是普通 CLI 的能力。先检查现有 Admin 读取契约能否在原权限内分别说明站点资格、投递、搜索和投影状态；集合结构正常不能证明数据完整或实际检索成功。
- **G2 恢复点（已收尾）。** `656e474d` 时仅有 #1688 的绑定写入，尚无精确读取。下节的合并和归档结果取代当时保留锁定工作树的安排。

#### 2026-12-29 文章连接探测复核（119，取代下文 0.1.8 的初判）

**为什么预算已结算，诊断仍报未计量？** 12 月 31 日用 CLI 0.2.1 对 119 API `5c4c6fe2` 复核上述固定窗口，按同站 `run_id`、`provider_call_id` 对齐已读完的调用和计量明细。其余 20 条调用各有一条 `provider_calls`，三次探测均没有，`provider_cost_cny` 也均为 `unknown`。原始开发执行回执显示，一次性脚本预占预算后直接请求供应商，消费结算证明并手写调用记录，跳过了[标准计量写入](../../app/domain/commercial/mixins/_runtime_mixin.py)。Embedding 和两次 Rerank 的 Cloud 结算分别为 ¥0.00001260、¥0.00001113、¥0.00001113，合计 ¥0.00003486。这不是供应商最终账单，也不证明用户扣费；未另查数据库或补写历史记录。

**失败发生在哪一步？** 首次 Rerank 收到 HTTP 200 后，脚本校验响应时抛出 `KeyError`，未记录缺失的键。脚本强制读取 `model`；约 28 秒后另一次探测改用[正式解析器](../../app/domain/site_knowledge/rerankers.py)，响应无 `model` 仍通过。两次同站同模型、实例标识不同，不是自动重试的证据。不能据此认定供应商中断或持续恢复。

**处理决定。** 保留计量缺口告警，不按名称豁免、不回填零成本。获准实发时复用正式派发、解析和结算路径，不手工拼装业务账本。后续 [#1703 的固定 VL 凭据探测](../../app/domain/site_knowledge/credential_probe.py)保留预算与审计回执，不验证 Rerank，也不恢复站点授权。现有 CLI 可关联的事实不另建分析命令；只有正式路径再现漏计或误报才重开。站点静态投递资格不能代替文章和媒体各自的投影就绪检查。

### 托管检索父子归因（#1692 已合入 master，`e5dec35f0`）

**读取。** 同站、同操作者的并发任务可有相同工具 ID、查询和结果，不能按时间猜测。已有父 `run_id` 时，用 `diagnostics runs --site-id <站点> --run-id <父运行>` 精确查托管运行，不附加能力或异常过滤。仅 CLI 令牌可见可空的 `managed_search_run_id`；列表、其他运行和非 CLI 请求不增加字段。按同站和子 ID 复用 `runs` 及相同时间窗的 `events`（`knowledge-search`、`provider-calls`、`meters`）。不把 `task_id` 当父运行 ID，不把技术计量当供应商成本或用户扣费。

**边界。** [写入端](../../app/domain/runtime/managed_agent.py)核对原签名身份、待处理调用、请求指纹及回执；[读取端](../../app/domain/runtime/managed_search_evidence.py)只复核已有绑定、有效站点、父子及搜索指标账户、用途、时间窗、取消与留存。不解密会话、不返回策略、摘要、正文或密钥。摘要是错配检查，不是身份认证。父运行留存 15 分钟，不因查询延长。父任务后来失败不撤销已验证的工具事实。检索失败、回执未到、过期或无法核实时不能凭 `null` 断定未执行、未命中或免费；数据库查询错误不转为空。只有成功搜索事件能证明未命中。绑定不证明模型采用、交付或保存。

**本地证据。** [离线回归](../../tests/api/test_cli_managed_search.py)使用受信开发宿主、模拟供应商、签名原生检索和令牌保护的实际 CLI 契约输出。两个同站同操作者任务各检索一次，分别命中 0、1 条；确定性替身下共 4 条运行、2 条搜索指标、0 条供应商调用记录、2 条技术计量。重复读取未增加派发、运行、搜索、调用、计量、预算预占或积分流水条数。覆盖交换绑定、跨站/账户、错误用途、撤权、过期和失败未知。与运行分页、G2 绑定、CLI 令牌、智谱派发用例合计 44 项通过。本地回归不代替现场验收。

**119 常驻（2026-12-31）。** API 和三个 Worker 更新至 `e923fe2c9`，Web 仍为 `43bf33335`。健康和心跳正常，匿名 `runs`、`events` 均返回 401。CLI 0.2.1 精确查询一条普通历史检索，关联 1 条搜索事件、1 条调用和 4 条可见技术计量，未返回托管字段。当时近 7 天托管父运行列表成功返回 0 条、未截断；没有自然样本可验证正向关联。

**119 隔离验收（2027-01-01）。** 复用上述 API 镜像，签名请求走正式业务实现，使用临时数据库、模拟供应商和确定性向量替身。以与安装版 0.2.1 一致的 CLI 源码经进程内测试客户端核对契约输出。5 项测试覆盖六种情形，全部通过：

- 命中 1 条和成功未命中分别返回 1 和 0；同站同操作者的同题任务互换检索回执被拒绝。
- 检索回执验证后，即使后续派发回执丢失导致父任务失败，仍可查到对应的检索子运行；检索回执未提交或留存过期时，关联为 `null`。

临时容器、网络和数据已回收，常驻容器未更换。隔离验证不证明真实模型或向量后端派发、费用、生产或人工验收。以后有自然授权任务时，在 15 分钟内按同站父子 ID 查实际事件；不为验收付费补跑、重建索引或延长留存。

**旧候选去留与恢复。** 复用 #1688 的绑定，#1692 仅借鉴 `115a8abc` 的读取和测试，不整支合入 `dbf4aa4b`，也不沿用父账户缺失仍放行的行为。主线 CI 和 CodeQL 通过，PR 头 `37c6fd194` 与合并树一致。独立恢复及完整性核验后，旧 G2 和读取候选工作树均已移除，活动分支已清理。旧头保存在 `refs/archive/local-branches/20261231/codex/g2-zhipu-offline` 及私有 `cli119-20261231/cloud.bundle`。回退只撤读取投影，不动执行和在途回执。仅当真实故障表明已验证回执不足以定位时重审，不按邻近事件补链，不另建事实表或专用命令。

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

### 2026-12-29｜0.1.8 交付补记与 0.1.9 单次故障取证（本地候选）

**交付边界。** 上节末尾是合并前快照。0.1.8 后由 [#1663](https://github.com/npcink/npcink-ai-cloud/pull/1663) 合入 `0f173e8e`，[主线 CI](https://github.com/npcink/npcink-ai-cloud/actions/runs/52492269439) 已通过，119 已更新，本机默认命令已验证为 0.1.8。119 固定窗口 5 条运行按 2 + 2 + 1 读完，三个 Worker 心跳新鲜，17/23 分钟窗口独立生效。这些回执不适用于下面的 0.1.9，也不是生产或人工验收。

**P0｜该失败是否影响用户？** 用 0.1.8 复核 119 的 2026-12-28 09:50:51.015408 至 12-29 09:50:51.015408 UTC。唯一失败的运行标为 `admin.article-connection-probe`，类型 `rerank`，不是已确认的用户请求。08:07:35 UTC 开始，运行 225 ms；同站关联调用 1 条，记录 198 ms、159/0 输入输出 Token、重试值 0，二者均为 `probe.failed`。同站同模型约 28 秒后另一次探测成功（后续核对：实例标识不同），不能认定自动重试或持续恢复。精查审计无匹配；窗口内没有匹配的技术计量、插件或知识检索事件。不能据此判断结算或用户影响。未重跑探测。

[调用记录](../../app/core/models.py)没有独立的上游 HTTP 状态、原始失败阶段或终止原因列；[运行错误阶段](../../app/domain/runtime/run_projection.py)来自[分类表](../../app/core/error_taxonomy.py)，未知码默认 runtime，并非当时实测阶段。当时仅查仓库未定位到生成实现；后续从一次性脚本和执行回执确认来源，见上文「2026-12-29 文章连接探测复核」。若同类阻塞再现，先向原探测执行方核实当次脱敏回执与错误映射，不为取证重复派发。

**P2｜已验证的取数障碍。** 同站同窗查调用及计量返回 7 + 14 条，只有 1 + 0 条匹配。0.1.9 在现有 `GET /internal/admin/v1/diagnostic-events` 增加可选 `run_id`，要求 `site_id`，排除全局 health。[服务端](../../app/domain/observability/cli_events.py)在分页前按同站关联后的运行筛选，不按客户端原始标识读取；[CLI](../../cli/npcink_cli/query.py)检查范围回显和逐行归属，错配退出 5，不回退到宽查询。未关联事件仍走原站点查询。未增加权限、路径、业务采集、分析命令或写操作；原有认证审计不变。先配套更新 Cloud 再更新 CLI，回退用 0.1.8 配套版本。

[本地同形回放](../../tests/api/test_cli_runtime_pages.py)：宽查与精查各两次 GET，返回 21 → 1 条，不是请求数降低；调用表与计量表仍为 7、14 条。六类事件、跨站、缺站点、全局健康、分页、旧服务忽略参数、错行和空页纳入回归。127 项 Python、5 项安装接入测试、Ruff、服务端与 CLI mypy、安装器一致性通过。未更新 119 或默认安装，未发布。

**P1 / P3｜保留边界。** 当前绑定、报价与资格、站点授权、正式账务沿用上节独立授权；知识库源对象分母和 WordPress 最终保存不由 Cloud 历史事件补造。部署时间不等于逐次运行版本。没有新增授权或同范围替代证据，不移除 Web 入口；临时比较继续由本地 AI 完成。仅在实际调查被阻塞时重开相应事实源。

### 2026-12-29｜当前生效状态：供应商、模型、报价与绑定的读取边界

**119 开发环境，非生产。** 0.1.8 `overview` 在 11:31 UTC 返回 `provider_budget.status=missing_config`。7 条已启用且允许选作预算对象的连接对应 6 个预算标识；其中 2 条归入同一标识，不能按连接重复加总。[预算归户](../../app/domain/runtime/provider_budget_policy.py)将 DeepSeek 搜索归到文本账户。DeepSeek、SiliconFlow、知乎在该快照均有 CNY 日/月记录，未触发预警或超限；Pexels、Pixabay、Unsplash 出现在 `missing_provider_ids`，不能把缺失当零价。12 月 22 日至 29 日 11:32:47 UTC 的 7 天窗口，`diagnostics runs --capability npcink-cloud/search-image-source` 成功、0 行、未截断。不能证明用户遇到失败，也不能据此认定没有需求。现场只读，未改配置或发起搜图。

| 要回答的问题 | 正式事实与可复用入口 | 普通 CLI 能回答到哪里 |
| --- | --- | --- |
| 哪些连接已启用、哪些账户有预算？ | [预算投影](../../app/domain/runtime/provider_budget.py) `admin_projection`；[连接清单](../../app/domain/provider_connections/service.py) `list_connections` 补充所选、同步、可配置与使用关系 | `overview.provider_budget` 按预算标识、UTC 周期、单位读限额、预占与余额。`budget_selectable` 仅指来源角色，不代表能力、报价或调用资格；预占不是扣费 |
| 哪些模型可以执行哪种能力？ | [运行配置 GET](../../app/api/routes/service.py) `runtime-profiles` 的可选实例、不可用原因、能力证据；[路由证明](../../app/domain/model_capabilities/evidence.py)核对实例、能力、路由指纹和有效期 | `events:health`、`provider-calls` 是历史事实。[AI 资源](../../app/domain/provider_resources.py)的 ready、连接通过和 7 天内探测汇总都不能替代当前逐能力验证 |
| 当前实际采用哪个配置？ | `configured_candidate_instance_ids` 对照 `candidate_instance_ids` 和 `blocked_candidates`，沿共享来源解析；[执行路由](../../app/domain/routing/service.py)还要复核执行适配器、端点和证据 | `diagnostics runs` 看当次选择，调用明细看留存派发。当前候选顺序不是当时快照，候选存在不保证派发 |
| 单价是否有效、最终花了多少？ | 文本按模型修订和当前派发路径校验人民币报价，图源按[连接与查询报价](../../app/domain/image_sources/service.py)独立核对，派发前检查预算。正式结算另走账务权限 | 诊断令牌不能取当前全量报价或客户结算。不能拿参考价、缺价或今天的报价反推历史账单 |

**可验证的阻塞。** [图片来源执行](../../app/domain/image_sources/service.py)先核报价和绑定，再申请预算，之后才外发。临时 SQLite 用[现有搜图夹具](../../tests/api/test_image_source_runtime.py)，保留预算总开关和其他账户、明确 Unsplash 零价，仅移除该测试账户预算：返回 `provider.budget_configuration_missing`，模拟外发 0，调用记录和预占记录均 0。说明缺预算会阻塞该路径，不证明现场报价有效、其他校验已过或应启用服务。先确认是否使用图库；确需使用才由管理员核实正式单价、授权及日/月上限，不自动补零或试调。

**最小授权建议（当时未实施，见下方 0.2.0）。** [Web 代理](../../frontend/src/app/api/admin/%5B...path%5D/route.ts)要求 `can_manage_catalog`；[CLI 白名单](../../app/api/admin_cli_auth.py)仍只有原 7 条 GET。若批准配置只读，先复用 `runtime-profiles` 的现有投影，独立授权、可撤销、逐次审计；只给配置与模型/实例标识、候选顺序、阻塞码、能力与验证时效、适用报价状态/单位及必要版本。未提供的状态标未知。不透传完整管理响应、备注、端点、密钥、最近站点或修复信息；不继承写权限，不请求测试、同步目录、预占或计费。不重复实现路由判断，不把此范围扩展到向量投递、站点归属或财务。验收应包含旧令牌拒绝、撤权、换路后证据失效、空结果与拒绝区分、无外发与无新增费用。

**本地证据。** 基于 `0f173e8e` 加本地 0.1.9 候选，令牌与读取边界、模型试跑前置拒绝、证据漂移/过期、路由和预算等 60 项通过，PostgreSQL 报价视图 1 项跳过；另跑含图源报价的 47 项通过（与前组重叠，不相加）。未用管理员凭据读取 119 目录，未核实其完整绑定与报价。仅补充本清单，不改变权限、执行或 Web 实现。

### 2026-12-29｜0.2.0 资源读取（本地候选，承接 0.1.9）

已获准增加独立资源只读选项，另获准配对升级 119，不给旧令牌换权。[签发](../../app/api/routes/admin_cli_auth.py)沿用管理员会话和幂等要求；[迁移 0098](../../migrations/versions/20261229_0098_admin_cli_resource_read.py)在原表增加默认 false 的非空布尔值。仅新签发时显式传布尔 true 有效，令牌列表和回执显示实际范围。原 `read_only` 与 7 条 GET 不变，额外路径与参数见[命名空间](cloud-api-namespace-v1.md)。复用限流、过期、吊销及逐次鉴权审计；访问审计只补固定数据集名称，success 指鉴权通过，不保证后续查询成功，沿用旁路审计失败处理。

[资源投影](../../app/domain/observability/cli_resources.py)白名单裁剪原连接清单与托管运行配置，跳过最近站点运行读取。三个[命令](../../cli/README.md)各一次 GET，按数据集返回当前配置清单，不分页，不含供应商远端完整目录。连接沿用服务端本地凭据就绪检查，不向客户端暴露密钥、地址、备注、请求、修复详情或客户账单。模型能力仅保留当前路径新鲜证据的状态与时间；缺失不推断原因。已配候选、有效候选、阻塞码、共享来源与历史实际调用分开。报价是目录/连接视图，不保证派发或结算。未改正式执行、计费、调度、WordPress 或在途任务，未删除旧入口，未另存配置副本。

[集成回放](../../tests/api/test_cli_resources.py)用本地目录夹具读三个数据集，3 GET、3 条授权审计，验证换路后旧证据不再返回、图源零价与缺价不同。运行、调用、预算预占新增均 0。另验证[旧令牌拒绝、限流与撤权](../../tests/api/test_admin_cli_tokens.py)、[SQLite 升降级](../../tests/contract/test_admin_cli_resource_read_migration.py)、错误数据集不输出及原代理保护。PC 夹具证据见[页面记录](../admin-information-hierarchy-implementation-ledger.md)。整合基线 `2f9683cf`。本机隔离 PostgreSQL 18.7 用 0093 令牌表标记至 0097，执行真实 0098 升、降、再升：旧令牌和省略授权均 false，显式授权仅该枚 true，降级保留其他字段，再升不恢复授权。不是全历史迁移。此处记录合入前结果，尚不证明 CI、119、本机安装、人工及生产。

### 2026-12-30｜知识库模型与历史证据

**现场基线。** 0.2.0 已随 [#1665](https://github.com/npcink/npcink-ai-cloud/pull/1665) 合入 `5e8d6fac`，主线 CI 和 119 配对切换通过。旧令牌三项拒绝；本机换用管理员新授权后供应商、模型、配置及 overview 读取成功。12 月 30 日 01:21 UTC 复核：Flash 仅有当前文本证明，`vision.ai` 因 `capability_unverified` 没有有效候选，不能断言模型不支持视觉。Pexels、Pixabay、Unsplash 均可选，但有效查询报价为 null、缺预算；不补零、不改配置、不触发探测。

**失败与后续。** 119 固定窗 12 月 23 日 01:12:40 至 30 日 01:12:40 UTC，运行 303 条、供应商记录 223 条、索引事件 46 条、搜索事件 73 条，分别 4、3、1、1 页到底，按站点和运行关联。14 次 `provider.invalid_request` 不合并归因：

- 24 日 05:43–05:45，10 次搜索各有一条 Qwen3-VL-Embedding-8B 错误记录，延迟、输入输出和重试值均零，不说明已外发或免费。对照 Toolbox `docs/platform/workspace-knowledge-p1.md` 及归档 P3.3 样本，失败 `run_2638afb1…` 与 06:29 后语义、混合成功 `run_774dd758…`、`run_85f66e0c…` 一致。当时语义失败后使用关键词，不是未命中。后续同站同能力 13 次成功均有向量记录，其中 10 次有重排。原始上游状态缺失，根因未知。
- 23 日 01:53:34–36，4 次同步有技术计量，未匹配到调用、索引事件或按运行精查的审计。后续 41 次成功中 40 次 delete、1 次 refresh，均无匹配供应商记录。无同对象同版本重放证明，不认定修复，不重建或重试。

**0.2.1 合并前记录（现状见取数验收）。** 上述 10 次失败的搜索指标均写 `deterministic-v1`，和调用记录不同。[指标](../../app/domain/site_knowledge/metrics.py)取全局设置，不能当成单次调用。`resources bindings` 用[现有解析器](../../app/domain/provider_connections/runtime_settings.py)处理连接清单和设置副本，重排复用原构造器；数据库失败直接报错，不走启动容错。原生模型只引用[统一契约](../../app/domain/site_knowledge/vector_profile_contract.py)，不读单站授权，`not_inspected` 不等于无绑定。具体站点当前采用哪条路径仍未核实；不另建绑定表或改向量后端。旧管理入口和诊断消费者保留。

[本地夹具](../../tests/api/test_cli_resources.py)四个数据集各 1 GET、各 1 条授权审计，运行、供应商请求、预算预占均无新增。普通令牌拒绝，站点参数拒绝，关闭重排连接后不残留旧值。未改调度或在途回执。独立于文章与 Milvus 会话，未在 119 安装或切换 0.2.1，非生产或人工验收。

本地整合基线 `ff5d477f`（含 #1669 对 ready 空结果夹具的修正）。CLI、权限、事件、图源及模型能力关联测试 226 项通过；Ruff、后端与 CLI mypy、安装器一致性和文档检查通过。仅保留 CLI 候选，后续整合先复核同一主线下的模型契约，不更新共享环境。
