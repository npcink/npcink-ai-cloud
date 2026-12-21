# V35–38｜积分批次修复与历史兼容取舍

基线 `c1e3e4d4`，改动前独立记录。范围为既有积分读写的查询方式，不增加产品、额度或支付规则。沿用 [V31–34 夹具](runtime-catalog-reduction-v31.md)，已经重现 100 单首次修复 / 同日再查 / 过期后 304 / 204 / 203 次 SELECT；同日余额 8000，过期后 0。

## V35–36 逐单查询与修复边界

`_payment_mixin._paid_credit_balance_in_session` 及 `_runtime_mixin` 付费消费前都调用 `_ensure_paid_credit_grants_from_ledger_in_session`。原先逐条购买调用 upsert 查订单批次，再按订单累计退款逐单查批次、算增量、加锁退款。已过期也重复读。缺批次的样本证明不能直接删除修复；尚未核对任何现有库，不能假设全量一致。

计划保留流水语义，把正常路径改成按账户批量比对，只有缺失或退款落后才进入修复。按订单分批、先锁本账户订单再复核批次；并发补齐不得覆盖已消费余额，锁后重算退款差额。未匹配本账户订单不补写。保留到期顺序、原始精度、额度上限、付款通知及消费事务，不加标记、后台任务、跨请求缓存或迁移。仍需读历史流水，不宣称成本与历史无关。

验证：空账户、缺失、重复校验、部分退款、已消费、过期、异常/跨账户引用、回滚、锁及大批次；同夹具复测。回退恢复该函数与仓库原实现，不删修复数据、不反向重放账本。只有独立对账证明存量完整且写入、退款、并发与故障恢复均可保障，并另获批准，才移出请求；如余额或隔离回归，停止推广并对账。

## V37–38 兼容和配置筛查（不按名字删）

基线 `git grep -ilE 'legacy|backfill|deprecated|compatibility|retired'` 在 app / cli / scripts / frontend/src / tests / deploy / migrations 分别命中 62 / 0 / 11 / 20 / 145 / 17 / 14 个文件。为候选计数，非逐文件判废。重点核对以下调用方：

- `run_lifecycle._legacy_request_matches` 对旧幂等记录校验执行控制与保存路由；`portal._allow_portal_legacy_unscoped_payment_orders` 核对账户范围。前者有旧请求兼容测试，后者是权限判断。不删除。仅在证明旧记录不存在且替代拒绝路径通过后重议。
- 迁移 0024、0076、0095 等属于数据库升级链；运行数据与服务密钥重加密有独立运维入口。不能据开发阶段推断无存量，保留迁移、解密恢复与专用测试。
- 对 `app/core/config.py` 的 Field 名检索其他 app 文件，只有配置内引用的候选为九个旧凭据字段和 `openai_sample_catalog_profile`。旧凭据名用于禁止环境密钥；样例字段不再选模型，但生产 Compose 仍传入，非开发环境必须拒绝。保留验证及 `test_security_config_contract`、`test_hosted_upstream_providers` 负例，不恢复样例目录覆盖。后续须证明部署输入已退役且错误配置不会静默通过才删。
