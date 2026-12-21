# 管理后台精简与冻结原则 — 2026-12-02

Status: 已确认的运营决策记录。不是代码删除，不是解冻授权，也不改变当前产品实现。

- 日期：2026-12-02（Asia/Shanghai）。
- 确认依据：原则确认 t50s689；文档落盘确认 t51u。操作者随后同意按源码核对结果修正文档，并独立提交。
- 原记录基线：`ui/admin-typography-icons-batch1` @ `ff4b1281`；事实校对基线：Cloud `master` @ `2c2235d7`，不把原分支的排版改动带入本批。
- 本批实施范围：仅决策记录与文档入口。产品代码、i18n、UI 规范、契约与测试均不改动。

相关既有文档（本记录不取代它们）：

- 可恢复暂停机制与保留实现：[Reversible Feature Pauses v1](reversible-feature-pauses-v1.md)
- 发现类专项暂停细则：[SEO Specialist Runtime Pause](seo-specialist-pause-v1.md)
- 2026-10-27 开发优先级冻结：[Phase 1 编辑价值优先决定](engineering/phase-1-scope.md#value-first-development-decision-2026-10-27)
- 当前立项与维护边界：[Phase 1 能力开发边界与暂停取舍](engineering/phase-1-capability-development-boundary.md)

## 本文是什么，不是什么

这是一份供操作者与其他 AI 共同使用的运营决策。它记录：哪些管理后台与相邻产品能力继续冻结、哪些相邻面停止产品化或停止扩张、哪些内部接口应保留，以及哪些事项必须另做确认后才能改。

本文不是：

- 删除代码、API、任务定义、页面或历史数据的授权；
- 解冻授权，也不是「现网已经加载这些暂停」的证明；
- 对生产或预览实际流量的断言（源码和配置能证明定义、调用方或启动范围，不能证明某个环境有实际请求或任务执行）；
- 排版、文案密度或 Quiet UX 批次的变更说明。Batch 36（`ff4b1281`）及此前 UI 批次不在本记录范围内，也不因本文重做。

## 五条已确认原则

1. 已经暂停的能力继续冻结；现在不删除其代码。
2. 微信登录与微信支付：不做管理配置，不以已上线/已交付的方式呈现；保留空的预留回调。不改动支付宝与 QQ 登录。
3. 单位经济学：暂停继续产品化（共享账本、自动对账等）。本地账单明确推迟（「怎么处理再说」）；本轮不建议隐藏或替换它们，也不拆用量/收入 API。
4. 质量看板（Agent 反馈 vs 编辑助手质量）与三个专项观测页维持现状；只停止继续扩张。本轮不合并。若将来提及合并，只作为后续选项，不是已决定的变更。
5. 保留「无管理界面的内部 API」与已暂停实现；仓内与跨仓依赖见下文。没有 Admin 页面不是退役依据。

## 已冻结能力：继续停什么，必须保留什么

下列能力继续冻结：不解冻、不补管理控制台或新入口、不重新挂回导航。恢复只能通过经过审查的源码变更，并做当前使用方验证；重连、刷新缓存或沿用旧配置不能恢复可用性。可恢复暂停文档**并不声称生产环境已经加载这些暂停**。

### 运营诊断助手（Operations Advisor）

- 开关：`OPERATIONS_ADVISOR_PAUSED = true`（后端 `app/domain/advisor/availability.py`，前端 `frontend/src/features/admin/ai-advisor/availability.ts`）。
- 导航与命令面板隐藏该入口。书签 `/admin/ai-advisor` 只显示暂停说明并链到运行诊断，不挂载工作台，也不请求 `/api/admin/advisor/*`。
- 多数顾问 API 在暂停时返回冲突/不可用；2026-10 的暂停政策写明，已认证的摘要历史与价值证据仍可只读。因此 `GET /advisor/ops-summary-history` 与 `GET /advisor/ops-summary-value` 目前没有暂停拦截。是否改为同样冻结，须另确认（见「本轮范围之外」）。

### 夜间巡检 / 站点运营分析

- 键：`PAUSED_RUNTIME_FEATURES` 中的 `cloud_inspection`，覆盖 Cloud Batch Runtime 与 site-ops analysis。
- 新执行与巡检重试均经过 `RuntimeService.execute()` → `require_runtime_available()`，应返回 `runtime.feature_paused`。权益中的 `nightly_site_inspection` 已标为不可用。
- 不要为巡检补管理控制台。只读观测与 `/v1/runs/nightly-inspection/recent` 等历史读取接口保留。

### 文章音频生成

- 键：`audio_generation`。`POST /internal/service/admin/audio-jobs` 在暂停时拒绝新建；运行时执行同样拦截。
- 不要做音频工作台。`GET` 最近任务与按 run 读取的历史接口保留，供可能的历史对账或手工查询。浏览器管理代理按现有合约不得再暴露 audio-jobs 路由。

### 高级批量媒体

- 键：`advanced_media`，覆盖 media batch plan、media governance audit，以及非下方例外的 `media_derivative`。
- 不要恢复高级批量规划、治理审计或优化编排入口。

**明确排除（不属于这项冻结）：**

- `processing_purpose=save_as_new.v1` 的单图「另存为新文件」预览/衍生（见暂停文档 2026-11-12 例外）；
- 媒体处理观测页 `/admin/media-observability` 及其所观察的基础衍生健康数据。

不得把上述排除项连同高级批量媒体一起冻结或拆除。

### SEO / AEO / GEO 专项任务

- `PAUSED_DISCOVERABILITY_TASKS` 十个 id：`meta_description`、`seo_title`、`seo_headline`、`seo_description`、`seo_metadata`、`aeo_summary`、`answer_summary`、`geo_summary`、`structured_data_hints`、`content_discoverability`。
- WordPress 操作校验拒绝上述任务（`wordpress_operation.feature_paused`）。`editorial_notes` 若审查类型全是 seo/aeo/geo 同样暂停；混合类型去掉这三类后可继续。
- 不要新增发现类专项任务或为其做管理入口。任务定义与暂停集合保留。Addon / Toolbox 有平行暂停说明，恢复须按 Cloud → Addon → Toolbox 的既有顺序单独决策。

### 必须保留的实现（现在不删）

暂停开关、能力与任务定义、领域实现、管理页面与 API、只读历史或观测接口、权益上的「已暂停」声明、相关合约测试，以及既有暂停文档。

保留原因：既有政策承诺可按「源码变更 + 当前使用方验证」恢复；现在删除实现等于放弃这条路径。同时，仓库不能证明现网进程是否仍会打到只读或拒绝路径，故删除会有未核实的外部依赖风险。

## 微信登录与微信支付立场

代码与开放回调当前是「已预留、未启用」，不是已上线能力：

- `GET /open/auth/wechat/callback`：预留，失败关闭（`open.wechat_login_not_enabled`）。
- `POST /open/payments/wechat/notify`：预留，失败关闭（`open.wechat_payment_notify_not_enabled`）。
- `WeChatPayPaymentGatewayProvider` 列入支持提供方，但走模拟网关，无真实下单实现。

管理后台没有微信登录或微信支付配置页。服务设置里「门户公开地址」说明提到这些回调用于生成 QQ、微信登录和支付通知地址——说的是 URL 用途，不是宣称微信已上线。

Portal 的 `portal.usage.payment_orders_provider_note` 在 `frontend/src/lib/i18n.ts` 仍留有「已预留支付宝 / 微信支付」和 “Alipay / WeChat Pay ready”。Cloud 主线及原文档分支的前端源码均未发现页面引用该键，旧展示已移除。这是残留翻译键，不是当前客户可见文案的证据；本批不改 Portal 或词条。若以后证实某个页面仍误导客户，再单独修正具名入口，保留支付宝能力与历史订单标签。

维持不变：

- 保留空的预留回调，避免误配时从「明确未启用」变成 404；
- 不做微信管理配置，不以已上线方式呈现或扩展；
- 不改动支付宝与 QQ 登录；
- Portal 里按提供方显示「微信支付」的标签可保留，以免历史或模拟订单无法显示。

## 单位经济学

页面 `/admin/economics` 维持现状。继续使用 `/api/admin/economics/usage-by-family` 与 `/revenue`。供应商账单仍存在浏览器 `localStorage`（`npcink_economics_bills_${month}`），本轮不改存储，不隐藏，不替换为服务端账本。用量/收入 API 必须保留。该页是估算工作台，不是计费或财务系统的真实来源。

明确停止继续产品化（不是删除现有页面或接口）：

- 把本地账单做成服务端共享账本，或多浏览器、多操作员同步；
- 自动拉取或对账供应商发票；
- 把该页当成开票、结算或正式财务报表来源；
- 自动导出到会计工具、定时对账任务或审批流；
- 新的经济学看板或「经营分析」扩展。

## 质量看板与专项观测

维持不动：

- `/admin/agent-feedback`
- `/admin/usage-statistics?view=quality`（编辑助手质量）
- `/admin/plugin-observability`、`/admin/media-observability`、`/admin/vector-observability`
- `/admin/usage-statistics`、`/admin/troubleshooting`、`/admin/audit`

只停止扩张，不要新增：

- 第三套质量看板；
- 新的专项观测控制台（包括不要为 `image-source-metrics`、`abuse-guard`、夜间巡检再做管理页）；
- 更宽的治理或告警排序（与 2026-10-27 phase-1 已划出的范围一致）。

两套质量信号样本不同（运营标注 vs 编辑助手会话结果），不要合并采纳率或样本分母。核对编辑采纳时用编辑助手质量；排查运行问题时从运行诊断进入相应专项页，审计继续用于核对事件。若同类排障反复因入口难找、切页丢失站点或时间范围而受阻，先修跳转和筛选传递，再考虑是否需要单独评审合并导航。

## 只读依赖核对（Cloud 与已知跨仓消费者）

核对范围：无管理界面的内部 API 与已暂停实现，覆盖 Cloud 前端、worker、Compose、脚本、文档和测试。另核对巡检历史读取的 Toolbox（`dc0c5e61a0`）与 Addon（`dae28b281a`）源码。这里的「只读」指核对方式，不代表表内所有接口都是只读。

Compose 和 M4 预览脚本把 `ops-worker` 纳入启动范围，这证明配置了定时任务，不证明某个环境当时正在运行，也不证明有 HTTP 请求。预览和生产的运行状态、流量及已安装版本均未核实。以下均不得标「确定删除」。

| 对象 | 仓库内情况 | 建议 |
| --- | --- | --- |
| `GET /internal/service/ops/cadence` | 只读摘要。真正执行的是 `python -m app.workers.ops_cadence`（prod / runtime / dev compose；M4 亦启动 `ops-worker`）。任务含保留清理、观测清理、用量滚动、质量检测、诊断摘要、供应商健康、产物清理与对账、支付过期与退款对账等。管理前端不直接调用该 GET；概览就绪与 `GET /observability/summary` 在进程内调用 `build_cadence_summary`。运维手册、发布清单与 `scripts/production_performance_baseline.py` 会查该 GET。 | 保留为内部运维 API；worker 必须保留。不要为此新做管理台。 |
| `GET /internal/service/commercial-decisions` 与 `/summary` | 运行授权会写入 `commercial_decision_events`。顾问服务在未暂停时会读摘要。无管理页。仓库内调用主要是测试。 | 事件表与写路径必须保留。只读 HTTP 先保留为内部 API。若以后清理只读入口，须先核对运维脚本与手工排查习惯。 |
| `GET /internal/service/runtime/diagnostics/abuse-guard` | 请求压力/冷却的诊断投影。无管理页直连。测试与运维清单会提到。管理概览另有 `request_guard` 类信号，不是这个诊断接口本身。 | 保留诊断 API 与底层防护。不要补管理页。防护是否在现网产生流量，仓库不能证明。 |
| `GET /internal/service/admin/image-source-metrics` | 仓库内只有路由实现与 API 测试。管理前端无页面，也未并入媒体观测。 | 当时先保留；[H 批复核后已删除](paused-capabilities/observability-and-operations-review.md)，不补专项观测台。 |
| `POST /internal/service/runtime/retention/cleanup` | 手动触发。同类清理也是 cadence 任务 `retention_cleanup`。[运维手册](../deploy/OPS_PLAYBOOK.md)有 curl 示例。前端不调用。 | worker 与手动 API 都保留。这是运维能力，不是暂停项；自动清理是否实际执行、是否有人发出手动请求，未核实。 |
| `/internal/service/admin/audio-jobs` | `POST` 在暂停时拒绝；`GET` 可读历史。无管理页。有暂停测试与前端代理合约。 | 继续冻结创建与工作台；保留只读接口和实现。 |
| 夜间巡检只读与重试 | 内部 `GET /runtime/diagnostics/nightly-inspection`；面向站点的 `GET /v1/runs/nightly-inspection/recent`（`runtime:read`）有跨仓源码消费者：Toolbox `Provider_Nightly_Inspection_Service.php` → Addon `includes/bootstrap.php` → `class-cloud-runtime-client.php` → Cloud。Admin 前端不直连；实际流量未核实。重试走 `execute()` 并受暂停约束。 | 继续冻结新执行与重试；保留历史读取、权益暂停声明与实现。若未来提议退役，先处理已有 Addon/Toolbox 契约和在用版本的兼容路径。 |
| 运营诊断助手页面与 API | 暂停时页面不请求。实现、测试、e2e 与部分 Next 代理仍在。history/value 按 2026-10 政策仍可只读。 | 继续冻结工作台；保留页面、API、代理与测试。更严格地冻结只读接口须另确认。 |
| 发现类任务定义 | 连接器校验拦截十个任务 id。有暂停测试与跨仓文档。管理后台无对应页。 | 继续冻结；保留定义与暂停集合。删除前须同时核对 Addon/Toolbox。 |

其他已暂停运行时入口：只要走 `RuntimeService.execute()`，`cloud_inspection`、`audio_generation`、`advanced_media` 都会先被 `require_runtime_available()` 拦住。`save_as_new.v1` 不在高级媒体冻结内，应继续可用。仓库内未发现把这些已暂停能力重新挂到管理导航或定时创建任务的调用。

## 本轮范围之外（须另确认后才能做）

- 修改 Portal 支付文案、清理残留翻译键或更改历史订单标签；
- 给顾问 history/value 补暂停拦截（须同时权衡 2026-10 政策中「历史与价值只读保留」的原意）；
- 合并质量双轨，或把三个专项观测收成运行观测下的页签；
- 隐藏、迁移或替换单位经济学的本地账单；
- 物理删除已暂停实现、任务定义或「看起来没有管理页」的内部 API。

预览与开发便利（`/admin/dev-entry`、开发环境管理密钥、M4 预览通道等）不是生产功能精简对象，不因本文删除。

## 排期与重审条件

- 已有运行暂停照旧；新增开发不排新增入口、功能扩张和无明确阻断的跨页排版工作。保留已有服务、历史读取和批准的销售／试用例外；安全、权限、计量、兼容性和正确性维护照常进行。排版候选保留原分支，不随文档合入。
- 经济学只有在换机丢账、交接或对账出现具体阻断时，才单独评估最小的数据保全办法；不预先建设财务平台。
- 若提议隐藏、迁移或退役已有功能，先写清具体操作问题、现有最小路径为何不足、跨仓消费者与在用版本、运维脚本、历史数据责任、兼容与回退方案。重审不等于批准实施；解冻仍按既有暂停契约。
- 开发优先回到 [WordPress 编辑闭环](wordpress-ai-loop-verification-checklist-2026-09-22.md)。沿用已有首次接入回执，优先从自然编辑任务观察标题与摘要建议是否保留原意、减少返工，以及失败后能否恢复；不为凑样本制造调用，不新建看板。

本批只把已确认的取舍写入本记录，并由 [可恢复功能暂停 v1](reversible-feature-pauses-v1.md) 与[文档索引](README.md)链接到此。没有产品行为变更、M4 操作或生产操作。
