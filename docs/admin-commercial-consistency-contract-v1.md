# Admin 商业目录一致性契约 v1

范围：套餐活跃计数与订阅下钻，以及订阅读取证据。
这是现有商业路径维护，不开放新销售能力，不改变价格、权益、资格、试用或订单快照。
遵守[商业阶段边界](engineering/commercial-development-next-stage-v1.md)与
[Admin 信息层级规范](cloud-admin-visual-information-architecture-review-standard-v1.md)。

2026-12-20：自选数量购买替代固定商品，[现行契约](engineering/early-user-growth.md)不再提供目录编辑与确认。下方历史记录不是现行接口。

## 订阅读取证据（第五批组 3）

订阅队列与详情在采用响应前验证真实 serializer 的消费字段，不把缺失集合、
风险计数、预算或用量解释为空目录、0 或稳定状态。

- 队列验证必需 items/total/summary/filters/pagination 与原请求范围；风险排序仍由
  后端负责。summary 在风险过滤和分页前计算，不要求其总和等于 total；合法空页、
  越界空页和真实 0 保留。页长必须为 `min(limit, max(total - offset, 0))`，
  不能采用空首页但 total>0 或有行但 total=0 的坏元组。失败刷新保留旧结果、旧范围和成功读取时间并常显陈旧。
- 详情必须匹配路由 subscription_id 及账户/套餐/coverage 关系。account、plan、
  plan_version 可以明确为 null，此时保留有效指标、标记待核实并阻止依赖操作；
  缺字段不伪造空对象。当前 published plan version 可不同于订阅存储版本，按父套餐
  验证；不改变实时参数策略。meter 聚合可以稀疏，Token 读取 budget_state.tokens
  的权威 current_total，不能用不存在的 usage.tokens 补 0；limit <= 0 仍合法。
- covered_sites 单独验证：坏集合数量未知；坏条目、重复目标双方及跨账户条目逐项
  标明不可用，有效详情和站点继续可读。坏站点不生成链接，依赖操作保持禁用。
  billing 条目必须有唯一站点、有效状态及匹配站点的 snapshot（missing 时为 null）；
  三类计数与条目一致，聚合按 stale→missing→fresh，next_action 仅在非空 stale/missing 时为既有重建操作。
  covered 集合完整时核对 billing 的 eligible 站点及 latest snapshot 的覆盖站点关系，
  archived/released 排除在 billing 外；covered 自身损坏仍局部隔离，不用不完整集合做跨集合拒绝。
  两份 snapshot 投影来自同一 per-site map：非空 billing snapshot 的 ID、订阅和消费的 totals
  必须与对应 latest snapshot 一致；missing 必须对应 map 无该站点，fresh 必须属于当前订阅。
  此内部一致性检查不依赖 covered 完整性；只有站点会员关系使用完整 covered 集合。
  历史 stale snapshot 的账户、订阅及存储版本不强制等于当前对象或 live version。
- 队列检查器没有快照、部分站点缺快照或 totals 缺 cost 时显示未知；只有明确完整的数值证据才能显示金额，显式 cost:0 保留。
- 只有当前有效的客户或站点范围才挂载审计面板；已验证 account 优先，summary/trail
  均保持 account 范围，不叠加首个 site，也不信任响应中的任意链接或请求全局审计。
  原查看审计记录入口保留。路由切换隔离旧 GET、错误、POST 完成及其读回。
- 重建仍使用既有目标端点和幂等策略；本组只验证证据/目标并保护成功后的读回。
  写入成功但读回损坏时保留待确认与旧详情，只有一个 GET Retry，失败重试不再 POST。
  未扩展 S03 的未知提交恢复、新 key 或持久化协议。

隔离 mock 浏览器和合成 SQLite API 响应只证明本地消费行为。SQLite 导出观测段
33 条 SELECT 不代表真实客户数据库全链零写。严格浏览器里的部分 header RSC
200→ERR_ABORTED 仍为失败；历史基线同签名不构成自动豁免。
本地交接与反例见[组 3 记录](history/engineering/2026/admin-subscription-evidence-2026-11-02.md)。

## 套餐活跃集合

`ADMIN_ACTIVE_SUBSCRIPTION_STATUSES` 是计数与下钻的同一来源：
`trialing / active / past_due / suspended`。它表示既有目录活跃口径，
不等同于付款成功或全部订阅健康。

- 活跃数字链接：`/admin/subscriptions?plan_id=…&risk=all&status_group=active`。
  全部订阅链接保留，只带 `plan_id` 与 `risk=all`。
- `status=active` 仍仅表示单一状态；`status_group=active` 表示上述四状态集合。
  不支持的集合由 API 拒绝，集合与单状态同时提交返回 400。
- 服务端在汇总、风险筛选、排序和分页前应用集合，计数与明细口径一致。
  仍保留原有 500 条队列范围上限，超过时明确报错要求缩小范围，不伪造部分总数。
- 当前集合及其四状态说明常显；刷新、排序、分页保留集合。
  选择单一状态、全部状态或清除筛选时移除集合，不留下隐藏的交集条件。
- 计数与明细分别读取时仍可能因真实订阅变动而变化；此契约不承诺跨请求冻结快照。

## 验证与维护经验

验证单状态兼容、组合筛选拒绝、活跃计数、分页去重及 PC 下钻范围。

证据状态须分别报告本地、CI、M4、合并与生产。文档和静态断言通过不等于视觉验收。

## 2026-10-30 本地交接记录

基线：`a5347b41`。角色为 builder，合并与共享 M4 由「目标规划」会话持有。
本批不修改客户额度页面、共享 Admin 台账或兼容矩阵；翻译文件经原持有人明确交还，
只追加商业独立键，集成时保留额度告警批次的三个英中键。

本地证据：

- 66 项定向后端测试通过：并发初次保存、旧目录、已有版本、同一时钟、
  审计失败回滚、API 409、四状态计数与分页，以及既有支付/销售/套餐路径。
- 完整 Ruff、5 个改动源码文件 mypy、前端类型检查、定向 ESLint，
  `check:admin-ui` 结构/类型/静态门禁通过。
- `check:admin-ui:visual` 注册矩阵 197 项通过。随后对取消冲突弹窗后的目录提示、
  套餐两个入口分行做最终调整，重建后三页 28 项通过；最后区分目录提示与草稿提示文案，
  重建后积分包 7 项再次通过。未更新任何截图基线。
- 已目视核对 900×800 PC 的冲突编辑器与活跃集合页面；集合状态及说明常显、
  草稿值可核对、恢复入口可见。另有 1440×800 集合截图。
  本地图片保存在 `.tmp/commercial-consistency-evidence/`，可由相关浏览器 spec 重建。
- 五轴自审：原子写入与审计同事务；保持现有鉴权与订单快照；无迁移、依赖或新增外部调用；
  沿用服务端分页、风险汇总与队列上限；冲突恢复不自动重放旧目录。

待集成方完成：刷新最新 master，叠加保留客户额度翻译与台账，运行隔离 PostgreSQL
三场景并发用例、CI 和 M4 候选/接受验证，提交合并结果。上述本地证据不代表这些状态已完成，
也不代表操作者视觉接受或生产已部署。


## 集成完成记录（2026-10-30）

上述 builder 记录保留其交接时点状态。集成后 [#1320](https://github.com/npcink/npcink-ai-cloud/pull/1320)
已合入 `71cef1bd05383a50ed19f30a2a764a53f80bfa7e`，最终 source `af5e985b`
完整 CI `40999318446` 通过。真实 PostgreSQL 三场景各一胜一冲突、唯一成功审计
通过；本地 28 项 PC 浏览器和 CI 注册矩阵 198/198 通过，无新 golden。

clean master 推广 #1320 后 M4 为 accepted、source `71cef1bd`、frontend
`178bac9f`、`source_dirty=false`；实际套餐 2 → 2 与目录读取只读复验通过。
[Admin 台账最终回执](admin-information-hierarchy-implementation-ledger.md#最终交付回执2026-10-30)
记录完整状态、证据入口、协作交还与回退。未在真实目录制造冲突，未部署生产；
旧页面 409 后显式刷新、前后端成套发布、原队列上限与实时数据限制仍适用。
