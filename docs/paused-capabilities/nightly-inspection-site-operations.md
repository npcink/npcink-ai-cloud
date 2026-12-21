# 巡检与站点运营分析：退役交接

状态：本地候选已删除执行实现。原设计可查 Cloud `3a8a5449` 的
`app/domain/cloud_batch_runtime/`、`app/domain/site_ops_analysis/` 和
`app/domain/runtime/service.py`。此记录不授权重启服务。

过去 WordPress 负责计划与选材，批次按 `whole_run_offload` 入队，Cloud 汇总每项结果、
部分失败和晨报；另一份站点运营数据包走专项分析。失败项重提需要新幂等键。两者都不是通用模型调用所需能力。

- 去掉 Cloud 专项契约、执行、`POST /v1/runs/{run_id}/retry`、巡检内部诊断及 Addon 提交和重试方法。通用 Provider 重试、队列及按 run_id 查询不变。
- 原 Toolbox `8feea387` 从 `/nightly-inspection/cloud-batch/recent` 通过 Provider 和 Addon `23e9e43` 读取 `GET /v1/runs/nightly-inspection/recent`。已删除三仓查询、列表卡片、浏览器缓存逻辑与专项查询计划。Toolbox 的动态 ID 路由对旧集合地址直接返回 404，不会把 `recent` 当作运行 ID 发给 Addon。保留已知 ID 的状态与结果读取、同站点鉴权及本地站点检查；未清除用户存储或数据库。
- 权益报表保留原计量字段，但 available 固定为 false。不能用“未在暂停列表”推断服务存在。旧 ability、kind、profile 或 contract 命中任一标记均拒绝，避免旧队列或手工请求落入通用付费执行。
- 回归入口：`test_cloud_batch_runtime.py`（不入队、不计量）、`test_runtime_feature_pauses.py`（旧队列与历史读取）、`test_entitlement_routes.py` 和 `test_runtime_run_projection.py`。

若重新验证需求，先在 WordPress 明确用户怎样处理失败项、审阅和保存，再评估通用运行接口是否足够。不要恢复 Cloud 调度或写站权限。
