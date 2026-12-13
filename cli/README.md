# npcink CLI

A read-only diagnostics client for Npcink AI Cloud. It gives a local operator
or AI a narrowly scoped way to read runtime and audit metadata without an
internal admin token. It is not part of the WordPress AI connector.

## Mac 接入：只做一次

1. 在 [M4 CLI 令牌页](http://127.0.0.1:18010/admin/cli-tokens) 签发一个只读令牌。
2. 在自己的 Mac 终端运行 `npcink login`，看到提示后粘贴令牌（输入不显示）。
3. 显示「已连接」后，回到有本机终端权限的 AI，直接问「帮我看看 Cloud AI 最近 24 小时有什么异常，哪些值得我处理？」不用再贴令牌、运行 ID 或查询命令。

登录和查询默认都用现有 M4 地址 `http://127.0.0.1:18010`。CLI 先用只读查询验证令牌，成功后才保存到 Mac 钥匙串。令牌失效后重新登录；不要把它放进对话、命令参数或 Shell 历史。

技术接入：安装使用 Python 3.12+ 的 `python -m pip install ./cli`（无运行时依赖）。
用其他环境时，AI 可为登录和后续查询一并指定 `--base-url` 或 `NPCINK_CLOUD_API_BASE_URL`（非本机登录要求 HTTPS）。自动化场景仍可由密钥管理器注入 `NPCINK_CLOUD_TOKEN`；它优先于钥匙串。客户端不跟随重定向。

## 日常巡检和后续范围

> 「帮我检查 Cloud AI 最近 24 小时的运行。按影响排序，只追最值得处理的一项；说清证据、样本范围、还不知道什么，以及下一步。只读，不触发模型或改配置。」

有本机终端权限的 AI 自己查询总览、运行和审计。报告至少给出时间窗、影响范围、支持结论的证据；空结果、样本少、截断或查询失败不得写成「没有问题」。遇到真实诊断卡点，先记下问题、能查到的证据、缺哪一条及目前的核对办法；同类缺口反复出现时，只补最小的只读字段或查询。

当前路线以本节为准：Web 的运行观测与诊断保留精简的问题入口，不按早期盘点批量下线页面，不扩展客户、商业和配置界面。CLI 继续使用现有五条只读路径，不增加写入、确认或删除权限。没有高频且明确可撤销的操作需求，不启动写提案；若将来有需求，先验证「AI 给草案、人工在现有 Web 审阅并执行」，任何额外权限须另行审批。

M4 是开发预览；只读试用、合入开发主线、M4 受理与生产发布分别记录。此说明不授权生产接入或发布。

## Commands

| Command | What it reads |
| --- | --- |
| `npcink overview` | Operational overview |
| `npcink diagnostics runtime` | Runtime telemetry |
| `npcink diagnostics runs` | Recent runtime evidence |
| `npcink audit events` | Audit event metadata, never stored payloads |
| `npcink audit summary` | Aggregated audit counts |

```bash
npcink --format table diagnostics runs --limit 20
npcink diagnostics runs --site-id site_example --run-id run_example --recent-minutes 1440
npcink audit events --event-kind runtime.called --limit 10
npcink audit summary --window-minutes 60
```

On M4 development preview, the existing `http://127.0.0.1:18010` tunnel
forwards only these five GET routes with a CLI bearer token; other internal
routes stay blocked. This does not change the production ingress.

For an exact run, use `--run-id` with `--site-id` and a window covering the run.
It matches on the server before the list limit is applied. Use
`audit events --site-id … --scope-kind runtime_run --scope-id …` to look for
recorded audit events for the same run.

Use `<command> --help` for supported filters. `--format json` (default) prints
`data`, `raw` prints the response envelope, and `table` is for human reading.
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

Run `python -m pytest cli/tests` from the repository root to check command
registration against the server's exact route allowlist and supported filters.
