# V31–34｜普通请求的目录读取、历史回填与计量

基线 `82bdce24`，沿用 [V27–30 的签名离线夹具](runtime-request-reduction-v27.md)。本地第一次成功、换 nonce 幂等命中、重复 nonce 拒绝分别为 88、19、12 条 SQL。以下为改动前调查与计划，不是上线结果。

## V31 历史回填（只读，保留）

`commercial/mixins/_payment_mixin.py` 的正常购买同时记 `credit_purchase` 流水并按订单 upsert 授予批次；退款写 `credit_refund`，新成功时冲减批次。`_ensure_paid_credit_grants_from_ledger_in_session` 则按账户不限条数扫描这两类历史：从有到期时间的购买重建缺失批次，按订单合计退款，仅补正差额。调用者不仅有 `_paid_credit_balance_in_session`，还有 `_runtime_mixin.py` 实际消费付费积分前的分配。直接删可能导致少算余额或消费已退款积分。内部开发不证明所有库存数据一致。

只有另获授权、核对各库购买与批次、累计退款、已消费额、到期和余额一致，并证明重试、并发和缺批次时能安全处理，才考虑移出请求。不要把余额查询当只读审计命令，不补跑真实账本。

## V32 一次检查合并一次读取（拟实施）

`routing/service.py` 的 `RoutingService.resolve` 选路一次，`frozen_text_routes_match` 在准入和派发分别复核。三次都在 `CatalogRepository.list_instances_by_ids` 后取 `models_by_id`，首次成功样本共六次 SQL。`api/routes/service.py::_validate_hosted_runtime_profile_payload` 保存候选也有同样的两步读取。改为同一条实例左连接模型的查询，每个时点重新查；保留绑定顺序、重复 ID、跳过未知实例以及区别模型缺失的行为。单表方法仍有独立调用者。能力证据独立按当前指纹、时效和类型校验，不能将验证通过等同于允许派发；不缓存、不开新能力、不改报价或路由优先级。

验证空集合、乱序、重复和不存在的 ID、失效证据、禁用、模型退役、配置保存、准入后漂移、幂等与签名拒绝。多实例共用模型时 JOIN 可能多传模型字段；若实际负载表明回退，或缺失项、撤销、顺序及错误语义有变化，恢复上述三处的两步查询和对应测试，不需要迁移。除非有新证据，不合并不同授权时点。

## V33 计量（只读，保留）

首次成功样本中，8 次用量事件 SELECT 含一次准入事实、一次受理去重和六次调用指标去重；7 次积分流水 SELECT 包含准入、两次历史扫描及受理和调用时分别查重与核算。`record_provider_call_usage` 用持久调用 ID 和指标名去重，已记调用提前返回；重试是不同尝试，已知零成本和未知不可混合。`commercial_usage_repository.record_usage_meter_event` 不只是读数。不得为降低查询数省掉幂等、平台承担故障、缓存计量或积分分配。仅在可证明事务一致性且获商业路径授权后重新评估。
