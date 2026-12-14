# Cloud API 商业服务构造入口收敛（2026-12-14）

状态：工程记录；[草稿 PR #1519](https://github.com/npcink/npcink-ai-cloud/pull/1519) 用于 CI 和评审，创建时未合并、未更新 M4、未部署生产。
原始基线：GitHub `master` `5b2e75eb`；本地复验基线：`2b6e977f`（#1518）。

## 为什么改，删了什么

`app/api/commercial_route_support.py` 已提供 `get_commercial_service(request)`，
从请求的 Cloud services 取 `database_url` 和 `settings`，每次调用构造一个
`CommercialService`。但下列三个入口仍各存一份相同构造逻辑：

| 移除的定义 | 原调用方 |
| --- | --- |
| `app/api/portal_session.py` 的 `get_commercial_service` | Portal 会话投影 `serialize_portal_session`、`admin_ops.py` 的后台登录授权查询 |
| `app/api/routes/entitlements.py` 的 `_get_commercial_service` | 当前权益、账户额度摘要 |
| `app/api/routes/commercial_subscriptions_admin.py` 的 `_get_commercial_service` | 后台订阅读取、上架状态、快照重建与审计，以及 `commercial_payments_admin.py` 的订单及退款路由 |

以上调用方已直接使用共享工厂。`routes/open.py`（公开套餐目录、支付宝通知）
和 `routes/auth.py`（后台会话授权复核）也不再借道 `routes/service.py` 私有别名。
现在变更这组入口的构造参数只改共享工厂一处；没有新增包装层、缓存或单例。

本批次只删除内部重复实现和多余导入，未删除任何 API 或商业能力。路由注册、调用时机、
设置注入、服务实例生命周期、鉴权、支付/退款分流、试用、权益、计费、幂等、事务、审计及
错误响应保持原样。不迁移支付路由还在使用的审计、回执和错误辅助函数，不改
`routes/service.py`、`routes/portal.py` 或领域层的服务装配，也不与 Portal 账户审计、
额度包 overlay 这两个本地批次混合。WordPress 集成契约未变。

## 本地验证

基线和修改后均通过这 195 项现有 API 测试，未发起真实支付或 Provider 调用：

- `pytest`：`test_web_routes.py`、`test_open_payment_notify_routes.py`、
  `test_entitlement_routes.py`、`test_portal_sessions_routes.py`、
  `test_portal_session_registry.py`、`test_admin_payment_refunds.py`、
  `test_admin_plan_sale_availability.py`、`test_service_routes.py`（均位于 `tests/api/`）：193 项通过。
- `pytest tests/api/test_portal_routes.py -q -k test_open_plan_catalog`：2 项通过（匿名套餐目录和依赖不可用时的 503）。
- 在 `test` 环境用独立 Python 进程分别导入七个变更模块和 `app.api.main`，8 个入口均通过。
- 核对 `app/api` 中相同构造表达式收敛为共享工厂一处；`check:changed`（含 Ruff、mypy 和发布策略静态检查）及文档可达性检查通过。

## 更新基线后的本地复验

对照 GitHub `master` `2b6e977f`，在该基线的独立源码快照和重放工厂补丁后的
任务工作树中分别重跑上述同一组 API 测试：两边都是 193 + 2 项通过。
重放前后的应用代码补丁等价；8 个独立进程导入、`check:changed`（Ruff、mypy、
发布策略）和文档可达性再次通过。两边均有相同的 Starlette TestClient 弃用提示。
未纳入 Portal 账户审计或额度追加包覆盖清理，也未发起真实支付或 Provider 调用。
本次授权只覆盖本地复验，不含远程 CI、合并、M4 或生产。

## 草稿 PR 的行为回归

首轮 CI 的维护性门禁要求应用代码变更携带一项行为测试，不以运行现有测试代替。
`tests/api/test_admin_plan_sale_availability.py` 现通过真实的测试 HTTP 路由验证：
后台下架 Plus 后匿名目录显示不可售，恢复后重新可售且显示原价。该行为测试在
`2b6e977f` 基线和工厂收敛候选上均通过。没有修改应用代码或放宽 CI 门禁。

## 停止与回滚

不因 Mixin 大或其他 Runtime 入口代码相似继续拆分。只有发现新重复规则、故障或明确的
维护阻塞才重启排查。本批次可单独 revert，不需要数据修复或环境变更；本地验证不能替代
CI、合并、M4 或生产验收。
