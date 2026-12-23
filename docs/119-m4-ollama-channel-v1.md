# 119 开发候选与 M4 Ollama：通道方案及验收单

> **已退役，禁止按本文恢复。** 当前入口见 [119 小模型与退役回执](119-model-retirement.md)。下文全部为历史记录。

## 历史：119 直连 M4，文本、向量、二分类重排与视觉

仅限 119 开发环境 API / 执行 Worker 的内部模型网络，入口 `http://host.docker.internal:11434`，不在 M5、浏览器或公网直接调用。JSON POST，不传授权头、工具、远端图片 URL 或流式参数。单并发、模型名与摘要双校验，失败不自动重试或切付费模型。接口由 [M4 固定命令](../scripts/dev119_model_gate.py) 和 [119 代理](../deploy/nginx.119-model.conf) 共同限制。

| 路径 | model | 其他字段及实际验证 |
| --- | --- | --- |
| `/v1/responses` | `qwen3-vl:2b-instruct` | 保留原 `input`、`max_output_tokens` 契约；`GET /healthz` 仅检查此模型摘要 |
| `/v1/embeddings` | `qwen3-embedding:0.6b` | `input` 单段文本 ≤2048 字符，合成中文返回 1024 维 `data[0].embedding` |
| `/v1/rerank` | `npcink-qwen3-reranker:0.6b-int8` | `query` ≤512 字符、`documents` 1–4 段各 ≤1024 字符。返回 `results[].index/relevant`，相关优先，组内保持原次序；不是连续分数。合成两文档正确区分相关/不相关 |
| `/v1/vision` | `qwen3-vl:2b-instruct` | `input` ≤512 字符，`image_png` 为单张 PNG 的纯 Base64，≤510000 字符，宽高各 ≤1024，返回 `text`。合成红图正确识别，单次约 40 秒，接近超时 |

视觉请求总计 ≤512 KiB，其余 POST ≤8 KiB；上游单次超时 45 秒，整个固定命令限时 55 秒。实际验证从 119 API 容器发起，无效视觉请求与模型列表均为 403。不是站点检索验收：未改默认 Provider、价格或账户配置，未重建历史向量。不同模型的向量不得与现有索引混用；二分类不能替代要求连续分数的商业重排接口。具体备份和手工复测见 M5 `.runtime/119/README.md`。

## 历史：初版私有文本通道

`dxy` Rootless `npcink-cloud-119-dev` 已运行 9 个服务，其中 `model` 只接 internal 模型网，别名 `host.docker.internal`，无发布端口。[Nginx](../deploy/nginx.119-model.conf) 只读、丢弃全部能力，容器 UID 0 映射为 dxy；用户级 `npcink-model.socket` 以 0600 按连接拉起 SSH，固定 M4 主机密钥，禁转发。M4 专用公钥限来源、restrict、[固定命令](../scripts/dev119_model_gate.py)，只连本机回环。无 M5 转发。不要把此配置用于系统 Docker。

- 代理只允许 `GET /healthz`（检查本地精确模型摘要，不加载）和受限 `POST /v1/responses`，仅 `qwen3-vl:2b-instruct`、纯文本、最多 2048 字符 / 8 KiB 请求、输出上限 256、并发 1，无自动重试。没有开放模型管理、向量、图片或工具。未修改现有 Provider 路由。
- 正式代理上临时非 root 客户端按上述别名收到健康 200、目录 403、空 JSON 403、再次健康 200。此次未推理；新通道推理、实际业务配置、重启恢复均未验收。下文 M5 中转不是该通道的推理证明。
- 维护：119 私有 `~/npcink/dev119/model.yml` 与 `model-v1.conf`，仅经专用身份及 `docker --context rootless` 操作。紧急封闭先停 model，停用用户 socket 并检查在途实例；彻底撤权另核指纹后仅移除本次 M4 授权行。禁止整文件覆盖或删卷。地址或指纹变更先停查。具体私有交接见 M5 主目录 `.runtime/119/README.md`。

## 历史 `88dbfc0d`：Responses 经 M5 一次实调成功，临时通道已关闭

**一次授权已用完，禁止重放。** 119 Rootless 候选镜像 `77d4f080074b` 的执行服务和真实适配器使用合成站点、冻结测试报价、临时 SQLite。先用假响应验证，再按 [Responses 契约](../tests/contract/test_119_ollama.py)校验唯一出站请求。M5 通过两条校验主机密钥的 SSH 标准流会话接收固定请求信号，在 M4 重建同一请求并将实际响应交回适配器。没有转发任意 HTTP、添加公钥或开端口。

- M4 回环 Ollama 0.40.17，`qwen3-vl:2b-instruct` 完整摘要匹配，调用前无模型驻留。一次 `POST /v1/responses`，合成短标题，输出上限 32 token。HTTP 200、`completed`，M4 本机 4,779 ms；119 `succeeded`、文本非空、调用记录 1 条、重试 0、无回退。两端输入 22、输出 4 token。单样本不是性能基准或质量验收。
- 119 临时容器非 root、只读、无网络或端口、1 CPU / 1 GiB、临时内存盘。退出后原 21 容器 ID、9 卷名、6 网络 ID 集合一致，0 运行。两条会话均结束，M4 仍仅回环监听，`18010` 健康 200。M5 私有回执 `.runtime/119/responses.uGUBBW/receipt`。
- **不等于常驻连接**：未测常驻 API / Worker、真实报价、WordPress 或向量检索。`host.docker.internal` 不能直接代表另一台机器上的 M4。切换前确认开发任务是否依赖此路径；如依赖，须另行确认受限常驻方案。下列旧 Chat 记录只作历史参考。

**2026-12-16 09:36 上海 · [119 → M4 单模型短时实调](#live-text-119)通过，临时授权已撤销。** 119 原项目仍停机，未迁移，日常仍用 M5 `18010` → M4 `8010`。后续执行须另获授权。

先读 [迁移总表与项目级检查命令](119-development-migration-v1.md)、[共享机限制](119-rootless-development-pilot-v1.md) 和 [M4 操作规范](m4-preview-ai-development-standard-v1.md)。P3.0 现场依据为 `codex/119-preview-p1` 的 `3f42c8a2`，P3.1 离线变更以 `932512f6` 为起点，均不是镜像版本。M5 `.runtime/119/README.md` 指向本地交接；119 仅匿名阶段的脱敏回执为 `~/npcink/p31/P31-HANDOFF.md`，`~/npcink/P21-HANDOFF.md` 只到 P2.1。

## 一、P3.0 历史现场证据与缺口（P3.1 离线阶段未重新登录）

| 位置 | 只读复核 | 对实施的影响 |
| --- | --- | --- |
| M5 | `lsof` 看到 SSH 监听 `127.0.0.1:18010`，未见 `18011` 监听。 | `18011` 仅为拟用端口，未占用不等于预订成功。本次未验证现用页面或隧道终点版本。 |
| M4 | 按 [LAN 优先规范](decisions/060-lan-first-m4-operation-routing.md) 固定 LAN，核对已知主机密钥。22:52 见 16 GiB、Docker 回环 `8010`、Ollama 回环 `11434`，监听 PID 与受管 LaunchAgent 的运行 PID 一致。 | 保留原生 Ollama，不换监听地址，不接管进程。监听不证明模型已加载、重启后可用或有余量。 |
| 119 | 22:53 通过既有受限身份，按总表两条 `exited` 检查命令分别通过。两项目各 8 个容器已停、3 个卷、internal 网络、零发布，P2.1 三个 Worker 退出 0；旧 P2 仍为 137。`8011` 当时无 TCP 监听。 | 不启动这两套旧现场。个人 `npcink.slice` 上限合计 8 CPU / 16 GiB；单套既有配置上限之和 7.25 CPU / 12.75 GiB。新代理也要计入预算，不并跑多套。 |
| M4 Cloud | 在目标开发项目 PG 的只读事务内，仅投影模型与路由元数据。两条本机连接均启用，记录为 `ready`、`secretless`。`wp-ai.short-text` 绑定 1 个目录实例，首位**不属于这两条本机连接**，策略不允许回退。`editorial` 与 `classification` 自身绑定为空，策略允许回退。 | 这是保存值，不是最近请求、计费或最终运行证明。后两者可[共用短文本候选源](../app/domain/wordpress_ai_connector/routing_profiles.py)，不能照搬整库或凭连接名判断实际去向。 |

**下表是旧目录快照，文本标签已由[本轮核对](#model-119)更新。** 仅比对 M4 默认目录下的非空 manifest 文件名（共 11 份）、已选模型和开发初始化脚本 (`384d3ac6:scripts/configure_m4_ollama_preview.py`)。未请求 Ollama API、未读取权重、未生成内容或向量。不排除其他目录或旧目录记录；不推断模型已删除、已驻留或可执行。

| 用途 | 交叉核对结果 | 放行要求 |
| --- | --- | --- |
| 文本、JSON、图片理解 | 脚本用 `ollama-m4` + `qwen3-vl:2b` + `ollama_chat`，默认目录未见同名清单。现场 `ollama-m4-text` 的 `qwen3-vl:2b-instruct` 和 `qwen3.5:4b-q4_K_M` 则都有同名清单，目录变体为 `chat_completions`。 | 首轮只评估 `qwen3-vl:2b-instruct`，不宣称等同 `:2b`。P3.2 获准后核实服务端标签、摘要和本地来源，重新做三类能力验证；不自动换第二个模型。 |
| 知识向量 | 现场 `ollama-m4-embedding` 与[向量契约](../app/domain/site_knowledge/vector_profile_contract.py)指定 `npcink-qwen3-vl-embedding:8b-q4_k_m-mmproj-q8`、4096 维，契约为 COSINE；默认目录未见精确清单。其他 embedding 文件不能证明同一向量空间。 | **单独阻塞向量联调，不阻塞 P3.1 或纯文本验证。** 先核对实际服务目录、摘要、维度和索引身份；缺失则停，不拉取或新建别名。更换模型须另批新空间、重建及检索对照。未解决前不能宣称完整迁移。 |

## 二、最小通道与实机结果

<a id="login-119"></a>

### M5 → 119：PC 浏览器登录实机回执（2026-12-16 02:10–02:19 上海）

**仅此轮短时验证，已收回。** 复用 `npcink-cloud-119-candidate-p31` 的 PostgreSQL、Redis、API、frontend、proxy。按 P3.1b 的版本核对 10 个文件（`d75aac14`）、5 个镜像及挂载，应用源码 `b4325a902e42`。核验已知主机、dxy Rootless、独占锁、配额和停机状态；停机备份并临时替换候选入口文件，只启动原容器。未在 119 安装软件、重建、迁移数据库、启动 Worker 或发布端口。未操作 M4、`18010`、WordPress、共享引擎或生产。

| 检查 | 实测结果 |
| --- | --- |
| 入口 | M5 用户目录 `~/.local/bin/socat` 1.8.1.3（校验源码后单独编译，仅用 TCP/EXEC，未升级证书）仅监听 `127.0.0.1:18011`。每条 TCP 连接通过一个 [OpenSSH 复用会话](https://man.openbsd.org/ssh_config.5#ControlMaster) 调用[固定命令](../scripts/bridge_119_access.py)，共用独立短期身份，限来源、到期时间、`restrict` 和私有 socket。不使用管理连接转发；[旧样例](../deploy/ssh.119-access.conf.example)禁用复用，不能直接代用。 |
| 启动 | 最终一轮 5 个原容器依次约 7 / 7 / 13 / 94 / 11 秒健康。目标 Nginx `-t` 通过；个人 slice 8 CPU / 16 GiB，检查时约 2946 MiB，OOM 事件 0。`/api/health` 版本匹配。不是压测或长期稳定性证据。 |
| 访问限制 | 独立 Chromium 1440×900、隔离上下文、仅同源，不能靠端口隔离 Cookie。入口校验临时请求标记、Host、Origin、方法、路径和站内跳转，只转发必要头。无标记、错误 Host/Origin、跨源登录 POST 和外部调试头均 403；两端开发直登、内部及模型测试路径 404。匿名两端均 307 到本端登录页，两个会话和管理概览均 401。 |
| 页面 | 首页主体可见。跨页面共观察到 151 次 JS、12 次 CSS 成功响应（非去重），静态错误及页面脚本异常均 0。客户端另拦截 41 次 `_rsc` 预取和 2 次其他读取；不代表所有导航、附属页面或人工界面验收通过。 |
| Admin | 用候选开发密钥在浏览器表单登录 200；概览结论可见，首次和刷新后会话与概览均 200。点击退出 303 返回登录页，会话、概览均 401。 |
| Portal | 先核实库版本 `20261214_0094`、零账号、无启用邮件配置，API 处于开发模式且无发送器。仅给合成身份的两次发码使用开发标记。无站点注册后先退出，再用全新上下文从登录表单发码、校验均 200；首次与刷新后会话、权益均 200。点击退出 200，回到登录页，会话 401。非真实邮件投递验证。 |
| 收回与残留 | 关闭 M5 监听及专用主连接，子会话不能自行重连。只撤本次公钥，原授权文件逐字节一致，原临时密钥复登被拒（255），销毁临时身份。逆序停止，frontend 退出 143，其余 0，无 OOM。原代理文件按字节恢复，10 份文件复核通过，无 socket，原容器 ID 不变，保留 3 卷。个人引擎 21 个容器、0 运行、9 个卷。库留 1 个合成账号、1 个身份及相关测试记录；站点、运行、模型连接、调用及 Redis 运行队列均为 0。 |

**两次准备中止均已回退，未提交登录或注册。** 首次目标 Nginx 的 `map_hash_bucket_size` 容不下长匹配键，改用锚定路径正则并按 64 字节桶在 M5 复测，未调全局参数。第二次 macOS `lsof -Fpn` 另有 `f` 文件描述符行；解析时排除该行，仍严格验证唯一 PID 与回环地址。随后才执行上表浏览器流程。两次实际添加的临时授权均已分别撤销并核验复登拒绝。

### 登录复核注意事项（不是常驻入口）

保持管理密钥的 [restrict](https://man.openbsd.org/sshd.8#restrict)。不能靠 `permitopen` 把 Unix 转发限定到单个 socket，不能让预览身份访问 Docker socket。控制文件仅放私有目录，子会话仅走已建立的专用连接，不自动重新认证或重放。固定命令空闲 20 秒、总计 90 秒；本次通过不证明适用于长请求。一次性登录配置及测试工具不作为可复用的部署入口。

**登录准备证据（2026-12-16 上海，非 119 登录回执）**：M5 对照应用镜像源码 `b4325a90`，`app/` 和 `frontend/src/` 无差异。[Admin 测试](../tests/api/test_web_routes.py)及 [Portal 测试](../tests/api/test_portal_routes.py)选取 7 项通过。另用禁网络的进程内 TestClient、临时 SQLite 和合成凭据模拟 `18011` 来源，未实际监听：Admin 登录及会话 200，退出 303 后会话 401；Portal 无站点注册、退出、重新登录及会话 200，退出后 401。未覆盖浏览器、双层代理、真实 PostgreSQL 或邮件投递。

- 旧[匿名入口](../deploy/nginx.119-access.conf)拒绝 POST、Cookie 并过滤 Set-Cookie，不可直接登录。独立临时配置须保留 Host/Origin、CSRF 和站内跳转限制，拒绝开发直登、任意转发头与外部调试头，仅放行登录所需流程和页面读取。先检查匿名拒绝，再核验登录与退出后的会话，禁止记录请求体、Cookie、验证码或带凭据的截图。
- [后端](../app/api/routes/portal.py)在无邮件发送器且没有开发测试标记时，普通验证码请求实测 503 `portal.email_not_configured`；开发模式下合成流程实测 200。**有发送器时即使测试模式也可能发信**，实机先验证无发送器，无法确认则停。仅给本次隔离测试客户端对合成身份的注册和登录发码请求使用已有开发机制，不能全局注入或放开调试头。验证 [Portal 前端代理](../frontend/src/app/api/portal/_shared.ts) 与[登录页](../frontend/src/app/portal/login/page.tsx)确实完成验证码校验，不能以注册自动登录代替二次登录。

<a id="model-119"></a>

### 119 → M4：单模型只读核对（2026-12-16 02:38–02:42 上海）

**有本地模型，不等于已经推理或 119 可以调用。** M5 通过严格已知主机校验分别只读访问两台机器。M4 按 ADR-060 固定 LAN；119 仅 `dxy` 个人引擎。未从 119 连接 M4、建立隧道、重启服务、拉取模型、调用推理、读取业务库或变更配置。

| 核对项 | 现场证据与结论 |
| --- | --- |
| M4 服务 | 受管 LaunchAgent PID 与唯一 `127.0.0.1:11434` 监听一致。回环 GET `/api/version` 为 `0.40.17`，[`/api/tags`](https://docs.ollama.com/api/tags) 精确命中 `qwen3-vl:2b-instruct` 1 条，GGUF、1.7B、Q4_K_M。[`/api/ps`](https://docs.ollama.com/api/ps) 检查前后均未驻留该模型；未测冷启动、性能、质量。 |
| 身份与来源 | API 摘要 `afc393e3572c07db0bc84aa460d928a16c75f3fbb9ca9e0dccc4fbd2dafb573e`，复核前后不变。`~/.ollama/models/manifests-v2/ollama.com/library/qwen3-vl/2b-instruct` 指向对应本地清单，SHA-256 一致。M4 就地流式核验配置及 4 层的字节数与 SHA-256，5/5 匹配，共 1,930,568,531 字节，未传出权重。标签及配置未见非空远程模型或远程主机字段。 |
| 旧记录为何不同 | [该版本先查 V2](https://github.com/ollama/ollama/blob/v0.40.17/manifest/paths.go)。旧 `manifests` 的同名文件保留相同配置和四层，另引用 1,120 字节的有效清单，不能拿旧文件摘要直接比 API。服务端另有 `qwen3-vl:2b`，摘要不同，不做别名替换。不据此更新向量、图片或其他模型结论。 |
| 119 候选 | 10 份 P3.1 文件与 `d75aac14` 相符，个人引擎 21 容器 / 0 运行 / 9 卷。P3.1 五服务无执行 Worker，P2.1 八服务含 Worker，均已停、零发布、各自只有一个 internal 网络。两套 API 与 P2.1 执行 Worker 只挂载制品卷、无额外主机映射。旧项目不混用。宿主机路由表到 M4 走直连 LAN，只是路由查询，不证明端口或容器可达。 |
| 限制 | [服务状态](https://github.com/ollama/ollama/blob/v0.40.17/server/routes.go) GET `/api/status` 返回 `cloud.disabled=false`，不是已登录或已外发的证据。[本机 API](https://docs.ollama.com/api/authentication)无须认证，单纯转发整个端口无法限制模型、请求路径或云调用。现有[匿名代理](../deploy/nginx.119-access.conf)只做浏览器入口；开发初始化脚本 (`384d3ac6:scripts/configure_m4_ollama_preview.py`)用 M4 本机地址、不同标签并会写入，不要在 119 执行。 |

<a id="offline-text-119"></a>

### M5 单模型离线回执（2026-12-16 09:09 上海）

**现有文本适配器可复用；入口拒绝规则仅为模拟。** [离线测试](../tests/contract/test_119_ollama.py)使用合成连接、[目录白名单](../app/domain/provider_connections/model_allowlist.py)、[实际连接注册](../app/adapters/providers/registry.py)、[候选执行器](../app/domain/runtime/provider_execution.py)和[适配器](../app/adapters/providers/openai.py)。临时 SQLite 按 `run_id` 查证；HTTP 由 `MockTransport` 接管，执行用例禁止 DNS 和套接字连接。未运行部署脚本、实际路由选择、SSH、队列或模型。

- **正确请求**：单连接的目录只准 `ollama-m4-p3/qwen3-vl:2b-instruct`。适配器去前缀后发 `POST /v1/chat/completions`，裸标签 `qwen3-vl:2b-instruct`、一条合成文本、`think=false`、`max_tokens=32`。假响应标题和用量分别在结果与调用记录中核对，不是实际推理质量或费用。
- **越界请求**：故意绕过目录筛选注入错误候选。`:2b`、`/api/chat`、`/v1/responses`、图片消息均到达模拟边界并被拒绝（403）。这证明 Cloud 能处理拒绝，不证明适配器自带访问控制。假上游仅匹配这份合成请求，不是通用校验器。
- **不重发、不切换**：合成运行策略显式设 `allow_fallback=false`、`max_retries=0`、`execution_contract.single_provider_attempt=true`。断链、读取超时、503 和可能触发参数兼容重发的 400 均失败；9 个执行用例各 1 次模拟 HTTP 尝试、1 条调用记录，备用 Provider 零调用，无样例成功。只设零重试不等于关闭适配器兼容重发；[契约生成](../app/domain/runtime/contract_validation.py)并非对所有入口自动设置单次标志，实机前须核对最终策略及首选实例。

复核：工作树根使用项目 Python，以下 **10 项新测试 + 3 项既有对照** 通过。对照覆盖允许重发、允许切换及单次策略保护，不对外调用。

```sh
"$NPCINK_CLOUD_PYTHON_BIN" -m pytest -q tests/contract/test_119_ollama.py \
  tests/domain/test_openai_provider.py::test_openai_adapter_retries_when_compatible_provider_requires_temperature_one \
  tests/domain/test_runtime_provider_execution.py::test_candidate_engine_retries_then_falls_back_and_succeeds \
  tests/domain/test_runtime_contract_validation.py::test_commercial_policy_does_not_reopen_a_single_provider_attempt
```

<a id="live-text-119"></a>

### 119 → M4 单模型实调与撤权（2026-12-16 09:35–09:36 上海）

**两次授权全部用完，不能重放。** `dxy` Rootless 容器 → 标准输入输出 → 119 专用 SSH 进程 → M4 固定命令 → 回环 Ollama。M5 只编排和收脱敏回执。未建网关、未转发端口，未启动原 Compose。下表是同一模型的两次短文本样本，不是性能基准；耗时分别为 Cloud 调用记录和 M4 本机 HTTP 往返，均不包含整套容器启动。

| 路径与 `run_id` 前缀 | Cloud 结果 | Cloud / M4 耗时 | M4 推理次数、输入 / 输出 token |
| --- | --- | --- | --- |
| API 内联 `run_9bb03b7c`，调用前未驻留 | `succeeded` | 5,647 / 4,807 ms | 1 次，14 / 5 |
| Worker `run_a841089e`，模型已驻留 | `queued` → `succeeded` | 970 / 112 ms | 1 次，14 / 5 |
| 撤权后 API `run_c6b84cc4` | `failed`，`provider.network_error` | 未到 M4 模型 | 0 次，0 / 0 |

- **119**：API 与执行 Worker 复用同一后端镜像 `sha256:d2bc72184068bc21adbcd798b5b48f82921cca3e5ce4b1bd08c4c4da936fb533`（源码 `b4325a902e42d5923309865fa4bb685ba5276440`）。先在 M5 和 119 各用假响应验证上述三种结果，再实调。每次单独运行一个非 root、只读、无网络、无端口、无宿主挂载的临时容器，SQLite 仅在 tmpfs；实际落在 `npcink.slice`，单容器限 1 CPU / 1 GiB，三次采样峰值各约 122 MiB。
- **Cloud**：进程内 ASGI 客户端用临时合成站点签名请求 [POST `/v1/runtime/execute`](../app/api/routes/runtime.py)。异步样本先验证入队且零调用，再由[执行 Worker](../app/workers/runtime_queue.py) 的运行服务消费一条内存队列任务。测试注入单一 Provider、合成目录和标准流传输，使用实际路由、适配器与执行记录，不使用样例执行或外部凭据。`text.balanced` 只绑一个实例；`hosted_ai_content_support.v1` 显式零重试，发送前核对最终 `allow_fallback=false`、`max_retries=0` 和 `single_provider_attempt=true`。逐次按完整 `run_id` 确认仅一条调用记录、零重试、无回退。三次 API 均为 HTTP 200，必须检查运行状态，不能只看 HTTP。
- **M4**：两端固定已知主机密钥。临时身份限来源、有效期、固定命令，禁止转发。仅接受两份固定的单条合成文本，按角色在发送前各占用一次额度；只向 `127.0.0.1:11434` 重建 `POST /v1/chat/completions`，精确标签 `qwen3-vl:2b-instruct`、`think=false`、`max_tokens=32`。另以错误路径、错误标签各验证一次拒绝，均未提交推理。两次成功均为非空文本且 `finish_reason=stop`，角色、运行 ID 前缀、用量和[本地摘要](#model-119)相符，无其他 Provider 调用。未关闭全局云能力，本结论只适用于这条受限路径。
- **回退复核**：M4 原授权文件逐字节恢复，临时命令与计数文件已移除；119 用原临时身份再次连接得到认证拒绝（255），随后删除密钥目录。119 原容器 ID、卷名和网络 ID 前后相同，21 容器 / 0 运行 / 9 卷，无临时入口。M5 原 `18010` SSH 监听未变；M4 受管 PID 与回环监听未变，复核时模型仍驻留（服务报告约 2,063 MiB），由 Ollama 自行回收，未强制卸载。

**证据边界**：没有验证常驻的 API / Worker 进程、Redis、PostgreSQL、现有业务路由、真实 WordPress、图片或向量。此次临时传输不是可复用部署入口，不能靠改一个 URL 复现。后续按[极简迁移总表](119-development-migration-v1.md)推进，不自动执行第四节或继续推理。

## 三、P3.1 匿名入口与验证记录（历史，非日常开发流程）

只覆盖匿名检查，不提供登录、保存、模型调用或浏览器长驻入口。**以下是 P3.1a 离线阶段记录，不是后续实机状态。** 不在现用 M4 预览中加载本配置。

| 文件 | 约束与复核点 |
| --- | --- |
| [候选入口覆盖](../docker-compose.119-access.yml) | 依次叠加 [dev](../docker-compose.dev.yml) → [P2.1 候选](../docker-compose.119-candidate.yml) → 本覆盖，不得省略或颠倒。`npcink-cloud-119-candidate-p31` 独立项目、网络和卷；不能用旧目录、已有 `.env`、项目名覆盖或 P2 数据。仍用 `119-candidate` release 以保留安装状态保护，不能单靠 release 识别 P3.1。 |
| [离线检查器](../scripts/check_119_access.py) | 先完整执行 [P2.1 校验](../scripts/check_119_candidate.py)，再用同一组合成输入对比两份渲染结果。只许项目资源改名、proxy 增挂只读入口配置与专用可写 socket 目录。拒绝额外端口、未知挂载、资源漂移、共享卷或错误来源。合成输入只用于比较，实机必须新生成。 |
| [Nginx 入口](../deploy/nginx.119-access.conf) | 仅 Unix socket → 同容器回环 `8080` → [现有预览代理](../deploy/nginx.m4-preview.conf)。只准 `GET/HEAD`、指定 Host、无 Origin 或同源，路径限首页、登录入口和匿名跳转、静态文件、健康/安装状态及匿名 Admin 拒绝检查。拒绝 Cookie、Authorization、请求体、开发直登及通用 API；不传入客户端任意请求头，不下发 Cookie，不跟随跳转。只保留合规登录 Location；缺失 Location 的 3xx 必须判失败。 |
| [M5 SSH 配置样例](../deploy/ssh.119-access.conf.example) · [119 固定命令](../scripts/bridge_119_access.py) | 样例仅含无效目标，用 `ssh -G` 静态解析，不是可用连接。新身份独立于管理密钥，禁止转发、复用连接、密码、代理和 PTY。固定命令仅接受 `npcink-119-p31-preview`，校验 dxy、目录链属主与权限、socket 类型及属主，只连 `~/npcink/p31/src/.runtime/119-p31/entry/preview.sock`。连接超时 3 秒、空闲 20 秒、命令总时限 90 秒；不中途切目标或自动重放。Host 不是身份验证。 |

在本任务工作树根运行，使用已安装的 Compose CLI、OpenSSH、项目 Python 环境及可信本地 Nginx 可执行文件。脚本只用 `compose config`、临时 Docker 配置和不存在的引擎 socket，不加载真实环境。不要复制 `.env`、私钥或完整渲染输出。

```sh
python3 scripts/check_119_access.py
# P31_TEST_NGINX 指向本地可执行文件；在 PATH 中时无需设置。
python -m pytest -q -rs tests/contract/test_119_access.py tests/contract/test_119_candidate.py tests/contract/test_119_rehearsal.py
```

**2026-12-15 上海离线回执**：[契约与模拟测试](../tests/contract/test_119_access.py) 加两套既有测试共 37 项通过、0 跳过。Compose CLI v5.8.1 渲染 8 服务、3 独立卷、internal 网络、零发布；全 profile 上限合计 7.25 CPU / 12.75 GiB，非实测占用。P1 的 6 份基础镜像映射与 M5 已有回执匹配。`ssh -G` 仅检查客户端样例；使用模拟账户验证固定命令拒绝错误身份、附加参数、PTY、宽权限目录及符号链接。

M5 本地 Nginx 1.26.1 用临时 Unix socket 替换监听及上游，禁用容器日志路径；以独立进程加载两层代理配置和合成后端。验证标准输入输出转接（包括半关闭、分块读写）、正常匿名请求、匿名 401、合法登录跳转、跨目标跳转移除、越界请求拒绝、上游中断 502、恢复后新请求 200。进程与临时目录随测试退出。**不是**目标 Nginx 镜像、真实 SSH 认证、Rootless 权限、Cloud 响应、PC 浏览器、CSRF 或登录验收。缺少 CLI 或 Nginx 时可能跳过，用 `-rs` 确认；跳过不能记通过。

### P3.1b 实机回执（2026-12-16 00:15–00:23 上海）

**本次授权仅含一次临时受限 SSH 匿名检查及撤销，已结束。** 当前没有可访问的 `18011` 地址。未使用 M4、现用隧道、WordPress、业务账号、业务数据、外部 Provider、Cloudflare 或生产。未核验同事项目或全机服务。

| 环节 | 事实与证据 |
| --- | --- |
| 来源 | 从干净的 `d75aac14228624b110519aa144e6a0e2b40a181d` 提取 10 个运行及复核文件，逐文件 SHA-256 对照 `~/npcink/p31/sources.json`；`src` 不是完整源码。应用镜像**仍是** `b4325a902e42d5923309865fa4bb685ba5276440`，以[总表 P2.1 完整镜像 ID](119-development-migration-v1.md)为准，核对标签、架构及 ID。没有构建或拉取。 |
| 准备 | 已知指纹、dxy 身份和个人引擎、两个旧项目 `exited`、同名资源、独占锁、配额复核通过。初查负载 0.10，内存可用约 120 GiB，盘余约 1758 GiB。第一遍镜像字符串核对停在启动前：Compose 是 `仓库:标签@摘要`，Docker `RepoDigests` 是 `仓库@摘要`。确认三项基础镜像仓库和完整平台摘要一致、ID 与对应 P2.1 容器一致后才继续，未放宽摘要检查。 |
| 隔离与新写入 | `npcink-cloud-119-candidate-p31`，新建私有输入、3 个独立卷和 internal 网络。创建后、运行中、停止后均查了 5 个服务的实际镜像、挂载、限额、网络、零发布和禁用自动重启。确认 PG 零表、Redis 空后只对新库用一次性 API 容器执行 Alembic 至 `20261214_0094`，未启 Worker、未导入旧库。 |
| 启动 | PostgreSQL / Redis / API / frontend / proxy 依次约 7 / 7 / 13 / 109 / 11 秒达到 healthy。5 个服务在 `npcink.slice`，父组 8 CPU / 16 GiB，峰值约 3832 MiB，OOM 计数 0；不是压力测试。目标 Nginx 配置检查通过，socket 属于 dxy，父目录 0700。 |
| 专用身份 | 只在服务健康后添加 1 条限来源、有期限、`restrict`、固定命令的临时授权。操作期间锁定并在内存比对原文件和新增行；M5 独立密钥、严格已知主机校验，无转发、无 PTY、无连接复用。错误命令退出 1 且无输出。每个 HTTP 请求使用新 SSH 会话，不监听 TCP。 |
| 匿名结果 | 14 次 HTTP 请求均有 `X-Npcink-Preview: 119-p31`，未下发 Cookie 或 Refresh。`/health/live`、`/api/health`（首尾两次）、`/api/setup/state` 均 200，开发安装状态 complete，前后端版本匹配，范围 `website_and_portal_api_entry`。首页 200 且有主体标记；两个登录页 200 HTML；`/admin`、`/portal` 均 307 至对应站内登录页，未跟随；匿名 `/api/admin/overview` 401。错误 Host、跨入口 Origin 分别 403；`/health/ready`、`/setup` 均 404。未发送写请求。 |
| 撤销与停止 | 仅撤销本次公钥，原授权文件逐字节一致；原临时密钥再次连接被拒绝（255），M5 已删除临时密钥和配置。停机前站点、运行、Provider 连接、调用记录及 Redis 运行队列均 0。按 proxy → frontend → API → Redis → PostgreSQL 停止。前端退出 143，其余为 0，无 OOM，socket 消失。原 P2/P2.1 再次分别通过 `exited` 检查。个人引擎共 21 个容器、0 运行、9 个卷，未清理。 |

可交给下一位 AI：先看 M5 `.runtime/119/README.md` 和[总表](119-development-migration-v1.md)。获准只读后，按总表核对身份与旧项目；P3.1 应另查 `com.docker.compose.project=npcink-cloud-119-candidate-p31` 标签下仅上述 5 个已停服务、3 个卷、1 个内部网络、无端口发布、无 socket 和临时授权。不得打印授权行、环境或连接串。核对 `sources.json` 时须以本地 `git show d75aac14:<相对路径>` 的字节为基准，不能只信远端自报。**目录、卷及初始化均已存在，禁止重复创建、初始化或自动启动；`--p21` 不能检查本项目。** 只证明匿名 HTTP 经真实 SSH 可用和撤销有效，不证明浏览器并发、静态资源完整性、登录、CSRF、模型或迁移成功。

#### P3.1b 原执行边界（历史，不能直接重跑）

1. **先核对，不符即停。** M5 核对任务 SHA、镜像源码 `b4325a902e42` 和[完整镜像 ID](119-development-migration-v1.md)、已知主机指纹、dxy 限额、独占锁、负载和磁盘。两个旧项目仍应通过各自的 `exited` 检查。P3.1 同名目录、授权、容器、卷或网络已有占用时停下；不得自动清理、重建、拉取或迁移。旧项目检查器不验证 P3.1。
2. **批准的最小新增范围。** M5 新建仅本轮使用的专用密钥和私有 SSH 配置；119 仅 `dxy` 新目录 `~/npcink/p31/` 及一条带 `restrict` 和固定命令的临时公钥授权。先核对授权文件状态和回退点，新增行按指纹单独记录，保留原有条目。固定命令用已核验的系统 Python 隔离模式和绝对脚本路径，脚本放在容器写入范围外。不要放开旧密钥、写全局 sshd、接入管理账户或把私钥传至 119。
3. **隔离候选。** 在新目录的 `src` 下放核准的三层 Compose 与两份 Nginx 配置，核对哈希；私有输入在项目外独立生成。预建专属 `src/.runtime/119-p31/entry`，dxy 所有、0700、初始为空，父目录无符号链接及组/其他写权；仅此目录给 proxy 写入。复查最终项目名、镜像、挂载、资源、无发布端口和内部网络。新空库只做一次开发初始化，首轮仅启动存储、API、前端和 proxy，**不启用三个 Worker profile**。实际核对 socket 属主、Nginx 配置和容器状态；不通过不改为 0777 或宿主 TCP 发布。
4. **仅标准输入输出。** 每次会话发送一条合成 HTTP 请求，Host 为 `127.0.0.1:18011`、`Connection: close`；该 Host 只是拟用来源，**不在 M5 监听**。不提交表单、不携带凭据、不自动跟随跳转。核对入口标识 `X-Npcink-Preview: 119-p31`、项目标签、前后端 SHA、`/health/live`、`/api/health`、首页、登录页、匿名保护、错误 Host/Origin 和非许可路径。无效命令须拒绝；关闭专用会话，另建会话后应仍命中同一候选。身份不符、跳转越界、隔离异常或影响同事立即中止。
5. **同次撤销。** 关闭会话、按指纹仅撤销新授权，确认专用身份不可再访问；停止本次 Web → 存储，检查退出状态、无发布、旧项目不变。保留候选卷与脱敏回执，密钥留存或销毁按批准范围记录；撤销失败立即报告，不覆盖共享文件、不全局清理。禁止切换 `18010`，不操作 M4、WordPress、Cloudflare 或生产。

### P3.1c M5 离线回执（2026-12-16 上海）

**仅验证匿名访问的传输与页面加载。** 本轮未连接 119/M4，未生成身份、启动容器、打开 `18011` 或接触 `18010`。上次实机状态见 P3.1b，本轮没有刷新。没有登录、提交表单、调用模型、操作 WordPress 或迁移数据。未修改候选 Nginx、SSH 授权或产品代码。

- **路径**：[隔离 Chromium](../tests/contract/119-browser.cjs) → [M5 临时回环入口](../scripts/browser_119_access.py) → 每请求一个本地子进程，以标准输入输出执行 `bridge_119_access.relay` → 临时 Unix socket → 两层 Nginx → P2.1 匿名快照。登录跳转与健康响应为合成数据；不是 SSH、真实固定命令身份检查、在线前端或数据库验证。仅测试代码注入本地命令；没有实机启动命令、SSH 目标或常驻服务。
- **限制**：只监听 `127.0.0.1` 随机端口，排除两个预览端口。先核对浏览器实际 Host、Origin（如有）及来源，再重建候选请求；`127.0.0.1:18011` 只作候选 HTTP 头。只准白名单 GET/HEAD，无凭据、请求体或任意转发头。检查响应标识和消息完整性，只允许对应站内登录跳转，不透传 Cookie。独立上下文阻止 Service Worker、WebSocket、非 GET 和异源访问；不依赖端口隔离 Cookie。
- **容量与退出**：同时至多 12 个客户端、3 个转接进程；读头与回写各限 4 秒，排队 5 秒，转接 22 秒，单次上游总报文限 4 MiB。满载/排队超时 503、断链/损坏/超限 502、转接超时 504；不自动重放或回退到其他目标。浏览器断开和入口退出均回收子进程；模拟 Unix socket 中断后，新请求才恢复。测试缩短了超时并调低报文阈值以验证失败分支。

**实测**：1440×900，首页主体可见，`/admin`、`/portal` 通过合成 307 到本端对应登录页，密钥框和邮箱框可见且启用，未填值。无页面脚本异常、非预期请求失败或残留 Cookie。快照 27 JS + 2 CSS；浏览器自动加载 28 个去重文件，另行读取 1 个旧浏览器兼容脚本，29 个响应均与快照 SHA-256 一致。共 67 次本地转接，峰值 3；**不是** 67 次 SSH，也不能据此推断实机耗时。

**预期拒绝**：本次 12 次 `_rsc` 预取和 6 次动态读取在 M5 返回 404，未进入转接。后者涉及 `/open/plan-catalog`、`/admin/session`、`/api/portal/session`（两次）、`/api/portal/auth/login-options`、`/api/portal/totp/challenge/status`。计数为本次观察，不固定预取次数。套餐数据、会话、登录选项、二次验证及站内交互均未验收；不为消除 404 放宽策略。图标也不在白名单。遇到其他失败应单独调查，不记为通过。

**本地复核**：在任务工作树根使用已安装的项目 Python 3.12（含 h11、pytest-asyncio）、Node、前端 Playwright 与 Chromium、可信 Nginx。仅当本机已有指定匿名快照 `.runtime/119-p21/public.gz` 才运行回放；[测试入口](../tests/contract/test_119_access.py) 固定核对其摘要。不得为补快照登录远端、导入业务响应或提交快照。下列变量仅为本机可执行文件路径，不加载部署环境。

```sh
: "${NPCINK_CLOUD_PYTHON_BIN:?set project Python}" "${P31_TEST_NGINX:?set local nginx binary}"
python3 scripts/check_119_access.py
P31_TEST_NGINX="$P31_TEST_NGINX" P31_BROWSER_REPLAY=1 "$NPCINK_CLOUD_PYTHON_BIN" -m pytest -q -rs -s \
  tests/contract/test_119_candidate.py tests/contract/test_119_rehearsal.py \
  tests/contract/test_119_access.py tests/contract/test_119_browser.py
```

本次四套合计 **52 通过、0 跳过**，含[边界、并发、断链与清理测试](../tests/contract/test_119_browser.py)。未设置 `P31_BROWSER_REPLAY=1` 时跳过私有快照回放；启用但缺文件或摘要不符时失败。测试里的 Compose 仅渲染，OpenSSH 仅 `-G` 解析样例。测试退出即关闭监听、浏览器、模拟 Nginx 和本次临时目录；保留原始本地快照。

## 四、旧模型网关草案（仅供缺口评估，非默认实施步骤）

以下设计未部署，仅在第二节的现有能力不足且另获授权时参考。不因保留本节而要求先建设网关、接入多种模型或执行探测。

### 先模拟；本地模型实调另批

- [Compose internal 网络](https://docs.docker.com/reference/compose-file/networks/#internal) 保留。另建仅 API、执行 Worker 和模型代理加入的内部网络；代理只在该网络接收请求，走私有 socket，不给业务容器通用出口、宿主网络或宿主网关。前端、数据库、回调及运维 Worker 不得默认访问模型。验证容器、代理与用户进程的实际可达范围，不能只看 YAML。
- 文本候选建议新建 `connection_id = provider_id = ollama-m4-p3`，目录 ID 为 `ollama-m4-p3/qwen3-vl:2b-instruct`，上游仅发送精确的裸标签。候选 `base_url` 指向项目代理 `/v1`，用独立候选认证；先离线验证连接校验、命名空间、能力指纹及目录同步。不得直接运行初始化脚本：它会保存连接、发起探测并改绑定。
- 向量路径另验：[运行时投影](../app/domain/provider_connections/runtime_settings.py) 要求开发环境、`ready`、`secretless`、固定 `http://host.docker.internal:11434/v1`、profile、探测版本及模型参数；[知识服务](../app/domain/site_knowledge/service.py) 还按 Provider 和模型选择原生协议。优先离线验证专属网络别名只指向项目代理、代理到 M4 强认证；若无法保证来源隔离或解析唯一，停止并另审开发专用适配。不能把地址解释为宿主回环，不能放宽正式校验或把 `deterministic` 当作向量通过。

### 网关最小许可表（拟定上限，不是实测性能）

| 仅精确方法与路径 | 范围 | 首轮预算 |
| --- | --- | --- |
| `GET /healthz`、`GET /v1/models` | 网关自身健康；目录仅返回经核实的已授权模型，不能透传完整清单。健康不等于模型可用。 | 2 秒，不触发加载 |
| `POST /v1/chat/completions` | 首轮只开 `chat_completions`，同一文本模型验证普通文本、JSON、内嵌图片。若另批切到 `ollama_chat`，改为 `POST /api/chat` 并重新验证，非自动兼容重试。 | 文本 JSON 请求体 ≤128 KiB、45 秒；视觉仅 1 张，解码 ≤1 MiB、总请求 ≤2 MiB、60 秒 |
| `POST /api/embed` | 仅向量问题解决后单独启用 `ollama_embeddings`；首轮单条合成文本，禁截断。图片向量另验，非通用 `/v1/embeddings`。 | ≤32 KiB、30 秒；校验 4096 维、有限且非零、空间相符 |

按[适配器实际路径](../app/adapters/providers/openai.py)而非 Provider 名称授权；原生变体会去掉 `/v1`。对照 [兼容协议](https://docs.ollama.com/api/openai-compatibility)、[原生对话](https://docs.ollama.com/api/chat)、[原生向量](https://docs.ollama.com/api/embed)。实际超时取调用方剩余预算和上限的较小值，首轮并发 1、满载拒绝，不同时预热大模型。非流式、限制输出与上下文，不接受外链图片、工具、任意驻留参数、云模型、管理 API 或转发目标；未知方法、字段与模型默认拒绝。仅由 M4 网关向本机固定上游重建请求，不透传密钥或跟随重定向。

### 断链和零外部调用验收

1. 先在无外部出口的模拟环境验证。候选库不配外部凭据，逐项核实有效 profile、单一绑定、可执行实例、`allow_fallback=false`、零重试和单次发送。[固定槽位逻辑](../app/domain/runtime/service.py) 会根据服务端策略决定回退，仅客户端声明不够；[候选执行器](../app/domain/runtime/provider_execution.py) 和适配器还有其他重试路径。[开发样例](../app/adapters/providers/registry.py) 返回不能算本地推理成功。
2. 分别模拟认证拒绝、模型不符、超限、忙、M4 断链、超时、响应损坏和重连。预期网关 401/403、413、429、503、504；Cloud 按现有映射核实 `provider.auth_invalid`、`provider.access_denied`、`provider.invalid_request`、`provider.rate_limited`、`provider.upstream_unavailable`。客户端自身超时为 `provider.timeout`，传输失败为 `provider.network_error`，无候选为 `routing.no_candidates`。区分网关状态、适配器归一化和 WordPress 最终提示，不伪造成功。
3. 实调前单独批准具体模型、合成样本、次数和总时限。先确认网关只准本地摘要、无云转发；再分别从 API 和执行 Worker 验证。每次按 `run_id` 对照 Cloud 记录、代理计数和实际发往 Ollama 的次数；[文本资格探测](../app/domain/model_capabilities/probes.py) 一轮最多 4 次（文本、JSON、两张图片，各一次），共用一个截止时间，不能按 1 次计；API 和 Worker 冒烟另计。拒绝项上游发送 0 次，获准单次推理至多 1 次，所有外部 Provider 发送 0 次。仅记录脱敏 ID、模型摘要、结果码、耗时、冷暖状态、次数与资源峰值，不记录正文、图片、向量或凭据。
4. 身份或来源漂移、跨项目可达、非白名单请求、外发无法核实、资源紧张或影响同事，立即停止。先封候选请求，断开专用通道，停止本次代理与候选；按已批回退方案撤销专用授权，复核 M4 原监听和 `18010` 未变。不要重启共享主机、卸载模型、全局清理或自动重放。分别验证断开 M5、通道重连、服务重启后的行为；主机重启不在默认授权内。
