# WordPress AI 入口到反馈闭环：当前实现核对

Status: current implementation boundary check; verify runtime and connector
evidence before treating it as acceptance proof.

## 标准文本反馈复核（2026-12-15）

**当前本地标准文本的生成与采用证据没有接通。** 只核对 Addon `5fdbf93` 源码和内存夹具，未核实已安装版本、真实编辑器或生产。下方 9 月验收保留为当时证据，不能推断当前采用率，也不能把未记录当成未采用。

- [请求链路第 ③–④、⑬ 步](wordpress-ai-request-path-map-v1.md)：Addon `includes/class-cloud-wordpress-ai-text-model.php` 把标准文本的 `$task = text_generation` 同时传给旅程和 `record_generation`。`class-cloud-customer-journey.php` 与 `class-cloud-editor-assist-quality.php` 的 `TRACKED_TASKS` 仍只接收 `title_generation`、`content_summary`、`content_rewrite`，两边均提前返回。单测直接传旧键不能证明真实入口相连。
- 复验：用 Addon `tests/behavior-wordpress-ai-standard-text.php` 的模拟 HTTP、`$generate` 和 `$success`，启用模拟监测，给不同文章分别运行 `ai/title-generation`、`ai/summarization`；都返回预期 run ID，出站任务均为 `text_generation`，质量 `PENDING_OPTION` 与旅程 `BUFFER_OPTION` 均为 0。再用 `tests/helpers.php` 每轮清空状态，开启监测，以有效文章和会话分别调用 `capture_generation(..., 'started', ...)` 与 `record_generation`；标准键两项 0，三个旧键各为 1。没有发送真实请求或修改外仓。
- **建议单独决策**：若继续观测，先在 Addon 从已验证的 Ability 上下文确定本地观测类别，确认可比的是最终可见建议而非 JSON 外壳；不能把所有 `text_generation` 当标题，不能恢复旧远程任务、复制提示词或扩充 Cloud 写权。先测关闭监测、未知能力、精确/未匹配保存、重复生成与投递幂等，再按真实 `run_id` 核对接收；若放弃观测，应显式修订验收目标。此记录不授权任何一种变更。

## 历史基线（2026-09-09）

保留[标题生成真实使用与质量观察记录](title-quality-observation-2026-09.md)，新增样本须按上方复核重新确认链路。

日志兼容修复已随 Addon #142 合并；#143–#147 保存真实验收、规范和可复用的
自然 Cron 检查工具。标题生成、原样采用、草稿保存、正常批次恢复，以及图片生成
和特色图片草稿采用均已有验收记录，本轮复用这些记录，不重复生成模型样本。

背景证据投影已随 Cloud #929 合并，并在 M4 通过接受验收；最终收尾说明见
`docs/background-evidence-and-cron-handoff-2026-09-09.md`。该实现只投影受控的
生成上下文状态和参考计数，不保存正文、Provider 输入或提示词。

自然 WP-Cron 上传也已通过真实验证：正常 WordPress 流量触发到期 Cron，两个真实
旅程事件在 Cloud 端收到并按站点范围哈希关联，未使用 WP-CLI Cron、手工 flush、
伪造事件或重放。后续复验可使用 Addon 的只读工具：
`composer run local:journey:inspect`。

以下保留早期调查过程；其中“未合并”“批次受阻”“测试未运行”等措辞均为当时状态，
不代表当前实现或验收结论。Gemini Nano 按产品决定暂停，不属于本流程的功能依赖。

以下保留早期调查过程；“未合并”“批次受阻”“测试未运行”等措辞均为当时状态。

状态：2026-09-08 文档核对。本文区分仓库已验证的边界、实现方向和仍需运行时确认的部分。

本次重新读取 `http://magick-ai.local/` 及其后台（此前页签状态已过期）确认：
前台可访问，Addon 显示“已连接、最近可检查”，免费版可用，站点知识库已启用，
AI 积分和文章额度正常。此前一次读取到“未配置”属于旧页签状态，不能作为当前事实。
用户截图确认：“AI 插件系列”文章的标题附近存在“重新生成”按钮。
AI 入口按使用场景出现，不要求固定的全局 AI 面板。
此前仅凭一次 DOM 搜索未命中 AI 就判定入口阻断，属于验收方法错误，撤回该判断。
进一步检查文章 2701：内嵌浏览器截图显示编辑器画布灰色空白，DOM 中存在
名为 `editor-canvas` 的 blob iframe。尚未确认其未显示内容的原因，不能将此
观察归因于插件缺少入口；也不能将截图中的另一篇文章视为 2701 的运行证据。
上述为较早观察，以下实际生成验收取代“尚未触发”的状态。

## 文章 280982 实际生成验收

用户指定 `280982`（AI 插件系列）为主要验收文章，入口由官方 AI 插件
`ai/ai.php` 提供，设置位于 `options-general.php?page=ai-wp-admin`。
用户操作后重新读取审批矩阵，确认“允许 AI 使用 Npcink Cloud”已勾选。
在 Edge 打开该文章，编辑器画布正常加载；聚焦标题后出现“重新生成”按钮。

本轮仅点击一次该按钮，界面先显示“正在生成…”，随后返回：

```text
无法连接到 http://127.0.0.1:18010
cURL error 7: Failed to connect to 127.0.0.1 port 18010
```

同机只读 `lsof -nP -iTCP:18010 -sTCP:LISTEN` 未发现监听进程。
因此本轮入口发现和调用方审批通过，WordPress 到配置的 Cloud 地址连接失败，
没有得到生成候选。不能以 Addon 概览中的连接/权益显示替代实时运行证据。
尚未定位监听缺失的具体原因，也未启动服务、重建隧道或修改端点。
未重试生成，未点击采用、保存或发布；模型执行、站点背景实际注入和
采用/质量反馈关联仍未验证。此次验收结论为未通过，阻断位于 Cloud 连接。

### 用户恢复端点后的复验

用户报告已恢复后，在 Edge 为同一文章重新执行一次标题生成。
界面成功显示“标题建议”对话框，结果为“Npcink WordPress AI 插件系列”，
提供可编辑文本框、“重新生成”和“插入”按钮。本次没有点击插入、保存或发布。
因此此前连接错误在这次 UI 请求中未复现，生成到建议展示这一段通过。

随后打开官方插件“工具 → AI 请求日志”，等待加载并刷新，最近 24 小时
仍显示 0 请求、No results。该页面未提供本次运行 ID、实际模型或上下文注入
证据；这也不等于 Cloud 没有自己的运行记录。尚不能证明请求日志缺失的原因。
本次不得宣称完整反馈闭环通过：站点背景实际注入、实际模型与运行关联、
采用/保存和质量元数据仍未验证。保留未采用建议供后续检查。

### 有界只读诊断补充（2026-09-08）

- 实际安装版本：官方 `ai/ai.php` 为 1.3.0，Addon 为 0.2.0。
- 已确认日志桥兼容性缺陷：安装目录下
  `npcink-cloud-addon/includes/class-cloud-wordpress-ai-connector.php:1037`
  的文本任务传入 `type=text`，日志桥直接转交该值；官方
  `ai/includes/Logging/AI_Request_Log_Manager.php:162` 仅接受
  `ai_client`、`mcp_tool`、`ability`，遇到 `text` 返回 false。
  Addon 未处理该返回值。视觉任务还传入 `vision`，同样不在允许集合。
- 使用实际安装的官方 PHP 类，在不加载 WordPress、不连接数据库、不调用模型的
  隔离进程中复现：`Unsupported log type: text. Supported types are:
  ai_client, mcp_tool, ability.`，返回 false。这证明日志桥不能以当前类型写入，
  但不证明此次请求的所有其他日志前置条件已满足，也不代表 Cloud 运行记录丢失。
- 官方 `Logging_Integration.php` 包装的是 AI Client SDK HTTP transporter；
  不能仅凭安装了官方日志功能，就假定 Addon 的独立 Cloud 调用自动被记录。
- 新开 Cloud Portal 页面实际重定向至登录页，故本轮未取得该请求的运行详情。
  实际模型、Provider 和站点背景应用状态仍未核实，不以设置开关代替运行证据。
- Addon 的 `class-cloud-editor-assist-quality.php` 在生成时记录文章 ID 与结果哈希，
  在 `wp_after_insert_post` 按同一文章 ID 匹配保存结果；精确匹配记为
  `saved_exact_output`，未匹配仅记为 `saved_after_generation_unmatched`。
  后者不能直接解释为“修改后采用”。复制旧建议至另一测试草稿，不能证明原请求
  的采用关联，因此未创建草稿、伪造关联记录或改动原文章。

本轮仅补充诊断文档，未修复插件、变更设置、执行新模型请求或发布文章。
后续最小工作项：修复并回归验证 Addon 日志类型兼容；获得 Cloud 登录后只读关联
已有请求；再单独授权一篇测试草稿上的真实生成与保存验证。当前结论仍是
“生成到建议展示通过，完整采用/质量证据闭环未通过验收”。

## 2026-09-08 测试草稿真实验收

专用草稿 281071 通过官方标题入口生成、插入原样候选并保存，未发布。
原文章 280982 的标题、修改时间和正文保持不变。
本次运行 `run_21969d96e26041bb8ac5713ca6846c09` 已在官方 AI 请求日志中
显示为成功，类型 `ai_client`，模型 `openai / gpt-5.5`，耗时 7302 毫秒。
Cloud 签名读取也确认同一运行成功：一次生成含一次本地向量调用和一次文本
模型调用，无重试。向量参与不等于站点背景实际注入，后者仍缺明确运行证据。

保存后本地生成 `saved_exact_output` 高置信采用证据，以及同运行的 accepted
和 save succeeded 旅程事件。质量事件正常上传成功。用户旅程正常批次被旧
`run_browser_fake_*` 测试记录阻塞；未删除这些记录。仅定向发送本次运行的
3 条真实事件得到 Cloud accepted=3、stored=3，但不代表正常自动批次已恢复。
完整事实、复盘及剩余事项记录在 Addon 仓库
`docs/wordpress-ai-request-log-compatibility-2026-09-08.md`。

结论：标题生成到保存及定向反馈接收路径通过；正常批量上传与背景注入证据
尚未完成验收。不能据此宣布所有 AI 功能或生产版本通过。

用户随后登录 Cloud 管理端；页面会话可用，但本轮只读运行详情仍未提供
明确的 `generation_context_status=references_applied` 等字段，因此背景
实际注入继续保持“未证实”，不以登录状态或向量调用推断通过。

## 目标流程

后续恢复补充（2026-09-08）：经用户确认，完整备份本地 24 条旅程记录，
精确隔离 10 条假运行事件。原有正常批次上传随后成功：发送 14、新存储 11、
重复 3、缓冲区 0。此前批次阻断已恢复；尚未观察未来定时调度。
备份 option 为 `npcink_acceptance_journey_backup_20260908_281071`，隔离记录
可恢复但不应重新投入上传。未新增模型调用或修改插件代码。
背景实际应用证据仍待核实，Cloud 管理端当前要求管理员密钥登录。

用户登录后只读查看 `magick-ai` 站点详情：站点已接入，站点知识显示 673 个已
保存页面，近 7 天 15 次搜索、0 次未找到；但服务运行状态为“需要关注”，明确
错误事件为 0，展开事项仍只显示“站点连接需要关注”，没有给出可关联到本次
运行的背景注入字段。因此站点知识可用性与本次生成实际注入仍须区分，当前
不能据此宣称背景注入验收通过。

继续追踪 Cloud 源码后确认：`app/domain/wordpress_ai_connector/runtime.py`
的 `apply_site_knowledge_reference()` 会在检索证据通过、参考内容组装成功时，
将 `generation_context_status=applied`、`references_applied`、参考数量和字符数
写入 provider input metadata；失败分支也写入明确原因。问题在于运行结果的公开
投影（`app/api/routes/runs.py` 及 runtime response）只暴露通用 execution_context，
没有投影这些 generation-context metadata。因此本次运行同时存在“向量调用发生”
和“公开结果无法证明注入”的事实，不能把前者升级为后者。补齐只读证据投影是
下一项最小 Cloud 改动，仍不涉及 WordPress 写入或模型路由。

2026-09-08 后续修复：Addon 已在本地工作区将官方日志类型修正为 `ai_client`，
原文本/图片/视觉分类保留于 `context.modality`。严格类型测试桩先复现失败，
修复后针对性测试与 `composer run test:all` 通过；实际安装的官方日志类在
隔离进程中也接受新类型。站点通过符号链接使用此源码，未提交或合并。
详细原因及验证见 Addon 仓库
`docs/wordpress-ai-request-log-compatibility-2026-09-08.md`。
这不是数据库写入或采用闭环的运行验收；本轮未新增模型请求、未修改原文章。

```text
官方 WordPress AI 多功能入口
        ↓
Npcink Addon：连接、授权、任务投影
        ↓
Cloud：模型运行 + 任务专用站点背景
        ↓
WordPress：展示建议、人工修改、保存和发布
        ↓
元数据埋点：采用与质量证据
        ↓
人工审核后改进检索、提示词和交互
```

## 当前核对结果

| 环节 | 当前状态 | 边界与证据 |
| --- | --- | --- |
| 官方 WordPress AI 入口 | 已完成指定标题生成到草稿保存的真实验收 | 负责触发任务和承载编辑体验；不拥有 Cloud 模型路由。其他入口和任务仍需按对应仓库的验收记录核对。 |
| Npcink Addon | 连接、授权、任务投影和日志兼容已合并 | Addon 是本地适配层，不是第二套能力、工作流、提示词或模型控制面。自然 Cron 检查工具已随 #147 合并。 |
| Cloud 模型运行 | 已实现为 Cloud 的核心职责 | Cloud 拥有 Provider 执行、运行状态、用量/权益和诊断证据；模型绑定和当前线上选择仍须按环境和配置核对。 |
| 任务专用站点背景 | 背景证据投影已随 #929 合并并在 M4 接受 | Cloud 返回受控参考状态和运行证据，不直接生成 WordPress 写入计划；单篇标题证据不等于所有任务都有收益。 |
| WordPress 展示、修改、保存、发布 | 指定标题任务已完成建议展示、人工采用、保存草稿 | WordPress 保留建议预览、人工修改、审批/预检、最终写入和发布权；未将该单篇结果扩大为所有页面端到端通过。 |
| 采用与质量元数据 | 指定标题任务和自然 Cron 事件均有可关联证据 | 记录运行、采用、修改后采用、拒绝等证据；不保存正文作为质量元数据，不把一次反馈自动变成路由或提示词变更。 |
| 人工改进闭环 | 当前是人工驱动的开发闭环 | 人工依据反馈和质量证据调整检索、提示词和交互；当前没有自动在线学习或自动切换模型。 |

## 结论

这条流程是当前产品架构的正确描述，且 Cloud 侧的关键所有权边界已经落地：Cloud 执行并返回建议、上下文和运行证据，WordPress 负责审阅和最终写入。

本阶段已完成一条真实跨仓库链路的范围性验收：指定文章标题生成、建议展示、人工采用、草稿保存、采用事件关联、背景证据投影和自然 Cron 上传均有记录。该证据不扩大为所有 WordPress 页面、所有 AI 任务或生产版本均已通过。

最终证据和可复用检查步骤见 Addon 的
`docs/wordpress-ai-acceptance-and-release-handoff-2026-09-08.md` 与 Cloud 的
`docs/background-evidence-and-cron-handoff-2026-09-09.md`。
