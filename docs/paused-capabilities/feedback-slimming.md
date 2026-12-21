# I · 反馈与冒烟检查精简（2026-12-21）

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
