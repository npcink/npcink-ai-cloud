# Provider/account spend budget implementation v1

Status: active implementation note. This document records the runtime contract
implemented under ADR-055; it does not authorize a live provider call.

## DeepSeek 共用账户（2026-12-18）

在 AI 资源中只维护 `deepseek` 密钥，在外部服务中分别确认通搜和显式 Fetch 报价。搜索行不持有密钥。知乎开放平台用一份凭据，内容搜索和手动热榜分别确认。关闭分项移除相应报价；仅暂停连接保留报价。建议价来自 [DeepSeek 独立工具](https://api-docs.deepseek.com/zh-cn/guides/search/) 与 [知乎服务价格](https://developer.zhihu.com/docs?key=billing_price)，须核对当期合同，不覆盖自定义价格、不自动视限免为零价。

`deepseek_search` 是派发标识，不是独立预算账户。文本、通搜和抓取共享 `deepseek` 的 UTC 日月计数器；声明、重放和调用明细仍按原能力区分。切换前先停发，确认当前周期没有旧搜索计数器、在途预占或独立限额；不满足则停止，不能用新账户变相重置旧占用。备份连接和预算，更新后保存搜索行清除旧密文，核对报价、账户和实际路由。回退须先停发，不能恢复已消费额度或复用失效密钥。

## 操作者说明：AI 调用估算预算

配置入口：`/admin/service-settings?tab=provider-budget` → **AI 估算预算**。
页面内的 **估算预算怎么算** 提供同口径说明。

这里控制的是 Cloud 内部的估算预算，不是 API 厂商账户余额或实际账单。
普通文本调用使用当前模型单价和调用用量估算费用；不能连接厂商计费系统时，
无法确认真实扣费，预算上限也不能保证厂商实际扣费不超过同样的金额。
本设置不改变用户套餐价格、积分或 WordPress 的审批与写入。

1. **先设置上限**：在现有页面为执行服务商填写每日、每月人民币限额，两项须大于零、最多九位小数、各不超过 100 万元。新增弹窗先加入草稿，再点「保存估算预算」。可移除尚未保存的草稿行，不能删除已保存限额、关闭保护或把旧美元数字用作新草稿。连接 ID 不等于执行服务商 ID；无法核对原服务商时先处理配置归属，不删除旧限额。
2. **看提醒与占用**：提醒比例仅影响提示。日/月分别约束同一次调用，不能相加。占用包含估算和未结预留；已结算用量替换预留，不重复记账。超时或无可靠用量不把占用释放为零。修改上限不清空历史和当前占用；周期按 UTC，换算北京时间为每天 08:00 和每月 1 日 08:00。
3. **保存和生效是两件事**：收到新设置版本或保存冲突时，保留草稿，确认丢弃后才载入最新限额，不自动重试。配置保存不解除原生文本的接纳或 worker 派发硬停；原有旧运行口径及 USD／FX 退出另见[供应商 §48](engineering/provider-simplification.md#48-cny-06去掉旧写方再接入现有人民币账链)。

## 管理端单模型试跑：迁移条件（2026-12-17）

**历史反例（已替换）。** 试跑界面不展示估价，不等于后端已经不用价格。`model_tests.py` 传给 `claim_for_dispatch` 的旧费率仍影响派发前预占。合成反例：输出上限 2048、每百万输出 30 美元，仅输出就需 0.06144 美元；日月上限各 0.05 时必须拒发。直接删除费率会退回 0.05 的无价预占，反而允许发出。这里只是旧路径回归数据，不是建议报价或新增配置。

迁移时保留“超限零派发、无残留预占”断言，用受控人民币报价和日月预算替换旧计算，不能简单删字段。当前只接受唯一已验证 Responses 文本实例、当前版本的受控人民币报价和明确的人民币日月预算；无报价、混币、旧协议、过期或身份不一致拒发。未知用量与明确零价必须区分。已派发但用量不明时保留预占。见 [试跑回归](../tests/api/test_admin_model_tests.py)。

试跑不是能力验证入口。先独立完成能力验证和报价发布；只调用保存的连接、不给正文或上传图片开旁路。`claim_native_text` 成功且新回执授权后提交事务，再最多派发一次，输出上限 2048，不自动重试或回退。`native_text_settlement` 按上游用量核销。管理试跑不创建客户运行、金额事件或积分流水；临时诊断例外不能用于已持久化的业务运行。仅在试跑入口暂停视觉，不改变其他视觉业务。

## Runtime contract

The `provider_account_spend_budget` service setting is the single source of
native CNY spend limits, with explicit daily and monthly limits per execution
provider. Native pricing is required for the selected text and single-image
profiles in [hosted model defaults](../app/domain/hosted_model_defaults.py).
This does not enable every consumer or prove a deployment. Unpriced external steps stop before dispatch even with disabled, absent or
permissive settings. See [current scope](engineering/provider-simplification.md).
Claims use the existing
attempt identity and separate UTC day/month scopes. Replay does not create
another reservation or authorize another send. A provider timeout or unknown
response retains the conservative reservation; this is not supplier billing
or automated reconciliation.

The existing `PATCH /internal/service/admin/service-settings/provider-account-spend-budget`
accepts only explicit CNY limits and the `expected_revision` from GET (`null`
only for initial creation). Example request:

```json
{
  "expected_revision": null,
  "warning_ratio": 0.8,
  "providers": [{"provider_id": "deepseek", "daily_cny": 5, "monthly_cny": 100}]
}
```

Saved entries are keyed by the exact execution provider ID. Revision checking
and replacement happen under the same settings row lock; omitted saved
providers, an unreadable saved provider map, mixed units, zero, disable requests,
and stale revisions are rejected. Existing receipt and account scopes do not move. Old
connections and USD limits never fund new dispatches.
Data cleanup and actual activation require separate approval.
The change has no schema migration. Before any real CNY save, source rollback
can revert the API, service and page as a unit. After a save, reverting source
is not a data rollback: never feed CNY limits to the old USD writer. Any
restoration of real settings must be authorized separately and based on a backup.

The warning threshold is observable in logs and counter state. A new claim
that would exceed either limit fails with `provider.budget_exceeded` before
the provider adapter is called. The counters and claims are transactional and use row locks, so
concurrent requests cannot reserve beyond either limit. Usage reconciliation
replaces the reservation with the adapter's usable cost value. That value can be usage multiplied by configured model rates; the
internal settlement amount is not evidence of a supplier-confirmed charge.
The replacement can raise or lower occupancy. An unknown provider outcome
deliberately keeps the reservation. The pre-dispatch estimate is not a
guarantee about the supplier's final bill or a strict post-reconciliation cap.

Verification is local-only: SQLite claim/replay/exhaustion tests cover the
state machine. No real payment, sandbox payment, provider budget, or production
deployment is part of this evidence.

## 历史：默认值的维护入口（2026-12-15，简化 09）

以下为切换前验证；P2e 的保存契约和页面以文首为准。

HTTP 空载荷、内部保存、后台读取和执行器原来分别写预警比例、无价预占金额及是否要求配置。后端只改 [provider_budget.py](../app/domain/runtime/provider_budget.py) 的 `DEFAULT_WARNING_RATIO`、`DEFAULT_CONSERVATIVE_UNPRICED_COST_USD`、`DEFAULT_REQUIRE_PROVIDER_CONFIGURATION`。未改既有值、显式 false、存量设置、实际扣费或阈值。输入拒绝、历史脏值投影、运行时保守处理不是一个动作。前端占位与旧响应兜底见下方 14，不让浏览器成为执行策略来源。

空 PATCH 与未配置读取的默认值对照改前后通过，API schema 未变，验证范围见[全仓进度表](engineering/system-simplification.md) 09。回退同批 API、设置与预算实现，不写库。只有版本化契约明确不同才拆出独立缺省值。

## 历史：前端表单（2026-12-15，简化 14）

原来页面初始化、旧响应和字段缺省各写一份值，新增和保存再分别判断日/月上限。现在只改 [service-settings-model.ts](../frontend/src/features/admin/service-settings/service-settings-model.ts)：`BUDGET_FALLBACK` 和 `buildProviderBudgetForm` 给旧数据及初始占位；`newProviderBudgetRow` 每次创建独立草稿；`budgetLimitIssue` 只判断单个限额。新增仍先报任一格式错误，再报付费零值；页面保存仍逐字段反馈，允许测试账户显式零值，不接受空白。SMTP 端口、超时和站点重连天数的表单缺省同样在此维护。缺省不是校验上下界，也不是服务端授权。读取失败、运行统计不可用、显式 false 和保存后待回读绝不改成正常默认值。

改前模型测试 22 项、改后 24 项；PC 证据见[台账](admin-information-hierarchy-implementation-ledger.md#服务设置等价简化2026-12-15)。回退本批仅还原浏览器实现；仅在新增与保存产品规则分化时拆开校验。不要为同步旧客户端常数增加配置 API。

### 试跑复核补充（2026-12-17）

上游明确返回不同型号时，先去掉请求目录的一层 Cloud 命名空间，再逐字比较，冲突报 `model_test.model_mismatch` 并保留预占；不按另一型号的用量套用当前报价。只接 `feature=text`，连接上还有未消解的报价覆盖或独立预算也保守拒绝。管理试跑、目录身份、原生预算及计量等七个文件联合离线 270 项通过，PC 模拟 6 项通过，不代表真实报价、扣费或 M4 验收。

## 知识库向量派发

- `deterministic` 不派发。开发用 Ollama 必须有同站同运行的父记录和预算守卫，每段核对专用适配器与连接，首段检查既有声明防重放。保留调用用量记录，不产生商业预占。此例外不适用于任意无密钥地址。
- 硅基流动文本向量只走 `execute_embedding_segment`，按冻结报价逐段检查日月人民币余额；前一段成功不是下一段的授权。测试 `test_second_segment_must_fit_remaining_cny` 使用合成报价，第二段超限时仅有第一段的两条预算声明和一条调用记录。
- `test_site_knowledge_budget_attempts.py` 覆盖未知来源、缺失或错配的上下文、旧声明及本地连接漂移。此变更不切换模型、不重建索引，也不代表线上向量已验收。
