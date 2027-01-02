# npcink CLI

Status: current
Owner: Cloud Admin CLI
Authority: [Admin 数据只读 CLI 覆盖规范](../docs/engineering/admin-cli-read-coverage-v1.md)

A read-only diagnostics client for Npcink AI Cloud. It gives a local operator
or AI a narrowly scoped way to read runtime and audit metadata without an
internal admin token. It is not part of the WordPress AI connector.

## Mac 接入：只做一次

1. 打开 [119 CLI 令牌页](http://127.0.0.1:18010/admin/cli-tokens)，点「复制给本地 AI」，把指令发给有本机终端权限的 AI。不要把令牌发过去。
2. AI 会复用已安装的 CLI；在新 Mac 上会先下载并校验安装器，再装到当前用户目录，不需要仓库、预装 `uv`、手动改 PATH 或 `sudo`。
3. 如果还没登录，在令牌页签发一个只读令牌，按 AI 提示在自己的 Mac 终端运行登录命令，看到隐藏输入提示再粘贴。显示「已连接」后，就可以问 AI「帮我看看 Cloud AI 最近 24 小时有什么异常」。已经连好的不用重装或重新登录。

手动接入：展开令牌页的「手动安装」，使用当前环境的校验、安装和登录命令。119 仍需要 Mac 能打开现有预览地址，安装器不会创建或修改隧道。安装器需要访问固定版本的 uv 发布包和 Python 下载源，失败时不会要求输入令牌。按原样使用命令的用户不依赖 PATH；安装不会覆盖已有 `~/.local/bin/npcink`。

登录和查询默认用现有 119 地址 `http://127.0.0.1:18010`。CLI 先用只读查询验证令牌，成功后才保存到 Mac 钥匙串。用其他环境时，登录和后续查询都使用相同的 `--base-url` 或 `NPCINK_CLOUD_API_BASE_URL`（非本机登录要求 HTTPS）。自动化场景仍可由密钥管理器注入 `NPCINK_CLOUD_TOKEN`；它优先于钥匙串。客户端不跟随重定向。

### 开发者：安装器产物

开发仓库中仍可在 Python 3.12+ 独立环境运行 `python -m pip install ./cli`。可执行安装器由 `python3.12 cli/build_macos_installer.py` 从纯 Python CLI 生成；随前端交付，包含 CLI 源码，不携带凭据或云端代码。首装时校验固定版本的 uv，下载并使用用户目录内隔离的 Python 3.12，不改变系统 Python。更改已发布的安装器或 CLI 后，先更新 `cli/pyproject.toml` 的版本，再生成安装器与 SHA-256 清单；用 `python3.12 cli/build_macos_installer.py --check` 防止产物漂移。

## 日常巡检和后续范围

> 「帮我检查 Cloud AI 最近 24 小时的运行。按影响排序，只追最值得处理的一项；说清证据、样本范围、还不知道什么，以及下一步。只读，不触发模型或改配置。」

有本机终端权限的 AI 自己查询总览、运行和审计。报告至少给出时间窗、影响范围、支持结论的证据；空结果、样本少、截断或查询失败不得写成「没有问题」。遇到真实诊断卡点，先记下问题、能查到的证据、缺哪一条及目前的核对办法；同类缺口反复出现时，只补最小的只读字段或查询。

当前路线以本节为准：Web 的运行观测与诊断保留精简的问题入口，不按早期盘点批量下线页面，不扩展客户、商业和配置界面。CLI 使用下列只读路径，不增加写入、确认或删除权限。没有高频且明确可撤销的操作需求，不启动写提案；若将来有需求，先验证「AI 给草案、人工在现有 Web 审阅并执行」，任何额外权限须另行审批。

119 是开发预览；只读试用、合入开发主线、119 受理与生产发布分别记录。此说明不授权生产接入或发布。

## Commands

Check the installed client before handing a query to a local AI:

```bash
npcink --version
npcink capabilities --format json
```

`capabilities` 从本地命令定义生成只读 GET 路由、参数、范围、依赖、互斥项和查询映射，不读取令牌或请求 Cloud。它描述 CLI 能力，不代表目标 Cloud 已支持这些参数。

| Command | What it reads |
| --- | --- |
| `npcink overview` | Operational overview |
| `npcink diagnostics runtime` | Runtime telemetry |
| `npcink diagnostics events` | Paged operational events, not billing records |
| `npcink diagnostics runs` | Recent runtime evidence |
| `npcink diagnostics feedback` | Aggregate Agent feedback quality evidence (no individual feedback or raw payloads) |
| `npcink audit events` | Audit event metadata, never stored payloads |
| `npcink audit summary` | Aggregated audit counts |
| `npcink resources providers` | 需 `resource_read`：连接、所选模型、目录交接、预算标识与来源报价 |
| `npcink resources models` | 需 `resource_read`：托管实例、能力验证、报价和不可用原因 |
| `npcink resources bindings` | 0.2.1，需 `resource_read`：全局模型与原生知识库契约，不代表单站授权或实际调用 |
| `npcink resources profiles` | 需 `resource_read`：已配顺序、有效候选、阻塞项和绑定修订 |

```bash
npcink --format table diagnostics runs --limit 20
npcink diagnostics runs --site-id site_example --run-id run_example --recent-minutes 1440
npcink diagnostics feedback --window-hours 168 --site-id site_example
npcink audit events --event-kind runtime.called --limit 10
npcink audit summary --window-minutes 60
```

### 0.2.1：知识库模型配置（需配套服务端）

`npcink --format contract resources bindings` 使用下述资源只读权限，需配套 Cloud。一次 GET 返回 embedding、rerank 两行。`global_runtime` 是按当前连接重新解析的全局配置，`source` 区分 settings、connection 和 disabled。`native_contract` 只说明原生链路约定的模型，即使未开通也会显示。`site_binding: not_inspected` 表示未读取单站绑定，不是未绑定。不能根据全局重排关闭推断原生文章没有重排。查询失败不返回默认配置，不接受站点参数。

当次模型以 `diagnostics events --dataset provider-calls` 的同站、同运行记录为准，记录本身不证明网络已发出。历史 `knowledge-search` 中的 `embedding_model` 可能来自全局设置。旧服务不支持该数据集时保留错误，不改查管理接口。回退用 0.2.0 原命令。

### 0.2.0：可选资源只读（含 0.1.9 改动）

部署配套迁移、服务端、代理和前端后，由平台管理员在签发新令牌时勾选资源只读，再由持有人在本机 `npcink login` 隐藏输入新令牌。旧令牌、默认签发和 CLI 升级都不会获得权限；已有环境变量令牌优先于钥匙串。无需此权限时继续用旧令牌。撤销授权请吊销该令牌，需要保留诊断时另签普通令牌。不要把凭据发到对话里。

```bash
npcink --format contract resources providers
npcink --format contract resources models
npcink --format contract resources profiles
```

三个独立 GET 都返回 `data.generated_at` 和 `items`，不是同一冻结快照。拒绝或查询失败不等于空清单；响应范围不符退出 5。连接 `budget_provider_id` 对照 `overview.provider_budget`；源站报价 `amount` 为 0 才是明确零价，缺失、空数组或 null 不算免费。`catalog_model_ids` 按命名空间映射已选 ID，不证明已同步。模型限运行配置投影，带 `reason` 的行为阻塞项；能力证据仅含当前路径仍新鲜的记录，缺失不能区分过期、换路或尚未验证。目录报价不是实时结算价。`profiles` 区分已配和有效顺序，须同时看暂停状态；实际派发仍按当次资格、报价和预算核验。无权访问密钥、原文、客户账单或主动探测。

### 0.1.9：按站点和运行精查事件（已纳入 0.2.0）

```bash
npcink --format contract diagnostics events --dataset provider-calls --site-id "$SITE" --run-id "$RUN" --from "$FROM" --to "$TO"
```

除全局 `health` 外，六类事件可选 `--run-id`，必须同时指定 `--site-id`。只返回通过同站运行关联的留存事件，仍按各事件自身时间筛选，续页保持原筛选。调查缺报时可去掉运行筛选核对同站未关联记录。空页不证明没有网络请求、没有扣费或没有用户影响。先升级服务端；精查时服务端拒绝参数、未回显运行或返回错行均不输出结果，不自动改查整站。

### 0.1.8：复核运行范围、续查和执行阶段

先更新配套 Cloud，再升级客户端。`runtime`、`runs` 核对实际筛选和窗口，`runs` 另核对逐条站点、运行、能力、时间、排序和分页信息；范围不符或旧服务未提供所需分页证据时退出 5（`cli.scope_mismatch`），不输出结果。空列表不是失败。`--since` 要带时区，只能收窄滚动窗口（默认最近 60 分钟），不能扩展到更早；复核历史请固定起止时间。

```bash
npcink --format contract diagnostics runs --site-id "$SITE" --from "$FROM" --to "$TO" --limit 100
# 仅在 data.truncated 为 true 时，将 data.next_before 原样作为 NEXT，保持其余条件不变。
npcink --format contract diagnostics runs --site-id "$SITE" --from "$FROM" --to "$TO" --limit 100 --before "$NEXT"
```

按 `(started_at, run_id)` 降序，每页最多 100 条。滚动查询续查改用首响应 `data.window.since/until` 作为固定 `--from/--to`；`--before` 不与 `--run-id` 同用。游标是位置，不是授权或冻结快照；保留期、迟到提交、运行状态变化会影响结果。`truncated=false` 只表示当次没有下一页。

- `runs` 返回执行类型、层级、模式、实例、具备执行条件及处理时间、取消、回调尝试/下一次/送达、过期和清理事实。未记录的时间或未识别的回调错误码为 null。Cloud 回调送达不是用户采用，也不证明客户端已保存。
- `overview.worker_heartbeats` 复用服务端心跳判定（年龄为秒，missing 的时间和年龄为 null），不是进程实时探测。`operational_readiness.failed_checks` 可见失败项，`runtime_diagnostics.queue` 看积压。`--runtime-recent-minutes` 与 `--hosted-model-recent-minutes` 是独立窗口；前者不是心跳阈值。`provider_budget` 含 UTC 周期、单位、限额、预占和余额等已配置预算事实，不等于模型资格或客户账单。
- 插件按接收时间筛选；发生和采集时间为客户端上报。`ability_id` 仅在同站运行的能力匹配时返回。Toolkit 本地回调失败且未提供运行关联时，`local_ability_page_group` 用本页同站、同一上报能力的首条事件 ID 分组。仅在当前页比较，不是能力名、运行 ID 或已核实的故障原因；缺失不代表成功。
- 知识库按历史指标读取同步模式、检索意图、查询字符数、请求上限、分数和向量配置；失败的结果数和未命中标记为 null，成功未命中为 0 和 true，两者均无有效分数。不同模型的分数不一定可比。媒体尺寸用像素，大小用字节，节省比例 0.75 表示 75%，到期时间不证明文件可用。

### 0.1.7：移除无在用上报端的 `diagnostics adoption`；`diagnostics feedback` 只查独立 Agent 反馈，不是旧编辑采纳统计。

### 0.1.6：管理 API 切换到 `/internal/admin/v1`，审计事件仍走 `/internal/service/audit-events`。请与对应 Cloud 候选一起更新。

### 0.1.5：按固定窗口续查运行事件

```bash
# FROM、TO 是带时区的时间；第二条仅在 has_more=true 时使用上一页的 next_after_id。
npcink --format contract diagnostics events --dataset meters --from "$FROM" --to "$TO" --limit 100
npcink --format contract diagnostics events --dataset meters --from "$FROM" --to "$TO" --limit 100 --after-id "$NEXT"
```

`--dataset` 可选 `meters`（仅 runs、provider_calls、tokens_in/out/total）、`provider-calls`、`plugins`（接收时间，排除编辑采用及验证事件）、`health`（测量时间，全局，不接受 `--site-id`）、`knowledge-index`、`knowledge-search`、`media`。其余按记录创建时间，可选站点。关联键为空表示未匹配到同站点记录。技术计量不是账单，不能用它重建被截断的全部商业事件。

最近 180 天内单次最多 90 天，含两端。相邻时间窗按数据集和 ID 去重。翻页保持所有筛选不变，按 ID 降序，每页 1–100 条。`has_more=false` 仅说明当次查询没有下一页；不是数据库快照，迟到写入或到期清理可能改变结果，不能据此推断历史完整性。详见[读取规范与覆盖清单](../docs/engineering/admin-cli-read-coverage-v1.md)。

**有计量标记，为什么明细为空？** `diagnostics runs` 的 `has_meter_event` 表示该运行有关联计量，不限于事件查询窗口或 `meters` 允许的类型。例如，只有索引分块计量 `vector_chunks` 时，标记为 `true`，同窗 `meters` 仍可为空。查索引处理量看 `knowledge-index` 的 `indexed_documents` 和 `indexed_chunks`，不把它们当作扣费凭证。`provider_evidence_state` 描述调用证据状态；`pending` 和 `missing` 不能解释为确定未调用。

**跨窗口计数**：`diagnostics runtime` 的 `data.count_scope` 说明各项口径。`totals.runs` 按运行开始时间，`usage_meter_events` 按计量创建时间；只有固定范围、无截断、互不重叠且记录未变化时才能分别相加。`totals.provider_calls` 要求运行开始和调用创建都在同一窗口，**不可把分窗结果相加**，否则会漏掉跨窗调用。`diagnostics runs` 的 `provider_call_count` 是匹配运行的全部留存调用；`events --dataset provider-calls` 则按调用创建时间取明细。三者不必相等。旧服务缺失口径字段不表示计数可相加。

### 0.1.4：运行事实与历史日汇总

```sh
npcink --format contract diagnostics runtime --history-days 270
npcink --format contract diagnostics runtime --recent-minutes 10080
npcink --format contract diagnostics runs --site-id SITE --run-id RUN --recent-minutes 129600
```

`--history-days` 单独使用，返回全局最近 1–270 个已结束的 UTC 日，不返回站点身份。
以运行开始日计数，含非 AI 运行；`days` 是已记录的快照，`missing_days` 表示未知而非零。
`pending` 是快照时未终结的运行；每日活跃站点数不能直接相加当作跨日去重数。
该模式不返回逐条运行；旧服务忽略参数时 CLI 拒绝输出不匹配的结果。

普通 `runtime` 的 `usage_statistics.abilities` 按运行能力名分组（最多 100 组），
`failure_codes` 只统计失败运行（前 20 类），两者均有截断标记；注意 5000 条样本上限。
P50/P95 按有起止时间的样本取最近秩，单位毫秒。`runs` 的 `max_recorded_retry_count`
为关联调用记录中的最大重试值，无记录为 null，不是网络请求次数。运行与用户采用分开判断。

精确指定站点和 Run 时，`provider_calls` 按记录时间返回最多 100 条关联调用，
包括模型、耗时、重试、回退、错误码和输入输出 token 数；检查 `provider_calls_truncated`。
时间窗口筛选的是 Run 开始时间，关联调用可能晚于窗口终点。诊断精确时间范围须在最近 180 天内。

`diagnostics runtime` 使用 CLI 只读令牌时，`admission.execute_denials.by_code`
给出执行准入被拒的决策数（例如额度不足），不计入 Run 失败率。全局查询还给出
`guard_site_scope_events.by_code`：仅公共执行 POST 的站点维度拦截事件，不累加密钥和客户端维度，
不覆盖缺少站点维度的请求。站点身份未经验证，按站点查询时该项为 null。两组各取前 20 类并标明
`truncated`。指定 `--capability` 时准入证据不可用，避免误报全局数字。站点名称、网址不随 CLI 运行汇总返回。

`diagnostics runs` 的 `output_quality_reason` 只返回连接器记录的 `output_incomplete`、
`normalized_text_empty` 或 null。`search_result_count` 来自成功的站点知识检索或有单条计量证据的
直接网络搜索；0 是有记录的零结果（也可能被过滤），null 表示不适用或未知，不是零。

### 0.1.3：精确时间与参数纠错

```bash
npcink --format contract diagnostics runtime --from 2026-12-12T08:00:00Z --to 2026-12-12T09:00:00Z
npcink diagnostics runs --from 2026-12-12T16:00:00+08:00 --to 2026-12-12T17:00:00+08:00 --limit 100
npcink audit events --run-id run_example
```

两个诊断命令将 `--from/--to` 映射为 `since/until`。须成对提供带时区的 RFC3339 时间（精确到微秒），起点早于终点、跨度不超过 90 天、不得在未来，不能同时传 `--recent-minutes` 或 `--since`。旧 `--since` 单用或搭配滚动窗口的语义不变。精确查询逐项核对 `data.window.since/until`，等价时区可接受；旧 Cloud 忽略上界、缺字段或边界不符时，退出 5，stderr 返回 `cli.window_mismatch`，不输出数据。固定时间不冻结历史记录。

诊断和 `audit summary` 的 `--limit` 为 1–100，`audit events` 保留 1–200。超限时不发请求，退出 2，stderr JSON 提供 `cli.invalid_argument`、`parameter`、`provided`、`minimum` 和 `maximum`。

`audit events --run-id ID` 等价于 `--scope-kind runtime_run --scope-id ID`，不能与这两个参数混用。空结果只说明筛选范围内无匹配审计事件，不能据此判断运行不存在或成功；运行事实以 `diagnostics runs` 为准。

本地 AI 可在本机按需提取字段，避免把整份总览送进上下文。下面只是一种示例，需要 `jq`，请检查管道退出码并保留范围、截断与采样标记：

```bash
set -o pipefail
npcink --format contract diagnostics runs --issue-code hosted_model.failed_runs --recent-minutes 1440 |
  jq -ce '{request, status, window: .data.window, sampled: .data.sampled, truncated: .data.truncated, items: [.data.items[] | {site_id,run_id,error_code,duration_ms}]}'
```

### 从 Web 异常交给本地 AI

运行诊断的「复制给 AI」可直接粘贴到已连接的本地 AI。它只包含选中的异常、站点、能力、时间范围和网页快照口径，不包含令牌或运行内容。AI 可根据自身判断使用 CLI 的任意只读命令和筛选；`--issue-code` 只是可用的精确过滤能力，不是强制工作流。若当前 CLI 不支持该过滤器，升级 CLI。将令牌页的「复制接入指令」发给本地 AI，它会复用或升级兼容的 CLI，并用只读查询验证已有授权；已有授权有效时无需新令牌。

| `--issue-code` | 返回的运行 |
| --- | --- |
| `hosted_model.failed_runs` | 失败的运行 |
| `hosted_model.provider_errors` | 有错误供应商调用的运行；汇总的调用次数与运行条数不等价 |
| `hosted_model.provider_call_gap` | 缺少调用证据的运行；仅加 `--evidence-scope context` 时查询有调用的对照运行 |
| `hosted_model.unmetered_runs` | 应有计量但未找到计量事件的运行 |

注意：`provider_failures[].latency_ms` 不是统一的实测耗时。`ProviderCallEvidenceCommand.from_error` 对 `provider.timeout` 写入超时预算，其他异常写 0；不能把它当成网络耗时或首字节时间。运行总耗时另看 `diagnostics runs` 的 `duration_ms`。

趋势取 `diagnostics runtime` 的 `alert_summary.alerts[].daily_counts`，供应商错误汇总取 `provider_failures`，逐条运行取 `diagnostics runs`。复核同一异常可将网页的 `observed_from`、`snapshot_at` 分别作为 `--from`、`--to` 的值，保留原筛选；`--since` 单用不能复现历史上界；旧问题不再出现但缺少新的可比样本时，不得确认恢复。`observed_from`、`snapshot_at` 是 Web 快照说明，不是 CLI 参数。查询结果受时间窗口和条数上限约束，并非全量归档。

On 119 development preview, the existing `http://127.0.0.1:18010` tunnel
forwards only the GET routes listed above with a CLI bearer token; other internal
routes stay blocked. This does not change the production ingress.

Feedback uses a rolling 24-hour window by default (1–168 hours supported) and
can be scoped to one site. Check `limited`, `max_events`, `quality_events_total`
and the per-metric sample status before drawing conclusions. Aggregated source
labels are caller-provided metadata, not trusted runtime attestation.

For an exact run, use `--run-id` with `--site-id` and a window covering the run.
It matches on the server before the list limit is applied. Use
`audit events --site-id … --scope-kind runtime_run --scope-id …` to look for
recorded audit events for the same run.

Use `<command> --help` for supported filters. `--format json` (default) prints `data`, `raw` prints the response envelope, and
`table` is for human reading. `contract` prints the versioned
`npcink.cli.response.v1` object with the exact command, restricted request path,
query scope, server data and metadata. It is intended for local AI/tool
consumption; it does not change the default JSON output.
Exit codes: `0` success, `2` usage or credential configuration, `3` authentication
or authorization, `4` rate limited, `5` upstream or network error.

## Scope decision

The original #1494 prototype mapped a 51-command Admin inventory into a CLI
registry, including alternate paths, arbitrary query parameters, and attachment
output. That was a broader design than the five paths explicitly allowed by
#1493. Do not ship help entries that fail with the intended token, or expand the
server allowlist to make them work. Customer, billing, settings, attachments,
and advisor remain outside this slice. A GET method alone does not prove a
route is appropriate for CLI credentials: some advisor reads can dispatch a
model. The original registry can be studied at commit `cfb1b4c7` on PR #1494;
see the [server contract](../docs/cloud-admin-information-architecture-v2.md)
for the current boundary. Any expansion needs a separate scope review.

Run `python -m pytest --import-mode=importlib cli/tests` from the repository root to check command
registration against the server's exact route allowlist and supported filters.
