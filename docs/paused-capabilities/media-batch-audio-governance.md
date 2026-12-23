# 文章音频、媒体批处理与治理：退役交接

**2026-12-21｜[Toolbox 对话批量处理图片](#smart-ask-media) 是产品目标。** 退役的是旧实现，不是用户任务。Cloud 可提供受限的批量计算和交付，不接管媒体治理、业务规划或 WordPress 写入。此决定不开放执行。

状态：以下 Cloud 与 Addon 执行链已从本地候选移除。检索原实现使用 Cloud `3a8a5449`、Addon `23e9e43`；不要按旧文档开启试点。未修改迁移历史或删除数据库记录。

## 文章音频

旧链路：后台音频工作台或 Toolbox → Addon → `audio_generation_request.v1` → 朗读或先生成摘要脚本 → 供应商返回音频 → 校验并落为短期文件。摘要和语音可能分别产生费用，不是一次普通文本调用。

- 删除 `app/domain/audio_generation/workbench.py`、三个 `audio-jobs` 接口、文章请求校验、运行分派、文件落盘与 Addon 提交方法。Toolbox 的 `Provider_Article_Audio_Service.php` 在调用前检查函数是否存在。
- 已移除 `model_capabilities/probes.py` 的语音验证与指纹、`adapters/providers/minimax.py` 的专用 T2A 适配器、音频字节下载工具、配置及目录绑定。该适配器仅支持 speech；未删除通用兼容模型连接。保留历史结果投影、价格与账务事实。若重做，须重新验证 HTTPS 来源白名单、解析地址固定、大小与超时上限、实际音频格式；脚本由 WordPress 审阅并单独确认费用，不自动导入媒体库。

## 媒体规划、治理与批次

- `media_batch_plans` 曾把自然语言转换成分块参数；`media_governance` 按库存快照、来源摘要、引用覆盖和容量筛选候选。旧试算最多十张，要求尺寸不变、WebP、节省至少 15%，不合格不产出文件。引用覆盖不完整不能推断文件可删除。
- `media_derivatives/batch_runtime.py` 曾用 PostgreSQL 租约、站点槽位和逐项状态处理清单。已移除规划、审计、试算、`/v1/runtime/media/batches` 提交与查询、专用调度、试点配置和 Addon 传输。保留旧表映射和过期清理；普通队列不认领历史批次，不能通过单条修复入口重新执行。
- Toolbox `8feea387` 的 `Smart_Ask_Media_Batch_Preview::enabled()` 检查传输类是否存在，提交和替换清单均经过此判断。未修改 Toolbox、Toolkit 或 Core，不代表这些仓库内部已清理。Addon 仍可验证旧结果，但不能提交批次或治理任务。
- `save_as_new.v1` 只允许经完整契约验证的单张预览。不能仅凭用途字段放行，不能把批次降级为逐张付费调用。保留来源验证、可选水印、站点队列限制、授权下载、确认、过期清理和 WordPress 最终写入权。无障碍 ALT 视觉输入和常规图片生成独立于本批次。

回归：`tests/api/test_media_runtime_resources.py`、`tests/domain/test_runtime_feature_pauses.py`、`tests/api/test_cloud_batch_runtime.py`、`tests/api/test_wordpress_ai_connector_runtime.py` 和 Addon `tests/behavior-media-derivative.php`。恢复任何执行能力前先取得具体用户工作流、失败样本和授权；旧实现不作为恢复清单。

资源投影不再提供音频组合配置、模型候选或验证入口。`wp-ai.audio-generation`、`audio.narration.*` 旧请求不能转入文本模型；音频探测在请求校验时拒绝，不产生供应商调用。

<a id="smart-ask-media"></a>
## Smart Ask 批量图片处理：定位与资产盘点（2026-12-21）

**重开依据**：用户明确希望在 Toolbox 对话框完成批量图片处理。简化维护方式，不缩减用户能完成的工作。原退役记录仍解释旧代码为什么删除；不整包还原，不恢复独立工作台、库存审计、固定节省阈值或 Cloud 自然语言规划器。本文仅记录阶段 0–1，不代表批处理可用。

首个验收任务：「把这篇文章中超过 500 KB 的图片转为 WebP，保持尺寸，预览后替换原图。」只要求列图时止于查询。先核对 WordPress 原生流程的缺口；由 Smart Ask 组合工具，确定性转换不逐图调用模型。文章、对话、权限和替换范围留在 WordPress；Cloud 只接收获准的源文件引用和参数，负责计算、限额、计量及交付。不要为另一种问法再建流程。

### 本地 Git 快照核对（非运行环境）

以下为本地保存的 `origin/master` 版本，不采用 Addon 有未提交修改的工作目录；版本并非线上部署证明。路径相对各自仓库。

| 仓库及版本 | 可以复用的实际入口 | 限制和缺口 |
|---|---|---|
| Toolkit `801bae7` | `includes/Packages/Core_Read_Package.php` 注册 `list-post-image-references`；`Read_Traits/Media_Replacement_Plan_Read_Methods.php` 构造替换计划；`Write_Traits/Cloud_Media_Adoption_Write_Methods.php` 和 `Media_Backup_Write_Methods.php` 提供采用、备份恢复基础（后三者在 `includes/Packages/` 下）。 | 单篇文章引用不等于全站影响范围；共享图须明确影响，范围不全不覆盖。 |
| Toolbox `5950f6d6` | `includes/Smart_Ask_Read_Preview.php` 支持严格大小下限和 MIME；`Smart_Ask_Media_Preview.php` 校验回执与文章范围，提交替换提案；`Smart_Ask_Media_Batch_Preview.php` 绑定对话及源文件指纹。 | `bind_review` 仅接受恰好两张不同附件。`Rest_Controller.php` 在 requested 时调用它，缺传输类则 enabled 为假，返回 null。`replacement_manifest` 要求整批成功且产物可用，不支持直接采用部分成功项。 |
| Addon `1c8bb43` | `includes/bootstrap.php` 有单图回执查询，`includes/class-cloud-runtime-client.php` 保留受限单图提交。 | 缺 `Npcink_Cloud_Media_Batch_Transport`。历史 `23e9e43:includes/class-cloud-media-batch-transport.php` 可参考上传、提交、按键找回与校验，不直接恢复旧白名单。 |
| Cloud `5de97784` | `app/api/routes/media_derivatives.py` 有上传、单图任务、下载、确认；`app/domain/media_derivatives/contracts.py` 与 `app/domain/runtime/availability.py` 限制单图另存预览。 | 旧批次标记被拒绝。查 `3a8a5449:app/domain/media_derivatives/batch_runtime.py` 的 `submit`、`claim`、`finish` 和 `_view`，按需复用幂等、站点槽位、租约及逐项回执设计；不认领历史任务。 |
| Core `8599113` | `includes/Governance/Plan_Contract_Validator.php` 已单独分派给 `Media_Replacement_Plan_Contract.php`，接受 1–5 项 WebP 纯替换，校验唯一附件和产物、指纹、引用、`media.write` 及七天临时备份约定。 | 不再用旧优化计划缺元数据的报错推断纯替换不可行。提案必须审批，不等于写入成功；不能夹带元数据来绕过验证。 |

另核对 Adapter `4204370` 的 `includes/Rest/Controller.php`：`/proposals/from-plan` 转交 Core。沿用该入口，不另造审批页或让 Cloud 获得写权限。

### 下一步最小验证（尚未执行）

1. 用隔离样本查一篇文章：两张符合条件、一张恰好在阈值、一张共享图及无权访问对象。先确认原生流程和只读查询的实际缺口；不可访问对象不外发。超过可处理范围明确提示，不静默截断。
2. 先用两张获准图片验证批次提交和查询，复用现有转换与交付。提交前绑定站点、操作者、对话、操作和源指纹，明确外发范围与费用；同键同清单只受理一次，换清单拒绝。关页或响应丢失只查回执，不自动重发，不把单图例外循环当作批量授权。
3. 验证部分失败时不提交整批替换；仅显式重试失败项，成功项不重复处理或扣费。跨站、权限丢失、源图或引用变化、产物过期均阻止采用。核对尺寸、前后大小和预览，再由 WordPress 按确认范围执行、回读并验证恢复。仅下载或生成提案不算完成。
4. 通过后再评估扩大数量及复用到压缩、缩放、水印等任务。未另行批准不变更共享配置、不写站点、不产生付费调用。若授权、幂等、隔离或恢复无法证明，停止接入，维持当前拒绝边界及历史数据；本轮仅文档，回退只需撤销文档差异。

### 双图候选验证回填（非共享验收）

归档 `8c100178` → Cloud 实现 `5b8610a1`，配合 Addon `8e45c99`、Toolbox 测试 `1eb964ca`。旧路径仍为 404，历史 `media_derivative_batch` 不由新 Worker 领取或修复。新路径只做预览，不做库存、提示词、替换、删除或大批量调度。

- `POST /v1/runtime/media/preview-batches`：要求站点签名、`runtime:execute`、幂等键和最多 16 KiB 的清单。只接受两个不同的同站有效上传引用（`artifact_id`、`sha256`；JPEG 或 PNG），顺序固定、原尺寸 WebP、默认质量 82。同键同单找回，不同单冲突。每张按现有运行计量一次，单次受理合并记账，不是免费服务；不调用模型。批次使用独立的 `media_preview_batch`，通用执行不得接管。
- `GET /v1/runs/by-idempotency/{key}` → `GET /v1/runtime/media/preview-batches/{run_id}`：只读签名 `runtime:read`。逐项检查位置、产物、源指纹与过期时间；整体成功不能代替两项可用。只恢复未完成租约，不自动重提终态失败项。部分成功不交付整批替换。API 与 Worker 需要相同开发配置 `NPCINK_CLOUD_MEDIA_PREVIEW_BATCH_ENABLED`，默认关，生产环境及 SQLite 拒绝。不要直接在共享机设置。
- 本地临时 PostgreSQL 16 Unix socket：`tests/integration/test_media_batch_postgres.py` 七例含并发、租约、站点槽位、额度、旧任务隔离及生产拒绝；连同媒体 API、运行暂停、队列、退役路由和生命周期共 307 例。另 12 项健康测试、Ruff、mypy 通过。跨仓临时试验另计 1 例：两张合成 640×480 PNG 从 923410、923420 字节转至 218102、218240 字节，下载解码检查另见 PostgreSQL 测试。把真实查询及结果 JSON 经 HTTP 替身送入 Addon 恢复、Toolbox 本地源校验、Toolkit 计划和 Core 契约检查；反序源文件、共享文章失权被拒绝。引用扫描、WordPress 写入器 dry-run 和权限为模拟，不等于 Core 实际受理和执行。
- 119 只读核对：五插件激活，查图和批次试点关闭，未加载批次传输。未同步、未付费、未写站点；未验证真实模型、关页恢复、PC 交互、审批、备份和回滚。下一步仅在独立审查通过、获准使用隔离测试内容和环境后验收。保持双图上限，未完成上述验收不扩大范围。

### 双图复审修复与验收前置

- Cloud `cb8efe23`：先在 PostgreSQL 复现同账户两站仅剩 2 点却各受理一批、产物写入错误逃出队列。执行受理和后续 Provider 结算在各自事务内共用账户行锁（不代表预留未来未知用量）；站点队列锁保留。输出写失败由原事务处理清理或隔离，另起事务复核同一租约后仅标记该项失败。已写入才报错也覆盖，不重复扣点、不阻塞下一普通任务。Addon `93257f4` 区分首次按键未命中与已受理任务状态 404；Toolbox `f7c94a58` 补双图对话行为回归。
- 两个本地 Cloud 基线（开发主线及保留 119 运行祖先的 `b3e54236`）应用与测试补丁一致，各 461 例通过，含临时 PostgreSQL 10 例；开发主线额外重跑上述跨仓模拟 1 例通过。增量 Ruff、mypy 通过。119 只读计划仅需构建 API，并不等于已启用开关或已验收。须先完成独立复审和窗口确认，再用隔离草稿及合成附件验证；替换和恢复与只读预览分开授权。
