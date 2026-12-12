# Admin CLI 当前状态与后续执行手册（2026-12-11）

Status: current execution handoff，已根据 2026-12-11 的实际 master、PR 与验证证据重新校准。
本文件不再把 P1a/P1b 当作待启动实现任务；它们已经合入。当前入口是：补齐 G1/G2 证据，满足后再决定是否启动 P2。

规划与放行权在人工；执行会话不得跨阶段抢跑，也不得把“代码已合入”自动解释为“候选已验收”或“已部署生产”。

## 0. 当前状态（事实基线）

| 阶段 | 当前状态 | 证据/边界 |
| --- | --- | --- |
| P0 盘点 | 规划产物完成，文档 PR #1497 待合入 | `admin-cli-migration-inventory-2026-12-10.md` 是 2026-12-10 快照，不是当前页面真相 |
| P1a 令牌体系 | 已合入 | PR #1493，迁移为 `20261211_0093_admin_api_tokens`；CI 与聚焦测试通过 |
| G1 | M4 内部核心复测完成，过期与审计故障未在 M4 单独复现 | 见 [G1/G2 证据记录](history/admin/2026/admin-cli-g1-g2-evidence-2026-12-12.md)；不代替人工 accepted |
| P1b CLI | 已合入 | PR #1494；当前只读范围是 5 条诊断/审计路径，CLI 测试与 CI 通过 |
| G2 | 五条 CLI 完成 M4 内部 API 字段/形状抽样，未放行 | 操作者访问链路、错误/空数据和 Web 任务等价未验证 |
| P2 Web 逐页收缩 | 未开始 | 保留 Web；先验证 `audit` 的日常使用价值，不先做 advisor |
| P3 CLI 写提案 | 未启动 | 继续默认关闭；需要单独批准 |
| Advisor 扩展 | 独立候选 | PR #1498 尚未合入；当前不属于 P1b 完成范围 |

当前远程 master 的事实基线以执行会话开工时重新读取为准。2026-12-11 检查时，P1a/P1b 已在 master，P0 文档 PR #1497 与 advisor 扩展 PR #1498 仍未合入。

### 当前批准的 CLI 范围

P1b 不是 P0 盘点表中所有候选命令的实现承诺。当前只批准以下 5 条路径：

```text
/admin/overview
/admin/runtime-telemetry
/admin/runtime-telemetry/runs
/audit-events
/audit-events/summary
```

对应命令：

```text
npcink overview
npcink diagnostics runtime
npcink diagnostics runs
npcink audit events
npcink audit summary
```

`accounts`、`sites`、`subscriptions`、`plans`、`economics`、`support`、`advisor`、附件及任何写操作，均属于后续候选范围，不得因 P0 映射存在就自动扩展。

### 不能继续使用的旧动作

以下旧提示词不再执行：

- 从主工作区搬运 P1a 未提交草稿；P1a 已经合入，主工作区中的 0092 草稿是历史/混合 WIP，不能复制。
- 按 P0 映射表一次实现全部 CLI 命令；当前 P1b 已明确收缩为 5 条诊断路径。
- 在没有 G2 数据比对的情况下开始 P2 页面删除。
- 把 PR 合入、M4 candidate validated、accepted、production 当成同一个状态。

## 1. 配套文档与证据底稿

2026-12-12 验证底稿：[`admin-cli-g1-g2-evidence-2026-12-12.md`](history/admin/2026/admin-cli-g1-g2-evidence-2026-12-12.md)。它记录 M4 精确部署版本、内部 API 抽样及未覆盖项；不等于工作机可用、Web 等价或人工验收。

| 文档/证据 | 用途 |
| --- | --- |
| `docs/admin-cli-migration-inventory-2026-12-10.md` | 历史 P0 盘点与候选映射；执行前需核对当前 master 增量 |
| `docs/admin-cli-rollout-plan-2026-12-11.html` | 路线与可视化状态页；只作辅助，不替代代码和 PR 证据 |
| PR #1493 | P1a 令牌体系已合入记录 |
| PR #1494 | P1b 五条诊断 CLI 已合入记录 |
| PR #1498 | Advisor 扩展候选，未合入，不属于当前主线 |
| `docs/m4-preview-ai-development-standard-v1.md` | M4 worktree、sync/deploy 与证据口径 |
| `docs/internal-ai-advisor-v1.md` | Advisor 与自动变更边界 |
| 本文件 | G1/G2 补验收、P2/P3 后续会话入口 |

## 2. 通用前置块（每个后续执行会话开头先粘贴）

```text
【角色与边界】
你是执行会话，只负责被指派的单一阶段；规划与放行由人工和规划会话负责。
仓库：npcink-ai-cloud（FastAPI + Next.js，单人运营，多 AI 并行）。

【开工强制流程】
1. git status --short --branch；阅读 README.md、AGENTS.md、
   docs/m4-preview-ai-development-standard-v1.md、
   docs/admin-cli-execution-prompts-2026-12-11.md。
2. 从开工时实际 origin/master 创建独立 codex/* worktree，创建后立即
   git worktree lock --reason "codex:<task-id>" <路径>，并用
   git worktree list --porcelain 验证。
3. 禁止 reset/stash/清理他人改动；禁止在主工作区直接写代码。
4. 先输出 change envelope（模块、目标、非目标、契约、预期文件、不动的系统、
   验证门、回滚方法）；涉及新增代码时先等人工确认。

【证据状态】
完成报告必须分别标注：local verified / candidate validated on M4 /
merged / accepted / production not changed。任何一项没有证据都写“未核实”。

【硬约束】
- 当前 CLI 只允许 5 条批准的只读路径；禁止自行扩大白名单。
- read_only token 对所有写方法、confirm/operations 类路径一律拒绝。
- 秘钥字段只读投影继续 write-only/脱敏；CLI 与读 API 不得返回明文。
- 商业冻结期套餐/支付/退款链路保持前后端双层保护。
- 不在 M4 上改代码或提交；候选验证不等于任务完成。
- 后端端点不得随页面删除；B/C 页面及人工确认入口不得被只读迁移带走。
```

## 3. G1 补验收｜P1a 当前提交的候选证据

**启动条件**：人工批准补验收；不重新实现 P1a，不复制主工作区草稿。

```text
【任务】针对当前 origin/master 已合入的 P1a 令牌体系，补齐当前精确提交的候选验证证据。
只验证，不扩大 scope；发现代码缺陷才单独报告 change envelope，不在本会话顺手重构。

【必须核对】
1. migration 以当前真实 Alembic head 为准，确认 20261211_0093 的 upgrade/downgrade 与 head 一致。
2. 在 M4 主车道执行标准 sync/deploy 选择；验证 migration、/health/live、source_revision、preview status。
3. 在 /admin/cli-tokens 完成签发→列表→吊销；明文只在签发响应出现一次。
4. 用 read_only token 调用 5 条白名单 GET 成功。
5. 用同一 token 调 POST/PATCH/PUT/DELETE 与 confirm/operations 类 GET，确认 401/403 拒绝矩阵。
6. 验证过期、吊销、限速、审计落库；审计写入失败不得阻断主流程。
7. 明确记录：local verified、candidate validated on M4、merged、accepted、production not changed。

【禁止】
- 不复制主工作区的 0092 迁移或未提交 P1a 草稿。
- 不增加 advisor、accounts、billing、support 或任何写 scope。
- 不以历史 M4 截图替代当前精确提交的候选证据。
```

### G1 人工放行条件

- [ ] 当前 master 的迁移 head、健康状态和 M4 candidate 证据一致
- [ ] 明文一次展示、列表/审计无明文
- [ ] 只读 token 的拒绝矩阵覆盖写方法与 confirm/operations 类路径
- [ ] 限速、吊销、过期、审计失败不阻断均有证据
- [ ] 未把历史 M4 证据写成当前 accepted 或 production 证据

## 4. G2 补验收｜P1b 五条 CLI 的数据对比

**启动条件**：G1 补验收完成，或人工明确允许在既有 P1a 证据下独立完成 P1b 对比。

```text
【任务】只针对当前 master 已合入的五条 CLI 命令，抽样核对 CLI 与对应内部 API 数据。
不新增命令，不扩展 server allowlist，不修改 app/ 与 frontend/。

【命令】
npcink overview
npcink diagnostics runtime
npcink diagnostics runs
npcink audit events
npcink audit summary

【验证】
1. 使用 M4 candidate 或人工批准的同一候选环境；禁止用生产付费调用制造数据。
2. 抽取 3–5 条命令，记录 CLI JSON、对应内部 API 响应和时间窗口。
3. 比对字段、分页/过滤、错误码、脱敏边界和空数据行为。
4. 验证 token 不出现在进程参数、日志或落盘配置；Keychain/环境变量读取链符合说明。
5. 所有测试使用 mock transport；真实环境只做已批准的只读抽样。
6. 输出 JSON schema 抽查清单，明确本地 AI 能看到什么、看不到什么。

【禁止】
- 不把 P0 候选映射表解释为本阶段遗漏清单。
- 不加入 advisor 命令；advisor 另见 PR #1498，需单独评审。
- 不因某个页面没有现成一对一 UI 就删除后端端点或页面。
```

### G2 人工放行条件

- [ ] 五条命令在同一窗口与对应内部 API 的需比对字段一致
- [ ] JSON schema、分页过滤、错误码和脱敏边界已确认
- [ ] 在操作者的受控入口实测凭证不进入日志、进程参数或普通配置文件
- [ ] app/ 与 frontend/ 无非必要改动
- [ ] G2 结论明确为 accepted 或未通过，不用“代码已合入”替代

## 5. P2｜Web 逐页收缩（一页一个会话、一个 PR）

**启动条件**：G2 明确通过并由人工批准；先确认操作者可从工作机经受控私有入口使用 CLI，不放宽 Web 对 `/internal/` 的拦截。保留 Web，用 `audit` 做 3–5 次真实排障对照，记录耗时、是否回退 Web 及原因；只有确有重复收益且必需工作流无缺口，才另行评估单页收缩。`overview` 不自动跟进，`ai-advisor` 不进入试点。

```text
【前置】G2 已通过；当前页面有已批准的 CLI 对等命令和数据比对证据。
每次会话只处理一个页面，禁止批量删除。

【单页流程】
1. 先确认页面属于 A 类；B/C 类页面立即停止并回报。
2. 确认对应 CLI 命令、字段、分页/过滤和脱敏已被 G2 或本页证据覆盖。
3. 输出 change envelope，列出删除文件、保留端点、旧路径行为、回滚方法。
4. 只删除页面与专属前端资产；最小化同步 navigation、manifest、i18n、Playwright 与契约测试。
5. 后端端点一律保留；无调用方的端点另开证据 PR，不在页面 PR 删除。
6. 旧路径返回规范 404/重定向；PC 宽度下验证导航、无死链、保留面不受影响。
7. PR 中分别记录 local、M4 candidate、merged、accepted、production not changed。
```

### P2 当前建议顺序

| 顺序 | 页面 | 原因 |
| --- | --- | --- |
| 1 | `audit` | 已有对应 `audit events` / `audit summary`，适合验证读层等价 |
| 2 | 总览 `page.tsx` | 已有 `overview`，适合作为第二个低风险试点 |
| 3 | `troubleshooting` 或 `usage-statistics` | 需先确认页面实际数据是否能由当前 CLI 对等覆盖 |
| 暂缓 | `ai-advisor` | 当前 CLI 不含 advisor，且 PR #1498 未合入 |
| 保留 | login、service-settings、ai-resources、external-services、vector-settings 及 B/C 精简工作台 | 秘钥录入或两阶段确认仍依赖 Web |

### G3 人工检查表（每个 P2 PR）

- [ ] PR 严格单页
- [ ] CLI 对等命令与数据比对证据存在
- [ ] 旧路径 404/重定向行为正确，无死链
- [ ] manifest、导航、i18n、Playwright、契约测试同步清理
- [ ] 后端端点未删除，B/C 保留面未受影响
- [ ] PC 预览验证通过

## 6. P3｜CLI 写提案（默认不启动）

P3 只有在 P2 基本完成且人工单独批准后才重新讨论。即使启动，也只允许生成草案 JSON，不调用 confirm/执行端点；CLI 禁止 `--yes`、`--force`；秘钥操作永久不进入 CLI。

## 7. 全程红线

1. 秘钥永不进 CLI 或本地 AI 上下文；录入永久走浏览器 write-only 表单。
2. `read_only` token 只访问显式白名单；写方法和 confirm 端点一律拒绝。
3. 商业冻结期套餐、支付、退款链路保持只读，不产生自动下单或自动确认路径。
4. 本地 AI 只做分析或建议；云端不成为第二个 WordPress 控制面。
5. 页面删除不等于后端删除；后端端点需要独立调用方证据和独立 PR。
6. M4 不可用时保留源码并报告失败检查点，禁止静默用本地 Docker 冒充 M4。

## 8. 人工操作顺序备忘

1. 先合入或明确接受 P0 文档 PR #1497；不要再按旧 P1a/P1b 提示词开新实现会话。
2. 审阅 [G1/G2 证据记录](history/admin/2026/admin-cli-g1-g2-evidence-2026-12-12.md)，确认当前 master 的 P1a 候选证据与五条 CLI 的字段边界。
3. 明确 G1/G2 是“技术证据通过”还是正式 `accepted`；未明确前不进入 P2。
4. 先用 `audit` 在保留 Web 的前提下验证使用价值；再单独决定是否批准 P2。
5. PR #1498 的 advisor 扩展另行评审，不作为 P2 前置条件。
6. P3 继续关闭，除非人工重新提出明确价值和边界。
7. 主工作区的混合 WIP、旧 0092 草稿和已锁定 worktree 不由执行会话清理。
