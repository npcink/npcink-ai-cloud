# Phase 1 Scope (Cloud)

Status: active product-focus pointer for agents.

## Internal runtime slimming direction (2026-12-21)

Status: approved planning direction; see the [batch record](../paused-capabilities/README.md) for implementation status.

This repository is still in internal development and has no external user
compatibility commitment. Paused specialist, Operations Advisor, nightly/site
operations, article audio, media batch and media governance implementations may
be removed after controlled cross-repository caller verification. Preserve only
shared primitives needed by active runtime paths and document the removed
designs for future AI reference.

The cleanup does not expand Phase 1. It narrows Cloud to generic hosted model
execution, Provider/model access, usage/entitlement evidence and bounded
operator/customer projections. WordPress AI / Ability remains responsible for
editor task semantics, review and final WordPress writes. The Phase 1 title and
summary focus therefore evaluates the usefulness of the existing WordPress
editor loop and the hosted Connector/runtime seam; it does not make those
editor tasks Npcink-owned features. The existing official WordPress AI Provider path, where the site owner supplies
a Provider connection such as DeepSeek, is the comparison path. Compare it with
Cloud hosting; do not build a second local Connector or duplicate the editor. See the [Cloud
Runtime Ownership](cloud-runtime-ownership-v1.md), [API Namespace](cloud-api-namespace-v1.md)
and [slimming inventory](cloud-runtime-slimming-inventory-2026-12-21.md).

## Value-first development decision (2026-10-27)

Status: operator-approved development priority and expansion freeze, confirmed
on 2026-10-27 (Asia/Shanghai). This section is the maintained scope list for
this decision; related standards link here instead of maintaining parallel lists.
It schedules no production operation, Provider call, site restart or feature
availability change.

### 判断依据与当前问题

核心目标是让 WordPress 编辑者更省事地得到准确、值得保留的内容。以
“节省时间减去等待、核对返工、配置维护负担及使用成本”作定性判断；
它不是把不同单位直接相减的财务公式。功能数、测试数和后台完整度不能
代替这个结果。

当前主要矛盾是功能与工程体系扩张超过真实编辑价值的验证进度，属于阶段
和资源分配问题。保留 Cloud 托管运行与 WordPress 审阅写入的核心方向，
先收缩新增开发范围，再由真实任务中的问题决定下一项投入。

评估新增入口前，先说清现有路径卡在哪一步，以及新方案能减少哪些查找、
抄录或核对工作。区分注册、入口可见、对象授权与实际执行；不能用工具
数量代替任务完成证据。没有具体障碍时不新增一轮专项验证，既有安全和
交付门禁照常执行。参见[历史案例](../history/engineering/2026/task-first-review-2026-12-20.md)。

| 当前问题 | 已知事实与证据边界 | 开发处理 |
| --- | --- | --- |
| 用户价值尚未充分证明 | 2026-10-27 收尾已有调用、显式保存、用量和反馈闭环证据；自动化接受与少量样例不能证明真实编辑者省时、留存或付费意愿，也不能据此断言项目没有真实用户。 | 优先复用自然编辑任务和既有观察渠道；不为凑样本制造模型调用。 |
| 输出质量仍有风险 | 2026-10-27 的本地 Ollama 中文改写样例把“好像无法保存”加强为确定故障；此前标题样例也出现语义偏移。这是有限样本的代理审阅，不是全模型质量结论或人工采纳。 | 检查事实、原意、不确定性及修改负担；保留审阅后采用，不在 Cloud 接管 WordPress 提示词。 |
| 产品选择过宽 | 编辑、素材成稿、内链、图片、知识库和外部客户端治理并存；存在实现不等于本阶段应继续扩展。标题、摘要和改写还是 WordPress 官方 AI 的编辑任务，不是 Npcink 自有编辑器功能。 | 近期只观察现有 WordPress 入口中的真实任务完成、托管 Connector/runtime 可靠性和采用负担；选中文本改写不单独排期。保留其他已有通用能力及必要维护。 |
| 后台维护面偏大 | 多类配置、观测、质量和经营页面增加持续维护成本。 | 修复阻断操作、误导信息和实际排障缺口；没有明确阻断的跨页排版与美化不排期。 |
| 交付批次容易膨胀 | 供应商、导航、预算、文案、截图和镜像维护进入同批收尾会扩大审查面；安全门禁与真实缺陷修复仍是必要工作。 | 按一个用户问题或一个风险拆分后续批次；选择检查范围，保留强制 CI 门禁。 |
| 商业假设需要对齐 | 历史试用 H3 成本判据引用过每月 CNY 50–70 的价格假设；现行 Plus/Pro 默认价为 CNY 15/29。这个差异本身不证明盈利或亏损。 | 使用现行价格和真实成本解释利润空间；历史 H1/H2/H3 仍由操作者裁决，AI 不擅改判据或价格。 |

### 继续投入与维护

1. 连接、生成、取消、重试、故障恢复、审阅和显式保存的可靠性。
2. 标题、摘要的语义与事实保留，减少人工核对返工。改写按下文的 WordPress 复用决定处理。
3. 最少的运行成功/错误、实际模型、用量/费用和采用保存证据；未知费用
   保持未知，保留预算、幂等、租户隔离、隐私和写入边界。
4. 已有商业、检索、图片/ALT、历史读取、备份恢复、保留清理与必要支持的
   正常运行。安全、数据正确性和核心路径阻断不因扩张冻结而搁置。

### Cloud 托管价值盘点（2026-12-27）

WordPress 官方 AI 已提供站点管理员自配 Provider 的连接入口，例如由站点
管理员自行配置 DeepSeek。Npcink Cloud 不因“也能调用 DeepSeek”而形成独有
价值；标题、摘要、翻译和改写只是比较两条执行路径时的中性任务样本。

当前只保留以下产品判断边界：

| 能力 | 当前归属与证据判断 | Phase 1 处置 |
| --- | --- | --- |
| 官方 AI 编辑器、任务语义、提示词、审阅和最终保存 | WordPress 官方 AI 已拥有；Addon/Cloud 的历史闭环已证明 Cloud 能接入，但不拥有这些功能 | 不重复建设，不把编辑器按钮当作 Npcink 功能 |
| DeepSeek 或其他模型的单次调用 | 官方 Provider 和 Cloud 都可以完成；已有 Cloud→Addon→Runtime→Provider 联调证据 | 不以模型调用本身作为 Cloud 卖点 |
| 站点授权、用户/站点关系、权益和额度 | Cloud 当前实现与运行契约负责；已有连接、entitlement 和运行边界 | 保留并维护，除非出现真实授权或额度阻断 |
| 收费、积分、用量和费用证据 | Cloud 有商业、usage 和 provider-call 记录；已有历史调用费用对账，但不等于用户愿意付费 | 保留事实记录；不为制造样本新增付费调用 |
| 运行状态、错误回执、幂等和支持诊断 | Cloud/Addon 有 `run_id`、结果读取、失败和回执边界；已有联调证据 | 保留核心路径，修复真实阻断 |
| 多站点统一管理 | 属于 Cloud 的潜在托管价值，但当前文档不能单独证明用户因此受益 | 停止扩展，等具体多站点问题或真实需求 |
| Site Knowledge | Cloud 有运行、容量和预算契约；已有技术证据，不等于用户价值已证明 | 只维护现有范围，出现任务阻断再重评 |
| 新编辑器按钮、第二套 Provider 管理或生成测试页面 | 与官方 AI 或 Addon 已移除的重复入口重叠 | 明确不建设 |

因此，Cloud Phase 1 的产品问题是“托管授权、收费、用量、回执和站点知识
是否构成相对官方自配 Provider 的明确增量”，不是“Cloud 能否生成标题、摘要
或改写”。没有具体用户阻塞时，不新增官方 Provider 并存测试、Ollama 联通
测试或编辑器专项验收。

### 冻结新增开发的清单

下表冻结新增范围，不停用已存在的服务、不删除代码或历史记录，也不把
修复既有安全/正确性缺陷算作功能扩张。现有运行暂停另按下文
[Paused (do not expand)](#paused-do-not-expand) 的所属契约执行。

| 方向 | 当前冻结的新增范围 | 重新评估的实际触发 |
| --- | --- | --- |
| 外部 AI 客户端与跨平台生态 | OpenClaw/其他客户端的新渠道、新执行类型、模板/站点操作扩展，以及第二 CMS。 | 具体、重复的真实客户端需求，或既有客户端路径的阻断；审批与权限防线继续维护。 |
| Toolbox 工作流 | 新工具家族、通用自动化编排和批量操作入口。 | 核心任务已有重复使用，用户自然提出相邻需求，且现有能力不能满足。 |
| 自动质量路由 | 按采纳率自动换模型、改提示词或调整候选顺序，以及自动评估调度。 | 可靠、可排除夹具的自然样本和明确产品决策；继续遵守既有质量门槛与手动分析契约，达到样本阈值不自动授权写入。 |
| 大型模型测试平台 | 排行榜、批量跑分、无需求的全供应商适配和自动择优。 | 现有显式单模型诊断不能回答一个具体采购或故障问题。账户目录真实性、参考新鲜度和已有适配缺陷仍需维护。 |
| 知识库高级扩展 | 新向量后端、无实证的复杂排序实验及更多数据类型；PDF/视频继续延期。 | 当前文字/图片检索存在可复现、影响任务完成的问题；优先修现有路径。 |
| 观测与分析平台 | 新大屏、自动缺陷排名、外部 Trace 扩张、通用分析平台和新增自动分析调度。 | 既有运行记录、元数据反馈和简单查询无法支持具名决策。 |
| 商业扩张 | 新套餐体系、营销增长、客户通知扩张和复杂经营分析。 | 真实购买、续费或支持需求形成具体缺口，并单独安排范围；现有销售与共享试用授权保留。 |
| 工程平台与外观扩张 | 新并行调度体系、通用注册中心、无实际痛点的重构和全站反复美化。手机/平板继续不纳入当前开发验收。 | 可测量的瓶颈或反复阻断；优先复用现有工具及 PC 选择检查规则。 |

管理后台及相邻 Portal 工作立项前，按
[2026-12-02 管理后台精简与冻结原则](../admin-feature-trim-decision-2026-12-02.md)
核对停止扩张的范围、要保留的入口和接口、以及重审条件。没有具体操作阻断，不为
合并观测入口或低频美化排期；内部 API 没有管理页，不是补控制台或退役的理由。
现有运行暂停仍由各自契约管理，必要的安全、正确性和兼容性维护照常进行。

已有多仓职责边界继续保留；本决定不安排合仓、重写七仓、建立新的暂停
控制台或另造规范体系。涉及 Addon、Toolbox、Core、Adapter、Toolkit、Eval
的实施仍由其所属仓库按当前契约与授权交付；本次文档记录不声称已修改
这些仓库或其安装包。

### 恢复与停止条件

- 编辑经验个性化专项已按 [2026-11-24 研究收尾](../history/engineering/2026/editor-experience-research-closeout-2026-11-24.md)
  暂停；同一编辑者在不同真实任务中重复做相同的个人风格纠正时，才重新评估。
  基础事实保真和本次要求遵从仍由编辑器质量主线处理。
- 恢复前说明具名用户问题、实际证据、现有最小路径为何不足、预期改变的
  决策及停止条件。没有新线索的历史追索、清零待办和单纯“还能完善”不
  构成新增开发理由。
- 触发条件只是重新评估入口。须在所属仓库明确本批范围并经过审核；
  既有暂停能力的恢复仍需其契约要求的源变更与当前消费者验证。
- 不把技术闭环、一次 CI 全绿或一个阶段标签当作全量推进旧台账的许可。
  安全与正确性缺陷优先；其余依据自然使用中的阻断和重复困惑排序。
- 既有 Plus/Pro 月包、按量购买积分和共享 14 天试用继续按
  [商业例外契约](commercial-development-next-stage-v1.md) 运作，三人 Free
  验证不成为销售准入门槛。生产、真实交易、付费观察调用和暂停站点恢复
  的授权边界不变。
- 模型质量、响应速度或成本一旦成为真实任务的主要瓶颈，先修该瓶颈；
  不机械坚持美化、扩功能或补报表的旧顺序。

## In scope

- Make the normal WordPress editor assist path usable and comfortable:
  title / excerpt / summary / translation / slug / ALT and related general
  runtime through official WordPress AI + Cloud Addon + Cloud runtime.
- Collect bounded Outcome / feedback evidence (no prompts or article bodies in
  telemetry). See
  [early-product-validation-and-minimal-telemetry-standard-v1.md](../early-product-validation-and-minimal-telemetry-standard-v1.md).
- Keep ordinary blog users simple; SEO users get stronger **general** editorial
  help in this phase — not the paused SEO/AEO/GEO specialist pack.

For native text features, use the existing WordPress Connectors entry and move
from per-feature mappings to one bounded text operation, as recorded in
[ADR-061](../decisions/061-wordpress-ai-capability-level-connector.md). The
local Addon replaces its native per-feature path; it does not enable paused
features, retire the shared registered-task API or authorize a release.

**2026-12-09 专题验收口径：** WordPress 官方 AI 连接器本轮只验收模型
调用是否可用：正常授权，所需能力在官方入口可用，Cloud 调用真实模型，且
WordPress 能解析并显示或按原生流程使用结果。按能力抽样，同走通用文本能力
的按钮不逐个重复验收。不评估稿件是否采用、修改量或编辑耗时，不要求编辑者
审阅历史稿件样本。这是连接器开发验收口径，不改写上面的总体范围、已有暂停
或发版规则。操作与证据见[连接契约](../wordpress-ai-standard-text-connector-contract-v1.md#execution-and-verification)。

## WordPress Content Resizing

操作者于 2026-12-08 确认：现阶段不重复开发，保留以后复用的选项。

- WordPress 官方 AI 插件的[「内容改写长度」（Content Resizing）](https://github.com/WordPress/ai/blob/develop/docs/experiments/content-resizing.md)是按需开启的实验功能：可缩短、扩展或改写选中的段落区块，需要支持文本生成的 AI 连接器。这里的“选中”指选中段落区块，不等于支持段落内任意划选的文字。
- 不列入当前开发或专项验收。Cloud、Addon 和 Toolbox 不另建改写入口，不复制上游逻辑。保留已有通用文本能力与兼容性维护；上游提供 `ai/content-resizing` 不代表 Npcink 接入链路已支持或验收该能力。
- 以后遇到实际需求，先在目标站点验证官方插件和现有连接器能否完成任务。只有确认现有路径存在具体接入或兼容缺口，才评估最小适配。编辑入口、审阅和保存仍由 WordPress 负责，Cloud 只负责托管执行。

## Site Knowledge source scope

The operator decision on 2026-10-25 limits current Site Knowledge work to
text and images. PDF and video support is explicitly deferred, not delivered;
this supersedes the earlier same-day selection of PDF page text and existing
video captions. Reserved source types or empty usage buckets do not enable
those capabilities.

Preserve the existing extension seams while developing text/image behavior;
follow the [runtime contract's extension discipline](../site-knowledge-runtime-contract-v1.md#current-scope-and-extension-discipline).
Do not build PDF/video producers, extraction, indexing or Quiet/usage features
in this stage. Reopening them needs a new explicit scope decision.

## Audience split

| Audience | Phase 1 meaning |
| --- | --- |
| Ordinary blog | One-click / low-friction generate → review → save |
| SEO-oriented | More control within general tasks; dedicated specialist paths retired |

## Paused (do not expand)

Link, do not re-list every ability marker here:

- [reversible-feature-pauses-v1.md](../reversible-feature-pauses-v1.md)
- [seo-specialist-pause-v1.md](../seo-specialist-pause-v1.md)

Nightly/site operations, audio and advanced media remain paused. The Advisor
and dedicated specialist paths are retired in the internal candidate. See the
[archive](../paused-capabilities/README.md) before considering any restoration.

## Out of scope for Phase 1

- Second CMS platforms (Typecho / Hexo / Astro) and broad multi-platform runtime
- Broad Admin governance / alert-ranking unrelated to demonstrated operator needs
- Production Deploy without explicit human authorization
- Manufacturing paid Provider traffic only for dashboards

## Commercial development alongside Phase 1

Commercial expansion remains frozen outside the bounded existing-sales and
shared-trial exception in
[commercial-development-next-stage-v1.md](commercial-development-next-stage-v1.md).
Customer notification and broad Admin expansion remain deferred outside the
[operator-authorized 2026-11-03 manual service-notice scope](../customer-service-notifications-v1.md). This exception
neither completes the editor loop nor authorizes production sales activation,
real transactions, or specialist restoration.

The operator approved all eligible normal accounts for existing Plus/Pro
monthly purchases, credits by quantity, and the shared 14-day Plus/Pro trial. The
three-user Free validation proceeds independently and is not an access gate.
Keep current pricing, shared trial limits and the separate production gate.

## Loop checklist

[wordpress-ai-loop-verification-checklist-2026-09-22.md](../wordpress-ai-loop-verification-checklist-2026-09-22.md)
