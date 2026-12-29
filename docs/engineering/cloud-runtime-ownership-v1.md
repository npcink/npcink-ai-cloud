# Cloud Runtime Ownership v1

Status: plan
Owner: Cloud runtime
Authority: [Runtime decisions](runtime-simplification.md)

Planning contract for internal development; implementation
migration is partial. The example below describes the target, not a wire payload accepted by the current API.

## One-sentence boundary

[选模、站点授权与 FAQ 替换边界](../wordpress-ai-request-path-map-v1.md#ai-接入取舍与验证2026-12-24)：下表描述托管路径，不要求所有 WordPress 推理经过 Cloud。

WordPress AI / Ability defines the user task. When the hosted path is selected,
Cloud executes a generic AI request through a hosted Provider and returns bounded
runtime evidence. Cloud is not a mandatory inference path: a future local/BYOK
Connector may execute the same host-owned task without transferring the task
semantics or WordPress write authority to Cloud. This document records the
Cloud-owned boundary and does not define or claim a BYOK implementation.

## Ownership matrix

| Layer | Owns | Does not own |
| --- | --- | --- |
| WordPress AI / Ability | editor UI, task intent, prompt/context, output schema, review and final save | Provider secrets, Cloud usage ledger |
| Cloud Addon | site connection, authentication, request adaptation and response relay | Cloud runtime truth, final WordPress write |
| Cloud Runtime | request validation, run lifecycle, Provider execution, result/error envelope | editor button semantics, WordPress workflow truth |
| Provider Gateway | Provider account references, model catalog, selected runtime target, call evidence | WordPress task taxonomy |
| Usage / Entitlement | quota, credits, usage and bounded evidence | content approval or publishing |
| Portal / Admin | customer and operator projections, support and configuration | second Ability registry or prompt registry |

## Generic operation contract

The preferred Cloud operation vocabulary is deliberately small:

- `text_generation`
- `image_generation`
- `knowledge_query` or another explicitly approved retrieval operation

WordPress task names such as `title_generation`, `summary_generation`, `slug`,
`translation` and `alt_text` may be carried as metadata for correlation, but
must not create separate Cloud product services unless a later evidence-based
decision explicitly requires it.

Example:

```json
{
  "operation": "text_generation",
  "source_text": "...",
  "system_instruction": "...",
  "output_schema": {},
  "output_mime_type": "text/plain",
  "metadata": {
    "ability_id": "wordpress.title_generation",
    "consumer": "wordpress-ai",
    "workflow_id": "wordpress-editor"
  }
}
```

## Evidence Cloud should retain

- request/run identity;
- Provider and model identity;
- status, timing and bounded error code;
- usage/entitlement result;
- feedback summary that does not store prompts or article bodies.

## Explicit non-goals

Cloud should not become:

- a second WordPress control plane;
- an Ability or workflow registry;
- a prompt/preset source of truth;
- an approval or final-write owner;
- a specialist SEO product;
- a broad operations-analysis or media-automation platform.

## Migration rule

Existing task-specific paths are compatibility candidates during the internal
cleanup. Before removal, scan all controlled repositories and update callers in
the same coordinated change. No production migration or external compatibility
promise is implied by this document.

## 当前实现复核（2026-12-21，I 批本地候选）

下面描述当前调用关系，不是新增接口或部署回执。上面的通用操作示例是目标模型，不能据此删除现有视觉、知识和媒体适配。

```mermaid
flowchart LR
  WP[WordPress AI / Ability] -->|任务与上下文| A[Cloud Addon]
  A -->|站点签名| R[Cloud Runtime]
  R -->|权限与额度| E[权益与用量]
  R -->|按配置执行| P[供应商与模型]
  P -->|结果或错误| R
  R -->|调用与费用证据| E
  R -->|结果或 run_id| A
  A -->|预览| WP
  WP -->|人工采纳与保存| CMS[WordPress 内容]
  U[Portal 会话] -->|账户或站点授权| S[站点与账户视图]
  S -->|范围内查询| E
  W[Admin Web] -->|管理代理| M[管理 API]
  C[管理 CLI] -->|只读诊断| M
  M -->|Web 配置| P
  M -->|运行证据| R
```

- **站点 21 项**：`/v1/agent-feedback` 2、`/v1/catalog` 3、`/v1/entitlements` 1、`/v1/observability` 2、`/v1/runs` 5、`/v1/runtime` 6、`/v1/stats` 1、`/v1/usage` 1。统计按路径前缀，不是每次生成都会调用全部接口。
- **管理 98 项、门户 82 项**：站点侧不传管理凭证。门户展示自己的账户、站点、账务和支持记录，管理 Web 保留配置和异常处置；只读 CLI 不执行配置变更。其余内部服务 40、其他内部 3、其他路径 10。合计 254 项，按 OpenAPI 方法与路径去重，不包括隐藏别名、前端代理和页面。
- **判断是否继续精简**：先区分无消费者的独立计算、共用服务的重复入口以及不同权限下的必要视图。详见 [H 批接口与运营审查](../paused-capabilities/observability-and-operations-review.md) 和 [命名空间约定](cloud-api-namespace-v1.md)。

- **反馈边界**：门户不再另报登录和接入成功。旧编辑旅程收发已退役，保留独立反馈与历史到期清理，Cloud 不凭反馈自动修改提示词、模型或路由。见 [I 批处置](../paused-capabilities/feedback-slimming.md)。
