# WordPress AI 最小真实闭环验收失败记录（2026-12-27）

Status: history
Owner: Npcink AI Cloud 收尾协调
Authority: [`AGENTS.md`](../../../../AGENTS.md) 与 [`119 开发网关职责`](../../../engineering/wp119-edge.md)
Evidence date: 2026-12-27

## 1. 范围与非目标

本记录只保留一次经明确授权的 119 开发站最小真实调用结果：临时草稿执行一次 WordPress 原生摘要生成，用于核对 WordPress → Cloud Addon → Cloud Runtime → 模型 → 返回结果的边界。

本次不发布内容、不修改正式业务配置、不重建索引、不部署生产、不重复点击、不制造额外模型调用。

## 2. 环境与输入

- 站点：119 常驻开发 WordPress，`home` 核对为 `http://127.0.0.1:18020`。
- Cloud：站点配置指向本机开发入口 `http://127.0.0.1:18010`。
- WordPress 插件版本：AI 1.6.0、Cloud Addon 0.4.5、Workflow Toolbox 0.6.0。
- 输入：标题为“内部闭环验收临时草稿”的临时草稿，约 266 字内部测试正文。
- 临时对象：草稿和临时管理员账号均已删除；未发布内容。

## 3. 实际结果

WordPress 原生摘要 Ability 请求返回 HTTP 500，错误包装为 `prompt_builder_error`。保存的脱敏错误记录为：

```text
development.access_denied
当前开发环境未允许此请求。
```

WordPress AI 请求日志记录了：

- operation：`npcink-cloud/connector-runtime:text_generation`
- provider：`npcink-cloud`
- model：`npcink-cloud-scene-text`
- user：临时验收账号
- status：`error`
- duration：4 ms
- Cloud `run_id`：空

119 Edge 的 `articles.js` 对该类编辑器文本请求要求有效的开发配对证明；收到拒绝时统一返回 `development.access_denied`。本次没有形成 Cloud run、模型调用、费用或结果回执。

## 4. 诊断结论

这不是“模型生成失败”，也不能证明 Cloud Runtime 或 WordPress 摘要功能本身不可用。当前最直接的失败证据是：

1. WordPress 与本地 18020 临时中转在检查期间出现过连接拒绝，说明连接稳定性需要单独处理；
2. 脱敏请求日志明确记录了 119 开发网关拒绝，而不是 Cloud 运行记录或供应商错误；
3. 119 Edge 的配对密钥存在，且与 WordPress 侧派生值一致；因此不能把问题简单归结为“密钥不存在”或“模型不可达”；
4. 仍需核对这一次实际发出的请求体、证明头和 Edge `connector()` 校验分支，确认是证明未附加、证明摘要不一致，还是请求契约字段漂移。

在完成上述核对前，不允许再次点击摘要、不允许清除这条失败记录，也不允许把本轮标记为闭环通过。

## 5. 清理与副作用

- 临时草稿已强制删除；删除前确认其状态为 draft、作者为本次临时账号。
- 临时管理员账号已删除。
- 本地临时 18020 relay 已停止；临时凭据文件已删除。
- 未发布文章、未修改原有用户内容、未重建索引、未付费调用、未切换生产。

## 6. 后续门槛

下一次动作只能是只读核对：

1. 从当前 GitHub 主线和 119 实际挂载版本确认 Addon、Toolbox、Edge 三方版本一致；
2. 以脱敏方式核对实际请求是否带 `X-Npcink-Workspace-Proof`，以及 Edge 接受的摘要前缀和请求字段；
3. 若证明/契约问题得到明确修复并且连接稳定，另行明确授权后最多重试一次；
4. 重试仍失败则停止，不扩大测试矩阵，转为修复当前收尾阻塞。

本记录是历史失败证据，不是生产可用性证明，也不是部署或人工验收结论。
