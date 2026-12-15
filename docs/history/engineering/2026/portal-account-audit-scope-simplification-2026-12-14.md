# Portal 账户审计范围解析简化（2026-12-14）

状态：本地已验证；未推送、未建 PR、未合并、未更新 M4、未部署生产。
原始基线：`origin/master` `5b2e75eb`；2026-12-15 复验基线：`b010c68d`（#1519）。

## 目标

让 Portal 账户级审计的只读范围规则只维护一处，降低后续修改账户、站点过滤
或 `VIEW_AUDIT` 权限时，summary 与 events 两条路径发生漂移的风险。

本批次不改变 Cloud 与 WordPress 的职责边界。Cloud 仍只提供托管运行、证据和
只读投影；不新增编辑、审核、最终保存或 WordPress 写入流程。

## 原实现与证据

`app/api/routes/portal.py` 中的以下两个端点分别重复维护同一套范围解析：

- `get_portal_account_audit_summary()`
- `list_portal_account_audit_events()`

两者原先都直接调用：

1. `resolve_portal_request_context()`；
2. `_resolve_portal_account_access_without_site()`；
3. `_portal_account_site_ids()`；
4. `_validate_portal_account_site_filter()`；
5. `USER_ALLOWED_ACTION_VIEW_AUDIT` 权限；
6. `scoped_site_ids` 构造；
7. `CommercialServiceError` 到 Portal 错误响应的转换。

两个端点随后仍分别调用各自的 `get_portal_recent_activity()`，保留 summary 与
events 的筛选参数、limit 和响应投影差异。

站点级审计端点没有纳入本批次。站点级路径使用
`_authorize_portal_site_access()`，并调用不同的 Service 方法；不能仅因接口名称
相近就合并。

## 实施内容

新增一个局部 helper：

```text
_resolve_portal_account_audit_scope()
```

它只负责返回：

```text
(account_id, scoped_site_ids, resolved_site_id)
```

或者直接返回原有 `JSONResponse` 错误。两个账户级审计端点改为调用该 helper，
会话解析、Service 调用及其异常响应仍留在各自端点；响应 envelope、权限、错误码和路由保持不变。

本批次没有删除公共接口、旧兼容入口、权限判断、审计记录或计量逻辑。

## 行为保护

重点保护以下行为：

- 未登录及失效 Portal 会话；
- 账户选择缺失或账户不明确；
- `VIEW_AUDIT` 权限检查；
- 账户外 `site_id` 过滤；
- 当前会话选择站点与查询站点的关系；
- summary 与 events 的筛选参数和 `limit`；
- `CommercialServiceError` 的错误码、状态码和 trace 语义；
- 账户审计仍为只读路径，不新增写入、锁或事务边界。

## 验证

本地验证：

- `uv run pytest tests/api/test_portal_routes.py -q -k 'test_portal_summary_usage_entitlements_and_audit_routes or test_portal_account_routes_use_selected_site_account_for_multi_account_session'`
  - 2 passed
- `uv run pytest tests/api/test_portal_routes.py -q`
  - 139 passed, 1 skipped
- `uv run ruff check app/api/routes/portal.py`
  - passed
- `uv run mypy app/api/routes/portal.py`
  - passed
- `python3 scripts/check_changed.py --plan app/api/routes/portal.py tests/api/test_portal_routes.py`
  - L2 development lane；下一步候选为本地 Python quality 和 Portal 测试

以上均为本地证据，不代表 CI、合并、M4 accepted 或生产状态。

## 2026-12-15 当前 master 对照复验

保留原应用补丁；在干净 `b010c68d` 源码快照和候选工作树中分别运行同一份
`tests/api/test_portal_routes.py`，两边均为 139 passed、1 skipped。
扩展现有多账户会话用例，使用测试库里两账户的审计事件同时保护两个 HTTP 端点：

- 未选账户时两端点均为 `409 portal.account_selection_required`；选定账户后只返回它的审计记录；
- 有权查看另一个账户的站点也不能在当前账户的查询中选择它，两端点均为
  `403 service.portal_site_account_mismatch`；收回当前账户的 `VIEW_AUDIT` 后均为
  `403 service.portal_action_forbidden`；
- summary 保持汇总响应；events 保持事件类型、结果筛选、`limit` 和响应结构；
  显式站点过滤不混入账户级审计记录。

候选的 `pnpm run check:changed`（含 Ruff、mypy、发布策略和 Portal API 文件）、
维护性契约 3 项、文档可达性和 `git diff --check` 均通过。这是本地回执，不是远程 CI、
M4 或生产证据。

## 剩余清单与停止条件

仍保留以下候选，不在本批次扩大：

- `CommercialService` 请求工厂收敛已由 #1519 独立交付，不纳入本批次；
- CommercialService Mixin 的隐式策略依赖；
- Runtime 其他入口的相似生命周期。

如果后续出现 API、权限、计费、事务、锁或失败恢复语义变化，应停止结构批次，
另开业务或契约变更批次。若没有新的重复维护点、真实故障或交付摩擦，本热点在
本次 helper 收敛后即可暂停，不以继续拆分文件为目标。
