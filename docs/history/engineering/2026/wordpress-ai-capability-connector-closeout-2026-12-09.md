# WordPress AI 按能力接入：开发验收与复盘（2026-12-09）

这是开发记录，不是发布、人工采纳或变更生产配置的授权。设计决定见
[ADR-061](../../../decisions/061-wordpress-ai-capability-level-connector.md)；旧实现位置、删除原因和恢复条件见
[退役记录](../../../wordpress-ai-standard-text-connector-contract-v1.md#retirement-record)。

本专题只验收官方 AI 插件是否能通过 Cloud AI 使用模型：正常授权、官方入口可用、真实模型调用、WordPress 原生界面可解析并使用结果。HTTP 200 只是其中一层；结果是否值得采用、是否省编辑时间不纳入本轮，也不要求编辑者审阅三篇历史样本。

## 候选与验证边界

Cloud 本地代码提交 `6879c063`，以当时 GitHub `master` 的 `d0c68730` 为基线；Addon 本地代码提交 `e459406`，基线 `8417ed1`。隔离 WordPress 使用 7.1.4、官方 AI 1.5.0，Addon 插件头仍为 0.4.5，不是已打包的 0.4.5。旧 LocalWP 验收站的 Addon 挂载未更换。

- Cloud 定向 API/运行时 508 项通过；Addon `composer run test:all`、PHP lint 通过。由测试覆盖超时不重发、限定兜底、旧调用方及暂停边界，不为验证故障额外调用供应商。
- Cloud 后台运行配置 PC 46 项通过（本地构建、模拟 API）。1440 和 1056 宽度均验证文本/生图默认可见、兼容配置可展开、深链可回到目标、Escape 后焦点恢复、打开不写入。简化时保留已验收的页标题配置总数和责任说明，去掉默认目录中重复陈列的低频用途。静态契约曾捕获界面回归点，未通过改弱断言解决。Playwright 默认共享浏览器目录缺少锁定版本；使用已有的对应 Chromium 缓存复跑，未修改仓库配置或截图基线。
- M4 的首次候选源包为 `064bc75c4fa72ecd29ece4070a5c7e6849f995b6b02a5713d3fd35eac7660ca3`（`5eab5127` 加开发改动），用于下述真实授权、图片链路。本地随后固定提交，Cloud 基线快进的内容是文档；构建生成的 `next-env.d.ts` 和两条未使用文案未纳入提交。历史实测按实际源包记账，不把新提交 SHA 追写到旧回执上。

## 官方入口与生图验收

1. 新建空白隔离站。连接前，WordPress「设置 → 连接」未显示 Npcink Cloud；从 Addon「连接本站」启程，以 M4 开发账号在 Portal 显式确认绑定并激活，正常回跳并验证。未手写站点凭据。随后「连接」出现 Npcink Cloud 卡片；它是连接状态入口、不是请求地址，也不承担首次授权。
2. WordPress「媒体 → 生成图片」由 `ai/image-generation` 发出请求。Addon 签名送至 M4 `wp-ai.image-generation`，运行 `run_a868a67a35934f9eb81450c9cc67a2c0` 成功。Cloud 记录 SiliconFlow `Kwai-Kolors/Kolors` 调用 **1 次**、重试 **0**、未用兜底、记录成本 **0**；Cloud 运行约 **6.154 秒**，其中供应商 **4.267 秒**。
3. WordPress 解码并呈现 1024 × 1024 PNG。Cloud 产物 1,467,004 字节，下载确认已落账，字节数与校验和校验通过。预览时媒体库 0 项；点击官方「Save to Media Library」后 WordPress 报入库成功，独立数据库回读 1 个 PNG（附件 ID 6），原图文件 SHA-256 与 Cloud 一致。没有发布，也没有让 Cloud 或 Addon 写入 WordPress。

较早的安装版（Addon 0.4.5 验收副本、M4 `5eab5127`）另有成功预览 `run_224f9ec4d38746c1a4b366a3cf41c880`；它没有保存，不能代替上述候选入库证据。那次 `no_eligible_model` 的原因是 Kolors 验证从 2026-10-26 起超过 30 天，不是空槽位。复验指定模型、刷新 WordPress 签名能力快照后恢复；未修改绑定、未调用 Z-Image。

## 本地文本试跑（历史样本）

原公开稿复制到隔离草稿，使用同一套候选文本代码、独立 SQLite Cloud 和本机 `ollama-local/qwen2.5:3b`。这条文本验证使用测试夹具签名凭据，不冒充同站点 M4 文本通过：共享 M4 文本位是付费候选，未改绑也未调用。下列三个 Cloud run 均为 `text_generation` → `wp-ai.short-text`，各一次调用、无重试或兜底。

| 公开稿件（原文片段） | 官方功能 / Cloud run | 初步观察（非人工验收） |
| --- | --- | --- |
| OSS Upload，#399 | 标题 / `run_b729f0820407465595e378da6f9e6fdd` | 官方请求 HTTP 200，候选取自 Cloud 回执；该轮浏览器自动化未读到标题弹窗。模型提到了 OSS/媒体库，但“优化”没有说清存储收益。更早的同能力 [本地实测](wordpress-ai-standard-connector-local-2026-12-09.md) 已看到标题弹窗。 |
| Divi，#8962 | 正文摘要 / `run_c6bcea07be104ed9ab0ae911d0a291f4` | 编辑器内出现摘要，视觉编辑器的卖点两段重复。最初的 Piwigo 片段不到 250 字符，官方摘要按钮不准许执行，Cloud 没有收到请求；以更长样本替代。 |
| Office Online，#6032 | 选中段落改写 / `run_217f7048c3594ed0b5f26bb55ae70663` | 官方显示改写候选，保留在线预览的核心事实，缩写和标点仍可调整。 |

未采纳标题或改写，未手动保存摘要，三个草稿仍是草稿。保留这些记录用于复现官方入口和排查返回结果，不再安排稿件评分、采纳或耗时验证。上表不能代替正常授权后的 M4 文本实测，也不能作为真实计费、Soak 或正式发布证据。

## M4 隔离实例：官方摘要实测

Cloud API 源码和 Portal 构建均为 `eac65cf8`，Addon 为 `99ab10f`，WordPress 7.1.4，官方 AI 1.5.0。共享 M4 文本用途的两个槽位仍为外部模型；本次复用候选镜像和 Portal 构建，另起独立 Compose 项目、Postgres、Redis 和回环入口，不复制共享数据或凭据。通过目录和实际路由解析确认 `wp-ai.short-text` 只有原生 Ollama `qwen3.5:9b` 一条候选，无兜底。独立数据库里用开发登录建立测试账号；站点授权本身走 Addon → Portal 确认激活 → WordPress 回跳交换，没有预填站点签名凭据。

| 验收点 | 实测证据 |
| --- | --- |
| 正常授权与官方入口 | Portal 确认 HTTP 200；回跳后 Addon 验证通过，WordPress「设置 → 连接」出现 Npcink Cloud，官方摘要按钮可用。 |
| 签名请求与真实模型 | WordPress 收到 Cloud HTTP 200 和 `run_9d890e77ea9e412db6f0cc5572915af9`；同一 ID 在隔离 Cloud 中为 `npcink-cloud/connector-runtime` → `wp-ai.short-text`，状态 `succeeded`。实际调用 `ollama-m4-isolated/qwen3.5:9b` 1 次、重试 0、未用兜底、供应商成本记录 0，Cloud 约 16.154 秒。 |
| WordPress 解析并使用结果 | 官方摘要请求 HTTP 200；编辑器的原生 Content Summary 区块显示了非空文本（244 字符）。未点击保存或发布，草稿状态、正文、摘要和修改时间回读一致。这里只验收接入行为，不验收区块样式或生成内容质量。 |

首次使用带非默认端口的 WordPress URL 时，Portal 去掉端口后登记，但 Addon 签名的请求保留端口，Cloud 报 `connector_runtime.site_url_mismatch`（HTTP 400），官方 UI 包装为 `prompt_builder_error`（HTTP 500）。隔离库没有 run 或供应商调用。改用不带端口的测试域名，浏览器仅在本地将其指向测试监听端口；在隔离 Portal 停用废弃测试绑定并重新授权。没有修改 Cloud 的 URL 校验或任何共享绑定。临时实例的另两个预检要点：新库需要独立、格式正确的加密根和 key ID 才能完成站点授权；Ollama 原生 `ollama_chat` 的模型元数据覆盖要带 `source` 和 `revision`，且预检须使用执行时加载的供应商，不只查应用启动时的默认列表。

文本和生图分别达到开发技术验收。生图沿用上文 Kolors 回执，本轮未重跑；文本不是共享 M4 路由验收。临时测试站、独立 Compose 项目及其数据卷、专用隧道均已清理；共享 M4 API 仍健康，文本路由未变。复测照[最小回归清单](../../../wordpress-ai-standard-text-connector-contract-v1.md#development-smoke-checklist)，不据此宣称人工采纳、真实计费、合并或生产发布。

## 下一项类似能力的验收顺序

1. **先找宿主的能力和结果契约。** 文本默认转发提示词、系统指令及有界输出配置，不为新按钮再做 Cloud 分流或重写提示词；输出类型真的变化才评估增加能力。ALT 继续按 `vision.ai` 验证，不从文本模型标签推断视觉可用。
2. **先核实际运行版本，再查配置与资格。** 对照 Addon 挂载、Cloud 源提交/源包和站点状态。模型已配置但不可用时，先查确切能力、绑定、最近成功验证及快照，再做最小范围复验；不靠新增兜底或扩大外链权限掩盖问题。文本夹具也要核实最小授权包含 `entitlement:read`，否则是夹具失败，不是模型失败。
3. **用 `run_id` 串证据，不用可读 trace 猜。** 对照官方 UI、签名、派发与实际模型；有产物时再核下载确认和显式保存后的本地读回。先验编辑/生成条件（最低字符数、选择对象、授权），再点击，避免在 UI 没发请求时排查网络。不把提示词、私稿、凭据、请求头或浏览器会话入库。
4. **按能力验收，跑通即收口。** 能力已可用时不加逐按钮分流或场景增强。验收和发布分开记：若另获发布授权，Cloud 先行、Addon 后置，回滚反向；本轮没有推送、合并、共享 M4 accepted 或生产动作。
