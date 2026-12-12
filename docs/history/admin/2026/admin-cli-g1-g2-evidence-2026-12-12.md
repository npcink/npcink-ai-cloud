# Admin CLI G1/G2 证据记录（2026-12-12）

Status: candidate validation and technical comparison recorded; **not human
acceptance, production deployment, or permission to start P2**.

本记录对应 [Admin CLI 当前状态与后续执行手册](../../../admin-cli-execution-prompts-2026-12-11.md)。
它只记录已合入 `master` 的 P1a/P1b，不重新实现 P1a/P1b，也不扩大
CLI 白名单。

## 1. 候选身份与访问路径

| 项目 | 证据 |
| --- | --- |
| Cloud source revision | `eb468584daa9aadb83972938c79a8d9507a58e27` |
| M4 部署状态 | 既有部署标记为 `accepted`（`promotion_pr=1496`）；不是 G1/G2 人工验收 |
| M4 migration head | `20261211_0093 (head)` |
| M4 health | `/health/live=200` |
| M4 runtime | API、frontend、proxy、Postgres、Redis healthy/running；源码 clean |
| M4 SSH route | 实际选择办公室 LAN |
| 其他路由观察 | Pgy 本次超时；未切换正在执行的操作 |
| 普通 preview HTTP | `proxy` 对 `/internal/` 返回 404；本记录的 CLI 抽样在同一 M4 API 容器 loopback 执行 |

最后一项是重要边界：本记录证明的是 M4 candidate 上的 API/CLI 合同与数据，
不是“从普通 `127.0.0.1:18010` Web 预览入口已经可以运行 CLI”。CLI README
要求使用 final API base URL；M4 的普通预览代理并不暴露 `/internal/`，后续如需
操作员从 Mac 直接使用 CLI，应单独决定并验证受控 API 访问路径，不能把 Web 入口
的 404 当成 CLI token 失败。

## 2. 本地与 CI

- `uv run --extra dev python -m pytest --import-mode=importlib -q cli/tests tests/api/test_admin_cli_tokens.py`
  结果：`35 passed, 1 warning`。
- 本地验证覆盖令牌明文一次展示、哈希存储、五条白名单 GET、写方法拒绝、
  confirm/operations 路径拒绝、过期、吊销、限速、审计和既有内部 token 兼容。
- P1a/P1b 已分别合入 PR #1493、PR #1494。文档 PR #1497 的 CI 仍需以最新
  head 的检查结果为准；CI 通过不等于 M4 或人工验收。

## 3. G1：P1a 当前候选验证

### 已验证

在同一 M4 candidate 上完成了以下只读/有界生命周期验证：

- 管理员会话签发 read-only token 返回 `201`，scope 为 `read_only`，明文前缀
  为 `npcink_cli_ro_`，有未来过期时间。
- 列表响应不含明文，也不含该明文的 SHA-256 哈希。
- 五条批准路径均成功：
  `/admin/overview`、`/admin/runtime-telemetry`、
  `/admin/runtime-telemetry/runs`、`/audit-events`、`/audit-events/summary`。
- `include_payload=true` 被 `403 auth.admin_cli_token_audit_payload_forbidden`
  拒绝，审计读层保持 metadata-only。
- 正确的 POST/PATCH/PUT/DELETE 写路径均在业务执行前被
  `403 auth.admin_cli_token_read_only` 拒绝。
- 五类 confirm/operations/adjustment GET 均被
  `403 auth.admin_cli_token_route_forbidden` 拒绝。
- 吊销后使用 token 返回 `401 auth.admin_cli_token_revoked`。
- 在同一 M4 设置下，第 121 次快速请求触发
  `429 auth.admin_cli_token_rate_limited`，响应带 `Retry-After`。
- 成功访问写入 `admin_cli_token.access` 审计记录；本次抽样读到 5 条 success
  access 记录及其 token scope 记录。

### 尚未单独在 M4 复现的项

- 过期拒绝由本地测试覆盖，未在共享 M4 单独复验；本次没有为了等待
  过期或直接改写 M4 数据库时钟而扩大共享运行时操作。
- 审计存储故障时“不阻断主流程”仍以代码审查为依据，未在
  M4 人为制造数据库故障。制造故障不属于本次低影响验证范围。

因此 G1 的准确结论是：**P1a 当前 M4 candidate 的核心安全/边界验证通过，
但不是完整的人工 accepted 记录；两项低频故障注入留作后续需要时再做。**

## 4. G2：P1b 五条 CLI 数据对比

在同一 M4 candidate、同一数据库窗口，对 CLI JSON 与对应 internal API 响应做了
字段和形状比对：

| 命令 | 比对结果 |
| --- | --- |
| `npcink overview` | `counts`、`operator_projection` 相等 |
| `npcink diagnostics runtime` | 稳定 filters、`totals`、`boundary` 相等；动态 `since` 在 10 秒内 |
| `npcink diagnostics runs --limit 3` | 稳定 filters、run IDs、item schema 相等；动态 `since` 在 10 秒内 |
| `npcink audit events --limit 3` | filters、item schema、pagination keys 相等；没有 payload 字段 |
| `npcink audit summary --window-minutes 60` | totals keys、item schema、groups 形状相等 |

另验证：

- CLI token 只从容器内环境变量注入，未出现在命令参数拼接中；CLI 输出未包含
  token；未独立扫描服务日志，也未验证操作者工作机的 Keychain 和持久化路径。
- 管理员 token 列表不返回 token 明文或 SHA-256 哈希。
- CLI 的 mock transport、格式化和错误映射仍由本地测试覆盖；M4 抽样只读取
  已批准的五条路径。

### G2 尚未覆盖

- 空数据窗口、非法过滤值及网络/重定向错误的真实 M4 抽样没有单独形成记录；
  不把“当前有数据窗口返回 200”外推为全部错误/空数据行为。
- 本次是 API/CLI 部分字段与形状抽样，不是实际翻页或 Web 任务等价证明。
- `overview` 不是纯聚合数值：返回内容还含订阅、账户和站点元数据，不应把整段原始输出自动注入 AI 上下文。

因此 G2 的准确结论是：**五条命令对已抽查字段与响应形状一致，未完成 G2 放行；尚无操作者访问链路、真实异常/空数据或 Web 工作流可替代的证据。**

## 5. 状态分离

| 状态 | 结论 |
| --- | --- |
| local verified | 通过，35 个聚焦测试 |
| candidate validated on M4 | 通过核心项；G1/G2 的低频/空数据补充项列为未单独核实 |
| merged | P1a/P1b 已合入；文档 PR #1497 仍待人工合入 |
| accepted | P1a/P1b 的代码/M4 技术证据待人工接受；本记录不代替人工签字 |
| production | 未变更，未部署，未提升 production |
| P2 | 未开始；Web 页面不删除、不批量下线 |
| P3 | 继续关闭 |

## 6. 建议

1. 人工审阅本次 G1/G2 部分证据与缺项；不因此放行 P2。
2. 如有真实复用需求，先单独决定并验证操作者的受控私有访问路径。不放宽普通 Web 预览代理，不为本次验证开放 `/internal/`。
3. 保留 Web，用 `audit` 做 3–5 次自然排障对照，记录耗时、回退 Web 的原因和缺失信息；只有反复节省时间且必要工作流无缺口，才单独评估单页收缩。
4. 不启动 advisor、accounts、billing、support、附件扩展或 P3 写提案。
