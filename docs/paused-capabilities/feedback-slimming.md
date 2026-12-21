# I · 反馈与冒烟检查精简（2026-12-21）

> V15 处置优先于下方历史快照中的待核实建议。

内部开发候选。Cloud `3a8a5449`、Addon `23e9e43`、Toolbox `8feea387` 为原始实现查询点，不是发布版本。OpenAPI 262 → 261，只有门户减少一个 POST。未迁移数据库，未清理旧记录。

## 已移除与替代

| 旧链路 | 原因与处理 | 保留与验证 |
| --- | --- | --- |
| `PortalSessionBoundary` 登录成功、`PortalSiteConnectPanel` 接入成功 → `portal-customer-journey.ts` → `POST /portal/v1/sites/{site_id}/customer-journey/events` | 未找到依据这两个成功事件采取的产品动作。删除会话标记、浏览器采集、接入后最多 300 ms 的等待、客户端类型及路由；`support` 仅为允许值，未发现上报方，并非删除工单功能。 | 登录、二次验证、站点绑定和跳转保留。旧 POST 404；站点签名入口拒绝 `portal`、`login`、`site_connect` 和 `support`，不改道。历史事件照常过期。 |
| `AgentFeedbackService._nightly_inspection_summary` → 站点和管理摘要 → Toolbox `Provider_Agent_Feedback_Service` | 原逻辑按运行来源或本地入口筛选，另算优先级、原因、拒绝标签、平均分与比例。巡检执行已退役，移除 `nightly_inspection` 字段与 Toolbox 专用映射，不返回空壳。 | 旧来源仍可作为通用反馈计数；回归使用四条样本验证一条采纳、三条拒绝。Toolbox 仍读取场景、趋势与推荐，Admin 仍读媒体与推荐；不删除这些通用证据或本地检查。 |
| `EditorAssistQualityService` 的 `attribution.by_router` | 原按路由版本与配置修订组合计算采纳率。未找到独立展示或决策逻辑；整包导出和运维 JSON 也不再含此字段。移除策略 JSON 解析和分组，关联查询只取所需列。 | 保留模型、运行配置、样本覆盖、耗时、失败、采纳与保存证据。Web 仍展示趋势和问题候选，CLI `editor-adoption` 读取简要计数；更深分析按需进行，不增加自动调参或另一套报表。 |

Addon `class-cloud-customer-journey.php` 在授权下通过 `/v1/customer-journey/events` 发送 `wordpress_editor` 元数据，`/v1/customer-journey/summary` 仍可读取。生成、采纳与保存不是同一事实。详细约束见[现行旅程契约](../customer-journey-metadata-v1.md)。

## 冒烟与验证边界

- 本地和远程门户脚本验证已退役的密钥列表返回 404。远程改查 `/portal`，不再期待旧页面。按邮箱核对会话，不打印身份值，选择站点核验 `selected_context.site.site_id`。本地回执仅记验证结果，不记录门户内部标识。管理会话仍核验 `principal_id`。
- 远程门户使用已签发的验证码与邮箱，不再用 `--member-ref`，也不请求替换已有验证码。开发验证码由开发脚本单独取得。发布脚本只复用预期账户的有效会话。故障时不绕过二次验证。
- `check:editor-assist-quality` 运行当前整个 cadence 测试文件，不再点名已退役的降级任务。质量与反馈门禁、前端契约、两仓 Composer 套件和模拟 HTTP 只能证明本地行为，不是三仓真实在线联调或生产证明。

恢复前必须有具体失败样本、明确消费者、当前统计缺口和授权依据。用 `git show <基线>:<路径>` 查旧实现；如确需回退，同步恢复相关消费者、类型、权限和契约测试，不能用站点签名绕过门户授权，也不能因恢复分析而恢复巡检执行。

## 后续复核：通用文本不是旧任务的采纳样本（2026-12-21）

Addon `992c9cc` 的 `class-cloud-wordpress-ai-text-model.php` 只发送 `text_generation` 和 `editorial_notes`。`class-cloud-customer-journey.php`、`class-cloud-editor-assist-quality.php` 仅接受 `title_generation`、`content_summary`、`content_rewrite`，交集为空。Addon PR #420 移除这条路径的会话准备、开始、成功、失败及质量调用。`scripts/smoke-editor-native-feedback.php` 直接注入旧键，不代表自然采纳。不要猜任务、补映射或以生成成功代替采纳。

按模块而非按页面处置（Cloud `0410e88e`）：

| 模块 | 消费者与决策 |
| --- | --- |
| 旧编辑旅程 | 优先归档候选。先核对独立生产者、待处理保存和缓冲记录、`inspect-natural-journey.php` 及手动 summary 读取需求。若无用途，先停写并处理已授权存量，再退役专用钩子、传输和查询；保留删除职责与历史格式。不能因没有用户直接清库。 |
| 质量与采纳 | `usage-statistics` 的 `EditorAssistQualityPanel` 读取 `editor-assist-quality`，CLI `commands/diagnostics.py` 读取 `editor-adoption`，两者不是同一结果。后续先评估趋势、排行与导出能否支持具体动作。无可靠新样本不能解读为零采纳；保存观察、到期和历史读取未移除。 |
| Agent 反馈 | Toolbox `Provider_Agent_Feedback_Service`、Addon 反馈传输与 Cloud 管理页另有真实调用。不能随旧编辑旅程移除。 |
| 工作流元数据 | `agent-workflow-metadata` 目前找到隔离检查、代理与测试依赖。优先核实是否有实际操作员使用，再决定是否仅保留检查样例与文档；不等于删除媒体、知识库与搜索使用的内部元数据。 |
| 核心运行与业务 | 保留模型执行、供应商配置、故障定位、租户与费用边界。媒体、站点知识和手动搜索按需调用。门户账户、权益和支付不属本次裁剪范围。不为减少路由数合并站点签名、内部管理、服务端及门户会话。 |

如有明确的原生采纳信号与可执行决策再重开采集；从上列基线按文件对照，先回归签名、错误、保存及隐私删除，不恢复第二套写作功能。

## V15 · 退役与恢复（2026-12-21）

- 核对 Cloud、Addon、Toolbox 等关联仓后，未发现产品调用者继续产生上述三个任务的旅程。119 开发站只读检查 `npcink_cloud_addon_` 前缀的 `customer_journey_buffer`、`editor_assist_pending`、`editor_feedback_buffer`，各 0 条（缺省按空处理）。不代表其他站点和云端无历史数据。未清库、重放或迁移。
- Addon 移除专用保存匹配、发送、定时钩子、手动摘要和直接注入旧键的验证脚本。保留旧选项显式清理、插件监控及独立 Agent 反馈。Cloud 移除 `POST /v1/customer-journey/events`、`GET /v1/customer-journey/summary`，保留原表及 `cleanup_expired_events`，最长 180 天。无新样本不代表不采纳。
- Web 用量页读质量详情，Admin CLI `editor-adoption` 读采纳计数，两者不能互替。保留只读 `python -m app.ops.editor_assist_quality_status --window-hours 168`，移除 cadence 的重复手动任务和 `manual_tasks`；九项定时任务不变。旧参数必须在启动前报错。趋势、排行和导出本次不变。
- 供应商页整合后，独立 `GET /internal/admin/v1/agent-workflow-metadata` 仅查到测试主动读取。删除总表、管理代理白名单及模拟总表；保留单项查询与媒体详情，不赋予写入权限。OpenAPI 259 → 256，统计单位为方法与路径。
- 恢复参考：Cloud `343856fb` 的 `app/api/routes/customer_journey.py`、`app/domain/customer_journey/`、`app/workers/ops_cadence.py`、`app/domain/agent_workflow_metadata.py` 和 Addon `342f04c` 的两个旧类与传输测试。该 Addon 版本已无原生文本写入，不能只恢复传输就宣称采集生效。若发现外部读者或待处理数据，先停止切换，核对授权、任务语义、去重与保存证据，再按需恢复两端及拒绝测试；不自动补发。

## V16 · 编辑质量分析退役（2026-12-21）

本节取代 V15 关于暂留质量读取的决定。Cloud `037bea3f`，Addon `43cc68b2` 及包含它的 `a8f1296`。旧 Addon 工作树或运行站点可能仍有旧代码，不能由开发主线推断已部署。

- **证据**：旧服务同时要求 `editor_assist_quality.v2`、`quality_session_id` 与 `title_generation`、`content_summary`、`content_rewrite` 之一。Addon #421 已删除专用生产者，普通文本和批注不匹配。复核 Cloud、Addon、Toolbox、Adapter、Toolkit、Governance 和 Eval Lab：通用采集器只过滤字段；`_media_quality_session_id` 是媒体搜索；离线评审任务与固定样本均非在线上报。不宣称云端无旧数据或站外无调用者。
- **原算法**：按站点、会话、任务关联展示、重复、替换和结果事件。未决、到期、保存不匹配、精确匹配是不同状态；缺报不是拒绝，精确匹配不等于满意。Web 另做趋势、归因和候选排序，CLI 使用受限队列统计，不做模型和费用关联。原设计与样本见[归档](../editor-assist-quality-flywheel-v1.md)及 `tests/fixtures/editor_assist_quality/quality_events.json`。固定样本只供离线回归。
- **移除**：`/admin/usage-statistics?view=quality` 子视图、筛选、趋势、排行、JSON 导出，`GET /internal/admin/v1/editor-assist-quality`、`GET /internal/admin/v1/editor-adoption`，以及浏览器/CLI 许可、`diagnostics adoption`、`app.ops.editor_assist_quality_status` 和专属门禁。反馈状态本地报告 `cloud_feedback_operational_status.v3` 不再查询或输出旧会话、覆盖率及样本阶段。OpenAPI 256 → 254。没有另建分析器。
- **保留**：旧书签显示运行观测，不换算采纳率。Agent 反馈走 `diagnostics feedback`；运行诊断走 `diagnostics runtime`。保留插件监测授权与隐私校验、旧事件的延迟排除、审计标签、到期清理、真实费用和权限。未触碰数据库、共享配置和其他仓工作树。真实采纳由 WordPress 人工复核。
- **恢复条件**：先证明有具体决策需要、有效且经同意的生产者和正确分母。若发现外部读者，暂停切换，核对调用和权限。按需查 Cloud 上述基线的 `app/domain/observability/editor_assist_quality.py`、`frontend/src/components/admin/EditorAssistQualityPanel.tsx`、`app/ops/editor_assist_quality_status.py` 与 CLI 代理测试。必要时整批回退并复验；不能自动恢复上报或重放。重测旧路由 404、原始内容拒绝、Agent 反馈、失败未知和旧书签。
