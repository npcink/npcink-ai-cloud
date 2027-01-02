# 模型管理简化：保留判断，不建立递进层次

Status: history
Owner: Cloud provider configuration / runtime
Authority: [供应商简化决策](provider-simplification.md) · [运行时简化决策](runtime-simplification.md)
Evidence date: 2026-12-31
Decision: 本文是历史决策与负面护栏，不替代上述领域权威，也不授权部署或改造生产环境。

## 结论

“供应商已接入、模型目录已同步、模型已启用、能力已验证、证据仍有效、报价有效、运行配置已绑定、候选符合条件、预算允许、实际派发成功”这些判断大多都有必要，但**不应被设计成十个递进的模型层次或单一状态机**。

本阶段的目标不是增加一套模型管理平台，而是减少管理员需要理解和维护的对象、重复配置和重复判断。没有真实失败证据时，不重构现有数据库、管理页面、路由或账本；“暂不改”是排查后的结论，不是跳过排查。

## 保留的三个管理对象

这是管理取向，不表示本文件已经改造了现有 UI：

1. **供应商账户**：连接地址、凭据、人民币日/月预算。原则是一个供应商账户一处密钥、一份预算；不复制密钥，不隐式回退。
2. **模型及其能力**：目录身份、启用状态、对应能力的验证证据和当前价格。文本、图片、向量等能力分别启用、验证、报价和记账。免费能力也必须显式记录人民币零价，不能把缺价当免费。
3. **运行配置**：按任务选择已授权的能力或实例。它引用账户和能力，不重复维护凭据、模型目录或价格。普通模型目录也不是所有托管服务都必经的入口。

## 执行判断的边界

配置事实、派发前条件和执行后事实必须分开：

- **配置和记录**包括账户、目录、启用、能力验证记录、报价和绑定；它们不是“模型已经成功执行”的证明。
- **派发前条件**由当前运行配置、有效能力证据、有效报价、权限/路由身份和本次实际请求共同决定。预算是一次执行的准入条件，不是模型状态；预算预占也不等于派发成功。
- **执行后事实**包括实际派发、供应商回执/费用，以及 WordPress 的交付、人工审阅和最终采用。这些是相互独立的事实，不能从模型状态或调用记录推断出来；WordPress 仍掌握最终写入和采用。

配置发布、验证探测、候选解析和派发前重查可能发生在不同时间点，不能仅因判断名称相近就合并。路由指纹、证据时效、冻结报价、权限撤回、日/月原子预占、幂等和未知费用保护仍应保留。

例如，本次讨论的免费生图模型应明确标价 ¥0。供应商实际费用未知（`actual_cny=None`）则不能按零结算。托管任务仍在运行时，撤权、请求取消或失联都不能证明上游已终止，不据此释放预占。模拟回执不能替代可关联本次派发的真实账单。

## 本轮只读排查结论

本轮检查的是本地 `5e8d6fac` 的源码与既有文档，不是实现交付、CI、119 验收、生产验收或人工验收；没有调用真实供应商，没有改运行时代码，也没有删除能力。

- 现有不同生命周期事实已有各自存储和边界；本轮没有证据证明存在多个正式账本或多个正式密钥来源。
- 公共函数在不同入口被复用并组合，存在解释分歧风险，但尚未证明相同输入已经造成真实错误，因此不因抽象上的重复而强行重构。
- [目录定价](../../app/domain/catalog/service.py)允许部分单实例首次文本/生图探测先记录报价再验证能力，直接说明十步不是可靠的固定先后顺序；价格不等于能力证据。
- [路由解析和派发前重查](../../app/domain/routing/service.py)会再次核对启用、证据和路由身份；冻结报价也不等于永久拥有派发资格。
- 本轮未找到可以立即安全删除的专用适配、路由或配置投影。删除仍须先记录原实现、调用方、替代入口、在途回执和回退点，再按[系统简化流程](system-simplification.md)处理。
- 管理展示应优先说明“当前能否用于该用途、阻塞原因和下一步”，而不是承诺请求必然成功；不为此单独建设大规模 UI 或新的候选/报价/验证台账。

## 观察期与重开条件

下一阶段停止扩展这条专项，先使用现有能力完成真实 WordPress 编辑器任务。只有出现以下新证据之一，才重新打开本记录并做最小修复：

- Admin、CLI 与 Runtime 对同一模型和条件给出矛盾结论；
- 接入一个模型需要重复录入密钥、价格或同一规则，且重复维护已成为实际成本；
- 明确的免费模型无法使用，或缺价被错误当成免费；
- 出现重复派发、错误收费、授权撤回失效或真实 WordPress 任务阻塞；
- 能证明旧路径没有消费者、已有替代入口且维护它有实际成本。

重开时先保留一个可复现失败样本，记录现有入口、请求/副作用次数和证据边界；只做能直接消除该失败的最小修改和定向验证。没有新失败证据，不例行重复评测、不扩建抽象平台、不把历史候选测试升级为当前就绪结论。

## 2027-01-02｜模型报价、积分与推广：后续维护原则

本节记录 [PR #1710](https://github.com/npcink/npcink-ai-cloud/pull/1710) 的取舍，不另设计费规范。费率与例外以[积分收费契约](../ai-credit-charge-contract-v1.md)和[成本核算](credit-cost.md)为准；推广规则见[早期用户增长](early-user-growth.md)。

### 分清标准报价、用户扣分和厂商实付

- **标准报价**由 Cloud 按供应商连接、模型及能力维护，使用有依据的人民币单价，不凭感觉给不同模型套一个均价。文本区分输入、输出与缓存；已知缓存价应填写，留空不是免费。新增模型、厂商明显调价或对账出现持续偏差时复核，不为每次限时折扣实现分时规则。预算按保守报价保护，预占不是账单。
- **普通模型扣分**：自购 1 元换 100 积分。按运行汇总有可信用量及报价依据的可收费人民币金额，乘 1.30 × 100，向上取到 0.01 积分。后续回执只扣累计差额，零差额仍留证据。不再叠加普通受理、Token 或工具次数费。准入估计不是成交价；缺价、用量未知和明确零价不能混用，旧流水不追改。非模型媒体处理、独立托管签收、维护与故障豁免沿用各自边界。
- **经营成本**以供应商实际账单为准，先按月人工对照同一渠道与周期，不把标准核算额当实付，不承诺按厂商逐笔实扣加价。30% 加价不等于 30% 毛利率。套餐、赠分和自购分开看；推广通过已有赠分预算控制，不改变扣费公式。只有自然用户的复用、成本或对账偏差证明有必要，才调整套餐或增加自动化。

### 什么时候停止开发

遵循 [Toolbox 的 AI 产品核心开发原则](https://github.com/npcink/npcink-workflow-toolbox/blob/master/docs/development-workflow.md#ai-产品核心开发原则)。在计费领域落实 80/20：复用现有连接、计量、账本和只读查询，不建第二套钱包、费率表或分析后台。先看用户能否以更少步骤、等待和费用完成任务，让更强的模型直接改善结果，不凭个别样例增加固定流程。已有证据足够就停；出现可复现阻塞、错误扣款或相关契约变更，再做最小修复和定向验证。权限、隐私、资金、数据完整性、幂等和回退不打折。

### 交付与恢复

- 复用 [2026-12-24 编辑器记录](wordpress-ai-current-evidence-matrix-2026-12-24.md)的两笔独立金额，在整合候选的临时 SQLite 账本复算：标题 ¥0.00159512 → 0.21 分，摘要 ¥0.004078 → 0.54 分，共 0.75 分。连同在途重放、累计取整、分摊及退款共 16 项通过。没有重发付费请求，不能推断当前生产实扣或人工采纳。
- 计费提交 `78d1e52db` 已包含在 PR 头 `681022e04`，与开发主线压缩合并提交 `a35706299` 的文件树一致（比较 PR 头与合并提交）。本机恢复点为 `refs/archive/20270102/credit-hundredths-1710` 和 `refs/archive/20270102/managed-daily-credit-1710`。独立计费工作树已移除；整合目录 `agent-account119` 仍在跟踪主线 CI，待负责人退出并核对依赖后释放。不代表已部署到 119 或生产。

## 2027-01-01｜WordPress AI profile 现状复核与下一步决定

本节是对当前本地工作树和历史文档的只读复核记录，不代表已合并到主线、119 验收、生产部署或人工验收。复核基线为本地 `HEAD=5e8d6fac7`；工作树当时落后 `origin/master` 40 个提交，并存在其他未提交/未跟踪文件。本节不修改或清理这些工作。

### 复核结论

历史上已经退役的模型档位是：

```text
text.economy
text.balanced
text.quality
text.free-gpt55
```

它们不应恢复为新的 Admin 选项、运行配置或候选模型链。当前代码保留这些 ID 仅用于旧请求识别/拒绝兼容，不把它们视为活跃产品能力。

当前五个 profile 不是五套模型，而是一个模型候选源和若干调用契约：

| Profile | 当前事实 | 决定 |
| --- | --- | --- |
| `wp-ai.short-text` | WordPress 文本模型链的唯一候选来源 | 保留 |
| `vision.ai` | 视觉输入、Alt Text、媒体识别及视觉证据边界 | 保留 |
| `text.ai` | Toolbox 等内部调用方的 hosted text 契约 | 暂时保留，不作为模型候选所有者 |
| `wp-ai.editorial` | 编辑审阅/文章审阅任务契约 | 暂时保留，进入合并评估 |
| `wp-ai.classification` | 分类、Editorial Notes 和结构化结果契约 | 暂时保留，进入合并评估 |

`runtime_candidate_source_profile_id()` 已将 `wp-ai.editorial`、`wp-ai.classification`、`text.ai` 和 `vision.ai` 的模型候选解析到 `wp-ai.short-text`。因此当前没有证据表明这五个 profile 仍各自维护一套正式文本模型链；剩余问题主要是契约数量和解释成本，而不是重复选模链。

### 内部依赖和证据边界

- Toolbox 当前源码和测试仍显式发送 `profile_id=text.ai`，包括 hosted AI service、Smart Ask、Editor Body FAQ 及多个只读 insight bridge；不能仅因没有真实用户就直接删除该调用契约。
- Cloud 的文章审阅身份仍使用 `wp-ai.editorial`，视觉上下文证据仍使用 `vision.ai`，分类/Editorial Notes 仍有 `wp-ai.classification` 的运行和测试契约。
- Cloud、Addon、Toolbox 的现有测试和 119 契约测试仍引用上述 ID。测试引用不是生产用户证据，但证明当前内部替换尚未完成。
- 本次复核没有证明 `wp-ai.editorial` 和 `wp-ai.classification` 可以安全合并；合并前仍须证明输出结构、权限、错误分类、计量、审阅和 WordPress 写入边界都有明确替代。
- 当前 Provider 适配层支持 `default_reasoning_effort`，但尚未形成经过真实任务证据验证的逐任务内部策略。模型能返回 HTTP 200、目录可见或探测通过，均不等于标题、摘要、分类或对话质量合格。

### 产品和工程决定

1. 用户不看到模型、思考强度或快速/平衡/深度档位；用户只使用 WordPress 的任务入口。
2. Cloud 继续保留一个统一的文本候选源 `wp-ai.short-text`，不为标题、摘要、分类、Smart Ask 重新建设独立模型链。
3. `vision.ai` 保留为独立视觉执行边界，`text.ai` 保留为 Toolbox 兼容调用契约；二者都不是用户可选模型档位。
4. `wp-ai.editorial` 和 `wp-ai.classification` 暂不删除，先完成真实调用方和替代边界盘点，再决定是否替换到统一 Text 契约下的任务字段/输出策略。
5. DeepSeek Flash 可以作为开发期 Text model candidate，但先使用同一条 Text model chain 做标题、摘要、分类和 Smart Ask 的受控任务验证；不因模型名称或单次成功就切换默认或扩大路由。
6. 不新增通用模型路由平台、用户模型选择器、自动质量路由或新的产品档位。只有真实失败证据证明某任务需要不同参数，才在现有任务契约/Provider 适配边界内增加最小内部策略。

### 下一步

下一步不是删除 profile，而是做一次最小的合并可行性盘点：

1. 排除历史文档、测试夹具和构建产物，列出 `wp-ai.editorial`、`wp-ai.classification`、`text.ai`、`vision.ai` 的实际运行调用方；
2. 为每个调用方记录输入输出契约、权限、工具、计量、失败分类、WordPress 写入边界和替代入口；
3. 先对 `wp-ai.editorial` 与 `wp-ai.classification` 判断能否替换到 `wp-ai.short-text` 的任务字段/输出策略；
4. 单独保留 `text.ai` 的 Toolbox 交接和 `vision.ai` 的视觉证据边界，除非出现已验证的替代契约；
5. 替换若有明确收益，再按“先归档、再替换、后验证”提交最小变更；若没有真实重复维护或运行阻塞，停止扩展，不为减少 ID 数量而删除契约。

本节的结论是开发期内部取舍，不代表任何生产启用、Provider 付费调用、模型默认切换或跨仓发布授权。

### 第一轮实际调用方盘点（只读）

按源代码排除 `tests/`、`docs/`、`build/`、`output/` 和 Python 缓存后，当前仍能确认的直接调用如下：

- `text.ai`：Toolbox 的 `Provider_Hosted_AI_Service.php`、`Smart_Ask.php`、`Editor_Body_FAQ.php`、`Smart_Ask_Evidence.php` 及多个只读 insight bridge 仍直接写入该调用身份；Addon 的通用请求守卫也接受并默认处理该 hosted text 契约。
- `wp-ai.editorial`：Addon 的文章审阅请求规范化明确生成该 profile；Cloud 的 `app/domain/article_review/identity.py` 也把它作为文章审阅身份。它不是模型候选所有者，而是独立的文章审阅请求、PII、no-store、超时和禁止 fallback 边界。
- `vision.ai`：Addon 的视觉运行客户端、Alt Text handoff 和请求守卫，以及 Cloud 的 `image_context_evidence` 契约仍直接使用该 profile。它需要独立的视觉能力证据和数据边界，不能按普通文本 profile 删除。
- `wp-ai.classification`：当前源码没有找到与 `text.ai` 同等数量的跨仓硬编码调用方；但 Addon 的 WordPress AI Text Model 仍把 `ai/editorial-notes` 识别为独立的 `editorial_notes` 任务，Cloud 的 profile 规格和运行/能力就绪测试仍保留 `wp-ai.classification`。因此它是最适合继续做合并可行性验证的对象，但尚未证明可以删除。

本轮盘点没有找到“删除 profile 即可减少一套模型调用”的证据；找到的是调用契约仍在使用、候选模型已经共享。下一步应先验证 `wp-ai.classification` 是否能在不丢失结构化输出、权限、计量和失败边界的情况下替换到统一 Text 契约；不能把减少 ID 数量当成目标。

## 2027-01-01｜内部开发期统一命名与一次性契约替换计划

### 决定

当前没有真实用户和外部 profile 兼容承诺。为降低跨仓开发和维护成本，不再为旧 profile 建立长期兼容层，不逐个调用方长期保留旧名称，不把调用方名称、模型候选来源和 WordPress 任务混在同一个 `profile_id` 中。

目标是把现有五个名称收敛为两个模型配置概念、两个运行边界和一个任务字段：

```text
模型配置：
    cloud.text-model-source
    cloud.image-generation-model

运行边界：
    cloud.text-runtime
    cloud.vision-runtime

任务字段：
    task=text_generation
    task=content_summary
    task=content_rewrite
    task=editorial_notes
    task=article_review
    task=workspace_readonly
    task=smart_ask
```

### 旧名称的处理

| 旧名称 | 目标处理 |
| --- | --- |
| `wp-ai.short-text` | 一次性替换为 `cloud.text-model-source`；它是文本任务的候选来源，不再称为 short text |
| `vision.ai` | 一次性替换为 `cloud.vision-runtime`；保留独立视觉输入、证据、数据分类和费用边界 |
| `text.ai` | 一次性替换为 `cloud.text-runtime`；不再把 Toolbox 或任何单一调用方写入名称 |
| `wp-ai.editorial` | 移除 profile 身份，文章审阅改由 `cloud.text-runtime + task=article_review` 表达 |
| `wp-ai.classification` | 移除 profile 身份，Editorial Notes/分类改由 `cloud.text-runtime + task=editorial_notes` 或明确分类任务表达 |

这不是删除标题、摘要、分类、文章审阅或 Smart Ask 功能，而是删除重复的 profile 层。`ability_name`、`task`、输入输出 schema、权限、数据分类、计量、失败处理和 WordPress 写入边界继续保留在各自任务契约中。

### 替换边界

- 替换范围包含 Cloud、Cloud Addon、Workflow Toolbox、相关测试、smoke、Admin 配置投影、运行统计和文档。
- 旧名称替换完成后直接拒绝，不做长期自动别名或隐式 fallback；这样遗漏的内部调用方会立即暴露。
- 替换前必须保存当前 Git 恢复点；不得覆盖其他工作树、未提交修改或未跟踪文件。
- 替换不改变 WordPress 的任务语义、提示词、审阅、确认和最终写入责任。
- 替换不改变模型候选链数量：文本仍只有一个 `cloud.text-model-source`，视觉保持独立的 `cloud.vision-runtime` 候选链和能力证据。
- 替换不新增模型、Provider、自动质量路由、用户模型选择器或 reasoning effort 用户设置。

### 一次性验证场景

跨仓替换完成后，按实际入口验证以下任务：

1. WordPress 标题、摘要、普通文本生成和改写；
2. WordPress Editorial Notes、分类/结构化输出；
3. Toolbox 文章审阅；
4. Toolbox Smart Ask 和现有 hosted text 调用；
5. Alt Text、视觉理解和 image context evidence；
6. 旧 profile ID 的明确拒绝；
7. 每个任务的实际模型、任务字段、reasoning 参数、运行回执、用量和失败状态。

验证必须区分 Cloud 本地、跨仓联调、119 candidate、119 accepted、生产和人工验收；本计划本身不授权付费 Provider 调用、119 变更或生产发布。

### 退出和回退

- 发现任何任务的权限、数据分类、结构化校验、计量、失败分类或 WordPress 写入边界无法由 `task` 和现有请求契约完整表达时，停止删除该任务 profile，保留其独立契约并记录原因。
- 一次性替换前保存恢复点；失败时回退本次跨仓提交，不通过长期双写、自动回退或隐藏旧入口掩盖问题。
- 替换后若没有真实运行阻塞，仅因旧名称看起来不熟悉不得再次扩建 profile；新增模型时重新验证任务策略和 Provider 参数映射即可。
