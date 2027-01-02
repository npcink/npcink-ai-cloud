# Runtime 简化决策与维护入口

Status: current
Owner: Cloud runtime

### 分类与标签目录：仅隔离回放

基线 Cloud #1719 / Addon #479 的近期文章只有分类有无。复用 Toolkit `list-taxonomy-terms` 和 Smart Ask 投影，模型可在同一回放任务各取一次分类、标签。每类仅关联数降序前十的名称、计数和总项数；不等同按日期的公开文章数，不能推断最后使用时间或完整长尾。不建索引、专项分流或计费路径。原有正文、近期字段与在途协议不变。

只用模拟供应商和合成 WordPress，核对错配、重复、空目录、查询错误、撤权及回执。现有文章告知不涵盖目录，不向日常任务开放；接入前须更新告知、核实授权与收费条件。回退可撤回两仓候选，无数据迁移。

本地结果：`test_managed_recent`、`test_zhipu_managed`、`test_managed_agent` 共 60 项通过。合成目录、真实投影：一个签名任务分两次各读一类，重复轮询不重读，无正文、收费或供应商预占。撤权和查询错误均未转发；空目录与零关联可区分。12 项目录只签收前 10 项并标明范围。工具事件由夹具指定，未验证真实模型自主选择、119 或生产。

### 2027-01-01｜智能提问自助签收（改动前归档）

`d8ede307` 的 `managed_local` 经宿主套接字向 `approved_host_step` 发放限时委托，Adapter 字典持有供应商会话与事件锚点。119 已完成一次浏览器签收，但委托过期路由恢复 404，重启不能继续。计划用现有 Cloud 配置绑定站点、签名键、管理员身份和智谱资源修订，在 `advance` 原加密运行内保存续查锚点，按请求重建客户端。凭据及预算仍只从供应商连接取得。沿用签名、账户、发送栅栏、撤权、公开文章和签收；完整签收一次 5 分，独立检索按[统一计价](credit-cost.md)，预占不作结算。离线回放跨进程续查、重复投递、撤权和失败后再退役宿主委托；旧在途先排空，不继承试用许可。回退先停新请求、核账并保留历史及小数读写，恢复原执行版本；只有日常路径无法满足真实权限需求时重开。未授权生产。

**本地候选**：先归档 `b824e98e`，`2a0e3d3d` 复验跨应用重建与跨仓签收后退役 Unix 控制入口、进程委托与定时授权。非生产开发服务仅在启动配置 `NPCINK_CLOUD_MANAGED_BINDING` 明确指定 `site_id`、`key_id`、`actor`（当前站点及管理员的 daily v4 标识，非登录令牌）、`agent_id`、`environment_id`、`account_revision` 时挂载。不得从请求学习这些值。默认关闭，变更配置需重启；切换前排空在途。紧停或撤销供应商连接阻止调用。每任务预占日、月各同一笔 1 元，不是实际费用或硬上限。保留离线夹具。定向离线回归 125 项通过（含跨仓智谱 17 项），复核签收、撤权和未知投递；检索夹具无可信计价回执时无检索扣款，并非承诺免费。未核实现场或生产。

### 2027-01-01｜媒体描述查询去掉默认英文指令（改动前归档）

基线 `40705677`：WordPress 媒体搜索经 `native_media.execute_media` 将固定英文 `PREFIX` 与所有查询拼接，送入 `embed_media`，由 `media_projection.search` 排序。119 同站 23 图隔离对照（运行号前缀）：骆驼长句 `41cea7c4` → `3a39f87c`，移除前缀后第 12 → 1，44 → 29 token；雾中鹿长句 `ebe3ebb3` → `bb505207`，第 19 → 17，43 → 28 token，仍未进前十。无前缀的灰猫长句第 1，无同题基线。六次无前缀试验共 145 token、0.0001015 元，每次一笔，无重试。只证明样本表现，不推断供应商内部指令或全库效果。

计划：普通图片检索直接传已校验的描述。`query_center_v1` 的均值与旧指令绑定，保留其精确前缀与派发前校验；固定凭据探针不是用户查询，保持不变。保留原始查询摘要、权限、费用和撤回，不动文章、图片写入、索引、排序或配置。离线核对签名请求、实际适配器入参、回放次数、错误配置及撤回；不为单题加规则。仅出现可复现的新回归或模型契约变化时重开，回退实现提交即可，不重建向量。

**本地候选（归档 `91fcb63b` 后）**：普通查询直接发送描述，校准查询与固定探针不变。媒体、投影、签名运行和凭据探针 164 项离线通过；模拟开发与生产配置均验证换钥后中文原文、回放同一运行且只查询一次、撤权拒绝及免费撤回。上述现场对照早于本提交，不代表候选部署、人工验收或生产效果。保留雾景漏召回及无关候选限制，停止扩展。

### 2027-01-01｜人民币计价替代模型固定收费（改动前）

[计费归档](credit-cost.md)替代 V3 新运行收费。保留现有账户锁、权限、准入、报价冻结、日月预占与用量回执；不从请求、历史 USD、预算上限或重放结果制造结算金额。独立签收、媒体处理和故障旧账回退不移除。

**v4 本地候选**：归档 `443b6f48` 后，普通受理、Token 和工具计数只留证据；同一运行按可计费人民币回执累计后取整、差额入账。保留订阅在途准入保护，不写临时扣款。搜索摘要不再声称固定费用，成交以流水为准。旧退款仍查原扣款，缺价不虚构消费。未切换共享或生产服务。

### 2027-01-01｜用量计费精度（v3 历史，已由 v4 取代）

按[切换归档与成本复算](credit-cost.md)替代 `dea5e24f9` 的整分取整。原生文章检索准入仍包含第一个 Token 单位，现为 1 + 0.01 分的最低估计，不是上限，20 Token 实结 1.02 分。未改变派发、权限、计量来源或工具费。套餐或赠分结清也保留分摊标志，重复回执不因后续余额变化重扣；旧费率命中直接沿用原流水。保留原始用量和在途回执，不重发请求。

### 2027-01-01｜知识库单次执行与长期授权分离（改动前）

`94e5bb32` 的文章 reader、共享 Rerank、媒体 `media_policy` 与预算派发仍需拒绝过期请求。按[供应商决策](provider-simplification.md)将已核实的长期来源解析为当次凭据快照，不写回站点。验证换钥后新请求可用、过期请求和不同来源拒绝、禁用不复活、媒体中途换钥核销但不发布。保留空间、价格、撤回与回执，失败整组回退。

**本地候选（归档 `d1896fe4` 后）**：文章授权与撤回使用稳定来源；付费报价和临时媒体清单单独固定 `dispatch_revision`。换钥后新查询使用新凭据，旧付费任务拒绝，免费撤回仍可执行。正在派发的媒体请求如返回可信用量则核销，但不发布过期结果。共享队列约每 15 秒刷新执行适配器，刷新前旧实例仍会被预算校验拒绝，不重试。独立智谱回放凭据检查不属于知识库授权，不改。

本地 14 文件 552 项离线通过（含模拟供应商和向量后端，非人工验收），Ruff 和 6 个业务文件 mypy 通过。没有新增模型请求、站点写入或配置切换；候选未部署。

### 2027-01-01：换钥能力验证的计量边界（本地候选）

[单次核验](../../app/domain/site_knowledge/credential_probe.py)和正式媒体调用共用 `media_route`、`embed_media`、`claim_media_input`。只有固定供应商、型号、实例、零重试、无客户或订阅的临时核验上下文可只核销预算而不消费客户计量凭证。图片按较高费率预占、分别核算；文本只计输入。派发前提交预占及开始审计，外发时不持锁；结算时重新核对当前修订，失效响应按可信用量计费但不给通过证据。无用量保留预占。管理员测试不伪造客户运行、搜索、供应商调用或积分账目，不能用于衡量站点召回。原站点权限、撤回、投影和结算契约不变。

### 2027-01-01：媒体向量请求失败分类（改动前）

基线 `e5a48b8a`：`SiliconFlowProviderAdapter.embed_media` 将 HTTP 失败、超时、网络异常与非法响应统一报为 `provider.output_contract_invalid`。119 一次查询缺失可信用量，无法反推具体原因；离线 401、429、503、超时和非法 JSON 均复现混淆。计划仅将传输失败交回已有供应商错误分类，HTTP 状态复用 `_map_http_status_error`，不读取上游错误正文。文章向量已有映射，Rerank 保留独立失败与降级语义。

保留 `execute_media` 单次派发、权限、计量和未知费用预占。用签名请求、原键回放、非法响应和有效用量验证；若改变重试、泄露响应或破坏计量则回退本改动。仅在新的失败证据下扩展分类，不回填旧记录。

**候选验证（归档 `5dd01301` 后）**：媒体适配器复用 HTTP 映射，超时和网络失败分别记录；解码、JSON、用量、向量校验仍拒绝非法响应，不保留上游正文。签名回归先复现 401 误分类，改后 7 类请求及原键回放通过；媒体、文章和连接复用等 262 项离线通过。119 基线 `e5a48b8a` 独立进程加载候选方法，WordPress 签名、独立执行现有 njs gate、ASGI 正式入口，单次合成描述收到上游 401，运行与调用同为 `provider.auth_invalid`，无重试或回退，实际费用未知。未替换常驻服务，未追认早前失败原因，未验证排序或生产。

### 生产原生向量装配（开发候选）

基线 `53f084d5` 已含 #1676，但生产 Compose 仍默认 `postgres_json`。本候选统一三个服务的代码默认值为 `zilliz_cloud`。开发用 Docker Milvus 的独立挂载和 FLAT；生产只读已激活的加密绑定，使用预建 Zilliz 集合。只共享检索、更新、撤回与修复逻辑，不共享凭据、集合、授权或业务数据。通用 SQL 语义评分已移除；旧配置和历史回执不再提供 SQL 检索。详见[归档与切换条件](native-media-milvus.md)。

文章首次写入在模型调用前只读检查，SQL 发布事务内重新校验后才登记空站就绪。媒体不再按环境绕过投影或用 SQL 向量排序；SQL 内容与 `embedding_json` 仍是发布、撤回、复核和修复依据。`delivery_state` 是静态投递状态，未激活或有待修复项时暂停；它不证明网络可用。`article_delivery.enabled` 保留原绑定语义，暂停付费不撤销免费撤回或在途回执。

### 2026-12-31：按受管绑定执行图片投递（Cloud 候选）

见[原分支与回退点](native-media-milvus.md#2026-12-31受管图片执行分支收敛变更前)。受管图片共用代次、计费、撤回及修复代码，环境仍限制可用的绑定和凭据。开发环境下 `media_delivery.environment` 仅对同环境受管站返回 `development`，不冒充生产。`c61122f2` 当时未改变后台策略写入或新站自动绑定条件。`9bfc3918` 在归档 `060ef174` 后仅接入了开发媒体。归档 `dc59c203` 后，开发文章也复用原确认和首次兑换事务，按各自的挂载及同环境策略分别绑定；不补开存量站，不从生产继承授权。首建只对新策略 reader 执行生产同等的空分区检查与 SQL 事务内复核，不能把旧 reader 的增量成功当作导入完成。开发固定清单不能提交带代次的托管新增请求，宿主补漏不接管受管站。

### 2026-12-30：开发 Milvus、生产 Zilliz，一次性退役 PostgreSQL 向量召回

本节记录候选实现，不代表主线或已部署环境已切换。本项目处于内部开发阶段，没有真实用户迁移负担，决定一次性完成向量召回切换：开发环境使用 Docker Milvus（通过现有 `zilliz_cloud`/PyMilvus 后端连接），生产环境使用 Zilliz Cloud。不得保留自动回退、长期双写或隐式降级。

- PostgreSQL 继续保留业务内容、授权、版本/撤回状态和可恢复的 `embedding_json`；不删除历史向量数据。
- 文章与图片共用搜索后端、请求契约和生命周期实现，但保持独立集合、凭据和权限。
- SQL 仅负责权限/版本/正文核验及有界词法补充；没有已就绪 Milvus 投影时，正式语义检索直接返回 `site_knowledge.index_not_ready`。
- `ArticleVectors`、runtime 注入和 PostgreSQL 全量语义评分路径移除；`postgres_json` 不能再作为普通检索后端；历史夹具仅在测试目录模拟命中。
- 原生文章不构造通用向量客户端，避免在 SQL 提交前写入或删除外部索引。`zilliz_cloud` 下付费刷新必须先核对本次已授权的索引与 `retrieval=milvus` 绑定，未匹配则在预占和派发前拒绝。撤回仍先更新 SQL，提交后按作用域投影，失败保留待修复状态。断网 SQLite 回归覆盖未绑定拒绝和已绑定 Worker 生命周期；投影使用模拟存储，不代表真实集群验收。
- 生产 Zilliz 连接、集合数据迁移和切换仍未执行；它们不因本次代码变更自动发生。

验证边界：119 Docker Milvus 的文章/图片集合、最小权限和真实生命周期已分别通过；本次代码验证需区分本地测试、119 真实验证、生产连接与人工验收。

Status: current
Owner: Cloud runtime

### 2026-12-28 P5 / P6：新站复测和主线差异（未切换）

Cloud `29f8cb35` + Addon `004422f`，第二套全新隔离 WordPress、MySQL，复用 P3 合成传输和模拟供应商，不依赖旧 timer 或开发网关。授权兑换及验证成功、默认未开启。直接调用本地权限写入方法后，新文章已记录，只有小时事件，未取得首份授权状态时显示 idle。此轮主动刷新一次状态后才观察到 30 秒事件；不可据此承诺开启即同步。P3 已验定期检查可建立投递条件。未走浏览器设置界面，未等满自然一小时。

- 匿名访问触发首发，处理成功后丢响应，下一次自然到期访问按原键取回结果，无额外模型调用。新增图片、修改文章并移除文章单次唤醒，定期检查恢复排程。临时加速脚本最初把同名不同参数事件覆盖，修正为保留不同参数后再次通过定期检查恢复。两版文章和一版图片共 3 次模拟调用、3 条供应商记录。图片、文章依次删除，分块 2 → 1 → 0，最终 idle、无缓冲及媒体清理待办。测试容器、网络和远端目录已回收。
- GitHub 主线 Cloud `eeb4dee5`、Addon `cc4d8a7` 尚不包含上述候选。常驻 API `641a8c76`、前端 `195e469b` 对 GitHub 主线的 `app/`、`frontend/` 分别无差异，不代表候选已上线。旧 timer 停用，常驻 WP-Cron 未启用，不具备新站自动同步验收条件。历史撤回未核销。Toolbox 主线 `3459fea2` 的 `uninstall.php` 与常驻旧版 `cb50b6f0` 不同，增量同步工具不接受该文件；留待正式包更新，不执行卸载。未推送候选、未部署常驻、未验证生产或人工验收。

### 2026-12-28 P4：常驻开发站旧调度退役前归档（只读，暂不移除）

基线 Cloud `d418d276`、Addon `004422f` 是本地候选，不是常驻版本。目标是用下节的 WordPress 原生事件和 Cloud 正式授权替换开发宿主调度，不让客户部署宿主脚本。M5 Local 的旧任务此前已退役，与本次 119 服务无关。

- **现有调用方**：`npcink-article119.timer` → 同名 service → `article-only/tick.sh` 共用锁。`due.php` 检查文章事件，`budget.py` 与 `tick.php` / `free.php` 分流；独立开关控制 `withdraw.php` → Addon `process_media_withdrawal`；之后才可能进入 `media.py` / `media.php` 清单。不是只管文章的可删空壳。按 `tick.sh due.php tick.php free.php withdraw.php media.py media.php budget.py` 顺序对目录内 `sha256sum` 输出再取 SHA256 为 `a0b1df73715e8787391d7d4e6262fcbe7d0fc4f538fdab1d9bca15e4776beaeb`。私有宿主候选 `9c05f28` 的 `media.py` 与现场不同，不可用作整组恢复源。
- **现场失败**：timer 已启用，观察到 service 从启动中转为退出码 5。站点已验证、知识库同意开启，但没有原生文章绑定；小时事件已登记，WP-Cron 禁用。当前连接范围不匹配到期检查和撤回脚本。撤回开关存在，`withdraw.php` 范围不符即拒绝，外层退出 5，后续媒体扫描不能据此算成功。禁止改常量冒充旧连接、直接启动第二套 cron 或把常驻站改成生产模式。
- **未决事实**：本次读取到四个历史范围，均非当前连接，均有历史未知标记。无本地生命周期 owner，缓冲 ID 为 0；合计 86 条 accepted 并非终态证明。唯一 pending 操作为单图 `withdraw_media`，与 `pending_delete` 是同一来源、同一操作，轮询 0、该范围无派发记录。WordPress 已查不到对应附件；该范围也不匹配两份脚本。它不是本次服务失败的已证实原因。未用新连接查旧对象，未核实旧站 Cloud 关系索引、向量、在途和费用，不认定已撤回或仍可见。
- **开发网关**：实际只读挂载与 `deploy/wp119/articles.js` 一致（SHA256 `9843e10517b2244752d8d73d8da5470e10599a582095194acc3efe048d6799d2`）。签名站点、受限媒体撤回、回执、配对及单次外发限制仍按[网关职责](wp119-edge.md)保留。正式接口校验不能代替这些开发许可，不为新站加例外。
- **退出及回退**：先按原连接归属只读核销旧对象、代次、在途和回执；归属未知则隔离保存，不清账、不跨站重发。需要停止失效任务时，另获共享窗口，先备份核对实际单元、启用状态、脚本和锁，确认无在途再单独停旧唤醒，保留撤回能力。仅在同站授权、预算、原生调度、健康及撤回均验证后移除失去调用方的实现。回退先停止新唤醒，按备份和原授权复核后恢复，不恢复过期许可、不重播旧账。恢复原失败状态不算恢复投递。
- **本地复核**：网关契约 285 项、跨仓投递与配置 4 项、Addon `composer test:all` 通过。未改业务代码、索引或生产；不把 P3 的隔离通过当作存量迁移。
- **P4.2 已执行（2026-12-28）**：在停止前保存了 systemd 单元快照和 8 个宿主脚本 SHA-256 到本机私有归档 `retired-article119-timer-20261228`（仅单元快照和脚本摘要，脚本原件仍在宿主）。随后仅执行 `systemctl --user disable --now npcink-article119.timer`。复核为 timer `inactive/dead`、`disabled`，service 保持原失败状态 `ExecMainStatus=5`；没有删除脚本、历史 pending 记录或其他容器。常驻 WordPress `home` 仍为 `http://127.0.0.1:18020`，Cloud 健康检查正常，开发 edge 容器未动。
- **当前保留边界**：旧定时器已经不再唤醒失配的旧连接，但其脚本和未决媒体撤回仍作为回退/核销材料保留。待旧连接归属和 Cloud 侧媒体索引状态有独立证据后，才决定是否清理这笔历史记录及删除脚本；不以本次停用等同于历史撤回完成。

### 2026-12-28 P3：访客触发的原生 WP-Cron（119 隔离新站）

Cloud `3eb9e4a0`、Addon `004422f`。本次新站无外部定时器，文章和图片共用原生调度。**能在访问恢复后继续，不保证无人访问期间按时同步或撤回。** 不据此停用常驻调度。

- 独立 WordPress 7.2 + MySQL，站内 HTTPS，启用正式业务分支。合成账号经 Portal 授权、插件兑换及验证，知识库默认关闭，再用插件权限方法开启。测试传输仅在隔离站将 Cloud 请求交给本机 TestClient；SQLite、内存队列、测试进程消费任务、模拟供应商。站内匿名读取和 Cron 回环使用实际 HTTP 服务。未使用开发网关、客户数据或真实付费服务。
- 记录到 5 次定期检查、12 次投递钩子执行。首次检查由 WP-CLI 请求结束触发，随后仅在测试 CLI 进程禁用自动唤醒，改用匿名首页访问。首次文章任务自然到期后 12 秒仍在等待，访问后执行。为缩短试验，其余长等待前移已有事件时间，未直接运行任务；不代表已连续观察多个小时。
- 同一文章发布后故意丢弃成功处理的响应，按原幂等键查回并确认结果；修改后再索引一次。附图新增、替换各上传一次。分别移除图片更新和文章删除的单次唤醒，保留待处理标记，下一次定期检查均重新排程。图片删除后分块从 2 降至 1，文章删除后降至 0。重复唤醒及撤回没有增加模型请求：文章、图片各 2 次模拟请求，共 4 条供应商调用记录。最终插件 idle、缓冲为 0、无媒体清理待办或错误、小时检查仍有下次时间。
- 已回收本次容器、网络及远端私有目录，常驻入口复核正常。没有验证真实 Cloud HTTPS、持久队列、长时间断流、完全丢失变更标记、第三方故障或生产环境。移除旧机制前仍须核对存量站授权、在途任务、健康检查、替代路径及回退点，先独立提交归档。

### 2026-12-28 WordPress 投递：正式路径作为开发验收基线（隔离验证）

Cloud `03c6b532` + Addon `004422f`。新站投递用同一套连接兑换、站点授权、Addon 签名、Cloud API、任务处理和回执，不在开发网关增加客户业务规则。复跑时仅指定**可信的本地 Addon 源码**（测试会执行其中 PHP，需 GD）；未提供目录时跳过，不算跨仓通过：

```sh
NPCINK_TEST_ADDON_DIR=/path/to/npcink-cloud-addon python -m pytest -q tests/integration/test_wordpress_delivery_roundtrip.py
node tests/contract/wp119-edge.mjs
```

- 两个独立合成新站，各只开放所测的一项。经 Admin 保存策略、Portal 兑换，插件使用临时密钥；直接交接签名头和原始请求体，包括图片 multipart。模拟 WordPress 函数、已验证状态与站长同意，使用 SQLite、内存队列、临时文件和模拟供应商。没有真实网络、模型、费用或向共享环境写入。测试夹具不随客户安装，不代替浏览器授权、真实 HTTPS、PostgreSQL、Redis 和 WP-Cron。
- 文章：响应丢失，原幂等键查询仍排队，再运行 worker，按原运行读终态和结果；重复唤醒、删除及撤回后无剩余分块。媒体：一张缩略图上传一次，建索引成功后丢响应，重查同一图片确认，不重传；父文章转私密后撤回，再唤醒不重复撤回。每组只发生一次索引、一次撤回、一次模拟供应商请求，只有一条供应商记录，队列为空。补漏、真实唤醒和低访问量站点仍待原生调度验证。
- 共享 119 的旧网关、Milvus 试点和定时器不是普通客户依赖。仓库 `deploy/wp119/articles.js` 对正式媒体单项状态和带 generation 的索引请求拒绝转发；`wp119-edge.mjs` 固定该隔离边界，不扩大现场许可。共享站不能代替上述验证。未复核远端挂载、未切换调度，不能删除历史路径。后续先核实原生调度、补漏、撤回、失败及在途回执和健康状态，再判断可退役范围。回退本轮测试不改变业务行为。

### 2026-12-28 WordPress 站点投递状态（本地候选）

复用 `site_knowledge_status.v1`，不增加路由、主动探测或另一份站点授权。生产 coverage 的 `delivery_state` 仅描述当前付费投递条件。文章 `article_delivery.enabled` 保持绑定资格语义，不能单独证明可付费：已绑定但策略暂停时继续保留免费撤回和在途回执。媒体单项读取在账户或预算失效时仍返回同代证据，不可据此发起新图片上传。实际准入及 worker 仍需复核权限与预算。见[开通状态及验证](site-knowledge-budget-plan.md)。

### 2026-12-24 Workspace P3 只读收尾

119 三次耗尽轮数无正文，两次工具校验失败。旧 no_store 记录不能还原具体错误。保留脱敏，按固定错误码区分原因。轮数由 WordPress 决定；仅 Workspace 可选 `final_answer: true`，Cloud 仍完整校验历史声明和配对，向供应商保留已读结果但不再声明可用工具，拒绝新增调用。未指定时沿用原契约。先更新 API 与 edge 再使用插件标志，回退先停发标志。无额外重试、授权、费用通道或存储。

### 2026-12-23 搜索 HTTP 连接复用（实施前归档）

基线源码 `a5edfea3`、119 `cb433e0c`。硅基流动文章 `_build_client(embeddings)`、`rank_articles` 和 `embed_media` 每次关闭整个连接池。回环 HTTP/1.1 三轮九次请求建立九条连接。计划只对固定源直连复用进程内底层连接，不共享 Client、Cookie、凭据、结果或授权；原注入 transport、文章代理和自定义 CA 路径不变。保留超时、重定向策略、用量结算，不增加重试。数据库已有池，Milvus 初始化包含集合校验，不跳过。验证回环连接数、凭据轮换、Cookie、超时及签名流程；若隔离或兼容性异常则回退本次连接改动，仅在新证据下扩大范围。

### 2026-12-23 原生文章词法筛选与媒体分段（实施前归档）

基线 `8f3755b4` / 119 `f3bf0362`。`service.search → article_projection.candidates` 在向量候选之外补充至多 16 个词法命中。主线对标题和正文逐项 ILIKE，119 已有同字段 CASE 保护，但仍以 ILIKE 扫描。119 只读 3905 分片对照三词，中文必含片段改用 LIKE 后同序，单次少约 36–73 ms。拟仅对每个分支都必含的纯汉字使用区分大小写的预筛，保留完整转义、原匹配条件、站点/发布/版本校验、排序、数量和重排。验证原条件等价、大小写、转义、跨字段、投影失效、重排序；差异则撤回实现，新增语种或真实性能证据再评估。

主线移植以 `965ff5e6` 为基线，对照 `4f2954dc` 的文章投影与 `c8eee639` 的供应商文件，原始内容逐字一致。仅移植这两处及离线测试，不合并开发镜像、计时、迁移、预算或准入分支。没有命中率或 CPU 瓶颈证据不引入 Redis、Go 或更换 Embedding。发生凭据隔离、超时、结果顺序差异时撤回对应优化，不能关闭校验或跳过计费。

`88ca8ae7` 归档后，移植 `20feed6f` 中两项实现与对应测试。八组本地离线回归 342 通过（含授权、预算、计量、召回、重排、超时、Cookie 与并发），Ruff 和定向 mypy 通过。未把 SQL 样本换算成页面提速，未调用付费服务或验证生产。


### 原生图片召回

[迁移前归档与验证](native-media-milvus.md)：SQL 保留授权与可复用向量，图片召回迁往独立 Milvus 投影，无 SQL 回退。

[V35–38 积分批次与历史兼容筛查](../paused-capabilities/credit-grant-reconciliation-v35.md)

[V31–34 目录读取、历史积分回填与计量](../paused-capabilities/runtime-catalog-reduction-v31.md)

[V27–30 普通请求、连接装配、用量与本地审批边界](../paused-capabilities/runtime-request-reduction-v27.md)

### 文章分块达到上限不等于正文截断

`573d20f3` 的 `_build_chunks()` 用末块起点判断是否还有未覆盖正文，导致刚好用满配额也报告截断。末块已覆盖结尾时直接返回，否则保留原截断标记。仅影响新分块的证据，不改文本、重叠、配额、向量或历史行。`test_chunk_limit_reports_only_uncovered_text` 对比 1、2、64 块正常结束和多 1 字符的真实截断。回退只撤销本次判断，不回放或计费。

### 2026-12-21 原生文章不再二次解析 HTML

`native_article_change.v1` 只有在绑定独立文章索引并通过 `valid_article_change` 后才按已投影文本处理。Addon 已从匿名响应排除不可见内容并转义代码示例。原来 `_normalize_public_document` 再次解码实体、剥离 HTML/CSS，使 `a < b > c` 变成 `a c`，连同教程中的样式规则一起丢失。现在仅折叠空白并保留上限；字面转义仍是文本，不能当 HTML 渲染。通用同步继续去噪，清洗一次后同时计算长度和截断，不再单独清洗第二次。原始标签和受限短码仍由原合同拒绝，不扩大外发许可，不复制 WordPress 解析器。参见 Addon `docs/native-article-incremental-delivery.md`（#424）。

同一批 1,965 篇公开无密码文章，在站内按 Addon `0ab784b` 投影，比较 Cloud `ef42b676` 与候选的归一化和无模型分块。507 篇分块变化，标题无变化，正文字符串总长 1,995,310 → 2,374,509（含转义和省略标记，不等于恢复的语义信息），分块 3,454 → 3,905，2,397 块与旧算法同篇同位置文本相同，无截断。该对照不是实际索引、账单或排名验证。上线前按新文本复核复用、限额及费用，不自动回放；旧索引不会随代码更新。回退本改动仅还原后续清洗行为。再修改须有新样例或上游合同变化。回归：`test_automatic_article_lifecycle`、`test_sync_strips_style_script_noise_before_indexing`、`test_sync_caps_long_documents_and_reports_truncation`。


**2026-12-21｜退役固定向量配置。** 固定槽是旧全量同步及清单裁剪的唯一发起方，连同旧集合发布一起退役。状态保留无任务投影，历史维护请求在写入前拒绝。普通同步、撤回、签名文章增量及媒体路径独立；不得用未验证的草稿重建。回归 `test_site_knowledge_runtime`、`test_native_article_embedding` 与 `test_native_media_runtime`。

### 2026-12-21 原生文章分页

只扩大已签名后台文章查询的 ID 返回上限至 50；默认 5、其他场景上限、证据检查、授权的三篇重排与费用边界不变。WordPress 合并本地关键词结果并分页，后续翻页不重发。旧调用方仍取 5 条；回退先切回旧调用方。`test_signed_native_article_projection` 验证去重、截断与重放。开发 SQL 数字缓存首次需加载向量；生产 Zilliz 仍需单独验证检索、词项候选、费用授权与隔离，不能直接切换现有开发授权。

**2026-12-19｜独立文章候选收敛。** 排除生成筛选、第三方重排改造和 Admin 试验。只给受信任的 VL 文章授权复用一份数字向量窗口，不保存查询、标题、正文、响应或权限判断。每次从 SQL 重新选取公开文章，按站点、模型、行 ID、来源、分块、时间和摘要复用；刷新须沿用删除并重插的仓库写法。窗口最多 5000 × 4096 个 double，约 156 MiB/进程另加元数据；重启或换授权需重新加载。M4 同一临时 SQLite 2195 条合成向量，读取+评分旧路径 3027ms，冷 1890ms，热 6 次中位 118.5ms；不含模型、排序展示及 WP，不推断首屏达标。`test_warm_vector_window_rechecks_rows_and_never_reuses_results` 覆盖改版、隐藏、坏维度和跨站。独立索引仍是前置条件：现有站点文档唯一键不含向量空间，不能在旧库混写。

**2026-12-19｜单向量线上模型验收（独立开发进程，未部署）。** M4 使用共享账户，通过隔离站点签名路由验证 VL-8B。合成 12 文 12 问，正例前三 8/8；获授权的 50 篇候选筛出 31 篇公开无密码文章，标题和至多 320 字片段。预标 18 个有目标问题，首条 16/18、前三 17/18；自定义区块教程漏召回，2 个无答案问题均有相似项。共 20 次真实文章查询，每次一次向量，无生成或重排。WP-CLI 运行真实 AJAX 和 Addon，经 SSH 测试桥在隔离 Cloud 重新签名，请求到 WP 权限投影 P50 751ms、P95 1339ms、最大 1440ms，不含浏览器、WP 冷启动和常驻反代。两轮 75 次 Cloud 核销共 ¥0.0055272。已撤销试验密钥、清理试验索引、归档测试站点。不要从小库推断全站表现；先维持单向量，按实际反馈再优化。内容摘要使用 `sha256:` 前缀避免裸十六进制数字片段误报，正文检查不变。

**2026-12-19｜文章单向量签名联调（隔离候选）。** 复用签名同步、队列、搜索和费用记录。独立 development/test 宿主为指定测试站点注入 `ArticleEmbeddingGrant`，API 与 worker 都需要授权。仅允许指定公开文章刷新和原生文章查询；不同时启用文章选择。按运行复制配置，拒绝旧空间，不清库或自动迁移。`tests/api/test_native_article_embedding.py` 用合成文章、SQLite 和 MockTransport 覆盖签名入队到查询和幂等。未部署，未验证线上延迟。

**2026-12-19｜原生文章速度优先，不默认筛选。** 就绪索引每次新查询只计算一次查询向量，保留精确优先、证据过滤、文档去重、最多五条和 WP 本地权限复核。允许弱相关，不把相似度当置信度。新合成题 8 个有答案的问题，纯向量首位 6/8、前三 8/8；3 个双答案问题前五全部覆盖。12 次查询不含建库，供应商耗时中位数约 365 ms，加重排约 561 ms，加 Flash 不重排约 1629 ms；不是页面耗时或图片证据。先验收点击到可操作结果 P50 ≤1 秒、P95 ≤2 秒及前三命中。只有授权真实语料证明排序不足且仍满足延迟目标，再考虑重排。实验另存，不派发生成筛选或事后改序。

状态：开发维护记录。起点 `8f49b4b8`，2026-12-15。先查本页再补分支或恢复旧入口。
每次改变规则归属时，在同一提交记录原因、替代入口、不可合并的差异与验证方法。
需要撤销时按提交反向回退并重跑对应测试；本页不代表部署、生产或人工验收。

## 后续 AI 先查这里

**2026-12-21｜撤下媒体批处理后的停机边界。** 与 `fc870922` 整合时，保留普通队列每次轮询前、Redis 唤醒后、按 ID 读取后及 SQL 兜底领取前的 `stop_requested()`。收到停机请求时允许当前任务完成，未领取的行交给下一进程，不能为了沿用旧停机测试而恢复批次执行器。单图站点并发限制不变。`tests/workers/test_worker_shutdown.py` 已改为模拟普通任务，另跑 `test_runtime_run_lifecycle.py`。候选工作树已对齐 `ff2159aa`，保留上游文章检索改动，未合并到远端或部署。

WordPress 签名托管文本计价从 `provider_execution.requires_native_text_pricing` 查起：同一受控执行类型和候选绑定归属决定接纳、worker 和派发，缺价不改走 USD。按 `run_id` 找冻结候选、日月预占及 `cost_cny`；查看[供应商 §48](provider-simplification.md#48-cny-06去掉旧写方再接入现有人民币账链)的 P2g–h 与未切换范围。

本轮[集成收尾](system-simplification.md#集成收尾2026-12-15)只调整 Python 换行，不改变运行规则；切换和回退不要只看代码版本。

- 跨仓请求顺序查[请求链路地图](../wordpress-ai-request-path-map-v1.md)，供应商、价格、型号身份与旧档位查[供应商简化决策](provider-simplification.md)。历史步骤是决策依据，不代表生产状态。
- 改 HTTP 输入看 [RuntimePayload 与 _build_runtime_request](../../app/api/routes/runtime.py)，改公开控制字段看 [RuntimeRequest](../../app/domain/runtime/models.py)（第 2、3、10 节）。改执行上下文回显只看 [RuntimeRunProjector](../../app/domain/runtime/run_projection.py)。
- [RuntimeService](../../app/domain/runtime/service.py) 中，策略覆盖看 `_apply_commercial_policy_overrides`（第 11 节）；入口与模型校验看 `_validate_runtime_ingress`、`_prepare_model_request`（第 12 节）；队列分派看 `_execute_existing_run`，制品处理看 [artifact_coordination.py](../../app/domain/runtime/artifact_coordination.py)（第 13 节）。
- 改候选顺序、托管主备、超时与重试看第 14–15 节（第 8–9 节为原决策）；实际发请求查 [execute_candidate_chain](../../app/domain/runtime/provider_execution.py)。不要把路由、幂等、商业授权和队列恢复合成一个入口。
- 失败归属看 `execute_candidate_chain` 的 `fail_candidate`（第 16 节）；查重复执行看 [run_lifecycle.py](../../app/domain/runtime/run_lifecycle.py) 的指纹与重放（第 17 节）。
- 托管画像来源、超时与重试的缺省值看第 18–19 节；不要把模型执行预算当作连接或健康检查超时。
- 查询多或主备资格异常看第 20 节；同一尝试的费用/失败证据看第 21 节；后台换模型后旧任务为何仍用原模型看第 22 节。
- 改 SiteKnowledge 的运行预算或 embedding 用量接线，只改 `RuntimeService._site_knowledge_for_run`（[CNY-06b4](provider-simplification.md#cny-06b4siteknowledge-运行接线只改一处2026-12-16仅本机)）。进度与账户额度仍由实际入口决定；WordPress 仅在事实取证时构造服务，不接管运行事务。
- 查适配器 HTTP 单发、同实例重试和换槽差异看第 23 节。专项能力名校验看第 24 节；入队、领取、终态看第 25 节。API 装配、首次和重试响应看第 26 节。诊断汇总和精确运行看第 27 节。

## 1. 执行契约的六个公共字段

普通模型和八个专项路径各自拼装相同的能力名、契约版本、存储模式、超时、重试、保留时间，
容易只改到一条路径。现在只改 [build_base_execution_contract](../../app/domain/runtime/contract_validation.py)，
每次产生独立字典，后三项仍以零为下限。不要把它做成新的校验器或能力注册表。

[专项策略](../../app/domain/runtime/service.py)仍负责各自的 profile 回退、执行模式、数据分类、
队列和写入边界；普通模型保留回调校验、来源证据和单次调用约束。暂停入口仍暂停。
本地对照：八条专项路径 768 组策略快照与改前相同（按 JSON 字段值比较）；
`tests/domain/test_runtime_contract_validation.py` 及八个对应 `tests/api/test_*_runtime.py`
文件合计 181 项通过。快照用于本次对照，不把整份输出固化成新契约。

## 2. 请求归类只走一条分支

以前四个解析器分别遍历相同的能力判断，改一种能力很容易漏掉另一列。现在 `resolve` 和
`execute` 都经 [runtime.py 的 _resolve_runtime_fields](../../app/api/routes/runtime.py)，
按能力一次给出 family、kind、profile 和数据分类。不要恢复逐字段分派或引入第二份路由表。

显式 kind/profile 不一定有效，但普通路径应保留给后续校验；Connector 由服务端映射，
托管生图只强制 profile，不因此扩大托管重试策略。保留 ALT、图片编辑、素材来源及敏感分类差异。
`tests/api/test_runtime_request_mapping.py` 在改前和改后均通过，覆盖上述强制值与默认值差异。
本地另对照 4,032 组请求映射（含未知能力、敏感分类、空值及畸形 operation），结果相同；
请求映射、载荷边界、执行和 WordPress Connector 四个 API 测试文件合计 302 项通过。

## 3. 队列轮询默认值

HTTP 和内部调用原来各复制一次队列配置。改 [models.py 的 polling_queue_backend](../../app/domain/runtime/models.py)
即可调整公共字段；站点知识库默认 5 秒和 Cloud 批处理默认 10 秒各有一个命名常量。
后台图片识别强制使用 10 秒，不跟随批处理调参。每次返回新字典，不在请求间共享可变状态。

不要把默认注入全部移到 API：内部调用可以绕过 HTTP；也不要全部后移，HTTP 校验前需要默认值。
API 只给整批卸载和知识库同步补缺，显式非空配置（包括禁用）不覆盖。保留内部知识库原有适用范围。
本地重复对照 4,800 组请求和策略快照相同；请求映射、知识库、批处理和图片证据 API 83 项通过，
包括显式禁用、inline 和三条排队响应的间隔。暂停实现的测试夹具不代表恢复产品入口。

## 4–5. 直达候选执行器，测试守住职责而不是转发函数

`RuntimeService._execute_candidate_chain` 只把 `connector_envelope` 改名为 `finalization_context`，
导致查找真实执行点多一次跳转。实时请求和队列恢复现在都直接进入
[RuntimeProviderExecutionService.execute_candidate_chain](../../app/domain/runtime/provider_execution.py)。
输入准备、会话提交和失败恢复仍在各调用方；预算、重试、备用切换和 Provider 调用仍在执行器。

三个测试文件原来要求该私有方法存在，甚至检查只有一条语句。删除这些形状要求，保留对
委派、依赖方向、禁止直接 Provider 调用、用量和仓储边界的检查。不要为满足旧断言恢复空壳。
本地 `test_runtime_{provider_execution,result_normalization,run_lifecycle}` 及同步幂等、队列完成、
Connector 主备和用量行为回归合计 59 项通过。实现与对应测试必须一起回退。

## 6–7. 供应商开关：只退役 MiniMax 的空开关

2026-12-15 逐项核对 `app`、测试、脚本、Compose 和动态字段访问。`minimax_provider_enabled`
仅有 Settings 声明和 13 处测试赋值。改前在 test 环境分别设 true/false，Settings 值不同，
两次均未注册 MiniMax。已移除字段和无效夹具。旧 `NPCINK_CLOUD_MINIMAX_PROVIDER_ENABLED`
按 Settings 的 extra=ignore 忽略（不再校验该旧值）；仓库外直接读取 Python 属性的调用方未核实。

不要恢复环境开关来修复模型不可用。查 [registry.py](../../app/adapters/providers/registry.py)
的启用连接、来源角色、凭据与类型映射；地址、超时、语音默认值与生产凭据限制仍有效。
LiteLLM、vLLM、OpenRouter 的旧校验和透传已在[后续供应商简化](provider-simplification.md)退役；TEI 已另批退役，SiliconFlow 仍有知识库消费者。不改生产配置，不恢复音频入口。

本地 `test_provider_connection_audio_output_hosts_round_trip_into_minimax_adapter` 加入反例：
旧开关为真不能凭空注册，旧开关为假不阻断已启用连接。注册、上游、音频、供应商 API、
暂停及安全配置六个测试文件合计 290 项通过。

## 8. 重试决策与真实调用次数

`resolve` 和 `execute` 以前分别应用契约、托管配置和路由快照；快照构造还会将固定槽位重试清零。
现在 [RuntimeService._build_model_policy](../../app/domain/runtime/service.py) 统一两条路径的策略顺序，
不再让快照决定重试。商业覆盖仍在原授权位置执行并经 `enforce_policy_within_execution_contract`
校验，不能把授权、幂等重放和提交顺序也合并。专项路径零次重试仍是有效的显式值。

排障时区分契约上限 `execution_contract.retry_max`、策略对外字段 `retry_max` 和执行器消费的
`max_retries`。固定槽位原先在商业覆盖前将后两者归零，第 15 节改为覆盖校验后归零，不篡改托管契约上限。单槽位不重试
不等于不可切备用；Toolbox 显式单次调用还要阻止适配器内部重发，不能与省略重试参数等同。

`test_connector_model_slots_bound_dispatch_and_usage` 现同时核对预解析不调模型、计划与落库策略、
实际请求和用量。改前 13 个案例已通过；改后连同契约、事务、执行器及执行 API 回归 177 项通过，
本批筛掉两个回调 worker 用例，已在第 9 步完整复验。

## 9. 超时与备用模型

旧实现先按开关过滤候选，之后再读一次开关写策略；二者可能各自演化。改固定槽位顺序与备用资格时只改
`RuntimeService._select_connector_slots`：原地筛候选并返回对应的策略字段，无固定槽位返回空字典。
仅布尔真允许第二个槽位；主模型不可用时仍以配置的第一槽标记主模型，不能把备用误记为主模型。
过滤无候选仍报 `routing.no_candidates`。不得把固定槽位扩大到所有 Connector 任务。

[WordPressOperationRuntime.apply_managed_policy](../../app/domain/wordpress_ai_connector/runtime.py)
只构造一份共享的托管字段，同时投影到策略和执行契约。执行用原始毫秒，契约秒数向上取整，
不把毫秒或备用开关写进契约。商业覆盖仍须单独校验；故障能否切换由执行器按错误类型判断，
不能因有备用就重放超时请求。旧队列记录仍用已存快照，不按当前配置重写。

本地 14 个主备案例改前通过，新增关闭备用遇 503、无可用槽的预解析对照。最终定向回归
602 项通过（执行 API 含两个回调 worker、请求映射和边界、Connector API、托管操作、
事务、契约、暂停及执行器），含 12,001 毫秒投影为 13 秒的测试；4,800 组原始对照仍一致。

## 10. HTTP 请求不重复解析，公开上下文只有一份（2026-12-15）

- `execution_pattern` 已由 `RuntimePayload` 的枚举和跨字段校验决定。删掉第二个逐值判断及仅供该判断使用的异常、无调用的公开模式常量。非法模式和非图片来源的 `step_offload` 仍在 HTTP 校验阶段拒绝（422）；仅两种图片来源允许该内部模式，公开仍显示 `inline`。不支持绕过验证构造 HTTP 对象。
- `policy` 原来在 API、请求对象、默认策略合并处重复过滤。移除 API 的 `to_runtime_policy`，直接排除空值。`RuntimeRequest` 明确只接受 `allow_fallback`，保留显式 false 与未传的区别；任务后端只构造允许的四个字段，不再对构造结果重复过滤。删除两份重复字段集合。保留 HTTP 未知字段和治理字段拒绝、内部可变对象在合并和契约边界的防御性过滤。勿将客户端字典整包覆盖路由策略。
- `resolve`、`execute` 原来各自拼八个字段，现在与结果查询和回调共用 `build_execution_context_payload`。预解析取请求值，执行和重放取记录（包括存储方式）；不要把当前请求值用来覆盖历史。合并同一接口内相同的异常映射，路由错误仍为 400，业务错误保留原状态码。认证范围、幂等要求和线程限流保持独立。
- [请求映射对照](../../tests/api/test_runtime_request_mapping.py)改前改后 11 项通过；[上下文对照](../../tests/domain/test_runtime_run_projection.py)覆盖内部执行模式、存储差异和白名单输出。含执行、队列、事务与契约共六文件 196 项通过，Ruff 与 4 个应用文件 mypy 通过。回退本节一起恢复 API 与投影接口；只有对外契约确需分化时才拆字段，不恢复形同空转的解析器。

## 11. 策略可收窄，不能改写用来校验的原始契约（2026-12-15）

- 本地发现：`apply_execution_contract` 在策略和 `execution_contract` 中引用同一份 `task_backend`。原先 `_apply_commercial_policy_overrides` 浅拷贝顶层后对内层执行 `update`，同时改掉了校验依据。旧测试直接构造两份独立字典，没覆盖这条实际路径。没有检查生产配置，不推断生产影响。
- [RuntimeService](../../app/domain/runtime/service.py) 现在用字典合并产生新的生效值，不就地修改请求、默认策略或原始契约。哪些覆盖允许生效仍只由 [enforce_policy_within_execution_contract](../../app/domain/runtime/contract_validation.py) 判断；不改变商业授权、额度、价格、回调登记与计费时序。旧队列快照不回填。
- [事务反例](../../tests/domain/test_runtime_provider_transactions.py)：模拟授权返回打开已关闭的后端、替换队列模式、扩大回调模式，普通和 worker 会话的 `resolve`、`execute` 均须返回 `runtime.contract_override_out_of_range`，执行不创建 Run 或调用记录。合法关闭后端仍保留原始证据。改前 8 个用例均失败，改后含事务、队列、契约、执行器与执行 API 五文件 193 项通过，Ruff/mypy 通过。
- 代价：曾依赖越界覆盖的配置将明确失败。发布前检查实际覆盖项，按原契约纠正配置；回退本提交会重新引入引用共享风险。只有明确修订契约时才允许扩大覆盖，不得通过修改原字典绕开校验。

## 12. 预解析与执行共享校验，不共享副作用（2026-12-15）

- [RuntimeService](../../app/domain/runtime/service.py) 原来两次维护暂停、文章审阅、敏感数据、图片制品存储和模型契约判断。现在通用入口只改 `_validate_runtime_ingress`；普通模型的音频、图片、Connector 输入只改 `_prepare_model_request`。校验细节仍由 [RuntimeContractValidator](../../app/domain/runtime/contract_validation.py) 负责。执行前先分流确定性格式化等专项任务，不让它们误进模型调用。
- 新请求与已存 Run 的图片制品判断原来分别写了相同的编辑画像字符串。现在 `_requires_image_artifact` 共用正式画像常量，覆盖直接生图、Connector 编辑，不把所有 Connector 图片任务当成直接生图。输入存储检查、翻译和结果制品处理采用同一范围，不开启暂停入口。
- 同步执行直接使用已经校验的 Connector 输入，不再重新按能力判型并以空字典兜底。`resolve` 的 `candidates` 和 `selected_candidate` 读刚生成的 `routing_candidates`，不再重新序列化一遍；内存中它们是同一份只读用途的数据，不得单独修改其中一路。对外 JSON 字段不删。
- **不能合并**：执行先核对站点与幂等重放，再查新候选、校验制品并授权；预解析不创建 Run。Worker 恢复的是跨时间边界的持久化输入，必须重新核对暂停、站点、契约与制品，不得把它当成重复解析删掉。保留旧指纹重放和失败处理。若回退同步恢复两条入口与调用地图；只有新契约确需不同校验次序时才拆分。
- 同步更正[请求链路地图](../wordpress-ai-request-path-map-v1.md)中已过期的客户端画像决定权、初始队列状态、站点证据顺序和适配器列表，保留原跨仓来源。未做跨仓实机验收。[Connector 双入口对照](../../tests/api/test_wordpress_ai_connector_runtime.py)含无效契约、主备与快照 27 项改前改后通过。执行、队列、重放、格式化、图片、暂停和契约等十文件 451 项通过，Ruff/mypy 通过。

## 13. 分派直接查能力集合，制品处理直达协调服务（2026-12-15）

- 原来要从请求和队列分别跳到 17 个私有方法，才能看到同一类能力归属。现在 `execute`、`_execute_existing_run` 和重试等路径直接查已有的 `*_ABILITIES`，改成员只改所属集合。不新增注册表，不改变分派顺序。保留需要结合画像或任务的图片制品、Connector 托管判断。
- `_SKIP_AUTO_SEARCH_ESTIMATE` 取代轮询七个方法，仅决定是否跳过自动搜索的额度预估，不代表搜索权限或执行分派。保留原七组范围，不把媒体治理审计追加进去。
- 保留[历史清单 RUN-04](../refactor-deletion-inventory-v1.md)作为提取前记录。删除三个只转发参数的私有方法：队列直接调用制品协调服务的 `execute_media_derivative_run`，`_finalize_provider_output` 直接调用图片、音频制品方法，各自转换错误。公开上传、入队和可用性检查不变。`_process_media_batch_item` 仍须延迟访问批处理对象，因为生命周期服务先构造，批处理对象反过来依赖它。
- 本地对照 23 个能力名（含未知与空串），17 项判断共 391 次及 23 次预估分支判断均与改前一致，不是实际费用验证。[制品测试](../../tests/domain/test_runtime_artifact_coordination_characterization.py)改查真实处理和分派，不再要求保留空转发层。制品、队列、执行及专项 API 等 16 文件 280 项通过，Ruff/mypy 通过。
- 回退时同步恢复调用点与测试。只有出现独立校验、数据转换或生命周期要求才重新提取方法，不因历史清单里的名字恢复包装层。

## 14. 普通画像偏好与固定主备只排一次（2026-12-15）

- 本地双候选反例：普通画像配置 `preferred_instance_id=backup` 时，`resolve` 显示 primary，`execute` 实际调用 backup。移除仅执行使用的 `_prefer_routing_candidate`，两者在各自原来的时点调用 [RuntimeService._resolve_model_route](../../app/domain/runtime/service.py)。先按连接、资格和健康筛选；固定槽位仍由 `_select_connector_slots` 决定，不受偏好影响。其他路径仅将画像指定且已有的候选稳定前移，未绑定或空偏好保持原序。策略合并移到 `_build_model_policy`，不读取客户端实例偏好。
- 改变的是预解析展示，不切换实际模型。不保证两次请求之间配置或健康不变；不重排旧队列，也不为暂停的音频预览开放字段。只有明确改变画像契约才拆分排序，回退将恢复预解析偏差。
- [双候选实测](../../tests/domain/test_runtime_provider_execution_characterization.py)三例改前一例失败，改后全过；[固定槽位](../../tests/api/test_wordpress_ai_connector_runtime.py)同时注入相反偏好。连同事务、队列和执行 API 五文件 372 项通过，Ruff/mypy 通过。未核实实际环境是否配置偏好。

## 15. 秒级配置只换算一次，固定槽位不能被覆盖为重试（2026-12-15）

- 普通模型与八类专项策略曾分别换算秒数、复制重试字段。现在只改 [policy_with_execution_limits](../../app/domain/runtime/contract_validation.py)，函数复制一份基础策略，去掉七处多余复制。零超时沿用默认，显式零重试关闭重试，缺失重试不覆盖默认。托管画像相反，从精确毫秒向上取整展示秒数（12,001 ms → 13 s），不能用展示值反算。执行器的共享截止时间、队列租约和过期回收不是同一超时，不合并。
- [本地反例](../../tests/api/test_wordpress_ai_connector_runtime.py) `test_commercial_override_cannot_reopen_connector_slot_retries`：托管画像上限 1，模拟授权回传重试 1，限流时改前同一实例调用两次。改后 `_select_connector_slots` 只确定槽位和备用资格；`enforce_policy_within_execution_contract` 先拒绝超契约覆盖，再把固定槽位的 `retry_max`、`max_retries` 同时归零。实际只调用一次，画像上限仍为 1。Toolbox 单次调用另禁备用，固定槽位仍允许约定错误切备用。未改商业配置或重新解释旧队列快照。
- [契约测试](../../tests/domain/test_runtime_contract_validation.py)、主备、共享时间预算、八类专项等 13 文件 467 项通过，Ruff/mypy 通过。未核实线上是否有此组合，发布前核对覆盖项和存量队列。若回退，重试可被重新打开；要恢复同槽重试，须先明确重复费用和调用次数契约。

## 16. 失败归属只写一处，错误处置保留差异（2026-12-15）

- 同步与队列模型调用已共用 [execute_candidate_chain](../../app/domain/runtime/provider_execution.py)，不需要新状态机。缺适配器、预算拒绝、上游错误、输出拒绝、制品失败、候选耗尽六处各自拼接终态。现在由内部 `fail_candidate` 记录同一份厂商、型号、实例和备用标记；耗尽时取最后实际失败的候选。数据库状态和回调仍由原生命周期服务管理。
- 输出被拒时，截断和过大只判断一次，两者均不重试、不换备用。不合并不同阶段的错误脱敏、是否产生用量、预算对账及取消检查。制品落地失败仍保留已经成功的模型调用证据。回退只还原失败写入点；除非字段语义不同，不要重建分支各自的归属逻辑。
- [备用输出反例](../../tests/domain/test_runtime_provider_execution.py)：主适配器缺失、第二候选返回不完整或过大、仍有第三候选时，改前改后均只有一次调用，失败证据归第二候选。执行器、事务、生命周期、队列、投影、派发与执行 API 等八文件 213 项通过，Ruff/mypy 通过。

## 17. 幂等指纹去掉冗余开关，保留有消费者的旧算法（2026-12-15）

- 普通模型原来要传空策略再用 `client_identity=True` 表示忽略它。现在 [build_request_fingerprint](../../app/domain/runtime/run_lifecycle.py) 不传策略即取请求自身与控制字段；显式传策略（包括 `{}`）仍按策略快照计算。版本值只定义在 `CLIENT_REQUEST_IDENTITY_VERSION`，供生成、新记录标记、重放和升级共用。不要只改常量就升级版本，须先设计旧记录匹配与迁移。
- 旧算法仍用于专项请求（含内容格式化）、旧模型重放校验。旧记录要核验原路由证据、画像和控制字段，匹配才升级；路由候选不可用不应阻断重放，控制字段不符也不能借机升级。媒体衍生指纹另含源文件校验和，保持独立。回退只还原调用签名与版本引用，不改持久化数据。移除条件见下方历史幂等条目，专项算法需要另查调用方。
- [三份固定摘要](../../tests/domain/test_runtime_run_lifecycle.py)取自改前普通请求、非空与空策略；[旧记录事务测试](../../tests/domain/test_runtime_provider_transactions.py)先改超时触发冲突，确认原指纹未变，再禁止当前路由查询并重放原请求，只调用一次模型。三项改前改后通过；生命周期、事务、队列、制品、执行与专项 API 八文件 239 项通过；整理读取后含内容格式化三文件复跑 64 项通过，Ruff/mypy 通过。

## 18. 托管画像从哪里来（2026-12-15）

`WordPressOperationRuntime.apply_managed_policy` 只核验已标记的托管策略。目录、Admin 和执行共用同一份平台契约，仍拒绝缺字段或版本漂移，不把普通画像当作托管画像。人工保存的优先级、M4 脚本边界与验证见[供应商第 22 节](provider-simplification.md)。

共享模型只维护一份初始化排序；编辑、分类、视觉和 `text.ai` 仍有独立策略，见[供应商第 25 节](provider-simplification.md)。路由只传数据库地址和实际执行供应商集合，不接收整份 Settings；模型许可与旧连接超时的区别见同文第 26–27 节。

## 19. 读取模型预算和运行数字（2026-12-15）

- 九处同体转换（含 Connector、诊断和后台读出）收回 [runtime_int](../../app/domain/runtime/models.py)。布尔转 0/1，浮点截断，字符串按整数读，无法识别时取调用方缺省值。不替换请求校验、金额或其他不同的解析器。每份原实现用 15 种输入 × 5 个缺省值对照，共 675 组一致。
- `model_timeout_ms` 最低 1 ms，`model_max_retries` 最低 0；只负责读取，不决定是否允许重试。普通执行缺省见 `DEFAULT_MODEL_TIMEOUT_MS`。图片翻译与规划在 `_resolve_image_prompt_planner_candidate` 共用缺省 12 秒，仅在缺失或不可解析时采用，不截断已配预算。Connector 留存精确毫秒，派生秒数向上取整。固定主备仍按第 15 节限制。
- 不改公开请求中零值的继承语义、工作租约、孤儿宽限、回调和探测超时。各层优先级见[供应商第 23 节](provider-simplification.md)。本地执行/诊断/队列等 15 文件 368 项通过，补充后台读出与预算边界后三文件 68 项通过（有重复），Ruff、12 个应用文件 mypy 通过。回退同步还原规划返回值与两处调用；除非需要不同解析语义，不再复制转换方法。

## 20. 从绑定到可执行候选（2026-12-15）

[RoutingService.resolve](../../app/domain/routing/service.py)按保存顺序读取实例，模型只按 ID 查。改目录查询与推荐排序先查[供应商第 28 节](provider-simplification.md)。不得将数据库返回顺序当作主备顺序。

路由按顺序检查目录许可、实际执行适配器、精确能力证据和文本兼容性。删除单调用判断 `_provider_is_executable`，仍保留未提供执行集合时的原语义；`hosted_router.v1` 只从 `RoutingResolution` 默认值写入，不改旧快照。连接及证据读取的边界、反例、验证和回退见[供应商第 29 节](provider-simplification.md)。

## 21. 每次模型尝试只组装一次调用证据（2026-12-15）

- [ProviderCallEvidenceCommand](../../app/domain/runtime/provider_execution.py) 的 `from_result`、`from_error` 分别负责已返回的结果和执行异常。普通调用、图片翻译与规划不再重复填身份、用量、费用、重试、备用及超时延迟。删除两层私有记录方法；主链在决定是否重试或切换前调用 `record_provider_call`。输出被拒仍记录已发生的消耗，只有拒绝时才叠加拒绝信息；最终制品处理失败不是第二次调用。
- [RuntimeService](../../app/domain/runtime/service.py) 的 `_source_call_evidence` 统一七处外部来源记录，身份来自实际来源，不用父运行的模型。图片识别传 token；独立搜索和图片识别显式传原预算凭据。自动搜索保留原记录方式，`source_type` 和 `intent` 都来自同一意图，不再传两次。嵌入的区域、异常延迟及确定性批处理身份不同，仍独立。未改定价、扣费、预算预留/核销、事务提交或失败分派。
- 不把执行器改成直接依赖路由、图片或商业服务。`ProviderCandidate` 与回调协议在[提取边界测试](../../tests/domain/test_runtime_provider_execution.py)保护下隔离这些依赖；公共运行查询门面另有[生命周期契约](../../tests/domain/test_runtime_run_lifecycle.py)。去掉没有责任的转发，不为减行数删掉隔离边界。
- `RuntimeService` 改写的 11 个构造点 × 24 组异常码、来源码、预算凭据与重试输入，共 264 组新旧命令一致。拒绝后切备用用例改前改后各记两条，费用与上下文一致。执行器、事务、队列、预算、搜索、图像与 Connector 等十文件 494 项，Ruff/mypy 通过。回退还原命令构造与所有调用方；只有证据语义不同才增加分支，不复制整条记录流程。

## 22. 旧队列的候选只在读入时兼容（2026-12-15）

- 新请求 `RuntimeService._resolve_model_route` 选路，`_apply_routing_snapshot` 明确写入公开候选字段，不把内部对象全部序列化。普通队列 `_execute_existing_run` 先读快照；`_deserialize_routing_candidates` 一次遍历保留有供应商、型号、实例身份的候选和原顺序，旧价格字符串仍转换，非正上下文窗口和缺失的缓存价仍为 `None`。执行器只读 `ProviderCandidate` 已声明字段，不再为同样三个字段重复做动态查找。图像识别另保留缺快照时按 `vision` 解析的差异。
- **查调用先看 `run_id` 下的 `provider_call_records`**。本地普通文本任务中，快照缺失或无有效身份时会按当前路由补候选发出请求。最初假设补出的快照必定写回，六例中四例不成立：关闭 autoflush 的会话中，取消检查经 `refresh_run` 刷新了未落库的策略。实际发送的模型和记录一致。这里不是迁移保证；不通过提前提交、跳过取消检查或覆盖旧快照来“修复”。旧指纹还依赖历史证据，见第 17 节。未查线上存量。
- [队列对照](../../tests/domain/test_runtime_provider_transactions.py) `test_worker_uses_saved_candidates_before_legacy_resolution` 在普通/worker 会话各覆盖三种快照，改前改后均验证发送请求与单条持久调用记录；有效旧槽禁止重新选路。864 组历史解析结果一致；执行器、事务、队列、生命周期、图像识别和契约七文件 143 项及 Ruff/mypy 通过。回退还原读取和执行字段访问，不改历史数据。删除缺快照回退前须核查所有可领取、可重试记录和写入版本；若要持久修复，先定义历史幂等、取消和预算的一致性要求，单独验证。

## 23. 一次 HTTP 派发、同实例重试和换实例是三个决定（2026-12-16，CNY-06c1）

OpenAI 适配器只按原配置发一次首包，400 不改参数、不重发。[供应商 §33](provider-simplification.md#33-一次适配器执行只发一次模型请求2026-12-16cny-06c1) 记录已退役的参数兼容逻辑。签名 API 单发及内联／队列 Responses 用 Mock HTTP 验证；详见[供应商 §48](provider-simplification.md#cny-06c1openai-适配器不暗中重发2026-12-16仅本机)。

同实例重试和换实例仍只改 [execute_candidate_chain](../../app/domain/runtime/provider_execution.py)。普通上游异常同时看剩余次数、异常标记和分类；固定槽上游失败仅 endpoint_not_found 或带 HTTP 503 证据的 upstream_unavailable 允许按配置换槽。Toolbox `execution_contract.single_provider_attempt` 仍禁止运行层重试和备用，删除的只是适配器字段透传。预算拒绝、未派发、输出拒绝和制品落地失败不等同于上游异常；保留已有费用证据、脱敏与不同处置。首次派发建立共享截止时间，后续尝试在预检前及事务提交后分别看剩余预算，后者还负责过期时释放预占，不能删除其一。原 04 批次的 471 项定向证据包含这两类运行层决策；06c1 不改事务或计费，也不补 HTTP 失败用量。改变重放边界前须证明不会重复扣费。

[供应商 §48／CNY-06d1](provider-simplification.md#cny-06d1隔离-cny-文本共用一个输出上限2026-12-16) 在隔离 CNY 文本预占前规范化一次输出上限，供已有上下文检查和适配器共用。首次回执才交出该请求，重放不授权出站；不改上述实际执行、重试或换槽策略。

[供应商 §48／CNY-06d2](provider-simplification.md#cny-06d2文本输入估算计入一次有效输出-schema2026-12-16) 让共享文本上下文和隔离 CNY 预占计入同一份有效输出 schema。以前漏算的超长 schema 现可在出站前被拒绝；隔离 CNY 预检拒绝不占额度，旧 USD 仍先预占后预检并保留原诊断。协议、旧 USD 金额和非文本预检不变。

[供应商 §48／CNY-06e1](provider-simplification.md#cny-06e1同一次文本响应共用可信用量证据2026-12-16) 将适配器的可信用量放在结果和异常的独立内部字段。非 2xx 和无效终态都能携带用量，但旧调用记录、预算结算、重试和换槽不读它；下一批仅接隔离 CNY。

[供应商 §48／CNY-06e2](provider-simplification.md#cny-06e2隔离原生结算仅用当次适配器的可信用量2026-12-16) 在既有隔离结算入口用候选、原回执和适配器的类型化用量生成调用及计量。首次结算需要匹配的规范请求，已结重放无需请求。旧执行链不读此字段，失败释放仍限确定未派发；不变更调用、重试或换槽策略。

## 24. 能力名只由对应专项契约验证（2026-12-15，05）

批处理、图源、音频、图像、媒体批次、媒体治理、站点分析、图像上下文和搜索的 `contracts.py` 首先按各自 `*_ABILITIES` 拒绝未知能力。[RuntimeContractValidator](../../app/domain/runtime/contract_validation.py) 调用同一契约后又查一次同一集合，第二个拒绝分支不可达。删除九处判断及对应导入；能力和报错改专项契约，Runtime 继续转译异常、判断执行模式和公共上限。任务分派与校验不是同一职责。

保留 `RuntimeRequest` 构造与使用时的策略、后端白名单：对象可在构造后改动（见事务测试），进入商业覆盖前的原始契约还要独立保存；显式零、缺省与关闭不互换。九个新增反例同时给错能力、版本、载荷、执行模式和超时，验证错误码与消息优先级。改前契约文件 49 项通过；改后含上述专项、暂停、事务、输入边界的 15 文件 414 项通过，1 条 Starlette 弃用警告，Ruff/mypy 通过。按本批回退；只有专项改为接受开放能力而 Runtime 仍须限制时才另设判断。

## 25. 入队、领取与终态是三个不同决定（2026-12-15，07）

- **入队**只改 [uses_run_queue](../../app/domain/runtime/models.py)：整个任务卸载且后端启用。预解析、模型执行、站点知识、Cloud 批处理和状态投影原先各自判断；去掉后两种业务在授权前算完即被覆盖的结果。`public_cancel=false` 只禁止公开取消；后台图片识别仍按独立策略排队。
- **领取**只改 [RuntimeRepository._claimable_run_filter](../../app/adapters/repositories/runtime_repository.py)：有信号与轮询均须 queued、到期且非媒体批次。轮询选择最早任务和原子 UPDATE 使用同一条件，保留两处 SQL 检查，避免并发重复领取。未动媒体站点限额、排除列表、锁、租约、信号仅唤醒、任务提交与取消刷新时机。旧快照恢复见第 22 节，不重写历史。
- **成功、失败、取消后的公共字段**只改同仓储 `_finish_run`：正 TTL 从终态开始算，原先 full_store 与其他模式完全相同；用 `runtime_int` 替代同义解析器。统一清执行密文、处理输入留存、回调和 flush，不提交。只清 no_store/result_only 输入，不推断历史未知模式。各终态单独写结果、错误、归属和取消时间。可派发回调需有效地址（兼容顶层地址），不能等同投影里的回调对象是否存在。

改前四个生命周期文件 58 项及补充批次排除断言通过。改前后 1,500 组终态字段、72 组入队/展示/取消一致。改后队列、回调、执行、事务、专项及 worker 等 12 文件 291 项通过，1 条 Starlette 弃用警告，Ruff/mypy 通过。仅本地，未证明 PG 并发与线上历史数据。按本批回退，无迁移；只有明确不同的领取条件或留存契约才分叉，不能增设提前提交来修复旧快照。

## 26. 路由只保留自己的权限和外层协议（2026-12-15，10）

- 原来三个路由文件四次组装服务。[runtime_service_for_request](../../app/api/runtime_route_support.py) 统一数据库、队列和回调参数。resolve、execute、媒体与手动重试显式解析执行适配器；查询、取消、repair 仍走构造器默认值，不引入动态连接读取。不要把请求期实例改成全局缓存。
- 首次 execute 的 `data` 和手动重试的 `data.retry_run` 原来各列 21 个字段；现在只改 [RuntimeRunProjector.build_execution_response_payload](../../app/domain/runtime/run_projection.py)，使用已记录的八项上下文。禁止自动序列化整个内部对象。重试 m1 的来源和边界、执行 m2、各自的鉴权、幂等、线程池和 trace 不合并。
- [runtime](../../app/api/routes/runtime.py) 区分站点不匹配和业务错误。 [runs](../../app/api/routes/runs.py) 只捕获各端点原有异常，HTTP 状态由领域错误提供；按幂等键未命中仍回空 ID，repair 审计错误不套通用模板。
- 改前 5 项通过；静态对照两份旧字段与新投影，另验重试字段集、上下文一致但 run_id 不同。改后 API、媒体、投影、注册与暂停 619 项通过，Ruff/mypy 通过。Starlette 弃用及媒体测试故意打断关闭时析构告警各一条，后者已在总表 17 修复。回退须同时还原路由与投影；只在外部协议或装配依赖真正分化时拆开。
- 20 复查补正：联合回归发现 `runtime_route_support.py` 没有登记 PR 影响范围，触发未知 API 模块全选和契约失败。现在 [API_IMPACT_SPECS](../../scripts/select-pr-backend-tests.py) 直接取 runtime、runs、media_derivatives 三个使用方的并集，不复制用例清单。[选择器契约](../../tests/contract/test_select_pr_backend_tests.py)同时约束商业、运行装配和未知模块兜底；新增调用方须核对覆盖。只有装配文件移除或调用方改变才撤销或调整映射，不能删全模块清点断言。修正前新增反例与清点各失败一项；修正后选择器与 CI 效率契约 119 项、选中的 16 个 API 文件 574 项通过。

## 27. Web 与 CLI 引用同一组运行，不混用分母（2026-12-15，13）

- [命令和取证步骤](../../cli/README.md) → [只读白名单](../../app/api/admin_cli_auth.py) → [service 路由](../../app/api/routes/service.py) → `RuntimeService.get_runtime_telemetry_diagnostics` / `get_runtime_run_evidence`。同站点、时间和能力（族/名称/画像）在 [telemetry_evidence](../../app/domain/runtime/telemetry_evidence.py) 改 `observed_runs`，计量关联改 `metered_runs`。精确 run_id 必须带 site_id，在限条前匹配。`since` 收紧而不放宽滚动窗。
- 汇总原来九次 `setdefault` 即使命中也建空组；改为首次遇到该维度值才初始化。运行与调用共用三个维度，调用另有供应商/模型；计量只有族和执行种类，优先关联运行，原始键不额外修剪。删去分组内仅写入再丢弃的两套 ID；覆盖率仍按最多 5,000 次运行关联**所有**调用和计量，不用展示的各 10,000 条事件算覆盖。能力告警先全量分组再截展示。
- 精确证据原来整批加载调用和计量对象，只为计数和判断存在。现在数据库按运行计数和取去重 ID。不返回正文或新增成本字段。固定时钟 SQLite 样本 30 份汇总和 150 份明细完整输出相同；空组构造 3,364→212，明细加载的调用/计量 ORM 对象 614/290→0/0（不是查询数或生产性能）。
- 注意反例：失败调用数≠涉及的运行数。汇总按窗口内调用且错误码非空，异常明细按窗口内运行关联 `IS NOT NULL` 的调用，空串、跨窗调用和截断可能导致不同；计量事件展示也只有时间下限，不能以此断言覆盖错误。未知 `issue_code` 的直接 API 请求未施加异常筛选，CLI 有固定选项。改变这些行为需另审外部契约，见总表 19。
- 本地改前新增站点隔离、三种能力匹配、10,002 次调用仍准确计数的断言通过。改后 180 份对照及 77 项 API/领域、50 项 CLI 通过，Ruff/mypy 通过。回退同批服务与查询函数，无持久化修改；仅在范围或分母确有变更时另建查询。

- **P2b 诊断和结果读方：** `provider_cost_cny` 是唯一金额；缓存费率模式、上下文预检和计量／调用覆盖数保留。遥测在相同运行数和调用数下按组名排序，不以旧美元或未知价格分组，事件数仍包含金额事件。`runs/{id}/result` 不再重复返回 `provider_calls[].cost`，保留原授权和重试归属；CLI JSON 不加分支。旧金额仍只供既有缺快照和预检非零判断，不做新汇总，不改预算或写入。

## 第三阶段：产品取舍清单，不是删除授权

以下是 2026-12-15 依据代码的判断，不推断生产流量。没有明确消费方或替代证据之前，不因名字相似删除。

| 候选 | 建议、依据与重新评估条件 |
| --- | --- |
| 低频自定义：音频预览指定实例 | 优先请操作者决定是否放弃。暂停的 [音频工作台](../../app/domain/audio_generation/workbench.py) 校验 `preview_instance_id` 并写入偏好，但 [RuntimeRequest](../../app/domain/runtime/models.py) 仅放行 `allow_fallback`。这不证明数据库默认策略没有偏好。先查已存 profile 和外部调用方；不为旧预览扩大公开策略白名单。 |
| 长期暂停的音频、夜间巡检和批量媒体 | 继续[可逆暂停](../reversible-feature-pauses-v1.md)，不据此删除实现、历史查询、计费证据或单图另存例外。永久退役须另行确认调用方、历史记录读取和恢复方案；不新建开关。 |
| Admin 运行观测与 CLI | [CLI](../../cli/README.md) 保留运行、错误和独立 Agent 反馈。V16 核实编辑质量与采纳统计均无在用生产者，分别退役，并非 CLI 替代 Web。见[台账](../admin-information-hierarchy-implementation-ledger.md)。 |
| 历史幂等兼容 | 保留 [run_lifecycle.py](../../app/domain/runtime/run_lifecycle.py) 的旧指纹匹配。它可在当前候选失效后识别旧请求并升级记录，删掉会破坏重放。先证明保留窗口内无旧记录，核对[兼容约定](../compatibility-matrix.md)并重跑 `test_legacy_identity_can_replay_and_upgrade_without_current_candidates`。 |

## 第 1–9 节本地复验入口

应用改动截至 `f12c10d1`，`pnpm run check:changed` 通过（含发布策略检查、Ruff、六个应用文件的
mypy 和 419 项测试）。另查网页搜索、图片来源、批量媒体、站点分析、文章审阅、内容格式、
上游适配与安全配置共 158 项，以及可维护性和健康契约 15 项。各轮测试存在重叠，不相加；
FastAPI TestClient 有既有的 Starlette 弃用提示。没有付费调用、共享环境验收或生产变更。

## 第 10–13 节本地复验入口（2026-12-15）

按节查 `git show`：`2a4feb3b` 请求与回显 → `eca22695` 契约覆盖修复 → `fc0a13ae` 入口校验 → `e1a26aa0` 分派与制品。第 11 节是独立的正确性修复，回退其他简化时不要一并撤销。

截至 `e1a26aa0`，本分支 `pnpm run check:changed` 通过，包括先前供应商改动：888 项 Python 测试、Ruff、30 个应用文件 mypy、发布策略、前端类型与 ESLint、Admin 静态契约。分节测试与分支检查重叠，不累加。仍有一条 Starlette TestClient 弃用提示。本轮未改真实配置、未付费调用；未验证生产覆盖项，不代表 CI、M4 或人工验收。

## 第 14–17 节本地复验入口（2026-12-15）

`git show` 按节查：`4780e3d6` 普通画像预解析与执行排序 → `a7b1163d` 覆盖后限制同槽重试 → `a5a72d2f` 失败归属 → `195383cb` 指纹兼容。前两项分别修复本地反例，不因撤回后两项整理而一并回退。发布前只读核对普通画像实例偏好、固定主备的重试覆盖和存量队列，不凭测试推断实际配置或历史费用。

截至 `195383cb`，分支 `pnpm run check:changed` 通过：938 项 Python 测试（分节结果有重叠，不累加），Ruff、32 个应用文件 mypy、发布策略、前端类型与 ESLint、Admin 静态契约均通过。保留一条 Starlette TestClient 弃用提示。仅本地模拟，未改真实模型配置，未做付费调用、CI、M4、生产或人工验收。

[供应商 §48／CNY-06g1](provider-simplification.md#cny-06g1隔离原生文本只由活结算单写2026-12-16) 删除普通调用命令的 CNY 字段。隔离写入只使用原双期预算保存点内一次性消费的结算证据，父 run／可信 token 不匹配或未计量都回滚；重复结算只读回原调用，历史投影不变。

[供应商 §48／CNY-06h1](provider-simplification.md#cny-06h1候选链接入隔离原生预算2026-12-16) 将隔离候选链的冻结顺序、协议和双期回执接入现有执行循环；普通 USD 候选不变，外部 RuntimeService 接纳拦截仍保留。

[供应商 §48／CNY-06h2](provider-simplification.md#cny-06h2原生候选只携带人民币报价2026-12-16) 将 CNY／旧 USD 互斥收敛到 `RoutingCandidate` 值边界；快照和执行器不再各自清洗，原生预占保留冲突拒绝。

[供应商 §48／CNY-06h3](provider-simplification.md#cny-06h3商业接纳前只读核对原生文本2026-12-16) 在商业接纳前复用冻结候选与预算配置的只读校验。原外部及 worker 停止条件仍有效；静态核对不占用、不估算、不承诺之后的额度。

### 2026-12-21 后台文章：从标题补位到正文片段

短描述可能指向长文中一项功能。固定读取开头 320 字会漏掉后段证据，纯中文标题规则也不覆盖中英混排。替换上一轮标题补位函数，复用同一批已授权、过证据门槛的索引分块；同文去重前找片段，去重后最多替换一个语义候选。保留标题优先、精确命中、失败恢复、原授权与现有费用上限。只在内存处理，片段先脱敏再截取，不返回正文。没有新增分词服务、全文索引或额外模型。跨分块拼接、任意词序和同义词仍依赖向量；不以单例扩大付费窗口。回滚到标题候选提交 `60155d5a` 无需迁移。

借鉴 [Qdrant 混合检索](https://qdrant.tech/documentation/search/hybrid-queries/) 的多路召回与 [Vespa 动态摘要](https://docs.vespa.ai/en/querying/document-summaries.html) 的命中窗口；不是完整 BM25/RRF。用 `test_managed_article_top_three` 核对真实发包结构（模拟供应商），另验同篇多块、邻近度、英文边界与片段脱敏。只有更多真实漏检证明窗口不足时，才在独立报价和许可下对比扩大重排。

### 2026-12-21 后台文章标题漏检

开发站短中文描述在向量初排后未进前五，重排看不到目标。仅在已授权的三篇重排窗口有至少两个语义位置时，从通过证据检查和去重的文章中，按原序取第一篇标题覆盖两个有序连续片段的候选。查询限 4–16 个汉字，每段至少两字，中间仅可略过一个「的」。若已在前三，不再补入；否则插到第三，其余顺延。精确命中不动，不改向量分数。非成功重排恢复原序。以一次候选调整换取召回，可能挤掉原第五，不保证近义词或长句命中。保持现有三篇报价上限，不扩到十篇，不增加调用或重建索引。回归见 `test_managed_article_top_three` 和 `test_title_candidate_is_bounded_and_ordered`。

### 2026-12-19 后台文章首屏排序

沿用 [原生文章合同](../site-knowledge-runtime-contract-v1.md#wordpress-native-article-list-explicit-opt-in) 的候选过滤、去重、失败保序和 WP 权限复查。仅开发站点显式授权的独立只读索引允许对前三篇中的语义候选重排一次，精确匹配不移动。不增加前台入口、索引任务或生成式回答。

1,965 篇快照、预先指定目标的 18 道正例，同轮内比较首条/前三/前五命中。15 篇实验：8/17/17 → 13/14/16；仅前三篇：9/17/17 → 14/17/17。两轮独立向量请求，不比较跨轮绝对差。后者额外耗时中位数 218.5 ms，预热的隔离检索加重排中位数 703.5 ms、P95 1122 ms（18 次下即最大值），不含 WP、隧道和完整签名 HTTP 路径。原标注并未穷尽全站相关答案，这不是普遍准确率或延迟保证。重排不能修复漏召回。

### 原生媒体单图候选（已接签名路由，未部署）

复用 Site Knowledge 表、运行记录及人民币日月预占。唯一键不含向量空间，按独立媒体站点隔离，避免覆盖文章或旧媒体向量。仅受信任的开发环境调用，不增加队列、路由、自动授权或回退。代价是目前仅适合百图内清单、逐次 SQL 检索；共享入口复用签名执行合同，WP 仍须复核版本及对象权限。详见 [媒体合同](../site-knowledge-runtime-contract-v1.md#native-media-pixels--signed-development-candidate)。

媒体撤回实际缩减主机授权时同步换代，未变附件保留计费版本。索引未命中时，按独立站点、附件、计费版本和摘要在授权元数据中记录尝试，与预算预占一起提交，外发不持锁。已有索引直接复用；没有索引但已有尝试须核查，不因换 run 重发。成功结果在终态事务内锁定运行、索引和授权后生成。离线回归：`tests/domain/test_native_media.py` 与 `tests/api/test_native_media_runtime.py`。

### 2026-12-21 编辑建议由 WordPress 定义

本机 WordPress AI 1.6.0 的 `create_prompt` 已放入规范化正文和审查类型，`get_prompt_builder` 设置系统指令及 JSON 结构。Addon 不再向过滤后的提示追加原文，Cloud 不再自行规定必须有建议或强制中文。保留通用 JSON、依据约束、明确的 review_types 输入与结果过滤、priority 结构补齐和费用边界。专用配置默认 25 秒，通用文本默认 45 秒；公开 Ability 输出缺 priority，模型结构含此字段。不可因共享模型就改路由。ALT 另需源工件授权、视觉输入及响应保护，不能改走纯文本。

验证：`test_wordpress_operation_runtime`、`test_retired_specialist_tasks`、`test_wordpress_ai_connector_runtime`、`test_text_runtime_route_binding` 与 Addon 标准文本行为测试。对照 `ea2e6978` 和 Addon `8b9541c2`。仅在可复现的上游合同变化或效果失败后重审，模拟测试不是生成质量证明。

本机 WordPress 7.2 / AI 1.6.0 使用合成内容，拦截 `wpai_*_prompt` 并在派发前中断：标题、摘要、编辑建议各含一次样例正文；编辑建议模型结构含 priority，对外结构不含。另测缺失列表、截断和错类型不产生可采用建议。没有真实推理、计费或保存。

### 2026-12-21｜模型调用、供应商、运行配置、预算及诊断复核

基线 `acbcbca9`。按 Python 调用、路由、部署脚本、测试和本地关联仓库检索，不以页面大小、空任务列表或仅搜索 `app/` 决定删除。仅调整 Cloud 内部实现，不改变站点、管理或 CLI 契约，不迁移数据。

| 范围 | 结论与复查入口 |
| --- | --- |
| 模型调用及媒体队列 | 删除无调用的 `RuntimeService.get_media_derivative_queue_pressure` 展示投影及 `RuntimeArtifactCoordinationService` 所在模块中未使用的 `_normalize_sha256`，不改实际文件校验。移除展示后，入队只消费排队数；旧 `summarize_media_derivative_queue_pressure` 和 `count_running_media_derivative_runs` 合为 `RuntimeRepository.count_media_derivative_runs`。入队查本站 queued，Worker 按信号领任务查本站 running，扫描选取仍排除饱和站点。 |
| 供应商 | 连接管理与运行配置都能批准图片交付域名，但前者可用运行或探测证据，后者绑定当前实例探测；共用后端审批，不合并不同的页面状态。`refresh_provider_catalogs`、`accepts_degraded_provider_refresh` 由 `deploy/remote-refresh-providers.sh`、`deploy/common.sh` 调用，保留。 |
| 运行配置 | `wp-ai.editorial` 的 `tasks=()` 不表示未使用：`article_review/identity.py`、`contract.py` 直接指定该配置；它也不等于连接器的 `editorial_notes`。不新增写作按钮对应的独立路由。 |
| 预算 | 删除无调用的 `_output_bound`，它取多处上限的最大值。现行原生人民币文本使用 `_normalize_native_request`，冲突或非法上限在预占前拒绝，上下文、派发和双期预占使用同一值。保留商业额度、价目、计量和结算。 |
| 诊断 | 删除没有调用者的 `list_runtime_guard_events_since`，不删除事件。`RuntimeDiagnosticsQueryService` 仍用 `list_runtime_guard_events` 读事件、`summarize_runtime_guard_events` 读限流汇总。CLI 事件并非结算凭据，不能按调用条数推断费用。 |

回归入口：`test_runtime_run_lifecycle` 的跨站点、状态及任务类型计数和饱和站点跳过用例、`test_media_runtime_resources` 的满队列 429、`test_native_provider_budget` 的冲突上限拒绝、`test_runtime_abuse_guard` 的事件分组。仅在出现有明确调用者的新需求或可复现回归时重开；用 `git show acbcbca9:<路径>` 对照，回退本次提交时同步还原仓储与两个调用点，不引入兼容开关。

### 2026-12-21｜普通文本只派发文本，按存储模式包装结果

基线 Cloud `0410e88e`，Addon `992c9cc`。普通文本由 WordPress 提供指令，Addon 可不传默认 `text.ai` 提示；服务端按 `operation_contract.task` 决定配置。不是删除模型配置，也不恢复按标题、摘要或改写分类的路由。

- 连接器外层与 `text_generation` 请求均禁止 `search_policy`（分别返回 400）。旧实现仍在估价和预处理各构造一次空搜索计划；现在估价读已验证的操作，派发读适配器生成的元数据，均限定连接器身份。跳过的是不适用的附加搜索估算和图片翻译、搜索预处理，不是基础积分估计、舍入、媒体拒绝、权益、价格、派发预占或核销。独立搜索和其他调用者声明的显式联网不变。不要将此判断扩大成凭客户端元数据放行。
- 旧 `RuntimeResultNormalizationService.normalize` 总是构造即时和持久两份连接器结果。现在普通存储只构造持久结果；`no_store` 仍单独包装即时输出，持久结果只有省略标记、合同和用量等元数据。非连接器的搜索证据仍只附在持久结果上。
- 对照：`tests/api/test_wordpress_ai_connector_runtime.py` 的签名普通文本、内外两层搜索拒绝、重放和 `no_store`；`tests/domain/test_runtime_result_normalization.py` 的两类封装和用量；`test_runtime_execute` 的显式搜索与失败计量。模拟请求只能证明控制流。若合同允许新能力，先同步估算与派发条件并复核外发授权；若发现回归，以 `git show 0410e88e:app/domain/runtime/<文件>` 对照，成组还原条件及对应测试，不加第二条执行路径。

### 2026-12-22｜知识库索引预算（本地候选）

依据[替换前归档](site-knowledge-capacity-archive.md)和[七项决定](site-knowledge-budget-plan.md)，仅给已授权的硅基流动同步派发标记来源站点和用途。使用现有日侧预占记录，月侧不重复求和，不复制成本或发放用户余额。原生文章变更、变更桥和受信媒体清单差异走周期增量；仅 `admin_continue` 允许首建不足后使用月内余量。开始、重建、未标记导入不自动转月度；独立历史文章授权即便标为 `change_bridge` 也不能变成增量。检索、撤回及其他推理不因此改变。现有额度和在途保护在真实调用之前仍须通过，未知用量保留上界。禁止把后台请求策略中的同名字段当作授权。

### 2026-12-22｜媒体向量成本（本地候选）

按[供应商归档](provider-simplification.md)修正原媒体路径，不新增派发。图片同步和文字搜图都调用 VL 模型，但只有前者发送缩略图，需要两项报价。后者只嵌入 `PREFIX + query`，再匹配已有图片向量，不重复上传图片、不占首建补贴。`MediaEmbeddingUsage` 在原总输入量内区分视觉和文字，不借用缓存字段。沿用日/月预占及单次结算：有可信用量但向量无效仍计成本，回执不可信则保留预占，不能通过重试重复收费。文章、重排、用户积分和索引授权不变。

### 2026-12-22｜远程文章先检查容量再派发

#1617 在已有 SQL 暂存批次内完成分块、容量净增量检查和 #1616 同文章向量复用，随后才调用模型；不把普通批次失败映射为容量耗尽。元数据与向量复用分开，旧记录在发布成功前保留。索引准入时间移至索引锁之后。测试与并发边界见 [预算复审回填](site-knowledge-budget-plan.md#2026-12-22独立审查后的修复1617--addon-431)。

## 图片授权总量与单批边界

[原链路、风险、替代与回退](free-index-evidence.md)。总量与撤回批次分离，不改变模型、预算及授权归属。

### 媒体预算拒绝后的恢复（2026-12-22，实施前归档）

`media_host.reconcile` 原来把任何 `pixels_index_` 运行都视为已尝试；[离线复现](free-index-evidence.md)表明索引预算在派发事务提交前拒绝时，恢复预算仍永久阻塞。只对同站同授权版本同摘要、明确预算拒绝、无任何预占/调用及图片尝试标记的终态失败，按当前图文最高费率复用原预算判断。恢复后用确定性新操作键，旧运行及原键不可改写。对账不预占也不外发；实际请求仍走完整签名、授权、预算和尝试保护。测试耗尽、恢复、重复对账、派发不明及恢复后再拒绝。回退只停止发放新键，不清理旧记录；不开放通用失败重试。

## Smart Ask WebP 双图验证（2026-12-21，开发候选）

依据[跨仓核查](../paused-capabilities/media-batch-audio-governance.md#smart-ask-media)和 Toolbox `5950f6d6` 的 `docs/smart-ask-media-dialog-proof-2026-12-14.md`，复用已在历史隔离测试中验证过的签名、逐项租约和回执机制，只面向已授权的双图同尺寸 WebP 预览。旧运行与新任务分隔，禁止通用入口绕行、历史重领、自动替换或逐张付费回退。限制开发环境、显式启用、PostgreSQL；不恢复业务规划、治理审计和大批量试点。验证签名、幂等、权限、队列与计量，未实测不开放；回退关闭开发入口并保留历史数据。

复审约束：站点锁只保护站点队列，不保护跨站共享的账户余额。所有执行受理须先按账户串行读取额度并在同一事务记账；不锁只读解析，不把锁延伸到图片转换。产物发布失败须交由原事务清理，再用原领取凭据复查租约并仅失败该项，不重派、不暴露存储详情。用同账户双站争抢最后 2 点、发布故障后普通任务继续作回归。

锁序复核：在 `a652664d` 用两个 PostgreSQL 连接交错同账户新文本受理与前次结算，复现 `DeadlockDetected`。原生分组、预占、结算统一先取账户行锁，再取派发及周期锁；不改外部调用前的提交边界，不按死锁重试派发。`tests/domain/test_provider_budget_postgres.py::test_inline_admission_and_prior_settlement_lock_account_first` 修复后通过，验证日月预占、已结算记录、调用及积分只写一次。此约束适用于普通请求，不依赖媒体开关。

受管文章增量还有索引站点锁。旧分段也须先锁账户、后锁索引，再复核修订号；若新修订已受理，旧分段须在预算预占和外发前停止。双连接测试 `test_prior_article_segment_waits_before_index_fence` 使用模拟报价与真实站点行锁，修复前未按预期等待，修复后拒绝旧版且无预算行；未对真实索引操作。两个本地候选上一轮 `13c7c5bd` / `4c81dd14` 扩展回归各 758 例通过，补此锁序后针对媒体、预算 PostgreSQL 和文章 API 各 112 例通过（范围重叠，不累加）。119 叠加版 `10ee11bd` 仅核对同步计划，不代表已切换。

P14（基线 `a3c0ce90`，Toolbox 审查 `0ec5c5f`）：将上述固定双图收敛为同一入口的 1～5 个有序唯一源，避免用户凑数或客户端拆批。沿用按实际图片数限流、计量、逐项租约与同键查回；不改默认关闭、签名、PostgreSQL、格式、存储和写入边界。先验证 0/6、重复、1～5 逐项执行、幂等与计量。回退先停新提交并处理在途任务，再恢复双图约束，不删回执。

本地验证：临时 Unix socket PostgreSQL 批次集成及媒体 API 共 102 项通过，含 1～5 真实转换、查回、按数计量、异常与权限；Ruff 通过。非共享环境或上线验收。

### 开发主线整合（2026-12-23）

在 `c96c4f2a` 上仅移植独立候选 `542c9495`，不移植 119 的其他运行祖先。Toolbox 负责文章范围、大小筛选、确认和恢复；Addon 只签名传输。Cloud `media_preview_batch_enabled` 默认关闭，限 local/development/test 与 PostgreSQL。签名 POST `/v1/runtime/media/preview-batches` 和 GET 同路径 `/{run_id}` 不兼容旧批次。每批一次准入，按图片数量计量，不回退逐张提交。共享账户锁也覆盖普通请求与原生预算，避免同账户跨站超扣及反向加锁。

本机隔离 PostgreSQL（仅 Unix socket）、媒体 API、队列、预算、暂停及退役检查合计 339 项通过；未同步 119、未启用试点、未验真人对话。回退先停止提交、查完在途任务，再关闭试点；如撤销整组代码，须复核共享账户并发保护，保留账本和产物回执。

整合复审发现：父状态和子项分读可能跨越完成提交；全局前 128 项可能被忙站占满；等锁前的时间不能证明扣点时源仍有足够余量。处理范围只限预览，状态与子项同一快照、按站取最早可领项、准入等锁后复验有效期；用隔离 PostgreSQL 交错提交、拥塞与临界过期复验，不增加业务开关。

修复后本机仅 Unix socket 的 PostgreSQL 批次集成 19 项通过，含 GET 和重放期间另一连接完成任务、128 个忙站候选后找回另一站过期租约、等锁时间越过阈值返回 410 且无任务、计量或扣点。未改变历史数据或共享配置。

### 单站容量（2026-12-22）

按[独立决策归档及回填](site-index-limits-and-thumbnails.md)移除 `_index_settings` 的标准套餐额外文档截断，保留部署文档和实际向量双重保护。沿用原授权与加锁净增检查。回退只恢复准入，不删除超限存量。预算恢复另见[逐图证明](media-budget-recovery.md)。

### 2026-12-23｜事实问答复用文章分块前的来源核验

基线 `c96c4f2a`。`WordPressOperationRuntime._apply_factual_evidence` 将命中段落与 `SiteKnowledgeRepository.grounding_metadata_for_post_ids` 二次读回的正文核对，再调用 `build_evidence_pack`。离线模拟旧召回结果时，已转私密的分块或错误 source_id 在标题记录仍公开、版本哈希相同的条件下可以通过旧核验。未证明线上存在此类数据。拟收紧最终读取：文档与分块均为当前站点、公开、同一篇 post/page、同版本；不从文档扩展字段继承 chunks。正常文章与页面保留；读取失败拒绝引用，不改预算或扩权。

范围：仅核对现有事实问答链。原生管理员的文章授权不能替代事实问答用途授权；不把普通站点请求直接改发给后台向量索引，不新建索引、不复制正文。验证签名调用、错误身份、过期或私密来源、伪造引文、页面和 no_store。若合法内容被拒，先核对规范化后的来源身份；回退实现提交不得放开跨站读取。只有服务端用途授权、匿名可见性、计费、页面与撤回均有证据才接入第二消费者或退役旧调度。

**本地验证回填（非部署）**：`test_grounded_answer_rechecks_source_before_model` 在旧版 6 项中 4 项失败（私密分块、分块/文档/命中身份不符），撤回与旧版本本已拒绝。改为按站点、来源、版本关联当前公开文档和分块，并核对命中身份后，6 项均在文本模型前拒绝。四组相关测试 487 通过、1 跳过；追加公开页面正例后，定向 `-k grounded_answer` 17 通过，覆盖两种存储模式。健康契约 12 通过，Ruff、mypy 通过。

**试点决策：暂不切换。** 额外隔离探针使用真实签名 HTTP、SQLite 单份分块，测试替身提供用途许可、绑定读取、排序命中和模型。12 个场景符合观测预期：同站文章可带出处；异站、未授权、投影未完成、页面冒充文章、失效来源等不外发。伪引文最终被拒，但最初期望只调用一次的断言失败：托管配置在 `WordPressOperationRuntime` 中覆盖请求重试参数，夹具生效为每候选重试 1 次且允许回退，观察到 0/1/0/1 共 4 次模拟调用。复验同时检查拒答、无结果与次数，不代表同意四次付费。未改全局策略、未调用真实模型。生产读取没有测试替身；普通页面正例不代表原生索引具备页面覆盖。原生搜索预算不授权连接器问答，匿名可见性、完整性证据、在途回执和成本上限未完成联验；继续使用原授权路径，不开首扫、不删除旧调度。

最终复核改为一条 SQL 同时取引用字段与正文，避免分两次读取期间来源变化，只使用完整性所需的扩展字段。此版重跑签名问答 17 项、隔离探针 12 项、Ruff 与 mypy 通过，前述 487 项为调整前结果。

### 2026-12-23｜正文投影与版本收敛（实施前）

基线 Addon `af9e2e13`、Cloud `ca4670d5`。`guest_post_text` 后普通正文再走 `bounded_text`，原生走 `article_text`；Cloud `_normalize_public_document` 对普通文本再次解码去标签，`_build_chunks` 重复拼入自动摘要，旧 hash 还含分类。对照短文、转义教程、长中文和仅改链接/分类。计划共用访客清洗和 UTF-8 安全截断，按已有授权保留普通 48,000 字节和原生 49,500 字符上限，计数在裁切前生成。只对新版可识别的投影改用服务端标题和正文版本，元数据仍独立发布，复用 `_embed_remote_refresh` 的同站同文章同空间同位置同文本判断；旧请求、撤回与在途回执保持可读。不得靠已有 hash 或长度相等证明正文相同。普通页面不继承后台检索授权。验证实际 PHP 输出、同文异元数据、长文截断、保护、教程、伪造证据和版本回归。先验证 Cloud 读取再考虑发送端；若不兼容停止切换，先回退发送端并保留读取直到在途结清。不改模型、授权、调度或存量索引，不自动首扫。只有双端验证与部署协调完成后才允许切换。

**离线回填（跟进 #1631）**：校验普通 `wordpress_public_text_bytes.v3` 与已绑定原生文章文本后，按规范 JSON `[标题, 正文]` 计算内容版本，摘要不重复入块。旧普通 v1/v2 保留旧算法；原生下次投递重算版本，不批量改库。内容版本不代表来源完整性，禁止用旧补录流程按相同前缀替换 v3 证据或冒用新 URL。模拟远程文章首次、仅改链接、仅改分类、更改标题的累计向量请求为 1/1/1/2，SQL 元数据随投递更新；不推断页面或跨空间也免计费。7 组 PHP → Cloud 对照通过：短文、转义教程及隐藏节点正文/版本/分块一致，超限中文、ASCII 明确区分，密码不发，页面仅普通。相关四套测试 508 通过，私有预算 PostgreSQL 未配置跳过 1 项，Ruff 和 mypy 通过。无现场部署、付费或索引迁移。原生仍缺 URL、修改时间、完整性证据，不能用作公开问答授权或完整来源；先部署读取端，禁止单独切换发送端。

**审查 F1**：标题 `判断 a<b` 与正文 `若 x > 1` 不应跨字段组合成标签。分别校验，拼接有歧义时转义标题中的开角符；普通 post/page 与原生 post 均覆盖正例、真实标签及隐藏短代码拒收，反例使用匹配的字节与字符计数。

## 2026-12-23 文章审阅 v2：职责调整归档（实施前）

基线 Cloud 6aa041fd、Addon dc9911a、Toolbox 2e068de5。原发布前检查由
Rest_Editor_Content_Support 经 Addon normalize_toolbox_article_review_request
签名到 `/v1/runtime/execute`，Cloud `article_review/contract.py` v1 持有两份提示词，
按 kind 分类、审核跨度、生成严重度与操作策略，Toolbox 又按原文、类别和跨度复核。
无外部用户，决定删除重复实现而非停用审阅。通用文本调用不能替代现有的快照定位和隔离策略。

计划：Toolbox PHP 固定生成指令（非 REST 入参），Addon 校验、签名，不解释业务。
`article_review_cloud_request.v2` 哈希绑定 [版本,语言,checks,instruction,块三元组列表]，
指令最多 4096 UTF-8 字节。扩展模型输出每条声明 check，纯语言保持原模型格式。
Cloud 保留严格 JSON、所选类别覆盖、UTF-16 引文定位和资源限制；
`article_review_cloud_result.v2` 不再赋予 id、严重度、不确定性或操作权限。
Toolbox 判定类别、语境和证据充分性并生成原只读报告；不搜索、改稿、保存或发布。
保持 wp-ai.editorial、pii/no_store、30 秒、零重试、禁回退和既有预算计费。

验证计划：离线三仓往返、单项和组合、错版/伪造/拒绝、无写入与脱敏测试。
经另行授权后同窗按 Cloud → Addon → Toolbox 切换，错版仅审阅不可用，本地检查继续；
不做双读。若错判、外发或计费异常，停用调用并反序整组还原上述基线对应变更，
仅凭真实任务失败或上游协议变化重开，不从历史 v1 文档复原第二份提示词。

同批独立诊断减法：`provider_evidence.py` 的 `_build_decision_support` 从已有汇总再推断状态，
本地空样本复现 no_records 同时报 metering_incomplete 等；仓内及联调仓未见业务消费者。
拟删 `decision_support`，保留内部 provider-evidence/summary 鉴权、范围、截断、lane、
缓存报价、预检和计量事实供本地 AI 判断。验证零样本和非空契约；若有必需消费者再评估，
可独立恢复该函数和字段。防滥用及供应商刷新有操作调用方，不在此范围。

### v2 本地实施回填（归档 70133b69 后）

已移除两份 Cloud 指令、kind 对照表、跨段/语境业务判断、展示字段和 `decision_support`；
内部汇总 revision m2，非 Admin 新读面。Cloud 仅校验有界标签、已请求且未拒绝的类别、
状态配对与逐字引用，错误引文只降级对应类别。Toolbox 复核语义和原文后才能展示。
本机定向 pytest 185 通过、8 跳过，含签名、无存储、计量、旧版拒绝、空样本契约和健康检查；
Ruff/mypy 通过。三仓 `article-review-cross-repo-contract.py --extended` 六例通过。
未在共享站切换，未证明真实模型遵守新增 check 字段或完成人工验收。

### 2026-12-23｜公开正文的阅读权不等于托管外发权（部署前阻塞，非策略变更）

基线：Cloud `5871d50e`，119 离线合成 `034e5300`，Addon #445 与 `426f29d`。两种 Cloud 基线得到相同结果。Addon 取匿名可见正文，普通 post/page 投影为 v3，原生 post 使用 `native_article_change.v1`。两者都以 `public_site_content/result_only` 请求 `npcink-cloud/site-knowledge-sync`。`RuntimeService.execute` 在分派知识库前先执行 `_validate_runtime_ingress`，`RuntimeContractValidator.validate_runtime_data_handling_contract` 调用 `data_guard`。故只调 `_normalize_public_document` 或只比较分块，无法证明真实入口可用。

离线复现：在 `tests/api/test_site_knowledge_runtime.py` 的签名 `_execute` 和 `test_native_article_embedding.py` 的 reader 绑定夹具中使用 Addon 匿名投影、内存队列和模拟供应商。正常短文两路 200，worker 均成功；正文使用 `editor@example.test` 两路均 400 `runtime.pii_classification_required`；只有私钥起始标记的教程、非正文嵌套凭据字段两路均 400 `runtime.secret_input_detected`。普通两文同批（一篇正常、一篇含邮箱）全批拒绝；原生单 ID 不测试混批。拒绝时无 run、无供应商调用。9 个断言场景通过代表复现，不代表问题已修复，也不是现场事故证据。

**原因与预防**：先前把「公开可读」当成了「可索引并外发」，两端分别维护内容判断，修误判时持续加例外，验收又从守卫之后开始。以后先查第二层限制是否仍有独立保护对象；同一组合成文档要穿过签名、入队、消费、引用、撤回与计量。测试不得成为旧接口的唯一用户。正文规则不扩散到评论、媒体、元数据、日志。不得再新增日期/邮箱特例、复制索引、加定时器、拆批重试或用 `pii` 改标签绕过。

**重开条件**：先明确[Cloud 数据处理规范](../cloud-ai-data-handling-standard-v1.md)第 3–5 节对访客可见正文中公开联系方式的适用范围。请求自报 publish、签名与长度证明均不证明匿名可见；不得放宽凭据保护或把后台检索授权转作公开问答。未获一致决策且正反例未通过前，保留现有守卫、暂停新发送端；回退先处理发送端，保留读取端直到在途回执结清。禁止以部署顺序代替数据策略决策。

### 2026-12-23｜公开投影以用途和合同划分，不按词打补丁

签名站点的 Addon 负责匿名读取；Cloud 只验证输入合同和调用用途，无法独立证明访客可见性。正文联系方式跟随已授权的公开内容处理，不改变账号、凭据、评论、媒体、日志或其他任务的规则。只认 `whole_run_offload` 的 `public_site_content/result_only` 同步，普通 post/page 需通过新版正文及 v3 计数校验，摘要须为正文前缀；原生 post 复用 `valid_article_change`。两路均先检查密钥样式。无证明的旧输入保持原限制；不补扫历史。

首次候选仅覆盖普通内部版本，原生邮箱仍返回 400；测试只跑普通样本，不能由原生套件通过推断输入覆盖。现在将联系方式直接加入原生新增、复用、转私密、删除用例，普通入口补同批页面和文章及拒绝样本。实际 Addon 合成输入走离线签名入口及 worker，两路短文和公开邮箱、普通混批均成功，密钥标记和非正文凭据被拒。未验证现场或真实外发。切换前确认 API 和 worker 同步；异常先停新版发送，保留在途读取，禁止重复投递。

**复审后修订计划（基线 90ea822e）**：签名路由 `_resolve_runtime_fields` 将普通同步的请求分类覆盖为公开，`service` 先按附件和评论标志分流，入口却只看 post_type；标题还漏检 200 字节。计划让文档同步保留请求分类，迁移原有来源判断和标题上限到共用合同，避免入口和消费各自猜测。验证缺失分类、冲突来源混批、多字节标题和原生变更。保留原媒体/评论分流及旧读路径，不新增规则引擎；如影响非目标消费者，暂停切换并回退本组改动。

实施（归档 `8f9e2632` 后）：文档同步保留显式分类，拒绝不符合公开异步投递用途的非空文档，包括 `pii/no_store`。入口与 worker 共用附件、评论来源判断和普通标题 200 字节上限。签名回归覆盖草稿、错键、缺分类、非公开分类、冲突来源、混批、伪造摘要和字节边界，原生标题仍独立按字符限制。以上仅为离线验证，不自动迁移、授权或启用旧库消费者。

### 2026-12-23 配图规划退役（实施前归档）

基线 Cloud `5871d50e`、Toolbox `ac146ead`。Toolbox `flows/media-brief` → `Provider_Workflow_Plans_Service::build_media_brief` 从标题/摘要生成查询，`Provider_Image_Source_Service` 发图库请求并读可选候选；编辑器 `runMediaBrief` 有候选先展示中英对，否则直接预填 `result.query`，方向名有本地映射。Cloud `runtime/service.py` 原在非 fast_first 且 generate_keywords 时冻结文本路由、规划、解析；`image_sources/service.py` 缺结果则拼三套英中模板和固定理由，再重复回填 handoff。实际 Toolbox、Addon、Toolkit、Adapter 没有设置该付费开关，只有 Cloud 夹具触发；固定场景及中文标签不代表模型判断，且会把站点证据抄进生图提示。

计划移除图库附属的付费规划、模板、专用解析和展示字典，不把模板搬到插件。编辑器沿用现有本地可编辑预填、手动生图；无中英对时用户确认中文再生图会走既有独立计费翻译，不是免费翻译，图库搜索不得暗中调文本。保留翻译的路由冻结、鉴权、防重、计费、历史 source_type，图库及站点证据、原图、批量计划、WebP、写入确认不变。旧结果可读，不清数据。验证旧开关不触发文本、图库单次核销、证据、无候选预填、翻译失败和重放。出现真实依赖导致生图不可用则回退本批；仅具体编辑任务失败并获预算批准后考虑由 Toolbox 通过通用文本能力按需生成，不复建 Cloud 提示编排。

补充核对（实施前）：`_build_prompt_prefill_plan` 还下发一套 `local_prompt_fields` 对象、拼接顺序及构图/风格默认值。Toolbox `assets/admin.js::defaultAiImagePrompt` 只对数组执行 `indexOf('style')`，对象永远不匹配，缺字段默认空数组；实际拼接由本地完成。移除无效描述和默认模板，保留审核、安全与来源、画幅和批量计划。用真实两个 JS 函数对照有无旧字段，输出不等则不移除。

实施 `c962de45`：删除图库文本派发、规则候选、重复中文方向说明和无效拼接配方。保留 `commercial/credits.py` 的历史账本分类。旧 `generate_keywords` 即使有可用文本价也仅查图库。初跑扩展回归 629 通过、7 跳过、1 失败（测试引用已移除的中文判断辅助函数），改为在测试内独立检查中文字符；最终图库及事务两套 148 通过，Ruff 通过。合成本地返回经 119 Toolbox PHP 原方法投影，再用 `ac146ead` 编辑器与后台 JS 原函数验证：预填文章查询、旧配对仍可读、画幅和禁止直接写入保留、去掉拼接字段不影响 Admin。非浏览器验收、未实发生图、未将配图改动部署到 119。无独立审查、CI 或生产结论。

### 2026-12-23｜Site Knowledge 单一生命周期（实施前）

基线 `1d1f1aa6`。`RuntimeService._site_knowledge_for_run` 按运行授权传递 `article_index`，`SiteKnowledgeService.search` 仅在原生入口选它；普通查询和 `wordpress_ai_connector` 引用另读站点空间。`valid_article_change` 仅收五字段 post；普通文档的 `_normalize_public_document` 已支持 post/page、v3、URL、修改时间及分类。119 历史抽样普通 0，原生 1,965 篇无引用元数据，不能当作完整证据。试点隔离解决了模型与费用隔离，不能因此长期双写。

实施顺序：使现有变更合同承载唯一匿名文档与类型，保持来源版本及撤回；同一站点授权的检索与引用读同一版文档/分块，模型空间一致时复用向量；移除旧的重复文章写入、单独状态和无消费者格式。页面不得冒充文章出现在文章列表。媒体保持独立的图片资格、模型和授权，不复制文章；评论先查真实需求。拒绝跨站、缺授权、凭据、伪造完整性、过期证据及越权用途。验证真实签名入口到 worker、SQL 来源与向量过滤、换类型、同文异元数据、乱序/撤回、预算和调用次数。不复用后台权限作问答，不默认首扫、删除存量或发起付费。失败先停发送并回退到原发送版本，保留读取直到在途结清；仅在新证据证实无法统一时重开。此节不是切换记录。

**阶段验证（未切换）**：`44f5e3b7` 收紧单篇 v3，后续读取按站点、账户、来源反向关系、清单选择唯一正文空间。状态按来源统计，物理存量仍按实际占用计费；引用、内链和推荐使用相同正文索引。禁用的配置不放行旧写入。Addon 实际生成 post/page 夹具进入签名 API、模拟 worker 成功。专项 797 通过，1 项专用 PostgreSQL socket 未配置而跳过；追加伪装 media_items 的拒绝测试和页面切换 2 项通过。Ruff、mypy 通过。原生列表保持文章范围；普通搜索使用匹配向量夹具通过，真实策略下模型不匹配返回 not_ready，不借用原生报价。未打通真实适配报价、未验证线上问答、未重建旧证据、未部署。

### a8dc2eba 复核：资料检索报价不能靠测试替换向量（实施前）

普通搜索只定位到正确来源，但测试环境默认 deterministic，与 VL 不同，返回 not_ready；不能用替换 `_embed_text` 的测试声称真实用户路径通过。拟在已有站点 reader 内增加用途授权 `reference_search`（缺省拒绝，非客户端参数），仅给明确启用的独立 public_site_content/result_only 文章和页面搜索复用同一份价格与分块，不自动启用嵌套模型任务、媒体、评论或重排。Toolbox 正文查询关闭 fallback。验证实际签名、撤销、幂等、单次查询费用、无重嵌入。不得借此修改真实授权、扩大共享网关；有越权或计费偏差回退本组。没有独立需求不另建检索入口。

**实施回填**：普通独立检索在受信站点 reader 明确授权后复用原报价和当前 SQL 分块；同一页面改 URL 后，内链、相关推荐、写作参考三次真实签名请求各发一次模拟查询向量，幂等重试均无新增请求。权限未开、撤销和不安全回退不会调用模型，撤回后状态、来源及行数归零。最终专项 797 通过，1 个要求专用 PostgreSQL socket 的测试跳过；Ruff、mypy 通过。未启用现场授权。普通查询是独立运行，不能把测试结论用于嵌套 WordPress AI 事实回答；后者不能冒用独立运行的预算与授权。

### 2026-12-23 首建与增量共用受管投递（决策，待验证）

基线 a2bef465。旧 Addon 的 start/continue 走普通 sync 批量写，受管站点会拒绝；直接改投 native_article_change 又会在 runtime/service.py 被当作月度增量。弃用这条并行首建路径，改为同一单篇版本、同一投影与回执，首建只用初始额度，只有显式继续才允许使用月度额度。仅严格签名且受管的写入可标 admin_start/admin_continue，撤回不接收这两个标记，不接收客户端额度；不开放自动重建或整库删除。测试网关、授权、初始不足、继续与免费撤回；上线需双方及网关配对。异常停发，按配对基线回退，不清库或自动重放。只有真实的新消费方与独立权限需求才重议。

离线验证：签名 API + worker 模拟初始额度为零时首建不发模型、明确继续才占月度额度；原生文章套件 90 通过，edge 132 项通过。仅本地候选，未更新共享网关。

### 2026-12-24 关闭知识库评论导入和检索开关（待验证）

`ece83f4a`：Addon `b1818a6` 已无评论采集、恢复和普通文章写入。Cloud 仍可通过 settings.site_knowledge_comments_enabled → SiteKnowledgeService.sync/_normalize_public_comment → search 维护另一种未经当前用户需求授权的来源。移除示例和部署模板的开关、评论写入和检索分支。拒绝在 documents/media_items 夹带评论，限定评论的查询不能自动扩大到正文。保留已存数据的精确存在性检查、身份冲突保护与父项撤回边界；不自动迁移、清理、重建或修改现场配置。FAQ 等仍使用公开文章证据。验证签名入口、worker、历史同 ID 隔离、混合写、媒体路径及 FAQ。若真实用户提出独立评论场景，先明确授权和删除边界；回退本组代码即可，无数据迁移。

本地验证：退役实现的站点知识库、原生文章和 WordPress AI 相关套件 799 通过，1 项需 PostgreSQL 环境跳过。补充签名准入后评论专项 6 通过，覆盖两种筛选字段拒绝且不入队；Ruff 通过。未部署或修改存量。

### 2026-12-24 移除无类型删除与全量重建（实施前）

基线 01728c8e。SiteKnowledgeService.sync 的 delete 在没有 source_items 时按 post_ids 甚至整站删除，rebuild 先清旧索引。Addon b1818a6 仅以 source_items 撤回附件，受管正文走单 ID 变更；Toolbox 已无该写入，119 edge 同样只发精确选择器。删除上述无消费者的运行时分支，在签名入口和直接 worker 都拒绝，不删除媒体投影仍用的底层清理原语。验证空选择器、旧 ID、重建均不改数据，保留精确撤回与同号隔离。若真实调用方被阻断，暂停该调用并查明用途，必要时回退本组；不得自动重建、清库或用空清单推定撤回。

本地验证：签名运行时、刷新安全及精确生命周期 257 通过、1 跳过，Ruff 通过。旧整库重建不入队；旧无类型删除在入口与服务均拒绝，现有数据保持。未部署。

### 2026-12-24 去掉媒体字段的正文回退（实施前）

60491fbd：sync 将 documents 和 media_items 拼起来猜类型，未绑定站点能把文章放在媒体列表送入正文处理；_normalize_public_media 还允许用 post_id 冒充附件。Addon change-bridge 与 Cloud 识图均明确发送正整数 attachment_id。取消这种回退，准入与直接 worker 校验媒体身份，拒绝混入正文；保留正式图片、同 ID 隔离、识图及已有撤回。验证伪装、真实媒体、额度与存量保护。回退用前述 Git 点，只有实际合法消费者给出新的身份契约才重开。

验证：站点知识库领域与签名 API 套件 411 通过、1 跳过。五类伪装均在入队前拒绝，合法的图片、识图与额度路径通过。未部署。

### 2026-12-24 退役历史文章 ID 白名单写入（实施前）

基线 feed5fcb。`ArticleEmbeddingGrant.refresh_ids → permits_refresh → RuntimeService → provider_budget` 允许未绑定 reader 的临时授权按任意数量的文章 ID 写入站点本身。仓库运行代码只有 `_reader` 创建受管授权，白名单仅剩模拟试点和历史导入测试；WordPress 已按变更版本投递。移除白名单与非受管写权限，不让旧授权绕开版本锁及清单，保留只读索引授权、签名回执与价格复核。首建及容量测试改用受管单篇，跨篇交换先收缩再增长，不再测试不存在的批量提交成功。验证旧批次不入队、撤权/变价/换密钥、额度、相同正文复用、检索和投影；按本组 Git 恢复，不删数据或补跑；仅当正式单篇投递存在真实业务阻塞才重开。

结果：已移除 refresh_ids、非受管授权投递和旧的批量成功夹具。实际受管签名 API 与 worker、模拟提供方套件 89 通过（旧非投影元数据模式不再是成功场景），PHP 文章/页面配对 2 通过，Ruff 与应用 mypy 通过。未运行真实模型、未部署。

### 2026-12-24 无绑定站点同样禁止普通正文写入（实施前）

基线 a3a10b58。旧 `rejects_parallel_write` 在未找到 reader 时放行普通 `documents` 和 `withdrawn_post_ids`，`runtime/data_guard._public_projection` 还为其单独识别正文与摘要。Cloud 运行代码中只有 RuntimeService 建立 SiteKnowledgeService；识图专用 sync 明确使用 media_items。Addon b1818a6 和 Toolbox 4c001c08 无普通正文生产者；普通写的剩余调用来自旧测试。取消按绑定有无切换正文准入及第二套正文豁免。签名与 worker 均只允许受管版本化单篇正文，保留现有独立的图片读写、历史证据及精确清理/回执；不借正文权限买图片。保留旧行但不补录。按真实用途把旧测试区分为拒绝测试、单篇交付测试与离线预置历史数据的读取测试，不用测试环境开关绕过权限。核对所有签名、费用、同号、容量、读取、错误及媒体回归。出现不兼容时停发，恢复本组 Git；无已验证消费方不得恢复通用文章写入。

本地结果：签名入口及服务层拒绝未绑定站点旧文章、页面、普通撤回与混合投递。旧写不入队、不收费、不改既有文档；单篇变更才有公开正文例外。撤回、识图及精确历史处置不经文章报价。双文档事务用例改为同一篇的两段，仍测第二段失败、取消、提交中断与回执；历史读取直接预置 SQL 并断言有块，不依靠失败的写请求来测试空结果。Cloud 相关套件 974 通过、35 跳过（未覆盖专用 PostgreSQL 环境）；另补四种未绑定拒绝场景，最终数据守卫及拒绝专项 52 通过，PHP→签名运行时两例通过，edge 132 项，Ruff、应用 mypy 通过。未调用真实模型、未部署。旧记录只读及精确处置不代表允许回退写入；嵌套事实问答的真实授权与计费尚需单验。

### 2026-12-24 验证索引分区不可作为第二个站点入口（实施前）

`5df20516` 已禁止普通正文写，但用于存储的 Site 行在被单独签发凭据时，可被当作一个无 reader 的普通站点。其 source_items 精确删除可能绕过来源版本；reader 行被删除后也可能回查来源站旧数据。用已存在的 article_source_site 关系辨识分区，不复制清单。通过来源站授权只访问绑定位置，分区直连、无 reader 但仍存在关联分区时拒绝旧正文读取和精确删除；保留从未绑定的历史处置、来源站图片和正常受管单篇变更。先用隔离双签名站点验证风险与保留路径；若不成立不改实现。若误阻断，用本组 Git 回退并查关系标记，不清数据或自动建新绑定。

结果：在临时双签名站点，两个入口的搜索和状态均被当作正常请求、精确删除均可入队，旧版六个反例全部失败。按关系标记拒绝后六例均通过，未执行旧撤回；文章、图片和站点知识库相关 551 通过、1 跳过，Ruff 和 mypy 通过。不是现场存在额外凭据的结论。

### 2026-12-24 已投递文章的站内问答（独立用途，实施前）

`f7816f7e` 复现：同一个隔离站点，受管签名正文进入 worker，初次模拟向量调用 1；打开独立 reference_search 后，以 `npcink-toolbox/answer-site-content` 契约发起签名 WordPress AI 请求，`grounded_answer.retrieval_unavailable`，文本调用 0，向量调用仍 1。旧的 `_apply_factual_evidence` 读对了分区，但按父文本任务默认向量空间查询；仅模拟 `search` 无法证明真实路径。不能直接借用原生或独立搜索权限，不能把父任务伪装成独立搜索，也不该再写一份正文。

限定开发/测试环境同站 reader 显式启用站内问答（缺省关闭），仅管理员工具既有 site_answer 证据请求；未授权、无清单/跨账户、报价漂移或缺有效证据时拒绝模型，不回退。继续复用同一正文、站点权限、分块、检索、引用二次核验和既有费用账本。若使用远程查询向量，必须服务端独立锁定用途、输入、报价，单次结算、无额外重试或重复生成；禁止将 no_store 降级为存储查询结果。离线验证签名完整路径（非替换 search）、费用和撤权、回执重放、文章私密和缺证据。不得更改站点授权或使用真实模型。失败回退此组 Git，已有独立搜索保留；只有可证明预算及数据边界的方案才允许接通。

**离线结果**：受管问答沿用一个父运行、同一批文章分块与向量；对问题生成一次查询向量，不重新向量化文章。实际 Connector 把提问归类为 internal（不是公开文章），所以使用受信 reader 独立的 `site_answer_internal_query: true`，默认关闭，不能用 `reference_search`、同模型空间、后台搜索或客户端字段替代。PII 不外发给该向量路径。实测托管文本默认策略会把无效回答扩为 4 次模拟调用，已限定此用途零重试、无回退。空库不发查询。检索后撤权、改价会阻断文本调用，已发生的查询如实结算。

`test_bound_site_answer` 九例经过签名入口、临时 SQLite、worker、模拟向量供应商及模拟文本模型，不替换 search；验证回放、日/月预算、撤回、缺权限、错误任务、PII、变价、无效输出及 no_store 仅保留省略回执。另用 Toolbox 问题和输出 schema、按注册定义构造的 Ability、Addon 请求归一化及模拟 Cloud 回包复查 Toolbox 引用身份；不是在线 WordPress 注册或真实模型测试。相关 Cloud 回归 1171 通过、35 跳过（缺专用 PostgreSQL socket）；Ruff、mypy 通过，文章/页面跨端载荷 2 例及 119 网关离线 145 项通过。不能推导 119 已放行独立引用和问答，未修改信任配置、历史行、付费授权或部署。若发现新的任务未授权，应先核实独立用途，不新增索引或放宽原权限。

P6 整合说明：保留 P3 收尾与 P3.3 已验证的结构化工具帧误作文字问题。供应商把 DSML 调用标记作为普通文本时，Workspace 以 `provider.workspace_output_invalid` 拒绝，不解释执行、不补发。原有可见文字、编辑器任务和无标志请求不变。合约测试覆盖末轮不声明新工具、非法调用无输出、标记不作答案；不将检索故障诊断或部署快照混入。若正式结构化输出发生变化，先验证兼容性，再按上述顺序撤回。

### 2026-12-29 Workspace 公开标识列表（本地候选）

基线 `2f9683cf`。现有七个名称逐项准入，`list-post-types` 被拒，八项同报超过预算；不按前缀信任业务能力。仅增加一个固定只读载体 `wpab__npcink-workspace__public-identifiers`，保留每请求七个工具、两项并行、历史配对、权限、费用与 no-store。仅支持有限枚举选项和有界标识列表，不接受任意能力、原始参数或结果。Toolkit 持有真实注册、执行和本轮回执，Addon 核对出站授权；Cloud 不注册或执行 WordPress 能力，也不证明站点声明为真。旧版不声明时保持原行为。先验证来源替换、撤权、缺项、伪造回执和跨仓消息。先关闭宿主独立授权再回退本组，无数据迁移或在途操作变更。

本地验证：Workspace 专项 18 项通过。用替身 WordPress 注册环境和模拟 HTTP，真实 Toolkit 查询与投影、Addon 组包及 Cloud 校验和模型输入构造连跑四个选项，底层共四次读取；确认空保留空列表，失败不转空，截断不代表全集。仅在临时 Toolkit 副本声明并注册第三个同形来源后，六项均通过，Addon 和 Cloud 无额外改动。未授权、同名替换、跨用户或站点、伪造和撤权由插件测试覆盖。无真实模型请求、收费、站点写入或部署；未验证正式宿主授权或真人任务。

2026-12-30 独立审查复现：历史调用拒绝空参数，但即时回包中第二项空参数仍会连同首项一起交付。即时与历史调用共用原声明的枚举及参数检查，任一项非法则整批无输出，沿用原错误，不补发、不改旧工具。回归覆盖两项合法，以及第二项缺值、越界、附加字段或类型非法；不代表已发生越权执行。

### 2026-12-31：通用向量工厂的 SQL 兼容边界（变更前）

在 `c604a6cd` 以 `Settings.model_copy` 离线复现：`build_vector_backend` 对测试空串、开发 `None` 和生产显式 `postgres_json` 都返回 `None`，和显式开发 SQL 相同。正常启动已拒绝空值；生产搜索另有环境检查，不能据此推断线上已降级。但 `SiteKnowledgeService.vector_backend` 和 `source_evidence` 应用阶段均消费这个结果，后者会跳过外部投影，不能以空配置推断无需投影。

拟只允许开发、测试显式 `postgres_json` 返回这个兼容值，其他非 `zilliz_cloud` 配置在工厂拒绝。保留受管投影的独立凭据、停用期间的绑定与回执、SQL 内容、权限、`embedding_json` 和修复路径。验证无 SDK 构造、配置副本、来源证据与事务回归。若历史操作依赖错误配置，先暂停写入并核对未决项，恢复正确绑定；`c604a6cd` 为代码恢复点，不自动补投或重建。

**归档 `6df1e292` 后的本地验证**：以上四项拒绝用例（含 staging）原先均未报错，现均在来源证据写入前拒绝，不构造 SDK；开发和测试显式 SQL 应用仍保留向量、跨站隔离和幂等。此处仅收窄工厂，不代表删除所有旧 reader、完成现场切换或验证生产。Addon 临时补丁 `ab8ec76` 另已用 PHP 签名夹具验证开发首次状态前捕获、同站授权后投递，在 #463 候选上叠加也通过；不是实际 HTTPS 验收。

### 原生文章末篇撤回后的查询（变更前）

恢复点 `02f361c2`。已授权的原生文章搜索由 `SiteKnowledgeService` 在 `article_projection.ready` 后无条件调用 `_embed_text` 和向量召回。开发与生产配置形状的离线签名请求均复现：撤回最后一篇后，空结果仍增加一次合成 embedding、两条预算预占和一次向量搜索；不是实际扣费证据。

拟仅对受管投影复用首建空集核验：保留权限、报价、归属、清单及待处理检查，无模型记录时再确认 SQL 文档和分块均无行、同站 Strong 查询明确为空，才直接走原空结果响应。漂移、异常和未就绪必须失败，验证零调用、零预占及未命中与失败的区别。保留旧读取方、SQL 恢复事实及在途处理；若空集判定不可靠，暂停相关搜索并核对投影，不自动重建或回退 SQL。

**归档 `a47a6800` 后的本地结果**：两种环境形状原先均在末篇撤回后多派发一次。修复后签名请求复测：待处理时不探测，Strong 超时或仍有行均失败且不是未命中；明确空集才成功未命中。以上各次按 run_id 均无供应商调用记录和预算预占。指标中的模型为配置，不能据此推断已调用。向量库和供应商为替身，未授权或验证正式站点搜索。

### 开发站仅绑定图片时的文章暂存（变更前）

`e352dd87` 的 `SiteKnowledgeService.status` 在仅有受管图片绑定的开发站调用 `site_delivery_state`，但不返回已算出的逐类状态。离线重放 Addon 候选 `ab8ec76` 首次状态前保存文章、随后以真实签名查询覆盖：图片已绑定，文章状态缺失，`normalize_status_summary` 不能确认拒绝，`resolve_article_capture` 留下同意代次内的临时 ID。缺字段本身不能作为拒绝证据。

拟仅在已验证同站受管图片、文章 reader 与文章分区均不存在时返回现有逐类状态。验证图片就绪和暂停、文章明确未绑定、旧站重连、首次暂存处理及零派发。不得用图片绑定授予文章权限，不接管旧 reader、不主动清队列或更改在途回执。若发现状态与实际绑定不一致，暂停相应开发联调，回退到上述版本并保留待确认项核对；不得补发或重建。

**归档 `74e441da` 后本地复核**：覆盖查询在上述组合返回 `article=unbound`、`media=ready`，缺少图片挂载时为 `unbound/paused`；两类均未绑定的开发旧站仍无此字段。临时 PHP 联合夹具复测，首次暂存标记由未决变为同代明确拒绝，未建立文章绑定，无上传、写入或供应商调用。真实签名、模拟 WordPress 与向量 SDK，非 119 或生产验收。

### 文章与图片独立搜索授权（变更前）

`9961b398`：`DeliverySettings` → 目录管理代理 → `update_wordpress_delivery` → `save_delivery` 只管理投递，直接提交 `native_search` 会被拒绝，已有搜索策略只读。文章及媒体的新站绑定已各自保存站点资格，执行时还需共享策略许可。联合签名验证只能在夹具中构造双重许可；运营方无法从原入口单独确认或暂停搜索。

拟复用原 PUT、同一策略行锁、报价版本、审计和确认弹窗。单独的搜索操作仅修改已由该入口核验的本类策略，不接受报价、站点或凭据，不改站点清单；以原报价版本标识此次授权来源，保留手工搜索策略只读。首次连接按当时策略绑定，旧站重连不补开；关闭搜索保留投递，暂停投递时关闭同类搜索，重新启用投递不得自动开搜索。验证误提交、冲突、撤权、账户/预算异常时暂停、旧站和跨类隔离、零派发、PC 状态及回执。恢复前先从新入口停用已开启搜索，保留绑定与在途审计，再回退上述版本；旧页面不能代为撤权。仅有已验证的站点补授权需求时再评估单站操作。

**归档 `4b6ae9ff` 后本地验证**：开发和生产配置、文章和媒体通过原管理接口明确授权，新站获得资格，紧停仍能暂停，恢复不改报价；保存不创建运行、供应商记录或预占。既有无资格站重连仍无搜索权。临时跨仓夹具用该接口开关共享搜索，重放签名请求与丢回执：四组基础链路各一次索引、一次查询；两组替换图片各两次上传、两次图片及三次查询调用，最后撤回后不再调用。服务策略和站点资格分别撤回均拒绝且零新增调用、预占，失败不当作空命中。站点资格撤回使用测试夹具，未新增单站管理。模型与 SDK 为替身，未验证真实语义质量、共享部署、生产或人工验收。

### SQL 召回退出前核销（恢复点 `147275f1`）

`SiteKnowledgeService.search` 的显式开发/测试分支仍通过 `list_search_chunks` 加载最多 5000 条记录，用 `embedding_json` 做余弦评分。“一次性退役”是目标，不是该分支已删除的证据。`test_page_and_post_use_one_wordpress_identity` 的内链、相关文章、写作上下文及 `test_bound_site_answer` 的站内问答仍依赖它。即使 reader 选择 Milvus，`article_projection.reconcile` 也排除页面，`search_binding` 只认原生文章。不得跨用途借授权、预算或候选集。能提前确定无检索路径时，应在查询嵌入前报未就绪，不能按空命中结算。

- [隔离联调回执](https://github.com/npcink/npcink-ai-cloud/pull/1682#issuecomment-8248099339)仅证明合成站文章与图片投递、丢回执恢复、命中和撤回。不能证明常驻站的旧 `media_host.reconcile` 调用、历史队列、未决回执和投影待办已清零。删除宿主前按站点、对象、用途、版本和原幂等键核对终态；未知保留，不重投。
- 先验证同一索引按独立用途授权召回、文章与页面互转、撤权、重放零重复计量及后端失败区别于未命中，再移除 SQL 扫描、专用打分和配置。保留 SQL 授权、正文、版本、恢复向量、历史指标及免费撤回。失败时暂停相关用途，按恢复点核对在途，不自动降级或重建。

本地复验：受管 reader 选择 Milvus、页面已发布且另开引用权限时，内链请求原先先派发一次模拟嵌入才报未就绪。现在无可用召回路径时在派发前失败；三种引用用途均断言同一 run 无调用、无预算预占、无费用事件，且不构造通用后端。文章、指标、事务及知识库运行回归 274 通过，35 项缺专用 PostgreSQL socket 跳过。未验证真实付费模型或共享历史队列，未移除上述依赖。

### 独立引用与内部问答复用文章投影（实施前，恢复点 `9aebe864`）

旧 `article_projection.reconcile` 只写公开文章，切换页面会删去文章；非原生查询无法沿用该投影。拟在同一集合按受管 reader 的 `pages`、`retrieval=milvus` 和现有环境限制写入公开页面，类型互转清除旧类型，失败保留 pending。原生搜索继续只见文章。仅已批准引用或内部问答的开发/测试 reader 可在原签名和价格校验后使用对应范围；校验来源、用途、过滤条件和授权变化，不从原生权限推导，不开放生产新用途。旧清单不证明存量页面完整，切换前须核实存量及在途，不自动导入。验证强一致检索、SQL 复核、页面互转、撤权、重放与计量；回退先暂停用途并核销待办，不自动回退 SQL。

归档 `306c8eff` 后：独立用途在既有开发/测试授权范围内复用 `article_projection.candidates`。具备页面授权、当前清单及待办的旧 reader 才能把公开页面写入同一集合；页面摘要区分类型，原生搜索仍只取文章。未开放新站策略或生产的页面投递。引用未授权时不构造通用后端；投影未就绪不派发。查询嵌入后与召回后复核授权、报价和待办。

本地签名 API、Worker、模拟 SDK 与供应商等七组 474 通过，专用 PostgreSQL socket 未配置跳过 35。页面三种引用各一次查询嵌入和一次 Strong 搜索，原键回放不新增调用；问答成功一次查询、一次搜索、一次文本调用，嵌入期间撤权或改价不再搜索或调用文本。未验证新路径的真实集群与语义质量。Addon `43fea444` 的 `legacy_media_allowed`、`recover_dispatch_receipt` 和 `withdraw_media` 仍参与旧站补漏与撤回，不能据隔离站回执删除；须只读核销常驻旧绑定、在途操作和投影待办。保留历史快照展示与 SQL 恢复数据。

### 移除正式 SQL 向量扫描（实施前，恢复点 `0e1c3a22`）

`SiteKnowledgeService.search` 的 `MAX_EXPLICIT_SQL_SEARCH_CHUNKS`、`SiteKnowledgeRepository.list_search_chunks` 和 `embedding.cosine_similarity` 仅为显式 SQL 语义评分服务。开发引用和问答已有独立授权的集合路径，本地合成验证见上；旧站缺绑定应停止付费查询，不把 SQL 作为备用引擎。计划移除上述生产代码，保留投影候选的 SQL 核验和词法补充；通用检索无后端时在嵌入前拒绝。离线历史搜索测试用测试目录内的受控模拟命中，不在运行代码新增兼容开关。验证权限、计量、候选过滤、旧数据可读、未就绪和真实空结果；测试替身不证明真实部署。旧绑定识别、投递、撤回与未决回执另行核销，不能按检索删除一并清理。回退先核销在途，再按该提交恢复，禁止自动重建或降级。

归档 `bbebe954` 后，正式 `app/` 三个专用符号均已清零。离线 `historical_vector_hits` 仅供明确选择的历史测试，未配置投影的真实签名回归不加载它，断言旧配置失败、零派发、零集合查询、不计入未命中。连续两次查询分别执行 Strong 搜索，未读取 SQL 恢复向量；篡改摘要报告未就绪，转草稿后旧命中不可见。知识库、文章、图片、事务与相关内容本地 768 通过、35 项缺专用 PostgreSQL socket 跳过。未动旧宿主或常驻站。

### 关闭开发与生产的旧后端配置（实施前，恢复点 `d5629667`）

SQL 评分移除后，`Settings` 仍接受 `postgres_json`，工厂可在开发返回空后端，`source_evidence` 应用时跳过集合。拟只让正式开发及生产启动选择 `zilliz_cloud`，工厂对绕过启动校验的副本同样拒绝；已有迁移夹具的 SQL-only 事务模拟仅限 test，测试默认跟随正式默认。保留旧 reader 标记、停用后撤回、回执恢复、历史观测和 SQL 数据，不把遗留 reader 自动提升为 Milvus。验证三种环境默认、显式旧配置拒绝、来源证据、预算事务及无外连。部署前须核实并移除旧环境覆盖，不自动修改常驻环境；若尚有在途依赖，暂停切换、按上述版本核销。

归档 `34343fb0` 后：测试默认不再全局覆盖后端。开发、预发布和生产启动拒绝显式 `postgres_json`，绕过启动校验的设置副本也不能通过通用工厂跳过投影。仅 test 可显式选择旧值以隔离 SQL 发布事务，未注入测试命中的真实查询仍拒绝。旧 reader 中缺省检索字段仅表示旧绑定，绝不推断已验证集合；历史诊断值不改写。切换前检查环境覆盖、存量页面及未决回执；#1681 的旧站首次就绪校验只支持纯文章，不能用于含页面的存量集合。

本地使用与 Addon `43fea444` 同树的签名夹具，文章、媒体、知识库、供应商及站内问答等 883 通过，38 项缺专用 PostgreSQL socket 跳过，Connector 仅选 grounded 相关项。安全配置、部署契约和健康 105 通过；Ruff、定向 mypy、文档、发布规则及差异检查通过。未改 119、生产或任何存量数据，未调用付费模型。

### 历史受管文章与页面的投影修复（基线 `6390b14a`）

旧 reader 的 `article_projection.reconcile` 在 SQL 已提交后可重试，原先只有新站策略在上传前复核供应商。离线将供应商停用后，文章及页面 5 个参数组合仍走到后端构造哨兵；这不是现场外发证据。非空修复统一复核紧急停止、环境、绑定、账户及有效报价，不满足时保留原 pending，不构造客户端、不重新生成向量。删除已撤回对象仍须核对同站、索引及增量绑定，但不要求供应商在线。历史 SQL 事务模拟仅限 test 的旧绑定，不适用于新站或生产。没有自动修复、改写历史回执或开放新用途。

### 向量集合主键与重放（候选）

`upsert_chunks` 使用站点、类型、对象及块序号生成稳定 `id`。仅查 VARCHAR 类型不能保证重放覆盖同一行。基于锁定的 PyMilvus 2.6.2 在本地解码合成 schema，确认集合返回 `auto_id`，主键字段返回 `is_primary`，字段级 `auto_id` 在 false 时可省略。共用元数据探测现要求 `id` 为非自动生成的 VARCHAR 主键，集合自动 ID 标志未知也拒绝。离线第二个集合主键错误、自动生成或缺证的四例原先能激活，修正后均保持 staged，客户端关闭，无读写业务数据。关联测试 173 项通过，未访问现场集合。

### 后台识图在派发前核对向量投影（候选，`6390b14a` 回归）

Cloud CI `52934312233` 的后台媒体容量、批次与日限三例在本机重现：每个合成运行已产生一条模拟供应商记录，随后因 `site_knowledge.zilliz_config_missing` 失败。后台补漏必须落库，因此复用现有容量准入后的投影实例，先核对后端，再调用识图；发布时仍重取账户限额。缺配置时只记运行，不读取图片派发、不生成供应商调用或预算预占；可用时一次构造、一次写入。交互识图不强制投影。配图上下文是可选项，分别断言空召回与后端不可用，不把故障伪装成未命中。未引入备用集合或改动像素检索授权。

知识库测试工厂只在 test 下默认使用历史事务夹具，开发配置沿用真实默认值；未修改智谱业务或断言。四个相关文件本地 214 通过，1 项缺专用 PostgreSQL socket 跳过；模拟向量及识图，非现场验收。主线 `cf3d1338` 的 CI `52933292982` 与独立源码副本均复现旧智谱连接清除凭据失败，非向量修复范围。

### 2026-12-31｜托管任务成功交付与工具分别计费（本地候选）

基线 `53f084d5` + G2 `dbf4aa4b`。工具按实际调用沿用独立账本，不因父任务失败而撤销。同一父运行仅在完整成功、原授权仍有效且签名 Addon 收到相同回答时记一次服务费，不要求人工满意确认。回执只传摘要，不接收客户端报价。未确认时只允许同任务续查，不重启或重做工具。服务费不等待供应商成本，未知成本不按零释放。仅受信测试宿主显式启用，5 分为候选样例，不覆盖实际价格。未开放普通安装、正式余额扣减、真实外发或 WordPress 保存。回退先停新授权，保留原任务、计量和已记流水。

### 2026-12-30｜智谱托管任务与检索归属（G2，仅离线）

基线 `b94855ca`。复用 `RunRecord` 和原生文章检索，不新增检索入口或第二份结果。`CloudServices.managed_agent` 默认为空，未注入时无托管路由。显式模拟宿主仍要求签名、`runtime:execute` 和非紧停；按站点、签名密钥、操作者、任务及单次授权实例核对在途调用。Cloud 下发 `search_key` 作为检索幂等键，按站点、该键及预先计算的请求指纹查回成功且未过期的检索，核对用途、指标、命中顺序与降级状态。回传的 `search_run_id` 只做比对；缺绑定或可见性筛选后不一致即拒绝，不补回被过滤的文章。发送前持久化标记，回执不明不自动重发。父运行记录调用摘要、检索运行 ID 与绑定校验摘要，不证明模型采用或 WordPress 保存。

`tests/api/test_g2_search_binding.py` 本地签名模拟：同站并发错配、变更 `current_post_id` 或 `evidence_policy.min_score` 均未转发工具结果；正确回执重复提交未新增派发。此检查不撤销已执行的检索。撤回候选时停止新任务并保留在途记录，不将旧回执转交新实例。

**同一任务的离线终态。** Cloud `115a8abc`、Addon `fa91a4c`、Toolbox `8c722b50`，Toolkit 所用两份读取定义与 `a66114f` 一致。开发配置下使用 SQLite、临时 PHP→ASGI 签名测试桥及合成授权；同步队列清空后另用候选外的 `verify_article_projection.verify_and_register` 核验并登记文章投影。智谱、Embedding 和 Milvus RPC 均为模拟，不能据此认定普通安装已能自动完成核验。

五阶段记录（`stages.jsonl`）与终态汇总（`counts.json`）一致：同步、检索子运行和托管父任务均成功，父子绑定可核对。一次智谱会话内检索 1 次、命中 1 篇、读取正文 1 次，分别提交检索与正文回执；两次 Embedding 分属同步和检索。`answers.json` 中 Cloud 与 Toolbox 最终答案一致，范围声明只出现一次，明确仅覆盖该篇正文、不代表全站。两条模拟积分流水均属检索子运行（`runs`、`tokens_total` 各 −1 测试积分）；本次未启用托管积分结算演练，托管流水及扣分均为 0，不代表免费。未验真实 119 链路、PostgreSQL 并发、真实外发与账单、WordPress 人工采用及保存。


### 2026-12-31 原智能提问接智谱（本地候选）

Cloud 基线 `7596a83a`，配套 Toolbox `df507d1a`、Addon `7dc39a6`。继续使用原智能提问和 Addon 站点签名，Toolkit 负责可读正文，Cloud 保留检索、任务、供应商预算和账本。`approved_host_step` 只供隔离开发宿主预先指定站点、签名身份、操作者、原问题、智谱账户版本和单任务预算。120 秒内首次启动，运行另限 120 秒；重复请求不重发，缓存中的工具指令交付前再核对账户与日月预占。过期只收尾，不将未确认中断视作供应商已停。默认应用不挂正式适配器，不自动切换到回放。

本地 `test_zhipu_dispatch.py` 与 `test_managed_agent_shared.py` 定向 15 项通过。PHP 步进、Addon 签名、Cloud 和正式适配器联跑，向量命中与智谱 HTTP 为替身：一会话、一次检索、一次正文读取、两次工具结果提交，重复查询不重复计费。索引未就绪报失败、零正文读取，不等同空命中；测试账本中两种检索尝试均独立扣 1 分，正式适配器未扣 Agent 费。成功签收只扣一次 5 分仍是回放证据。撤权、预算不足、回执丢失和过期分别覆盖，不将未知成本释放或当零，预占不保证供应商端硬限额。

未验普通安装、真实凭据与供应商账单、正式服务费结算、119 浏览器及生产。回退先关闭隔离宿主，核对在途任务、预占与交付回执，再撤回本次接入；不清账、不重发，不恢复第二套界面。

### 2026-12-31 原智能提问签名交付（本地候选，替代上节未接服务费的状态）

基线 Cloud `ab4b078e`、Addon `4ccfd0f`、Toolbox `df507d1a`。受信开发宿主必须指定候选价 5 分，浏览器和 Addon 不能报价。正式适配器启动和签收复用商业授权，签收锁定账户、重核余额及原订阅、智谱授权与预占。启动不冻结用户积分，期间余额耗尽则拒绝签收，不透支。沿用父任务的已验证检索、未截断正文、成功终态、签名身份及答案摘要；未满足完整输入不计服务费。复用现有积分组件和套餐、奖励、付费余额分配，独立工具账不撤销。未知供应商成本仍保留预占；真实成本核销不在本次验证内。

本地 45 项定向通过，Addon `composer test:all` 通过。合成站点、向量命中与智谱 HTTP 下，PHP `answer()` 一次提问完成一次会话、一次检索、一次正文读取、两次工具结果提交。测试账本检索 −1、交付 −5；模拟签收已提交但响应丢失，再问仅一次查询，未重复读取、执行或收费。错误摘要、撤权、余额不足、截断不产生服务费；索引未就绪仍是失败，未读正文，只有按次工具费。

119 仅只读预检。独立 WordPress 模板为内部网络，Addon 默认拒绝真实 HTTP，默认 Cloud 应用未挂受信处理器；普通安装尚不可用。未启用真实费用、外发、生产或共享配置，未验浏览器及 PostgreSQL 并发。回退先停新任务、核对在途签收和预占，再退到上述 Cloud 基线；保留已记账流水，Addon 只需撤回测试夹具。

### 2026-12-31 原入口直连开发宿主（本地候选）

基线 `d07a3b11`，配套 Addon 归档 `5de6fb7`、Toolbox 基线 `c573f78`。隔离宿主在 `approved_host_app(services, **approval)` 上下文中运行专用应用，沿用上节单任务授权和签名校验。禁止混用回放；默认应用不挂此路由，退出上下文关闭授权。未改变智谱连接、凭据、日月预算、计价或账本规则。仅在获准后使用隔离网络；不能把整个应用开放到公网。

本机 `test_zhipu_dispatch.py` 和 `test_managed_agent_shared.py` 定向 17 项通过。新增 `dispatch_http` 由 PHP HTTP 替身经 cURL 直连本机 Uvicorn，不注入 `pre_http_request` 响应。错误问题零请求；一次正常提问 8 次签名 POST、一次会话、一次检索、一次公开正文读取、两份工具结果、一次签收，测试账本分别 −1 和 −5。签收丢失、紧停、索引失败另有用例，不是直连实测。智谱、向量命中、公开正文 HTTP 和凭据是模拟；没验证 WordPress 原生网络、真实供应商配置或费用。普通安装仍不可用。回退先停新请求、核对在途回执和预占，再关闭宿主，保留原流水；不重发未知结果。

### 2026-12-31 原 Cloud 应用单任务授权（候选，实施前）

`d07a3b11` 后的直连草稿由 `approved_host_app` 创建第二个应用，执行测试依赖回放夹具生成的账户修订与手填预算，不能证明常用后台配置能驱动同一应用。仅将未发布草稿的测试调用方迁到现有应用实例；`approved_host_step`、签名、固定智谱地址、站点/用户/任务绑定、预算、授权、收费与回放隔离保持不变。保留原草稿补丁及上述直连记录。由受信开发进程显式进入上下文，不增加网络授权接口；同一实例禁止并行开窗。计划检验普通应用默认拒绝、撤权后旧请求、跨应用隔离、真实管理 API 保存合成凭据到 PHP 签收。若不能隔离授权则关闭上下文，保留账本和在途回执，不自动重发，不部署。

**本地结果（替代上节专用应用草稿）**：`approved_host_app(app, **approval)` 只接收现有应用，不再调用工厂。宿主负责在服务开始前首次安装；实例内串行授权，关闭后返回 404，未授权的兄弟应用不继承。随第二次授权重放原任务不能取得待执行工具或再发请求；异常退出、生产拒绝和重复安装均已测试。并发保护仅限本进程，不宣称多进程常驻可用。

在临时源码导出中采用 #1683 `cdb84a82` 账户服务及设置测试，叠加当前执行候选（账户模块仅补版本计算），智谱相关定向 115 + 14 项通过；未运行六项历史七牛夹具。PHP 直连案例先经同一应用的 Admin API 创建停用连接、设置日月预算、启用，未产生任务或预占；显式授权后原 Smart Ask 发起 8 次签名 POST，1 次会话、1 次知识检索、1 次正文读取、2 次工具结果、1 次签收；模拟积分检索 −1、交付 −5。签收丢失只续查；索引未就绪为失败而非空命中，0 次正文读取、仅检索 −1。模拟凭据、智谱 HTTP、文章与向量；未写 WordPress、未真实扣款。仍需受信进程授权、Addon 授权与网关联调，未更新 119，普通安装及生产不可用。回退关闭授权后恢复 `d07a3b11` 对应路由和测试，保留账本及在途记录。

### 2026-12-31 应用启停绑定单任务（实施前）

`b555bb39` 的测试在应用外手动包裹授权上下文。复用同一上下文进入 FastAPI 生命周期，受信进程显式提供一次授权，默认启动不挂载。不得从请求、环境开关、账户启用状态推断费用授权。验证启动、停止、重入、过期、紧停、回放冲突及 PHP 签名链路；失败时关闭授权，不重建任务。旧上下文继续服务测试与调用方，不引入第二个工作进程或新账本。

实施结果：`create_app` 只接受受信进程显式传入的 `ManagedApproval`，同一授权只能在签发进程启动一次，首请求期限从签发起算 120 秒，不随启动刷新。复用原路由与关闭逻辑；默认、兄弟应用和关闭后不开放，拒绝生产、回放混用及紧停执行。回退停止授权并恢复 `cb3de0d1` 的应用与路由，不撤销已提交的回执。

本地 `test_zhipu_dispatch`、`test_managed_agent_shared`、`test_managed_agent` 合跑 56 项通过，6 项旧七牛用例缺少原始 `qiniu` 夹具失败。开启 Uvicorn 生命周期后 PHP 回环仍为单会话、检索一次、读公开正文一次、签收一次，测试账本检索 −1、交付 −5；签收丢失只查状态，索引未就绪不按零命中交付。供应商、向量和站点数据为替身，无真实费用或 WordPress 写入。默认启动器没有签发授权，未支持多进程共享或自动重启续用；119、普通安装与生产均未开通。

### 2026-12-31｜账户合并后的执行候选（未部署）

从 `a1063c3e` 整合 `56d4e726` 的执行路径。保留主线账户页、#1687 旧连接停用保护和 #1682 向量实现；不把旧 UI、旧账户准入、独立 CLI 读投影或另一套检索带入本次候选。检索绑定写入同一父运行，临时回退只停止新任务并保留在途、预占与签收记录，源码恢复到本次基线。

历史离线用例沿用 `historical_vector_hits`；开发直连用例显式模拟命中或无可用索引，不访问真实集合。账户、派发、签收、并发检索绑定、跨仓及商业回归合跑 176 通过，6 项缺少七牛原始夹具未选。模拟成功一次检索、一次公开正文读取、两次工具结果、一次交付，测试账本分别 −1 和 −5；未就绪不读正文、不计服务费，丢签收只查状态。测试不证明真实 Key、日月预算、Agent 和环境绑定或供应商费用上限。Cloud 预占不等于智谱端强制停费。仍需受信单进程授权和 Addon 任务授权，未接普通安装，未变更 119、生产或实际账本。

### 119 常驻开发进程的一次托管授权（实施前）

基线 `e923fe2c9`。`create_deployment_app()` 未给常驻开发应用交付 `ManagedApproval`，保存账户和资源绑定后仍返回 404。仅在 119 单进程开发 API 内，用私有 Unix 套接字接收同容器同身份受信操作进程的一次明确授权；部署标识只限制可用环境，不代表同意收费。受信边界是已能在该 API 容器以应用身份执行代码的操作者，不是 WordPress、浏览器或网络请求。不得把套接字目录挂载给其他进程组。授权不写文件、不由账户配置或请求推断。连接独立挑战，单窗口，断开或超时关闭，不恢复旧授权。原应用、签名、账户修订、站点、用户、任务、预算、积分和回执规则不变。WordPress 仍须独立同意；只在本次临时用户的 Smart Ask 调用进程开启，不全站开启。

计划检查默认关闭、非目标环境、错误及重复授权、并发、撤权、到期和原签名路径；真实执行仅限单独授权。回退先断开授权并核对在途回执及预占，再使用已核实的前一版 API；未知费用不释放，未知结果不重发。非普通安装或生产方案。

候选结果：在 `create_deployment_app` 的开发生命周期内限定 Linux 非 root PID 1、干净且有版本标识的 `119-candidate`。私有临时目录只保存套接字；同 UID 对端须在 5 秒内应答随机挑战并给出完整绑定，限本站、预占最多 1 元、交付 5 积分。120 秒内断开、发送任意字节或关闭应用即撤销，不承诺中止已发出的调用。授权窗口不等于智谱端费用上限。当前本地开发套接字、原执行和签名回归 58 项通过；6 项历史七牛用例缺原多供应商夹具，未改断言。macOS 模拟 Linux 对端身份，真实 Linux 身份、119 部署和付费执行未验。

### 119 单次授权关闭时结束工具等待

基线 `96070f821`。一次实际检索鉴权失败后，WordPress 未提交工具结果，原授权断开，父运行仍在等工具。新授权不能接管旧会话。沿用同一运行和预占：先撤销授权，等当前步骤退出后关传输，在行锁内仅对本次派发标识和会话绑定一致、仍等工具且无发送或签收标记的运行记 `managed_tool_window_closed`。这是本地任务失败，不代表上游已停止或免费。无额外外发、工具重试、服务费或预占释放；旧任务、发送未知和清理失败仍走原超时回收，不以新授权补发。回退到基线时先关闭授权并核对在途及预占。

本地离线回归 117 通过，23 项可选测试跳过。模拟工具无回执后关窗，单次创建、无新增外发、服务费 0、两笔周期预占未核销；发送中、绑定变化和数据库异常不伪造终态。未复测付费请求。

### 原生文章检索准入估算（2027-01-01）

基线 `83a96167d`。119 实际一次 Smart Ask 任务：1 次检索，20 Token，账本运行 1 分、用量 1 分、签收 5 分。只按能力名称估算会漏掉查询向量用量。对明确指定原生文章检索面的请求沿用 Token 向上取整函数，准入时计入首个非零单位；这是短查询估算，不是固定收费或最高费用。其他检索、同步、状态及实际结算不变，失败不补造用量。余额只够 1 分时可能提前拒绝，避免已知不足仍派发。智谱 1 元为预算预占，未有供应商实际费用凭据，不推算、释放或重新发送。回退恢复原估算，不变更历史账本。

### 开发站 Smart Ask 有界委托

逐题开窗打断连续试用。保留精确题目授权；仅同一开发宿主私有控制通道可显式改用 1–3 个任务、180–3600 秒的委托。签名请求不能选择或续期。绑定原站点、连接、账户修订和本次管理员身份；同一进程串行准入，按任务保留独立会话，首次尝试即占名额，换 ID 重发同题不再启动。末 120 秒仅允许已有任务续查、提交工具结果和签收；即使同 ID 首次费用准入失败且已缓存适配器，也拒绝再次启动。断开控制连接即撤销，不自动重试或回退。每任务沿用 1 元预算预占（非实际结算或供应商硬上限）、签收 5 积分及工具独立计费。原账本、公开文章范围和单任务时限不变。

验证入口：`test_managed_local.py` 和 `test_zhipu_dispatch.py` 覆盖授权形状、关闭、重复与限额。撤回时关闭控制连接并撤销对应 WordPress 临时委托，不清在途记录。仍依赖开发宿主，不开放生产或普通客户自助发放。

### 2027-01-01 智能提问直接发送（变更前归档）

恢复点 Cloud a35706299、Addon 6540985、Toolbox c4afef23。此前 Smart Ask 逐题勾选，Addon 验证页面条款后直送，Cloud ManagedBinding 指定单个 actor。用户确认这两项人为选择不适合日常使用。拟移除个人白名单和勾选控件，沿用原提问入口、页面费用说明、现有模型分类和签名任务；只有本站文章路由使用托管执行，不在失败后再跑传统问答。其他入口和离线回放不新增授权。

保留开发环境限制、站点与密钥、管理员及共享权限、会话和任务所有者、在途回执、积分和供应商预算。上线前验证普通问题、跨人拒绝、旧页面、撤权、重复提交及签收；不迁移历史账目。有在途先排空，异常停用并成组恢复上述版本。只有真实权限或计费证据表明需要逐人限制时重开。此处不是部署或实测记录。

本地候选核验：站点和签名密钥保持固定，两位管理员各自重复启动仅创建各一个模拟会话，交叉查询拒绝。原勾选入口移除，旧 `agent_fee` 仅用于拒绝旧页面。普通问题和文章任务各分类一次，后者不再调用传统问答，失败不回落，未决重提只轮询。离线 CLI 真实 HTTP 限回环测试，仍保留签名；未扩大站点共享范围。两插件 `composer test:all`、智谱跨仓模拟 17 项通过。119 普通分类仍依赖一次性许可，未改该网关、未验证真实费用或生产，不代表普通安装已能自助。

### Smart Ask 启动拒绝与未知回执（改动前）

`c2b0390d6` 的日常适配器在启动事务内预占供应商预算，`provider.budget_exceeded` 被路由并入 `managed_agent.disabled`。119 实测分类和状态读取成功、启动 403、未产生新任务，日预算余量为零；无当次细分错误码，不能把任意 403 推断成预算不足。仅在首次预占明确超额时返回专用 403 `managed_agent.budget_exceeded`，不改积分、价格、供应商额度、执行或签收。验证独立的客户配额、预算、撤权和在途回执；若误判，回退错误映射，保留未知回执。

本地验证：智谱调度与跨仓模拟共 32 项通过。预算拒绝后仍仅一个模拟会话、一个任务和原有两条日/月预占；账号额度不足时没有任务和预占。同步校验插件已返回的 `article_links: null`。另 6 项七牛用例缺少旧多供应商夹具，未通过，不属智谱验证。未改共享环境或调用真实供应商。

### 日常智谱任务预占（改动前）

`b5476777` 的 `_daily` 固定预占 1 元。119 只读：6 个已结束任务（4 签收、2 失败），按日侧去重共预占 6 元，无逐笔实际金额；用户提供后台累计 0.08 元，不能据此回填单笔账。新任务改用 Cloud Settings 的 `managed_task_reserve_cny`，默认 0.05 元，约为按启动粗估均值的 3.75 倍，并非报价或支出硬上限。保留原账户日月门禁、签收 5 分、旧账和独立试验授权。金额参与派发指纹，切换或回退至 1 元前必须复核无在途和待签收回执。验证重复启动、跨用户、超额、签收和重启。

本地结果：`NPCINK_CLOUD_MANAGED_TASK_RESERVE_CNY` 默认 0.05，按分配置 0.01–1 元。智谱与跨仓离线 32 项通过（不含 6 项旧七牛夹具）：日限 0.10 时两位用户各重复启动一次仍仅两个会话，日、月各两条 0.05 元预占，实际金额为空；第三个并发请求先被并发上限拦截。覆盖旧值 1 元时另验预算超额拒绝。119 本次只读，当前周期存量预占不追溯调整。

### 2027-01-02｜近期公开文章字段（离线候选）

基线 `ab31d18a1`：语义候选不是发布时间排序，正文不能证明手动摘要、特色图与分类。仅 MockTransport 回放可显式选用含 `list_recent_posts` 的快照。同一任务仅一次列表，不能混用检索或据此读取正文。WordPress 复用 Toolkit 列表与当轮引用批检，Cloud 校验签名、调用、数量和三态字段。有效空集与读取失败分开；未知不推断为缺失。不改变日常智谱版本、权限、计费或既有回执，不删除旧入口。真实接入前须核对供应商快照、站点授权与签收条件，排空在途；回退到原两工具快照，不重发未知结果。

本地 `tests/api/test_managed_recent.py`：Toolbox `6064444a`、Toolkit `0cb2374`，模拟 WordPress 注册回调与智谱事件，真实 PHP 投影、Addon 签名和 Cloud 校验。正常三篇一次列表、一次批检、一次工具结果，无正文外发、向量请求、预算或扣分。空集只查列表；列表报错和批检中转为密码保护均不提交，轮询不重读；重复有效回执不重复提交。未知分类保留 unknown。工具选择来自模拟事件，不证明自然语言选路、实际站点排序、模型判断、真实费用或生产可用。

### 2027-01-02｜同一 get_article 的分段阅读（仅隔离回放）

`8b75c46e` 的纯文本首段无法证明“详情”没有链接或后文缺失。仅无 grant 的智谱 MockTransport 在模拟创建会话时用 `agent_with_overrides` 覆盖完整工具列表，并核对返回快照。仍只检索一次、首批最多三篇，每篇每段最多 2000 字符；续读单篇且仅限当次返回的 UTF-8 字节位置，全任务最多两次。`next_offset=0` 表示已到投影末尾，不把末段当全文。原有实际供应商、积分签收、匿名读取及普通问答不改。未核实真实快照、模型选路、额外耗时及多段签收前不启用；回退停用新回放，不重试未知回执。

`tests/api/test_managed_agent_shared.py -k markdown` 使用合成正文、真实 PHP 解析与签名、模拟事件。成功路径一次检索、两次匿名读取、三次工具结果；识别标题、代码、链接和图片，首段未见的证据在末段取得。改文第二次读取后不提交，转草稿不再读取。另测错位、跨篇、超限和旧工具拒绝。无真实模型或站点操作。

### 2027-01-02｜日常阅读契约候选（替代上方仅回放范围，不含最近文章）

`32e26943` 的固定提示禁止再次阅读，旧签收又会把最后一段当成未完成。仅开发站既有签名启动可声明 `reader: markdown.v1`。保存任务级选择，重建适配器时恢复；旧启动与在途不改。逐篇跟踪连续字节位置，全部所读文章到末段才具备原签收条件；仅节选不收交付分。检索仍限五个公开候选的标题与编号，索引不是正文授权，不增查摘要。无用户选项、额外检索、网关变更或重建。回退前排空在途，先撤声明再撤服务端支持。

合成 WordPress、真实 PHP 和模拟日常智谱派发：一次检索、两次匿名读、一会话，签收后重复轮询仅一笔 5 分交付，节选无交付扣分。119 只读确认现站有转换依赖、未装候选；公开样本仅本地投影，未验证真实会话、模型选择、费用、时延或正式安装。独立审查与主线门禁完成后才能更新 119。

### 2027-01-02｜近期字段与正文同会话可选（开发候选）

基线 #1717 `c4b18b8fe`、Addon #477、Toolkit #341 已在 119 验证原两工具：一次提问，五个候选，两篇到末段，38.84 秒，交付 5 分、分流及检索 0.22 分；智谱实耗未知。正文不证明手动摘要、特色图或分类，向量顺序不代表时间。沿用上方近期字段链路，拟由开发站 Addon 确认 Toolkit 三项能力后签发 `markdown.v2`。同一任务只选一次近期字段或原主题检索；不开放列表转正文、分类名、媒体详情、私有内容或写入。非空且三态均确定才可按原签收扣分；空集、未知、异常不收交付费。普通问答及旧任务不迁移。验证正常、缺字段、撤权、失败、重复签收与旧快照；独立核实 Toolbox 分流。回退先撤 Addon 声明，排空在途再撤 Cloud。无生产变更。

本地验证（非实发）：`test_managed_recent.py` 以真实 Toolbox 签名入口、Addon 请求和 Toolkit 投影配合模拟 WordPress 能力、站点状态及智谱事件。最近三篇：列表 1、同序批检 1、工具结果 1、正文及向量 0；终态重取仅一笔模拟 5 分。空集 1 次列表无批检，未知保留三态，两者无交付费；报错或转密码保护不提交，重复轮询不重读。旧两工具、检索与列表互斥及授权回归通过。未验证真实文章排序、自然语言分流、实耗或正式安装。分类仅有无，媒体仅特色图是否设置，不扩到标签、文件和站点配置。

组合核对：Addon `cde1295`、Toolbox `699bce6b`、Toolkit `0dba66c`，近期及 Markdown 共 19 项隔离回放通过。三工具快照退回两项时，发送问题前停止。Toolbox 按当前请求可用性限定逐篇任务，保留全站抽样路径；分流仅有模拟证据。
