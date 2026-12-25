# WordPress AI 证据矩阵（2026-12-24 快照）

Status: history
Owner: Cloud WordPress AI integration
Evidence date: 2026-12-24
Authority: [入口与反馈边界](../current-wordpress-ai-entry-to-feedback-flow-v1.md)

文件名中的 current 指盘点当日。只记录选中 Npcink 的托管路径，不规定其他模型的调用方式。查[请求地图](../wordpress-ai-request-path-map-v1.md)定位入口；跨仓链接用于定位材料，不证明分支最新版本在现场运行。

## 同一轮生成不等于采用

当日 P5 开发站记录（WordPress 7.2、官方 AI 1.6.0）：同一篇已发布文章的匿名正文，经官方编辑器分别生成标题和摘要，浏览器均展示建议。两条 Cloud 回执均成功，记录费用分别为 0.00159512 和 0.004078 元，合计 0.00567312 元，已对账。此次整理没有重新调用模型。

当次按授权拦截保存，文章未变、未发布。不能用下表其他版本的插入、保存或反馈记录拼成一次验收。盘点时本地 Cloud `4a8a72e5`、Addon `9a0905f9`、Toolbox `3b79fa46`、Toolkit `2d96aaba` 不是现场版本证明，后续主线合入也不改变这组回执。

## 其他批次的证据

| 能力/链路 | 已有证据 | 当前可得结论 | 仍不能推出的结论 | 主要来源 |
| --- | --- | --- | --- | --- |
| 官方 `ai/title-generation` 返回建议 | 本地 WP-CLI、Addon/Cloud 联调、多次隔离运行 | 官方 Ability 到 Cloud 的标准文本调用可以工作 | 当前生产版本质量、长期成功率、所有编辑器场景均通过 | [最小调用闭环](../history/engineering/2026/wordpress-ai-minimal-loop-closeout-2026-12-11.md) |
| 官方标题建议展示、插入、保存 | Addon 本地浏览器曾完成展示 → Insert → Save draft → 刷新读回 | 至少一个候选版本具备人工采用闭环 | 当前共享/生产版本已部署并通过人工验收 | [AI 1.5 connector verification](https://github.com/npcink/npcink-cloud-addon/blob/master/docs/wordpress-ai-15-connector-verification-2026-11-16.md) |
| 官方摘要请求 | Cloud/Add-on 标准文本联调、隔离摘要调用、局部原生摘要展示 | 摘要可以经过现有通用文本连接器返回 | 当前版本已完成完整浏览器人工采纳和保存闭环 | [入口到反馈闭环](../current-wordpress-ai-entry-to-feedback-flow-v1.md)、[Addon 验证](https://github.com/npcink/npcink-cloud-addon/blob/master/docs/wordpress-ai-15-connector-verification-2026-11-16.md) |
| 主模型失败后的既有兜底 | 官方 Ability 主模型失败后返回非空结果 | 仅证明当时的本地路径，不授权恢复兜底 | 兜底不会掩盖所有 Provider、费用或质量问题 | [最小调用闭环](../history/engineering/2026/wordpress-ai-minimal-loop-closeout-2026-12-11.md) |
| Addon 授权拒绝 | 未批准时返回 403，未向 Cloud 发请求 | 权限边界和拒绝前置检查有本地证据 | 所有入口、版本和生产部署均覆盖 | [AI 1.5 connector verification](https://github.com/npcink/npcink-cloud-addon/blob/master/docs/wordpress-ai-15-connector-verification-2026-11-16.md) |
| 不自动写入 | 多轮生成前后内容/草稿状态不变；明确保存后才持久化 | 生成建议不等于写入，WordPress 保留最终写入权 | 当前所有官方 AI 操作和并发场景都无写入误差 | [入口到反馈闭环](../current-wordpress-ai-entry-to-feedback-flow-v1.md) |
| Cloud run/provider/usage | 隔离跨仓联调和单站草稿联调有 `run_id`、usage、feedback 记录 | Cloud 可以产生并关联运行和使用证据 | 不能把 TestClient、模拟 Provider 或历史 run 当作当前生产证据 | [入口到反馈闭环](../current-wordpress-ai-entry-to-feedback-flow-v1.md) |
| agent feedback | 有隔离重投、幂等键和 `agent.feedback` 记录；部分真实接受反馈查询 | 反馈接口和关联机制存在 | 不能据此证明用户满意度或当前版本真实采用率 | [入口到反馈闭环](../current-wordpress-ai-entry-to-feedback-flow-v1.md)、[AI 1.5 connector verification](https://github.com/npcink/npcink-cloud-addon/blob/master/docs/wordpress-ai-15-connector-verification-2026-11-16.md) |
| 图片生成/ALT/视觉能力 | 有独立历史验证和媒体安全文档 | 图片相关基础能力并非待开发空白 | 不代表当前阶段应重新建设图片能力，也不代表所有媒体场景已生产就绪 | [图片原生验收](https://github.com/npcink/npcink-cloud-addon/blob/master/docs/history/wordpress-ai-image-generation-native-acceptance-2026-12-10.md) |
| Toolkit Ability 契约 | Schema、权限、风险、Recipe 和官方栈兼容性文档/测试 | Toolkit 可以提供可复用 Ability 契约和静态 Recipe | Toolkit 不是 Agent Runtime、审批平台或工作流执行器 | [官方栈兼容性](https://github.com/npcink/npcink-abilities-toolkit/blob/master/docs/official-wordpress-ai-stack-compatibility.md)、[Workflow Recipes](https://github.com/npcink/npcink-abilities-toolkit/blob/master/docs/workflow-recipes.md) |
| Workspace 只读 | 早期探针验证有限工具往返与拒绝 | 仅覆盖当时的探针 | 不推断后续客户端、模型效果或生产状态 | [Addon 只读记录](https://github.com/npcink/npcink-cloud-addon/blob/master/docs/wordpress-ai-workspace-readonly.md) |

当日另有 Toolkit → Adapter → Governance 只读执行（`commit_execution=false`）和 Toolbox Site Check 建议包的盘点描述。未核得可独立引用的同版本执行回执，故不据此认定已验收。功能边界见 [Toolbox 能力暴露说明](https://github.com/npcink/npcink-workflow-toolbox/blob/master/docs/connector-ability-exposure.md)。

## 何时再验

只有出现真实阻塞或明确验收需求，并另获写入和费用授权后，才在同一候选上核对人工选择、插入、保存、刷新读回及对应运行、用量和反馈。生成成功不证明质量、采用率、其他能力或生产就绪；这份记录不授权重跑、部署或恢复暂停功能。
