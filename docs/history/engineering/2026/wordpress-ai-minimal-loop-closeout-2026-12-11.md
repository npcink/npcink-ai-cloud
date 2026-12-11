# WordPress AI 最小调用闭环收口（2026-12-11）

状态：本地开发验证完成；不代表 Cloud 分支已推送、PR、合并、M4
candidate、M4 accepted 或生产部署。

## 1. 本轮目的

按“最小验证闭环”收口，不再逐个验证标题、摘要、翻译、ALT、Smart Ask
等功能，也不评估编辑效率、内容质量、用户价值或商业价值。

验证范围只有：

```text
主备 Text 链保存/读回
+ 主模型正常执行
+ 主模型故障后兜底执行
+ 一个 WordPress 文本 Ability
+ 一个 WordPress 图片视觉理解 Ability
+ WordPress 无文章/媒体写入
```

图片生成和图片编辑不在本轮；图片生成已有独立 M4 证据，图片编辑继续后置。

## 2. 验证环境与边界

- Cloud：隔离 SQLite fixture，运行当前 Cloud candidate worktree
  `codex/retire-native-scenes`，HEAD `343873bc`。
- Cloud fixture：只使用临时本地 provider/HTTP fixture，不调用 OpenAI、Grok
  或其他付费 Provider，不写共享 M4 数据库。
- WordPress：本地 `magick-ai.local`，WordPress `7.1.4`，AI 插件 `1.5.0`。
- Addon：测试时临时挂载当前干净的
  `/Users/muze/gitee/npcink-cloud-addon`；测试结束后已恢复原来的
  `screenshot.Qdjsz8` 快照挂载。
- WordPress 数据库：测试前后文章数、文章最大 ID、postmeta 数、postmeta
  最大 ID、附件数均未变化。
- 全部测试输入为固定合成内容，不保存或发布文章，不保存新附件，不写入
  现有媒体的 ALT。

Cloud 仍只负责模型路由、Provider 执行、运行/错误/用量证据和 artifact
交付；WordPress 仍负责 Ability、提示词、编辑器预览、审核和最终写入。

## 3. 结果

### 3.1 主备链保存/读回

隔离 fixture 中保存并读回：

| 位置 | 模型 | 实例 |
| --- | --- | --- |
| 主模型 | `fixture-text-primary` | `fixture-primary-instance` |
| 兜底模型 | `fixture-text-fallback` | `fixture-fallback-instance` |

读回顺序保持为主模型在前、兜底模型在后。Cloud 的聚焦测试：

```text
1 passed, 197 deselected, 1 warning
5 passed, 208 deselected, 1 warning
```

警告是既有 Starlette/httpx 弃用警告，不是本轮失败。

### 3.2 WordPress 文本 Ability：主模型成功

官方 Ability：`ai/title-generation`

Cloud receipt：

- `run_72b0393767fd4ce3aab051e1fa195094`
- provider：`openai`（隔离 OpenAI-compatible fixture）
- model：`fixture-text-primary`
- instance：`fixture-primary-instance`
- status：`succeeded`
- fallback：`false`

WordPress 返回了非空的 `title` 结果，HTTP 200。

### 3.3 WordPress 文本 Ability：主模型失败后兜底

仍使用官方 Ability：`ai/title-generation`。固定输入包含
`force-fallback` 标记，仅用于让隔离 fixture 的主模型失败，不是生产错误注入。

Cloud receipt：

- `run_a8874d65a6634fb3b7797f17ef2ff229`
- 首次调用：`fixture-text-primary`，`provider.upstream_unavailable`
- 实际成功：`fixture-text-fallback`
- instance：`fixture-fallback-instance`
- status：`succeeded`
- fallback：`true`
- retries：`0`

WordPress 仍返回 HTTP 200 和非空的 `title` 结果。这证明主备顺序和一次兜底
切换能够贯通 WordPress → Addon → Cloud → provider chain → WordPress。

### 3.4 WordPress 视觉理解 Ability

官方 Ability：`ai/alt-text-generation`

测试使用已有本地附件 `283423` 作为只读输入。Addon 通过现有 artifact
handoff 上传源图，再执行 `vision.ai`；没有修改该附件的元数据。

Cloud receipt：

- `run_ef15292c986046609d81b6f8fa75dc01`
- provider：`openai`
- model：`fixture-text-primary`
- instance：`fixture-primary-instance`
- status：`succeeded`
- fallback：`false`

WordPress 返回 HTTP 200，结果包含 `alt_text` 和 `is_decorative`。
这验证了“同一组 Text 模型同时承担文本和图片输入理解”的最小路径；没有
为 ALT 单独配置 Cloud 模型。

### 3.5 WordPress 写入检测

测试前后：

```text
posts:       2485 -> 2485
postmeta:    40438 -> 40438
attachments: 28   -> 28
max_post_id: 283460 -> 283460
max_meta_id: 43807 -> 43807
```

结论：`wordpress_write_detected=false`。WordPress 仍是最终写入所有者，
本轮只验证建议结果回传。

## 4. 过程中发现并修正的测试误差

第一次抽样使用了本地站点当前挂载的旧 Addon 快照
`screenshot.Qdjsz8`。该快照的 Text Ability 在本地 prompt builder 阶段
失败，没有发出 Cloud Text 请求；这不是模型或 Cloud fallback 失败。

随后只在本地开发站点做了可回滚的 symlink 切换，临时挂载当前干净 Addon
工作区后重跑。当前 Addon 工作区没有代码改动，测试完成后已恢复原快照
挂载。该过程没有改 WordPress 数据、Cloud 配置或 M4 状态。

这条经验保留给后续类似验收：

> 看到 WordPress AI 的 `prompt_builder_error` 时，先确认实际挂载的 Addon
> source/package、分支和版本；不要直接把它归因于 Cloud provider、模型或
> fallback。

## 5. 结论

本轮最小闭环已完成，足以支持当前阶段的工程判断：

1. Cloud 可以用一条 Text 主备链服务普通文本生成和视觉理解；
2. WordPress 官方 Ability 不需要在 Cloud 中逐个映射模型；
3. 主模型失败时，Cloud 可以在同一 Text 链中切换到兜底模型；
4. WordPress 仍保留 Ability、提示词、预览、审核和最终写入职责；
5. 不需要继续增加逐功能验证矩阵。

本轮**不**证明：

- 当前共享 M4 的 Text 主备模型已经完成统一复合能力验证；
- 当前 candidate 已经通过 GitHub exact-SHA CI；
- candidate 已合并、部署或被人工接受；
- 图片编辑已经可用；
- 生成结果的编辑效率、质量或商业价值。

## 6. 删除了什么，如何查回旧实现

| 退役项 | 旧实现 | 为什么删，现在哪里处理 |
| --- | --- | --- |
| WordPress 原生文本场景映射 | Addon 把标题、摘要、翻译等 Ability 转成 Cloud 专用任务；Cloud 再按任务选路由、拼提示词、整形结果。 | 官方 Ability 已有提示词和输出契约。连接器走通用 `text_generation`，Cloud 不再跟着 WordPress 增减按钮维护映射，也不重新派发旧操作。 |
| 标题参考本站风格、翻译结构增强 | Cloud 生成上下文模块从站内参考材料中做相关性筛选、去重和预算裁剪；旧翻译路径追加保留结构的指令，并比较输入输出中的结构标记。 | 不把站点风格和编辑语义固化到通用层。WordPress 仍可在本地提示词或编辑交互里处理这些需求；保留通用结构化输出约束，但不承诺 Cloud 检查译文与原文结构一致。 |
| 「共享模型」及重复配置 | 文本、分类、视觉等用途可在独立配置入口维护候选，再由共享设置关联。 | 文本与视觉理解固定复用 Text 主备链，无需开关；用途详情仍保留各自的执行契约，不可在其中再配置一套文本候选。生图仍走独立链路。 |

需要回查时，以 Cloud `628747e4` 的 `app/domain/wordpress_ai_connector/runtime.py`、
`generation_context.py`、`routing_profiles.py` 和
[历史 Ability 映射矩阵](../../../wordpress-ai-capability-compatibility-matrix-v1.md) 为入口；
保留范围及 Addon 旧实现版本见[正式契约退役记录](../../../wordpress-ai-standard-text-connector-contract-v1.md#retirement-record)。
若后续确有需求，先验证具体的 WordPress 场景，再决定要不要恢复局部增强；不要恢复整套逐功能路由。

## 7. 后续动作

停止继续扩展验证。下一步只做发布前治理：

1. 保留本记录和前置资格验证记录；
2. 对当前 Cloud candidate 获取 exact-SHA CI 证据；
3. 如要进入 M4，另行请求明确的 M4 candidate 授权；
4. M4 candidate 只验证统一 Text 主备链和 WordPress 官方 Ability 抽样，
   不恢复逐功能模型配置；
5. 图片生成继续沿现有独立链路维护，图片编辑等到真实输入/输出契约
   有需求且有证据时再单独处理。

## 7. 合并后的 M4 与官方插件复验（2026-12-11，上海时间）

第 1–6 节是隔离 fixture 的历史证据。本节是在操作者授权后对共享 M4
预览和本地 WordPress 做的最小复验，不是生产部署、人工质量验收或发版授权。

- Cloud #1496 已合入 `master`（`840ca9eb`）；M4 提升回执为
  `promotion_pr=1496`、`acceptance_state=accepted`，实际干净源版本
  `eb468584daa9aadb83972938c79a8d9507a58e27`，`/health/live` 返回 200。
- 变更前保留了 M4 PostgreSQL 自定义格式备份，`pg_restore --list` 可读，
  并归档 `last-deploy.txt`。备份留在 M4 受限目录，未上传到 Git；未做整库恢复。
- 使用单独的 `ollama_m4_text` 连接，不改 `ollama_m4_embedding`。对下面
  两个实际运行实例用 Admin `capability=text` 验证纯文本、结构化 JSON 和
  两张不同输入图，均返回 `verified`。独立的 `vision` 探测通过，但不是
  Text 槽位准入证据；不必在后续例行验证里把它再跑一遍。

| Text 槽位 | M4 模型 | 实例 |
| --- | --- | --- |
| 主模型 | `qwen3.5:4b-q4_K_M` | `ollama-m4-text-global-ollama-m4-text-qwen3-5-4b-q4-k-m` |
| 兜底 | `qwen3-vl:2b-instruct` | `ollama-m4-text-global-ollama-m4-text-qwen3-vl-2b-instruct` |

两个实例均为 `chat_completions`。先查 Ollama 实际安装目录和可执行连接，
不要把旧目录中的 `qwen3.5:9b` 健康标签或先前 `ollama_chat` 探测转用为
当前连接的能力证据。

- 通过 Admin PATCH 保存主链，读回确认 `wp-ai.short-text`、
  `wp-ai.editorial`、`wp-ai.classification`、`text.ai` 和 `vision.ai` 的有效
  主备顺序相同；`text.ai` 是只读投影，不是可写项。以后只 PATCH
  `wp-ai.short-text`，不要重提交整张配置表：首次成功 PATCH 也重写了图片和
  音频项，本轮已从备份单独恢复这三组原始策略与绑定，并逐行比对一致。
  `siliconflow` 和 `ollama_m4_embedding` 连接也与备份逐行一致；生图仍走
  Kolors，修图和音频仍暂停。
- 本地站点 `magick-ai.local`、WordPress `7.1.4`、官方 AI 插件 `1.5.0`；
  临时挂载 Addon `d8bd715`。其运行时代码与已合并的 #393（`2d2e913`）相同，
  差异仅为验收脚本、测试和文档。结束后已恢复 `screenshot.Qdjsz8` 原挂载。

| 官方 WordPress 入口 | 本次结果 | M4 实际模型与运行凭据 |
| --- | --- | --- |
| `ai/title-generation`（官方 Ability，经 WP-CLI 调用） | HTTP 200，标题建议非空；未保存文章 | `qwen3.5:4b-q4_K_M` · `run_5bbf1ebd167d40eabb6ed5ca01143641` |
| `ai/alt-text-generation`（官方 Ability，经 WP-CLI 调用） | HTTP 200，返回 ALT 建议；仅使用已有测试附件 `283420`，未应用建议 | `qwen3.5:4b-q4_K_M` · `run_224a76d2addb4ed088cbccf84557f3cc` |
| 媒体 → 生成图片（官方页面，一次真实点击） | 浏览器显示已解码的 `1024×1024` 预览；未点击保存到媒体库。Cloud 收到交付 ACK，字节数 `1700527` 和校验和均通过 | `SiliconFlow / Kwai-Kolors/Kolors` · `run_02ac3b91f9ef46989f2f146da9467712` |

标题/ALT 的 WP-CLI 运行前后内容状态相同（`write_detected=false`）；生图前后
可见的最近附件 ID 不变。三个 Cloud 运行均 `succeeded`，均未走兜底。M4 兜底
只验证了资格与顺序，故障切换证据仍来自第 3 节的隔离 fixture。无需为了记录
再调用 Provider；复验仅在实际挂载、关键契约、模型连接变化或真实故障时触发。
生产未部署。
