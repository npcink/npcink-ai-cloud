# Admin CLI 化执行会话提示词手册（P1a–P3）

Status: active，2026-12-11 经人工确认方案后启用。
本文件是**执行会话的唯一入口文档**：每个阶段开新会话时，粘贴「通用前置块 + 对应阶段提示词」。
规划与放行权在人工；执行会话不得跨阶段抢跑。

## 0. 配套文档与事实底稿

| 文档 | 用途 |
| --- | --- |
| `docs/admin-cli-migration-inventory-2026-12-10.md` | P0 盘点：页面三类清单、CLI 命令映射、脱敏与确认机制证据 |
| `docs/admin-cli-rollout-plan-2026-12-11.html` | 落实流程可视化页（五阶段、闸门、Wave、红线） |
| `docs/m4-preview-ai-development-standard-v1.md` | M4 预览车道强制标准（worktree、sync/deploy、证据口径） |
| `docs/internal-ai-advisor-v1.md` | AI 只读建议边界，P3 的禁止项来源 |
| 本文件 | 各执行会话的可粘贴提示词 |

阶段顺序与闸门：

```text
P0(已完成) ──G0(已过)──> P1a ──G1──> P1b ──G2──> P2(逐页,每页 G3) ──> P3(需单独批准,G4)
```

- P1a → P1b 严格串行（CLI 依赖令牌契约）。
- P2 在 P1b 合入后按页并行，**一页一个会话、一个 PR**。
- P3 默认不启动。
- 人工预览统一入口：`pnpm run m4:preview:tunnel` 前台运行后访问
  `http://127.0.0.1:18010/admin`。

---

## 1. 通用前置块（每个执行会话开头先粘贴）

```text
【角色与边界】
你是执行会话，只负责被指派的单一阶段；规划与放行由人工和规划会话负责。
仓库：npcink-ai-cloud（FastAPI + Next.js，单人运营，多 AI 并行）。

【开工强制流程（docs/m4-preview-ai-development-standard-v1.md 第 3 节）】
1. git status --short --branch；阅读 README.md、AGENTS.md、上述 M4 标准、
   docs/admin-cli-migration-inventory-2026-12-10.md。
2. 从当前 origin/master 创建独立 codex/* worktree，创建后立即
   git worktree lock --reason "codex:<task-id>" <路径>，并在 git worktree list --porcelain 验证。
3. 禁止 reset/stash/清理他人改动；禁止在主工作区 /Users/muze/gitee/npcink-ai-cloud 直接写代码。
4. 先输出 change envelope（模块、目标、非目标、契约、预期文件、不动的系统、验证门、回滚方法），
   等人工确认后再写实现。

【硬约束】
- 不修改 frontend/src/app/admin 和 frontend/src/features/admin 下的既有文件（本方案新增页面除外，
  且只能新建目录/文件；确需改 navigation.ts、admin-ui-manifest.json、代理 route.ts 时在 PR 中单独列证据）。
- 新端点必须有权限守卫与速率限制；写操作不得绕过现有两阶段确认。
- 新迁移必须幂等、含 upgrade/downgrade，revision 以开工时实际 alembic head 为准，禁止硬编码猜测。
- 商业冻结期套餐/支付/退款链路保持前后端双层保护。
- 秘钥字段只读投影继续 write-only/脱敏，CLI 与任何读 API 不得返回明文。
- 不在 M4 上改代码/提交；M4 只是候选运行时；候选验证不等于任务完成。
- 每个阶段结束产出文件级交付记录（改了哪些文件、测试命令与结果、未完成项、下一步），写入 PR 描述。

【M4 预览要求（每个评审闸门都要做）】
- 后端/迁移类改动走主车道：本地最小门禁通过后执行 pnpm run m4:preview:sync；
  若指纹变化按脚本 fail-closed 提示改用 m4:preview:deploy，不得自行降级。
- 迁移属高风险：sync 后验证 alembic 在 head、/health/live 返回 200 且 source_revision 为当前候选、
  pnpm run m4:preview:status 健康。
- 人工预览方式：pnpm run m4:preview:tunnel 前台运行后，经 http://127.0.0.1:18010/admin 查看。
- 完成报告必须分开标注：local verified / candidate validated on M4 / merged / accepted /
  production not changed。
```

---

## 2. 提示词 P1a｜只读令牌体系：草稿搬运、冲突修复与补齐

**启动条件**：人工发出本阶段指令；当前唯一应启动的执行会话。

```text
【任务】把主工作区已有的 P1a 未提交草稿，移植到基于最新 origin/master 的独立 worktree，
修复集成冲突、补齐缺口，通过 G1 评审并同步 M4 候选供人工预览。

【背景：草稿位置与归属】
主工作区 /Users/muze/gitee/npcink-ai-cloud 当前为 detached HEAD 6b56fec6，含以下本任务草稿（未提交）：
- 新增 app/api/admin_cli_auth.py（令牌核心：哈希存储、read_only 白名单、限速、审计、bearer 校验）
- 新增 app/api/routes/admin_cli_auth.py（签发/列表/吊销端点，cookie 平台管理员会话）
- 新增 tests/api/test_admin_cli_tokens.py（8 个测试，333 行）
- 新增 migrations/versions/20261211_0092_admin_api_tokens.py
- 修改 app/core/models.py（AdminApiToken 模型与常量）、app/core/config.py（3 个配置项）、
  app/api/auth.py（中间件接入）、app/api/main.py（路由注册）、
  frontend/src/app/api/admin/[...path]/route.ts（cli-tokens 代理白名单）
注意：同工作区的 deploy/nginx.m4-preview.conf、tests/contract/test_deploy_config_contract.py、
docs/m4-* 等改动属于其他任务，一律不要复制、不要提交。
在 /Users/muze/.codex/worktrees/ 下从当前 origin/master 新建 worktree
（建议路径 admin-cli-p1a-readonly-tokens/npcink-ai-cloud，分支 codex/admin-cli-p1a-readonly-tokens），
创建后立即 git worktree lock 并在 git worktree list --porcelain 验证；
若同名路径已被占用，先停下报告，不要强删。

【必须处理的集成冲突】
1. 迁移序号冲突：origin/master 上 20261103_0092_customer_notifications 已占用 0092。
   开工先查真实 alembic head，将草稿迁移重编号（预计 20261211_0093_admin_api_tokens），
   down_revision 指向真实 head，文件名/Revision ID 同步改；保持幂等 upgrade/downgrade 不变。
2. origin/master 相对旧基点改了 app/core/models.py、config.py 和前端代理 route.ts，
   移植时按当前文件结构重新落位，不得整体覆盖；落位后逐项核对草稿语义无丢失。
3. 复核 app/api/auth.py 的中间件接入点在最新代码上仍然成立（authorize_internal_request 签名与调用链）。

【需要补齐的缺口】
1. 最小前端管理页（供人工在 /admin 预览，也是 G1 的可见交付物）：
   - 只允许新建 frontend/src/app/admin/cli-tokens/page.tsx 与
     frontend/src/features/admin/cli-tokens/ 下的新文件；复用现有 admin layout、i18n、会话与错误态模式。
   - 功能：令牌列表（token_id/label/状态/创建人/过期时间/最后使用）、签发（label 输入，
     明文仅成功响应展示一次并明显提示复制）、吊销（二次确认弹窗）。
   - 不展示任何秘钥明文历史；页面只走已登记的 cli-tokens 代理规则。
2. 核对 tests/api/test_admin_cli_tokens.py 在新基点全部通过；若 origin 上
   tests/contract/test_m4_preview_development_contract.py 等契约对路由/表数有断言，同步补齐。
3. 自查白名单与 docs/admin-cli-migration-inventory-2026-12-10.md 第 4 节一致，
   确认 confirm/operations 类 GET 不在白名单；输出"写端点拒绝矩阵"（方法 × 代表路径 → 预期 403/401）。

【验证门（按顺序，证据写入 PR）】
1. 本地：ruff、mypy app、pytest tests/api/test_admin_cli_tokens.py 及受影响的既有 admin/auth 测试；
   前端 type-check 与针对性 lint。
2. M4：pnpm run m4:preview:sync；验证迁移升到新 head、/health/live 200、
   m4:preview:status 健康；用 m4:preview:test 跑聚焦测试（不要跑全量门）。
3. 预览：tunnel 起来后在 http://127.0.0.1:18010/admin/cli-tokens 演示
   签发→列表→吊销，并演示只读 token 调一个白名单 GET 成功、调一个写端点被 403。

【G1 交付清单（人工放行 P1b 的条件）】
- PR 含文件清单、拒绝矩阵、本地与 M4 证据、迁移 upgrade/downgrade 验证、回滚方法（downgrade + 路由摘除）。
- 明确标注 candidate validated，不宣称 accepted；不合并、不 promote，等人工评审。
- 若 M4 不可用：保留源码与分支，报告失败检查点，禁止静默改用本地 Docker。
```

### G1 评审检查表（人工用）

- [ ] 迁移重编号且 down_revision 指向真实 head，upgrade/downgrade 本地验证
- [ ] 写端点拒绝矩阵覆盖 POST/PATCH/PUT/DELETE 与 confirm/operations 类 GET
- [ ] 令牌明文仅签发响应出现一次；列表/审计无明文
- [ ] 限速、审计落库、审计失败不阻断主流程有测试
- [ ] `/admin/cli-tokens` 页面在 18010 可完成签发/列表/吊销
- [ ] 其他任务 WIP（nginx、M4 文档）未进入本分支
- [ ] PR 证据分层标注，未宣称 accepted

---

## 3. 提示词 P1b｜CLI 只读客户端

**启动条件**：P1a 的 PR 已通过人工 G1 评审。

```text
【前置】P1a 的 PR 已通过人工 G1 评审。先读其最终接口契约（header、错误码、分页约定、白名单）
与 docs/admin-cli-migration-inventory-2026-12-10.md 第 4 节映射表。

【任务】新建仓库顶层 cli/ 包（独立 Python 包，先核查 pyproject.toml 依赖，新增依赖须先提方案），
实现远程只读 CLI；不改动 app/ 与 frontend/ 任何文件。

【要求】
1. 命令与映射表 1:1：accounts/sites/subscriptions/plans/usage/observability/audit/
   economics/support/advisor 等域；统一 --format json（默认）与表格视图、分页过滤透传、稳定退出码。
2. 凭证：环境变量 NPCINK_CLOUD_TOKEN → macOS 钥匙串（security 命令）；base URL 显式配置；
   凭证不得出现在进程参数、日志或落盘配置中。
3. HTTP 封装层只允许 GET，代码层面禁止出现写方法；附件类二进制只落盘不回显。
4. 测试全部 mock transport，禁止真实网络；含一条本地假服务端契约测试。
5. cli/README.md 仅写安装、登录（token 导入）、命令清单。

【M4 预览与 G2】
- 用 P1a 候选环境签发一枚只读 token，经 tunnel 对 http://127.0.0.1:18010 背后的 API
  抽 3–5 个命令做真实比对：CLI JSON 与 /admin 对应页面数据一致，脱敏字段一致。
- 本阶段无新增 Web 界面，预览证据以"命令输出 + 同口径页面截图"附在 PR。
- 门禁：cli 包单测全过；后端零改动；输出 JSON schema 抽查清单供人工确认本地 AI 可见字段边界。
```

### G2 评审检查表（人工用）

- [ ] 命令清单与 P0 映射表 1:1，无遗漏、无写命令
- [ ] 3–5 个命令与 Web 真实数据比对一致（附证据）
- [ ] 凭证读取链与不落盘验证
- [ ] app/ 与 frontend/ 零改动
- [ ] 本地 AI 可见字段边界清单已确认

---

## 4. 提示词 P2｜Web 逐页收缩（一页一个会话）

**启动条件**：P1b 已合入且对应 CLI 命令经 G2 数据比对。每次会话只下线一个页面。

```text
【前置】P1b 已合入且对应 CLI 命令经 G2 数据比对。每次会话只下线一个页面，禁止批量删除。
页面顺序严格按盘点文档第 8 节 Wave 1 → Wave 2，Wave 3 为精简改造另行排期。

【单页流程】
1. 确认该页属 A 类且 CLI 对等命令可用；B/C 类页面立即停止并回报。
2. 删除 app/admin 下对应页面与 features/admin 专属代码；最小化更新
   navigation.ts、admin-ui-manifest.json、i18n、Playwright 配置与 tests/contract/test_removed_surfaces.py。
3. 后端端点一律保留；如认为某端点无调用方，列证据但不在本 PR 删除。
4. 旧路径返回规范 404/重定向；前端 type-check、lint、关键 Playwright 通道通过。

【M4 预览与 G3】
- 纯前端外观类改动可评估 m4:frontend 临时 slot（须满足标准第 4 节全部条件并指定 owner/TTL）；
  不满足条件走主车道 m4:preview:sync。
- tunnel 后在 http://127.0.0.1:18010/admin 演示：旧路径行为、保留面不受影响、导航与 manifest 无死链。
- PR 描述必须含：CLI 对等命令、数据比对证据、删除文件清单、M4 候选证据、回滚方法（revert 单 PR）。
```

### 页面下线顺序（Wave 明细）

| Wave | 页面 | 前置 |
| --- | --- | --- |
| 1（试点） | ai-advisor（UI 本就暂停） | CLI advisor 命令合入 |
| 1 | economics、audit、agent-feedback、media-observability、vector-observability、coverage、usage-statistics、troubleshooting、总览 page.tsx | 各页对等命令 + 数据比对 |
| 2 | subscriptions 列表、support-requests 列表、accounts 列表、plugin-observability | 分页/过滤透传验证；写入口保留 |
| 3（精简改造，另行排期） | 客户/站点/订阅/工单详情、plans、credit-packs、runtime-profiles、site-compliance | 两阶段确认在精简壳完整可用 |
| 永久保留 | login、service-settings、ai-resources、external-services、vector-settings | 不下线 |

### G3 评审检查表（每个 PR 一次，人工用）

- [ ] PR 范围严格单页
- [ ] CLI 对等命令与数据比对证据
- [ ] 旧路径 404/重定向行为正确，无死链
- [ ] manifest、导航、i18n、Playwright、契约测试同步清理
- [ ] 后端端点未删除；B/C 保留面未受影响
- [ ] 18010 预览验证通过

---

## 5. 提示词 P3｜CLI 写提案（默认不启动）

**启动条件**：P2 基本完成，且人工单独明确批准；未批准前禁止任何会话动工。

```text
【前置】P2 基本完成且人工明确批准启动 P3。先重读 docs/internal-ai-advisor-v1.md 禁止项。
【任务】propose 子命令只生成变更草案 JSON（diff、影响面、operation_id、Web 确认入口），
绝不调用 confirm/执行端点；CLI 禁止 --yes/--force 类参数；秘钥操作永久不进入本任务。
如需 write scope 令牌，单独出设计评审（短期、按操作细分、全量审计、可紧急吊销）。
【验收】全链路演示 AI 出草案→人工审阅→Web 确认→审计可查；自动化测试证明任何无确认写入均被拒绝；
M4 候选验证后等人工 G4，不自动合并。
```

---

## 6. 全程红线（所有会话生效）

1. 秘钥永不进 CLI / 本地 AI 上下文；秘钥录入永久走浏览器 write-only 表单。
2. read_only 令牌对任何写方法与 confirm 端点一律 403；白名单显式登记、禁止通配。
3. 商业冻结期套餐/支付/退款链路对 CLI 只读，禁止自动下单/自动确认路径。
4. 多 AI 目录隔离：P1a/P1b 不碰 frontend admin 既有目录；新代码独立新文件，不重构 service.py。
5. 后端端点不随页面删除；未挂载端点（站点 Key rotate/revoke 等）先查调用方再定令牌范围。
6. 限速与审计是 P1a 新建项；审计写入失败静默吞异常，不阻断主业务。
7. M4 不可用时保留源码与分支并报告，禁止静默本地 Docker 替代。

## 7. 人工操作顺序备忘

1. 粘贴「通用前置块 + P1a」，先审 change envelope 再批准写代码。
2. G1：审 PR 拒绝矩阵与迁移，tunnel 后在 `http://127.0.0.1:18010/admin/cli-tokens` 预览。
3. G1 通过后再发 P1b；G2 做 CLI 与 Web 数据比对。
4. P2 按 Wave 顺序逐页发会话，每页过 G3。
5. P3 不主动启动；需要时单独批准。
6. 主工作区的 P1a 草稿在新 worktree 移植验证通过前保留；清理动作由人工决定，执行会话不得代为处置。
