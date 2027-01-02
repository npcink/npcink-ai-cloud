# 文本供应商简化决策与变更记录

Status: current
Owner: Cloud provider configuration
Authority: self; referenced by `AGENTS.md`.

## 2027-01-02｜参考同类项目的任务策略收敛

WordPress AI Client 的做法是让编辑器能力调用统一的、与供应商无关的客户端；标题、摘要和 ALT 文本由具体 Ability 发起请求，连接器和模型选择留在客户端/Provider 层。Continue 的做法是按 `chat`、`edit`、`autocomplete`、`embed` 等**模型角色**配置模型，而不是让每个功能复制一套供应商接入。LangChain 的模型路由也把选择留在运行时，并在一次运行中固定选中的模型，而不是让调用方自行拼装供应商规则。

本项目采用其中的共同点，但不引入动态路由平台：

- WordPress/Toolbox 只提交现有 `task`、输入和输出契约，不提交模型名、推理强度或质量档位。
- Cloud 保留一个文本运行边界和一个视觉运行边界；任务只映射到内部策略，不映射到新的产品 Profile。
- 内部策略只保留影响执行的最小字段：任务族、输入模态、输出契约、上下文/输出预算、超时、重试/候选链和能力证据。
- 模型选择在一次运行开始时完成并固定；更换模型只改 Cloud 的候选来源或策略，不改 WordPress/Addon/Toolbox 调用方。
- 当前没有足够失败证据时，不添加基于分类器的动态路由、自动升级模型、用户可见的“快速/平衡/深度”档位或逐题提示词。

当前任务族的最小内部分工如下：

| 任务族 | 典型任务 | 主要约束 |
| --- | --- | --- |
| `editor_text` | 标题、摘要、段落改写、编辑审阅 | 保留事实、短输出、可审阅候选 |
| `classification` | 分类、标签建议 | 严格结构化、拒绝臆造标签 |
| `conversation` | Smart Ask、Workspace 只读问答 | 上下文优先、明确不确定性、无写入 |
| `vision` | ALT、图像语义理解 | 必须具备图像输入能力，独立候选链 |

这里的任务族是 Cloud 内部执行策略的输入，不是后台产品档位、用户选择器或新的跨仓契约。现有 `cloud.text-runtime`、`cloud.text-model-source` 和 `cloud.vision-runtime` 继续作为边界；不新增 `text.*`、`wp-ai.*` 或按功能拆分的活动 Profile。

**验证方式**：先用同一任务族的真实自然语言任务比较完成度、采用率、失败类型、延迟和费用；只有出现可重复的任务阻塞，才调整该任务族的内部策略。模型质量和用户价值仍需独立验证，本节不把契约测试或模型可调用性写成质量结论。

外部参考：

- [WordPress AI Client](https://learn.wordpress.org/lesson/the-wordpress-ai-client/)
- [WordPress AI plugin](https://wordpress.org/plugins/ai/)
- [Continue model roles](https://docs.continue.dev/customize/model-roles/00-intro)
- [LangChain model router](https://reference.langchain.com/python/langchain/agents/middleware/model_router)

### 2027-01-01｜知识库授权与换钥（改动前归档）

基线 `94e5bb32`：119 同一硅基流动账户换钥后，文章和媒体均报 `account_changed`。两次 #1703 探测均返回 4096 维且日月核销，并不证明旧数据归属或检索质量。`article_embedding.account_revision` 包含密文，`delivery_settings` 将它同时用于授权与派发，导致重新加密也可能暂停。替代下方要求每次换钥续签的决策：新受管授权绑定现有 Cloud 执行连接实例及请求路由。保存凭据不自动探测、重建、恢复撤权或重置预算。同一连接下无法凭 Key 识别外部账户，改变费用归属或数据处理方不是普通轮换。普通文本、联网搜索与独立生图不消费这组策略；保留各自验证与回放保护。

旧摘要保持精确校验，不能推断当前来源。仅在另行核准、核实站点、来源、在途、撤回和备份后转换存量。无旧消费者后再退出旧摘要和评估专用探测入口。回退先停新授权并核对变更过的绑定，旧代码遇到新标识应拒绝。执行源边界变化或出现误授权证据时重开。

**本地候选（归档 `d1896fe4` 后）**：新策略沿用 `account_revision` 字段，`source:v1:` 标识连接创建时间与已有请求路由（含连接 ID、地址和组织）；不是供应商用户 ID。旧策略即使停启仍保留旧标识。119 `94e5bb32` 只读核对：两项开发策略各有一个对应受管站点绑定，四者旧摘要一致，另有非受管和停用记录，不全库改写。目标站 PostgreSQL 1965 篇 / 3905 块、23 图 / 23 块，模型标识一致，每类抽一条为 4096 维，非 Milvus 检索验收。现场未转换。

转换前重新查验唯一执行源和历史归属、同站及索引所有权、策略和搜索开关、报价预算、挂载、在途与待修复项。只在获批窗口内备份匹配的四条，按原值锁定、同事务替换绑定并记录审计，不重建、不补投、不改历史运行。任何漂移即停；回退只在四条仍匹配转换后快照时恢复原值，保留审计与计量。此为计划，不是已实现的自动迁移。

### 2027-01-01｜换钥后单次 VL 核验（本地候选）

基线 `f3fffb00`：目录可读不等于 VL 能力可用；通用 `embedding.probe` 未接入对应计量，暂停的旧站不应成为测试调用方。仅内部管理员可用 `POST /internal/admin/v1/site-knowledge-vector-profile/credential-probe`，无浏览器代理、CLI 写权限或自动触发。要求有效的已启用媒体策略因 `account_changed` 阻断，使用该策略已保存的文本和视觉单价。操作人先独立核实同一账户及报价，再提交当前媒体 `revision`、`kind`（`text` 或 `image`）、`confirmed: true`、本次 `max_cost_cny` 和独立幂等键。一次一类，仅固定蓝色方块描述或合成 JPEG；不可指定目标、模型、业务数据、密钥或报价。

仅核实本次输入、指定模型、4096 维有效向量与可信用量，不代表文章链路、图片排序、Rerank、站点授权或账户归属。核对 `site_knowledge.credential_probe` 终态审计和同 `run_id` 的日月预占；只见 started、错误、修订变化或费用不明时停止，不换键自动重试。后续恢复仍需独立授权。回退撤销本候选，保留历史审计及预算；不恢复旧槽、修改投递或重建索引。见[预算约束](site-knowledge-budget-plan.md)。

本地验证：含[核验接口](../../tests/api/test_knowledge_credential_probe.py)、原生计量、投递授权、文章与媒体、只读 CLI 的 12 个测试文件共 492 项通过。模拟文本和图片各一次；回放、超限、紧停、过期修订不发；401 费用未知保留占用，响应在途换钥和无效向量有可信用量时结算但不通过。未验证真实网络、PostgreSQL 并发、119、生产或人工验收。

### 2027-01-01｜连接测试与目录发布（改动前归档）

基线 `dce6fb33`：Admin 保存、更多菜单测试、目录同步及重试均经 `/provider-connections/{id}/test` → `test_connection` → `fetch_catalog` → `store_provider_snapshot`，连运维 smoke 也会发布。开发站换凭据后五次已取得目录却因 `catalog.cost_evidence_protected` 被拒，测试和同步无法区分。不能删除同步：首次接入、模型选择及能力声明发布需要它。价格保护和模型身份检查必须保留。

计划：同一接口空请求只验证，明确 `sync_catalog: true` 才发布。模型连接测试仅保存验证结果，不推进同步时间、不改模型、报价或路由。核对 Admin 手动测试、仅换凭据、首次接入、显式同步、原价保护、空目录与错误脱敏。Web 搜索和独立能力探测不变。常显、按需入口不变，不新增 CLI：已有 `resources providers` 和 `audit events` 读取状态和审计，不提供测试写入。前后端成组升级，先后端；旧页面缺省请求不再发布，刷新页面后使用同步。回退先还原页面再回退服务，恢复旧版联动风险；仅有消费者证据再调整。

**账户恢复边界**：同账户换 Key 也会改变授权版本。测试成功不能续签。旧站文章及媒体仍属原站和原模型空间；保留索引、撤回和历史回执。恢复前需独立核对同账户声明、执行源、模型空间、分项授权与报价、预算、站点归属、在途调用及修订；旧站不通过开关或重连自动补绑。先取同范围验证证据，再申请限站、带审计及回退的更新窗口。重复提交相同凭据的旧候选不是本次真实换钥的恢复办法。

**本地落实（归档 `488a2f8c` 后）**：空请求及显式 false 只测试，只有布尔 true 提交目录。新增或重新启用、修改选择或模型声明的保存流程和明确同步发送 true。只换 Key 或名称的保存不发布；选有模型的真实换钥仍需在保存前校验账户可见性，保存后另测实际连接，可能两次读取目录，不是两次模型推理。目录交接按同步记录、选择及同步错误判断，不用连接测试成功推定已同步。审计记录请求意图，CLI 仅见事件摘要，不放开载荷。后端本地 216 通过、4 跳过，模拟 PC 11 通过；非部署、真实供应商或人工验收。

通用 `embedding.probe` 是文本样本，[执行守卫](../../app/domain/model_capabilities/probes.py)对未接原生人民币结算的真实探测拒发。不可代替新账户 VL 计量验证，更不能证明图片输入或恢复站点授权。若无现成正式入口，先离线核对复用原生知识库预算及计量的单次验证路径；未获单独授权不派发、不重绑、不重建。

**生产向量连接（候选）**：`app.ops.native_zilliz` 复用 `native_zilliz_production_v1`，不是模型供应商或 Admin 草稿。`stage` 加密保存同目标两份不同凭据，`verify` 只检元数据，二者均不启用。获准后 `activate` 锁定同一行，复核两种身份及预置集合后原子启用；`deactivate` 只停止新客户端，不撤回在途请求。轮换须先停用，禁止借轮换换库。运行时只解密固定用途对应的凭据，不使用环境令牌或开发挂载。无新增模型配置、报价或账本。权限与数据核验见[向量切换记录](native-media-milvus.md)。

### 2026-12-31｜托管 Agent 账户配置（独立候选）

基线 `53f084d5`。119 开发库只读检查没有智谱连接或相应预算。将账户配置与尚未合并的执行候选分开：外部能力顶层「托管 Agent」复用 `/admin/external-services?category=agent`、原供应商 API 和加密存储。固定一个 `zhipu` 账户和地址，不注册模型、运行路由、健康探测或计费。只允许开发或测试存储，生产拒绝；开发登录会话显示入口，开发连接目录提供固定地址。保存凭据不验证有效性，也不授权调用。预算在原服务设置页单独填写。

本地合成账户创建、启用、清除停用各一次，API 不回显密钥，预算读写同一 ID；未生成预算预占。错误类型、地址、别名、角色和能力等拒绝。未发供应商请求，未部署。回退先停用账户，退回入口基线，保留已有预算和记录。执行候选后续整合须复用本账户，不重复注册。

`cf3d1338` 主线联合测试暴露旧智谱模型连接无法停用并清除凭据。先按托管账户类型隔离，再让非托管旧行沿用原有同供应商、类型与地址的只停用路径；其余智谱身份仍拒绝。旧行不转为托管账户、不覆盖名称或配置、不请求目录。回归：`test_provider_entry`、`test_zhipu_account_settings`。回退只撤本次判断顺序变更，不恢复已清除的凭据。

### 2026-12-30｜托管智能体签名 HTTP 证据（仅测试候选）

这份变更只保存联合测试，不启用供应商或路由。原候选基线 Cloud `b89b4cb9`、Addon `a3b5b23`、Toolbox `d7b3fabb` 含各仓未提交差异，Toolkit `a66114f`。复用 P7.3–P7.7 的隔离执行和 120 项定向结果，不把旧结果计作本分支通过。仅在含 Cloud 托管运行时、`test_managed_agent`、`test_managed_agent_account`、`test_zhipu_managed` 测试依赖及插件候选的检出中，把 `PILOT_ADDON`、`PILOT_TOOLBOX`、`PILOT_TOOLKIT` 指向可信本机目录，运行 `python -m pytest -q tests/api/test_managed_agent_shared.py -k loopback`。缺省不执行跨仓测试，显式启用但缺依赖应失败。

原候选两例通过：WordPress HTTP 替身经回环端口向 Cloud 应用直发签名请求，智谱仅模拟。正常 7 次托管和 1 次检索 POST 均 200，检索、批读各一次。按同站幂等键、各自 trace 和检索回执核对两条运行，重复结算后检索 −1、任务 −20 测试积分各一次。紧停只发 1 次 POST，403 后无会话、运行、正文、预占、计量或积分流水。单任务关联由测试请求序列提供，不证明并发持久关联。

尚未证明普通安装的原生 HTTP、真实智谱费用或 WordPress 审核采用及最终保存。保留现有宿主、授权拦截和在途回执；正式替代闭环及消费者核销前不移除。回退只撤本次测试和说明，不涉及运行数据。

**2026-12-28｜共享账户的 WordPress 投递策略（本地候选）。** 目录管理员按当前账户核对 Qwen/Qwen3-VL-Embedding-8B 的 4096 维单文本，或图片与查询能力，以及对应人民币每百万 token 报价。必须已有独立验证记录并提供数字编号；无证据保持关闭。系统只校验编号格式，不查询外部记录、不自动探测，不凭通用账户或生图成功断言可用。策略中的探测版本代表操作人声明；编号留在 `site_knowledge.delivery.save` 审计，运行报价使用独立版本。账户、预算、策略变化要求重读。不恢复独立供应商槽或重建入口。见[投递开关](site-knowledge-budget-plan.md)。

**2026-12-21｜退役固定向量配置。** 移除 BGE 远程验证、旧模型默认标签及独立向量供应商和存储槽。确定性测试向量使用独立标识；不把旧数据改标成 Qwen。共享账户与 VL 专属证据、重排报价、Ollama 开发校验及历史审计保留。通用连接不能保存向量库或把它标成生效。验证：`test_provider_connection_registry`、`test_article_zilliz_draft`、`admin-vector-settings.spec.ts`。

**2026-12-19｜共享硅基流动账户的文章 VL 试点。** 隔离宿主在有单文本 VL 探测与报价证据后显式授权，不能根据生图、目录可见或账户可用推定。冻结站点、模型空间、账户版本和人民币输入报价，派发前重查唯一执行连接并复用日月预占与核销。没有新增密钥、管理入口、预算或自动路由；未自动签发授权。撤回授权、凭据轮换、报价漂移、预算缺失都拒绝执行。`tests/api/test_native_article_embedding.py` 仅证明离线合同，真实联调必须先核准证据和语料。

**2026-12-19｜原生文章不从账户配置推断重排授权。** 没有服务端冻结重排报价时，不进入分组预占或派发，返回 disabled 而不是伪造一次失败。零候选仍为 skipped/no_candidates；有报价但校验失败仍为 failed/vector_order。通用检索不变。签名回归 `test_signed_native_article_projection` 验证一次查询向量、幂等不重算、无默认文本选择及无报价不尝试重排。VL 共享账户分项证据与报价尚未接入，禁止复制密钥、用文本生成费率代替或混用 Ollama 索引。

**2026-12-18｜单图与热榜复核。** 硅基流动[生图说明](https://docs.siliconflow.cn/docs/api/images-generations-post)的成功示例是 `images[].url`，不能推出任意 `data` 与它等价。只在官方直连 Kolors、两个数组各为同一个仅含 `url` 的单项对象（含完整签名参数）时去掉重复 `data`；其余双字段继续拒绝。保留共用的型号、数量、报价、来源、下载白名单和解码检查，不在探针或 WordPress 另开例外。旧回执不含字段值，不能宣称旧失败已修复。

知乎热榜和内容共用账户，不因一次网络错误新增密钥、重试或换源。`provider.network_error` 仅附固定分类（connect / read / remote_protocol / transport），不记录原异常、查询或 URL。未收到响应不等于免费，金额未知仍占预算。签名模拟只验证一次派发、错误脱敏与重放；上次实发的具体原因未知，实测须另行授权。

**2026-12-18｜M4 `4ffec9ad` 合成实测，不代表生产或 WordPress 体验。** DeepSeek 通搜和知乎内容各返回 3 条；Fetch 有正文但最终地址未验证，只能预览。Flash Responses 三轮工具配对及终答通过。热榜网络异常，未取得 HTTP 状态；Kolors 返回同时含 `data` 和 `images`，`ambiguous_lists` 不证明两者等价，不能随便选一组放行。8 次授权已关闭，不补发。

**直接 `web_search.v1` 的 `no_store` 防回归。** 该版本的签名首答成功，但重放能取回搜索结果及网页片段。通搜、Fetch、知乎内容和热榜使用同一条临时首答路径；持久结果只留 `stored=false,status=omitted`，保留计量。用 `test_no_store_lookup_returns_content_only_once` 同查首答、重放、数据库和派发次数；不要另建缓存、在 WordPress 遮盖问题或据此承诺供应商零留存。服务声明 `deepseek_search` 和预算账户 `deepseek` 不是同一字段。

**供应商不是能力（2026-12-18）。** 见[唯一凭据决策](simplification-decisions.md)。Search 找资料，Fetch 只读明确指定的网页，不隐式抓取；知乎不参与通搜。模型内置工具与独立接口不可混算。Kolors 单张探针在 5595dc73 返回 `capability_probe.image_invalid`，日月零元预占、实际金额未知；不能据此判定供应商扣费或图片已交付。不得重放授权。

**2026-12-18｜新派发只认人民币，覆盖以下旧快照。** 保留 Responses 文本、原生单张生图、搜索／Fetch／图库及受管向量分段和重排的既有人民币链；支持不等于已配置。旧视觉与图片取证、编辑、MiniMax 语音、Advisor 摘要、旧 BGE-M3 保存验证等没有原生预算的外部步骤停止，返回 `provider.budget_configuration_missing`，不自动改投。前置翻译、脚本等独立已报价步骤可能已产生费用；零派发只指被拒步骤。Advisor 保留确定性结果。M4 本地 Ollama 不切换、不重建索引。

恢复单项能力时，只接现有报价、日月预占和核销：覆盖缺价拒绝、重放、超时和已知零价，确认授权后再实发。不要在适配器、WordPress 或旧连接字段重建估价器。历史记录按原单位隔离，旧字段仅用于拒绝、诊断与历史证据。验收入口见 `test_provider_dispatch_contract.py`、`test_provider_budget*.py` 与 `test_model_capability_budget.py`。

**2026-12-18｜取代第 12、16、20 节的旧档位结论。** 本地相邻 Addon、Toolbox、Toolkit 和 AI Client Adapter 的 PHP 未找到 economy/quality 实际请求；不据此推断外部客户。按内部开发取舍，移除两个旧推荐集合及初始化，两个目录 API 用旧名称筛选均返回空列表；旧库即便保留绑定，新 resolve 也不接纳。历史统计不删。普通任务已冻结的候选不在本次追溯改写范围。同日后续处理如下。

**免费档退役，取代第 19 节旧结论。** text、workflow、automation、openclaw、mcp 缺省 profile 走 `text.ai`，可能使用付费模型，仍需按人民币报价和限额准入。显式 `text.free-gpt55` 不改投：新库无此档位，旧库即使有绑定也不返回可执行候选，目录筛选为空。删除样例注入、按型号打免费标签和关键词推断，保留明确档位和通用默认排序。资源投影的配置首槽不证明已验证或可计费。Advisor 仍暂停。

**均衡档退役。** `text.balanced` 不再初始化或推荐，旧库的绑定也不能用于新解析。普通文本用 `text.ai`，候选只改 `wp-ai.short-text`。显式旧通用档位拒绝，不转投。WordPress Connector 仍按任务映射；历史用量标签不作为执行入口。

2026-12-23 更新：图库不再调用配图规划或返回规则模板，见[退役记录](runtime-simplification.md)。仅经用户确认后需要的生图提示词翻译复用 `text.ai` → `wp-ai.short-text`，仅冻结选中实例，拒绝旧辅助快照。缺绑定、证明或报价时必需翻译停止，不换供应商；不改变调用者显式重试语义。切换前排空相关队列。通用 smoke 默认同一入口并禁换源，部署仍可显式指定 profile。回滚代码后若要恢复旧档，需核对原绑定，不能直接用其他模型代填。

2026-12-15 操作者确认方向。先读本页，再改接入、定价、选模或恢复旧入口。**M4 已切单主并补价，先查[第 41 节](#41-m4-单主与静态估价2026-12-15)。不要直接用旧版覆盖。** 这里是开发约束，不是线上清单或切换授权。

## 向量不走文本估价（2026-12-17）

兼容 `/embeddings`、本地 Ollama 和开发样例只提供向量与用量，不再把文本费率乘输入量写成美元。没有金额证明不等于免费；旧路径不因占位零释放预算。定向测试在带正费率时覆盖兼容 HTTP、本地图文和样例。硅基流动 VL-8B 仍走自己的用量校验和运行层冻结报价，不能用通用估价代替。模型、索引、向量维度、预算准入和历史快照不变。未来新增计费向量须走同一受控人民币结算，不能在适配器内补估价。

## 图片不走文本估价（2026-12-17）

生图和改图保留用量计数，删除适配器对上游 `cost`、美元金额与 ticks 的解析、透传及文本费率估价。原因是金额单位和报价来源不可由响应自证，文本输入也不能证明图片单价。成功、坏图和离线示例都不能因此写入美元或触发汇率换算。原始金额字段仍用于拒绝冲突的单张结算证据，不要连同解析器一起删。

人民币只由运行层按冻结的单张报价结算；旧路径失去估算金额，未知不算免费，不退还未知成本预占。未给改图新增报价或放行，历史账目不重算。若将来要计改图或批量，先确定受控计价单位和失败规则，再补独立预占与核销测试，不能恢复适配器估价。离线验收见 `test_openai_provider.py`、`test_native_image_budget.py` 和签名 Connector 用例。

## 决策：少数官方直连，一条常用文本调用路径

Cloud 支撑编辑业务，不经营模型聚合平台。多一层网关或自动切换，就多一个可能重试、超时、改变输出或产生费用的地方。允许少支持厂家、短暂失败时明确报错，换取可以从一次 `run_id` 追到实际调用。WordPress 仍负责提示词、审核和写入。

- **新接入**：优先用现有 `openai_compatible`，每家独立地址、凭据，仅选择需要的模型。不要按厂商复制适配器、建开关、全量同步或引入代理。兼容协议不代表鉴权、结构化输出、思考参数、缓存用量完全相同。
- **选模**：日常文本一个默认主模型，第二个先人工对比，不默认自动切换。不引入权重、动态调度、自动升级或每个任务一份选模逻辑。DeepSeek Flash 和 Qwen4-Max 是候选，不是代码白名单。用真实编辑任务核对采纳质量、延时、截断、成本和失败行为后，由操作者另行切换；已有绑定、显式备用与商业约束不能静默改写。
- **改一处**：连接与凭据查 AI 资源；型号和价格优先用模型数据，不能因改价重算历史。不要把已有通用接入改成只有两个厂商名能通过的判断。保留安全存储、额度、超时、取消、用量、错误和历史追踪；图像、向量、语音、暂停业务按各自契约处理。
- **例外门槛**：先给出现有协议无法完成的真实业务、样例、代价与验证，再考虑最小差异。无流量不等于无依赖；删专用路径先查启用和停用连接、绑定、历史与回退办法。不要为假想需求恢复实现。

## 后续 AI 从哪里改（先看这里，再查下方历史）

- 调整日常文本主备只改 `wp-ai.short-text` 的人工绑定。初始化、保存和运行读数见第 22–23、25 节；无效环境项、连接许可、旧配置退役见第 24、26–27 节。目录批量读取和当前执行资格见第 28–29 节。
- 改型号选择用连接 `config.model_ids`；目录 ID、上游 ID 和前缀例外查 [model_identity.py](../../app/domain/provider_connections/model_identity.py)（第 13、17 节）。`model_metadata_overrides[上游完整 ID]` 的旧裸价仍按 USD 解释，不是人民币报价。现存 `text_price_cny`（含空／坏标记）受保护，不能经通用连接保存／删除、向量固定槽或普通目录发布新增、改写、擦除或移交。原生报价保存、运行接纳和 worker 派发均未开放；计价改动先查[第 48 节](#48-cny-06去掉旧写方再接入现有人民币账链)，不要加第二个入口或厂商开关。
- 列表少了型号：先区分原始预览和写入后的目录。只在 [configured_candidates.py](../../app/domain/catalog/configured_candidates.py) 补齐保存的选择；是否能沿用端点查 [CatalogRepository._resolve_text_endpoints](../../app/adapters/repositories/catalog_repository.py)，不要到连接管理里再造候选。
- 改同步写入：[CatalogService._store_snapshots](../../app/domain/catalog/service.py) 负责写目录、记版本、同步默认绑定、一次提交。连接测试传已补全快照，普通刷新按启用连接补全（第 18 节）。
- 有目录不等于可执行：查连接许可、实际端点、精确验证与人工绑定（第 7–11 节）。WordPress 标题选路查 `operation_contract.task` 而不是老档位（第 16 节）。
- 调请求参数查 [OpenAIProviderAdapter._build_http_request](../../app/adapters/providers/openai.py)（第 19 节，Flash Responses 推理参数与实测见第 38–39 节）；查图片翻译备用看 `_resolve_image_prompt_planner_candidate`（第 20 节）。不要把旧档位、推理开关或生图提示当成常用文本的厂商选择器。
- 预解析与实际选模不一致时，查 [RuntimeService._resolve_model_route](../../app/domain/runtime/service.py) 和保存的候选快照（第 21 节）。

## 依次执行的记录

按旧配置、依赖盘点、适配器、定价、后台选模顺序推进。每批与代码一起记录**为什么改、以后改哪里、保留什么、如何验证**。按提交反向回退并重跑对应测试；这里的本地结果不代表 CI、M4、生产或人工验收。

### 1. 旧开关和地址退役

`4988f25b` 已将注册改到连接记录，旧开关只会让缺地址或密钥的进程启动失败。移除 `NPCINK_CLOUD_{LITELLM,VLLM,OPENROUTER}_PROVIDER_ENABLED`、三组服务共九处透传和测试赋值。LiteLLM/vLLM 的环境 `BASE_URL` 也不参与执行，只有状态脚本拿它兜底，容易显示一个实际不使用的地址；同步去掉该回退和六处透传。仓库外旧值被忽略，外部直接读 Settings 属性须迁移。未改任何主机文件。

排障查 [注册入口](../../app/adapters/providers/registry.py) 的实际连接地址和启用状态。当时保留的网关与 TEI 专属配置已[另批退役](system-simplification.md#线上模型供应商收敛2026-12-17)；生产环境非空密钥拒绝仍有效。`bash -n deploy/remote-provider-status.sh` 及上游、注册、发布模式、配置安全、部署契约、引导和供应商 API 七个文件 190 项通过；旧环境变量设 true 且无地址和密钥也不应失败或注册。

### 2. 依赖盘点：不要把“开关已退役”当成“连接未使用”

本地未发现可核实的业务数据库；没有访问生产或共享库。下表是代码与测试证据，所有存量数量**未知**。后续只在获准环境只读核对，输出计数，不导出凭据、地址、请求或整行配置。

| 追踪点 | 已核实的消费者与退役条件 |
| --- | --- |
| [连接与注册](../../app/adapters/providers/registry.py) | `provider_connections` 以 `config_json.kind` 或 `provider_type` 判型，按 `enabled` 和 `source_role` 分组，包括停用、诊断和元数据连接。执行只取启用的 execution_source/dual_source；还可注入测试适配器。不能只搜厂家名，真实 ID 为配置的 provider_id 或 connection_id。 |
| 目录、运行策略 | 按上述 ID 查 `catalog_providers.adapter_type`、`catalog_models`、`catalog_instances` 及健康状态；对照 [model_allowlist.py](../../app/domain/provider_connections/model_allowlist.py)、`routing_bindings.candidate_instance_ids`、策略及队列快照。保留历史命名空间，不能直接改成新连接的 ID。 |
| 调用与成本 | `provider_call_records` 以 provider/model/instance ID 关联；查最近调用、失败与成本，按 run_id 追踪。未出现新请求不代表没有历史或禁用连接。存量需先迁移并验证回退与读历史，不能级联删。 |
| 接入差异 | `litellm`/`litellm_gateway` 有专用目录解析，保留。`vllm`/`openrouter` 仅构造 OpenAI 参数，可去掉 Python 包装类而不删除连接类型。`git grep` 核对两个类仅注册器和上游测试导入；外部 Python 导入未核实。其他协议及非文本接入不动。 |
| 管理入口 | [连接服务](../../app/domain/provider_connections/service.py) 校验 kind，AI 资源有新建预设、技术类型和编辑回显三处。只收窄新建选择，不拒绝旧 API 或在编辑时替换类型。 |

本地可用 `tests/domain/test_provider_connection_registry.py` 的隔离 SQLite 夹具核对注册、模型限制与投影；不是实际存量证明。上述检查有缺口就保留数据兼容，不另外造一套开关。

### 3. 两个只传构造参数的适配器并回通用实现

删除 `vllm.py` 与 `openrouter.py`：二者没有独立请求实现，改由 [registry.py](../../app/adapters/providers/registry.py) 的存量类型分支直接创建 `OpenAIProviderAdapter`。保持自定义 provider_id、原 adapter_type、固定模型前缀、默认关闭 prompt cache key、vLLM 必填地址和显式免密入口、OpenRouter 鉴权与站点头。不把这两个 kind 加进普通兼容类型集合，不向旧连接注入新默认值。LiteLLM 仍由专用目录解析器处理。

两个原有 MockTransport 用例改经真实连接构造入口，改前和改后均通过，额外核对自定义身份、模型命名空间和缓存行为。上游、连接、发布模式、投影、OpenAI 和供应商 API 六个测试文件 223 项通过。若确需不同协议行为，先用失败样例证明参数无法表达；不要仅为名字恢复子类。

### 4. 运行价优先，费用只算一次

旧 DeepSeek 分支在读目录前按名字定价，并第二次解析命中/未命中。即便显式配置零价也被覆盖。普通文本以后在连接的 `config.model_metadata_overrides[上游模型 ID]` 维护 `price_input`、`price_output` 与可选 `price_cache_read` / `price_cache_write`（每百万 token），保留来源和 revision；无覆盖时采用上游目录字段。保存后须验证同步出的 `catalog_models` 和候选价格；这是已有配置数据能力，不是新增的网页改价功能。**参考资料价格只用于展示/诊断**，不导入预算或账务。

[OpenAI 兼容执行](../../app/adapters/providers/openai.py)优先用候选完整、有限、非负的输入输出价（含零），缓存未配时按通用输入价保守估计。仅旧四个 DeepSeek 映射及原有版本匹配在基础价缺失/无效时整体回退旧费率，保留原模式名，不混搭残缺价格。费率冻结，不作为当前官方报价，不扩表。待确认所有存量、未完成队列的价格覆盖和历史对照后才能删最后的兜底。其他无价模型仍为未知，不当免费。

[通用计算](../../app/adapters/providers/compatibility.py)消费归一化用量；只有命中数时也计入剩余输入，不再漏算。Anthropic 复用同一签名；路由与诊断从 [catalog_cache_price](../../app/domain/catalog/pricing.py) 读取缓存价，图片提示词翻译、规划和识别也透传。保留图片上游报告成本优先、预算预留、用户积分与历史记录；新估算可能变化，部署前按存量价和缓存样例核对，不把测试当账单。同步修正第三轮注册器一处长行。

改前新反例中配置价、缺缓存价、零价 3 项失败。首轮回归发现 Anthropic 仍传旧 usage 参数，修复后 OpenAI、Anthropic、预算、兼容、成本健康、路由、目录、运行证据、执行器、图片和 API 共 14 个文件 398 项通过；十个变更应用文件 Ruff/mypy 通过。

### 盘点补证（2026-12-15，M4 开发库，基线 `8f49b4b8`）

此前本地无存量证明。改用已确认的 M4 开发环境 `BEGIN READ ONLY` 聚合、`ROLLBACK`，9 条连接中上述四个 kind（含 LiteLLM 别名）启用 0、停用 0；按连接和目录类型关联的 ID、历史 ID 与模型前缀核对，匹配模型、实例、候选绑定及调用各 0。旧 DeepSeek 映射匹配 3 个模型，具备非负输入和输出价的 **0** 个，故不能直接删旧费率。仅为当时开发数据，没穷举独立策略 JSON、外部调用方和队列，更不能代表生产。旧接口和专有目录处理继续保留。

### 5. 新建收窄，存量照常，预览与保存只组装一次

- 改新建选项看 [NEW_PROVIDER_PRESETS](../../frontend/src/features/admin/ai-resources/provider-presets.ts)。从 16 个收至 7 个：通用、DeepSeek、Qwen、自定义与仍覆盖图片、语音、向量或本地开发的三个入口。保留完整资料映射供旧连接和参考资料，不将它直接做成新建菜单。普通兼容厂家不再逐个加预设。旧网关从自定义新建类型退出；编辑仍显示原类型，不用名字猜测覆盖已知网关，也不把诊断连接悄悄改成执行来源。
- [newProviderForm](../../frontend/src/features/admin/ai-resources/provider-workbench-state.ts) 是默认表单和切换预设的共同入口。换预设主动清空密钥、旧 ID、型号与覆盖项，避免发到新地址，保留启停意图。普通关闭、出错、返回和编辑走原有草稿保护。选择供应商不选择型号，选模型不改变运行绑定；显式空 `config.model_ids` 仍拒绝使用，旧元数据只在缺字段时回退。
- [providerConnectionPayload](../../frontend/src/app/admin/ai-resources/page.tsx) 统一目录预览与保存的 ID、地址、角色、模型和元数据；仅编辑取已保存配置，避免新建同名时串用。保存才固定图片能力及目录快照、处理打断确认；预览只用草稿且保持原密钥省略规则。合并重复连接查找，命名空间在进入模型列表前收为字符串，修复首轮 React memoization 检查失败，不关闭规则。
- 不写业务数据，不切模型。复用 [固定槽位](runtime-simplification.md) 而非新建自动路由；Connector 主备和上限 15 项、AI 资源 Vitest 48 项、[PC 定向 25 项](../admin-information-hierarchy-implementation-ledger.md)通过。覆盖旧连接重存、切换清空、预览与保存字段一致性、无预选、目录迟到及最后一个模型中断确认。

### 6. 目录与请求读同一份型号覆盖，去掉二次推断

- [兼容适配器](../../app/adapters/providers/openai.py)原先在目录、标签、图片禁用保护和返回格式四处各写一次查找顺序。现在只改 `model_metadata_override`：按原始上游 ID 优先、带命名空间的目录 ID 兜底，整条选取，不能跨 revision 拼字段。标签直接使用本次解析是否有有效 feature 声明，不再查第二次；图片与视觉的相同默认标签合并，但不互认能力。保留执行时独立检查禁用状态，不能靠旧目录授权。
- LiteLLM（历史实现，现已退役）过去先推档位，再把结果伪装成显式档位传回同一算法。删掉 `_derive_tier`，直接复用 `_infer_catalog_tier`；保留 `/model/info` 专用解析。只有真实上游字段和反例证明通用算法不能表达时才引入差异。
- 新测试先发现无窗口数据的默认值是 `0` 而非 `None`，改用有明确上游窗口的样本验证不混写，新旧均通过。9 个样例 ×（20 组兼容目录输入 + 4 种网关模式）的序列化结果改前改后一致。OpenAI、Anthropic、上游、连接注册和供应商 API 共 230 项通过，未调用真实厂家。

**历史复现（已由第 9–10 节解决，下两段不是当前操作说明）：不要把质量档当成协议。** 本地用模拟 `openai_compatible` 连接、默认区域、仅含 ID 的目录与另一次只返回其他型号的非空目录对照。在 [连接测试与目录补全](../../app/domain/provider_connections/service.py) `_merge_configured_catalog_candidates` 路径，已选但漏列的非图片模型不复用适配器生成的候选。无历史预览时，`deepseek-v4-flash`、`qwen4-max` 从 `balanced / chat_completions` 变为 `text / responses`，实例 ID 可不变；`example-pro` 本来就会因名字进入 `quality / responses`。这只说明代码会生成不同候选，不证明厂家支持、已发请求或生产受影响。补位标记为 `unknown`，不能当作当前验证通过。

下一步优先核对存量端点、配置和精确路由证据，再决定少数型号是否在现有覆盖项中显式指定文本协议。现有正规化**不接受** `chat_completions` 或 `responses` 作为覆盖值；不能只填字段就声称生效。缺目录时优先保留可追溯的同一路由，否则建议只展示、待复核，不能重新猜协议、补造验证或遇错换协议。未获切换确认前不改现有推断、绑定或验证条件，遵守 [ADR-054](../decisions/054-responses-output-boundary-and-no-silent-downgrade.md)。

### 7. 先确认谁拥有候选，再排序；托管策略只组装一次

- [目录刷新](../../app/domain/catalog/service.py)原来为全部 17 个 profile 排序，最后才丢弃消费者和已有人工配置的结果。现在优先跳过带 `runtime-profiles-admin-` 回执的托管配置（包括主动留空）；`text.ai`、`vision.ai`、编辑、分类只更新各自技术策略，不再计算四条不会保存的候选链。它们使用 `wp-ai.short-text` 的候选，任务、超时、预算及证据约束仍各自生效。没有把其它旧推荐档位改成受托管的链。
- 复用已有 spec 索引和一次实例索引，去掉被覆盖的视觉定义、逐候选扫描和嵌套型号选择。`_PREFERRED_MODEL_BY_PROFILE` 仅整理既有图像及音频偏好，不是增加文本型号的入口。托管候选继续先筛可见性、健康及供应商能力，按档位、权重、ID 排序；有精确匹配先限型号，再筛端点，最后取两个。改顺序可能把编辑端点当生成端点或意外换型号，禁止用提前截断替代。
- [routing_profiles.py](../../app/domain/wordpress_ai_connector/routing_profiles.py) 从同一组定义派生 ID，复用相同文本档位；分类的不同元数据保留。`managed_policy_fields()` 是目录初始化与 [Admin 保存](../../app/api/routes/service.py) 写入配置、绑定的公共字段；保存专属的意图与备注仍只在保存时加入。请求模型先去空白且保序，校验和落库直接用同一列表，重复项仍报错。技术策略只接受空候选回执，不另建链。新独立候选链须先证明真实执行需求、迁移与回退方案。
- 本地 SQLite 两轮刷新（初始、人工清空后）各 17 个 profile 的执行类型、默认策略、候选和选择策略改前改后一致。新图像端点顺序、保存空白测试在改前改后均通过；目录、路由、Connector、接入、供应商和契约等 8 个文件 364 项通过，追加重复 ID 断言后单测复跑通过。变更文件 Ruff、3 个应用文件 mypy 通过。

### 8. 后台与实际路由用同一条精确验证规则

- 原先 Admin 探测与运行路由分别维护能力到指纹的映射，展示可用文本槽、校验保存和实际执行又分别查证。以后查 [evidence.py](../../app/domain/model_capabilities/evidence.py)：`capability_route_fingerprint` 选已有探测格式，现由 `verified_route_instance_ids` 批量核对（第 29 节），只认同一实例、能力、连接、型号、端点和请求格式下仍有效的成功证据。文本缺连接身份直接拒绝；其他能力保留原身份兜底。没有改指纹内容、有效期、探测费用、需验证的范围，或把向量探测变成通用执行门槛。
- [路由](../../app/domain/routing/service.py)复用 `hosted_candidate_catalog_block`，只读文本列表复用本次投影已判定的目录阻塞项。保留独立的执行供应商检查、保存/探测特有的错误顺序、已保存但不可用的槽位及原因。**诊断与准入不同**：展示最近且同路由的记录，包括失败；执行不接受失败。兼容字段 `vision_evidence` 直接取 `capability_evidence.vision` 或空，不再二次校验、序列化。不要用最新一条泛化记录替代精确查询，也不要把声明或近期调用数当作验证。
- 新增同实例只换端点与连接换地址对照：旧证据不能重存、不能运行，仍看到已配置的槽位；保留视觉兼容字段一致性。改前改后 3 项对照均通过，目录、路由、能力、预算、Connector、API、契约与本地预览脚本测试 11 个文件 394 项通过，无真实探测。只有证据格式确实分叉时才引入新判定，并先给失效与迁移方案。

**另一个待决点：调价也可能影响同连接其他型号。** 临时 SQLite 中 A、B 共用连接，固定 B 的端点与型号，仅改 A 的 `price_input`，B 的文本指纹发生变化；仅改 `model_ids` 不变。[连接身份](../../app/adapters/repositories/catalog_repository.py)将整份 `model_metadata_overrides` 纳入文本身份。不要直接删除这个键或在验证失败时兼容任意旧指纹，否则可能让旧协议证据误放行。后续建议先盘点已验证路由，再评估只纳入影响本型号实际请求的字段；明确旧证据失效范围、重验成本和回退后再改。未核实生产发生过此情况。

### 9. 文本协议唯一入口（2026-12-18，替代 12 月 15 日旧规则）

文本、视觉仅 Responses。新模型先确认供应商的真实兼容性；默认目录种子不等于验证成功。旧实例不得自动升级，先修正受管连接声明（`endpoint_variant: responses`，附真实 `source` 与 `revision`），再刷新、检查实际实例，分别核验文本/视觉能力、绑定报价和预算。不能复用旧协议指纹或让客户端切换协议。非兼容模型停止使用。图片、向量、重排、音频、搜索与 Fetch 仍是专用接口。历史旧策略见 Git；不通过增加配置开关回退。

### 10. 上游漏列时只保留有依据的文本路由

- [连接补全](../../app/domain/catalog/configured_candidates.py)不再丢弃通用兼容适配器生成的文本、视觉候选并硬填 Responses。全量刷新和连接测试共用同一模型声明、命名空间、价格覆盖及[落库优先级](../../app/adapters/repositories/catalog_repository.py)。历史预览可提供能力类别、窗口与弃用提示，不能授权协议。保留图片显式端点和其它专用适配器的差异；未将旧非兼容连接强制改为 Chat。
- 缺列表项时，显式协议优先，否则只沿用同供应商、同型号已有的 Chat/Responses（只有一条历史路由时保留它的区域及实例 ID）。不沿用旧补全代码猜的 Responses，不把弃用或停用恢复成可用。无依据则保留选择和目录记录，但不创建可执行实例，诊断入口为 `unavailable_models / not_in_runtime_catalog`；等重新列出或补充有效声明后再同步。不会伪造验证，缺项不自动参加推荐排序；原人工主备仍受独立验证约束。目录完全失败仍走原错误路径。
- 代价：不再把只有历史预览的型号放入可选列表，旧的无依据补位实例可能被清理（关联验证随实例失效）。先盘点、备份再发布；M4 开发库当时 220 条文本/视觉实例中标记缺项的为 0，生产未知。恢复优先重新同步、核对并验证，不手工补写证据。只有真实的新来源能证明路由时才扩充来源，不再加协议猜测。
- 两个新 API 反例改前失败；现覆盖连续两次漏列后恢复、命名空间、显式价格和协议、无依据缺项诊断、图片独立声明。8 个文件 273 项通过，Ruff/mypy 通过。

### 11. 验证跟随实际文本请求，不跟随整张价格表（解决第 8 节待决项）

- 原因：旧指纹把同连接全部型号的覆盖表算在一起，改 A 的价格也会让 B 失去资格。现在[连接身份](../../app/adapters/repositories/catalog_repository.py)只在 `_TEXT_ROUTE_CONFIG_KEYS` 维护连接级请求参数，地址、连接 ID、推理参数等仍参与。型号和实际端点已经由[能力指纹](../../app/domain/model_capabilities/evidence.py)计算，不再把整个 `model_metadata_overrides` 重复算入。调价、改来源版本、同协议补声明或改其它型号，不单独使这条文本验证失效。连接测试状态、目录可用性、名单、价格计算、非文本指纹和预算仍各自检查。
- 协议例外不可删：只去掉整表会在声明已改、目录尚未刷新时误用旧证明。[请求适配器](../../app/adapters/providers/openai.py)与验证共用命名空间还原、上游 ID 优先的整条声明及协议核对。声明冲突或原生 Ollama 声明撤销时，旧实例不准入；不在同一请求改协议。Admin 投影、保存、探测前后、执行选路及 M4 本地探测脚本共用指纹入口，不按调用者分别选择哈希算法。探测前冲突返回 409，过程中切换则不记成功。允许独立验证过的备用继续用，不移除已保存位置。
- **上线前先查主备**：旧配置只要含该键（包括空表），旧算法产生的文本指纹就会变化。没有该键且路由不变的指纹保留。2026-12-15 M4 开发库只读聚合中，近 30 天匹配连接的 4 条文本成功记录中有 3 条在带覆盖表的连接上，其中 1 条关联 `wp-ai.short-text`；另 1 条不带覆盖表，也关联该绑定。当时未逐条核对指纹；第 35 节补核了开发库，生产未知。不得将旧证明改写成新证明、双读放行或自动付费重验。发布前备份绑定和配置，按目标库实际影响安排获准的验证；若无法保证可用主备则暂缓。回退代码后按旧算法复核原路由，不假定新证明可复用。
- 新增影响实际请求的模型级字段时，须同步说明如何识别本型号、是否需要重新验证，先写「本型号改变应拦、兄弟型号不受影响」反例。不要为展示或费用字段恢复整表哈希。
- 本地先复现调价连带失效、冲突未在探测前阻断；回归覆盖缓存复用、主协议改变只剩备用、探测中切换、撤销原生声明、地址/推理参数/端点改变失效。16 个定向测试文件 633 项通过，Ruff 和 6 个应用文件 mypy 通过，使用测试替身，无真实探测。

### 12. 旧文本档位只留兼容，暂不删路由

- 2026-12-15 查本地代码与 M4 开发库（只读聚合、回滚）：`text.economy`、`text.balanced`、`text.quality` 分别有 189、200、199 个绑定候选位置，`run_records` 分别为 0、5、0 行。候选数不是请求数，记录数不是成功数。没有查生产、外部客户端、未完成队列，不从零记录推断无人使用。
- **仍有消费者**：三个档位都经[模型目录](../../app/domain/catalog/service.py)输出 `recommended_sets`，并可按 `recommended_for` 筛选。`text.balanced` 还是 Cloud Addon `includes/class-cloud-runtime-request-guards.php` 的缺省值、[图片提示词规划](../../app/domain/runtime/service.py)在 `text.free-gpt55` 之后的备用，以及当时 `app/ops` 两个联调脚本（第 16 节已移除标题请求冗余字段，目前只剩通用 resolve）、`scripts/local-alpha-smoke.sh`、`deploy/remote-smoke.sh`、`deploy/deploy-to-ssh-host.sh` 的既有参数。用量页的历史标签不是调用，但后续仍要能读旧记录。
- **只改一处**：`_LEGACY_TEXT_TIERS` 同时给出旧推荐列表顺序与绑定排序，避免再维护两份 ID。保留候选顺序和 JSON 数组，不把三个档位指向新模型，不拿档位推断协议。日常 WordPress 选模仍只改 `wp-ai.short-text` 的主备；不要新增旧档位、为各业务再造选模或重写历史。
- 以后先核对目标环境的绑定、在途任务、历史及跨仓客户端与筛选请求，迁移明确消费者并验证回退，再决定是否分批退役。优先审查 economy/quality，最后才是 balanced。当前没有数据迁移；如回退本次合并，恢复原静态顺序并运行同一目录契约。新增顺序与绑定对照改前改后均通过；目录、路由和契约 4 个文件 44 项通过，Ruff/mypy 通过。

### 13. 模型 ID 只按一条完整目录键比对（2026-12-15）

- **原因**：模拟厂商复现三种分歧。`qwen` 连接下，上游 `Qwen/Max` 会被适配器不分大小写地当成已有前缀；` /local/ ` 能同步却不能用上游 ID 做指定模型测试；上游只有 `zeta` 时，双前缀 `fixture-gateway/fixture-gateway/zeta` 因别名集合相交竟能保存。这里的型号仅为测试数据，不是厂家可用性结论。
- **唯一修改点**：[model_identity.py](../../app/domain/provider_connections/model_identity.py)。通用兼容连接按 `config.kind`（缺省取 `provider_type`）及 `provider_id` 定前缀，原生 `openai` 默认空，自定义默认使用供应商 ID。`model_namespace_prefix` 显式配置优先，空串就是关闭。`resolve_catalog_model_id` 补一次精确前缀，`resolve_runtime_model_id` 只去掉一层，保留厂商目录和大小写。例如 `Qwen/Max → qwen/Qwen/Max → Qwen/Max`。第 6 节的整条声明查找已在第 11 节提为 `model_metadata_override`，不要重新在各调用点拆路径。
- 保存校验、目录补全、图片探测目标、执行名单与指定型号测试不再用多组别名、尾段或猜测前缀匹配。漏列按目录键去重。指定测试只读取目标连接的执行名单，少一次全供应商查询，仍要求启用、执行角色、凭据条件、对应可用实例和预算。旧专用接入不自动放宽名单；SiliconFlow 目录固定前缀与完整 ID 执行名单的差异仍保留。专用连接测试优先传完整目录 ID。不改网页、账号、绑定和历史数据。
- **发布前**：核对旧连接的缺失 kind、大小写差异、重复前缀和已有主备。上游路径若恰好与系统前缀同名同大小写（如 `qwen/max`），仅凭一个字符串不能区分已加前缀与真实路径；用不同的显式前缀（已测 `local/qwen/max`），不要猜。先备份，若会变更目录 ID 则先明确重绑和验证方案，不自动改库。回退代码不能恢复已同步的实例与证明。只有可复现的特殊协议差异才增加专用逻辑。
- 3 个反例改前失败；改后 12 个文件 533 项通过，补测同名路径显式区分、旧连接缺 kind、错大小写与错厂商拒绝后，两组 API 共 43 项通过。Ruff 和 7 个应用文件 mypy 通过，均为本地测试。

### 14. 目录能力先看声明，通用接入漏列时不再二次猜测（2026-12-15）

- `vendor-vl` 明示 `mode=text` 仍被当成视觉、向量编码器名字含 `gpt-image` 仍被当成生图、`metadata` 中的输入模态会漏读。已将 [OpenAI 兼容目录](../../app/adapters/providers/openai.py)的三段列表读取合为 `_catalog_values`；`_infer_catalog_feature` 先看经校验的覆盖与明确类型/模式，再看图片输出、向量或生图能力，最后才用旧型号提示。去掉与 `-vl` 重复的 `qwen3-vl` 识别项。仅能输入图片不代表可生成或编辑图片，仍保留旧图片、向量和视觉识别及独立的图片端点声明；没有改 Qwen 的请求参数兼容、定价或实际模型。
- 复现了同一份显式 `feature=embedding` 全量同步是向量，厂商漏列时却被通用补位重新猜成文本 Responses。现在[目录补全](../../app/domain/catalog/configured_candidates.py)对通用适配器直接接收其候选，不再枚举哪些能力可以复用。专用适配器的差异继续保留。由于 `embed.default` 按裸 `embedding` 标签也能排入推荐，漏列时[默认排序](../../app/domain/catalog/service.py)跳过该向量候选，重新列出后才恢复。保留目录中的已选型号与端点，不把补位当作验证，不改站点知识的向量配置。代价是只有漏列型号时默认向量推荐可能为空，发布前检查依赖，不能用文本端点填空。
- 增加能力时优先维护有来源的 `feature`，不要扩大关键词表或复制厂商分支。只有 ID 无声明的旧目录，以及图片输入与输出区别，仍需要独立反例才能进一步收窄。回退按本节对应提交恢复代码，复核目标目录、绑定和端点再同步，勿补写成功证明。
- 8 个本地对照改前 5 个失败，改后全部通过；含完整 → 漏列 → 再列出、同一型号两种写法不重复、向量不进文本及漏列不进默认推荐。目录、供应商、站点知识、向量与 API 等 15 个文件 437 项通过，Ruff/mypy 通过。

### 15. 同一个目录 ID 可以直接查详情，两套公开地址共用处理函数（2026-12-15）

- 用 SQLite 存入 `qwen/Qwen/Max` 后，两条已签名详情请求都在进处理函数前返回 404，原因是单段路径参数无法接收 `/`。改为在[目录路由](../../app/api/routes/catalog.py)完整接收路径，按整个 ID 精确查库，不用尾段或大小写猜测。不变更签名算法、`catalog:read` 权限、历史模型 ID 或外部 URL。空 ID 仍重定向到列表，静态 `platform-models/revision` 先匹配。
- 删除 3 个仅转发参数的 Python 函数，保留全部 6 个 GET 路径、路由名及操作 ID。今后改筛选参数只改 `list_catalog_models`。未发现仓内直接导入旧转发函数；只有两个地址的真实契约需要分化时才拆开。若回退会重新无法查看多段 ID，不用另建别名表。验证用例覆盖两入口的签名读取、错大小写与截短 ID 的 404、未签名拒绝、尾斜杠和版本入口。

### 16. 旧档位继续排查：传参不等于选路（补充第 12 节，2026-12-15）

- 本地检查 Cloud 和相邻六个项目，发现 Addon 构造 `npcink-cloud/connector-runtime` 时填的 `text.balanced` 属于请求字段，**不是正常标题生成的选模依据**。[请求映射](../../app/api/routes/runtime.py)按 `operation_contract.task` 重新取[任务配置](../../app/domain/wordpress_ai_connector/routing_profiles.py)。隔离测试库删除三条旧绑定后，分别不传档位、传 economy / balanced / quality，4 次模拟文本执行的响应与唯一一次供应商请求均使用 `wp-ai.short-text`。排查应看实际执行记录，不能只搜请求里的字符串。
- 移除 [Cloud 标题联调请求](../../app/ops/production_wordpress_ai_connector_smoke.py)中无效的 `profile_id` 常量，不替换成另一个硬编码；继续断言结果的真实档位、原审批和禁用回退要求。未运行正式联调，未改 Addon 仓。只有任务映射契约改变才重新考虑传入档位，回退仅恢复测试请求原字段。
- **仍不能删除**：两个目录入口都能按三个旧档位筛选；本地代码未找到 economy/quality 的直接业务调用，不代表没有外部读取或动态 profile 请求。`text.balanced` 仍是非 Connector 的 `live_site_runtime_smoke` 工作流、部署和本地通用 smoke 参数、图片提示词规划的实际回退入口。保留这些路径、历史展示及第 12 节的退役前提。没有在真实库删除任何绑定。
- 第 15–16 节定向验证：两个目录详情与一处多余传参改前失败，四组 Connector 对照改前改后均通过。目录、请求映射、模拟执行、联调脚本单测、路由与契约 10 个文件 348 项通过，Ruff 和 2 个应用文件 mypy 通过。仅本地结果，未验证外部代理对路径的处理。

### 17. 目录不再反向导入连接管理服务（2026-12-15）

- 原先连接测试依赖 `CatalogService`，但普通刷新又在循环里临时导入连接服务私有的 `_merge_configured_catalog_candidates`，靠延迟导入遮住环。现在两者直接复用目录内的 `merge_configured_catalog_candidates`；它只补快照，不访问网络、不写库。删除反向导入和旧私有入口，不新增服务、注册器或转发层。
- `catalog_model_namespace` 统一保存校验、展示、图片探测与补全，保留 SiliconFlow 专用目录固定前缀，不放宽执行许可。[读取连接选择](../../app/domain/provider_connections/model_allowlist.py)共用一份去空、去重逻辑，移除可注入的解析回调。配置中显式空数组仍优先于历史数据；目录和展示保留既有 128 字符限制，执行许可和保存核对仍用完整 ID。超长型号不是本次新增支持范围。
- 验证：两个独立 Python 进程正反顺序导入均成功，单独导入目录服务未加载连接管理服务。新增长 ID 与显式空选择对照；目录、图片声明、连接与 API 六文件 132 项通过，Ruff、5 个应用文件 mypy 通过。仅当实际契约分化再拆补全规则；回退本节需一起恢复导入与测试，无数据迁移。

### 18. 两个入口，一处提交目录和默认路由（2026-12-15）

- 旧实现两处创建版本、更新默认路由、提交并组装结果，批量刷新还对每家重复整表读取启用连接。现在 `refresh_catalog` 校验完供应商再依次取快照，网络请求不再夹在数据库写事务中。`_store_snapshots` 一次读取启用连接，按原 `connection_id` 排序取每家第一条补全，默认路由仍使用完整连接列表。所有型号、版本和绑定在同一事务提交。普通刷新即便只有一家，版本仍属整批。
- [连接测试](../../app/domain/provider_connections/service.py)的显式同步分支（2027-01-01 起仅限 `sync_catalog: true`）必须先检查上游非空，再按本次连接补全，不用别家的账号，也不把预览补成成功；`store_provider_snapshot` 接收成品，不重复拉取或补全。保留来源、连接备注、原始与补全数量、样例和同步回执。删掉只包装状态再拆开的 `_store_model_provider_catalog`，补全或写入异常都按 `catalog_sync_failed` 脱敏；抓取失败、空目录仍在 `catalog_fetch` 返回。
- 取舍：先在内存持有本批快照再写库，适合少数厂家；一批内用同一次读取的连接状态，不宣称跨网络请求锁定配置。只有实际目录规模或并发变更证明有问题时再讨论分批；回退本节需同时恢复两个入口和默认路由的读取方式，不拆成逐家提交。
- 本地 SQLite + MockTransport：[批量测试](../../tests/domain/test_catalog_service.py)两家供应商改前读取启用连接 3 次、改后 1 次，第二次写入故障未留下模型、版本或绑定。[双入口对照](../../tests/api/test_model_onboarding_runtime.py)完整 → 连续两次漏列 → 恢复，每步仅拉取一次，核对端点、默认资格与版本归属。9 文件 218 项通过，另测空目录与两种异常脱敏 3 项通过；Ruff、2 个应用文件 mypy 通过。

### 19. 区分型号提示、请求参数和真正的路由（2026-12-15）

- [兼容请求组装](../../app/adapters/providers/openai.py)原来在 Chat 与 Responses 各检查一次 `qwen3-vl`，随后共 6 次删除尚未写入的推理字段。实测 `extra`、`thinking` 和 Chat 的连接默认值在这之后才合并，旧代码没有过滤这些参数。现在 `_build_http_request` 只对去掉 Cloud 前缀的实际型号判断一次，保留原有 `think=false` 优先级、共用温度和缓存亲和设置，删除无效操作。两种协议仍各自处理消息、输出上限和工具；Ollama 原生、图片和向量在此前独立返回。
- **没有**把这个旧兼容项推广到 Qwen 全系列，也不声称上游一定关闭思考。若实际部署有冲突，先取得明确的请求约束和反例再决定是否拒绝或清除显式参数，不要把无效的 `pop` 移到末尾悄悄改变调用语义。
- [专用补位](../../app/domain/catalog/configured_candidates.py)与兼容目录重复的六个生图提示合为 `LEGACY_IMAGE_MODEL_HINTS`；`z-image`、`ernie-image` 仍只扩展兼容目录识别，不给其它适配器的裸 ID 增加能力。新型号优先提供带来源的明确声明。LiteLLM `/model/info` 对视觉、向量和不支持的图片有独立约束，不强行合并。
- 不删 `_infer_catalog_tier` 的 balanced 提示：`pro-v3` 等同时命中 quality，去掉优先级会影响历史推荐顺序。`gpt-5.5` 免费标记、GPT-6.1 Sol 继承默认参数、旧 DeepSeek 价格各自有不同契约，不混入通信协议或新厂商名单。
- 本地改前改后对照 5 个型号 × 2 个协议 × 3 种连接默认值 × 4 组请求参数，120 组路径和 JSON 内容相同（忽略对象键顺序）。新增前缀含关键词、专用补位与独立 token 上限对照；适配器、连接、目录、Connector 等 9 文件 505 项通过，Ruff、2 个应用文件 mypy 通过。回退只还原本节组装与提示表；未测试真实厂家。

### 20. 旧档位实测：图片翻译仍需要 balanced（2026-12-15）

- [实际调用入口](../../app/domain/runtime/service.py)有两个：要求翻译的已审核图片提示词，以及图片来源的语言模型提示词规划。前者没有路由会停止生成，后者保留规则候选。它们不是 WordPress 标题选模，不应静默改成 `wp-ai.short-text`。第 16 节证明标题不依赖旧绑定，不能据此删除全部旧档位。
- [本地 API 对照](../../tests/api/test_runtime_execute.py)在隔离 SQLite 中逐步移除绑定，使用模拟适配器记录实际 `profile_id`：两个都有时翻译用 `text.free-gpt55`；只移除首选后用 `text.balanced`；都移除则 `image_generation.prompt_translation_unavailable`，零次厂商请求。前两种各有一次翻译和一次图片请求，幂等重放不多发。这里是**路由解析失败**后的备用，不是厂商报错后换模型；没有删除任何真实绑定。
- 两条固定路径无需通用循环、末次异常变量和永远不可达的兜底错误。现在只在首选解析抛 `RoutingError` 时解析备用，失败直接交给原调用者。Python 侧仅 [LEGACY_BALANCED_TEXT_PROFILE_ID](../../app/domain/hosted_model_defaults.py) 保存这个 ID，由目录、规划和 [通用 resolve 联调](../../app/ops/live_site_runtime_smoke.py) 共用。排序仍只改 `_LEGACY_TEXT_TIERS`。不依靠 Python 常量改写外部契约；三个 Shell 脚本、历史展示、Addon 未动。
- 退役条件仍见第 12 节。economy/quality 仅凭本地没有直接业务调用不能删，对外目录仍支持这两个筛选；balanced 还需替代并验收上述图片路径和通用联调。若回退本节，恢复固定顺序和原字面量，不改库。三组对照改前、改后均通过，运行时、目录、路由、联调脚本等 8 文件 200 项通过，Ruff、4 个应用文件 mypy 通过。

### 21. 不再分别维护预解析和执行排序（2026-12-15）

普通画像实例偏好曾只影响执行。现两条路径共用 `_resolve_model_route`，不把偏好提升为连接选项或新档位。固定主备顺序、候选资格和旧队列不变。反例、验证及回退见 [Runtime 第 14 节](runtime-simplification.md)。

### 22. 画像来源：初始化、人工保存和运行消费各负其责（2026-12-15）

- 以前 Admin、目录刷新和 M4 初始化脚本各写 `runtime-profiles-admin-`。前缀一旦漂移，刷新就可能误覆盖人工选择。现在共用 `ADMIN_PROFILE_REVISION_PREFIX`，实际字符串不变。人工保存（含主动留空）优先，目录只初始化或更新非人工配置；读取仍按原 `runtime_candidate_source_profile_id` 找真实候选。历史迁移保留原字面量，不能依赖会变化的应用常量。未运行 M4 初始化脚本。
- 平台、连接器和操作契约在启动配置、Admin 读出、运行校验与运行证据间重复维护。现在共用只读 `HOSTED_PROFILE_CONTRACT`。`HOSTED_PROFILE_SURFACE` 只标记持久化托管策略，不能混入公开请求。Admin 输入的 Literal 仍锁定 v1 契约；正式升级要走迁移，不能只改常量。
- [七项画像对照](../../tests/api/test_wordpress_ai_connector_runtime.py)逐项比较目录初始值和后台返回，覆盖人工修改后刷新及错版本拒绝。两项改前改后通过；目录、路由、Connector、M4 脚本单测与两类迁移等七文件 338 项通过，Ruff/mypy 通过。回退同步恢复读写各点，不变更已有记录；没有新版本契约时不再复制判断。

### 23. 缺省值按使用时机区分（2026-12-15）

同样叫“默认超时”，值却不一定相同。只合并原来一致的兜底值，不把已保存的画像改成全局默认。

| 场景 | 改哪里 / 保留什么 |
| --- | --- |
| 托管画像初始化、后台 GET 读到缺字段 | [画像规格](../../app/domain/wordpress_ai_connector/routing_profiles.py)的 `timeout_ms`、`max_retries`、`allow_fallback`。共享候选不等于共享执行预算。 |
| 普通目录初始化、v1 写入包含的画像缺字段、Connector 读取旧策略缺字段 | [DEFAULT_MODEL_TIMEOUT_MS](../../app/domain/hosted_model_defaults.py) 30 秒；重试 0、允许备用 true。PATCH 保留其他画像，不是对已提交画像逐字段合并；后台发送完整字段。不要据此给空主备补模型。 |
| 执行前 | 先按原流程应用策略约束。固定槽位只有显式 true 才允许备用，不能用普通链的缺省 true 推断可切换；单次尝试、总预算和限额另行约束。见 [Runtime 第 15、19 节](runtime-simplification.md)。 |

M4 脚本中分类 60 秒是开发初始化覆盖，不是规格默认值，不据此调整目录或赋予人工保存优先级。未运行脚本或改库。测试与回退同 Runtime 第 19 节；若改变公开缺省语义，先明确版本与旧客户端行为。

### 24. 删除没有应用消费者的 13 个非敏感设置（2026-12-15）

全仓追到字段声明、校验、Compose 透传和测试，不把声明或验证自身算作功能。删除 [Settings](../../app/core/config.py) 下列字段、两段无效数值校验、[生产 Compose 模板](../../docker-compose.prod.yml) 中 8 行相应透传和一处无效测试覆盖；未触碰实际环境或部署。

- `openai_organization`、`openai_provider_label`：适配器读取连接的 `config.organization` 和 `display_name`。可选 DeepSeek 测试单独读同名标签环境变量，不通过 Settings，未删也未跑实调。
- `minimax_admin_env_path`、`web_search_admin_env_path`、`image_source_admin_env_path`：无应用读写方，不为后台恢复写本机环境文件的入口。`siliconflow_pricing_url` 不参与价格读取，不能据此推断已同步价格。
- `huggingface_base_url`、`huggingface_timeout_seconds`、`huggingface_model_allowlist`、`ollama_base_url`、`ollama_model_allowlist`、`ollama_catalog_enabled`、`ollama_catalog_limit`：不决定现有连接、模型许可或目录。Ollama 原生传输仍看兼容连接上的 `endpoint_variant=ollama_chat`；[知识库](../../app/domain/site_knowledge/service.py)仍读 `ollama_timeout_seconds`。保留旧厂商凭据的生产禁用检查、TEI 校验和注册表实际读取的超时。

老变量无需先清理；现在即使类型错误也不再导致应用启动失败。[回归测试](../../tests/contract/test_security_config_contract.py)改前复现三个校验错误，改后通过且有效超时仍能覆盖。部署配置、安全、注册表、发布模式、后台连接五文件 175 项及 Ruff/mypy 通过。若外部工具确需容器内透传，先给出实际调用和受影响角色；回退需同步恢复对应字段、校验与模板，不整批复活旧开关。

### 25. 共享选模不再声明三份无效排序（2026-12-15）

- [目录刷新](../../app/domain/catalog/service.py)对 `TEXT_MODEL_CONSUMER_PROFILE_IDS` 只初始化各自执行策略，随后跳过选模。编辑、分类、视觉规格曾声明实际不会读取的档位，旧测试甚至鼓励维护它们。现在[画像规格](../../app/domain/wordpress_ai_connector/routing_profiles.py)里只在 `wp-ai.short-text` 写共享初始化顺序。`text.ai` 同样跟随。实际来源仍由 `runtime_candidate_source_profile_id` 明确决定，不根据空排序猜测。删掉无人读取的 ID 元组和单调用方 `.get()` 包装，统一查 `WP_AI_CONNECTOR_PROFILE_SPECS_BY_ID`。
- 不是改用某个默认厂商。人工主备、显式留空、旧绑定保留、视觉验证、独立任务/预算和其他媒体排序不变。新建两份隔离 SQLite，样例目录刷新前后版本对比：17 份画像与 13 份绑定的执行种类、策略和候选逐项相同（不比时间和随机版本号）。[目录测试](../../tests/domain/test_catalog_service.py)确认四个消费者不生成独立绑定且解析为同一个来源；Connector、目录、选路与操作四文件 318 项及 Ruff/mypy 通过。
- 回退只需还原规格、查询和相应测试，不动库。如要让某项独立选模，先提供共享模型不能满足的任务证据，明确人工绑定迁移、能力验证和回退；只恢复 `ordered_tiers` 不会生效。

### 26. 从模型许可链去掉整份 Settings（2026-12-15）

- 后台读出、保存、探测和 `RoutingService` 逐层转传 `settings`，但末端从未读取。这容易让人误以为环境变量能给模型放行。现在 [build_provider_model_allowlist](../../app/domain/provider_connections/model_allowlist.py) 只加载启用连接，再交给 `provider_model_allowlist_from_connections`，无数据库时也用同一计算。行内只取一次供应商 ID，保留来源角色、执行适配器、凭据存在、免密与 Jina 特例。适配器构造、解密和授权仍在原处。
- 不删除 `execution_provider_ids`：未声明模型范围时可能需要运行时注入的适配器。显式 `config.model_ids=[]` 仍不能退回历史 metadata 或靠注入放行。对照修改前版本，432 组角色、身份、凭据、免密、模型选择和注入组合，另加 3 种无数据库路径，许可集合与查询结果一致。旧 Python 调用方应删除 `settings=`；未改变 HTTP 契约。回退同时恢复内部签名和调用点，不需要数据迁移。没有实际影响许可的输入，不再向路由传配置对象。

### 27. 有读取方的历史配置先保留（2026-12-15）

| 仍保留 | 现有行为与删除门槛 |
| --- | --- |
| 连接 `timeout` | [适配器构造](../../app/adapters/providers/registry.py)按真值依次读取 `config.timeout_seconds`、旧 `config.timeout`、对应类型的 Settings 超时。数字 0 跳过；已选中但不可转换的值回到 30 秒，负数下限 0.001 秒。与模型总预算分开。新配置只写 `timeout_seconds`；查清启用、停用连接和写入方，迁移并对照有效值再删旧读法。 |
| `metadata.model_ids` | 仅在 `config` 无 `model_ids` 键时回读。先核对无键但有历史选择的连接，迁移后验证显式空、长 ID、命名空间及目录/执行一致性，不能简单改成 `or`。 |
| 旧厂商类型、档位及人工版本 | 见第 2、12、20、22 节。保留真实消费者、历史查询和人工留空；只有已核实存量、替代调用和可回退迁移后才另议退役。没有查询实际环境，不宣称存量为零。 |

[现行契约](../cloud-hosted-runtime-profiles-v1.md)原来写死六个画像，且把早期切换时的用户及音频状态写成现状。现在指向实际规格表（含 `vision.ai`），注明 PATCH 粒度和暂停边界，历史记录不删除。连接超时与身份的六组[本地构造测试](../../tests/domain/test_provider_connection_registry.py)不访问厂家；本节仅补记录与测试，不改变兼容行为。回退文档或测试不需要改连接。

第 26–27 节本地验证：连接注册、投影、路由、能力、服务设置、M4 配置脚本模拟及相关 API 十文件 401 项，文档契约 18 项，Ruff、7 个应用文件 mypy 通过。未运行 M4 配置或生产操作。

### 28. 目录按键读取，展示按保存顺序（2026-12-15）

- [CatalogRepository](../../app/adapters/repositories/catalog_repository.py) 原来把模型/厂家查成字典，按传入 ID 展成列表，路由和后台又转回字典。现在 `models_by_id`、`providers_by_id` 直接给索引，只有推荐筛选按保存顺序取模型。实例不同：实际分派、校验需要槽位顺序，保留 `list_instances_by_ids`。统计仓库是另一条链路，不改。
- [推荐集合](../../app/domain/catalog/service.py)不再按画像逐个查绑定与实例。先通过 `runtime_candidate_source_profile_id` 确定真实来源，一次查绑定，一次只读实例和模型两个 ID。保留原槽位（含重复和缺失），型号按首次出现去重。后台分别批量读取规格对应的画像、绑定，备注取自身，生效候选取共享来源，不改人工留空和历史行。
- [SQL 回归](../../tests/domain/test_catalog_service.py)改前第一次断言实测 11 次绑定读取，改后绑定/实例各 1 次。隔离 SQLite 样例，目录列表 SELECT 总数 22 → 5，后台画像 40 → 28；不是线上延迟。对照目录、后台、双候选路由及 4 种绑定 × 12 种筛选，忽略生成时间与版本号，返回内容一致。目录、路由及 API 五文件 318 项与 Ruff/mypy 通过。恢复旧接口需同时恢复消费方的顺序转换；不涉及数据迁移，勿据此引入进程缓存。

### 29. 同一次选路只查一份连接，区分展示和执行证据（2026-12-15）

- 接续第 26 节：`build_provider_model_allowlist` 自行开会话查连接，路由身份和图片修复又各查一遍。现在删除这个中间入口；[目录仓库](../../app/adapters/repositories/catalog_repository.py)按连接 ID 排序读一次启用行，`provider_model_allowlist_from_connections` 和 `provider_route_identities` 用同一份数据。保存前中断检查保留 `proposed_allowlist`，不能用现有许可覆盖拟议选择；能力探测返回后仍重新读取连接，防止探测期间端点变更。脚本与夹具显式传连接，无跨请求缓存。
- 后台 `latest_capability_evidence` 一次取各实例各能力最近一次记录（时间、ID 降序），同一路径的新鲜失败仍显示。执行和保存查 [verified_route_instance_ids](../../app/domain/model_capabilities/evidence.py)，按能力与精确的 `(instance_id, route_fingerprint)` 对批量取证，仍要求通过且未过期。后台共享文本槽只做一次准入查询。不把最近一次诊断当作准入证明，也不能把不同实例的指纹交叉匹配。每项最近运行记录仍针对各自任务与绑定时间，未合并。
- [双候选反例](../../tests/api/test_wordpress_ai_connector_runtime.py) `test_text_chain_shares_connection_reads_and_requires_exact_evidence`：另一条路由更新的成功不能放行主槽，更新的失败不能挡住有效备槽。改前连接/证据查询数在选路为 2/2，后台为 3/14，改后分别 1/1、1/2；第 28 节同一夹具总 SELECT 选路 8 → 6，后台 40 → 28 → 14，对照内容相同。九文件 404 项及最终槽位整理后定向 27 项、Ruff/mypy 通过。仅本地 SQLite，未对真实库测性能。回退同步还原仓库与所有调用点，保留反例；只有证据契约统一后才可合并这两类查询。

### 30. 追踪费用先区分模型尝试和外部来源（2026-12-15）

定价仍见第 4 节，记录已发生的结果、拒绝、异常与来源用量查 [Runtime 第 21 节](runtime-simplification.md)。不要为了共用记录格式让自动搜索、独立搜索、图片识别与普通主备共享同一个预算或重试判断。

### 31. 当前绑定不是历史调用证据（2026-12-15）

`wp-ai.short-text` 的修改只影响之后的选路，不应重排已有候选的任务。无有效候选时的旧队列回退、未必回填策略的实测限制、回退与退役门槛见 [Runtime 第 22 节](runtime-simplification.md)。不要在适配器或旧任务中再加一层默认厂商判断。

### 32. 目录请求的失败只处理一次（2026-12-15，04a）

OpenAI 兼容、Anthropic 和存量 LiteLLM 原先各复制目录 GET、异常转换、`data` 校验、空目录拒绝、排序与快照。现在统一改 [OpenAIProviderAdapter._read_http_catalog](../../app/adapters/providers/openai.py)，三个 `_fetch_http_catalog` 各自只指定路径与单项解析器。不能把 LiteLLM 的 `model_name` 解析器直接覆盖到通用 `_build_catalog_model_seed`：手工补候选仍传 `id`。目录失败不是一次模型执行，不能转样例或消耗重试。

Anthropic 沿用父类客户端、超时上限、截断和通用 HTTP 映射，只自定请求头、错误类型优先级及 524/529。它按错误码决定重试，不补写 OpenAI 的 HTTP 状态证据。MiniMax 的业务码和 5xx 意义不同，保留。OpenAI 去掉不曾替换请求的别名和与默认结果相同的 422 分支。

本地 MockTransport：新增 18 个目录失败和 6 个 Anthropic 错误优先级案例改前后通过；两个适配器 100–599 共 1,000 个状态码改前后一致；9 文件 288 项、Ruff/mypy 通过。回退本批即可，不改存量。只有目录分页、封装或错误协议确有不同才分离对应差异，不恢复整条复制链。

### 33. 一次适配器执行只发一次模型请求（2026-12-16，CNY-06c1）

[OpenAI `_execute_http`](../../app/adapters/providers/openai.py) 只按首包配置发送，不再在 400 后剥掉 `metadata`、`response_format`、`prompt_cache_key` 或把 `temperature` 改成 1 重发。缓存键不会因上次拒绝被实例永久禁用；缓存亲和证据以实际发送的 payload 为准。结构化提示、结果校验、原有错误映射、超时及图片流式／编辑限制不变。旧网关拒绝首包时明确失败，须调整既有连接／请求配置或上游，不加自动改包开关。

同实例重试、换备用和调用方新重试仍由运行层决定，不与适配器执行合并。删除的是 `ProviderExecutionRequest.single_provider_attempt` 透传，不是 Toolbox 执行契约的同名策略，Connector 固定槽约束也不变。验证见 [§48／06c1](#cny-06c1openai-适配器不暗中重发2026-12-16仅本机)。

**历史（2026-12-15，04b，现已替换）：** 当时只将四类参数拒绝的判定合成一次解码，保留最多三次重发及自动禁用缓存键；固定槽、单次契约、能力探测与图片编辑绕过重发。7 个新增 Mock 用例、4,320 组序列及七文件 471 项当时证明的是重构等价，不是单发或费用对账。

### 34. 用量转为执行结果只维护一份字段表（2026-12-15，08）

Chat、Responses、向量、图片和 Anthropic 原来各自复制规范化用量与价格的八个字段。现在改 [ProviderExecutionResult.from_usage](../../app/adapters/providers/base.py)。协议字段仍由 [compatibility.py](../../app/adapters/providers/compatibility.py) 归一，`_estimate_cost_details` 负责目录价格与历史缺价兼容；图片正数直报价连同模式一起覆盖，解析失败也沿用相同成本。Ollama Chat 没有未缓存输入证据、图片错误不保证输出量，不能为统一形状补零或虚构字段。

核对 [调用落库与预算](../../app/domain/runtime/provider_execution.py)：按实际 attempt 写调用、按调用 ID 记用量，预算预占不是最终价格；未知派发结果或无价、部分价不得当作免费，保留预占。日/月计数器的逐项行锁、历史汇率快照、信用额度和计价公式未动。改前六文件 208 项通过；8 个端点 384 组返回、异常、用量及预算比较一致；改后含缓存计量、额度、事务的 329 项及 Ruff/mypy 通过。回退本批不重算历史；只有协议确实缺证据才单独映射，不按型号复制。

### 35. 集成前按槽复算，而不是数成功记录（2026-12-15）

范围及历史调用见[总表](system-simplification.md#集成复核与删除2026-12-15)。M4 开发库 `8f49b4b8` 只读；**不改验证、不消费额度、不替换共享预览**。这里是按配置离线复算，不是调用或服务健康证明。

1. 启用连接按 `connection_id` 排序，同一供应商取首条。按[连接身份](../../app/adapters/repositories/catalog_repository.py)构建新文本身份；旧算法只多 `model_metadata_overrides`。在开发机内存复用两版相同的 `build_provider_connection_route_identity` 和 `text_model_probe_fingerprint`，输入限于构造身份和名单必需字段，凭据只判断有无。按实例、型号、端点、格式、`text`、`verified` 和 30 天有效期匹配，再核声明、名单、目录与健康；不打印配置或指纹。未解密凭据，未验证实际适配器注册和上游可达性。
2. 文本/视觉 220 个实例（Chat 198、Responses 18、原生 Ollama 4），其中 210 个能关联启用连接，关联者协议冲突 0，缺项标记 0。精确证明由 4 个降至 1 个。`wp-ai.short-text` 两个位置在目录与名单都通过，**第一位旧/新均匹配，第二位仅旧匹配**。差异源于覆盖表参与旧指纹，不是改协议、过期或厂商失败。
3. **更正：原核对只查了旧名 `deepseek-v4-flash`，据此断言两槽均非目标是错误的。** 现用名见第 36 节。目录按旧费用规则小写归一后旧名命中 1 条，但原 ID 大小写不同，不能据此构造可执行型号；名单未选中且无当前证明。目录和启用连接选择未匹配 `qwen4-max`。核供应商实际返回的完整 ID 与大小写，不拿测试别名补目录。291 个目录型号的两项运行价均空，含 3 个命中旧费率的型号；16 个旧名 Flash 历史文本候选缺至少一项基础价。**保留旧估算**，按当前真实选型补齐并验证计价后再议，不改历史账。
4. 9 条连接均启用。第 2 节旧类型、关联型号/实例/绑定与调用匹配均为 0；按旧名称检索绑定策略、画像默认策略、服务设置和运行候选均未命中。第 27 节旧 `timeout` 及只靠 `metadata.model_ids` 的连接均为 0，两处都有型号键的 5 条仍以 `config` 为准。旧 `text.balanced` 仍有 5 条历史运行。不能据一套开发库删除旧类型、接口及读取路径。

**若仍需双槽**，先备份绑定和配置，单独批准验证预算，在隔离候选上按新规则验证备用并确认主备均可用。单主方案见下节。

### 36. 只保留现有 Flash 主选的核对与回退（2026-12-15）

**不新建连接，不建别名表，不让 Qwen 自动接手。** [官方型号与价格](https://api-docs.deepseek.com/quick_start/pricing/)使用 `deepseek-flash`，仍接收旧名，但不能据此合并历史调用、套用旧价格或沿用另一条路由的验证。[Responses](https://api-docs.deepseek.com/api/create-response/) 支持该 ID。核查时先找主槽实例，再比对连接、上游完整 ID、协议、名单和精确证明；带命名空间的目录末段匹配只用于检索。

M4 开发库同一基线只读补核：官方直连 1 条，已启用、已选中，第一槽正是 `deepseek-flash` / `responses`，目录可用、未弃用，证明见第 35 节。连接无覆盖表，目录没有完整运行价。[旧费率](../../app/adapters/providers/openai.py)不匹配此 ID；[无价估算](../../app/adapters/providers/compatibility.py)可返回 `unpriced` 和 0。预算预留、估算、厂商实付是三件事。历史样本见[总表](system-simplification.md#真实编辑证据与下一步)。

**以下为隔离验证背景，不是共享环境写入指令。跨版本顺序以第 40 节为准。**

1. 留存原版本、原连接完整配置、主备顺序、策略和验证状态，敏感数据不进 Git。先用候选代码按第 35 节复算主槽；不匹配就停。**不要先在旧版加价格覆盖**，即使新增空的 `model_metadata_overrides` 也可能改变主槽旧指纹。
2. 接受主选失败直接报错后，只改 `wp-ai.short-text`：`candidate_instance_ids` 只放原第一槽实例，`allow_fallback=false`、`max_retries=0`，保留超时与备注。[管理页](../../frontend/src/app/admin/runtime-profiles/page.tsx)清第二槽不会清勾选，加第二槽会重新勾选。刷新后核 `configured_candidate_instance_ids` 和可用候选，不能把失效的备用当作已删除。按[共享关系](../../app/domain/wordpress_ai_connector/routing_profiles.py)再核 `text.ai`、`vision.ai`、`wp-ai.editorial`、`wp-ai.classification`。共享候选不等于共享重试、超时或执行契约。
3. 仅在新指纹规则下，确认计价口径再合并 `config.model_metadata_overrides["deepseek-flash"]`，保留其他字段、名单、命名空间和 `responses` 协议，记录 `source`、`revision`。[保存连接](../../app/domain/provider_connections/service.py)会替换配置，配置变化会重置测试信息，不可只交覆盖片段。核目录、候选、协议、证明、调用和用量；不重算历史。官方峰谷价不同，单组静态价格只能估算，不为此增加时段路由。下方数值仅是本次模拟输入，实际操作前复核账户报价。
4. 缺证明时停下，另核[分项探测](../cloud-hosted-runtime-profiles-v1.md#separate-text-and-vision-evidence)预算：缓存命中可无请求，文本最多 2 次，明确选择视觉才另发最多 2 次，不算在标题/摘要两次业务提交内。失败或出现意外派发立即停；跨版本恢复须按第 40 节顺序进行。不要改写验证记录或双读放行。

**本地证据**：[Connector 测试](../../tests/api/test_wordpress_ai_connector_runtime.py) `test_single_text_primary_survives_refresh_and_fails_without_fallback` 通过两次 PATCH 从双槽改成单槽，刷新后五个画像只保留主选。客户端允许备用、主选模拟 503 时，标准文本请求失败，只派发一次、无重试、仅一条失败记录。测试的 PATCH 信封收为一处。

另用临时 SQLite、合成连接和 `MockTransport` 走真实适配器：3 次模拟读目录，无证明保存被拒；4 次模拟验证后改为单主，同协议加价刷新命中验证缓存。模拟结构化标题、纯文本摘要各成功一次，503 一次失败，三次均无备用。按峰值示例，每百万 token 的 `price_input / price_cache_read / price_output` 为 USD `0.30 / 0.006 / 1.20`，每次成功 500 未命中 + 500 命中 + 100 输出，估算 USD `0.000273`。此对照直接注入配置，未验证连接保存、真实厂商或 WordPress 编辑采纳。

**真实调用前的停线条件**：旧基线 `8f49b4b8` 和候选的 [apply_managed_policy](../../app/domain/wordpress_ai_connector/runtime.py) 均按服务端画像取 `allow_fallback`；即便客户端传 `false`，双槽仍可能在 503 时派发第二次（`test_connector_model_slots_bound_dispatch_and_usage`）。不能把“点击两次”当作“最多调用两次”，也不能借用共享双槽做单主验收。

[官方 Ability 隔离联调](../current-wordpress-ai-entry-to-feedback-flow-v1.md#标准文本反馈复核2026-12-15)两次模拟 Responses 正文分别为 2,423 / 2,832 字节，`max_output_tokens` 均为 663，无工具。与上面手工构造的结构化标题不同。此样本可按每次正文 ≤ 8,192 字节、输出上限 ≤ 1,024 预检；若按每次 16,384 输入 token 留量、全未命中和峰值价格，两次估算 USD 0.012288。字节不是 token，预检不是账单或硬限额。真实请求前复核账户单价、输入及输出限制，不能确认在限额内则停；不得因模拟通过放宽真实路由验证。额度及状态只更新[总表](system-simplification.md#真实编辑证据与下一步)。

### 37. 单主真实调用：标题成功，摘要用尽输出额度（2026-12-15）

**先看用量，不要把 HTTP 200 当生成成功，也不要加自动备用。** 开发机 WordPress 7.1.4 / AI 1.5.0 / Addon `6406492` 通过官方 Ability 内部 REST 和签名进程桥调用 M4 上的 Cloud `44222c36`。共享开发库 `8f49b4b8` 只读快照中，核第一槽官方直连、名单、健康和精确未过期的文本证明。仅在 M4 一次性进程内初始化真实适配器，再加载隔离测试配置，避免测试环境覆盖解密设置。未向开发机复制密钥。

- 临时内存目录和独立 SQLite 使用合成站点、原主槽与原证明。只在副本按第 36 节补峰值估价，确认指纹未变；PATCH 禁用备用和重试，保留 45 秒超时，复核五个用途均只有主选。未测试共享 Admin 保存或全目录刷新。预检禁止对厂商发包，真实调用核输入摘要、模型、官方 Responses 地址、长度和输出限制；仅放行每项一次 HTTPS POST，传输重试为零。计数和金额见[总表](system-simplification.md#真实编辑证据与下一步)。

| 官方操作 | 厂商 HTTP 往返 | 输入 / 输出（其中推理） | 从厂商到 WordPress 的结果 |
|---|---:|---:|---|
| 标题 | 1,053 ms | 473 / 120（106） | HTTP 200、`completed`，Cloud 成功，WordPress 返回 20 字符建议，未写稿 |
| 正文摘要 | 2,630 ms | 539 / 663（663） | HTTP 200、非 `completed`，没有可交付的摘要，立即停止 |

两次 `max_output_tokens` 都为 663，均未传 `reasoning`。[官方 Responses](https://api-docs.deepseek.com/api/create-response/) 默认开启推理，推理与可见输出共用上限。本次摘要的输出额度全部用于推理；隔离脚本仅保留完成与否和用量，未留具体 `status` 字符串或 `incomplete_details.reason`，不能断言确切终止码。它在响应进入适配器解析前停止，因此没有完整的第二次 Cloud 失败落库和 WordPress 错误回执。离线用同用量构造 `incomplete` 验证得到 `provider.output_contract_invalid` 并保留用量，不代替真实回执。

**当时的实现（后续见第 38 节）**：[适配器](../../app/adapters/providers/openai.py)现有连接参数 `default_reasoning_effort=none` 仅在 Chat 生效。离线组包确认 Responses 仍无 `reasoning`；内部显式 `thinking.budget=none` 可生成 `reasoning.effort=none`，但不属于 WordPress 标准请求字段。优先评估在 Responses 组包处复用已有连接选项，保留显式值与未配置行为，不加标题/摘要专线、型号开关或静默重试。先查其他连接及协议兼容；该配置参与文本指纹，改值不能沿用旧证明。若改变现存配置的实际发包语义，也须复核既有证明，不能只看配置是否变动。本批未改运行代码、未验证关闭推理后的实际效果。

收尾：账本关闭，M4 临时目录残留 0；共享双槽与备用许可未变，主选仍为 Flash / Responses，目录基础价仍空，原 6 条同名调用未增加。已清理本机临时站点，未同步、部署或提升共享预览。离线供应商及槽位定向测试 34 通过、325 未选、1 条 Starlette 弃用告警。

### 38. Flash Responses 复用连接的显式关闭推理选项（2026-12-15，仅本地）

**只改连接的 `config.default_reasoning_effort`，不改 WordPress。** 第 37 节的 663 个输出 token 全部用于推理。[官方 Responses 参数](https://api-docs.deepseek.com/api/create-response/)确认 `reasoning.effort=none` 可关闭推理。这不是所有兼容网关的通用约定，按 [ADR-054](../decisions/054-responses-output-boundary-and-no-silent-downgrade.md) 只实现有证据的这一种映射：

- [注册器](../../app/adapters/providers/registry.py)区分连接保存地址和环境缺省地址。只有兼容连接明确保存 `https://api.deepseek.com` 或其 `/v1`（可有尾斜线），配置 `none`，去掉一层 Cloud 命名空间后精确为 `deepseek-flash`，才在 Responses 发 `reasoning: {effort: none}`。未设置、其他值、同名代理、环境补地址、旧名和其他型号保持原样。Chat 仍走自己的规则，不能给 Responses 自动加 `reasoning_effort`。
- 唯一匹配规则在[适配器](../../app/adapters/providers/openai.py) `responses_nonthinking_model`。`_apply_responses_request_options` 在公共参数合并后才补默认；请求已有 `thinking` 选择或 `extra` 里的推理字段就不补。所有走该连接和型号的 Responses 调用共用，不识别标题/摘要，不改输出上限、重试、备用、计价或结果契约。若只想影响一个任务，不要直接改共享连接。
- [ProviderRoute.identity_for](../../app/adapters/repositories/catalog_repository.py) 与组包共用匹配规则。旧代码即使配置 `none` 也没发，因此同配置升级时，仅该型号的 Responses 文本复合验证和独立视觉验证加 `responses-effort-none:v1` 标记再计算[指纹](../../app/domain/model_capabilities/evidence.py)。不双读、不改写旧证明。**改连接值**仍遵守第 11 节的连接级文本失效规则，不能把代码升级的影响范围当成改配置的影响范围。
- 先核对目标环境绑定、受影响型号和有效证明；没有可用路线就暂缓。回退时将请求和指纹一起撤回，若另改过配置须还原，再按原规则核验，不保证旧证明仍有效。上游协议变化或移除该型号时重审此映射，不按名称猜别名。

离线对照：`pytest tests/domain/test_openai_provider.py tests/domain/test_provider_connection_registry.py -k flash_responses_default` 改前 2 失败（请求缺字段），只改组包仍有 1 失败（旧证明被复用），补上指纹后 17 通过。模拟 `incomplete` 仍只发一次，保留 663 输出用量并报 `provider.output_contract_invalid`。`check:changed`（含上述两文件 214 项、发布策略、Ruff、4 个应用文件 mypy）及完整变更文件 Ruff 通过；另跑能力契约、Connector、WordPress 操作和选路 319 项通过，1 条 Starlette 弃用告警。该批只做离线测试，后续实测见第 39 节。额度及下一步只看[总表](system-simplification.md#真实编辑证据与下一步)。

### 39. 关闭推理后同稿摘要返回（2026-12-15，隔离实测）

**结论：这篇稿子不必增加上限或加备用。** 同一篇 289 字符草稿、同一官方摘要 Ability（`length=short`）与 663 输出上限，第 37 节 539 输入、663 输出全是推理，没有摘要；这次 514 输入、65 输出、0 推理，WordPress 返回 106 字符。两次输入计数不同，未证明请求逐字节一致，单次结果不代表通用质量、稳定性或人工采用。标题未在新配置下重跑。

- Cloud `dc2584c0` 归档在 M4 开发 API 容器临时内存目录运行，原库事务只读并回滚。先核第一槽、名单、原证明和地址；只在隔离副本按第 36 节补估价（指纹未变），再设 `default_reasoning_effort=none`（指纹改变）。独立 SQLite 保留原证明作反例。零厂商发包预演跑完全部步骤；实测逐次核对输入与预演摘要、官方地址、实际 `deepseek-flash`、`reasoning.effort=none`、无工具和输出上限，派发前逐项占用额度。
- 经 Admin `capability-probe` 的 `text` 复合验证，实际 4 次，均上限 512，合计 2,074 ms，`verified`、`cache_hit=false`，核对新指纹的证明已写入隔离库。再以 Admin 接口保存仅主选、无备用、无重试、45 秒，复查五个用途只剩主选。临时 WP 7.1.4 / AI 1.5.0 / Addon `6406492` 通过内部 REST、签名进程桥和 Cloud TestClient 执行摘要。不是浏览器或共享 Admin 保存验收。

| 顺序 | 厂商 HTTP 往返 | 输入 / 输出 token | 结果 |
|---|---:|---:|---|
| 普通文本 | 371 ms | 12 / 2 | 命中预期词 |
| 结构化输出 | 409 ms | 69 / 5 | JSON 内容匹配 |
| 圆形图片 | 430 ms | 205 / 1 | 识别正确 |
| 方形图片 | 462 ms | 205 / 1 | 识别正确 |
| 官方正文摘要 | 795 ms | 514 / 65 | Cloud 成功，WordPress 收到建议 |

五次均 HTTP 200、`completed`，无 `incomplete_details.reason`，返回型号匹配、缓存命中和推理均 0。摘要 Cloud 请求 955 ms，其中 Provider 记录 853 ms；仅 1 条调用记录，输入输出与厂商一致，峰值估算记录 USD 0.000232，非账单。草稿内容、标题和状态未变，未开监测或上报反馈。总额和剩余授权见[总表](system-simplification.md#真实编辑证据与下一步)。

临时 M4 目录残留 0，本机临时站点清理。共享开发库只读复核仍为双槽且允许备用、Flash / Responses、未设推理默认值、目录基础价未填，同名调用记录仍为 6 条。**隔离证明已随副本清理，不可复制到共享环境。** 不据此同步整支、自动改连接或再跑探测。

### 40. 单主切换与回退（2026-12-15）

**以下是离线演练，不是共享环境实测。** 只改原有绑定和连接，不新建备用、路由或开关。单主、补价、关闭推理是三个独立决定。不同意失去备用就停在当前双槽。实际环境复核和集成范围见[总表](system-simplification.md#集成收尾2026-12-15)。

| 改动 | 五个共享用途各自可用的候选数 | 原因 |
|---|---:|---|
| 原版本、原配置 | 2 | 两槽各有旧规则证明 |
| 仅换候选版本，仍存双槽 | 1 | 备用证明失配，保存同一双槽被拒。不能当成已主动退役备用 |
| 旧版先明确单主 → 新版保持单主 → 仅补价并同步目录 | 1 → 1 → 1 | 原主选可沿用，价格覆盖不参与新版文本指纹 |
| 新版另设 `default_reasoning_effort=none` → 仅同步目录 → 复合验证成功 | 0 → 0 → 1 | 请求改变，旧证明不适用。验证失败仍为 0 |
| 已补价的单主（无论是否再设 `none`），**只退代码** | **0** | 旧版指纹还包含整个覆盖表 |
| 新版还原原连接及目录 → 退代码 → 还原双槽 | 1 → 1 → 2 | 必须原证明仍有效、实例和协议未变；在新版提前恢复双槽被拒 |

**获准后的顺序，每一步先核再继续：**

1. **封存基线。** 确认目标是共享开发环境，约定无并发写入的窗口，核对代码版本、工作区、活动任务、目录刷新与其他会话。安全备份可恢复版本、连接完整非敏感配置和元数据（区分缺键与空表）、模型与实例、原两槽顺序、备注与策略、各用途状态和原证明时效。凭据原地保留，不导出、不回填脱敏值；检查备份可读且版本与当前一致。权威配置无法还原、旧证明过期或配置漂移就停。
2. **先明确单主。** 仅在接受主选失败直接报错、同意停用备用后，在原版本通过 `PATCH /internal/admin/v1/runtime-profiles` 只提交 `wp-ai.short-text`。按第 36 节保留第一槽、取消备用、重试设 0，保留 45 秒及备注。五个用途逐一核已存槽位和实际可用候选；不把其他用途的超时和重试改成同一份。此时还没改连接；若需撤回，按备份恢复原双槽及策略即可。
3. **再换候选版本。** 按总表的开发门禁执行，复核原主槽仍是同一实例、`deepseek-flash`、`responses`、名单允许、目录及健康可用、当前证明匹配。此步不改价、不改推理，不能以新代码自动过滤掉备用替代第 2 步。
4. **补价。** 仅在新规则及已确认账户费率下，按第 36 节合并运行价，`PATCH /internal/admin/v1/provider-connections/{id}` 需完整配置，原密钥未变就省略 `credential`。不要把脱敏投影、单个字段或空字符串当还原包。保存后价格尚未进入目录；经授权调用同一连接的 `POST …/{id}/test` 同步目录，核三项运行价、协议、候选和指纹。它会访问上游目录并更新本地目录，不是只读操作，也不是模型能力验证。不得重算历史账或为凑样本发包。
5. **另选窗口关闭推理。** 必须另获允许五个用途短时不可用的窗口及验证费用授权，否则保留未设置。维持已核价格，仅改原连接 `config.default_reasoning_effort`，复核目录。向 `POST /internal/admin/v1/runtime-profiles/capability-probe` 提交主实例、`capability=text`，按第 39 节最多四个独立请求逐次计数；不能落实限额就不执行。按新指纹确认 `verified`、时效与五处候选。`vision.default` 单独核，不能把复合文本验证当作独立视觉证明。真实编辑调用另计、另授权。

**停线和恢复。** 槽位或协议意外改变、无可用路线超出窗口、价格不符、出现非预期派发、验证失败或无法还原，立即停止，不盲目重试。只撤第 5 步时，在新版退回第 4 步完整配置并复核可用性。整批回退须在新版先恢复原连接（本次原本没有 `model_metadata_overrides` 和推理默认值，勿改成 `{}` 或 `null`），同步并核原目录、原主选证明和五处可用性，再恢复原版本，最后按原顺序、策略恢复双槽。恢复不等于复制旧证明或覆盖全库；若旧证明不再匹配，保留最后可用的已核状态，停止并重新决策。无配置变更时跳过无关恢复步骤。

**离线复现依据**（不代表共享环境、真实报价或人工验收）：

- **基线**：`533877d0` 与 `37c2c39e` 两版独立进程读同一临时 SQLite 库，另用副本检查直接换版。使用 [Connector 夹具](../../tests/api/test_wordpress_ai_connector_runtime.py)、合成连接和带覆盖表的旧备用证明。禁止出站，模拟上游 HTTP；旧版仅收到型号 ID 会选 Chat，模拟目录带 `feature=vision` 才复现 Responses。
- **路径**：走 Admin 保存、连接测试、能力验证和绑定接口，用 `RoutingService.resolve` 逐步核五处。断言短文本重试上限 1 → 0 → 1、超时保持 45 秒、其余四个用途策略不变。首次脚本复用请求 nonce 被拒，改用独立 trace 重验，未改鉴权。
- **反例**：单版本另验探测失败后还原、凭据未变。该组备用在新版也有效，不能用来判断旧备用可恢复。跨版本演练中，模拟 503 只发一次，无重试或备用；成功样本 500 未命中 + 500 命中 + 100 输出，按第 36 节示例记 USD 0.000273，恢复后历史记录未变。

### 41. M4 单主与静态估价（2026-12-15）

**只在共享开发环境执行第 40 节第 1–4 步。** `e460e4bc` 是候选，不是已合并版本。换其他分支前，先确认其文本验证指纹不含价格覆盖表。若仍是旧规则，即使是当时的 `master`，也必须先按[第 40 节](#40-单主切换与回退2026-12-15)在新版撤销价格覆盖并同步、验证，再换版。切换前再次核实现场及证明有效期，禁止用整库恢复覆盖后来的业务数据。

| 上海时间 | 操作 | 读回结果 |
|---|---|---|
| 21:56:42 | 原版 `8f49b4b8`，经 Admin PATCH 只改 `wp-ai.short-text` | 保留第一槽、45 秒和备注；撤第二槽、禁备用、重试上限 1 → 0。五处有效候选各 2 → 1，未删备用连接或目录。 |
| 21:57 | `m4:preview:deploy` → `e460e4bc` | 主实例仍为 `deepseek-flash` / `responses`，验证指纹及时间相同。四个消费用途策略未变，不能把单候选说成所有用途都不重试。 |
| 21:58:50 | 经 Admin PATCH 原连接，仅新增 `config.model_metadata_overrides["deepseek-flash"]`，不传凭据、不改协议和推理 | 价格尚未写入目录。原来选择的是带命名空间的目录 ID；覆盖键用上游 ID。 |
| 21:58:52 | 同一连接 `POST …/test` 同步目录 | `ready`，目录 2 个型号，仍只选 1 个；两实例及协议未变。五处各有同一候选且均读到三项价格。三笔管理操作均有成功审计。 |

**只估算，不对账。** 账户币种为人民币。按[厂商人民币公开价](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)，每百万 token 的高峰输入未命中 / 命中 / 输出为 2 / 0.04 / 8 元。Cloud [预算按美元](../provider-account-spend-budget-implementation-v1.md)，静态估算采用[厂商美元公开高峰价](https://api-docs.deepseek.com/quick_start/pricing/) `0.30 / 0.006 / 1.20`，`revision=2026-12-15-usd-peak-estimate`。非高峰公开价减半，本配置不分时，不是汇率折算、个别账户折扣或实际扣费。变价只维护原有覆盖项并重新同步，不能把人民币数字直接填入美元字段。

- 验证：M4 只读查币种及目录；以真实连接适配器和已有实例预演目录合并，再保存。按运行候选分别代入 500 未命中、500 命中、100 输出，五次 `estimate_token_cost` 均为 `cache_rates` / USD 0.000273。只计算，不发推理请求。切换前后运行、调用、验证记录数分别保持 7,600、11,324、21，主实例历史调用 ID 与费用对照未变。`vision.default` 的绑定未动，该实例仍无独立视觉证明。
- 恢复资料：发起机器 `~/.local/state/npcink-cloud/m4-flash-20261215-xQSx0IRR/`，目录 0700，`snapshot.json` 和 `checksum` 为 0600，未入库。先在该目录运行 `shasum -a 256 -c checksum`；按连接、原绑定顺序和策略恢复，目录及证明仅供对照。凭据留在原连接，不恢复失效证明。原版本重建已 dry-run，原双槽通过旧版请求校验，未在共享库实退。初次整库临时导出范围过宽且本机缺 `pg_restore`，已删除，不作恢复依据。后续仅备份变更所需非敏感字段。
- **未启动第 5 步**：默认推理仍未设置。前次同稿摘要只在隔离环境验证，不保证共享环境能返回摘要。真实请求、关闭推理、重新验证、人工采用均未由本次操作覆盖。

### 42. 人民币单币种与推理取舍（2026-12-15）

**计价方向：开发期直接收敛到人民币单轨，不建多币种系统。** 用户确认无真实用户需要迁移，当前实施顺序只看[总表 P0–P7](system-simplification.md#当前计划p0p7)。不等下一订阅期或假想存量客户端，不留长期双轨；先核实际依赖、同步受控调用方，并遵守现有跨仓发布规范。报价不明的付费调用不得派发。套餐、积分、权益及现有保护保持，不授权重建任何真实或共享数据。

**保留原取证，不当作迁移步骤。** 第 41 节的模拟用量原生估算为 ¥0.001820，塞进旧 USD 路径再走回退汇率 7.2 会变成 ¥0.013104；不是账单或当前环境汇率。不要仅改符号、设汇率为 1 或覆盖旧值。[第 43 节](#43-cny-01写入读回与回退核对2026-12-15仅本机)和第 48 节保留写入、读回、快照和回退证据。

**推理按交付要求选，不按字数或模型名猜。** 撤回“一律关闭共享连接推理”的建议。原文直接提取、压缩、短标题优先试非思考；需要消歧、综合多来源、诊断或权衡时保留默认思考。未明确时不改。不能把一次空摘要当作全局质量比较。

- 当前[标准文本入口](../../app/domain/wordpress_ai_connector/runtime.py)统一是 `text_generation`，不能识别标题和摘要；Addon `includes/class-cloud-runtime-request-guards.php` 的请求字段也不含推理选择。连接级 `none` 影响同型号所有匹配的 Responses 调用。若试验证明有必要，只让已知意图的调用方显式表达“快速”，未传则保留默认；先核跨仓契约及两种请求的验证边界。不要让 Cloud 解析提示词、另建模型连接、加自动重跑或恢复多档路由。
- [官方模式](https://api-docs.deepseek.com/zh-cn/guides/thinking_mode/)支持 `none`、`low`、`high`、`max`，不代表第 38 节的连接默认项支持全部映射。先比较默认和 `none`，只在两者都不合用时再试 `low`。同稿同提示、输出限制和模型，盲看事实、关键信息与可直接采用性；空白或截断算失败。质量相当再比耗时和成本。使用隔离环境，先获新额度，不复用已关闭实验。

#### 同稿样本初评与验收

- **AI 初评（第 37–39 节的既有样本）：** 标题准确概括旧文图片迁移，抓住保留链接和逐项检查。`none` 摘要保留了复制、保留原件和旧地址、检查与回退，简短概览可送审；但作为操作规程，漏了最后一道门槛：新旧链接都验证可用后，才由编辑决定是否更新已发布文章。
- **人工验收：** 用现有稿件对照原文，核对标题和摘要的事实、关键限制及可直接采用性。概览应准确、不误导；操作规程还必须写明双链验证、编辑决定及出错回退。空白或截断不通过。本次只是 AI 初评，未有人工验收或 WordPress 写回；两次摘要同稿但未证实请求完全一致，标题也未用 `none` 重跑，不能归因于推理模式或据此改设置。

### 43. CNY-01：写入、读回与回退核对（2026-12-15，仅本机）

**基线 `85f05614`，本批不启用人民币写入。** 这是读代码和合成数据的证据，不是报价确认、供应商扣款、现网配置盘点或跨仓验收。第 41 节的 M4 美元估价配置、切换与回退边界不变；本批未访问 M4。人民币目标沿用第 42 节，推理另案。

#### 哪一层知道单位

| 层 | 当前写入方 → 读取方 | 币种、快照与限制 |
|---|---|---|
| 目录及配置 | [`openai.py`](../../app/adapters/providers/openai.py) 接收上游 `price_*`/`pricing` 和连接覆盖；[`catalog_repository.py`](../../app/adapters/repositories/catalog_repository.py) 落 `CatalogModel`；[`pricing.py`](../../app/domain/catalog/pricing.py) 读 `raw_json.runtime_pricing` 的缓存价 | 输入/输出为裸数，缓存价为 JSON 裸数。目录 revision 与覆盖可选 `source`/`revision` 都不是单位；覆盖白名单丢弃 `currency`。目录同步可覆盖当前价格，未配置目录可无价。[`model_references.py`](../../app/domain/model_references.py) 的 USD 参考价有 `price_unit`，是独立展示来源，不是预算降级来源。 |
| 估算器与旁路 | [`estimate_token_cost`](../../app/adapters/providers/compatibility.py) 固定按百万 token；OpenAI/Anthropic 使用运行价，SiliconFlow 走兼容适配器；OpenAI 的冻结 DeepSeek 表在任一标准价缺失/无效时整组替换；已退役的 `litellm_gateway.py` 另收 per-token / per-second 字段 | `ProviderExecutionRequest`、`TokenCostEstimate`、结果与异常没有币种。`mode` 区分完整、部分、无价、厂商返回等，不说明币种。OpenAI 图片可优先取 `cost_in_usd`、`cost_usd`、裸 `cost` 或 USD ticks；不是文本目录价。MiniMax 音频按百万字符，TEI 本机目录有显式零价。不能把这些输入一起改名成 CNY/百万 token。 |
| 外部工具与其他调用方 | [`web_search`](../../app/domain/web_search/service.py) 按查询、Jina 按页；[`image_sources`](../../app/domain/image_sources/service.py) 按查询读配置；`RuntimeService` 的来源调用也写同一调用证据。预算入口另有视觉证据、Site Knowledge 向量/嵌入、Advisor、模型试跑、连接/能力探测 | `Settings` 的来源单价和 `usage.cost` 无单位；部分默认零（不能凭默认值证明供应商免费）。Web Search 不用 token 单价估预占，成功后可直接以 `usage.cost` 结算，零亦可释放占用。能力探测、模型试跑等可结预算而不经过正常商业计量，不能用用户事件总计倒推 Provider 预算。先核启用状态、人民币报价与计量粒度；不借迁移恢复暂停功能。 |
| 请求、队列及重放 | [`routing/service.py`](../../app/domain/routing/service.py) 带四项价；[`RuntimeService`](../../app/domain/runtime/service.py) 序列化到 `RunRecord.policy_json.routing_candidates`；[`runtime_queue`](../../app/workers/runtime_queue.py) 消费，候选缺失时可重新查当前路由。专项服务还有从当前目录或配置读价的分支 | 有候选数值快照，无价格币种或报价版本；加密执行输入与请求契约版本不是价格快照。相同幂等请求先复用旧 run/回执，不应多派发；存量排队、修复重入、显式重试和迟到结算不能据此都视为“只读重放”。拒绝用当前目录或时间戳替旧快照猜单位。 |
| Provider 预算 | [`provider_budget.py`](../../app/domain/runtime/provider_budget.py) 读 `daily_usd`、`monthly_usd` 及 `conservative_unpriced_cost_usd`（默认 0.05）；先预占、后按 claim 原 scope 结算 | 服务设置未启用时无此保护。Counter/Claim 列名 `*_cost_usd` 固定单位，无额外币种或价格快照。scope = Provider/账户类/UTC 周期；同 run/provider/model/retry 的 dispatch 复用已存在的日、月 claim。改限额不清占用；占用合计含结算及未释放预占。未知实际值保留预占；状态 `reconciled` 和 `actual_cost_usd` 也可能只是保守估值。预估只要有正数就用，故部分价可低估；零估算目前用预占兜底。 |
| Provider 调用、商业计量 | [`provider_execution.py`](../../app/domain/runtime/provider_execution.py) → [`runtime_repository.py`](../../app/adapters/repositories/runtime_repository.py) 写 `provider_call_records.cost` → [`_runtime_mixin.py`](../../app/domain/commercial/mixins/_runtime_mixin.py) 生成商业事件 | 调用行含用量/错误、没有币种、报价或 FX 快照。`cost` 事件是 USD，`cost_cny` 是同一调用的 CNY 镜像，二者各有 `currency`、`provider_call_id`、按调用及 meter 去重，payload 固化 `cost_usd`、`cost_cny` 及 `accounting_fx`（率、版本、来源、时间）。旧写入器仍按每次写入读取设置，缺失/禁用回退 7.2；零金额不建金额事件。部分估算可写金额但预算仍视为未知。一次失败也可能已耗费；旧 CNY 缺失不能补算，不能把两个 meter 或两个阶段的同一调用相加。 |
| 商业及账户权益 | [`_billing_mixin.py`](../../app/domain/commercial/mixins/_billing_mixin.py) 单列 USD 和已固化 CNY、提示缺快照；[`_audit_mixin.py`](../../app/domain/commercial/mixins/_audit_mixin.py) 用 `cost_cny` 跟 `max_cost_cny_per_period` 对照 | 聚合按 meter key，不按 `currency` 自动分流；不能把本币量写入 `cost` 指望币种列纠正。CNY 额度、加量包 `cost_cny_increment`、销售价格与积分是不同口径。当前在线运行额度检查走 `ai_credits`，成本对照是商业证据，不能借机把成本告警变成账户拒绝；点数组件、套餐、有效期、grace 及权益均不改。 |
| 裸值读取、API 与界面 | [`StatsRepository`](../../app/adapters/repositories/stats_repository.py) → [`UsageService`](../../app/domain/usage/service.py) 的 `cost_total`/`per_million_tokens_usd`；[Provider 证据](../../app/domain/provider_resources.py) 和 [Economics](../../app/api/routes/economics_admin.py) 的 `provider_call_cost_usd` 另直接汇总调用行；图片来源及 Advisor 也有裸成本聚合 | 不能复用这些 USD/无单位字段装新值。Provider 诊断的裸 `cost >= 1.0` 告警须单独定 RMB 阈值或下线，不靠换符号。公开 [/v1/catalog](../../app/api/routes/catalog.py) 的两套列表/详情别名、Admin 目录及模型试跑 `amount_usd`、预算及 FX PATCH/投影、站点费用的 USD×FX 说明、账户/订阅/计划用量和 Portal 类型都须按各自旧契约隔离；[模型测试参考价](../../app/domain/provider_connections/model_test_cost.py) 可继续只读显式 USD，不进新账。 |
| CLI 与外仓 | [Cloud CLI](../../cli/npcink_cli/commands) 的 Overview/Diagnostics 读原 API，JSON/raw 透传，不自行换算；`scripts/runtime_hot_path_explain.py` 有裸 `SUM(cost)`。只读核对六个外仓当前 checkout 的源码/契约名 | Addon `5fdbf93` 的 `class-cloud-entitlement-summary.php` 与测试仍收 `usage_limits.max_cost_usd`（此 Cloud 基线未找到同名生产字段）；不得塞人民币，后续核实客户端支持后再清理。Eval Lab `80fa0de` 命中的是预算函数的历史证据；Toolbox `79a65914`、Abilities Toolkit `b1cb449`、Client Adapter `366e3fb`、Governance `37705d5` 未找到上述字段/路径的直接消费者。不是其他部署版本或无命名契约的排除证明；新旧读取的兼容期以兼容矩阵和实际客户端验证为准。 |

#### 局部反例与验证

下列探针只使用临时 SQLite、合成候选和本地估算函数；两笔调用由 `RuntimeRepository` 写入，再用真实商业计量写入器和实际预算服务读回。没有请求上游。额外的错币值仅用于反证，不作为测试期望提交。

| 复验 | 结果与不能采取的捷径 |
|---|---|
| 500 未命中 + 500 命中 + 100 输出；分别用第 41 节 USD 与 CNY 数字 | USD `0.000273` 固化 `cost_cny=0.001966`（默认 7.2）；原生 `0.001820` 混入旧 `cost` 被标 USD，再生成 `cost_cny=0.013104`。两个裸 `cost` 合计 `0.002093` 没有可用单位。再改汇率为 9、重写同一调用，事件仍是第一次的值，没有重复。说明全局汇率设 1 也不能识别旧快照或安全回退。 |
| 已持久候选使用 `0.30 / 0.006 / 1.20`，新覆盖用 `2 / 0.04 / 8` | 反序列化依旧取旧价且无币种。覆盖项加 `currency=CNY` 会被归一化丢弃。合成 `deepseek-v4-flash` 缺输出价会整组回退旧常数，算出 `0.000099`；无价 `deepseek-flash` 不命中这张冻结表，`unpriced` 不是免费。LiteLLM 输入 `0.000002`/token 被目录原样收下，百万 token 的估算仍为 `0.000002` 而非 `2.0`，尚未涉及换币；per-second 不能按 token 换算。 |
| UTC 12 月 31 日临界点，USD 日/月上限各 `0.0005` | 旧价抢到两份 `0.000120` 预占；同 dispatch 换成 CNY 数字仍复用旧预占，新 retry 拿 CNY `0.000802` 与旧 USD 上限比而被拒。跨到 1 月 1 日再结旧 claim，代码准确更新原日/月且重复结算无效，但会吃下传进来的错币金额。不能原地换限额、改占用单位、改键后重抢同一调用，或忽略结算中的旧任务。 |
| 保留的正常契约 | 已有模拟测试覆盖零价/旧价/缺价、图片上游 USD、部分价及未知结算、失败后留账、幂等重放、历史缺 CNY 不重算、参考价新鲜度和预算设置。预算周期测试本批补证：旧 claim 迟到只更新原来两条日/月计数，重复结算不重写、新窗口不受影响。 |

定向验证（`NPCINK_CLOUD_ENVIRONMENT=test`，默认数据库与 pytest `--basetemp` 均指向临时目录）：

```sh
.venv/bin/python -m pytest -q \
  tests/domain/test_provider_budget.py tests/domain/test_runtime_provider_transactions.py \
  tests/domain/test_openai_provider.py::test_openai_adapter_estimates_deepseek_cache_aware_pricing \
  tests/domain/test_openai_provider.py::test_openai_adapter_records_direct_image_cost_in_usd \
  tests/domain/test_commercial_runtime_defaults.py::test_accounting_cost_aggregation_does_not_reprice_missing_cny_snapshots \
  tests/api/test_runtime_execute.py::test_failed_run_records_metered_provider_cost_and_purge_keeps_ledger \
  tests/api/test_admin_model_tests.py::test_model_test_cost_is_truthful \
  tests/api/test_admin_model_tests.py::test_test_cost_reference_freshness_and_exact_identity \
  tests/api/test_service_settings_routes.py::test_admin_provider_account_spend_budget_save_and_runtime_projection
```

定向用例 **92 通过**（1 条既有 Starlette TestClient 弃用警告）；`pnpm run check:changed -- --base 85f05614` 指定本批三文件，发布策略、Ruff correctness/import 与预算文件 **20 通过**。

#### 建议顺序与停止条件（待复核，不是实施指令）

1. **CNY-02 先在隔离环境建立可读、明确单位的单写契约，不启用旧环境。** 建议只建固定 CNY 路径和识别新/旧的代际边界，不建通用货币/汇率表。配置和候选只接显式可信人民币报价及正确的计量粒度；缺价/部分价与显式免费分别保留证据。不把旧 `price_*` / `cost*usd` 改名复用；新调用有明确原生人民币和未知标记（区分旧行与新未定价行），一笔调用只写既有 `cost_cny` meter，不走 FX、不写新的 USD 镜像。读方把旧固化 `cost_cny` 与新事件各按调用聚合一次；旧 USD 分开读、旧缺值保留。先隔离测试旧+新混合、成功/失败/重试、来源费用、快照、未知与零、跨周期、读旧数据、旧写入器拒绝及 CNY 读方兼容，不在本批分配迁移版本。
2. **切写入前准备日/月预算并清出旧写入者。** 首选经批准的 UTC 新月边界（同为新日），暂停接纳及能写费用/预占的定时任务和探测；排清 API 内联、队列/修复、在跑任务及未知未结的处置；核对旧 claim、配置/余额、目录和 worker 版本，保留受限备份和回执。启用已批准的人民币日/月上限、无价预占及诊断阈值，同一窗口重启同版本所有写者。现有一个调用的两期预占、原子失败、锁、预占保守值、去重、按原 scope 结算都保留。若不得不在月中切，须单独批准一个有来源的期初占用/可用额度方案，不修改旧账，不允许因新建 CNY counter 直接重置本月额度；本批不假定当前占用为零。
3. **退活跃美元输入，而非删除历史。** 先让 API/PC 前端/CLI 和受支持客户端可明确读历史 USD 与新 CNY，费用未知可见；禁美元新配置、旧定价回退与活跃 FX 写入，保留账目、快照和历史只读入口。首笔 CNY 写入前可用原快照撤销本批配置与候选；之后若异常先停新派发/写入，只准用懂新旧读写边界的版本修复或进入只读，不直接回旧二进制、整库恢复、把 CNY 重放成美元。必须有部署/写权限隔离来阻止旧写入器，不能指望不认识新标记的旧进程主动停。M4 `e460e4bc` 另按第 40–41 节的验证指纹次序，不覆盖其已补价候选。

**需操作者决定**：各启用的付费连接及外部工具的人民币报价口径，USD-only/不明价来源保持服务但使用经过批准的保守人民币预占，还是阻止相关派发；日/月人民币上限、无价预占、诊断阈值及小数精度；等待 UTC 新月还是批准月中额度承接、如何处置确实不能排清的旧任务；依兼容矩阵保留哪些旧 API/客户端历史读入口以及何时退役。没有生产配置/账单、实际客户端版本、PG 并发和滚动回退实测，不据本批授权切换。

### 44. CNY-02：文本原生报价与快照（2026-12-15，仅隔离候选）

**只接报价读回与计算，不启用市场配置、真实派发或人民币入账。** 这是第 43 节建议第 1 步的报价切片，不是整个切换。基线 `7a1eafb2`。无需迁移、汇率表、双写、开关或新路由；不动第 41 节 M4 候选。

- **固定承载格式。** 为现有连接型号覆盖预留 `text_price_cny`：`unit=per_million_tokens_cny`、非空 `source`/`revision`、四个可缺省的数值 `price_input` / `price_output` / `price_cache_read` / `price_cache_write`。当前[连接保存和预览](../../app/domain/provider_connections/service.py)拒绝该字段，也拒绝把带单位的数重新塞入旧平层报价；未声明单位的既有覆盖不改。当前没有把新覆盖写入数据库的入口。原始供应商响应或展示参考价不能仅靠自己声称币种成为可信报价；此批只用本机测试已准备的目录快照模拟今后由操作者核实的输入。
- **已接通的读算路径。** `CatalogService.store_provider_snapshot`（本机测试种入 `CatalogModel.raw_json`）→ 文本候选 → `routing_candidates` 序列化与回读 → [`estimate_cny_text_cost`](../../app/domain/catalog/pricing.py) 复用 `estimate_token_cost`。不把 CNY 填入候选或 Provider 请求的旧 USD `price_*`。500 未命中、500 命中、100 输出，报价 `2 / 0.04 / 8` 得 **合成金额 ¥0.001820**；缺价、部分价和缺用量均不返回可记账金额，确有完整零价仍返回 0。仅缺缓存价时维持普通输入价的保守估算并保留 `conservative_input_rate` 标记；不能称为供应商账单。显式无效单位、非法数字、缺溯源不降级成旧价。LiteLLM `/model/info` 的 per-token/per-second、OpenAI 裸价或伪装成 CNY 的上游字段均未被提升为该报价，未修复或启用 LiteLLM 的旧供应路径。
- **写入边界。** 新报价已出现的文本请求在商业接纳、持久 run／运行积分之前停在 503，不回退旧槽；队列侧仅以隔离库注入的真实序列化数据验证，遇到原生标记（包含损坏且缺候选 ID 的快照）在执行准备、知识 grounding 和 Provider 侧预占／写入前停；不能用当前目录修补成旧计价。旧队列仍按已存数值和缺省的旧契约执行；相同幂等请求继续读旧回执。测试读回旧事件 USD `0.000273` 与已固化 CNY `0.001966` 不变；新增原生标记没有新增 Provider 调用、预占或金额事件，也没有进入旧 FX 计量函数。当前 `ProviderExecutionRequest`、预算、调用记录、`cost_cny` 写入及其他读方都未接 CNY。

**本地门禁。** `pnpm run check:changed -- --base 7a1eafb2` 指定本批七文件，发布策略、Ruff correctness/import、5 个应用文件 mypy、原生报价 `pytest` 20 项通过。隔离 SQLite + 模拟上游的相邻回归 373 项通过：原生报价、候选选择、运行事务、连接注册、预算、DeepSeek 缓存价、图片 USD、商业历史快照及失败留账、WordPress Connector（含 1 条既有 Starlette TestClient 弃用警告）。文档链接检查通过。开发共享环境未运行，即使门禁计划提示 M4 同步，本批也不执行。

#### CNY-02a：按用途与能力保留报价（2026-12-15，仅本机）

- **基线复现（`ae6fc9ff`）：** SQLite 的单槽 `deepseek-flash / responses` 标为 `feature=vision`，人工种入合成报价及现有复合文本证明。`wp-ai.short-text`、`wp-ai.editorial`、`wp-ai.classification`、`text.ai`、`vision.ai` 都能选中它，但五个快照都无 `text_price_cny`。一个新短文本请求在本机模拟适配器走通旧路径，产生两条 USD 预占、一条调用及原有 `cost`／`cost_cny` 事件。普通文本对 `feature=text_generation` 旧目录别名也漏标；改前定向测试 3 失败、2 通过。不是 M4 或供应商调用事实。
- **最小修正：** [Router](../../app/domain/routing/service.py) 仅在「普通 `text` 用途或五个共享候选用途」且模型通过现有 `model_supports_execution_kind(feature, "text")` 时复制报价。`vision.ai` 是共享用途，保留标记是为了让现有拦截生效，不代表可以把文本报价用于独立视觉结算。独立 `vision.default` 仍需自己的视觉证明，补证让它可路由也不继承报价；图片和向量同样不携带文本报价。没改绑定、候选顺序、证明或发起派发的规则。
- **改后证据：** 五用途均保留同一合成报价、在商业接纳前返回 503；隔离库无新增 run、运行积分、预占、调用或计量。普通文本 `text`、`vision` 及 `text_generation` 型号沿用同一快照边界，`¥0.001820` 不变；旧队列仍用旧价，旧金额和幂等回执不变。保存拦截与预算／入账阻断保留，不进入 CNY-03。
- **窄门禁：** `pnpm run check:changed -- --base ae6fc9ff` 指定本批四文件通过，包含发布策略、Ruff、Router mypy、报价用例 23 项。报价、路由、运行事务、预算与五个共享链／Connector 定向用例合计 105 项通过，1 条既有 Starlette TestClient 弃用警告；未运行 M4。

**下一批阻碍：** 让已验证的人民币金额和未知状态安全通过 Provider 预占／结算及单写 `cost_cny`，并证明已有 `cost`／FX 写入器无法重入；不要先开放目录保存或移除拦截。预算上限、无价保护、旧任务与跨周期处置、历史／客户端读兼容，仍按第 43 节逐批核定。M4、PostgreSQL 并发、部署互斥、真实额度与账单均未验证。

### 45. CNY-03：调用成本与商业计量单写（2026-12-16，仅隔离回执）

- **接通边界：** [调用证据命令](../../app/domain/runtime/provider_execution.py)只接显式的 `CnyTextCostEstimate`，复用第 44 节的估算器；现有 `from_result` / `from_error` 仍按旧 USD 路径生成。人民币命令不接受非零旧 `cost` 或 USD 预占 ID，且在插入调用前拒绝混用。`ProviderCallRecord.cost` 仍只承载旧 USD；其非空列在人民币调用上为 `0.0`（**没有 USD 金额**，不是免费证明）。旧裸 `SUM(cost)` 只能读作旧 USD 总额，不能作跨代调用总成本或 CNY 预算输入。
- **复用现有持久证据：** [商业计量](../../app/domain/commercial/mixins/_runtime_mixin.py)在 `provider_calls` 事件载荷中以服务端保留键 `native_text_cost.estimate_mode` 区分原生人民币和旧代，不接受通用用量上下文冒充，并不把人民币模式放进旧 USD 读方使用的 `cost_estimate_mode`。已知金额只写 `cost_cny`（`currency=CNY`），明确免费写一条零，缺价／部分价／缺用量只保留状态，不写金额。原生路径不取 `commercial_accounting_fx`、不生成 USD `cost`；同一事务仍保留调用次数、token／缓存用量、原积分规则及账户权益。报价来源和单位仍归第 44 节的已存候选快照；本计量接缝只收估算结果，不读当前目录或重估。
- **同调用只记一次：** 复用 `provider_call:{id}:provider_calls` 和各 meter 的唯一去重键。仓库返回是否首写；已有调用计量回执即不再走金额或积分写入。重放不会用新报价补写原先未知的金额，也不向旧 USD 历史补汇率；旧已固化 `cost_cny` 保持原值。不同调用 ID 的重试分别按实测用量入账，即使某次尝试最终失败。此处复用调用、用量和积分在调用方同一事务提交的契约，**不是**按任务 ID 对多次派发去重，也不是历史缺记录修复工具。
- **已验证：** [隔离 SQLite 回归](../../tests/domain/test_native_call_metering.py)以 `2 / 0.04 / 8` 元／百万 token 的报价测得 `500` 非缓存输入、`500` 缓存命中、`100` 输出合计 `¥0.001820`。混合样本原 USD `0.000273`、固化人民币 `0.001966` 不变；商业聚合美元仍为 `0.000273`，人民币为 `0.003786`，旧调用统计的裸 `SUM(cost)` 仍为 `0.000273`（若错把 `0.001820` 塞旧列，则会报混合值 `0.002093`）。回归还覆盖 FX 查表和解析均不可达、未知和零重放、失败与重试、旧 USD 缺人民币快照、用量／积分／权益及事务回滚。
- **窄门禁：** `pnpm run check:changed -- --base e685e940` 指定本批九文件通过：发布策略、Ruff、4 个源文件的 mypy、计量／调用定向 36 项，以及共享仓库签名触发的反馈质量门禁（API 26 项、类型与只读边界检查）。合并计量、旧调用、报价、预算及观测相邻回归 172 项通过；两组含 API 的运行各 1 条既有 Starlette TestClient 弃用警告。
- **上线／回退边界：** 不需要计量新列或共享迁移号，复用既有 JSON、CNY meter 与去重键；保留连接保存、请求接纳和队列派发的拦截，未把估算接入实际成功／失败派发、预占或结算。当前无共享 CNY 写入，因而可按本地提交回退，不需改账；将来激活后不得回退到可无视原生标记的写入器，也不得改标历史或删除 CNY 事件。CNY-04 必须先证明日／月阈值及预占／结算都使用明确单位、未知不默认为零、跨周期和旧在途有确定处置，再核对 PostgreSQL 并发与混合读方；M4、外仓、生产和真实额度未验证。

### 46. CNY-04：预算单位与切换阻碍（2026-12-16，仅隔离取证，待迁移授权）

**结论：** 不能安全地在当前表结构接入原生人民币预占。本提交只有测试与迁移提案，不改预算执行器、配置或 schema，不分配迁移号。CNY-03 的人民币单写仍是隔离接缝；连接保存、请求接纳及队列派发的拦截保持不变。

#### 现有边界与复现

下表保留 CNY-04 取证基线；原子性与重放缺陷的修复及 PostgreSQL 复验见本节 CNY-04a。

| 证据 | 本机结果及影响 |
| --- | --- |
| 单位与写入者 | [预算服务](../../app/domain/runtime/provider_budget.py)、[初始迁移](../../migrations/versions/20260923_0084_provider_account_spend_budget.py)固定使用 `daily_usd`、`monthly_usd`、`conservative_unpriced_cost_usd` 和四个 `*_cost_usd` 金额列。两张表没有单位字段；唯一键和读取也不分单位。隔离库只配置 `daily_cny`／`monthly_cny` 的付费 Provider，旧服务报 `provider.budget_configuration_missing`；旧写入器既不能读新阈值，也不能替人民币 claim 结算。后台 API、投影、连接覆盖仍是旧口径；运行链之外还有模型测试和能力探测等预算调用者。 |
| 未知、零与失败 | 同一请求的 USD 估算，无价和明确零价均用 `$0.05` 兜底，仅输入有价却可预占 `$0.000006`。取得实际依据后，旧结算 `None` 保留预占，明确 `0` 释放；旧 `actual_cost_usd` 可能写入的是保守值，不是厂商收费。CNY-03 的 `cost=0` 只是无 USD 金额，不能参与该释放；旧执行器也会对部分上游错误类别先按未知处理，不能原样照搬到已有可信 token 用量的人民币失败尝试。 |
| 拒绝与事务 | 本机用 `$0.05` 预占挑战日上限 `$1`、月上限 `$0.04`，正确拒绝、无 claim 或占用；但调用方捕获异常后提交，仍留下两条空计数器（日 `1.0/0.0`、月 `0.04/0.0`）。回滚可清除，但真实失败处理还要保留运行回执，不能靠回滚整笔修复。未来新预占双周期拒绝必须对预算表无副作用。 |
| 并发与身份 | PostgreSQL 路径用 `ON CONFLICT DO NOTHING` 和 `FOR UPDATE`，但先查重复再加周期行锁，且无锁内复查；同键并发可能看到已增加占用而误拒，或走到唯一键冲突。结算按传入 ID 顺序锁 claim 和 counter；SQLite 复现首发返回 `day → month`、同一请求重放基于哈希 ID 排序返回 `month → day`，不同尝试若逆序锁同组计数器存在死锁风险（推断，非 PostgreSQL 实测）。旧键只有 run/Provider/model/retry，换实例但其余相同也返回同一组 ID。唯一计量回执不等于派发只发生一次。 |
| 原周期与隔离 | 预算归 UTC 日/自然月；结算使用 claim 保存的原 scope。隔离测试在 `2026-12-31 23:59 UTC` 保存旧 USD 预占，跨年后 CNY 命令若带该 claim 先行拒绝，无调用或计量；不带旧 claim 的隔离计量仅写 `¥0.001820`，不改旧预占。旧 USD 结算仍只更新原日/月两个 scope，人民币计量不被重算。这验证了隔离，不是 CNY 预算已经接通。 |

#### 建议先拍板的最小迁移与验收

1. **仍用原两张表与一套算法。** 在独立迁移窗口把两表共四个 `*_cost_usd` 列原值改名为中性的 `limit_cost`／`reserved_cost`／`actual_cost`（各表只保留已有的列），每表加不可空 `unit`（只接受历史 `USD`、新 `CNY`）。只按列明示的旧单位给现存行标 `USD`，不改数值、scope、ID 或状态，不给新插入设隐式 USD 默认；新 CNY 写入必须显式有单位并使用 CNY 专属 scope/dispatch 命名空间。通过 `claim_id` 结算时一并校验 claim 与 counter 都属于预期单位；不能仅靠键前缀或时间猜测。不建通用货币表或双写；USD 只保留历史读取以及切换前旧在途的原义，不把旧 USD `actual` 改说成确认花费。
2. **一次切换，不混跑旧写入器。** 先确认所有 runtime、worker、模型测试/探测及配置写入者的停写边界，排净或明确处置旧在途，保留其原预占与原周期；不重放未知是否已派发的旧尝试。独立批准并录入人民币日／月上限：不能用原数字、实时换汇或把旧占用滚入新 CNY。切点最好对齐 UTC 月界；若期中切，须明确批准首个部分周期的 CNY 额度和生效时间，不能默默重置一整月预算。旧配置/投影消费者须先隔离或切换，不返回改标的旧字段。
3. **先通过原子性与失败矩阵才开入口。** CNY 预占复用已有请求 token 上界和第 44 节估算器，明确零允许零，未取得可信估算建议先拒绝；如要允许无价调用，需另批明确的保守 CNY 上限，不继承 `$0.05`。用确定的顺序锁日/月 scope，锁内复查同一 dispatch，再原子写两期；拒绝时不留下 counter、claim 或限额/告警改动。按冻结报价及可信用量结算，失败有用量也替换预占；未派发有证据才释放，实际未知保留预占并让 `actual_cost` 为空。同一次尝试的日/月结算与 CNY-03 单写在同一结果事务，重放不能变更第一次结算；真正重试分配不同尝试身份。验证并发同键、不超限、锁序、事务回滚、跨日/月、旧新不能互结、失败有用量及无 FX。
4. **回退与证据。** CNY 未写入时，可以在停写状态撤回 DDL/代码，不损失旧键及旧原值；第一次 CNY 写入后不能直接降级至旧模型或删掉单位证据，应关入口、保护两代记录并向前修复。本机未找到现成独立可丢弃 PostgreSQL 配置（显式测试 URL 未设置），没有运行 PostgreSQL 并发、共享库、M4 及真实 Provider，不能从 SQLite 推定并发通过。

**窄门禁：** `pnpm run check:changed -- --base 1488a1c4` 指定本批四文件通过（预算／计量 34 项、Ruff、发布策略）；报价、失败、派发、事务与商业相邻回归合计 121 项通过。新增测试只固化可保留的旧账、事务与隔离契约，不把已复现的拒绝副作用或逆序当作预期行为。

#### CNY-04a：预算原子性、锁序与重放（2026-12-16，仅本机）

- **基线复现（`c4f2cd48`）：** 日或月超限时，外层仍可提交失败运行，但新 scope 会遗留空计数器，已有计数器的限额也会被改动；同一 attempt 的重放可能把日/月 ID 反序，结算则先锁 claim 再锁 counter。6 项定向反例在修复前失败。另复现日 `.06`、月 `10`、预占 `.05`、阈值 `.8` 时日/月均被标为已告警，尽管月占用仅 `0.5%`。
- **预占与重放：** [共用预算服务](../../app/domain/runtime/provider_budget.py)先按 dispatch 身份串行化，再查已有 claim（PostgreSQL 事务级 advisory lock；SQLite 独立写事务）。同一派发即使已占满上限或竞争跨 UTC 日/月，也先返回原回执，不重新预占；首次及重放都返回日→月。新预占用保存点包住双周期改动，拒绝只撤销本次预算写，外层失败回执仍可提交；成功释放保存点也不会替调用方提交。告警标记各期各算，回执仍表示任一周期触线。
- **结算与锁序：** 先锁 counter，再锁 claim，类别内按日→月及稳定 scope 顺序；反序传入 ID 不改变锁序。锁内刷新 ORM 缓存，按 claim 的原 scope 调整金额，同一 ID 已结算就不再处理。USD 计价、旧金额、未知费用留存、预占键、越界规则及 UTC 周期均未改；重放去重的是预占/结算，不是远程派发。
- **隔离 PostgreSQL 18.4 复验：** [窄并发用例](../../tests/domain/test_provider_budget_postgres.py)覆盖三并发同键（含 UTC 年月切换）返回同一组双期 ID、三笔各 `.05` 对 `.12` 恰两过一拒、双期拒绝无预算残留，以及反序/重复结算与另一次预占竞争时不重复扣减。SQLite 同时覆盖保存点与外层回执、待提交预占的回滚、ORM 陈旧数据、每期告警与跨期重放。此证据只来自私有 socket 的可丢弃库，不是 M4、混版本或生产并发结论。
- **复验入口：** 参考 [本机隔离 PostgreSQL 启停示例](../../scripts/media-derivative-batch-pilot-proof.sh)，用已有 `PG_BIN` 在 `/tmp` 的独占 `0700` 目录启动新实例，初始化用户 `budget_fixture`，`listen_addresses=''`、`--auth-host=reject`，以该目录为 `5432` 的 Unix socket 路径。仅将这个路径传给 `NPCINK_TEST_PROVIDER_BUDGET_PG_SOCKET`；用例自行创建和清理每项独立 schema，运行结束须停止并清理该实例，不碰全局服务、共享库或编译产物。

```bash
NPCINK_TEST_PROVIDER_BUDGET_PG_SOCKET="$WORK" \
  .venv/bin/python -m pytest -q tests/domain/test_provider_budget_postgres.py
```

本批不改 schema、迁移号、金额单位、连接保存或真实运行拦截；04b 的持久单位及旧写入者切换方案仍须按本节前述边界另行复核。

**窄门禁：** `pnpm run check:changed -- --base c4f2cd48` 指定本批五文件通过（Ruff、mypy、发行策略、SQLite/PG 定向 39 项，其中 PostgreSQL 5 项）；隔离计量、报价、失败与派发事务相邻回归合计 173 项通过，临时 PostgreSQL 库已停止并清理。

#### CNY-04b：预算账显式单位（2026-12-16，仅本机源码与隔离迁移）

- **本地迁移头：** [`20261216_0095`](../../migrations/versions/20261216_0095_provider_budget_units.py)接 `20261214_0094`。原 counter/claim 两表仍各有两个金额列：counter 为 `limit_cost`／`reserved_cost`，claim 为 `reserved_cost`／`actual_cost`。重命名保留原金额；两表分别新增 `unit NOT NULL CHECK (unit IN ('USD','CNY'))`，已有记录按原列的明示单位登记为 `USD`。没有单位默认值、平行金额列或双写；历史主键、唯一键、索引、时间、状态及 `NULL actual` 保留。
- **现有执行只认 USD：** [共用预算服务](../../app/domain/runtime/provider_budget.py)继续按现有 USD 配置估算并显式写 `USD`。旧投影只取 USD counter；重放、当前 scope 冲突或结算遇非 USD 记录即拒绝，结算在改变任一期前验证全部相关记录。API、Admin、CLI 的对外字段、额度及配置未改。04a 的日/月锁序、保存点及原 claim 去重继续共用；没有新增 CNY 入口、算法或兼容双写。
- **不可混版本：** 旧 SQL 使用原列名，且没有必填 `unit`，升版后不能静默写入。降级必须连接待检查数据库，在改动任一表前锁定并检查两表；任一表含非 USD 记录则拒绝，保留该记录、另一张表及迁移版本。只有全 USD 数据才可恢复旧列名和旧版本；有 CNY 证据后应关闭入口并向前修复，不降级丢单位。将来共享部署仍须独立批准并排空旧写入器／旧在途，不能靠混版本兼容。
- **可复验边界：** [迁移合同](../../tests/contract/test_provider_budget_units_migration.py)固定验证 `0094 → 0095 → 0094 → 0095`，另分别在 counter 或 claim 存一条 CNY 时验证降级拒绝、数据与索引原样保留。PostgreSQL 18.4 先从空库升至 `0094`；SQLite 以原 `0084` 定义建立两张预算表后标记 `0094`，只验证本次往返，不宣称空 SQLite 可跑全链（既有 `0038` 的直接约束 DDL 不支持）。测试同时验证缺 `unit`、非法 `unit` 和旧列写入均失败；原始数据均为本机合成夹具。

迁移所有权与头在源码落笔前已复核：远端 `master=533877d0`，6 个开放 PR 均未改迁移目录，其他工作树未占用 `0095`。未对任何共享库或 M4 执行。连接保存、请求接纳及实际/队列派发的人民币拦截保持；04c 的原生预占、结算与计量衔接待另行复核。

**窄门禁：** `pnpm run check:changed -- --base fd2353fd` 指定本批 14 文件，通过 Ruff、mypy、发行策略及 152 项定向回归（含 PostgreSQL 迁移 3 项、04a PostgreSQL 事务并发 5 项，零跳过；Starlette／SQLite 驱动既有弃用警告共 6 条）。`alembic heads` 只返回 `20261216_0095`，临时 PostgreSQL 已停止并清理。

#### CNY-04c1：原生预占与金额精度（2026-12-16，仅本机隔离）

- **仍是一套预算算法：** 隔离 `claim_native_text` 从同一请求的冻结候选读取唯一可信报价，要求合成配置显式给出 `daily_cny`／`monthly_cny`，不继承 USD/FX。CNY 的 scope、派发及两期 claim 与 USD 分开；身份绑定 run、provider、model、instance、retry，claim 还绑定冻结报价。预占复用 04a 日→月锁序、保存点、重放和独立告警。回执明确区分首次占用和已有回执重放；后者不是再次派发许可。无价、部分、损坏、额度不全一律先拒；明确零价可保留零额两期证据。
- **固定技术精度，非运营定价：** 报价每百万 token 至多三位小数、金额步长 `¥0.000000001`，在既有 Float 字段上按可精确回读十进制保存；金额技术容量 `¥4,000,000`，合成的单期业务额度不超过 `¥1,000,000`。不提前舍入或抬价，超精度报价不当免费。`¥0.05 × 3` 恰好用满 `¥0.15`，再加一格拒绝；`¥10,000` 余额可加一格，`¥0.04/百万` 的一个缓存命中仍为 `¥0.00000004`。以上不是调整真实额度，也不允许以后因为已发生实际用量超估计或业务上限而抹账。
- **隔离派发估算边界：** 复用含中文的输入估算，输入按普通／读缓存／写缓存最高价预占，当时输出取已传各字段与策略上界的最大值；此规则已被 §48 的 06d1 取代，冲突不再接受。不复刻适配器；暂拒非单份 `n` 或非空任意 `extra`（含 `params`）。实测仅构造实际 HTTP payload：Responses 两种 `extra.max_output_tokens=4096` 防止从 `¥0.032770` 少占至 `¥0.000010`；Chat 拒绝 `n=4`。拒后即使外层提交，两表也无残留；普通单份 Responses 可预占。真实接入前仍须核对各 adapter 实际发送的明确上界和输入计数差异，不能拿隔离估算保证实际不会超占。
- **边界：** 没有新增迁移、真实预算配置、结算接线或外部请求，连接保存、接纳、队列及派发拦截原样。定向证据见 `test_native_text_pricing.py`、`test_native_provider_budget.py` 和私有 PostgreSQL 跨 UTC 双期同键重放用例。

**窄门禁：** `pnpm run check:changed -- --base a4c3efe5` 指定本批 8 文件，通过发行策略、Ruff、mypy 和 44 项定向测试；追加 SQLite／私有 PostgreSQL 的旧预算、迁移、原生报价／计量及运行执行回归共 119 项通过、零跳过（5 条 SQLite 既有弃用警告）。

#### CNY-04c2：原生双期结算与商业单写（2026-12-16，仅本机隔离）

- **一次结果，一笔原生金额。** 隔离 `record_native_text_call` 先锁原派发与原 UTC 日／月记录，验证两条 claim、两条 counter、单位、run/账户、provider/model/instance/retry、冻结报价和 scope 不可混用，再复用统一估算和现有调用／商业计量。调用行 `cost=0` 仍表示没有 USD 金额；规范 `provider_calls` 用量事件持有服务端史证（已存在的 `native_text_cost` 下记录日 claim ID），同一对 claim 逆序或并发重交返回原调用。调用、预算、`cost_cny` 和原积分归同一保存点及调用方事务；不再插调用、美元 `cost` 或额外用量／积分，也不读 FX。不同真实重试各自记账。这是**结果单写**，不是厂商执行恰好一次。
- **已发生用量不受入账时业务限额截断。** 合成用量得 `¥0.001820`，即使 `¥0.0001` 的模拟日／月额度、超估算、跨年跨月或 timeout 但有用量，仍按原两期照实结。不动旧 USD 在途；未知仍占原额且 `actual_cost=NULL`，不发金额事件；明确零写 `0`，一个缓存命中仍写 `¥0.00000004`；仅确知未派发释放（无虚构调用、金额或积分）。丢失／拼接／错配的双期证据整次拒绝；外层失败回执仍可提交。对于超出技术容量的异常数据或累计额，本地保护是整笔失败、原预占仍在，不截断、不伪装免费；真实切换前需确认容量和人工处置边界。
- **不启用入口、不提前改读方。** 连接保存、请求接纳、队列及真实派发拦截保持。本批不改 schema、额度、FX、套餐／积分策略、推理、API/Admin/CLI、外仓或历史。既有 `SUM(provider_call_records.cost)` 仍只见 USD；既有汇总的六位舍入可能把亚微元原生金额显示为零，须在读方批次处理，不能据此否认已存入计量事件的金额。已用量之后的信息更正不由同一回执重交隐式触发。

**窄门禁：** `pnpm run check:changed -- --base 91ccf7e0` 指定本批 9 文件，通过发行策略、Ruff、mypy 和 45 项定向测试（含私有 socket PostgreSQL 三事务逆序重交）。扩展到旧日/月预算、`0095` SQLite／PG 迁移与回退、原生报价／预占及运行执行共 147 项通过、零跳过；5 条 SQLite 既有弃用警告。私有 PostgreSQL 已停止并清理。当前计量用量为显式合成证据；真实接线还得核对供应商缺字段、无回执与确知未派发的区分，不把默认补零当计费用量证明。

### 47. CNY-05：费用只读契约（仅本机，真实入口仍关闭）

#### CNY-05a1：商业账本与 Stats／Usage（2026-12-16）

- **人民币只读真相是已存 `cost_cny`。** 一次调用选首条合法已存人民币快照，既含原生价，也含旧时已固化的人民币影子；重复旧记录不累加，明确零是已知，无金额不回算 FX。调用型查询须匹配真实 run 所属 site，并拒绝事件显式指向其他 run；旧事件未存 run_id 仍可凭同站点与调用 ID 读取。商业账本用原 `provider_calls`（历史仅有 `cost` 则用它）的所有权证据拒绝矛盾事件，不依赖仍保存调用行。仅一个损坏费用事件且无任何归属凭证的孤立历史粒度不能事后恢复归属。
- **API 不重标美元。** 用量与实例窗口新增 `provider_cost_cny={amount,status,known_count,unknown_count,legacy_missing_snapshot_count}`：完全未知/无样本 `amount=null` 并由 `status` 区分，`partial` 是已知小计而非完整支出，明确零 `amount=0`。原 `cost_total` 仍为历史 USD；只作既有消费者兼容。商业 `totals.cost_cny` 继续是数值小计（零需结合新增已知／未知数），`cost_cny_snapshot_missing_count` 仍单算旧 USD 证据缺人民币快照，不把原生未知塞进去。账本序列化和汇总保留 9 位，小额例 `¥0.00000004`；金额格点复用 04c 的常量。
- **保留边界。** Stats 在相同调用窗口和站点筛选内用单条 SQL 关联至多一条事件，不用事件发生时间替换调用时间，不改变调用、失败与 token 分母。计量账本订阅/账期、账户权益、积分和权限不变。已有 billing snapshot 写方仍走原快照兼容形状和六位舍入；不回写历史。CNY-06 仅在 05c 盘清所有消费者、已迁往明确 CNY 完整性字段、历史快照只读且旧写入者排净后，才收口旧 USD 字段和快照兼容分支；以前不能改标、重算或长期双写。

**窄门禁：** `pnpm run check:changed -- --base 6b649448` 指定 14 文件，通过发行策略、Ruff、mypy 和 60 项定向测试；追加 Stats API、UsageService、rollup、商业和原生计量回归共 115 项、零跳过（1 条既有 Starlette 弃用警告）。私有 PostgreSQL 与 SQLite 都覆盖同 ID 错 run、同 run 错站点及旧缺 run 凭证，临时 PostgreSQL 已停止并清理。

#### CNY-05a2：Provider 近期／健康与 Economics（2026-12-16）

- Provider 近期调用和限量健康样本、Economics 每家族和月合计均复用 05a1 的单条已存人民币事件关联，采用同一 `provider_cost_cny` 对象。近期只展示所取的最后一条调用，健康仍先按既有近窗与样本上限取调用，Economics 仍按调用产生时间归属 UTC 月，运行和 Token 仍由原计量来源按原时间窗统计。已收费失败、重试、单条调用的确定零与缺少金额各保留原证据。四条典型记录（原生 `¥0.001820`、零、未知、历史固化 `¥0.001966`）合计 `¥0.003786`，3 已知、1 未知；旧 USD 仍只见 `$0.000273`。本地多加 `¥0.00000004` 和旧缺快照一条时，合计 `¥0.00378604`、4 已知／2 未知（其中仅 1 条旧缺快照）。
- 旧 `cost`、`cost_known`、`unpriced_call_count` 留作 **USD 视图**，不让 CNY 实价借旧字段显示为免费 USD；健康阈值明确 `USD`，人民币数值再大也不触发该美元阈值。Economics 的 `provider_call_*_usd` 不改标。旧视图在 05c 消费者切换与验收、06 正式确认退出后清理，不新增人民币告警阈值。
- 读写共用 `10⁻⁹` 元格点及 `¥4,000,000` 的单金额技术容量，不改业务额度。隔离重现非法 `1e-10` 被误作零、`1e12` 使查询整窗溢出的反例；现在 SQL 在选首条合法事件之前拒绝非格点、非有限值、负数或超容量。账本同规则；诊断原始项可见非法证据但标记 `cny_amount_valid=false`，不计已知。后到的合法 `1e-9`、真实零、旧六位小数仍可读，不删历史数据。错 run／错站点关联在健康和 Economics 同样不参与金额计算。
- **剩余读方：** 05b 处理目录/预算的报价及单位读契约；05c 核对 Admin/Portal（含旧 `cost_known` 展示）、CLI、外仓和 rollup 消费者的兼容期。另有 runtime provider/cache evidence 的 `total_usd`、图片来源 metrics 的 `cost_total`、原始运行调用/API 记录、连接模型测试成本以及旧 billing snapshot 序列化／差异展示；本批未替换这些专用读方，需在切换前确认用途、覆盖或下线，不因为本批改完而视作全线人民币。未变更共享配置、部署或实际写/派发。

**窄门禁：** `pnpm run check:changed -- --base 17b7bc69` 指定 13 文件，通过发行策略、Ruff、mypy 和 25 项定向测试；追加 API 权限/可观测、用量 rollup、旧商业、原生报价／预算／结算及 PostgreSQL 并发共 271 项、零跳过（1 条既有 Starlette 弃用警告）。私有 PostgreSQL 实际执行 Economics 月汇总、异常数值与错关联对照，临时实例已停止并清理。

#### CNY-05b1：Provider 预算只读与旧表单保护（2026-12-16）

- **反例：** 隔离 `daily_cny=1/monthly_cny=10`、实际预占 `¥0.000014`，原设置返回 USD `0/0`，运行投影无日月条目；旧表单用 `daily_usd/monthly_usd` 可替换两个 CNY 键。并发旧写入还可在等待具备 CNY 配置的事务结束后，拿此前所见的 USD 状态继续覆盖。
- **投影按原证据读取。** 设置显示显式 CNY 限额；运行投影按同一套 UTC 日/月窗口、scope 和持久单位读取限额/已占/余额，CNY 使用 `*_cost_cny` 并显式 `unit=CNY`（9 位金额），既有 `*_cost_usd` 则仍仅为 USD。健康、告警、到额状态按各期自己的限额判定。确无当前预占的合法 CNY 期才显示占用 `0`；缺失、损坏、遮蔽、同配置混币或坏 counter 给出问题，不当成 USD 或零。旧 USD 完整配置及历史行不改。设置 JSON 未存该供应商时，实际生效的连接 `metadata_json/config_json.spend_budget` 仍在运行投影体现。
- **仍不启用 CNY 保存。** 原 Pydantic PATCH 仍拒收任何 CNY 输入；旧 USD 表单（含空表单和禁用）及直接调用服务，在同一事务重读并检查锁下 budget row、连接后备标记及持久 CNY 账证，已有证据时返回 `409 service_settings.provider_budget_cny_protected`，不改配置/预占/金额。PostgreSQL 既有行用 `FOR UPDATE`，首次保存用原主键冲突后重读；SQLite 用 `BEGIN IMMEDIATE`。保留原拒绝审计。应用内无另一条 budget setting 写键；不把此保护当成任意原始 SQL 写入者围栏。
- **退出条件：** 05c 只接明确单位读字段及不可旧写状态；06 在确认专一 CNY 保存契约、排净旧 writer/在途并验收新界面后移除旧 USD 表单和本批阻止它覆盖 CNY 的临时兼容路径。没有改真正额度、派发、迁移或共享配置。

**窄门禁：** `pnpm run check:changed -- --base 65aaa811` 指定 8 文件，通过发行策略、Ruff、mypy 和 11 项定向测试。追加已有设置、原生/旧预算、结算、并发与 `0095` SQLite／私有 PostgreSQL 迁移共 141 项、零跳过；6 条既有驱动/Starlette 弃用警告。覆盖 PostgreSQL 已有行和首次插入竞争、SQLite 写锁、两种连接后备、最小格点、跨年及错单位 counter。私有 PostgreSQL 已停止并清理。

### CNY-05b2：人民币文本报价只读投影（2026-12-16）

- **改前 SQLite 对照：** 同一合成供应商留下旧价格 `.30/1.20`，分别写合法 `2/8`、明确全零、基础价为零但缓存写入收费、部分报价、坏单位／精度及没有标记。目录列表／详情、Admin 托管实例、用量单实例及画像候选均只给旧价；画像绑定中已消失一个实例，仍只有旧 USD 范围。
- **以后改哪里：** [目录报价](../../app/domain/catalog/pricing.py)共用原 `read_text_price_cny`／`cny_text_rates`，只公开 `text_price_cny` 的 `unit=per_million_tokens_cny`、`status`、`is_free`、四个 `rates`。`ready` 指双基础价已知，不代表可派发；`partial` 指有价但基础项缺失，`missing` 指无标记或无已知费率，`invalid` 指坏标记，`null` 指文本报价不适用。基础价全零、有效缓存价也为零才是明确免费；缓存费率未单列时原运行算法沿用输入价，投影仍显示 `null`，不伪造缓存报价。只公开单位、状态和数值，不回传报价来源、修订、备注或凭据。目录两组别名、Admin 托管实例与 Stats hosted 两个元数据接口使用同一投影；旧 `price_input/price_output` 原样保留为 USD，不换标、不换算。
- [UsageService](../../app/domain/usage/service.py) `pricing_cny` 给画像 `complete/partial/unavailable/no_samples`、报价状态计数和已知明示费率的独立范围。按绑定唯一实例计数，失踪或不适用槽位不能充当已覆盖；实际无绑定不冒充零。使用选路同一用途边界（共享五用途含 `vision.ai`，加普通 text）；不把独立视觉、图片、向量当文本收费。画面可见性、能力证明及选路未改；画像仍仅四次原有批量查询。
- **06 阻塞，本批不改写方：** 合成标记 `ready` 后用 fixture Adapter 普通 `refresh_catalog()` 刷同模型、不带标记，`ready → missing`；05b2 准确显示缺失，但不能替代后续连接保存／目录刷新防退和队列切换。另用隔离 SQLite 和 mock Adapter 核 Admin 模型试跑：目录仅有标记仍不等于 CNY 门禁；在没有启用 CNY 预算、目录并存旧价时，试跑仍交给旧 USD 请求并返回 `basis=catalog` 的 `amount_usd≈0.0000132`。现有 `basis=reference` 是调用后诊断，仅接受新鲜、同供应商同型号的明确 USD 参考，不是新写入、预占或 CNY 报价。06 必须核实这条独立入口，禁止在切换后经试跑或刷新掉回 USD。未发外部请求。
- **后续与回退：** 05c 只核对/迁移 UI、CLI 与外仓消费者：明确区分报价、已发生费用、预算和历史美元；不得用旧美元补缺失人民币。06 在消费者验收、可靠发布报价、真实入口互斥、旧在途和回退均有证据后，移除旧 USD 表单／覆盖保护、旧费率投影、新计价 FX 回退及临时阻断，保留历史需要的旧只读证据。此批仅本地增量输出，可单独回退，不改历史账、额度、真实配置、推理、迁移或实际 CNY 写入。

**窄门禁：** `pnpm run check:changed -- --base 95c4adcf` 指定本批 13 文件，通过发布策略、Ruff、mypy 和 90 项定向 API／契约／投影测试。追加目录、原生报价、用量、选路、试跑参考和预算保护处共 128 项，零跳过；两批均在隔离 SQLite 和私有 socket PostgreSQL 18.4 运行，只各有一条既有 Starlette 弃用警告。覆盖五处相同报价、两组公开别名、坏／缺／部分／零、正缓存、真实绑定缺失和重复、用途中立及原有查询次数。私有 PostgreSQL 已停止并清理。

### CNY-05c1：运行结果、诊断和消费者盘点（2026-12-16）

| 消费者 | 处置 |
|---|---|
| `GET /v1/runs/{id}/result`、内部 Provider 证据总览与 lane、运行诊断四组 | 迁移：同样本按 call/run/site 读取最早有效 `cost_cny`，给 `provider_cost_cny` 金额和完整性；旧 `cost`／`total_usd` 只供临时兼容，绝不改标。保留现有鉴权、站点、窗口和样本上限。|
| `cli/npcink_cli` | 现有 `diagnostics runtime` 在既有令牌范围内，默认 JSON 透传 API 的 `data`；不改 CLI、不新增内部路由权限。独立 Provider 证据接口仍按原内部边界。|
| Admin 套餐评估、旧商业影子报价 | 05c2 只修已存在的只读评估，不重开已退休的影子报价路由、不改套餐。旧 USD 影子费率与财务历史保留原义。|
| Admin 订阅、服务设置、目录／AI 资源、Economics、Portal 用量 | 页面和 TS 未改，05c3。已独立复现：订阅把 USD 1／已固化 ¥7.20 显示 ¥1.00；服务设置把 CNY 两期当不可用并置零；Economics 把原生 ¥.001820 报零。Portal 受限在已授权账户/站点现有字段，检查显示回退，不扩权。|
| 图片来源 metrics、`scripts/runtime_hot_path_explain.py` | 前者是独立图片能力的旧 `SUM(cost)`，后者是同一查询的只读 EXPLAIN 样本，不是计量真相；两者留 06 跟随非文本写方核对单位，不把历史 USD 改标。模型试跑继续区分 *参考* USD 和账证，切换旁路留 06。暂停模块不复活，旧证据只读。|
| 外仓 | 只读核对本机已提交源码：Addon `5fdbf93` 的 Runtime Client 获取已有 run/result，使用原授权；本机 Toolbox `79a65914`、AI Client Adapter `366e3fb`、Eval Lab `80fa0de` 的已跟踪 PHP/Python/TS 未命中本批字段或直接调用对应读端点。不是所有部署版/动态外部消费者证明；05c3／切换前再按兼容矩阵对账，不动外仓。|

**改前隔离 PostgreSQL：** Stats 有 ¥0.001820，但运行结果、Provider 证据与四个诊断分组仍读 USD 占位零；原生缓存计价判 `unreported`。另合成重复与错单位 CNY 后，通用 `meter_totals.cost_cny` 报 143.003786，还可被 NaN 打断整份 JSON。现在三处复用 [05a 完整性与 tick 汇总](../../app/domain/commercial/provider_cost.py) 和 [关联 SQL](../../app/adapters/repositories/provider_cost_query.py)，不读 FX、保留失败和不同重试，不加逐调用查询。通用 `meter_totals` 移除这一个重复金额键（未找到产品或 CLI 消费者），事件数及其他表项保留。取费率模式时原生只读同归属的 `native_text_cost.estimate_mode` 白名单；没有有效金额不能确认原生缓存货币证据。明确正 CNY 或有用量不能通过预检零用量判定；原生明确未知单独计数，不改老 USD 的零用量语义。此批仅本地、无写入变更；旧 USD 投影在 06 确认消费者和旧窗口后退出。

**窄门禁：** `pnpm run check:changed -- --base 62e9c3ad` 指定 11 文件，通过发布策略、Ruff、mypy、17 项 API／契约／投影测试与诊断夹具的前端类型门禁；追加 SQLite／私有 PostgreSQL 18.4 运行、计量、诊断和费用读方共 80 项、零跳过。独立合成污染样本在重复、错归属、错单位和 NaN 下，仍和 Stats 同为 ¥0.003786001、4 已知/1 未知；三面查询数仍为运行结果 2／Provider 证据 2／四组诊断 6，CLI JSON 保留金额，响应可序列化。未改 CLI 或前端运行源码，只同步诊断契约夹具。私有实例已停止清理。

**独立复核补漏（05c1）：** 生命周期层不直接依赖 Commercial；`RuntimeRepository.list_provider_calls_with_cny` 返回同一 `cny_cost_from_calls` 的逐笔投影，生命周期只组装回包，无额外 SQL。原有精确断言加上旧行单有美元时的 `unknown`／缺快照 1、失败和各次重试／备用有固化金额时的已知证据，原字段逐项保留，架构门禁不放宽。`check:changed -- --base c37fa8d1` 通过 Ruff、mypy、发行策略及 30 项；`gatec.sh` 追加表征和套餐影子费用，用隔离 SQLite／私有 PostgreSQL 共 181 项通过、零跳过。

### CNY-05c2：套餐只读费用提示（2026-12-16）

- **隔离反例：** 单个历史调用旧 USD .000273、固化 ¥.001966，面对 ¥.0019 却提示余量充足；单条原生 ¥.001820 对 ¥.001 同样误判。四个 USD 家族占据旧排名时，两个能力合计 ¥13 的原生家族不在旧前三；额外家族有一条未知时，也不能对 ¥100 断言余量充足。
- **以后改哪里：** [影子读模型](../../app/domain/commercial/mixins/_admin_mixin.py)从同一批调用复用既存 CNY 关联及完整性，按真实 run 家族在任何旧排名截断之前取已知 CNY 最高家族。[套餐读提示](../../app/domain/commercial/mixins/_billing_mixin.py)只比较 `max_cost_cny_per_period` 与这个已知 CNY 下界。下界已超额仍提示；全样本完整且确实低于原 15% 条件才提示余量，部分／未知单独标明证据不足，无样本不报余量。保留现有调用窗口和站点筛选、旧 USD 排名／影子收入与差额原义、Token／运行提示；不读 FX 补缺，不改变套餐价格、额度、权益、积分、票据、真实预算或扣费。
- **Admin 边界：** 既有套餐详情响应 `package_fit_cues` 形状不变。当前 `/admin/plans` 在管理弹窗的诊断标签页以原有琥珀提示渲染第一条 cue。按既有层级常显套餐对象与参数／编辑，按需仍是内部成本监控阈值；本批只改诊断里的技术证据，不移走已有内容、不加配置或面板、不恢复旧影子报价页。部分样本新代码在中文界面使用现有英文 fallback，琥珀色而不是绿色正常；05c3 核中文本地化、旧提示将内部阈值写成「套餐费用」的歧义，以及第一条之外的提示是否需要呈现。见[落实台账](../admin-information-hierarchy-implementation-ledger.md#cny-05c2套餐只读诊断2026-12-16)。05c3 尚待另批安排，06 尚未进入。

**窄门禁：** `pnpm run check:changed -- --base 07021535` 指定 8 文件，通过发布策略、Ruff、mypy 和 6 项测试；SQLite／私有 PostgreSQL 追加范围 24 项全过、零跳过。一格 `¥0.000000001` 使 `¥13` 严格超额；孤立旧快照、大于旧 USD 排名前三的原生家族及全局部分证据均复验。本机 PC 套餐管理原定向用例 1 项，既有诊断的夹具定向 2 项通过（1440／1024），未改前端源。私有 PostgreSQL 和本机测试服务均停止。

#### CNY-05c3a：服务设置的预算只读消费（2026-12-16）

- 本地 SQLite + TestClient 的 `openai` 原生预算为日 ¥1／月 ¥10，各占 ¥0.000014，两个周期都由 API 返回 `unit=CNY`、`*_cost_cny` 和 `legacy_write_allowed=false`；旧 PATCH 仍被后端 409 拒绝。旧前端把原生行判为不可用，再把缺少的 USD 字段填成 0；新增模型回归先复现此误判。
- `/admin/service-settings?tab=provider-budget` 只以显式单位读占用、额度及余额，不换汇、不混加。UTC 周期、读侧问题、占用是估算而非厂商账单均常显。已知零与最小 `¥0.000000001` 可辨；缺失或损坏期显示「—」，不会用另一周期或已知的配置上限补出占用。页头和面板基于同一运行判断：有效兜底不误报，损坏周期不漏报，接近但未到上限显示 `<100%`，另有异常也不遮住已停用／已停止新调用。
- 只有有效纯 USD 快照暂留原编辑、停用与高级估算入口。预算刷新同时核对设置与 runtime，只合并预算数据；检查期间暂停预算保存。停用二次确认后先读再写；遇保护证据或保护性 409 锁住本页旧草稿、不重发，其他设置仍可用。迟到的局部 GET 不覆盖较新的完整读，随后出现的旧 USD 形状也不重新授权本页旧稿；重新进入页面只按新的有效快照判定。06 验收后删除旧表单及草稿保护，不将这一路径变为长期双轨。
- 本批不改后端配置、接纳、队列或真实派发。05c3a 后端补漏单独处理（连接存储 ID 不等于生效 provider、冲突或损坏配置必须与本地原生预占共用判定），之后停下复核。05c3b/c 待分别处理 AI 资源及 Economics 的原生报价／成本、订阅与站点 `totals.cost` 假人民币、Portal 及套餐诊断的中文词条和内部阈值措辞；与 CLI 已有 JSON 透传不同。见[本机 PC 核对与台账](../admin-information-hierarchy-implementation-ledger.md#cny-05c3a-服务设置预算2026-12-16)。

#### CNY-05c3a 补漏：预算来源按执行身份解析（2026-12-16）

- 本地反例：`main` 是执行连接但业务键是 `openai`；同名停用连接的限额 ¥2／¥22 曾覆盖真实执行连接 ¥1／¥10。仅有别名时则找不到；存储 ID 被另一个 provider 使用、诊断源同名也会误用。显式 `unit=USD` 携 CNY、混币和损坏配置的 GET 已示异常，隔离 `claim_native_text` 仍可能写入两期。
- 原生预占与预算读方共享解析；执行身份沿用 registry 的 `provider_id`、启用和执行角色规则，不按连接存储 ID 借值。有效显式设置优先；有错误便拒，不向低优先级取值。单一同源仍按 metadata→config，多个执行连接的 CNY 兜底不猜。隔离预占仅在没有显式供应商键时查询后备，且只取连接 ID 和两份配置；显式项连续三次预占的连接 SQL 均为 0。失效或诊断来源只保留原保护标记，不用于 CNY 入账。USD 的实际派发、两期锁序、金额、计数器和结算契约未改。目录及真实接纳/保存/队列/派发仍不开放。
- 回归用纯 USD 预占和独立纯 CNY 设置验证同窗口分别记账，将混币测试改为明确拒绝；外层捕获后提交，拒绝无新增 counter/claim。私有 SQLite 读取真 API 与合成立账对验；私有 PostgreSQL 验证别名、歧义、混币及现有并发与结算。生产凭证和真正派发资格继续由现有流程判断，不以本地角色夹具替代；06 才处理实际接线与撤除兼容路径。

**本机门禁：** 05c3a 前端 `check:changed`（含 Vitest 29、类型、ESLint、Admin 契约）、视觉治理、服务设置 Playwright 40 项通过。补漏 `check:changed -- --base 1e53de8b` 通过 Ruff／mypy 及 SQLite、私有 PostgreSQL 47 项；定向扩围覆盖服务设置、registry、路由与运行回执、金额及预算事务共 235 项通过、零跳过。隔离重跑来源反例 12 组，显式预算连接查询三次均为 0；未同步 M4，未改共享库或部署。

**计量夹具补漏：** 独立 340 项复核中，19 项在 `reserve_bound` 准备阶段因混币配置被正确拒绝，尚未执行原结算/拒绝断言。`test_native_call_metering.py` 现先用纯 USD 生成旧预占，再替换为纯 CNY 设置；不改已有 counter/claim。`usd-pair` 仍注入真实旧 USD claim IDs，其余损坏组合仅用 CNY 构造。原精确断言、跨 UTC 年月、失败仍按用量入账、旧预占未结及外层提交无副作用均保留。检索到的其他混币夹具均为显式拒绝验证；未改产品代码或放松混币拒绝。`check:changed -- --base c5091385`（含该文件 38 项）及私有 SQLite／PostgreSQL 定向扩围 85 项通过、零跳过；主会话之后以 `f649ac85` 独立归档重跑：SQLite／私有 PostgreSQL 340 项全过、6 条警告、零跳过；另复验 12 组来源归属、显式预算三次预占的连接 SQL 均为 0。

### CNY-05c3b AI 资源与 Economics 费用只读（2026-12-16）

- **改前反例：** 隔离接口的原生 `¥0.001820`、明确零、未知、微额 `¥0.00000004`、旧账固化 `¥0.001966` 和混合 `¥0.00378604` 在 AI 资源健康表／Economics 中分别被显示为 `$0`、`—` 或旧 USD；部分已知的 `4/6` 覆盖和旧账缺快照也丢失。另模拟坏金额和计数；旧页面不检查已存证据。请求 `2026-10` 曾照常显示响应明确声明的 `2026-12`。
- **最小处置：** 新增一个小型共享 CNY 证据读取器和展示组件，核对 `status`、调用总数、覆盖数和金额形状，拒绝小于最小显示单位的非零金额；健康目录与 Economics 只读取 `provider_cost_cny`，调用估算列统一标为 CNY。`complete`、`partial`、`unknown`、`no_samples` 分别显示金额、已知小计及 `known/total`、未知、无样本；缺旧快照另列技术证据。坏形状、非法金额及旧 `cost`／`provider_call_cost_usd` 均返回不可用，不转 FX、不按当前报价补算。Economics 本地账单仍只参与既有本地分摊／毛利，不和调用估算混合。
- **月份与归属：** Economics 两个只读源按后端契约必须返回请求的 `data.month`；前端拒绝缺失或错月响应，仅将该源置为 error，另一源与本机账单保持独立。真实后端现有的 `provider_call_cost_usd` 和 `provider_call_total_usd` 仍保留给旧契约，但本批展示不读、不改标；`text_price_cny`／`pricing_cny` 在本分支 `frontend/src` 没有消费点，不增报价面板；目录参考价和 `ModelTestDialog` 的 `amount_usd` 仍是独立来源，切换前核对并退出试跑的旧计价路径（06），不能换标。
- **Admin 信息层级：** 常显为当前窗口／月份、CNY 金额、来源状态、覆盖／缺口；按需保留计算定义和本地账单说明；技术证据为调用覆盖、旧快照缺口和无效形状。删除重复的 USD 投影、`zeroCostWithCalls`、FX／当前报价重算；不新增面板、权限或写入口。见[落实台账](../admin-information-hierarchy-implementation-ledger.md#cny-05c3b-ai-资源与-economics-费用只读2026-12-16)。
- **回退与后续：** 本批只改前端读方、共享显示和隔离夹具，可单独回退；保留后端旧字段和历史账原义。05c3c 继续核对订阅、站点、Portal 与未覆盖外仓消费者；06 在完整读方和真实切换验收后删除临时 USD 兼容与试跑／刷新旁路。未发外部请求，未开真实 CNY 写入／派发。

**窄门禁：** 05c3b 独立收据：Vitest 9 文件 117 项通过，前端类型检查通过；Economics 原文件 9/9 通过，另有两项隔离 PC 验收覆盖 8 组两页、1024／1440、切窗、双源各自错月和缺月、503、回切及无上传。截图与日志保存在 `/tmp/cny-verify.2VQhox/review3b-accepted/`（未入仓）。`check:changed -- --base f649ac85` 指定本批 18 文件，通过发布策略、类型、ESLint、49 项定向 Vitest 与 Admin 契约；`check:admin-ui:visual-governance` 与完整 `check:admin-ui:visual` 通过，后者本机 Chromium 267 项全过。未改视觉基线。

### CNY-05c3c-1 Admin 站点账期读去重（2026-12-16）

- **改前反例：** Admin 站点详情先读站点再串调四个独立读入口。同一订阅账期 56 条事件被全量加载三次、账单快照列表两次，商业读面合计 23 条 `SELECT`，只返回 20 条明细。第一批 7 条事件读完后另提交一笔合成 ¥0.009，原响应的用量显示 ¥0.00182，而政策及对账读到 ¥0.01082。无订阅时滚动窗口的两次 `now` 也能夹住同一条事件，导致用量与政策口径分裂。
- **处置与修改入口：** [Admin 站点详情](../../app/domain/commercial/mixins/_site_mixin.py)在本次商业读取中确定一次站点、订阅、权益快照与时间；[账期读和投影](../../app/domain/commercial/mixins/_billing_mixin.py)读取一次有序整窗事件、执行一次现有用量／会计聚合，并读取一次账单快照列表。用量 `totals`、政策 `usage_totals` 与对账 `ledger_totals` 共享该批事件证据；明细仍取最近 20 条。四个独立入口复用相应计算，不因此为轻量查询额外加载其他证据。本次不提供全库一致性快照；后续新请求仍能读到新入账。
- **不变项：** 快照列表维持原顺序（可含非当前账期），对账必须匹配站点、订阅及精确起止；缺快照仍按原契约标记，无订阅不生成对账。保留站点隔离、过期账期、旧快照、未知与微额、金额与权限原义；现有 FX 说明及 `snapshot_compat` 写方均未改。未动 API 路由、交易行为、UI 或其他消费方，可独立回退本读方改动。
- **本机对照：** 同一已订阅夹具从 23 条商业 `SELECT` 减到 11 条，56 条只读一次，仍返回 20 条明细；无订阅含孤站的夹具分别从 17／16 减到 10／9。隔离合成入账时三个读块同为 ¥0.00182，下一次读见 ¥0.01082；正常、同账户不同站点、无订阅、未知、混合微额、旧缺快照及空样本与独立读结果等价。范围仅 Admin 站点详情后端，显示侧归 05c3c-2，套餐／Portal 与 06 另行安排。

**窄门禁：** `check:changed -- --base 9086b186` 指定本批 5 文件，发布策略、Ruff、mypy 和新增 4 项回归通过；SQLite／私有 socket PostgreSQL 定向扩围 80 项通过、零跳过，含真实仓库合成插账、原独立商业读端、站点权限和旧快照写回契约。复跑 `site-reads2.sh` 和 `site-equivalence.sh` 的隔离夹具一致。仅一条既有 Starlette 弃用警告；私有 PostgreSQL 已停止并清理，不做浏览器或 M4 验收。

总控对 `5ee49080` 独立终验：8 组等价、隔离真实 GET、两项 PostgreSQL 竞态（中途入账和更换快照）均通过，扩围 129 项通过；基线两项竞态反例均可重现。结论仍仅是同次商业读取共用证据，不是全库快照。

### CNY-05c3c-2a Admin 订阅已存费用（2026-12-16）

- **反例：** 订阅队列抽屉把 USD 1 标成 ¥1，合成多加归档站旧账 999 后变 ¥1000；只有六位金额而无覆盖信息的历史快照不能证明整窗全额或免费。详情用 `budget_state.cost.current_total` 展示，¥0.00182 和 ¥0.000000001 被标为零，未知／无样本也显示零。
- **处置：** 抽屉不再聚合快照费用，不增请求，原快照状态、详情入口、双投影身份／值校验及写保护不变。详情在原用量证据位置仅消费同账期 `usage_totals.cost_cny` 与 `cost_cny_{known_count,unknown_count,snapshot_missing_count}`，与健康和 Economics 复用金额校验、状态及格式化。覆盖分母是已知与未知计量证据之和，不是 `provider_calls`；没有已知金额时账本零只是占位。部分已知零亦为小计。旧回复无覆盖计数但有明确旧缺口时只显示该缺口及能证明的正额小计，不补造覆盖、不猜免费；坏计数或矛盾证据不会成为已知费用。未读 FX、当前报价、旧 `cost` 或历史快照聚合补数。
- **回退与留项：** 本批只有 Admin 订阅只读前端和回归；沿用原预算上限、加量、权益、写入及快照兼容。站点／账户前端留 05c3c-2b，套餐和 Portal 后续另核，06 才处理旧 USD 兼容和实际切换。见[本机 PC 台账](../admin-information-hierarchy-implementation-ledger.md#cny-05c3c-2a-admin-订阅已存费用2026-12-16)。

- **回归对齐：** `5ee49080` 归档以仓库默认构建复现三个旧队列断言失败（比较日志 `baseline.log`）；根据 `1b0e8f90` 既有界面取舍，在原用例检查当前匹配数、单次 GET 恢复，以及页尾成功时间在失败时不变／恢复后推进。pre-risk `stable=8` 的数据层断言不变，不恢复旧界面或放宽网络分类。

**窄门禁：** `check:changed -- --base 5ee49080` 的发布策略、类型、ESLint、Admin 契约及 129 项 Vitest 通过。仓库默认方式构建后，同一构建的三份订阅 PC 规格 54 项全过；另在 1024／1440 对照隔离 GET 载荷及旧／坏计数反例，通过且无费用补读或写入。扩围 `check:admin-ui:visual` 为 266 过／1 失败：未改动的服务设置九组导航用例曾等不到可见表单，在同一构建单独复验 1/1 通过；不将扩围整轮记为全绿。证据保存在 `/tmp/npcink-05c3c2a-pc.m2Dn3D/`；未改截图基线。

### CNY-05c3c-2b Admin 站点与账户已存费用（2026-12-16）

- **反例：** 站点重复展示即时换汇、预算现值和一份使用错键的计量；实际 `runs=1`、`tokens_total=4400`，第二处却显示请求 0/Token 0。历史清单第一条可能属于其他订阅；USD-only 差异原可变成 ¥2，真实 ¥0.00281 又被显示成 ¥0。账户站点诊断原先优先取预算现值／旧估算，账户额度高级区又把 `internal_limits.cost.used` 直接当已存费用，两个入口均可把未知或微额标为 ¥0。
- **站点：** 主位金额只读 `usage_meter.totals`，高级「用量窗口」只留同窗 `runs`／`tokens_total` 及原限额，不重复费用。已有订阅的非空端点须与服务端有效窗口一致；空端点不在前端重算，由同站同订阅 `usage_meter` 的已解析窗口补证，比较保留微秒。只在已验证范围的 totals 对象上按稀疏契约认定缺失用量键为 0；错站、错账期和坏显式计数不造零。费用限额显式零作未配置，缺失则不可用。
- **对账：** 历史列表只报数量和最新条目的账期归属；当前快照验证站点、订阅和精确起止，不从列表首条代取。保留缺快照、非金额或旧 USD 差异的跟进状态；只在两侧已有人民币金额、且服务器明确给出 CNY 差额时显示该存量比较，不用美元、即时 FX 或占位零补差额。服务端比较仍是六位的历史快照口径，「未报告差异」≠ 本账期全额已知。
- **账户与边界：** 账户诊断卡消费该站点 `commercial_policy.usage_totals`，额度详情高级区消费已校验账户 `/quota-summary.totals`，不从预算、旧金额或其他账户／站点补证。两处复用 2a 的完整性与九位人民币展示；保留原限额、压力状态、积分、读失败与写保护、站点重连及权限。未增请求、API 或新估算器。套餐、Portal、外仓和 06 不在本批；见[本机 PC 台账](../admin-information-hierarchy-implementation-ledger.md#cny-05c3c-2b-admin-站点与账户已存费用2026-12-16)。

同批账户补了合同矛盾反例：显式不一致的站点、账号、外层/策略订阅或非空 UTC 端点只让费用不可用，不重写运行证据；仍允许合同缺字段与合法空订阅端点。额度高级区非 CNY 的有限金额上限不与人民币并排伪装成无单位数值，原状态和明确无限额仍保留。

**窄门禁：** `check:changed -- --base cdf406f3`、95 项定向 Vitest 与最终默认构建的 7 项站点／账户 PC 规格通过。隔离 GET 载荷在 1024／1440 的 8 项 PC 矩阵共核对 146 个组合（费用、对账、有效账期和账号／订阅／单位失配），未产生外部调用或写入。较宽五份 PC 规格初轮 96 过／5 失败，原样基线复现同五条过时备注定位；只更新两份规格的字段标签，保留所有交互断言，最终单独复验 5/5。共享视觉扩围 266 过／1 失败（未改的运行配置规格遇 `icon.svg` 请求 `ERR_ABORTED`），最终构建单项复验通过，整轮不记为全绿。日志与截图：`/tmp/npcink-05c3c2b-pc.HfBHYy/`；未改截图基线。

### CNY-05c3c-3 Admin 套餐成本诊断（2026-12-16）

- **基线与修正：** `1e093209` 的套餐「诊断」只展示 `package_fit_cues[0]`，固定琥珀色；档位告警会遮住后面的成本证据不完整或已超限，部分中文直出英文，且把内部比较误说成「套餐费用」。现按原顺序显示同批全部提示及级别，`within_band` 仅表示未发现明显不匹配，空列表不补造结论。
- **数据边界：** 既有套餐详情只有三条 `shadow_cost_*` 的当前人民币提示新增 `cost_currency: "CNY"`，原码、严重性与文案字段保留。历史同码算法曾用 USD，缺币种或非 CNY 的旧响应只显示无法确认比较，不判断超限或余量，不解析服务端英文。名称、限额及提示的阈值与比较算法均未改，没有新增 API 或请求。
- **观察口径：** 全平台近 30 天按能力类别比较已知供应商人民币成本及该版本内部阈值，不是售价或客户支出。部分证据已超时明确为仅已记录金额已超；缺价或不完整不能确认余量。Token／运行提示仍为既有参考家族，未改为人民币成本排名或全平台总量。
- **边界：** 原套餐详情、草稿、权限、保存和确认流程不变。只做本机验证，未改商业计量、阈值、套餐权益、Portal 或外仓，不开启真实保存／派发，不进入 06。见 [Admin PC 台账](../admin-information-hierarchy-implementation-ledger.md#cny-05c3c-3-admin-套餐成本诊断2026-12-16)。

### CNY-05c3c-4 Portal 用量摘要的公开边界（2026-12-16）

- **基线与最小修正：** `2a0c0e1a` 的站点 `/portal/v1/sites/{site_id}/usage-summary` 和账户 `/portal/v1/account/usage-summary` 直接透传 05a 新增的 `windows.*.provider_cost_cny`（含已知金额、覆盖及旧账缺快照），而 05a 前的 `6b649448` 公开窗口无该字段。两路在现有鉴权和范围确定之后使用同一 Portal 投影，只从窗口副本去掉这个对象；不改共享结果、不增加查询，不改变账户选站／多站汇总、无站点、归档排除和错误响应。
- **使用与历史：** 本仓 `PortalUsageWindow` 不声明该成本完整性对象；客户端 `getUsageSummary`／`getAccountUsageSummary` 和 `getUsageBundle` 未见使用它或把 `cost_total` 当人民币的页面。后者仍是旧 USD 调用成本兼容字段；原生 CNY 样本的 `0` 不是免费证明。Portal 账单的 `totals.cost`／`ledger_totals.cost`／`deltas.cost` 仍保留旧义；`breakdown`（包括历史已存家族 `cost_cny`）和 `accounting_fx` 仍是原有快照证据，不用当前汇率重算，也不因快照 `currency` 改标旧成本。未改账单重建、对账、权益或监控配额。
- **签名与外仓：** 签名 `stats:read` 的 `/v1/usage/summary`、`runtime:read` 的 `/v1/runs/{id}/result` 与原 rollup、内部读方继续保留 CNY 证据及原权限。只读搜索本机 Addon、Toolbox、AI Client Adapter、Eval Lab、Abilities Toolkit 与 Governance Core 已提交源码，未找到 Portal 两端点或签名用量摘要的直接调用；Addon `5fdbf93` 仍直接读取签名 `runs/{id}/result`。这是本地源码范围，不代表部署版或动态外部消费者。此批恢复旧公开形状、没有发布，不修改[兼容矩阵](../compatibility-matrix.md)或版本地板。
- **验证与切换条件：** 隔离 SQLite 的真实 Portal 会员和 Bearer 会话、注册 Cookie、跨账户拒绝、匿名拒绝、归档与空范围均回归。9 组样本／72 个公开窗口定时基线对比，稳定字段值、授权结果和键集合除去该对象后相等；另有多站、两条签名统计及五条站点／全局 rollup 对照，CNY 证据仍保留。定向 Portal、签名统计／运行、rollup 34 项通过（`/tmp/cny-portal-boundary.T5P2MV/`）。06 前须确认实际 Portal／签名／外仓消费者及兼容窗口，再批准旧 USD 字段（含旧 rollup 金额投影）和新计价 FX 退出；旧快照及其 FX 证据不随新写方退役而重算或清除。本批可单独回退代码但会恢复该透传，不涉及数据迁移或重写。

### 48. CNY-06：去掉旧写方，再接入现有人民币账链

**当前指引：** 实施只按[总表 P0–P7](system-simplification.md#当前计划p0p7)。下列是 06i–r 的本机取证，不是当前迁移路线、部署清单、真实费率、余额或启用授权。现有隔离文本链已贯通，但真正保存报价、接纳和 worker 派发仍被源码拦截；不把局部验证当作开放。第 43、47 节保留旧字段及读方证据，不为它们续建兼容层。

**P1 首批：账单快照只走现有人民币账本口径（基线 `9e2be64d`）。** `_aggregate_meter_events` 归集同一账期，人民币凭证经单位、精度、归属核验并按调用全窗去重后，才分到家族；总计和家族保留九位精度以及已知零，覆盖沿用总计的已知／未知／旧缺快照数。对账沿用现有非人民币量和 USD 容差，不借 USD 容差抵人民币误差；一格 `1e-9`、人民币家族错配或覆盖缺失／不一致都不能报已对平。Admin 站点仍一次计量读取、一次归集，Portal 公开字段筛选不变。补验 SQLite／私有 PostgreSQL：快照实存非 CNY 或空币种时不重标、不比较人民币差额、不判对平；CNY 正例不变（4 红转绿，共 6 项）。

删除 `snapshot_compat` 和独立家族人民币累加；同一个快照 ID，仅现有重建和刷新写入口用新口径覆盖，未加版本或开关。读旧快照不改库，原存 FX 仍照读；新生成不附当前 FX，站点用量与订阅预算余量的两处无消费附值也移除。未碰在役旧计量 FX 写方、设置、预算或入口硬停。不改 06r 的账期边界或重建授权，不重建环境数据。下一步替换真实调用者再删活跃 USD／FX（见[总表 P1 反查](system-simplification.md#当前计划p0p7)）；旧金额不改标。源码可独立回退，回退会恢复旧的精度损失，不要求改写历史。 仓内 SQLite 基线 8 红；修后 SQLite／私有 PostgreSQL 的站点／订阅／Portal、账本及原生结算等定向回归 146 项全过（无跳过）。

**P2a：删除用量窗口和 Economics 旧美元总额。** `StatsRepository` 和 Economics 各移除裸 `SUM(cost)`，签名用量窗口与 Economics 平台／家族只保留 `provider_cost_cny`；旧正美元只用于缺快照计数，不转成金额。Portal 站点及账户的两个窗口不再返回成本，不增加内部 CNY 字段；已核本仓客户端类型、测试夹具和签名读契约，总控只读核对六外仓未见这些字段消费。滚动窗、空集、调用与 Token 计数、按月营收及旧快照读取不变。隔离 SQLite／私有 PostgreSQL 定向 154 项（含 Economics 集成测试原断言经私有库执行）通过；Stats 全契约的五个缓冲投影红项在未改基线同样可复现，不放宽断言。未改报价、预算、计量写方或环境。

**P2b：运行诊断与单次结果只给人民币凭证。** 健康窗口、告警与最近调用删除旧美元金额、单位和定价完整性字段及其专用子查询；固定 1 USD 诊断提示删除，不换成 1 元（不是预算拦截）。失败、延迟、备用告警仍在。运行汇总保留缓存估价模式和上下文预检证据，删除 USD 合计与成功均价；遥测组只按运行数、调用数和组名排序，计量事件数照计而金额只取 `provider_cost_cny`。签名运行结果不再同时给旧 `cost`；权限、失败／重试证据和旧缺快照数不变。六外仓源码只读核对未见字段消费者；Addon 仍调用结果接口但不解读这些成本字段。未改报价、真实预算或计量写方。

**P2c：目录与托管元数据不再平层透出美元旧价。** 目录列表／详情及别名、签名托管画像／实例与 Admin 托管实例只保留 `text_price_cny` 和画像的 `pricing_cny`；嵌套费率、单位、已知零、缺价／部分覆盖以及报价来源脱敏不变。独立非文本画像不借用文本价格。CLI、前端与六外仓当前源码未见所删字段消费。保留数据库旧报价、历史、运行候选内部取价及所有接纳拦截；不把显示收口当成原生运行已启用。改前两种数据库与目录／Stats 契约 4 红，修后定向见总表。

**P2d：原生文本预算只认服务设置。** 静态接纳预检、隔离预占和 Admin 运行限额只认已启用的 `provider_account_spend_budget.providers[运行 provider_id]` 显式有效日／月人民币额度，共用现有校验。连接 `config_json`／`metadata_json.spend_budget` 不再提供 CNY 限额，无配置时预占也不查连接；连接别名不是预算键。保留残留标记和日月历史回执用于提示缺配置与阻止旧表单覆盖；旧派发遇实际读取的 CNY 标记仍拒绝，正常显式 USD 优先及旧路径不变。隔离验证前后见总表。没有改数据、额度或原生写入／接纳／worker 的硬停。

**P2e：原预算 PATCH 只写人民币限额。** 服务设置沿用单入口、鉴权与幂等，在原行锁内比较读回修订号并保存准确运行 ID 的日／月 CNY 限额；不能停用、遗漏已存范围、覆盖不可核对的设置容器、换单位或改变 CNY 计数器账户范围。前端旧额度不带入草稿，冲突保草稿而不重新提交。删旧美元写契约、兜底及宽松选项的表单和投影；内部只保留已存旧无价预留供未切换路径读，不新写此金额。已有旧保护、历史回执、原生硬停和套餐／积分未动。开发期若遇无法核对的已有预算键，明确拒绝，不暗删或自动转换；不把本地写方验证当成环境已启用。

**P2f：可信文本报价只写目录模型。** 不增加页面、数据表或开关。沿用 Provider Admin 内部写鉴权与幂等键，`PUT /internal/admin/v1/provider-connections/{connection_id}/text-price` 只接受精确的 `model_id`、`instance_id`、`endpoint_variant`、`expected_connection_updated_at`（连接列表的 `updated_at`）、`expected_model_revision`（目录模型详情的 `revision`），以及 `unit=per_million_tokens_cny`、数字 `price_input`／`price_output`、可选 `price_cache_read`／`price_cache_write`。每百万 token 的费率各须为 0 至 100 万元、最多三位小数；显式零有效。授权操作方核实价格，Cloud 不联网核价；缺必需费率、旧币种、错身份、陈旧请求不写入。锁内核对唯一启用的执行连接、唯一文本协议、模型准入和现行文本验证；服务端写报价修订与路由证明，不出站、不回填旧价。普通刷新仍可刷新未定价的范围，碰到已标价范围明确拒绝，不从上游抄价或重置本地价。旧合成数据无绑定不作为可结算报价，不迁移、不找旧值；已冻结请求只用当次报价及证明。保存本身不触发任务或出站。

**B3：按张报价不授权派发。** 复用 P2f 的连接、实例、协议、双修订与鉴权字段。因 `/text-price` 严格要求输入／输出费率，图片只用同级 `PUT /internal/admin/v1/provider-connections/{connection_id}/image-price`，传 `unit=per_image_cny` 和数字 `price_per_image`，共用 `CatalogService.write_model_price_cny` 的锁、资格检查、审计和修订。只接受 `image_generation` 的唯一 `image_generations` 实例。`CatalogModel.raw_json.image_price_cny` 的来源 `operator_image_price_cny`、修订和 `image_dispatch_fingerprint(instance, route)` 均由服务端给出。目录和实例只展示单价、单位、状态及是否免费；`ready` 仅说明存储格式有效，不证明当前可发。托管单张生成由 `ProviderBudgetService.validate_image_route` 核对实际适配器、当前路由与冻结证明，再用原 `execute_candidate_chain` 预占与结算。只有确认未发才释放；超时和矛盾为未知。按张费用来源为 `operator_per_image`，型号依据为 `reported` 或已核验直连且零价的 `direct_request`，不能把适配器显示名当回显。探测与写价共用 `capability_route_fingerprint`；旧证明不匹配须另行授权验证，可能需真实请求，写价绝不自动探测。

**P2g：WordPress 托管主文本只走人民币。** 签名 Connector 的 `wp-ai.short-text` 文本是范围入口，不用价格标记选币种。内联和 worker 共用冻结候选与显式日月限额校验，真实连接、已选模型和实际适配器身份须一致；全有效候选均有绑定报价才接纳。队列不重选或退回 USD；运行时实际额度仍由预占原子判断。`run_id` 连接日月回执、调用、唯一 `cost_cny` 和签名结果。一个模型只存一条路线绑定报价：同模型两个不同实例不能共享报价；用可独立核价的主备，否则拒绝。未修改实际设置或部署。

**P2h：同绑定的托管文本复用同一人民币链。** `runtime_candidate_source_profile_id` 是绑定归属的唯一规则。`text.ai` 承接普通文本／Toolbox Smart Ask；Addon `editorial_notes` 实际走 `wp-ai.classification`；Toolbox `review-article` 才走 `wp-ai.editorial`，且继续只允许内联、`no_store`、零重试、无备用。缺报价或 CNY 日月配置不接纳；worker 不丢弃冻结报价或回落 USD。`vision.ai` 共享候选而不共享计价，带标报价仍拦；其他非文本与暂停边界不变。

**P2i 来源切换前提：** 当前旧费率不标币种，图片三源共用费率。需核实每查询、每页或每源的人民币费率与明确免费证据，同时覆盖自动搜索、Tavily 换 key、Reader 增强／试跑及图片 fast_first 已发未收回。逐次复用日月凭证，替换旧归集而不叠加，不按页或源新增用户积分，不借用文本 token 报价。

**还会写什么：**

- **未切换文本／共享视觉用途：** 除上述 WordPress 主链外，无原生标记的文本候选仍可走 `claim_for_dispatch` 的旧 USD 日／月预算与适配器估价（含 DeepSeek 兜底）；普通调用可写 `provider_call_records.cost`，商业计量对符合条件的 USD 成本写 `cost` 及固化的 `cost_cny`，读取 `commercial_accounting_fx`。应从共用链切断旧新写入的交叉，不能同时走两条账。共享 `vision.ai` 的路由候选可以携带文本报价标记；报价标记不等于结算资格，`_native_route` 要求 `execution_kind == "text"`，当前 `vision` 未接入原生结算。独立视觉、图片生成／编辑和图像证据不继承文本报价。06m 已在选定候选时拦截带标记的图片提示翻译／规划（分别停止生成、沿用规则回退），仅无标记候选仍可走旧直调；06n 在专用图像上下文证据的接纳与 worker 路径拒绝标记。三者均未接入原生文本结算。
- **搜索／Reader／图片来源：** 主搜索按查询、Reader 按页、图片检索按来源调用，仍用旧固定费／保守 USD 预占。主搜索的一次逻辑查询不等于只有一次供应商尝试；增强页费仍可并入旧查询计量，图片逐源预占也不等于逐源扣用户积分。显式无价、默认零或未取回的结果不能作免费证明；不把这些单位换成文本 token，也不在切换时重复补记费用。
- **向量／试跑／探测：** Site Knowledge 嵌入与向量固定槽仍接旧预算；一条父 run 可有多次真实请求，显式可证的免费后端与外部无价不能合并。Admin 模型试跑已删独立 USD 估价，但允许的旧试跑、搜索／Reader 试跑和能力探测仍可走旧预算；探测并非都经正常商业计量。需逐一确认仍要出站的直调入口，不从用户账倒推其供应商占用。Advisor 新诊断、文章音频生成及其他[已暂停入口](../reversible-feature-pauses-v1.md)只保留代码或历史读，不以此次迁移恢复。
- **设置与快照：** 旧 USD 预算已无 Admin 写入口；FX 设置仍供未切换旧计量使用。P1 后新生成快照只用已存人民币凭证，不附当前 FX。既有 USD、固化人民币和历史快照仍按原义读，不从当前 FX 补价；旧读字段的移除见第 47 节和本节 P2a–c。

**06j 账单验证（基线 `8245ea6e`）：** SQLite／私有 PostgreSQL 各七组，用合成用量走真实原生预占、结算、商业仓库、快照重建及对账，无供应商调用；主控另以签名 WordPress 内联／队列和 MockTransport 在私有 PostgreSQL 验证 22 组。

- 一个命中缓存 token 结算 ¥0.00000004，预算回执、金额事件和账本汇总均保留。取整在快照投影：`snapshot_compat` 总计和独立家族 `breakdown` 都只留六位，均记 0；与旧固化金额合计时账本 ¥0.00196604、快照 ¥0.001966。对账又把双方先取六位、只比总项，因此两例都是 `in_sync=true`、人民币差额 0，不能证明九位金额或家族相符。独立对照的 ¥0.000000501 则被旧快照进位到 ¥0.000001。账本仍区分已知零、已发但无可信用量和旧缺快照；缺完整报价在预占前拒绝，没有账本事实。不能凭旧快照的零判断免费。重复、归属冲突和异币种差别仅有 06i 合成边界对照，不是实际账单异常。
- 隔离 FX 从 7.2 改到 14.4 后，已固化的 USD／CNY 事件、旧缺快照、已存快照读数不变。**重建不是读操作**：它按同一快照 ID 覆盖当前账期，金额仍来自已存事件，但 `breakdown.accounting_fx` 被换成当前版本；重建另一个账期未改前期快照。历史事件不补算，旧快照及其 FX 凭据不能靠批量重建来迁移。

**06k 等价收口（基线 `66a2f485`）：** 站点、订阅、账户和快照总计都由 `_aggregate_meter_events` 组合，账务算法每次只调用一次，不再先累加一个会被覆盖的 `cost_cny`。原字段顺序、快照 `snapshot_compat`、家族明细、对账和 FX 不变。八种隔离账本的四个入口及对账共 40 份改前后响应（除生成时间）和 SQL 语句逐项相同，覆盖重复／错归属／错单位、微额、零、无样本和旧缺快照。SQLite／私有 PostgreSQL 定向 121 项、订阅／额度／快照 API 6 项通过，未改计价口径或放开入口。

**06l 旧派发单位边界（基线 `2d6185ab`）：** 启用预算时，旧解析沿当前供应商设置 → 同 ID 连接 `metadata.spend_budget` → `config.spend_budget`，只核对实际读到的值。原生／混币标记（包括损坏非对象中可识别的标记）不得跳过再读 USD，也不按无预算放行；沿用不可重试、不可转候选备用的 `provider.budget_configuration_missing`。有效显式 USD 优先、未读取的覆盖、无关厂家、无标记测试账户及禁用策略不变，不扫连接或账表、不改读模型。私有 PostgreSQL 签名 WordPress 内联／队列 MockTransport 28 项从 14 红到全绿，被拒无出站、调用、预算预占或金额；仓内优先级 14 项从 8 红到全绿。预算仍在商业接纳后检查：被拒的合成运行仍有原 `runs` 接纳积分，无 token 扣减；未改变真实接纳政策、旧回执或原生硬停。

**06m 图片提示文本直调（基线 `9ca3033c`）：** 翻译／来源提示规划既不参与原生结算，也不得把带 CNY 标记的候选按裸 USD 发出。共用 `_resolve_image_prompt_planner_candidate` 在首选或旧 profile 选定后一次拒绝（含零价、空／损坏标记），不换候选绕过。必需翻译沿用不可用错误并停止生图；规划沿用规则候选回退。两处请求的身份与四项旧价由 `_image_prompt_text_request` 一处构造，原 payload、超时、预算、重放及翻译重试不变。SQLite 真实路由／适配器 MockTransport 原 16 组有 12 组误发；扩至两个 profile 的 32 组全过，被拒无出站、调用、预算预占或金额，纯旧请求和金额不变。未开启原生路径或改变积分政策。

**06n 图像上下文证据（基线 `741c1ff8`）：** 专用 `vision.ai` 在原有幂等查验之后、接纳／材料保留／入队之前拒绝带文本报价标记的候选；已排队任务先尊重取消，直接检查快照标记（包括无法还原的值），缺旧快照时仅按原视觉路由解析并拒绝带标结果。无标记已冻结快照保持原义，不用现价覆盖；旧哈希、重放及冲突不变。SQLite／私有 PostgreSQL 签名对照 24 项从 18 红到全绿，另 14 项核对损坏／缺失快照、旧已冻结及重放。拒绝无出站、调用、预占或金额；已接纳旧任务保留原 `runs` 事实。没有获得视觉 CNY 结算权。

**06o 探测共用派发（基线 `e3cef3c3`）：** 向量固定槽、图片交付和能力核证统一走 `model_capabilities/probes.py:execute_probe`，删除两个手写预占／结算和对应派发白名单。日／月预占先提交并关闭会话，单次 I/O 后按适配器结果独立结算一次；明确零与未知仍沿用旧规则，意外异常保留原预占。固定槽和图片交付沿用已选供应商／型号，不信任适配器别名。图片校验及连接核对在结算之后；保存时锁行比对创建时间与原验证输入；行不存在或证据变化时不覆盖，成功探测遇变化仍回 409。错误映射、健康证据、权限及旧计价不变。SQLite／私有 PostgreSQL 的 43 项有效模拟中 21 红转全绿，另有仓内 144 项回归及主控 Admin API 24 项对照。回退会重新引入旧路的未提交预占及图片结算回滚风险，无 schema 变化。没有启用原生计费，不承诺网络或进程崩溃后的自动结算。

**06p 探测身份只来自当次请求（基线 `320a5426`）：** 删除 Admin 能力路由、文本分段、向量及图片交付的独立 `budget_run`。`execute_probe` 用当次 `ProviderExecutionRequest` 构造唯一临时 `RunRecord`，只作原预算入参，不保存运行、不关联客户账户。现有预算键仍用相同 run／供应商／型号／重试身份，文本四段保留原独立后缀；预算不足不发后续请求，命中能力凭据不再探测。保留显式供应商键、原鉴权及无守卫本机探测语义；有守卫但缺数据库先拒绝。SQLite／私有 PostgreSQL 签名 Admin 24 组改前后结果逐项相同，覆盖预算阻断、混币、超时、无设置、输出拒绝、缓存及连接 ID 别名；06o 的 43 个有效场景复跑仍通过。未动正常运行或账务；回退仅恢复内部重复参数，不迁移数据。

**06q Token 单价与用量只配对一次（基线 `cd6f2880`）：** `estimate_token_cost` 用同一四项明细判定实际用到的单价是否缺失并计算金额，缓存读／写仅在各自缺价且有用量时使用已知普通输入价，显式零不回退。旧浮点加总顺序、CNY 精确校验、价目来源及模式优先级均不变。20,736 组浮点／精确／CNY 估算及另 152 组边界（含精确存储拒绝）改前后输出逐字相同。纯代码收敛，可独立回退，无数据或入口变更。

**06r 当期计量读方等价收口（基线 `752e75e6`）：** Admin 订阅与账户额度共用账户事件读取及 Python 订阅／截止筛选；无主订阅、不限条数、日期规范化及 ORM 可见性原样保留。站点轻读仍保留独立 SQL：必填条件不能改成可选过滤（非类型 `None` 对照中，原订阅条件是 `IS NULL`、空日期拒绝；可选构造会去掉过滤）。SQLite／私有 PostgreSQL 的 2 组读数及 SQL 逐字相同；另 12 组隔离普通续期对照：交界时同一事件 ID 进两个不同账期，双方旧对账均 `in_sync`，前后 1 微秒各只进一期。不是重复写、扣款或生产结论；未改变原闭区间。切换前另确认交界唯一归属、在途和迟到事件。无需数据回退。

**快照接管取证（06r，当时建议见下）：** 旧快照无可信版本，不能按时间、金额、币种或当期事件猜。主控的 8 组隔离对照（本期／过期、站点／指定订阅重建）中，迟到金额不改列表或对账所附的已存快照，但两条重建均可在同 ID 覆盖总额及 FX 说明，事件未重写。购买／激活、加额等隐式刷新也走同一写方；普通续期先切订阅窗口，不会自动产出计费快照。建议保护既有快照，到下一订阅期由首个生成入口写明新口径，不默默改旧行，也不先在同一期打开两份。新总计与家族必须先按整窗去重再归类，覆盖及九位对账随同一口径切换；不沿用旧 USD 容差，不给新快照贴当前 FX。当时未改重建、对账或写入；等待下一账期的方案已被当前开发期计划取代。

**旧迁移建议已被取代。** 06 阶段曾考虑等到下一订阅期、并行保留旧写方或等存量客户端退出；开发期不以这些条件阻塞代码单轨。仍须核在途重放、半成品、同一账期重建、全局去重和实际调用方。先完成本机受控替换，再按原授权机制决定环境启用；不得改标历史记录、清库或把不明报价视为零。

#### CNY-06a1：通用连接不拥有预算和原生报价（2026-12-16，仅本机）

- **反例：** `d1472948` 的通用 POST 可从 `config`／`metadata` 写预算，包括混币及坏值；旧 PATCH 省略会擦掉已有 `spend_budget` 与 `model_metadata_overrides[model].text_price_cny`，DELETE 也能删除带标记连接。仅保护原键仍不够：短名、目录长名和前后空白的覆盖可让适配器读出替换的旧 `88/99`；第 100 项边界也能改变所读的覆盖集合。
- **收口：** 限额由预算入口管理；通用 POST、PATCH 和内部 upsert 不可新增、变更或搬移这两个字段。已有证据按存在保护（包含空、坏值及旧 USD 预算）；旧表单省略或原样回显时始终保留数据库原值及位置。有原生报价标记的连接暂时冻结整张型号覆盖表，防不同别名、排序或截断绕过，不复制适配器逻辑；已报价型号选择及连接身份不得移交。正常无标记编辑／删除、保护行同身份编辑和停用、原权限、预检及版本检查维持。保护冲突在行锁内拒绝、不写连接，也不触发上游目录请求。没有新增 CNY 报价或预算保存路径。
- **紧随小批：** 总控隔离实证，旧通用 POST 占用 `site_knowledge_vector_siliconflow` 或 `site_knowledge_vector_zilliz` 后，两个专用 PUT 均能整写擦掉预算／报价标记；直接预置旧预算或坏报价亦可复现（`vector06.log`）。专用实现本批未改，下一小批针对这两个固定槽复用保护，不做横向框架。其他后续步骤按本节顺序，不把这次局部修复当作全写方切换。
- **验证：** 旧代码的预算注入用例及首版只护原键的 4 个别名／截断用例先红。最终隔离 SQLite 定向 179 项通过，其中 `check:changed` 本批 36 项与 Ruff、定向 mypy、发布策略检查通过。私有 PostgreSQL 18.4 验证旧编辑等锁后保留刚提交的预算、同版本 DELETE 等锁后拒删刚入库的报价标记；总控另验 PATCH、upsert、换身份和 DELETE 四组等锁。仅合成数据，未接共享环境或外呼；回退本提交会重开通用写旁路，不需要数据迁移。

#### CNY-06a1v：两个向量固定槽不得整写覆盖存量成本标记（2026-12-16，仅本机）

- **反例与修正：** `8f24098d` 已堵通用预算写入，但两个既有向量 PUT 仍能覆盖固定 ID 上预置的旧日月预算、坏预算或报价标记。专用保存与通用连接共用存在判断，不解释标记的币种或金额。最初读到标记时在解密／探测之前返回 `409 site_knowledge_vector_profile.cost_evidence_protected`；探测期间出现标记则在同一保存事务锁行重检，拒绝整写并保留原行。探测已发生时，这个拒绝不撤销已经发生的外部操作。无标记时保留原权限、验证、失败、索引生命周期和保存行为，不改向量价格、真实配置或任何派发开关。
- **验证：** 16 个 API 对照在 `8f24098d` 先失败、修后通过，覆盖两槽在探测前拒绝旧 USD／CNY、空和坏证据（不解密、无预算记录），以及探测期间向原有或新建行写入标记后保留整行。扩围隔离 SQLite 83 项通过，覆盖原向量验证与索引、通用连接保护及派发契约；`check:changed` 的 19 项 API 回归及静态门禁通过。私有 PostgreSQL 18.4 两槽均观察到真实锁等待，证据提交后返回 409、整行不变。接下来仅核对既有 embedding 探测的尝试身份；目录和模型试跑另批。

#### CNY-06a1p：每次 embedding 验证使用自己的预算尝试 ID（2026-12-16，仅本机）

- **反例：** 两次合法 PUT 即使用不同授权幂等键，探测的固定 `run_id` 也会重放同一日、月预算凭据。隔离账本中单次估算／实耗均为 USD 0.01，日限额 0.015 时两次仍探测成功，日、月各只记一次；跨日仍复用旧日凭据。真正重复的授权幂等键原本就被拒绝。
- **修正与验证：** 每次进入既有 embedding 探测生成一个 UUID 尝试 ID，预算记录直接复用请求 `run_id`，不改认证幂等、旧估算／结算算法或旧数据。同一授权键仍 409 不探测；不同键额度内各结一次，日超限时第二次不探测，新 UTC 日产生新日记录、同月仍累计且月超限也不探测。真实内部 API、合成费用和模拟适配器的 5 个场景先有 4 红，修后全绿；SQLite 扩围 88 项通过，`check:changed` 的 24 项 API 回归及静态门禁通过。该修复不恢复或新增 USD 写入口，后续共用派发须保留单次身份；未调用真实供应商。

#### CNY-06a2：普通目录发布不接收或覆盖原生报价（2026-12-16，仅本机）

- **反例：** `6292e7d6` 的 Admin 连接 `/test` 发布与普通刷新均可使已存人民币报价标记消失（含坏标记、无实例、部分或空目录）；某些隔离样本原本被 503 拦住，刷新后却进入旧 USD／FX 链。全局模型或实例主键冲突还可从另一个供应商抢走原目标。标准 OpenAI 适配器原本已过滤上游 marker；合成适配器直接将 marker 塞入发布对象时，原共同写口仍会接受，两者不能混为线上事实。
- **收口：** 两入口在同一发布事务、任何目录写入前核对实际供应商身份及整批影响范围（供应商、被换下的型号、传入全局型号／实例 ID，包含无实例型号）。存量目录或相关连接的原生标记按存在保护，不解析、不重贴、不按名称或参考价猜迁移；无法安全覆盖、身份不符或输入直接携带原生标记时整批 409，保留原目录、绑定及版本。未标记或不相干厂商仍可正常发布、删除下架型号；连接列表同批只读一次，启用过滤仍用于原默认绑定算法。专用上游失败在内部刷新返回脱敏 502，既有 best-effort 仅消化专用上游异常，不能掩盖内部失败。Admin 预览与其他探测不变。
- **验证与退出：** 新 API 对照在基线 21 红／1 绿，修后连补漏 27 项通过，覆盖两个入口、空／部分、坏标记、全局碰撞、异厂商、非相关坏连接和回滚。隔离 SQLite／私有 PostgreSQL 扩围 212 项通过；另在 PostgreSQL 实测碰撞发布等锁后看到刚提交的标记，拒绝且版本和原实例归属不变。旧的离线报价测试改为 SQLite／PG 已存夹具，无运行时绕过参数。待另行授权且受控发布能证明运营出处、准确的连接／模型身份、同事务替换或明确撤销并保留历史及旧请求快照，再用其替换这段临时冻结；普通刷新仍不得采信上游原生价。回退本提交会重开目录旁路，不需要数据迁移；本批未开新报价、试跑或派发。

#### CNY-06a3：Admin 单模型试跑删除独立 USD 估价（2026-12-16，仅本机）

- **删掉的旁路：** 单模型试跑不再调用 `model_test_cost`，删除独立 reference/catalog/provider-reported USD 估价器、`cost.amount_usd`／`basis` 回包及 ModelTestDialog 的费用、依据和 USD 展示；仍保留型号身份、供应商返回型号、输出、耗时、输入／输出／推理 Token、截断、试跑 ID、失败／重试、权限、草稿、脱敏和真实收费提醒。目录参考资料、通用 `model_references`、适配器执行结果中的既有内部 usage 计算及其他页面的 `format-usd` 仍有各自消费者，不在本批删除。
- **未切换期的保护：** 试跑前复用现有原生证据判定：当前目录 `text_price_cny`、当前实际 provider 身份下连接 config／metadata 的报价标记、当前 provider 的预算标记，以及旧预算解析会实际读取的连接。发现原生、混币、损坏或不完整 CNY 报价／预算时明确返回 `409 model_test.native_pricing_unavailable`，不构造 provider adapter、不发请求、不创建预算 claim／counter，也不把证据降级为旧 USD。无关 provider 的 CNY 证据不阻止当前纯 USD 旧试跑；连接 `connection_id` 旧回退路径、disabled 连接及 `providers` 损坏外壳仍按实际旧读取路径保护，非 dict 的 `spend_budget` 不视为缺失。
- **验证与边界：** `tests/api/test_admin_model_tests.py` 28 项通过（1 条既有 Starlette 弃用告警），相关后端窄回归共 166 项通过；覆盖目录／连接报价、当前 provider 与同 provider 连接、旧 connection-id 解析、混币／坏值／无关 provider、`providers=None`、CNY 根字段为 `None`、非 dict 预算容器及保护后的零请求／零 claim。主会话另提供隔离 Chromium 1056／1440 中英文 8 项对照，旧费用回包和新无 `cost` 回包均通过；这些是本机与独立复验，不代表 M4、人工验收、生产或真实供应商请求。
- **退出条件与回退：** 本批不新增 CNY 试跑估价器，不开放 CNY 保存、报价接纳、目录发布或真实派发，不改历史账、预算额度、套餐／积分、推理和外仓。旧历史审计／响应中的 USD 事实不重写，但新试跑响应不再展示旧 USD。回退本提交会恢复未保护的旧估价／试跑旁路，故在后续共用派发身份、实际出站上限、usage 与统一预算结算接通前，不得回退或开放真实入口；待 07 回归后再删除剩余活跃 USD／FX 兼容。

#### CNY-06b1：WebSearch 连接试跑使用独立预算尝试 ID（2026-12-16，仅本机隔离）

- **反例：** Admin WebSearch 连接试跑原先用 `provider-connection-test-{connection}-{int(now.timestamp())}` 作为 `RunRecord.run_id`。同一秒内不同授权键会共用预算 replay key；实际预算 claim 因而可能把不同试跑误当成同一次。
- **收口：** 每次已授权 WebSearch 连接试跑都生成 `uuid4` 后缀，预算 `RunRecord` 和实际 WebSearch 请求复用这一个 ID；保留既有前缀、授权、防重放、关闭预算和 provider 失败语义。预算超限错误继续明确为 `provider.budget_exceeded`，不新建预算器或改旧账。
- **验证：** 固定同一 UTC 秒的 Admin 隔离测试中，两次成功试跑各生成独立 ID，第三次在日／月上限拒绝且不出站；另以每次 `0.01`、日／月 `0.015` 的隔离 WebSearch 预算确认第二次被拦截、provider 仅调用一次。`tests/api/test_service_provider_routes.py` 定向用例和 `tests/domain/test_web_search_budget.py` 共 5 项通过（1 条既有 Starlette 弃用告警）。未调用真实供应商，未改真实额度或共享环境。
- **边界：** 本批只修 Admin WebSearch 试跑身份；WordPress `site_answer` 取证预算接线和 SiteKnowledge 同 run 多段向量尝试另批处理。回退本提交会恢复秒级 ID 并重新打开同秒重用风险，不应在后续共用派发前回退。
- **验证限制：** 私有 PostgreSQL 默认池的并发 `test_connection` 夹具曾在外层读取和 WebSearch probe 前会合，约 20 秒后得到 3 个 `network_error`、0 出站；释放外层事务后的隔离预算对照 5/5 通过。该现象记录为嵌套会话争用的测试环境限制，不作线上结论，本批不调池容量。

#### CNY-06b2：WordPress site_answer 取证复用父运行预算上下文（2026-12-16，仅本机隔离）

- **改前反例：** WordPress `site_answer` 的内联和队列 factual-evidence 路径在构造 `SiteKnowledgeService` 时没有传入 `budget_guard` 与 `budget_run`。因此 embedding 取证可绕过已有日／月预算守卫直接出站，且不产生对应预算 claim；普通 SiteKnowledge search／sync 的既有预算接线不受影响。
- **最小处置：** `RuntimeService._prepare_wordpress_operation_execution_input` 将既有 `ProviderBudgetService` guard 与当前真实父 `RunRecord` 传给 `WordPressOperationRuntime.apply_site_knowledge_reference`，再由 factual-evidence 内部传给同一 `SiteKnowledgeService`。不复制预算解析、金额估算器、策略或任务路由；内联与队列共用该准备路径，保留既有取证失败安全降级、错误码、脱敏和文本 provider 未出站语义。
- **本机验证：** 仓内内联／队列回归确认取证服务收到非空 guard，`budget_run.run_id` 与当前父运行一致，且取证失败时文本 provider 不出站；主会话另以隔离 SQLite、模拟 embedding provider 覆盖有命中／无命中、日月不足、strict 缺配置、预算关闭、provider 故障、重放及无存储路径；日／月不足和 strict 缺配置为 0 次向量／文本出站且无残留 claim，预算关闭命中为 1 次向量／文本出站但无 claim，provider 故障为 1 次向量／0 次文本出站并保留日／月两条保守 claim。未调用真实供应商。
- **边界与缺口：** 仅修复参数接线，不改变实际 CNY 写入、报价接纳、派发开关或推理策略；普通 search 路径不替代、不回退。`SiteKnowledgeService` 仍在同一 repository session 中 claim／reconcile，外层运行事务的提交时点和进程崩溃后的原子恢复未在本批验证，不能据此宣称崩溃安全。多段／多文档向量在同一父 run 下的尝试身份和单次预占仍由 CNY-06b3 处理。
- **回退：** 回退本提交会恢复 WordPress factual-evidence 绕过预算守卫的路径，不应在后续共用派发前回退或开放真实入口；不涉及迁移、历史账、真实额度或共享环境。
#### CNY-06b3：SiteKnowledge 多段 embedding 使用独立有界预算尝试身份（2026-12-16，仅本机隔离）

- **改前反例：** SiteKnowledge 的多个文本段、文档或媒体 embedding 都只带父 `run_id`，既有预算 replay key 还包含固定 `retry_count=0`，同一同步 run 的第二个真实向量请求可能复用第一笔日／月 claim；同 run 重放则可能再次出站。带最长合法 `run_id` 时，直接拼接长 ordinal 还会超过既有 `dispatch_key` 的 255 字符列。
- **最小处置：** `ProviderExecutionRequest` 增加可选 `budget_attempt_id`，不改 `retry_count`、父 `run_id` 或业务重试语义。SiteKnowledge 在每次 `sync`／`search` 操作开始把 ordinal 归零，后续请求用父 run 与 ordinal 生成标识，不包含文本内容。预算服务在没有后缀且旧 base 不超过 249 字符时保留旧 key（给 `:month` 留 6 字符），否则对完整组合生成稳定短键；CNY 原生键不变，不建第二套预算器。
- **重放与失败：** 预算回执显式带 `replayed`；SiteKnowledge 遇已有回执在 Provider 调用前抛出 `site_knowledge.embedding_budget_replayed`，不把旧回执当新派发许可，也不做内容缓存或索引恢复。日／月不足仍由既有 claim 预占拒绝；Provider 故障仍按既有 `actual_cost_usd=None` 保守结算，后续同尝试重放停止。
- **验证：** 仓内隔离 SQLite 覆盖最长 191 字符 run、同父 run 两个 embedding 的不同短身份、日／月上限第二次拒绝且只一次 Provider 出站、同 run 回执重放 0 次出站；`tests/domain/test_site_knowledge_budget_attempts.py` 与既有预算回归共 38 项通过，SiteKnowledge／运行 API 定向回归共 165 项通过。主会话对 `d10ab991` 独立复验：SQLite 签名队列、媒体、旧索引；私有 PostgreSQL 服务直调 19 组（跨期／并发、额度二次检查、长键、模拟像素）。旧 `5d2974cd` 回执重放 0 出站；两篇 82 段对应 164 条日／月 claim。未调用真实供应商。
- **契约边界：** 保留 refresh 逐篇替换、rebuild 清理、确定性 embedding、进度／额度及父 run／usage；本批不为崩溃安全提前提交半成品，也未验证进程崩溃后的原子恢复。文本派发身份、请求上限和 usage 另按 §48 后续处理。
- **回退：** 回退会使同一 run 的多段 embedding 重新共享旧 replay key，并恢复重放出站风险；在统一派发链验收前不应回退或开放真实入口。不涉及 schema、迁移、历史账、真实额度或共享环境。

#### CNY-06b4：SiteKnowledge 运行接线只改一处（2026-12-16，仅本机）

- 普通 sync／search／status、后台媒体投影、图片上下文、WordPress 取证统一经 [RuntimeService._site_knowledge_for_run](../../app/domain/runtime/service.py) 绑定 session、设置、适配器、真实父 run、预算守卫和用量回调。不再维护四份回调或在 WordPress 里拼装预算。仅普通同步传进度回调；同步及媒体投影保留账号与向量文档／媒体图片额度，其他入口不查这些额度。
- WordPress 仅在启用事实取证时取得服务，查找来源证据复用同一服务的 repository；普通 `text_generation` 不构造向量后端。保留取证失败／未就绪／无证据、脱敏、引证及 No Store 语义。预算身份、外层提交、路由、推理不变。
- 仓内回归钉住普通文本不初始化向量后端、取证共用同一 repository、签名同步才查询账户额度，并沿用进度、用量及索引对照。隔离 SQLite 的 `check:changed -- --base d10ab991` 通过（394 项，含 Ruff／mypy／发布策略），额外 113 项媒体投影、图片上下文、额度和预算回归通过。可单独回退本接线收敛而保留 06b1–3 修复；不需要迁移，不是共享环境或实付验证。

#### CNY-06c1：OpenAI 适配器不暗中重发（2026-12-16，仅本机）

- **反例与修正：** `6b9c7f16` 上，签名 WordPress `site_answer` 单主、零重试、不换备用，内联／队列模拟 Responses 连续拒绝 metadata、temperature 后成功，实际三包却只有一对日月预算 claim，记下的仅是末次用量；旧直接适配器最多可发四包。现在一次 `_execute_http` 只发首包并按原规则映射失败，也不会把一次坏响应变成后续执行的缓存配置。代价是兼容网关若拒绝首包必须显式调整，不再自动改包。
- **验证：** 签名 Chat Completions 单发断言在改前三例多发（`[0.2, 1]`），修后均只发 `[0.2]`。本机签名内联／队列另做 10 组 Responses 对照，模型首包均一次且各保留一对日月 claim；首包成功记录原用量，首包 400 明确失败且没有后续派发。适配器回归分别检查四类拒绝不重发、缓存拒绝不改变下一次请求、原 503 映射和图像协议。运行层显式重试、固定槽、探测和队列回归不变。定向六文件 557 项、适配器继承／Admin 试跑相邻三文件 76 项通过；`check:changed` 的 466 项是前者子集，另通过 Ruff、mypy、发布策略及 diff 检查。三个 pytest 调用各有一条既有 Starlette 弃用警告。
- **未接通：** HTTP 失败响应自带 usage 仍未保留（失败记录 `0` 不代表免费）；同厂同模型不同实例的旧预算身份在 06c2 修复；实际出站上限仍待后续。未改路由、推理、计价／结算、真实配置或 CNY 接纳；Mock 实验不证明真实扣费或崩溃下恰好一次。

#### CNY-06c2：已存预算回执不是再次派发许可（2026-12-16，仅本机）

- **反例：** `86fe9a97` 的同一家供应商、同模型主备实例复用一对日／月 claim。签名内联／队列的仓内 8 组里，同模型 4 组红：额度足够也只记一对，额度不足仍发备用。本机付费路径模拟每次预估 `0.00839`、日限 `0.012` 亦发生两次派发。私有 PostgreSQL 中同键三个直接执行均调用 Provider（成功及跨年超时两组）；旧的幂等预占回执本来就可重复读取，不能用它证明只发送一次。
- **只改一处许可：** 运行候选按已确定的顺序，每个 provider／model 的首实例保留旧 `run:provider:model:retry` 键，后续不同实例把身份放入 `budget_attempt_id`，复用现有有界完整键。同实例重复不变成新尝试；显式 `retry_count` 与父 run 不变。`reserve_legacy` 仅原子预占和返回回执，真正派发都经 `claim_for_dispatch`，旧回执（含 claimed、已结、未知或零）一律拒绝。本批核对运行候选、直接执行、向量／能力探测、站点知识、图像上下文、管理员试跑／连接探测、WebSearch 与仍暂停的 Advisor 接线；拒绝不重试、不换备用、不新记 Provider 调用、不结算旧 claim。WebSearch `auto` 不换厂，图像提示词不写虚假调用，SiteKnowledge 保留自己的错误码。关闭预算或宽松无配置时，只读检查既存回执；从未预占的调用没有新增去重行。
- **验证：** 上述签名 8 组与私有 PG 并发反例改后全绿；显式重试次数不同的 3 笔各发一次，幂等接口仍返回原日月 ID。隔离运行另对照 16 组 503／404 及 8 组站点取证输出不合格，日限不足不再出站，足额主备两次各有独立 claim。已预占仍未发、未知及已结回执、严格／宽松／关闭、WebSearch `auto` 与两个图像提示词入口均无重复出站或调用。原向量多段及历史键回归保留。`check:changed` 在私有 PostgreSQL 18.4 与 SQLite 跑 435 项（含 PG 13 项，无跳过），Ruff、mypy、发布策略与 diff 检查通过；向量／站点知识／试跑／搜索／暂停等相邻 11 文件 243 项通过。两轮各一条既有 Starlette 弃用警告。
- **边界与回退：** 无预算且无旧 claim 的并发不做去重；没有新付款幂等协议。不改变原提交边界：未提交或事务回滚后无法用消失的 claim 证明从未发送，不能据此保证崩溃恢复或外部恰好一次。未变更表、账、真实额度／配置或 CNY 守卫。单独回退代码即可，但会恢复旧重放空洞，也会使新短键失去备用隔离，所以有真实在途前不得把回退当安全重放手段；本批未发布。HTTP 失败 usage、真实出站上限和 CNY 切换继续后置。

#### CNY-06c3a：冻结候选绑定实际文本连接（2026-12-16，仅本机）

- **反例：** `0e5f75ca` 上，签名 WordPress 任务在 A 验证并入队后，同一个运行 provider 换成 B 可直接向 B 发送，重做资格验证不等于旧任务同意换目的地。反过来，库和任务都在 A，旧 worker 也可能继续向 B 发。合成重复启用连接还会让资格、名单和注册表各取不同连接；有来源的协议覆盖变更可先预占、记调用，随后才由适配器拒绝发包。本机证据不是生产配置或已发送数据的判断。
- **身份只定义一次：** [连接 route 规范化](../../app/adapters/providers/route_identity.py) 同时用于能力证据和适配器构造。新配置驱动的文本候选（含共享文本链的 `vision.ai`）复用文本能力指纹并加实例身份，非机密摘要仅存运行策略，不在公开候选或 resolve 返回。只读取一次当前启用执行源，将冻结身份和当前配置、实际适配器逐一核对，不重新选候选或重算价格，也不为每次重试扫目录。连接冲突、适配器陈旧、模型撤选、身份或协议不符，均不向任一槽发送；有冻结标记时还对照既有候选顺序，缺顺序、倒序和其他损坏不能借旧分支换路。运行期不一致终止为 `routing.text_route_changed`，发生在取证、模型预占、调用记录及 HTTP 前；保留正常运行接受／失败记录。连接显示名称、价格、无关模型及同配置凭据轮转不改变文本身份；旧 worker 若仍持被撤销的密钥，供应商认证可能失败，旧任务不会因此换目的地。保存的连接必须有可对照的明确地址；不会拿运行环境缺省地址当作同一目的地的证明。
- **兼容与撤销：** 没有真实连接的未绑定候选不新增身份推断；历史有候选但无新字段按原契约读取，不表示历史路线有证明。旧 worker 不能识别此字段，回退源码不会迁移运行记录，但也会失去本批保护；发布和回退前应统一接纳及 worker 版本，排空或明确审查仍可领取的任务。本批校验的是检查当时的三个来源，不在出站期间持锁、也不保证数据库与外呼原子。未打开任何 CNY 接纳／派发、未改已有报价、推理、预算、历史或重试策略；隔离 CNY 预算绑定、实际请求上限与失败 usage 继续后置。
- **定向证据：** 仓内签名请求、真实适配器注册表与 MockTransport 对照，初始 14 组在基线 12 红；增补双槽顺序后，倒序与丢顺序改前均出站，改后 0 出站、0 claim、0 调用，未改顺序仅首槽发送。其他隔离组覆盖长驻 worker、重做资格验证、无连接纯注入与历史队列，以及改名、同配置轮转等正例。总控独立复核 106 + 52 组签名对照与 16 组私有 PostgreSQL；已配置的离线测试替身只由单个显式 fixture helper 绑定，未放宽派发校验。`check:changed -- --base 0e5f75ca` 475 项通过（含本批签名对照 20 项，1 条既有 Starlette 弃用警告），Ruff、mypy、发布策略及 diff 检查通过；另有旧队列事务、连接注册表和路由选择 125 项通过，无跳过。

#### CNY-06c3b：隔离 CNY 双期回执绑定冻结协议和连接身份（2026-12-16）

- **反例：** `c0c5dd38` 在隔离夹具中会接纳缺协议、请求与快照协议冲突或缺失冻结证明；预占后同时换请求和快照协议，或仅换实例对应的连接摘要，仍可重放、释放或结算原回执。既有日／月锁防重复记账，不验证这些证据是否仍一致。本机合成错结可新增调用、计量和模拟积分，不是生产影响。
- **共用身份：** [`_native_identity`](../../app/domain/runtime/provider_budget.py) 仅接收唯一匹配的冻结实例、明确的文本协议和该实例的 06c3a 摘要。预占请求协议必须与快照逐字相符；复用既有兼容文本协议集合（Chat Completions、Responses、显式 Ollama），不承认 `chat` 占位、大小写替代、缺失或图片／向量协议。摘要属于已有私有策略，不新增哈希算法、表或 API。日／月回执 ID 使用的 `quote_tag` 同时绑定这一协议、连接摘要和原报价；派发键仍是 `run/provider/model/instance/retry`，换协议或摘要是同一尝试的冲突，不产生另一笔。
- **结算与边界：** 预占重放、释放（含重复）、首次及重复计量都核验原双期回执。结算只用已存冻结证据，不读现行目录、连接、限额或 FX，不重算历史；跨 UTC 日／月沿用原 scope。无关展示字段可变，显式重试仍为独立尝试，零、未知和旧 USD 延续原口径。旧隔离夹具若没有协议或摘要，不迁移、不伪造证明；其旧 CNY 回执不能据此重放／结算。回退仅回退源码并会恢复旧错配窗口，在途回执不能混用两版；没有线上 CNY 在途证明。该批不提供外部已发送证明，不开放任何真实 CNY 入口；实际出站参数上限、失败 usage、统一派发接入仍后置。
- **验证：** 仓内 13 个协议／证明回归先红后绿；另验证首次释放、释放重放、结算重放、同证据无关字段及私有 PostgreSQL 跨年三并发只保留一对回执。SQLite 对照 25 组（16 红转绿），私有 PostgreSQL 对照 26 组（基线 17 红转绿）。总控另从真实注册表＋MockTransport 的签名 WordPress 内联／队列取得两槽请求和冻结摘要，再在另一隔离库注入报价，64 组主备对照从 28 红转绿。定向 `check:changed -- --base c0c5dd38` 108 项、相邻扩围 486 项通过（两者有重叠，均无跳过，各 1 条既有 Starlette 弃用警告），Ruff、mypy 与 diff 检查通过。没有真实请求或账目。

#### CNY-06d1：隔离 CNY 文本共用一个输出上限（2026-12-16）

- **反例：** `57c1bc91` 的签名 WordPress 内联／队列可实际发送上限 `50`，上下文亦按 `50`，而隔离预算按 `1024`；仅给策略上限时也可在预占 `10` 后不向上游发送上限。别名冲突仍可预占，Ollama 另有 `512` 回落。这些是本机合成运行／模拟传输，不是生产或供应商实际输出。
- **同一请求：** `claim_native_text` 合并顶层、`params`、`policy` 的 `max_output_tokens`／`max_completion_tokens`／`max_tokens`。显式值只接受 `1..2147483647` 的整数（不含布尔值）；等值去重，有冲突或非法值直接拒绝，全部缺省才用 `1024`。保留非单份 `n` 或非空 `extra` 拦截。只复制和规范化请求选项，复用原上下文检查和原适配器：Responses 只发 `max_output_tokens`，Chat Completions 只发 `max_tokens`（显式提供 `max_completion_tokens` 则用该项），Ollama 由原适配器发 `options.num_predict`。同一上限进入上下文判断和日／月预占；只有首次回执带规范化的 `dispatch_request`，跨期重放沿用原 ID 且不交出请求。冲突、无效上限和超上下文不会留下预算预占记录。
- **验证：** 仓内新增隔离用例改前 16 失败／6 通过，改后原生预算／计量 95 项通过；真适配器经 MockTransport 验证三个协议仅发送对应上限、输入未被修改、日／月同额及跨年重放。`pnpm run check:changed -- --base 57c1bc91` 通过发行策略、Ruff、mypy 和 62 项定向测试（含私有 PostgreSQL）。旧预算、适配器、执行、候选绑定、WordPress 等扩围在私有 PostgreSQL 与隔离 SQLite 共 600 项通过，无跳过（1 条既有 Starlette 弃用警告）。总控独立 138 组改前 61 不符、改后全符；私有 PostgreSQL 三并发 18 组由 15 红转绿，含两期恰好 `¥0.000402`、低一格、跨年及超上下文无预占；117 组旧 USD 上界／请求包与基线逐项一致。
- **边界：** 不改业务事务、回执键、金额算法、旧 USD、非文本、推理或公开 WordPress 契约；没有迁移、真实接纳或 CNY 派发。可独立回退源码，但会恢复隔离链上限错配。模拟 HTTP 只证明发出的字段，不承诺供应商遵守上限。06d2 结构化 schema 输入估算、06e 失败用量及实际派发链切换另做。

#### CNY-06d2：文本输入估算计入一次有效输出 schema（2026-12-16）

- **反例：** `0897959c` 对带系统指令的同一合成 WordPress 短请求，Responses 无 schema 和约 8.5 KB 的大 schema 都估 16 输入 token，Chat Completions 都估 26。三协议 × 有／无系统指令 × 8 种载荷的 48 组离线对照中，24 组大 schema 被 512 上下文误放，另有 12 条优先级／大小对照断言失败。
- **唯一改动点：** [`estimate_provider_input_tokens`](../../app/adapters/providers/compatibility.py) 按现有 `params` 优先合并规则，只对文本协议的有效 `response_format` 中实际 schema 对象复用原 JSON 和文本估算，和工具一起累加。Responses 同时识别既有平铺形式；同一请求的元数据副本、普通 JSON 标志和被覆盖的顶层 schema 都不计。非文本不变，三个现有文本协议不再各自维护一份名单。
- **影响：** 共享文本上下文会在出站前拒绝先前漏算而放行的超长 schema；隔离 CNY 无窗口仍计 schema，有窗口复用同一估算，按最高普通／缓存输入价预占。合成 610 输入＋50 输出，676 上下文（含 16 裕量）恰好通过，日／月各占 `¥0.002840`；少一窗口 token 拒绝，隔离 CNY 外层提交后无 claim 或 counter。旧 USD 保留先预占、后上下文预检的次序，拒绝 HTTP 不等于没有诊断记录或旧保守占用。估算不是实耗或账单，不改旧 USD 金额、历史账、请求包、输出契约、推理或真实入口。无迁移；回退本提交会恢复 schema 漏算，后续失败用量仍归 06e。
- **验证：** 仓内 10 项定向用例从 7 红／3 绿转为全绿，含隔离 SQLite 和私有 PostgreSQL；三协议 48 组对照改后无失败，Responses 有系统指令的输入估算为 16（无 schema）、47（小 schema）、2272（大 schema）。总控独立复验三协议 48 组及签名 WordPress 两协议内联／队列共 16 组，4 组大 schema／512 窗口由出站转为零 HTTP；对应旧 USD 路径仍各有 1 条 `context_overflow` 诊断及原日／月各 `0.01` 的合成保守占用，隔离 CNY 无预占。`pnpm run check:changed -- --base 0897959c` 通过发行策略、Ruff、mypy 及 94 项定向测试。适配器、签名 WordPress、运行、原生预算／计量等扩围 660 项通过、无跳过（1 条既有 Starlette 弃用警告），与窄门禁有重叠。模拟请求不外呼或付费。

#### CNY-06e1：同一次文本响应共用可信用量证据（2026-12-16）

- **反例：** `211576f9` 在 HTTP 400／429／503 丢弃完整 usage，JSON 非对象错误体可抛 `AttributeError`；缺输入／输出、非法数值和缓存超过总输入可被旧正常化补成貌似完整的计数。仅有 `error.type`／`code` 或 `usage` 的 JSON 错误还会把整包作异常消息。364 组模拟适配器对照中基线 159 条不符，包含重复形态，不是 159 个独立缺陷。
- **单点取证：** Chat Completions、Responses、显式 Ollama 共用 [`read_openai_usage`](../../app/adapters/providers/compatibility.py)；沿用原字段与缓存分组，不再从缺半边、非法或矛盾的计数推断可定价用量。显式两边都必须为非负整数（不含布尔、不得超 DB 整数容量），两边全零仍未知；明确零输出但有输入是有效证据。已有 `total_tokens`、缓存读／写与剩余输入、扁平／嵌套别名必须相符，推理 token 只能是输出子集。HTTP 失败和 2xx 的无效终态与成功共用可选的类型化 `reported_usage`，只带计数，不含金额、正文或任意元数据。
- **错误与账务边界：** 错误体只解码一次，保留受限的标准错误消息、状态和类别；成功解码的 JSON 没有已识别消息时只用 `http <status>`，不回显整包，也不改变状态、重试或主备判定。既有非 JSON 短错误文本仍按原限长处理；Anthropic 自有协议复用错误解码但不产生这份用量证据，图像／向量／视觉也不产生。`reported_usage` 不进入旧 USD/FX、公开结果、积分或商业计量，旧结果及错误的计数、金额和预算结算保持原口径（包括旧 503 保守占用）；旧投影不是可信计费证据。06e2 再接隔离结算，不开放真实 CNY。可独立回退源码，无迁移；回退会恢复失败丢用量、坏 JSON 错误体和回显风险。
- **验证：** 364 组 MockTransport 对照从 159 不符转为全符。总控另独立通过 212 组适配器执行、36 组签名 WordPress 对照，182＋32 组旧路径可比项不变。`pnpm run check:changed -- --base 211576f9` 通过发行策略、Ruff、mypy、435 项测试；扩围含私有 PostgreSQL 共 764 项无跳过（各 1 条既有 Starlette 弃用警告）。签名 WordPress 内联／队列、同／不同模型主备和限额双侧 8 组，在基线和改后均保持一次 503、原重试／备用、日／月两条旧 USD 预占按 `0.01` 保守结算；失败行仍为 0 token／0 成本且无 `cost`／`cost_cny` 事件。只用本机隔离数据和模拟响应，不是供应商用量或实费验证。

#### CNY-06e2：隔离原生结算仅用当次适配器的可信用量（2026-12-16）

- **反例：** 在 `1fd983ae` 的私有 PostgreSQL，隔离入口可把 `usage=None` 和旧命令的 `1000/100` token 同时接收，写出 token 计量和一笔合成积分；外部 `usage_context` 还能覆盖真实供应商、型号、错误码，插入伪造推理数和原始文本。两组均失败；不是线上已接入的路径。
- **单一入口：** [`record_native_text_call`](../../app/domain/runtime/provider_execution.py) 由实际候选、重试标识、已有日／月回执和适配器结果／异常生成原调用命令，不接受另一份命令、用量或字典。只读取 `reported_usage` 的合法输入、输出、缓存和推理；不读取适配器旧 `cost`、原始响应、旧 token 字段或错误上下文供计量。首次结算必须有新鲜回执及其匹配 run／site／实例、型号、文本协议和重试的规范请求；无请求的重放回执只能读取已结结果。先锁定原双期记录再核首次，拒绝后外层提交仍保留原预占，不写调用或计量。预占、释放、结算共用同一重试序号校验，只接受可落库的非负 32 位整数（布尔值与浮点值不占用额度）。原日／月 ID、连接证明、报价、账期、锁序和保存点保持；下游拒绝输出只保留错误码，不改用量。只用原报价和现有结算器，成功、4xx／5xx、无效终态及确有用量的失败均按已报告用量处理。
- **未知、重放与权益：** 缺失、全零、计数超容量、缓存分组矛盾、推理超输出视为未知：保留占用，实际额空，只有调用诊断，无 token／金额事件和对应积分。明确零价可有真实 token 及零金额事件；已发超时结算为未知，不按未发释放，不能在已结算后补释放。重放返回已有调用，不追加金额、Token 或积分；显式重试独立。正常积分算法、旧 USD/FX 和旧账不变；未承诺适配器错误重试不重复外部执行或未提交事务具有崩溃安全。
- **验证：** 私有 PostgreSQL 经真正适配器及 MockTransport 走预占→调用→原计量事务，覆盖成功、被拒输出、无效终态、400／429／503、无用量、坏缓存、零价、明确零输出、超时、跨年、重放和显式重试。典型用量按冻结报价各期 `¥0.001820`，无 FX 读取；同次结果换序重交不增加调用、费用或积分。总控独立私有 PostgreSQL 的适配器→结算 46 组及并发等 13 项通过，并发现 7 组可伪造首次回执的反例。仓内首次回执缺失／错配 9 组由红转绿，已结结果仍可用无请求回执读取；总控补带首次回执保护的独立私有 PG 46＋20 组全绿。重试序号 5 组，四处误占用转为拒绝，无预算行。加回执检查前扩围 728 项通过；最终 `pnpm run check:changed -- --base 1fd983ae` 通过发行策略、Ruff、mypy 及 SQLite／私有 PostgreSQL 93 项（含原错配、回滚、并发、微额）。没有上线或供应商实费证明。可独立回退本源码与隔离用例，无迁移；回退会恢复隔离入口接收冲突证据的漏洞。下一步另行接共用真实入口及退出活跃 USD／FX，不在本批执行。

#### CNY-06f1：签名 WebSearch 共用预算接线，Tavily 失败不冒充空结果（2026-12-16）

- **反例：** `1fedfe4e`（直接搜索代码与 `1fd983ae` 一致）上，签名直接搜索漏传预算守卫、父 run 和 Session；日／月不足或 strict 缺配置仍出站，足额也没有 claim。Tavily 在状态校验前写入成功结果变量，终态 400／401／403／429／503 JSON 都可能变成成功空结果；503 后轮换的下一请求超时也会误读前一失败响应。合成签名与模拟上游证据，不是线上记录。
- **只接一次：** 直接与自动搜索经 RuntimeService 同一入口绑定原 Session、实际父 run 和原守卫；Admin 试跑保留自己的既有授权和接线。WebSearchService 仍唯一负责按候选预占／结算，运行层只记原商业调用证据，不二次结算。预算挡下的候选不写调用行、费用事件或供应商积分；已有运行受理事实不变。`auto` 仍按原候选顺序尝试其他合规厂商，不绕过已用回执阻断；同一签名幂等键新 nonce 只读原运行。足额、关闭与宽松策略仍按既有行为。Tavily 仅状态校验成功才采用响应；原状态映射、可轮换类别、隔离和密钥选择未改，真正成功的空结果仍是成功。
- **计量边界：** 预算单位仍是旧 USD。每个实际进入的搜索候选最多一个逻辑搜索日／月凭证；Tavily 的轮换可在该候选内产生多次 HTTP（如 429 后 200），不是逐 HTTP 授权或对账。未知上游失败按原规则保守占用（合成夹具日／月各保留 `0.01`，旧 `actual_cost` 也记该保守值），普通错误／成功仍走既有按查询配置估算。直接实际失败仍由原规则记录有用量的诊断调用及其商业计量，`auto` 的失败候选可留预算占用，但既有运行层只对返回的结果记调用，不补造逐候选计量或服务积分。未启用真实 CNY、未变更配置、积分规则或账务口径；不承诺外部发送与本地提交原子。独立回退无需迁移，但会恢复直接搜索预算绕过及 Tavily 假成功。
- **后续独立核对（本批未改）：** 模拟签名请求显示 Jina Reader 来源预览直接出站，不经过搜索守卫；可选增强在主搜索已结算之后才 GET，将页费并入主搜索调用成本。Admin Jina 试跑也是直接 GET，下一批单独核对授权和计量。图片检索 Unsplash／Pixabay／Pexels 三源均未接预算，`auto` 并发可把多源合成一条费用；`fast_first` 不代表只出站一次。勿把这些已知入口算作本批已覆盖。
- **验证：** 仓内签名回归的初始 17 组在基线 15 红，补 `auto` 耗尽后共 18 组全绿；用预占／结算、调用行、旧成本单双字段及积分事实复核。`pnpm run check:changed -- --base 1fedfe4e` 通过发布策略、Ruff、mypy 与 58 项 API 回归；WebSearch API／预算定向 63 项、相关运行／Admin 试跑／权益扩围 100 项通过；本机复用矩阵 72＋44 项通过，总控也独立复验，并在私有 PostgreSQL 跑六搜索源 30 项由红转绿（含预算仅够一次时第二笔被拒）。均为离线模拟，不是供应商账单。

#### CNY-06f2：Jina Reader 预览、增强和 Admin 探测共用按页预算入口（2026-12-16）

- **反例：** 06f1 前 source extraction preview、搜索结果的 Reader enhancement 和 Admin Jina probe 各自直接 GET；严格缺配置、日／月不足及已知每页费用高于余额仍可能出站，无 claim。页 2 也可能在页 1 已占用后继续旁路。合成 URL、MockTransport 与私有 PostgreSQL 证据，不是外部请求记录。
- **收口：** 新的内部 `JinaReader` 只复用已有 `ProviderBudgetService.claim_for_dispatch`／`reconcile`，统一来源身份 `jina_reader/url-reader/cloud-managed` 与一次 GET、一页一对日／月回执；同父运行用稳定页序区分不同页，Admin 探测仍使用独立授权试跑 run。预算拒绝发生在 GET 前，增强预算不足只降级搜索结果且不换页绕过；预览／探测则明确失败。成功（含空页）按已知页价结算，超时、HTTP 失败、超大响应和未知页价保留保守占用；每页只结一次，重放不增加 GET 或回执。Reader 原有 URL 校验、脱敏、响应大小、预览解析和权限保持。
- **金额边界：** 沿用现有 Jina 每页 Settings 单价作为旧 USD 预算的内部最低费；为 0 或未报价时仍使用既有 `conservative_unpriced_cost_usd`，不把请求参数变成价格、不新增配置或 FX，不改用户计量。搜索主体的查询费用仍只在搜索服务一次记录，页费只作为同一搜索调用的结果成本投影并由各页预算单独约束；未开放 CNY。
- **验证：** 私有 PostgreSQL 按页预览／增强／探测 45 组、Admin 28 组、重放／并发／零价 14 组及域／签名 24 组通过；仓内 Reader／预览 22 项、Jina 与 WebSearch 组合 73 项通过。总控独立复验上述 45＋28＋14＋24 组。均为本机隔离 Mock，不代表真实供应商收费；图片检索三源预算仍待 06f3。

#### CNY-06f2b：WebSearch 固定查询费与零价保守结算（2026-12-16）

- **反例：** 06f1 的查询费 `0.03` 仍能通过 `0.015` 日／月预算；06f2 已接正费下界，但默认查询费 `0` 成功，或携带零估价的非 `provider.*` 失败，仍把 `0.01` 预占释放，第二个独立 run 可以再发。
- **收口：** `_BaseWebSearchProvider.query_cost` 统一归一化的查询费，供旧 USD 预占下界和原商业用量。结算时零价交由既有 `amount=None` 保留原占用，正价低于保守预占则如实结算；不改商业用量、重复处理、自动选源或失败政策。固定费仅供旧无价预算，不增加配置、换汇或 CNY 接入。
- **验证：** 基线零价第二笔出站回归转绿，含成功／非供应商分类失败，商业估价仍 `0`、预算旧实际额各 `0.01`，无第二对回执。`check:changed`、WebSearch API／预算共 77 项通过；私有 PostgreSQL 六源下界／零价／足额 18 组见本批验证。仅隔离 Mock，不是供应商账单。


#### CNY-06f3：图片检索按实际提交的来源分别预算（2026-12-16）

- **反例：** `7fe9654a` 的签名图片检索中，Unsplash／Pixabay／Pexels 单源，以及 `parallel`／`fast_first`，都能在严格缺配置或价格高于预算时 GET，无预占。`fast_first` 实际可发三个 GET，却只采用一个来源；之前不能以聚合调用证明哪几笔有预算。仅本机隔离合成结果。
- **接线和重放：** 只解析一次待发来源，沿现有选择和稳定来源顺序，在父 run 的请求线程取得原守卫的日／月许可，之后才向线程池提交已通过的提供商。显式选中缺凭据的来源沿用原缺 key 错误，在预占前结束。部分预算不足就只用可发来源；全拒绝没有图片调用、旧金额或供应商积分，原运行受理不变。组检查用父 run 和完整三源集合的已有回执，在同一事务串行化；即使改选另一来源或关闭预算，也不会凭同一个已有回执的 run 再发。预算关闭或宽松且确无回执时仍按原行为运行，不额外写去重表。预算 Session 不跨线程、不为预占提前提交。
- **结算与结果：** 已知固定查询费参与原无价预占下界；已完成的成功正费按实际配置值结算，缺价、0、异常、未取回或可能在途保留旧保守占用。主线程一次结各源，包含 `fast_first` 同一批已完成但未选入结果的来源；不等待慢源，不把取消或未取回当免费。显式 `complete` 收集已获准的多源结果，未给模式仍遵循配置，`fast_first` 不等慢源；候选过滤及显式关键词契约不变。若实际发送的源全失败，记录真实失败来源和错误，不拿未发送的预算拒绝当调用。预算按来源、商业仍按原逻辑搜索记录最多一个来源调用／积分，不制造额外用户扣费，也不声称与外部事务原子或崩溃安全。
- **验证：** 私有 PostgreSQL 三单源、`parallel`、`fast_first` 共 60 组，基线 50 红／10 绿，修后全绿；含关闭／宽松、缺配置、超限、固定高价、未知零、第二笔、部分放行、HTTP 失败、超时和低价，检查线程、旧币种、单结算与单商业调用。补充并发、换源、缺凭据及失败归因和显式 complete 后，三组私有 PostgreSQL／签名矩阵最终 102 项全绿（60＋32＋10）。`pnpm run check:changed -- --base 7fe9654a` 的 Ruff、mypy、发行策略和签名 API 28 项通过，覆盖同批完成未展示来源、全／部分拦截与重放。仅 Mock，未调用真实供应商。回退无需迁移，但会恢复既有图片来源预算旁路；未开放 CNY，后续隔离写入和真实接入另批。

#### CNY-06g1：隔离原生文本只由活结算单写（2026-12-16）

- **反例：** `ce333db0` 私有 PostgreSQL，普通调用命令手填人民币实价、零或未知四组均可绕过双期回执写入；直接商业计量用金额与任意、空、月期、未结或其他调用的日回执等组合，另有六组不符。旧接口删除后，不再接受两种独立输入；能手工构造同类型对象也不等于持有活结算。
- **单写：** `record_native_text_call` 将预算器在原双期锁和保存点内产生的原始 `NativeTextBudgetSettlement` 原样交给商业计量。同一事务、同一 Session、同一父 run／供应商／模型／实例／重试和可信输入输出数的首次结果只消费一次；不消费就退出会回滚原双期结算。复制、离开事务、未派释放、已结重放及手拼对象不能计量；已结回执仍只返回原调用。保留已有金额精度、已知零、未知与积分、旧 USD／FX 及历史存证。不加表、不重估报价，读方夹具用已存证据或走真结算。
- **验证与边界：** 升级前私有 PostgreSQL 13 组 10 红；修复后原接口、手拼及挪用共 25 项全通过。首批仓内 SQLite／私有 PostgreSQL 定向 193 项通过、`check:changed` 的 110 项通过，含预算回执、回滚、并发、旧新混读和站点同窗。源码回退会重新引入旧旁路，不宜与未来实际派发共用；没有 schema 变化。补验中错父 run、改 token、未消费或跳过计量的四个私有 PostgreSQL 反例均已拒绝；原回执仍可正确结算。本批不改变隔离派发请求的旧价字段，不开真实 CNY 接纳或派发。

#### CNY-06g2：隔离原生文本不做旧 USD 估价（2026-12-16）

- **反例：** 规范请求即使没有明文旧价，DeepSeek Flash 的三种文本协议仍会走旧模型 USD 兜底，其他模型也会走一次空估价；最终账只有 CNY，不是双扣。四个旧 token 单价及非零的旧固定费下界也可混入原生请求。私有 PostgreSQL 和 MockTransport 17 组改前 11 红。
- **收口：** 存在任一旧 token 单价（包括零）或非零旧固定费下界时，隔离入口在预占前拒绝。只由原生预占的规范请求设置内部标记，沿用同一适配器、HTTP 和可信用量解析，跳过 USD 估价及模型兜底。原结果契约保留零占位且无估价模式，`budget_cost_usd()` 仍为未知，不表示免费。重放不返派发许可，首次结果必须带此规范请求。既有 USD、FX、普通请求路径、真实 CNY 两端的拦截和历史证据不变；这不是公开参数。
- **验证：** 私有 PostgreSQL 的旧价注入与三协议适配器 17 项全部通过；`check:changed -- --base b9b4eb6e` 含定向 166 项、Ruff、mypy 和发行策略。原 USD 路径对照仍运行相同估价、发出一样的请求包；人民币成功或失败只使用原结算的 CNY 证据。全程离线。

#### CNY-06h1：候选链接入隔离原生预算（2026-12-16）

- **范围：** 仅 `RuntimeProviderExecutionService.execute_candidate_chain` 的隔离候选调用接入既有 `claim_native_text`、冻结 `dispatch_request` 与 `record_native_text_call`；RuntimeService 现有接纳／worker 两处仍在上游阻断，旧 USD 候选仍走旧 guard。
- **保护：** 只要策略或候选有 CNY 快照，就要求完整冻结候选顺序、协议、实例及路由证据，并拒绝混合、损坏、无预算、旧限额或缺快照降级 USD。预占提交后才 I/O；旧回执不重派，已发失败按原 CNY 结算，明确未发才释放。错误、拒绝输出、重试和换实例沿用同一候选循环。
- **验证：** 私有 PostgreSQL MockTransport 的三协议候选链 51 组从 33 红转全绿，覆盖正常／未知／零价／失败／重试／备用／重放／旧 USD／预算边界，未改变旧路径；本批未开放真实入口。

#### CNY-06h2：原生候选只携带人民币报价（2026-12-16）

- **反例：** 06h2 隔离复现显示新候选、路由快照序列化和还原均同时携带 CNY 标记与四个旧 USD 单价；坏／空／部分／零标记也可能给执行器留下旧价退路。
- **收口：** `RoutingCandidate.__post_init__` 是唯一边界规则：只要存在 CNY 标记，四个旧价都为空；路由解析、快照和还原不再逐处复制判断。非标准对象若同时带旧价不会被静默清洗，原生预占仍拒绝。纯旧价、非文本视觉／图片／向量候选和历史已存快照保持原义；没有改数据库或历史账。
- **验证：** RuntimeService.resolve 的私有隔离候选 21 组全过，覆盖合法、零、空、部分、错误标记、文本兼容 feature 及纯旧对照；执行器／预占继续使用 h1 的冻结和双期边界，未开放真实入口。

#### CNY-06h3：商业接纳前只读核对原生文本（2026-12-16）

- **反例：** 仅在本机签名测试进程模拟移开既有停止条件时，坏主／备用报价、旧新候选混合、无预算、只配 USD 五类在 inline 与 queue 共十组先记 `runs` 测试积分，再无出站失败。保持停止条件时未复现该影响，不是线上结论。
- **收口：** 新运行的冻结候选验证复用隔离链的顺序、协议、实例及报价验证，预算配置复用原生预占的唯一读取器，保留明确设置优先及启用真实连接后备；冻结摘要数量必须与候选一一对应。先只读核对全部冻结候选及其供应商的显式 CNY 日／月配置，再到不依赖客户端或环境的硬停止边界；错误仍是原有 503，不产生 run、预算预占、用量或积分。只有实际派发预占才检查占用和估算，不承诺受理后的余额，也不改变运行中额度耗尽、配置漂移、在途和既有运行计费政策。worker 原拦截仍生效。
- **验证：** 私有 PostgreSQL 签名 inline／queue 两组共 76 项通过，覆盖上述十组、原 503、连接兜底、重新装载预算、运行中漂移、旧 USD 与重放。仓内签名 MockTransport 新增 10 项通过，模拟仅替换最后的硬停止，不替换报价或预算判断。`check:changed -- --base ff746f83` 覆盖 h1–h3 源码、Ruff／mypy／发行策略及 115 项回归。未打开实际 CNY 保存、接纳或派发。

## M4-ROUTE-20261218：开发期供应商最小集合

M4 当前只验证以下真实开发候选：

| 能力 | M4 候选 | 协议/策略 | 备注 |
| --- | --- | --- | --- |
| 文本、视觉 | DeepSeek Flash | Responses；单候选；无 fallback、无重试 | Smart Ask 以此为跨仓验收目标 |
| 向量 | 本地 Ollama `npcink-qwen3-vl-embedding:8b-q4_k_m-mmproj-q8` | 本地 OpenAI-compatible embedding | 生产未来可切 SiliconFlow Qwen VL Embedding 8B |
| 图片生成 | SiliconFlow/Kolors | 单候选；不承担图片编辑语义 | 开发验证保留 |
| 图片编辑、音频、旧 Grok 别名 | 空 | 不派发 | 不虚构实例 |

Qwen Token Plan、SiliconFlow 付费向量/重排本轮均未接入；重排序默认关闭。后续接入必须先补 provider connection、能力证据、CNY 价格/预算、索引维度与回滚记录，再切换路由。

## VECTOR-DEV-20261218

是否迁移取决于有没有要保留的索引，不取决于用户数。M4 继续本地 Ollama，当前不迁生产、不双写、不购买套餐。首次上线空库直接用目标模型建索引；可丢弃的开发索引从原文重建，不写迁移器。只有需要保留检索服务时才另建索引、验收后切换并保留回滚。即使同名同维，也不混用未证明兼容的向量空间。仅更换重排模型不改变已有文档向量。生产切换仍须独立授权。

### 2026-12-19 开发站后台文章重排

仅限已审定的原生文章 reader 显式报价。复用同一硅基流动执行账户和日月预算，独立冻结 `Qwen/Qwen3-Reranker-0.6B` 报价，重排与向量分别预占、分别记录。缺少重排配置时不调用；不复制凭据、不替换通用重排连接。回滚只移除该 reader 的 `rerank` 字段。[实测与选择](runtime-simplification.md#2026-12-19-后台文章首屏排序)。

### 原生媒体像素（内部候选）

复用唯一已启用的硅基流动执行账户与日月限额，不新增凭据。图片输入和描述查询分别核价；图片仅发送派生 JPEG。图片响应的 `prompt_tokens` 不含 `image_tokens`，故验证两项之和等于总量后只按总量计一次。文本路径不接受图片参数，未用文章报价或探测替代图片授权。离线合同 `tests/domain/test_native_media.py`，仅开发环境显式授权的签名请求可用。

### 2026-12-22｜索引维护共用人民币预占（本地候选）

[实施计划](site-knowledge-budget-plan.md)的站点与全平台上限是现有预占的附加条件，不修改连接、日月总额或报价。迁移 0097 为日侧记录增加可空归属列；先升级 schema 再运行新代码，已有记录不猜用途。回退先停新增索引派发，保留已标记预占历史，禁止有归属数据时降级或清理相关记录。核对 `tests/domain/test_site_index_budget.py` 和 `tests/contract/test_index_claim_scope_migration.py`；模拟结果不授权付费、并行旧实例或切库。

### 2026-12-22｜VL-8B 媒体输入分项计价（修正前归档）

基线 `b48f65dc`。用户提供的硅基流动 `Qwen/Qwen3-VL-Embedding-8B` 价格截图：百万输入 Token ¥0.70、视觉 ¥1.80。119 只读核对（API `10ee11bd`，迁移 0096）：媒体 `image_price`、`query_price` 均为 0.70。25 张有效图片对应 10,090 个总输入 Token、历史内部费用 ¥0.007063。文章样本 1,965 篇对应的运行记录合计 1,221,773 Token、¥0.8552411。不同索引可能引用同一运行，不跨索引累加。这不是供应商账单，不登录其控制台。

原 `SiliconFlowProviderAdapter.embed_media` 验证 prompt + image = total 后仅保留总量，`execute_media` 按操作选单价，`ProviderBudgetService.claim_media_input` 对总量统一预占和结算。仅调整图片单价会把同请求的文本也按视觉价结算。拟保留已有总量契约，在原媒体路径保留分项，文本使用 query_price，图片使用 image_price，32K 上界按可用输入中较贵者预占，单次结算，未知用量不释放。检索短语属于文字输入，向量数据库近邻查找不是本模型的第二次输入；文章、重排及普通积分规则不变。

验收：模拟纯文本、纯图、混合、失效报价、坏回执、失败及预算不足。共享配置另授权，先更新代码再校准报价及版本；有差异先暂停新增媒体试验，保留历史与在途记录。回退实现时不得继续用旧逻辑对混合请求计价。仅在供应商回执或计价规则变化时重开。此节不代表实施或部署完成。

**本地实现**：沿用 `native_media_pixels.v1` 配置，`query_price` 是每百万文字 Token 的人民币价（包括图片请求中的 prompt），`image_price` 是每百万视觉 Token 的人民币价。图片同步冻结两价，缺任一项或报价无效时不外发；纯文字搜图只需文字价。显式零价可用。按 `32768 × 适用最高价 / 1000000` 预占，按 `(prompt_tokens × query_price + image_tokens × image_price) / 1000000` 结算，查询省略视觉项。可信回执的分项、适用报价与版本保存在原计量事件 payload；总输入与单笔人民币事件不变。单价不写死在应用中。历史仅有总量，不能准确反推，不回填。

119 后续校价见[实际回执](site-knowledge-budget-plan.md#119-已切换2026-12-22取代上文待切换状态)。新试点曾从临时 `media-cloud.py` 同价创建第二份清单；该脚本不是正式入口，不复用旧初始化或其同价断言。新授权须显式核对视觉与文字两个报价及版本，不能用文章价推断视觉价。既有宿主清单更新沿用授权报价；报价变更不改向量或历史账单。

### 2026-12-31｜智谱原生传输候选（不挂载）

复用 G2 的单任务会话与两种只读工具；模拟客户端只接受 MockTransport。原生传输不注册到 API，不能通过配置或浏览器切换；只接受受信宿主的一次性任务，按发送时的站点、运行、账户修订、执行上限及原人民币日/月预占检查。演练预占不授权原生执行。未按任务确认真实上限、未接入授权宿主前不启用。回退不释放未知成本，不清理在途任务。

### 2026-12-31｜智谱成本与服务费分离（本地候选）

`managed_settlement` 复用托管父运行的固定积分与原账本幂等键。原隔离宿主演练仍可核验交付；启用签名回执的任务仅由原 Addon 身份确认，不能由供应商对账代填。`reconcile` 中的人民币预占与未知成本仍为独立事实。无正式派发许可，不能将 Replay 或公开价写成真实支出；关闭候选时保留已预占和已发生记录。

### 2026-12-30｜智谱单供应商离线集成（G2）

`ZhipuReplay` 仅接受 `MockTransport` 与离线标记，不加载真实执行凭据，不注册模型或目录。测试及开发环境只允许保存严格限定的托管账户；开发宿主另需与站点、账户版本、实例及报价绑定的授权，并核对含预占的日/月余额。余额查询不是预占。仅 `test` + SQLite 可演练预占与结算，复用现有预算及积分账本；未知成本保持实际金额为空并保留两期占用，不按免费释放。审核摘要与完整输入等条件不满足时不记交付扣分。真实报价、费用及采用未验。

基线 `b94855ca` 本地离线定向测试 188 项通过；下节 #1679 的 18 项跨仓用例未配置插件目录，均跳过。原联合证据不变：共享测试在选择智谱前也导入 `qiniu`，本候选不提供七牛客户端或占位实现。显式联合回放前须单独隔离该测试导入并核对插件契约，不能沿用历史通过结论。回退只撤候选实现，不清理账户或账本。

**2026-12-31 整合更正。** 上述 G2 记录是历史分支证据。`a1063c3e` 上的执行候选只在原 `zhipu_account` 增加账户修订标识，复用主线账户和预算；未带入旧保存逻辑、独立 CLI 投影或第二份密钥。不会因为保存了凭据就挂载执行路由。验证与剩余授权条件见[执行候选](runtime-simplification.md#2026-12-31账户合并后的执行候选未部署)。

### 智谱日常预占估值（改动前）

托管账户没有按次报价字段，不套用文本模型定价。仅将日常启动写死的金额改用现有 Cloud 服务端设置，保留原人民币预算账本；不加管理页、第二套定价或历史核销。依据、回退与验证见 [日常智谱任务预占](runtime-simplification.md#日常智谱任务预占改动前)。

### 2027-01-02｜智谱近期文章工具（仅离线）

`ab31d18a1` 现有智谱 v1 快照严格匹配两个工具。不能直接追加第三个声明，否则旧任务在发送问题前就会被拒。仅无授权实发能力的 `ZhipuReplay` 使用模拟三工具快照，原两工具不接受新增调用；未修改远端 Agent、日常配置、模型、价格或预算。真实接入时须先验证准确的工具清单与版本、用户外发范围及签收口径，不能放宽快照校验或复用历史放行。参见[运行记录](runtime-simplification.md#2027-01-02近期公开文章字段离线候选)。

### 2027-01-02｜智谱阅读会话候选

`32e26943` 的旧 system 限一次批读，与续读冲突。仅协商 Markdown 的任务在创建 session 时使用 `agent_with_overrides` 同时提供只读 system 和完整两工具列表，发任务前按对应快照检查；旧任务仍核对 v1。不会编辑共享 Agent、换模型、放开其他工具或另建连接。任务限一次检索、一次首读及两次单篇续读。使用原账户、预算及交付签收，无失败自动重试。已验模拟派发，真实供应商快照、费用与选路未验。回退顺序见 runtime-simplification 同日记录。

### 2027-01-02｜近期字段会话快照（开发候选）

基线 `c4b18b8fe`：复用已验的会话覆盖和已有近期工具。仅新签名 `markdown.v2` 会话追加第三项自定义工具，发问题前严格核对快照，旧 `markdown.v1` 不变。不改共享 Agent、连接、预算或模型。验证及回退见运行简化同日记录。

本地模拟日常派发已核对三工具会话请求与返回快照，一次会话、一次提问、一次字段结果。旧两工具拒绝未声明列表。未实发或更改共享供应商配置。

### 2027-01-02｜#1718 之后的运行配置客户端与历史迁移（改前记录）

`ee3a9cbf2` 的后端五项定义已将文本来源、文本执行、视觉执行分开；Admin 仍按六项检查并把视觉槽位继承自文本，`read_only_profiles` 校验旧标识导致新响应无法加载。主线 Frontend Contracts 报 5 ≠ 6。修复范围为现有配置读取、跳转、显示与请求默认值，按服务端任务全集检验翻译；文本执行只读，视觉独立验证，不改供应商、价格、模型选择、历史用量或授权。旧标识不作为可写别名。复核不同候选、配置保存、媒体入口和旧请求拒绝；如有冲突停止切换，按整组版本回退。

`3653853ac` 至 #1718 还改写了历史 0082 的目标，已到 0098 的数据库不会重新执行它。119 只读核对：五条旧绑定，只有旧文本来源有一个候选，两个连接配置含旧标识。恢复 0082 原件以保持历史升级语义；这不迁移存量，也不为新版本授予旧候选。现场旧配置、网关及客户端须另行核对和备份，未证实相同授权和数据归属前不得重跑迁移或切换。仅在有新的部署和数据兼容证据后重新评估。

本地核对：恢复 0082 及当时的三项迁移测试，与 `3653853ac` 迁移目录无差异。空库无旧绑定可搬迁；从旧版升级只产生当年的历史标识，不注册为活动配置。运行契约和连接器 315 项、迁移 3 项、前端契约、PC 模拟 5 项通过。视觉证据失败时保留已配置实例，有效列表为空，读取不触发供应商请求。

切换前仍须核对：旧版文本执行和视觉均从短文本继承，空的消费端绑定不证明未使用。先冻结新任务、排空在途，备份原绑定、连接配置与整组代码并验证恢复；按实际路径证据和报价复核文本候选，明确独立视觉选择，不继承文本授权。不得自动新增候选、回退或重试。配置转换另行授权；回读不符时停止放量，在无新任务时按整组恢复，保留费用和历史回执。本次未迁移数据库或更改现场。

## 智谱托管问答：文章候选来源（本地候选）

沿用原会话、账户、模型、预算、授权检查与四个工具。仅 markdown.v4 用本任务列表或检索候选；每批最多四个独立目录或窗口请求，累计按工具限额约束（两窗口、两目录、一次检索、一次首读、两次续读）。新事件首次越界可额外反馈一次固定无数据结果，不计入业务成功。反馈先持久化发送状态，未知不重发。旧契约仍按旧限制。反例和恢复条件见 [Runtime 归档](runtime-simplification.md)。
