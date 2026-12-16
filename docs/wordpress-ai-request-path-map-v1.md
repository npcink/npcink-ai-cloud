# WordPress AI 请求链路地图（含代码位置）

Status: active reference map. 2026-12-15 按本地 Cloud 与 Addon `5fdbf93` 复核；修改取舍和反例查
[Runtime 维护记录](engineering/runtime-simplification.md)与[供应商维护记录](engineering/provider-simplification.md)。

本文只做一件事：把「用户在编辑器点一下 AI 按钮，到结果回来、采用行为再回流」这条跨仓库链路
画成一张可对照代码位置的地图。**目前标准文本可生成不等于有采用记录**，见第 ⑬ 步。

权威边界与所有权定义不在本文，而在
[WordPress AI 入口到反馈闭环](current-wordpress-ai-entry-to-feedback-flow-v1.md)；
运行时证据一律以实际运行记录为准，本文不构成验收结论，也不替代该文档的历史核对记录。

## 一句话总览

编辑器里的 AI 按钮由**官方 AI 插件**提供；Npcink Cloud Addon 不改它的界面，而是把自己
注册成该插件的**一个 AI Provider**，请求因此落到 Npcink AI Cloud 执行，结果原路返回编辑器展示，
用户的采用行为再作为元数据回流 Cloud。

```text
WordPress 编辑器（官方 AI 插件 ai/ai.php 在标题旁画按钮）
        ↓  官方插件经 wpai_* 过滤器选中 Cloud provider
Npcink Cloud Addon（连接 / 授权 / 任务投影 / 实现官方 SDK 的 Provider 接口）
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

先核[标准文本断点、Addon 修复版本和证据边界](current-wordpress-ai-entry-to-feedback-flow-v1.md#标准文本反馈复核2026-12-15)。下面是满足跟踪条件时的路径，不是每次生成都会发生：

- Addon `6406492`：`class-cloud-editor-assist-quality.php::observation_task` 只选本地类别。`remember_editor_run` 暂存当前调用的元数据，`end_wordpress_ai_ability_context` → `record_ability_result` → `record_generation` 留下待匹配指纹；`wp_after_insert_post` 按文章、作者、质量会话和任务核对。`saved_after_generation_unmatched` 只表示保存但未精确匹配，不等于修改后采用。
- `class-cloud-observability-collector.php` 的 `capture_event` 走插件观测；精确匹配 `saved_exact_output` 才进入 `capture_editor_adoption`，有运行和生成标识时缓冲采用反馈。`class-cloud-customer-journey.php` 另记旅程。三者都不能用 Cloud 生成成功代替，也不能用本地入缓冲证明送达。

## Addon 调用的 Cloud 端点

| 端点 | 用途 |
| --- | --- |
| `POST /v1/runtime/execute` | 核心执行入口 |
| `GET /v1/runs/{id}` | 查询运行 |
| `GET /v1/runs/by-idempotency/{key}`、`GET /v1/runs/{id}/result` | 同站点回执与结果恢复 |
| `GET /v1/entitlements/current` | 当前权益 |
| `/v1/runtime/media/uploads`、`/v1/runtime/media/artifacts/*`、`/v1/runtime/media/jobs` | 媒体上传与任务 |
| `/v1/observability/plugin-summary`、`/v1/observability/plugin-events` | 插件观测 |
| `/v1/customer-journey/summary`、`/v1/customer-journey/events` | 用户旅程 |
| `/v1/agent-feedback/summary`、`/v1/agent-feedback/events` | 采用与质量反馈 |
| `/v1/runs/nightly-inspection/recent` | 夜间巡检历史，非执行入口 |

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
