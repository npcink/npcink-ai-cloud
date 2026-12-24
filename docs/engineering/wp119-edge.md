# P18-G｜119 WordPress 开发网关（非生产）

## 变更前归档 · 2026-12-23

基线：Cloud 仓库 `5d7fac65`，119 运行 `53742a0f` / 前端 `710a4b40`，Toolbox #516。原先只在 119 的 `~/npcink/wp119/native-article/articles.js`，只读绑定 edge `/etc/nginx/articles.js`，SHA256 `68e9c4ac897eee8862943067b08a1492b69dc533386c34c17dce8f0ad8226316`。操作机私有原件 `~/.npcink/wp119/p18-g/before.js`，不含账户配置。不是生产代理，也不由 Cloud 源码同步接管。

Addon `class-cloud-runtime-client.php` 签名 → WP edge Nginx 精确 POST `/v1/runtime/execute`（640 KiB）→ `articles.gate` → 原始字节经 `@native_article_checked`、单文件 preview.sock → Cloud `app/api/routes/runtime.py` 验签、授权，运行层做路由和预算。`cleanup` 只收媒体状态/删除，`allowed` 收文章查询、单篇更新/撤回，`media` 收像素查询、索引、撤回；两个 GET 幂等回执前缀由 `receipt` 校验。权益、连接、上传、批次、下载、确认和运行 GET 是 Nginx 其他路径，不随此文件开放。

问题：入口重复写签名头、回执、知识库信封和固定 20/60 秒。Smart Ask 的 `Smart_Ask::read_preview_followup` 默认被拒，前两次受限验收都靠现场改 JS、重载、再恢复。Cloud `contract_validation.py` 对该契约显式零重试且无备用时标记 single_provider_attempt，并不限制成一次试点。过去的模型输出失败和本地校验拒绝都有 Cloud run，不是网关 403。

计划：合并公共校验，以正整数上限代替固定超时；保留各入口载荷、来源、数据分类、签名头、存储、禁止直写及原有清理例外。不能因为后端验签就允许任意已签名调用。以容器本地短效、一次、精确匹配测试输入的离线许可代替按题改代理；无许可默认关闭。不在网关解释自然语言、不设管理端点、不保存明文。权限、预算和外发审批先于签发；许可不是用户授权或预算账本。

先测试文章/媒体/清理/回执，拒绝错误站点、签名头缺失、越界、扩权、未许可、过期和重放；再在专用锁内校验原文件和服务版本，备份、语法检查、重载、复测双端及签名权益。禁止实发索引和用真实消费制造负例。异常仅在候选摘要仍匹配时原位恢复基线、校验并重载；漂移暂停。只有新调用方、安全缺口或可复现阻塞再扩范围，不恢复按题补丁。

## 操作边界

源码 [articles.js](../../deploy/wp119/articles.js)，离线 `node tests/contract/wp119-edge.mjs`。仅合并公共信封、签名头存在性、回执判断；原知识库 20/60 秒变为正整数上限。`site-knowledge-status` 仍不带 TTL/policy；媒体删除仍要求明确的清理策略，不能连同其他请求放宽。Cloud 才验证签名。严禁用本文件替换其他 Nginx 配置。

选择器默认关闭：edge 容器的 `/run/wp119-selector` 正常不存在。仅单次明确获准的合成草稿验收，在项目独占锁内核对站点、版本、价格、累计预算及零重试/备用后，操作机从**已审查的预期输入**计算许可，不从待放行的网络流量自动签发。按 Addon 序列化字段顺序，解析请求和第二条消息 JSON，只将 observation.reference 替为 `article_UUID`，依次对第二条消息及外层做 JS JSON.stringify，UTF-8 SHA256 小写十六进制即文件名。对每个已授权输入只创建一个空文件，专用临时目录 root:nginx 0730，使用容器时钟。禁止通配、复制生产输入、自动重发或在窗口中续期。最大 3200 字节、1200 输出 token、15 秒、no_store、仅一次。10 分钟内由 worker 在转发前 unlink，竞争失败、过期、缺文件或异常拒绝。后端拒绝也不返还许可。收尾删除本次未用文件和空目录，不向 WordPress 提供目录权限。不重载、不向请求加授权头。Cloud 预算仍独立生效。

变更文件须用 `scripts/dev119.py` 的专用锁、校验当前挂载摘要、原位写（单文件绑定）、`nginx -t`、reload、复核。仅当当前与已审候选相同时允许反向恢复。宿主文件不替换 inode，未动 Socket；复验见[119 迁移规范](../119-development-migration-v1.md)。无外发权限时只运行离线用例，不将通过等同于实发模型成功。

## 网关验证回填 · 2026-12-23

- 归档 `e4bafce2` → 候选 `c21ffe93`，挂载 SHA256 `e6ad6b06df3ac4a8416ba93a5629f5ad78d17e5d3bdb0bfbcc126a151b662aba`。初次核对发现另一会话已更新 API，停下复查后按 `f3bf0362c859` / `710a4b40` 验收，不回退 Cloud。119 另存 `~/npcink/p18g-edge-backup/before.js`。仅更新 WP edge 绑定脚本并 reload，无站点权限、生产或账单变更。
- Node 108 项，包括文章、媒体、删除、状态及回执正反例；119 容器内 nginx 用户 njs 0.8.10 临时隔离目录：文章通过、无许可拒绝、单次通过、重放拒绝。知识库用合成载荷，未真实改索引。切换后 `nginx -t`、18010 新连接、授权 overview、18020、Addon 签名权益 GET、临时编辑登录和移除通过。
- 真实浏览器 + 合成草稿 + DeepSeek Flash：两轮许可按预期各消费一次，清单原序 3、1、2 → 大于 500KB 原序 3、1。再以六份许可验证时前三次转发，第三次 Cloud 已接收，模型 600/600 后 `provider.output_contract_invalid`，其余三份未用即撤销。无网关重载，未启用转换。**网关验收不代表模型可靠性或替换恢复验收**。细节仅在操作机 `~/.npcink/wp119/p18-516/README.md`。未验证生产或人工验收。

## 2026-12-23 文章审阅 v2 · 实施前记录

基线 `5871d50e`，119 edge `e6ad6b06` 仅放行受限知识库与临时选择器。Toolbox → Addon 已签名，合成审阅离线 403、现场无运行记录。计划在原 POST 入口为 `article_review_cloud_request.v2` 单独核对信封、8192 字节、30 秒、零重试、无备用、不存储。沿用一次消费机制，使用独立 `/run/wp119-review/` 空文件，文件名为离线审查过的合成请求原始字节 SHA256，不归一化正文，不从网络自动签发。目录权限、时钟和销毁同选择器。禁止复用许可；仅获准的单次验收可临时创建，平时关闭。Cloud 仍验签、授权、限额及控制 2400 输出 token。验证错配、过期、重放、原入口与回退；如有异常撤许可并按原摘要恢复网关，仅新契约阻塞或安全问题重开。非生产。

实施结果 `2cbd0b09`：121 项 Node 检查通过，119 nginx 用户独立 njs 验证文章、选择器及审阅各自许可，原位备份后切换 `0c4b8d84`，语法、健康和签名权益通过。API `70bcbd89`、Web `0cba3f8d` 不变。WP 业务方法通过 Addon 签名实发一篇合成文章，HTTP 200，三类定位正确，零无效提示，只读；一次调用日/月各核销同一笔 ¥0.014762，不相加。许可目录已撤。未做人工作品质量、浏览器点击或生产验收。

## 2026-12-24 · Workspace 只读验收

原 `0c4b8d84` 只接受知识库、选择器和审阅，官方工作区首次请求在 WP edge 返回 403，无模型调用。现有 `consume` 复用于 `workspace_readonly`，仅开发站签名 POST、文本 inline、`wp-ai.short-text`、仅建议、internal、no_store、零保留和重试。每步 48 KiB、2048 输出 token、60 秒以内。站点、签名与工具内容仍由原 Addon、Toolkit 和 Cloud 校验；不开放普通连接器任务。

正常没有 `/run/wp119-workspace/`。在项目独占锁内，仅对操作机发起的已批准新会话，在发出前检查固定问题、公开搜索及正文工具回传、预算与轮数。用幂等键 + 单个 LF + 原始请求体的 UTF-8 SHA256 小写十六进制作为空许可文件名。目录和消费规则同审阅；不从代理流量签发，不在 WP 保存许可。至多三步，退出或窗口超时撤销余下许可并删除目录。以后无需重载网关。异常先关窗口；脚本回退仅在挂载仍为 `7f8757cf` 完整候选时，按上述锁和原位流程从 `~/npcink/workspace-p1-edge-1224/before.js` 恢复并复验。

119 API `e25999a12809` / Web `0cba3f8d5a4c`，Node 138 项、容器 njs 原入口及无许可/单次/重放、nginx -t、入口及普通编辑拒绝通过。一次官方 REST 新会话完成，三份许可已消耗，目录已撤。操作机 `wp119-workspace` 默认免费预检，`--approved-once` 须另有当次公开内容外发和预算授权。只验证开发站，不表示浏览器端到端、生产或人工质量验收。

### P2.1 常态授权（119 已启用）

在 P1 `7f8757cf` 基础上，仍由 `workspace()` 核实站点、只读操作、原有限制。存在 `X-Npcink-Workspace-Proof` 时，仅接受开发站按本次授权代次派生的密钥对原 P1 摘要计算的 HMAC-SHA256；缺失配对文件 `/run/wp119-daily.key`、内容变化或证明无效即拒绝，不消费临时许可。无此头仍走 P1。Cloud 继续独立验证签名、重放与费用；MCP 复用文章检索，不走文本许可。无新增 Cloud 接口、账本或数据库迁移。Node 145 项及 119 隔离 njs 通过，切换前验证完成。关闭先撤 WP 授权再移除本次配对；仅在现有文件仍为候选且无其他会话写入时从 `workspace-p2-edge-1224/before.js` 恢复并复验。配对丢失须复核，不能自动重发。

2026-12-24 119 切换回执：edge `9512643c`，已授权管理员的 Workspace REST 新会话完成，3 次文本和 2 次检索；MCP stdio 1 次检索。六次运行已核销，共 ¥0.01023363。详见 Toolbox `docs/platform/workspace-knowledge-p1.md`。未发生产。

## 119 开发网关职责与退出条件（2026-12-24，变更前归档）

开发环境复用正式业务链路。例外必须说明真实风险、已有保护的缺口、责任方及退出条件；不按标题、摘要、提示词或测试题加分支。试点通过不等于日常授权，未知操作默认拒绝。权限不同可以共用数据与校验，不能共用许可。

**基线与复现**：`01a7519f` 已有单知识库，但不含 Workspace `6c61e589`。合并两者的恢复点 `4b0bc983` 与 119 挂载 `6e32bd68` 逐字相同，原 212 项通过。Addon `class-cloud-wordpress-ai-text-model.php` → `normalize_wordpress_ai_connector_request` → 签名 POST `/v1/runtime/execute` → `articles.js` → Cloud。原网关只认 `wp_ai_workspace_` + `workspace_readonly`；标准 `wp_ai_connector_` + `text_generation` 必拒。Addon `decode_response` 在识别 HTTP 错误前先解析 JSON，非空 HTML 拒绝会变成本地 502。计划将本层拒绝改为固定 JSON 403，不猜 Cloud 的报错，不记录明文。

| 范围 | 责任及去留 |
|---|---|
| 状态、已受理回执 | 保留签名、站点和原查询范围。未知结果不重投。网关 GET 白名单只有原文章和来源回执，不借机放开任意运行读取。 |
| 文章与媒体 | 保留独立读写授权、撤回、单项范围和数据分级。搜索可能付费。Cloud 无法代证 WP 匿名可见性、管理员首次建库许可或共享机影响；不删这些保护。 |
| Smart Ask 合成选择器、文章审阅 | 前者只规范化特定合成引用，后者绑定原始字节；不兼容，保留各自范围。普通站点诊断仍非该选择器，不借许可。只有替代入口覆盖原调用者、窗口关闭且无在途才退出旧脚本。 |
| Workspace / MCP | Workspace 保留独立常态证明和原单次许可，坏证明不得降级；MCP 走已有文章路径。只提取共用的站点、签名信封、超时、载荷限制和摘要算法，授权相互隔离。 |
| 标准文本 | 原生 Ability 负责标题与摘要，Cloud `validate_standard_text_request` 负责文本、schema 与模型字段；网关只收受限内联文本，按已批准幂等键和原字节一次消费。拒绝未知授权、其他站点、工具、批量、PII、额外策略和写入；不自动给在线流量签发。 |

Cloud `contract_validation.py` 核实站点和执行范围，`wordpress_ai_connector/runtime.py` 用托管配置覆盖请求重试与备用。一次许可不等于一次模型调用。119 `e4024b46` 只读快照：短文本一个 Flash Responses 槽，max_retries=0、allow_fallback=false，输入/输出 2/8 元每百万 token。发放前在同一锁内复核路由、限价、余额、实际数据范围及在途回执；无法保证单次或金额即停。日/月供应商预算不是站点额度，不另造钱包，不改共享限额。普通文本 Addon 默认 result_only、86400 秒，非 no_store；未经确认不外发私人稿件。

**计划与回退**：正例用 Addon 原生信封，反例覆盖篡改、未授权、超时、过期、重复、混用证明、跨站、错误响应；回归知识库、媒体、选择器、审阅、Workspace。共享切换另核锁、版本、原件备份、临时许可及配对、nginx 检查与原用户路径；仅在目标摘要匹配时原位恢复切换前原件，复验，不回滚 Cloud 数据或覆盖并行工作。仅真实遗漏、费用或权限缺口重开，不移除仍有消费者的机制。

### 只读媒体清单补充归档（实施前）

Addon `read_media_source_page` 用已有 `site_knowledge_status.v1` 读取媒体 ID（游标、100 条），Cloud `normalize_media_source_page` 及 `service.status` 已按站点执行，`4b0bc983` 只接纳单媒体状态和覆盖率。采纳投递补漏会话的分页反例，合并三个读操作的状态信封，单媒体删除仍走原有独立 sync、来源键及策略。不得因返回空页、失败或清单不完整推断可撤回；不启动补漏任务。验证读写混用、跨站、边界、缺字段、原有删除与回执；回退同上。只在正式读取合同变更或真实调用阻塞时再调整。

### 标准文本回执缺口（实施前）

`execute_with_receipt_recovery` 发现未确认时保存原键，`recover_text_result` → `get_run_by_idempotency` 只查原运行。现场 `edge.conf` 只有 article、site_knowledge_source 及独立的 ask_media_batch 入口，前两者走 `articles.receipt`。仅改 POST 会导致响应丢失后无法恢复。Cloud `app/api/routes/runs.py` 已要求 `runtime:read`，按签名站点查询，不触发运行。计划扩展已有 UUID 回执校验到 `wp_ai_connector_`，仅 GET；原有文章及媒体路径不变，不允许任意键或附加查询参数。缺失/错误均不能授权重发。共享切换必须同时备份并复核 edge.conf 与 JS，先验证只读再启用新许可；有在途先禁新许可、保留查询直至终态，不直接撤回查询。回退恢复两份原件。若签名或站点隔离失败立即停用新增授权。

### 实施与验证 · 2026-12-24（本地候选，不是共享切换）

`5e065b04`，JS `6c725cea`。`connector` 取代独立 `workspace()`，保留原证明和授权边界；`statusRead` 合并覆盖率、媒体分页和单项状态，删除路径独立。原生标准文本复用已有 `consume`，目录 `/run/wp119-text/` 默认不存在；空文件名算法与 Workspace 单次许可相同（原键、换行、原始字节），仅对应 `wp_ai_connector_` UUID，最长 10 分钟。仅在锁内对已审查、批准的公开输入签发；不从网络流量反签。48 KiB、60 秒，显式 max_tokens 上限 2048，缺省按 Cloud 估算（不能当作 2048 硬限制），必须按实际最大可能成本复核。不要把无额度、过期、非公开、错误站点或路径失败自动切到 Workspace。供应商共享计数器快照：DeepSeek 日/月限 5/30 元，SiliconFlow 3/15 元；按 provider、账户类别和周期归集，非站点预算、非消耗账单。未新增或放宽常态授权。

新版拒绝为固定 403 `development.access_denied`，不暴露许可详情。119 已装 Addon 0.4.5 的真实解码函数用合成响应验证：HTML 403 → `cloud_runtime_response_invalid` 502，候选 JSON → `cloud_development_access_denied` 403。上层 UI 是否保留提示未验证。没有改变 Cloud 业务错误、空结果、费用与任务判定。

**必须配套，尚未应用**：现场 `edge.conf` 只有 article/source 两段 `articles.receipt` 和独立媒体批次。保留原有入口，在相邻处增加下列只读转发，不能只覆盖 JS。JS 验证完整 UUID 和方法，Cloud 继续核实签名与站点。先用 `nginx -t` 与隔离环境核实路径、验证旧 worker 退出、签名缺失/跨站拒绝和无匹配时不产生运行，再允许新请求。

```nginx
location ^~ /v1/runs/by-idempotency/wp_ai_connector_ {
    js_content articles.receipt;
}
```

- 本地：`node tests/contract/wp119-edge.mjs` 273 项，已接入原 `check_changed.py` L2 专项选择；路由测试 35 项，连接器及固定槽 23 项、媒体清单 20 项、回执 2 项。签名回执测试核对原运行、模型记录与计量不变，未命中与未授权分开；不是实际断网测试。Ruff、diff 通过。
- 119 隔离 njs：24 个允许/拒绝结果符合预期，使用已装 Addon 生成的合成文本请求，临时目录，无真实许可。未更新 Nginx、未运行补漏/撤回、未写稿，模型调用 0。未核实真实页面、网关配套路由、真实在途恢复、日常授权、CI 或生产。现有选择器、审阅、Workspace 脚本仍有消费者，不清理。客户正式连接使用原 Cloud 接口，不应安装本开发网关；本次不能证明客户无需人工干预即可完成任务。

### 切换前漂移复核

P3 已先行：119 API `de6fbcc6`、挂载 `bb8f5e55` 与恢复点 `4b0bc983` 的 JS 差异仅为带有效证明的 Workspace 请求可传 `final_answer: true`，保留此约束和 P3 的十项正反例。部署原件、回退目标均以此组合重新核验；不替换 API、插件或配对，不把本 PR 视为 P3 后端合并。Node 283 项通过。

### P5 变更前归档 2026-12-24

#1640 `6d908ef5` 在 119 配套切换，JS `bc27211c`，conf `fa3cfbee`。`/run/wp119-text/` 一次许可仅 P4 私有试验消费，标题、短摘要各一条，原键均已成功核销（共 0.00532112 元），无在途。原生 AI 1.6.0 编辑器传入未保存内容与数字 context，不能从站点签名推断编辑身份或正文公开；Cloud 已有站点、运行权限、重试、预算与幂等，不能代替 WP 本地权限。拟只在 119 标题和摘要执行边界复用 Toolkit 匿名正文、Toolbox 指定账号及已有配对和限速。正文只取公开版，拒绝额外上下文、私人稿件或读取失败。限本请求选择现有 Cloud 模型，禁止直连回退。不改 Cloud 业务代码、价格、生产或其他入口。

替换单次文本许可为区分用途的配对证明；沿用签名、回执、站点、存储、任务和请求上限校验；旧文件不再授权。保留有其他调用者的 Workspace、审阅与选择器。验证错误用途、未配对、篡改、未授权、公开性、只读回执、实际编辑器与调用量后才退役操作脚本。回退先关文本、等待终态，以匹配摘要恢复 WP 文件与 JS，保持回执和原配对。仅有新消费者或保护缺口再重开，不能将旧预算恢复为新授权。
