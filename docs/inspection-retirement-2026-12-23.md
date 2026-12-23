# 内部开发决定：撤销夜间巡检权益投影

基线 `384d3ac6`。Toolbox ADR-023 `77864cb` 取消了专用调用方；Addon 同名决策撤销本地消费。旧部署仍需先切换 Toolbox、Addon，再切 Cloud。内部无真实用户，不再把暂停执行、剩余固定为零的历史概念包装成可用权益。不是取消真实计费，也不是搜索加速结论。

原链路：`plan_catalog.py` 和旧 metadata → `_billing_mixin.py` 套餐摘要和 batch_limits（nightly_inspection_runs_per_period / retention_days / payload_modes）→ `_build_pro_cloud_runtime_state` 扫描历史 meter events 统计 nightly_site_inspection → 用量、`_runtime_mixin.py` 策略与快照 → `app/api/routes/entitlements.py` 的 `/v1/entitlements/current` 输出 `pro_cloud_runtime`（含 max/used/remaining、contract_reuse）。计划撤销以上专用派生和序列化，而非隐藏 UI。旧原始 metadata、历史快照及账本不清库；不改变通用批量限制、计费、签名、隔离、旧执行拒绝或历史证据读取。手动检查走 Toolbox Site Check，真实费用查 Cloud 用量与账本。

验证计划：旧套餐及历史事件不再派生额度，套餐基准、鉴权、用量、执行拒绝和计费回归；跨仓按精确 SHA 另验。若存在未覆盖的实际客户端或计费异常，停止切换并先恢复旧 Cloud 版本，再回退客户端，不恢复付费执行。仅在批准新的真实无人值守需求且明确费用、权限与恢复责任后重开；历史文档和旧字段不是恢复依据。

补充核查：`CommercialUsageQueries.list_runtime_usage_facts` 仅被 `_runtime_mixin.py` 的巡检投影调用，曾按站点、订阅和账期读取整期事件轻量列。计划连同专用查询删除，避免普通运行准入为已撤销权益读取历史；保留 `list_usage_meter_events` 完整明细和 `list_runtime_credit_facts` 真实扣费读取，验证账本排序、舍入、回滚及旧事件可读。不据此推算端到端耗时。

## 2026-12-23 本地结果（归档 `1320e6a5`、`bfc09797` 后的实现）

已删除上述派生、查询与响应字段，同步套餐夹具和当前契约，旧设计标为历史。`app/`、`frontend/src/` 无旧额度字段或 `list_runtime_usage_facts`。`credits.py` 中的执行类型仍用于历史费用归类，暂停与拒绝策略不改。新旧套餐测试覆盖批量上限仍为 25、历史事件可读、权益不再输出，非实付测试。

- Ruff、`git diff --check` 通过。pytest：`tests/api/{test_entitlement_routes,test_service_routes,test_admin_site_billing_read}.py`、`tests/domain/{test_commercial_runtime_light_reads,test_subscription_commerce,test_runtime_feature_pauses,test_ai_credit_policy,test_commercial_credit_ledger_queries,test_credit_cost_scenarios}.py`、`tests/contract/test_nightly_site_inspection_contract.py` 共 282 通过，8 项因未配置专用 PostgreSQL socket 跳过。
- 119 快检 API `4243b0e2364d`、Web `710a4b401bb6` 不是本次部署证据。插件文件存在漂移，未切换。未做前端整套、跨仓 SHA 矩阵、独立高风险审查、CI 或生产验证。切换前按上述顺序复核，不把本候选当已上线契约。
