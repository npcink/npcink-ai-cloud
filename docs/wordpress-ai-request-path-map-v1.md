# WordPress AI 请求链路地图（含代码位置）

Status: current
Owner: Cloud connector integration
Authority: [入口与反馈边界](current-wordpress-ai-entry-to-feedback-flow-v1.md)

链路图 2026-12-15 按本地 Cloud 与 Addon `5fdbf93` 复核；修改取舍和反例查
[Runtime 维护记录](engineering/runtime-simplification.md)与[供应商维护记录](engineering/provider-simplification.md)。

本文只做一件事：把「用户在编辑器点一下 AI 按钮，到结果回来、采用行为再回流」这条跨仓库链路
画成一张可对照代码位置的地图。**目前标准文本可生成不等于有采用记录**，见第 ⑬ 步。

权威边界与所有权定义不在本文，而在
[WordPress AI 入口到反馈闭环](current-wordpress-ai-entry-to-feedback-flow-v1.md)；
运行时证据一律以实际运行记录为准，本文不构成验收结论，也不替代该文档的历史核对记录。

## 一句话总览

**先看谁提供模型，再看请求经过哪里。** 官方 AI 负责编辑任务，WordPress AI Client 选择模型。Addon 注册的是一个可选 Provider，不是所有 AI 的必经网关。下面的时序只描述选中 Npcink 的情况；生成、采用、保存和反馈要分别取证。

## AI 接入取舍与验证（2026-12-24）

| 用户场景 | 请求和费用归属 | 后续开发取舍 |
| --- | --- | --- |
| 没有模型密钥，希望连接一次就能用 | Portal 一次性授权码换取站点签名凭据（Addon `class-cloud-settings-actions.php`）。每次托管推理仍由 Cloud 校验权益、调用供应商、计量。 | 复用官方 Connectors 与现有站点授权。不向站点下发供应商主密钥。 |
| 站点已自行连接其他模型 | 支持该模型的官方功能可直接使用对应 Connector；纯直连推理不走 Npcink Runtime，不应扣 Npcink 积分。数据交给所选服务，不等于留在本机。 | 不重建密钥和模型设置页，不把已连接当成允许转发正文或改换付费方。 |
| Toolbox 通用文本任务 | 先查官方能力是否能完成，再查 AI Client 能否保留调用身份、数据外发、费用和结果契约。**当前 FAQ 和文章排版仍走 Addon 专用入口。** | 不为试点长期双跑；不能等价替代时保留原路，不自动换供应商。 |
| 需要托管检索、联网搜索、图片服务等 | 这些服务仍按各自 Cloud 契约授权与计费。自带模型不授予检索权限，检索授权也不允许把结果转发给其他模型。 | 知识库、索引、账本和运行回执沿用各自唯一来源；WordPress 保留权限、审阅和最终写入。 |

**不开发 Cloud 临时票据直连。** 站点签名凭据只供 Cloud 验证，不能替代供应商授权。仅在目标供应商原生支持受限、可撤销的委托凭据和可信用量核对，且有实际成本或延迟问题时重评；需先解决重放、并发额度和失败结算。不要新增临时密钥平台、第二套账本或跨供应商自动重试。

### 先读这些证据，再决定是否改代码

以下为当日核对，不是当前部署清单。生成、展示与采纳的区别见[证据快照](engineering/wordpress-ai-current-evidence-matrix-2026-12-24.md)。

- **基线与证据范围。** Cloud `4a8a72e5`；本机从 Addon `cc1ec80`、Toolbox `7470d173` 导出干净源码运行离线测试，插件目录须保留完整仓库名。119 只读核对 WordPress 7.2、AI 1.6.0、Addon 0.4.5、Toolbox 0.6.0；版本号不证明部署了上述提交。先查 [ADR-061](decisions/061-wordpress-ai-capability-level-connector.md)、[标准文本验收与旧映射](wordpress-ai-standard-text-connector-contract-v1.md)、Addon `docs/wordpress-ai-acceptance-standard-v1.md` 和 Toolbox `docs/editor-body-faq-v1.md`，不重跑历史全量案例或旧环境。
- **P0/P1：区分显式选择与默认排序。** 119 官方 `Abstract_Ability::set_provider_model_preference()` 在功能配置指定供应商和模型时用 `using_model()`，仅供应商时用 `using_provider()` 约束候选；Core `ModelResolver::resolve()` 处理显式模型和供应商限制。官方 `helpers.php` 即使无人指定也提供非空默认列表。Addon 的三个过滤器在相应能力可用时把 Cloud 放在候选首位；未验证或禁用时不改列表。不能把非空列表当成用户选择，也不能把默认排序当成执行失败后重试。现无覆盖显式选择的失败证据，保留原行为，不新增路由器。此结论只适用于上述调用路径。
- **正文 FAQ 是 Toolbox 功能，不是官方 AI 的选模样本。** Toolbox 负责提问、正文提取、证据校验、预览与插入。Addon 负责传输，Cloud 提供共享文本推理。用户选择官方功能的模型，不等于允许把 FAQ 正文发往该模型。Toolbox `7470d173` 的 FAQ 离线夹具移除 Addon 函数、保留 AI Client 入口桩后，合法请求返回 `npcink_toolbox_faq_unavailable`（503），模型提交 0 次。此结论限该入口，不代表整个插件不可用。
- **不排期迁移。** 改用 AI Client 的潜在收益是让已经配好其他模型的站长少装 Addon、少做一次 Cloud 连接，不是让 Toolbox 自带模型。当前没有该需求的实际受阻案例，也没有独立 FAQ 云服务可删。`Provider_Hosted_AI_Service.php` 仍共用 `npcink_cloud_addon_execute_toolbox_content_support_runtime`。保留现有单一路径，不以统一接口为由改造 FAQ 或排版。
- **历史反例与重开条件。** `Editor_Body_FAQ::request()` 的 `npcink-toolbox/ai-content-support` 是载荷标识，不是官方 `ai/*` 上下文。Addon `tests/behavior-wordpress-ai-standard-text.php` 临时加入该标识与空上下文，均在 HTTP 前拒绝。不得冒用官方身份或失败转发。只有出现上述真实需求或明确改变产品范围才重评；替代前核对接收方、外发同意、费用、`pii`、`no_store`、零重试、禁止回退、原文证据、编辑权限和在途回执，先归档再切换。

### 本轮离线回归与未验证项

Addon `tests/behavior-wordpress-ai-{connector-registration,connector-runtime,standard-text}.php` 通过：覆盖默认排序、禁用和未验证状态、标准文本及回执恢复。标准文本回执缺失、运行中或结果未保留时不补发第二次 POST；这不是 FAQ 的恢复承诺。Toolbox `tests/editor-body-faq-behavior.php` 和同名 `.mjs` 通过：拒绝请求 0 次提交，正常预览 1 次模拟提交，超时不自动重试；合法空列表区别于无效结果、未完成和失败。勾选不写入，明确添加才插入编辑器，保存或发布仍由作者操作。

119 的 WP-CLI 进程中 `getRegisteredProviderIds()` 仅返回 `npcink-cloud`，没有第二个已注册供应商可做共存实测；注册不代表已配置或调用成功。未改共享配置，未调用真实模型。仅 Cloud、仅其他供应商、两者并存、Cloud 不可用四种配置的端到端选模、实际费用、PC 人工采纳均未验证。获准后只针对受影响场景验证：同一任务记录实际接收方、提交数、供应商尝试、扣费和写入次数；查不到回执不能当作零费用或重发依据。若显式选择被覆盖或请求发往未经授权的服务，先停止并保留脱敏证据。无 CI、部署或生产验收结论。

## 选中 Npcink 后的托管路径

```text
WordPress 编辑器（官方 AI 插件 ai/ai.php 在标题旁画按钮）
        ↓  官方插件显式指定或经默认候选选中 Cloud Provider
Npcink Cloud Addon（连接 / 授权 / 请求适配 / 实现官方 SDK 的 Provider 接口）
        ↓  POST /v1/runtime/execute
Npcink AI Cloud（契约 → 幂等检查 → 路由与授权 → 创建 Run → Provider 执行 → 更新结果）
        ↓  返回建议
WordPress（官方插件展示建议对话框 → 人工修改 → 保存 / 发布）
        ↓  仅已同意监测且满足本地跟踪条件的事件，先核 Addon 版本
Npcink AI Cloud（插件观测、采用反馈和旅程是不同证据）
```

## 分步时序

### ① 用户点「重新生成」

- 按钮由**官方 AI 插件** `ai/ai.php` 画在标题附近，不是 Addon 画的。
- 该插件的设置页是 `options-general.php?page=ai-wp-admin`；
  `ai-wp-admin` 是**页面 slug**，不是插件名。
- AI 入口按使用场景出现，没有固定的全局 AI 面板。

### ② 官方插件询问「用哪个 AI Provider」

Addon 通过 WordPress 过滤器回答，代码在
`npcink-cloud-addon/includes/class-cloud-wordpress-ai-connector.php`：

| 过滤器 | 作用 |
| --- | --- |
| `wpai_has_ai_credentials` | 声明 Cloud 侧有可用凭据 |
| `wpai_preferred_text_models` | 文本任务用哪些模型 |
| `wpai_preferred_vision_models` | 视觉任务 |
| `wpai_preferred_image_models` | 图片任务 |
| `wpai_generated_image_filename` | 生成图片的文件名 |

效果：**Cloud 成为官方插件可选的 Provider 之一**，官方插件的请求落点因此改变。

### ③ Addon 实现官方 SDK 的 Provider 接口

注册与执行不在同一文件。以下路径均相对 Addon `includes/`：

- 标准文本：`class-cloud-wordpress-ai-text-model.php` 的 `generateTextResult` 读取已授权 Ability 上下文，发送 `text_generation`；`ai/editorial-notes` 另走注册任务投影。不要为标题、摘要再建 Cloud 分派表。
- ALT：`class-cloud-wordpress-ai-vision-text-model.php` 的 `generateTextResult` → `Npcink_Cloud_WordPress_AI_Alt_Text_Handoff::dispatch`。图片另查 `class-cloud-wordpress-ai-image-model.php` 的 `generateImageResult`，编辑仍受 Cloud 暂停约束。

### ④ Addon 调 Cloud

标准文本新请求走 `execute_with_receipt_recovery` → `bootstrap.php` 的 `npcink_cloud_addon_execute_wordpress_ai_connector_runtime` → `class-cloud-runtime-client.php` 的 `execute_wordpress_ai_connector_runtime` → `normalize_wordpress_ai_connector_request` → 签名 **`POST /v1/runtime/execute`**。不是同文件的通用 `execute_runtime`。

若匹配到待核回执，`recover_text_result` 按原幂等键只读查找，成功后再查结果。找不到回执不授权二次派发；不是并发锁，也不覆盖本地暂存失效后的新操作。

用 `run_id` 串联运行记录、调用与用量。请求可以带 `profile_id`，但对 Connector 文本请求，
Cloud 根据 `input.operation_contract.task` 映射画像；不能据请求中的 `text.balanced` 判断实际选模。

### ⑤ Cloud 认证与请求映射

[HTTP 入口](../app/api/routes/runtime.py)的 `execute_runtime` 要求 `runtime:execute` 和幂等键；
`resolve_runtime` 只做预解析，有独立的 `runtime:resolve` 要求。两者均核对认证站点，
`_build_runtime_request` → `_resolve_runtime_fields` 组装 `RuntimeRequest`。外部站点不匹配返回
`auth.site_mismatch`。预解析不是实际执行的必经步骤，不会替后续执行锁定候选。

### ⑥ 按请求类型分派，先查重放

[RuntimeService.execute](../app/domain/runtime/service.py) 先做 `_validate_runtime_ingress`。
专项任务各走原有入口；普通模型走 `_prepare_model_request`。Connector 校验外层与 WordPress
操作契约后，以规范化输入生成[客户端指纹](../app/domain/runtime/run_lifecycle.py)（不传路由策略），核对站点绑定，查 `get_idempotent_replay`。
命中时返回已存结果，不重选模型、不重新消费可能过期的制品。未命中才走下面的步骤。

### ⑦ 路由解析和授权

[任务映射](../app/domain/wordpress_ai_connector/routing_profiles.py) 决定技术画像；
[RoutingService.resolve](../app/domain/routing/service.py) 查可用候选。
`text_generation`（含标题）走 `wp-ai.short-text`。`wp-ai.editorial`、`wp-ai.classification`、
`text.ai`、`vision.ai` 保留各自契约，通过 `runtime_candidate_source_profile_id` 共用短文本候选。
其中 Toolbox Smart Ask 走 `text.ai`，编辑备注走 `wp-ai.classification`，Toolbox 文章审阅走
`wp-ai.editorial`，保留各自的存储与派发契约。共享文本在商业接纳前须通过冻结路线、绑定
人民币报价和日月预算校验；`vision.ai` 不以文本报价获得费用许可。图片生成和编辑仍分属
`wp-ai.image-generation`、`wp-ai.image-editing`。有画像不代表产品入口开放。

`resolve` 与 `execute` 共用 `_resolve_model_route`：固定主备按 `_select_connector_slots`，其余模型可按画像偏好调整已有候选。
`_build_model_policy` 保存候选顺序。执行前还要检查
输入制品、商业授权、批量限制和覆盖后的策略。`enforce_policy_within_execution_contract` 校验覆盖后，对固定槽位禁止同槽重试，仍按策略和错误类型决定是否切备用。`resolve` 的校验和事务顺序不等同于 `execute`。

### ⑧ 创建 Run

[create_durable_run](../app/domain/runtime/run_lifecycle.py) 写 `run_records`。同步初始为 `running`；
整次卸载且后端启用时为 `queued`，加密执行输入、提交后通知队列。Worker 进入 `_execute_existing_run`，
再次检查暂停状态、解码输入并重新核对 Connector 契约与站点。共享托管文本只读取已保存的
候选及报价，缺失即失败；仅其他旧路径允许在确实没有快照时重新解析。

### ⑨ 组装实际模型输入（在文本调用之前）

`_prepare_wordpress_operation_execution_input` 读取所需制品，调用
[WordPressOperationRuntime](../app/domain/wordpress_ai_connector/runtime.py) 的 `build_provider_input`。
`apply_site_knowledge_reference` 仅在任务契约要求事实证据时走对应检索；无足够证据可在文本调用前失败。
不能把普通标题请求当成必然发生了检索，也不能把旧的背景注入标记当成当前验收依据。

### ⑩ Provider 执行

同步和队列都直接进入 [execute_candidate_chain](../app/domain/runtime/provider_execution.py)，
由执行器控制预算、重试、备用及用量记录。查实际 `ProviderCallRecord`，不要把候选数当成调用次数。
外部服务查[适配器注册](../app/adapters/providers/registry.py)，历史 vLLM / OpenRouter 连接不再各有包装类。

### ⑪ Run 收尾

模型执行失败由 `fail_candidate` 关联实际候选和备用标记；`succeed_run()` / `fail_run()` / `cancel_run_durably()` 把状态落为 `succeeded` / `failed` / `canceled`。
[RuntimeRunProjector](../app/domain/runtime/run_projection.py) 统一公开执行上下文；重放取历史记录，不按当前请求重算。

### ⑫ 结果返回并展示

Cloud 返回 → Addon → 官方插件处理建议。标题可进入审阅，正文摘要可能直接插入编辑器草稿；是否保留、修改、保存或发布由 WordPress 和用户决定。

### ⑬ 采用与质量事件回流

V15：移除旧编辑旅程及保存指纹匹配。插件健康观测和独立 Agent 反馈仍在；模型生成、用户采用和最终保存是不同事实。不要从普通文本推断编辑操作。

## Addon 调用的 Cloud 端点

| 端点 | 用途 |
| --- | --- |
| `POST /v1/runtime/execute` | 核心执行入口 |
| `GET /v1/runs/{id}` | 查询运行 |
| `GET /v1/runs/by-idempotency/{key}`、`GET /v1/runs/{id}/result` | 同站点回执与结果恢复 |
| `GET /v1/entitlements/current` | 当前权益 |
| `/v1/runtime/media/uploads`、`/v1/runtime/media/artifacts/*`、`/v1/runtime/media/jobs` | 媒体上传与任务 |
| `/v1/observability/plugin-summary`、`/v1/observability/plugin-events` | 插件观测 |
| `/v1/agent-feedback/summary`、`/v1/agent-feedback/events` | 采用与质量反馈 |

## 边界：谁说了算

- **WordPress 保留**：建议预览、人工修改、审批与预检、最终写入、发布。
- **Cloud 负责**：Provider 执行、运行状态、用量与权益证据、诊断证据、只读元数据投影。
- **Cloud 不是**：第二控制面、能力注册表、工作流注册表、提示词真值、审批系统、WordPress 写入方。

## 历史核对与验收边界

- 站点背景注入的**公开结果投影**曾缺少 generation-context 字段，因此出现过
  「向量调用确实发生」但「公开结果无法证明注入」的并存事实；这是原排查背景，不是恢复旧注入机制的授权。
- 标题任务的端到端证据链已有记录，但**不扩大**为所有 AI 任务、所有页面或生产版本均已通过。

以上两点的完整核对过程、日期与证据状态保留在
[WordPress AI 入口到反馈闭环](current-wordpress-ai-entry-to-feedback-flow-v1.md)。
