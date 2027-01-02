# Cloud 全仓简化：单一进度表

Status: current
Owner: Cloud 工程与简化治理负责人
Authority: self（简化流程与停止条件）；产品范围见 [Phase 1](phase-1-scope.md)。

> M4 专用命令与自动晋升流程已退役，下文相关内容仅供追溯。开发环境以[119 操作说明](../119-development-migration-v1.md)为准；[移除记录](../paused-capabilities/engineering-closeout-v39.md)。

<a id="simplification-stop"></a>
## V42｜停止全仓轮扫，按实际问题重开

本轮专项到此为止。下方旧计划、测量与暂停记录用于追溯，不按序号自动继续。先看[当前产品范围](phase-1-scope.md)、[分批决策](../paused-capabilities/README.md)及[工程收尾](../paused-capabilities/engineering-closeout-v39.md)。

- **保留什么**：Cloud 可靠执行、授权、模型和报价、用量与账本、必要证据及交付；WordPress 负责编辑、审批和最终写入。人从 Web 发现异常，本地 AI 经只读 CLI 查证，不恢复重复分析台。
- **何时停**：确认的重复实现已处理或记录保留理由，旧入口和消费者已复核，保留路径、错误和权限已验证，剩余风险明确。无新问题时回到现有 WordPress 工作流，以真实任务完成和人工采纳判断价值。没有新证据就不再按文件数、测试数或 SQL 总数找删除目标。
- **何时重开**：可复现的失败、显著耗时或维护重复、已核实的调用方变化，或明确的新产品决定。先给出样本与受影响路径，确认授权和回退点，再按下方三步只处理该问题。安全、准确性和强制 CI 不因收尾暂停。

## Npcink 项目简化（含独立工作树）：先归档、再移除、后验证

1. **先归档**：先查已有决策和实际调用方，在所属仓库可检索的技术文档记录基线、原入口与实现链路、移除原因和证据、替代入口、保留边界、验证场景、回退及重开条件。先保存独立归档版本，再动实现；不把计划写成成果。
2. **再移除**：只删已确认范围的实现及专用依赖，不以隐藏入口代替删除。保护未提交工作、历史数据、权限、计费与仍有消费者的契约。发现未覆盖依赖时先停下核实。
3. **后验证**：检查旧入口和残留引用、保留路径、异常与权限边界，按影响补跨仓或 PC 回归。回填实际结果、未验证项及版本；区分本地、CI、部署和人工验收。后续 AI 重做前先查归档，只有新证据满足重开条件才重新提议。

决策入口：[简化决策](simplification-decisions.md) · [插件事件归档](../paused-capabilities/plugin-event-facts.md)。

**配置入口与编辑器收尾（2026-12-18）。** 密钥从「AI 资源」维护，Search / Fetch 报价在「搜索与图片」，知乎 Access Secret 也在该页；每日和每月上限在「服务设置 → 供应商预算」。核查顺序：账户凭据 → 服务开关和分项价格 → 共享预算 → 对应能力的实际回执。见[后台落实台账](../admin-information-hierarchy-implementation-ledger.md)。Toolbox #490 去掉多张选择，合并树在中文合成编辑器经 Addon 签名、Cloud 真实适配器和模拟上游，仅请求一张、显示预览、无直接写入。没有用真实站点或真实供应商重跑。

## C3｜WordPress 原生能力复用（2027-01-02）

本次只查已有调用，不重开 Cloud 全仓轮扫。依据 [Toolbox 总纲第 3、12 条](https://github.com/npcink/npcink-workflow-toolbox/blob/master/docs/development-workflow.md#ai-产品核心开发原则)。WordPress 提供站点事实和最终保存；Toolkit 补足跨对象查询与受限输出，入口独立授权。Cloud 不接管站点凭据、对象操作或审批。目标是让同一任务少一次重复开发、查询或付费，不按删除数验收。

**起点。** 119 常驻 WordPress 7.2、AI 1.6.0、MCP Adapter 0.7.4。此前只读快照共 235 个注册项：Core 6、实验 15、官方 AI 31、MCP 3、Toolkit 166、Toolbox 11、Workspace 3。注册不等于当前用户可见或可执行。现场缺少主线的 `Native_Article_Search.php`、`Article_Search_Workspace.php`；不能把主线迁移当作部署结果。

**执行顺序（计划，不是移除授权）：**

1. P0：以 Toolkit 166 项为范围，先对照站点、环境、用户、文章和页面、分类和标签、媒体六组。检查 Core、官方 AI、REST 的实际参数、返回和调用方；实验能力不作唯一依赖。
2. P1：内部诊断先用 WP-CLI 与只读 Cloud Admin CLI 取证。用同一任务核对结果，不给普通安装增加命令行依赖。
3. P2：外部客户端复用官方 Abilities、MCP 与现有配对；应用程序密码仅作兼容选项，不为现场测试打开开关。
4. P3：最后查写入。原生对象操作与提案、确认、撤权、回执、恢复分别核实。替代未证明等价时保留旧路径；确认移除前由所属仓库独立提交归档。

### P0｜六组读取的处置

主线依据：Cloud `8de95880`、Toolkit `1647de2`、Toolbox `7e0c3490`、Addon `97a8b4a`、Adapter `8fa453b`、Governance Core `f4008fa`。只读复查 `wp_get_abilities()` 与 `rest_get_server()->get_routes()`，按 ID 对照五个插件的 `includes/`。Toolkit 的 166 个 ID 均有源码引用，125 项标为只读（其中 `list-post-image-references` 不在 REST 公开），41 项为非只读（含 8 项破坏性）。这是注册与引用核对，不是 166 项执行验收。跨仓没搜到字面量不能排除动态发现或外部客户端。

| 任务 | 已有原生入口 | 处置与剩余依赖 |
| --- | --- | --- |
| 站点名称、语言、版本 | `core/get-site-info`，按字段取值 | 新的简单读取不再封装。保留 `site-info`：另含主题、时区，Smart Ask 的 `profile` 分支仍使用；不把管理员邮箱带入新入口。 |
| 环境与诊断 | `core/get-environment-info` 提供环境、PHP、数据库服务及 WP 版本 | `get-environment-snapshot` 按需选取插件、缓存、负载等；`Environment_Performance_Insight_Builder` 与 Smart Ask 仍依赖，保留。 |
| 用户与作者 | `core/users-query`、REST `users` | `list-users` 已用 `WP_User_Query`，另含作者资料与文章计数。无明确跨仓直接调用证据；不为简单名单加载作者统计，也不以管理员权限替代 `list_users` 校验。 |
| 文章、页面与类型 | `core/content-query`、`ai/search-content`、REST `posts/pages/types` | `list-posts` 公开标题模式排除密码保护、忽略置顶、同日按 ID 排序。Smart Ask、Workspace 与 Addon 有调用或结果依赖。`list-pages` 的 `has_more`、`list-post-types` 的可见性筛选不同。展示摘要不能证明手填摘要；原始字段不可读时记未知。 |
| 分类与标签 | REST `categories/tags/taxonomies` | `list-taxonomy-terms` 支持文章抽样，Workspace 还要求当轮引用。`get-term` 已用 `get_term/get_term_by`；再经 HTTP 不减少业务实现。此回调把 `WP_Error` 和查无结果都映为 404，不可据此认定确实未命中。未模拟数据库故障。 |
| 媒体 | REST `media`；实验 `media-query` 仅观察 | `list-media` 支持空 ALT、空说明和限定证据范围，Smart Ask 仍有投影。原生列表无法证明无引用，不替代清理预检。 |

复查入口：[基础查询](https://github.com/npcink/npcink-abilities-toolkit/blob/1647de2/includes/Packages/Core_Read_Package.php)、[公开标题模式](https://github.com/npcink/npcink-abilities-toolkit/blob/1647de2/includes/Packages/Read_Traits/Post_Primitives_Read_Methods.php#L375)、[Workspace 映射](https://github.com/npcink/npcink-abilities-toolkit/blob/1647de2/includes/Integration/Workspace_Readonly.php#L129)、[Smart Ask 证据](https://github.com/npcink/npcink-workflow-toolbox/blob/7e0c3490/includes/Smart_Ask_Evidence.php#L1093)。主线 Toolkit #342、Addon #481–483、Toolbox #585–588 已分担本地搜索、原生列表和知识证据读取，不另起搜索或采集任务。

### P1–P3｜执行证据与限制

- **P1 内部取证。** 119 的 76 篇置顶曾影响默认列表。本轮复核“最近发布三篇”：匿名 `GET /wp-json/wp/v2/posts?per_page=3&_fields=id&orderby=date&order=desc&ignore_sticky=true` 一次，`wp119 post list --post_type=post --post_status=publish --posts_per_page=3 --ignore_sticky_posts=1 --orderby=date --order=DESC --field=ID` 一次，三项 ID 顺序相同。两次独立核对，不要求产品双读。未核对同秒并列、受保护内容、身份等价或底层 SQL 次数。Cloud 用 Python 3.12 运行 `PYTHONPATH=cli python3.12 -m npcink_cli capabilities`，11 个命令均声明 GET；仅本地发现，未访问账户、运行或账单。
- **P2 外部接入。** 此前 119 检查应用程序密码不可用，不能据此推断其他站点。Adapter 本地 `4fcf03b` 将 `/health` 中旧的管理员密码推荐改为与 `/help` 共用的密钥配对建议，保留 Basic 的 `type/header` 和备用方式。原推荐字符串在仓内没有其他直接引用；未证实外部客户端兼容。没有创建密码、扩大 `manage_options`、改变配对、MCP、Addon 签名或实际认证。`composer test:all`、`composer analyse:php`、`composer lint:standards` 均通过；PHPStan 存量桩常量重复定义警告仍在。已补真实路由 smoke 断言，未部署执行。需要回退时仅反向撤销该提交，无数据迁移。
- **P3 受控写入。** 抽查 Toolkit `create-draft/update-post/publish-post/trash-post` 已使用 `wp_insert_post/wp_update_post/wp_trash_post`。发布与回收站入口仍检查预演及提交许可；Adapter 走 Core 审批、预检与允许的执行配置。原生 REST 写入不自动经过这套流程。Adapter 本地执行器、回执恢复测试通过，覆盖读取失败、迟到、待定和不一致；不因状态未知重放。未在现场执行写入、撤权、恢复或计费核销。

**停止点。** 本轮移除 0 项、未新增接口或调度，现场内容写入、模型请求、索引重建均为 0。仅在真实任务出现重复读取、授权差异、错误误判或外部客户端兼容失败时重开对应项。CLI 只作开发对照；未验证普通客户连接正式 Cloud 后的端到端操作、CI、生产或人工验收。

### C3 同行对照与重开依据（2027-01-02）

本节补充上面的停止点。后续只在对应任务需要决策时查同行一手材料，写明它解决的问题、本站已有机制、不能照搬的部分和验收方法。以下是文档与源码对照，不代表在 119 安装或实测了这些产品。

| 同一任务 | 同行做法 | Npcink 取舍与验证 |
| --- | --- | --- |
| 外部 AI 查最近三篇文章 | [WordPress MCP Adapter](https://github.com/WordPress/mcp-adapter) 将同一 Ability 经 HTTP 或 WP-CLI STDIO 提供，默认服务器按需发现、查详情、执行。 | 复用现有查询，不按客户端各写一个列表接口。对比相同授权范围下的 ID、顺序、截断和拒绝；P1 的 REST/CLI 对照不能替代 MCP 实测。 |
| 站长只想让 AI 读，不让它发布 | [WordPress.com](https://wordpress.com/support/mcp/) 允许连接时选择只读，并按站点管理工具；[WooCommerce](https://woocommerce.com/document/woocommerce-rest-api/) 同时限制密钥范围和所属用户权限。 | 只借鉴明确展示授权范围、撤权后重新检查，不照搬默认开放写入或另建密钥系统。管理员应用程序密码不是只读凭据。验收要证明同一连接读获准、写被拒、撤权后旧会话也不能继续读。 |
| 查文章时附带增量信息 | [Yoast SEO](https://developer.yoast.com/customization/apis/rest-api/) 能在原生对象响应提供 SEO 数据，也支持按 URL 查询。 | 同权限、已有且低成本的字段优先复用已有结果；不在公开 REST 响应附带内部证据，不因列表请求触发模型或索引。比较同一任务的对象查询、外发和计费次数。 |

**分类查询重新打开的证据。** 在 Toolkit `1647de2` 的 `Taxonomy_Read_Methods::get_term()` 做离线 PHP 替身测试：ID 查询给出 `WP_Error`、ID 未命中给出 `null`、slug 查询给出 `false`，各调用一次，均返回 `npcink_abilities_toolkit_term_not_found`（404）。这证明回调会抹去显式错误，不能证明 119 数据库发生过故障。[Core get_term](https://developer.wordpress.org/reference/functions/get_term/) 可以返回错误或空值；[get_term_by 源码](https://developer.wordpress.org/reference/functions/get_term_by/#source) 在 slug 查询时将 `get_terms()` 的错误和空集合都转换为 `false`。因此仅调整外层判断不足以覆盖 slug。后续在 Toolkit 分别验证 ID 和 slug 的命中、确实未命中、查询失败及无权限，保留错误脱敏；不靠二次查询猜原因，不把不确定结果用于新建分类。此处未改变契约或运行代码。

### C3 常驻 119 复核（2027-01-03）

以下结果更新 1 月 2 日的现场快照和「未部署、未验证 CI」状态，不代表整站与 GitHub 文件完全一致。

- **交付。** Cloud [#1726](https://github.com/npcink/npcink-ai-cloud/pull/1726) `70644583` → `95ef496f`（仅文档）、Adapter [#150](https://github.com/npcink/npcink-ai-client-adapter/pull/150) `4fcf03b` → `9a9c9fc`、Toolkit [#343](https://github.com/npcink/npcink-abilities-toolkit/pull/343) `35e77ed` → `4ddf2b5`。三项 PR 头与各自合并树相同，主线 CI 通过。三条任务分支已收尾；Toolkit 独立工作树已回收，按合并提交恢复。Cloud 工作树审计未改动其他受保护目录。
- **实际变更。** 119 WordPress 常驻站增量同步 Adapter 控制器、Toolkit 两个分类查询文件和中文 PO/MO。四个旧文件先核对并备份，新增文件确认原先不存在，五个写后摘要均与合并版本一致。此前缺少的两个文章搜索文件已在站，不是本次写入。Cloud 同步计划显示运行源码一致（API `8de95880`、Web `fda70816`），未重建或重启。入口检查、Cloud CLI `overview`、Addon 签名权益读取成功；不代表模型执行成功。
- **连接。** 临时管理员访问 `/health`、`/help`、`/connection/manifest` 均为 200，首选设备配对，应用程序密码仅备用；编辑访问三者均为 403。PC 后台实见备用按钮禁用并提示不可用，未启用或创建密码，未建立新配对。
- **分类。** 官方 Abilities REST 的 `get-term` 按 ID 和别名各读一次，均与原生分类 REST 的同一对象一致；不存在的别名返回 404，匿名权限检查拒绝。仅在 WP-CLI 进程内让别名查询返回 `WP_Error`，一次查询得到脱敏 503，无重试；不是实际数据库故障。Smart Ask 使用 `list-taxonomy-terms`，不能据此声称实测了模型调用 `get-term`。

**十个站点问题。** 在同一临时管理员的 WP-CLI 进程内，发起一次站内 REST 文章列表请求，执行六个 Toolkit Ability 各一次，与原生函数独立对照。结果只留数量和一致性，不记录内容。对照不进入产品请求链，不推断 SQL 次数。

| 站点问题 | 样本与结论 |
| --- | --- |
| 已发布多少篇？最近三篇是哪几篇？哪篇手填了摘要？哪篇有特色图？ | 发布总数、忽略置顶后的三篇 ID 顺序、每篇 `excerpt.raw` 和 `featured_media` 均一致。展示摘要不能代替手填字段。 |
| 分类及文章数？哪些图片没有 ALT？当前主题和启用插件数？ | 三个分类名称和计数一致；三张图片的 ALT 元数据为空；主题标识和启用插件数一致。保留 Toolkit 的过滤和受限输出。 |
| 哪些评论待审？最新文章有哪些修订？哪些媒体可能未挂载？ | 三条待审评论 ID 一致；最新文章双方均返回零条修订，未覆盖非空历史。三条清理候选中一条无父对象，标记与原生字段一致；不能推断未被引用或可以删除。 |

**停止与回退。** 对照期间 WordPress HTTP 拦截计数为零。临时账号已清理，检查时队列及待投递回执均为空；未写业务内容、调用模型或重建索引。未新增或移除业务接口。未验证外部 MCP 客户端、真实撤权与在途恢复、付费链路、普通客户正式安装或人工验收。需要回退时先复核空闲、独占锁和逐文件摘要；有漂移即停。按同步逆序恢复 Adapter `8fa453b`、Toolkit `1647de2` 对应旧文件，确认调用方已还原才移除新增 trait，复测权限与查询；回退会恢复旧版错误误报为未命中的局限。

## 第七轨道：六项开发工作的清理候选（2026-12-30，待审）

**本节是候选快照，不是移除授权、已提交的移除归档或上线记录。** 2026-12-30 复核 GitHub Cloud `master`（`b94855ca`）与相关 PR；下列为当时的源码及评审记录，不代表部署、生产使用或人工验收。执行前重新核对合并版本、交付包及实际消费者。后续决策回填原专项记录，不恢复全仓轮扫。

**交接顺序与缺口**（各行末列对应下方命令，不能替代场景验证）：

1. **C2 进入观察期。** Toolbox #559（`f380824e`）已合并，给本地和 Workspace 共用的公开文章搜索补充有界输出描述，不授予 MCP 执行权。保留现有工具与授权，不扩建平台；未验证真实 MCP 客户端。仅有可复现的客户端不兼容、任务失败或消费者变化时重开。
2. **C5 向量事务失败归因更正（#1676）。** `5cacf837` 的 [Cloud CI 三次尝试](https://github.com/npcink/npcink-ai-cloud/actions/runs/52683352730)中，分片 1 的 JUnit 均记录 `tests/domain/test_embedding_transactions.py::test_sql_refresh_is_published_only_after_all_segments[sqlite-backend]` 失败，并非 Connector 超时。`b10b3ed5` 修复 SQL 发布与作用域投影前的校验，[该版本 CI](https://github.com/npcink/npcink-ai-cloud/actions/runs/52714827178) 通过。`09094fcd` [同步后验证](https://github.com/npcink/npcink-ai-cloud/actions/runs/52717261724)通过，#1676 以相同文件树合入 `b94855ca`，[主线 CI](https://github.com/npcink/npcink-ai-cloud/actions/runs/52724597964) 通过。应用默认值已改为 `zilliz_cloud`，原生文章旧检索实现已退出。
   - **生产切换另行决策。** [生产 Compose](../../docker-compose.prod.yml) 的 API、Worker 和 Ops Worker 在未指定后端时仍传入 `postgres_json`；[原生投影后端](../../app/domain/site_knowledge/backends.py) `native_backend()` 只接受开发和测试环境，拒绝生产。仅改默认值不能切换生产文章与媒体链路。这是源码边界，不是生产现场配置或部署回执。
   - **待验证。** 本基线的 119 隔离 Milvus 仍需核对文章与媒体增量、首建、撤回、失败恢复、实际派发及费用。#1680 的向量快速检查仅作内部反馈，生产镜像门禁单独处理；不把候选命令列为主线入口，不替代完整 CI 或现场验证。
3. **C6 本地已核对同任务检索关联，119 待验。** Cloud #1677（`aed774bc`）合入的是同站不同运行的 CLI 归因回归和[逐任务对照要求](admin-cli-read-coverage-v1.md)，不是整页替代。本地候选 `115a8abc` 在 SDK 模拟下通过只读 CLI 从托管父运行的 `managed_search_run_id` 查到同站检索子运行，再按子运行的 `run_id` 读到对应搜索指标。读取时父运行仍为 `running`，子运行和搜索指标均为 `succeeded`，不能据此认定父任务已完成。该样本未验证 119 现场、账本、索引版本或 Web 替代。索引和搜索按各自 `run_id` 关联，`unknown` 或投影 `null` 不能证明零调用。未核对同窗口真实样本、重放计量、独有操作及 PC 异常发现前保留 Web。
4. **C4 受限测试与决策记录已合并，正式托管集成未验证。** Cloud #1679（`f0320a00`）和 Addon #462（`caa1736f`）只合入[签名 HTTP 回环测试与说明](provider-simplification.md)，不含托管运行时或插件执行入口。原候选用 WordPress HTTP 替身和模拟智谱通过两例，覆盖账本关联与紧停拒绝；默认跳过不算通过，显式启用但缺依赖应失败。
   - **G2 冻结组合仅验证离线回环。** Cloud `b94855ca` 上的智谱候选（应用文件与本地 `b8e33ce3` 一致）、Addon `fa91a4c2`、Toolbox `8c722b50` 的对应入口及 Toolkit 冻结夹具，用 PHP 测试宿主、SQLite 和模拟供应商完成 3 个场景，6 次检索请求指纹匹配。正常双任务检索 2 次、工具结果转发 4 次，无串单；互换同内容回执的两次提交均返回 409，零转发，已发生的检索不撤销。恢复场景中，A 丢失提交响应后仍只检索、读取正文各 1 次并完成；B 在检索执行期间撤权，已检索 1 次，之后无提交、正文读取或工具转发。
   - **保留边界。** 上述结果不覆盖其他版本、七牛分支或 #1679 全套共享测试，不证明普通安装的原生 HTTP、PostgreSQL 并发、真实供应商费用或 WordPress 审核采用与最终保存。正式替代和消费者核销前，保留临时宿主、授权拦截、在途和交付回执及 WordPress 采用入口，不为取证触发付费。

### 保留：仍有独立用途或消费者

| 入口与调用方 | 保留原因和可用入口 | 改判前置证据；恢复条件 | 核验 |
| --- | --- | --- | --- |
| WordPress AI → Addon → Cloud 文本、ALT、编辑检查 | 普通文本走 `text_generation`；`alt_text_suggest` 与 `editorial_notes` 仍有契约，后者有 Addon 请求保护与模型适配 | 先对照客户端实发字段、图片输入、结构化输出及拒绝行为；替代丢失可访问性或审阅语义时恢复最小适配 | W |
| Smart Ask、Workspace 和现有工具客户端 | 保留宿主入口、`workspace_readonly` 限制和简单任务直调；复用 Toolkit，不强制经过 Agent | 核对独立安装、授权身份、工具范围和返回格式；用户无法从原入口完成任务时恢复兼容入口 | I、W |
| 媒体消费者、历史结果读取者 | 单图另存、视觉 ALT、受权文件交付、过期清理；开发 WebP 预览只走默认关闭的签名例外 | 核对旧回执读取、交付、过期和越权拒绝；结果不可取或无法清理时恢复交付链，不复活批处理 | M |
| 客户和运营人员 | 账户、试用、订阅、积分、人工处置继续走 Portal/Admin；技术 CLI 不替代商业操作 | 先核对独有操作、账单可见范围及权限；客户无法核账或运营无法处置时恢复原业务入口 | B |

### 冻结：不扩建，不关闭现有服务

| 原入口或需求方 | 替代入口与停止原因 | 重开前置证据与恢复条件 | 核验 |
| --- | --- | --- | --- |
| 已退役的运营顾问、Portal 洞察、巡检执行、定时分析及专用统计消费者 | 查[批次 A、B、F–I](../paused-capabilities/README.md)；复用通用运行记录、授权业务查询和本地 AI | 先证实新的必要操作或异常无法由现有入口承接，经新范围决定仅恢复缺口；历史记录不是调用授权 | H、D |
| 原文章朗读、音频摘要、媒体批处理与治理调用方 | 查[批次 C、D](../paused-capabilities/media-batch-audio-governance.md)；现有单图交付不等于支持音频或批处理 | 先证明真实需求及成熟服务不能承接，补费用、授权和历史结果验证后再决定是否重开 | H、M |
| SEO/AEO/GEO 旧专项请求、图片编辑和高级媒体请求 | 旧专项不恢复；普通文本、图片生成与签名预览各守原边界，不能绕过暂停 | 先核对三仓拒绝及共享执行类型隔离；仅新产品决定和完整回归允许恢复专项，不开旧开关 | W、M |
| Toolbox #559、MCP 客户端及复杂任务 | 工具范围收敛后停止逐题路由、专用提示和平台扩张；由模型选现有业务工具 | 提供真实客户端不兼容或无法完成的最小任务，确认不是数据或权限问题才补工具 | I |
| 模型运营、商业运营及开发者 | 不扩建自动路由、模型竞技、经营预测、第二套预算和无新失败的重复评测；用现有配置、账务和定向验证 | 有可复现的派发、核账或质量缺口并获相应范围批准，才重开对应部分 | P、B |

### 待替代后移除：只审具体重复实现

| 原链路与消费者 | 拟替代入口及理由 | 移除前必须证明 | 停止或恢复条件 | 核验 |
| --- | --- | --- | --- | --- |
| C1 供应商配置 → 模型选择 → Admin/CLI 重复判断 | 复用[供应商事实](provider-simplification.md)与实际派发记录，避免把配置当执行 | 同一请求区分已接入、启用、报价、预算、可派发、实际调用、交付和结算；缺价或超额零派发 | 专有契约、价格或交付状态失真，恢复必要适配，不自动换供应商 | P、D |
| C2 Smart Ask/MCP 逐题包装和重复工具定义 | 既有工具描述与模型自主选择；只退无独有语义的包装 | 对照 #559 合并范围、已发工具名称、参数、拒绝及空结果，核销外部客户端 | 仍有调用方或权限语义不同则保留；已退出后出现真实兼容回归才恢复 | I、W |
| C3 Smart Ask、Workspace、Agent 的重复查询或独立采集 | Toolkit/WordPress 统一事实；精确列表不用向量前几名代替 | 同站同身份核对分页、排序、来源、截断和读取次数；不同授权分别验证，无重复采集或收费 | 数据缺失、授权串用或独立安装受损时回退调用方，不长期双写 | I、K |
| C4 临时 Agent 宿主、测试转发、演示协议及被覆盖的编排 | Smart Ask → Addon 签名 HTTP → Cloud → 托管 Agent → 获准工具 → WordPress 采用 | 普通安装无需手工开窗；按 `run_id` 关联工具、供应商、计量、账本、回执；验证撤权、中断、回执丢失、拒绝与手动保存。演示成功不算正式闭环 | 缺任一环先保留；安全或交付回归只恢复获准的隔离验证路径，不放开正式授权 | A、R、W |
| C5 剩余 `postgres_json` 兼容、迁移与生产媒体 SQL 召回依赖 | 不重复清理已退出的文章实现；分别核销通用后端选择和媒体读写消费者 | 核对实际后端、排序和正文对应、版本冲突、真实 Worker、失败关闭及在途回执；开发 Milvus 不能证明生产 Zilliz 可用 | 迁移或恢复受阻即停；保留未替代路径、SQL 权威检查和 `embedding_json` 恢复事实，仅获准后按恢复点回退，不静默切换或删数据 | K、D |
| C6 运行诊断、用量、反馈、向量、媒体页面的重复分析 | Web 发现异常，本地 AI 经只读 CLI 查证；[覆盖清单](admin-cli-read-coverage-v1.md)中五项均为部分覆盖 | 同窗口逐字段对照范围、异常、影响数、证据时效及操作；保留未覆盖项，检查 PC 失败态与权限，不给 CLI 扩权 | 漏报异常、丢失处置或独有证据时恢复相应视图，不整体删页 | D |
| C7 开发网关特例、测试旁路或临时兼容消费者 | 正式契约及[既有网关保护](wp119-edge.md)，避免复制业务校验 | 核对实际挂载版本、合法请求与越权拒绝、脚本引用、旧客户端和在途回执；测试夹具不等于旁路 | 保护或必要通道缺失即停，按原范围恢复隔离，不靠关闭防护通过 | G、R |

### 不得移除：职责必须连续，不以第三方成功替代

| 责任与消费者 | 权威入口（无可取消的替代项） | 任何重构的前置证明；失败时恢复 | 核验 |
| --- | --- | --- | --- |
| Cloud 调用者、供应商和付费账户 | 身份、站点、能力、外发、报价、预算、权益、实际调用及账本 | 越权和超额不派发，重放不重扣；不一致即停止相关执行，恢复校验并核账 | P、B、R |
| 站长、编辑及业务工具 | WordPress 预览、审核、采用、最终保存；统一信息来源不继承授权 | 拒绝不写入，查询失败、空集、截断和撤权分别可见；异常即停止写入并恢复宿主检查 | W、I |
| 文章、媒体、索引 Worker | PostgreSQL 权威对象、版本、SQL 校验、`embedding_json` 恢复事实和向量生命周期 | 重放先增量后首建并夹历史媒体回执，核对补漏、停付撤回、失败恢复、健康及在途；异常保全数据、恢复原处理，不擅自重建 | K、R |
| 异步任务、交付方和审计读取者 | `run_id`、取消、撤权、未知结果、失败、回调、历史回执及恢复机制 | 区分未调用、失败、未知和已交付，核对撤权时点；证据缺失先查账和回执，不清记录、不盲重试 | R、D |

### 核验命令与归档交接

从 Cloud 根目录按行选用，不是要求重跑整套验证。`git grep` 只定位已跟踪引用，退出码 1 表示无匹配，其他错误不能当作无调用方。I、W 需对应兄弟仓；A 仅适用于已备齐配套测试、PHP curl 和三个 PILOT 路径的原托管候选环境。测试需已准备的隔离环境；以下是后续核验入口，不是本次执行回执。

```bash
# H 历史退役范围
git grep -nE '运营顾问|巡检|音频|批处理|分析' -- docs/paused-capabilities/README.md
# W 宿主请求及 Cloud 契约
git -C ../npcink-cloud-addon grep -nE 'editorial_notes|alt_text_suggest|text_generation' -- includes
uv run pytest -q tests/api/test_wordpress_ai_connector_runtime.py
# I 信息入口及工具消费者
git -C ../npcink-workflow-toolbox grep -inE 'wpab__npcink-workspace|smart_ask|mcp' -- includes
# M 共享媒体边界
git grep -nE 'advanced_media|wordpress_image_editing|BATCH_PROFILE' -- app/domain/runtime/availability.py
uv run pytest -q tests/domain/test_media_artifact_lifecycle.py
# P 派发与预算
uv run pytest -q tests/domain/test_model_capability_budget.py tests/domain/test_provider_budget.py
# B 权益和账本
uv run pytest -q tests/api/test_entitlement_routes.py tests/domain/test_commercial_credit_ledger_queries.py
# A 仅托管候选，模拟供应商；不能替代正式环境验收
uv run pytest -q tests/api/test_managed_agent_shared.py -k loopback
# K 后端引用及生命周期
git grep -nE 'postgres_json|embedding_json|zilliz_cloud' -- app
uv run pytest -q tests/domain/test_site_knowledge_backends.py tests/domain/test_site_knowledge_typed_source_lifecycle.py tests/domain/test_site_knowledge_refresh_safety.py
# D 只读投影与权限
uv run pytest -q tests/api/test_cli_event_facts.py tests/api/test_cli_runtime_pages.py tests/api/test_admin_cli_tokens.py
# R 失败及在途证据
uv run pytest -q tests/domain/test_runtime_failure_evidence.py tests/domain/test_runtime_run_lifecycle.py
# G 开发网关离线契约，不授权切换
node tests/contract/wp119-edge.mjs
```

获准移除前，在原专项记录补齐版本、旧入口和专用依赖、剩余消费者、同任务实际读取/投递/计费次数、在途处置与可恢复的 Git 基线，**先独立提交归档，再改实现**。有独有调用或证据不足即停。移除后复查旧引用、保留链路、权限及失败场景；涉及界面补相关 PC 核对。分记本地、CI、合并、119 候选与验收、生产和人工结果。触发恢复时按批准范围回退对应实现变更并重验，不覆盖混合工作区、不删除历史数据。

## 供应商配置收敛（2026-12-18，批准范围）

先读[决策清单](simplification-decisions.md)。入口只保留一处换密钥；验证轮换、禁用、重复连接、非官方地址、缺价和超额时零派发；再检查文本和搜索共用额度、分项记录不重算、PC 操作及独立复核。M4 切换前检查在途和备份；不能靠复制旧密钥或改写验证记录过关。

## 内部开发收尾：只做两批（2026-12-18，覆盖下方旧计划）

本轮拖慢的原因：把测试数据按生产迁移处理，为尚不存在的用户保留兼容；按文件提交、反复跑 CI 和同步 M4；把新发现的需求不断加入验收。以后按目标而非按文件交付：

1. **删除与收敛**：先查真实调用方并一起改，删除旧档位、退役供应商及旧预算实现，更新测试、生成物和这份记录。允许清掉已核实的废弃开发配置，不为旧测试数据造迁移层。并行任务按文件隔离，本地定向验证；冻结差异后独立 Codex 审查，每仓集中一次 PR，按依赖合并，失败才修复重跑。
2. **一次环境验收**：核实运行版本、在途任务、备份和回滚点，统一同步 M4；看实际解析而非静态绑定。离线回归与有预算的真实验证分别记录。缺报价、缺验证或尚未授权的能力明确暂停，不为通过验收增加回退或拖住其他删除工作。

退出条件：常用型号只有一个配置源；文本只走 Responses；人民币缺价拒绝，失败不换源；无可执行旧档位和无主开关；剩余限制有明确记录。未来平台、生产迁移、自动化扩建和界面重做不在本轮。不要以历史快照中的待办重新打开已完成事项。

**预算收尾（2026-12-18，取代下方旧预算待办）。** 移除旧预占、估价、核销及连接级预算回退。先查 `ProviderBudgetService.native_limits` 和任务的原生声明，再查派发、核销和计量，不要用旧配置解释新请求。回归覆盖日月限额、事务回滚、重放、并发、历史单位隔离和未接入能力零派发。范围与恢复条件见[供应商简化](provider-simplification.md)。代码验证、M4 和供应商实发分开记录。

**四个旧文本档位退役（2026-12-18）。** `text.balanced` 与免费、经济、质量档均不再提供推荐或执行。通用请求默认 `text.ai`，WordPress 任务映射不变。历史记录仅供读取，不要恢复旧绑定。

**文本档位清理（2026-12-18，覆盖下方旧快照）。** `text.economy`、`text.quality` 不再生成推荐或默认绑定，遗留绑定不再参与新路由解析。图片翻译、图库规划和通用 smoke 默认改用 `text.ai`。不改历史账目、向量索引或已冻结的一般任务。详见[供应商简化](provider-simplification.md)顶部。

**Responses 单协议（2026-12-18，替代下方早期快照）。** 文本和视觉只发 `/responses`，目录、运行路由、费用预占和适配器均拒绝退役协议。MiniMax 仅音频，Advisor 保持暂停，M4 Ollama 配置命令只处理向量。旧索引无需迁移。WordPress ALT、图片取证不再双份传图。历史记录不是重建指令，详见[决策清单](simplification-decisions.md)。

**#1555 后续（基线 `a0f6041e`，2026-12-18）。** 删除旧网关编辑条件、五家退役搜索服务共 14 项错误翻译映射、无 Settings 读方的 `RERANK_TOP_K` / `RERANK_TIMEOUT_SECONDS` 示例。图片目录种子与旧 profile 改为按用途命名，未改值、报价或路由。定向 pytest 484、Vitest 80、PC Chromium 4 项通过；未同步环境。

**连接准入收口（2026-12-18，基线 `7a2b406b`）。** 删除注册表重复类型名单和保存／预览前的第二次判断。未知类型与退役类型统一返回 HTTP 400 `provider_connection.unsupported_provider_kind`，不再单列 `provider_connection.kind_unsupported`。仓内前端、Addon、Toolbox 未见旧错误码读方。见 [禁止复建清单](simplification-decisions.md) 和 [向量决策](provider-simplification.md#vector-dev-20261218)。

**供应商收尾审计（2026-12-18，#1551、#1552 已合并，基线 `719aa707`）。** 退役模板已清理；本次未发现可再删的独立运行开关。封网准入、注册、协议、安全、预算与计量回归 512 项通过，非环境验收。

- `provider_connections/admission.py` 按身份、类型、完整地址放行 DeepSeek、百炼 Qwen、SiliconFlow；Ollama 仅开发/测试。MiniMax 保留音频实现，不放开旧连接或暂停入口。未见 Token Plan 接线；测试明确拒绝 Coding 地址，不能据此判断账号套餐。
- `registry.py` 的 OpenAI 样例只在开发/测试装配，HTTP 须显式地址。当时的多协议默认已被本页顶部决定取代。LiteLLM、vLLM、OpenRouter、TEI、Jina 未见可执行专属路径；保留历史诊断、停用、目录过滤和生产凭据拒绝。
- #1541（`19c11145`）已撤美元金额事件与自动换汇；`service_settings.py` 保留的保守预占下界用于下列旧守卫，不是 FX 写方。无原生金额凭证只记有效用量，不将旧正值换汇或把未知算免费。

**P3 旧预算调用审计已由本批退役决定取代。** 不再等待全部非核心能力迁完再删美元派发。

**P2 独立向量空间（2026-12-18，离线）。** `siliconflow:Qwen/Qwen3-VL-Embedding-8B` 独立于 BGE-M3 和本地开发 Ollama。仅验证单条文本、固定线路、4096 维 COSINE 合同和现有人民币分段账本；未验证目标账号实返维度、有效报价和含包装计费上界。不开通保存或真实派发，不切槽、不重建。

**P1 知识库重排（2026-12-18，#1549 已合并 `63c4aab3`）。** 仅受管 `rerank_provider` 指向硅基流动 `Qwen/Qwen3-Reranker-0.6B`，默认关闭。精确和语义组各自核验、预占、结算；单候选不发。只用合成冻结报价与 MockTransport 验证；尚无可信单价、计费上界和真实派发授权，连接保存不等于可用。基线 #1548（`59556bdd`）已合并。封网门禁与扩围 363 过，未配置临时 PostgreSQL 的 26 例跳过。

2026-12-15 开始。目标是**一个规则只改一处，拿到一次请求就能追到实际行为**，不以删行数、抽象层数或文件大小验收。这里记进度和证据索引，不另建框架、重复模块决策或改写历史验收。先读 [AGENTS](../../AGENTS.md)、本表和对应模块记录，再补分支或恢复旧入口。

**当前交接（2026-12-17）。** #1541（`19c11145`）、#1542（`b5339502`）、#1543（`5b423914`）、#1544（`5eef5a8e`）和 #1545（`af6397bb`）已合并。Toolbox #483、#484、#485 与 Addon #403 已合并，Smart Ask 试点候选 `425d89dd` 仅本地，未获高风险精确审查回执。管理模型试跑只接已验证 Responses 文本和现有人民币预占，见[试跑合同](../provider-account-spend-budget-implementation-v1.md#管理端单模型试跑迁移条件2026-12-17)。其余旧预算调用方仍需逐项迁移；不代表 M4 已部署。

**当前本地批次：文本首次报价 → 验证 → 派发。** 先给唯一 Responses 线路登记人民币单价与日月限额，再用同一预算链做首次文本验证；有报价不等于验证通过。试跑、普通文本与图片提示词均不得绕过验证。入队固定单价，出队核对当前线路与有效资格；旧任务缺证据就失败，不重新选模型。图片翻译和关键词规划使用同一路径，首选方案未绑定时才读通用方案，已绑定但失效时不换源。旧测试数据无需迁移；切换前清理旧队列并按当前指纹重新报价、验证。尚未覆盖非文本探测、图像证据和旧预算存储，不能按“全仓已无 USD”交接。按[阶段验收](../development-validation-operating-model-v1.md)集中发布，不为每个夹具或文档单发 PR。

**本地批次已提交：单张生图验证与交付（`d3feecb5`）。** [决策与禁止重复建设](simplification-decisions.md#生图能力与交付只用一个单张预算入口)。能力验证与连接测试共用同一固定请求，不改主机审批、下载安全及 WordPress 合同。已移除零业务调用的旧直接派发方法，保留真实入口的并发防重和派发前提交检查。隔离验证不等于已发布或实发。

**最新决定（2026-12-17）：内部开发直接退役 USD。** #1539（`f3913dc9`）与 #1540（`72e18da1`）已合并。取消旧计划中“等所有写方迁完再撤 FX”的前置条件。新商业金额只取原生人民币结算，删除美元事件、自动换算、默认汇率、设置接口与管理端入口。过往测试数据不回填。非原生调用行不再写入美元估价，零占位不代表免费。供应商派发前的旧预占和参考价仍须独立清理，不能把缺价变成免费。见 [ADR-033 修订](../decisions/033-cny-accounting-and-provider-cost-evidence.md)。

**模型参考资料（2026-12-17）**：移除 models.dev 价格导入和列表、详情中的价格展示。仅保留能力、限制、来源和新鲜度等非价格事实。第三方参考数据不能代替运行报价，不恢复默认美元单位或前端换算。历史价格字段无需回填，刷新时清空。定向后端 38、前端单测 51、PC 模拟 12 通过。

**此前交接（2026-12-17）。** Cloud #1523 已合并至 `master`（`d22d4d87`），本次未部署到 M4。WP 按 B → Addon → Smart Ask 顺序逐项核对精确改动，尚未合并。Cloud #1524（`a282407b`）与 #1525（`fa6a717c`，VL-8B 缺价在商业授权前拒绝）已合并，已离线验证[最小签名查询](../site-knowledge-runtime-contract-v1.md#minimal-signed-wordpress-query)与[原生文章 ID 响应](../site-knowledge-runtime-contract-v1.md#wordpress-native-article-list-explicit-opt-in)，不代表 WP 已切换；远端向量仍缺受控报价和可信计费上界，不能放行。剩余 USD／FX 写方和旧协议按实际调用方逐个替换、验证后再退役，不先撤预算保护或批改默认协议。

**早期记录（2026-12-15）：00–20 本地排查和可独立实施的简化已完成。** 日常修改查[场景反查](#20-场景反查与本地验收2026-12-15)，功能取舍查[第 19 项](#19-兼容暂停与待决策2026-12-15)。[M4 开发候选](#m4-单主切换回执2026-12-15)已切为 Flash 单主并补价。**勿直接退到旧版或用不含新指纹规则的分支覆盖 M4。** [切换与恢复](provider-simplification.md#41-m4-单主与静态估价2026-12-15)。未改默认推理，隔离实测的[同稿摘要](#真实编辑证据与下一步)待人工审核，两批额度均关闭。

## 当前计划：P0–P7

**开发期口径（2026-12-16，用户确认）：当前没有真实用户，不承担存量客户迁移。** 本节是唯一当前简化计划；下方和各模块的编号保留为已经发生的证据，不再按旧迁移顺序执行。不等下一订阅期，不为不存在的存量用户或客户端保留双轨、额外开关和兼容窗口。先反查实际依赖；可直接改内部契约并同步受控调用方，不能据此绕开[跨仓发布规范](../compatibility-matrix.md)或授权外仓修改。


### 线上模型供应商收敛（2026-12-17）

[三家范围、例外与恢复条件](simplification-decisions.md#供应商范围冻结2026-12-17用户确认)优先于早期保留选项的记录。#1530 仅删除诊断脚本固定名单，未删除运行时适配器。以下记录代码进度，不是环境切换或部署证明。

**首批后端：** `provider_connections/admission.py` 统一保存、预览、测试和旧库装配；仅 `GET /admin/ai-resources` 顶层返回 `model_presets`，不另发请求。封网验证三家直连、本地 Ollama、伪地址拒绝和退役连接停用／清凭据；独立服务不改，固定向量槽另验类型和地址。未删底层适配器、未部署。

**首批前端：** 新增表单直接使用目录返回的准入选项，删除本地 16 项预设和厂商推断，地址只读；无有效选项时禁止新增，不影响历史记录查看和停用。隔离 Chromium 模拟 API 59 项、Vitest 51 项通过，见 [Admin 台账](../admin-information-hierarchy-implementation-ledger.md)。

**第二批（基于 #1532）：** 删除 LiteLLM 专属目录适配器、vLLM/OpenRouter 构造分支、五个无消费者的非密配置与 `api`、`worker`、`ops-worker` 的 Compose 透传。旧类型仅用于识别、诊断和退出；封网测试中四种旧类型构造与 Compose 残留 5 例由红转绿；含旧环境密钥拒绝和共用协议共 233 例通过。MiniMax 按用户决定保留，不改变本轮前的准入及暂停状态；未操作运行环境。

**TEI 退役：** 删除专属装配、模型前缀、超时兜底及六项环境配置（含三处 Compose 透传）。默认 smoke 不再要求旧槽；显式旧选择拒绝，旧空间不改名、不与同维新空间混用。保留凭据拒绝和历史诊断，不迁移索引或更改现役模型。

**直连清理（基于 #1534）：** #1532 已拒绝非目标厂商。删除 Anthropic 适配器、专属用量解析、配置与部署透传；移除 OpenAI 官方默认地址、环境地址回退、知识库显式 OpenAI 选择和超时分支。公共兼容 HTTP 必须指定地址；开发样例不带地址或密钥。旧 `openai:` 和 `tei:` 索引与新空间不匹配时拒绝检索，未改索引。DeepSeek 就绪测试用真实注册器与模拟 HTTP 验证 `/models` → `/responses`，不再根据旧环境密钥实发。MiniMax 保留，未部署。

**重排接续：** SiliconFlow 0.6B 尚无受控人民币报价和包含包装的可靠计费上界。精确与语义两组可能分别派发，须逐次预占和核销日月预算，区分 token 与 billed units。Jina 已从候选移除；本批不启用收费请求。

1. 核对运行解析、保存连接、队列及跨仓调用方，区分预设、网关与真正执行方。用同一份受支持连接定义约束新增入口和执行路径，不在前后端各维护一份名单。先移除其他厂商及自定义网关的新增能力，旧记录可诊断、可停用，不自动改绑。
2. 优先移除无调用方的 Kimi、豆包、智谱等预设和 LiteLLM、vLLM、OpenRouter、New API、TEI 专属分支。核实 OpenAI 直连、Anthropic 的依赖，保留 MiniMax；暂停入口按既有约束处理。Jina 重排按 P1 明确停用，不留回退。
3. 按批验证三家允许路径、旧连接及伪装地址拒绝、Ollama 本地例外、历史账目可读和无隐式回退。迁移剩余正金额 USD 写方后再清 FX。每批记录已删内容、损失、验证及恢复条件；不删除安全测试。

### 开发期简化复盘与执行准则

**历史切片（截至 `fb51c203`，不是当前统计）。** 按 Git 区间端点差异统计源码（`app`、`frontend/src`）：`5e43c291^` → `f2b9855d`，首轮 Runtime、直连和单主净减 2,433 行；`f2b9855d` → `a94b9568`，人民币基础与兼容净增 2,535 行；`a94b9568` → `fb51c203`，收回双轨净减 533 行。累计 160 次提交，源码净减 431 行，测试（`tests`、`frontend/tests`）净增 9,762 行，文档（`docs`）净增 1,897 行。提交时间不等于连续工时；不靠提交量、测试数或行数论成效，也不把新增一概算成浪费。

**五个教训：** ① 把无客户的开发系统按有存量客户的商业系统迁移；② 让旧新规则双轨，改一处变改两处；③ 把任务切得过碎，每个小点都交接等待；④ 两会话重复跑大回归；⑤ 核心还没通就扩外围，不敢舍弃未证实有价值的功能。

- **开工先定一条主线。** 写明一个可验证的主场景、规则归谁、真实调用方是谁。当前只有测试数据，查明依赖后直接替换并同步受控调用方，不为旧测试数据做迁移、兼容开关或兜底。无价值功能可以舍弃，不能越过商业冻结、能力暂停、安全和真实业务边界。保留权限及密钥保护、预算和缺价不发、有效在途请求的冻结凭证、防重、事务与金额精度、失败可追溯；不因此获得清库、操作共享环境或付费授权。
- **按完整功能成批。** 执行会话做定向验证和必要的强制门禁，主控只在关键点独立验收，同一批不重复跑大回归，阶段结束再做综合回归。文档只留维护入口、必要证据和取舍，不为每个小点另开一份。
- **执行重点仍属于下表 P0–P7，不另立计划。** 先通**人民币主链**（一个可信报价贯通预占、派发、结算和回读，缺价不发，不回落 USD／FX）；再收敛到**少数官方直连**（明确主备和默认推理，不为未证实有价值的厂商例外留通用层）；然后复查 **Runtime**（同步、队列、用量和后台不另走旁路）；最后**清理与验收**。
- **交接直接回答四问：** 删了哪条规则？同类改动以后只改哪处？如何用 `run_id` 追到路由、派发、结算和失败？核心场景现在能否直接用，隔离验证通过与真实环境启用分别是什么状态？

| 阶段 | 执行顺序 |
|---|---|
| P0 | 明确开发期规则、唯一计划和协作边界；只改文档，单独提交。 |
| P1 | 先反查本次人民币改造的过渡实现，标明可直接删、需替换现有调用方、必须保留；按证据小批净删，不再积累临时层。 |
| P2 | 只走人民币报价、预占、结算和展示；去活跃 USD／FX 及旧价兜底。未知付费报价不派发，不把缺价按免费处理。 |
| P3 | 删除不再消费的字段、配置和冗余受控接口；实际依赖先一并收口。 |
| P4 | 收敛到少数官方模型直连，明确主备和默认推理；不新增私有路由或兼容重发。 |
| P5 | 复查 Runtime、队列、用量和后台路径，避免绕开同一规则。 |
| P6 | 清理已失效的测试与文档；保留仍有效的契约和负向保护。 |
| P7 | 验证常见改动只改一处、一次请求可追完整调用链，完成综合回归。 |

**不可越界。** 保留商业冻结、已暂停能力、费用保护、幂等、权限、安全、事务及已有套餐、积分和权益。执行会话独占本项实现，主会话计划与只读复核；隔离验证、本地提交与环境启用分别汇报。本计划不授权清库或重建数据；数据操作须另行确认范围、备份和授权。不操作真实数据、共享环境、M4 或生产，不外呼付费、不写外仓、不推送或发布。

**当前进度：P0 完成，P1 首批及 P2a–h 已在本机收口，目录与托管元数据只展示明确的人民币文本费率，原生预算限额只认服务设置。签名用量、Economics、运行诊断与单次结果只保留人民币成本凭证；Portal 用量窗口不返回供应商成本。** [供应商 §48](provider-simplification.md#48-cny-06去掉旧写方再接入现有人民币账链)记录账单快照单口径及旧链退出条件。预算与可信文本报价各有一个人民币写入口。WordPress 签名主文本及同一绑定的在用托管文本已在本地源码改走 CNY，未在共享环境启用；未动外围、推理或实际额度。

| P1 反查 | 处置 |
|---|---|
| 可直接删 | 站点用量和订阅预算余量附带的**当前** FX 无本仓生产消费者，本批已删投影、查询和透传。不删已存旧 FX。 |
| 换调用方后删 | 本批让快照与对账改用原账本的整窗人民币凭证，删除 `snapshot_compat` 和家族另算金额；重建不附当前 FX；错币种或空币种原样显示，不判对平。后续先替换在役旧报价、预算表单／写方、派发及 `record_provider_call_usage` 的 USD／FX，再删兜底、设置及旧投影；按实际读者分批，非文本未知付费项没有可信价格则不发。 |
| 必须保留 | 冻结报价与实例、明确零与未知、日/月原子预占、仅新鲜回执可出站、同一凭证单写、历史只读及授权；签名读取、Portal 公开边界、事务、套餐和积分不随删字段改变。 |

Stats／Runtime 契约的 5＋4 个基线红项已定位为离线适配器没绑定合成连接，正确触发 `routing.text_route_changed`；两份测试现共用既有 allowlist／身份绑定，显式注入离线适配器，不改运行校验和产品断言。三份原契约及真实身份错配负测共 49 项通过。P2c 删除目录、托管画像／实例和 Admin 托管元数据的旧 USD 价，隔离 SQLite／私有 PostgreSQL 回归 93 项通过；`check:changed` 67 项通过、1 项按默认配置跳过（私有库已补跑）。内部路由与在役预算未改。 Portal 公开用量契约测试固定两站点相同创建时间，验证原有站点 ID 次序，避免跨秒造数引起偶发失败；没有改产品排序和权限。

P2d 取消原生预算的连接级后备；旧连接的成本标记仍阻断旧表单覆盖，连接本身不再提供可用 CNY 限额。改前定向 14 红（包含错误投影及无配置时的多余 SQL）；改后隔离 SQLite／私有 PostgreSQL 回归 327 项及双库对照 32 组全过，覆盖签名接纳、日月原子性、并发重放、USD 阻断与原生硬停；`check:changed` 55 项通过，29 项私有 PG 用例在独立回归已执行。下一步先统一预算写入与可信报价发布，暂不放行派发。

P2e 替换原预算编辑，不加新路由或双写：缺失、禁用、删除、错误币种或陈旧修订均不能覆盖已有保护；未切换旧运行读到当前适用的人民币预算仍停止，不改历史回执。原生预占、计数器和实际接纳／worker 拦截保持。改前新保存请求返回 422；隔离 SQLite／私有 PostgreSQL 最终 324 项通过（含新建和更新竞争、坏配置保留及原计数范围），Vitest 30 项、默认构建 PC 13 项通过。范围、回退与证据见[预算实现说明](../provider-account-spend-budget-implementation-v1.md)及[Admin 台账](../admin-information-hierarchy-implementation-ledger.md#人民币预算单一写入口p2e)。

P2f 的报价由受控入口写入目录 `text_price_cny`；普通连接、普通刷新和上游价格不具备写权。**P2g** 将 WordPress 签名 Connector `wp-ai.short-text` 内联和队列切到同一 CNY 链，不再由是否带价决定是否校验。基线有价返回 503、无价可走 USD；本批不跳过校验，离线签名 Mock 验证正常报价及日月预算、提交后派发、入队后改价仍用原价、重放不重派、签名回读 ¥0.001820。缺价、缺 CNY 配置或换路由在商业接纳前拒绝；已有任务的 worker 不重选、不走 USD、不新增额度或调用证据。运行中额度竞争及此前已接纳权益仍按原契约。变更门禁 271 项通过，另在隔离 SQLite／私有 PostgreSQL 验证 145 项（含门禁跳过的 2 项签名 PostgreSQL 用例）。维护入口见[供应商 §48](provider-simplification.md#48-cny-06去掉旧写方再接入现有人民币账链)。

**P2h** 按既有候选绑定归属，将普通 `text.ai`、Toolbox Smart Ask、Addon 编辑备注与 Toolbox 文章审阅接入同一人民币链。基线有价 503、无价可走 USD；隔离签名验证内联／队列、冻结价、重放和拒绝无副作用。文章审阅仍只允许内联、`no_store`、单次且无备用；共享 `vision.ai` 仍不接受文本报价。 变更门禁 421 项通过；另在隔离 SQLite／私有 PostgreSQL 验证 204 项（含变更门禁跳过的 3 项私有 PG 签名用例）。

**P2i（保存点）** 删除旧预算回执的美元估算额，保留日月凭证与占用。旧调用占位零不再读 FX，仍是未知而非免费；旧正成本和原生明确零不变。变更门禁 194 项、私有 PostgreSQL 与来源回归 134 项通过。搜索、Reader 与图片来源暂未切换。

**P2i 补充：** 搜索的成功结果和异常不再转抄预算回执 ID；日／月凭证仍由搜索内部结算，按父 run 查证。搜索、Reader、图片来源仍走原路径；缺核实的人民币费率／明确免费依据及每查询／页／源、失败与重试的收费规则，不启用人民币派发，不把旧默认零当免费。

**图片估价清理（#1536 `7688c584` 向量与重排离线保护合并后）。** [删除图片适配器美元与文本估价](provider-simplification.md#图片不走文本估价2026-12-17)，保留按张人民币结算和冲突拒绝；未撤历史读取或旧预占。

**MiniMax 音频（基于已合并的图片清理 #1537 `9954b212`）。** 删除旁白按文本费率估价，保留字符量、时长、交付与原暂停边界。离线 HTTP 与样例用旧正费率复现误计，改后均为未知金额；不动 MiniMax 文本、历史读取或派发预算。

**管理试跑（基于 #1538 `7bf2e0d3`）。** [高价反例与迁移条件](../provider-account-spend-budget-implementation-v1.md#管理端单模型试跑迁移条件2026-12-17)：删除费率会导致超限请求被放行。先换预算再删字段。视觉取证仍有旧成本写方；`provider_reported` 仍用于解释历史缓存证据，不按关键词清空。

**能力验证拆分（2026-12-17，#1545 已合入 master `af6397bb`，未部署）。** 共享模型，不共享资格。文本只发普通文本与 JSON；只有显式视觉探测才发送两张合成图。详见[模型合同](../cloud-hosted-runtime-profiles-v1.md#separate-text-and-vision-evidence)。旧指纹与绑定报价不自动沿用。先完成首次人民币报价与逐次预占，再安排重新验证、正式报价和共享开发环境切换；本批不授权外发。

P2：管理试跑已迁，知识库向量已删除不可达的通用美元预占（见[知识库预算边界](../provider-account-spend-budget-implementation-v1.md#知识库向量派发)）。余下按 `claim_for_dispatch` 追踪能力探测、运营顾问、图像证据和共享执行器。先解决首次探测与正式报价的依赖，再逐一迁移，最后删除旧预算引擎和存储约束。不得将未知价当免费。

### 已批准的减法调整：先修 Responses，再替换来源

这是 P0–P7 的当前实施顺序，不另立计划。P0 实发结果见下，P1 注册表减法已推 GitHub 开发分支，未合并、未部署；后续替换仍是批准目标；具体取舍见[简化决策清单](simplification-decisions.md#responses-主线与来源取舍)。

1. **P0 已在本机完成：公共 Responses 工具多轮适配。** 保持 Smart Ask 的 `hosted_ai_content_support.v1`／`text.ai` 合同，Cloud 适配器按 `call_id` 转换完整无状态历史。签名 Mock 验证每轮只发一次、重放不发、Cloud `no_store`／TTL 0、人民币双期预占与单笔入账，失败不交付终稿。不开试点、不换协议、不改默认推理。
2. **P1 已随 `901d5295` 推送：[删除注册表样例覆盖入口](simplification-decisions.md#已删除注册表样例覆盖入口p1)。** `build_provider_adapters` 直接读取样例设置，注入和启用连接的顺序不变。通用文本目标只保留 Responses；专用能力与显式工具保留，核完调用并迁移后才清旧文本协议，不用双轨或自动回退。WordPress 拥有提示、业务流程和写入。
3. 通用搜索以 DeepSeek Search 替代五家通用来源；产品限定查询最多 128 个 Unicode 字符，超长拒绝、不截断。知乎仅保留内容与热榜。Fetch 替 Jina，删搜索后的批量页面增强；未经核验的来源只作预览，不假造 `resolved_url` 或 `matched`。
4. 三家图库保留；Toolbox 显式选一家，默认 Pexels，选项在本地记忆。不自动搜索、不并发补全。切换须同步实际调用方，外仓写入和环境启用另行授权。
5. 仅对保留路径接人民币报价、预算和结算；未知不当免费。暂不建 OCR、Agent、路由平台或新工作流。再作清理与综合验收。

**P0 真实合成验证部分通过（2026-12-16，已停）：** 当时 GitHub `codex/runtime-simplify-20261215` 核为 `0be15d9e`。M4 `e460e4bc` 仅读取 `text.ai` 路由作参照；本机以该 GitHub 提交的独立 Cloud、合成站点和校验夹具、正式报价／预算写口及签名 Smart Ask 合同直连 `deepseek-flash` `/v1/responses`，不指定推理强度，`no_store`／TTL 0。未部署，未改站点、M4 或共享凭据。

- 真实 POST **6/8**，均 HTTP 200；无重试、备用或补发。单工具及双工具同轮倒序回传各两轮，终稿都符合预期；连续追查首轮成功，第二轮 `provider.output_contract_invalid`，未交付、未发终稿轮。临时脚本在失败断言处先退出，未保留末次响应状态细分和用量，不能归因于截断或配对。下次获批前先补仅含状态、类型、配对判据及用量的失败收据，不留正文、推理或密钥。
- 隔离日／月各 ¥2；出站前检查双期预占、8 KiB 纯 ASCII 包与 1,200 输出上限，按 65,536 输入 token 估算留量（非硬上限）、[官方峰值](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)估每次 ¥0.140672。前五次用量与单笔人民币事件、双期结算合计 ¥0.004082；第六次未知，按整次留量计共 ¥0.144754，不是厂商实扣。临时库已清理。按顺序的隔离 `run_id`（省略 `run_`）：单 `f82da0d6b87c4479bf3dc9f674457396`、`b49c8fec0f9b4dedac60985ce35ccb96`；双 `33f21c6f79314c839a0838257fd27713`、`ec646e1454cd40ef945f36e0fd276363`；追查 `46d0e026707848af96a09f2014352fc0`、`39f1dc3410824e8c8165661c361cd4b8`。

**P0 连续追查专项（单独授权，仅一次）：** 固定 `0be15d9e`、同一签名 Smart Ask 合成合同和官方 Flash Responses 直连；仅本机隔离，先断网演练失败收据，确认日月预占与出站双限。最多 3 次真实 POST、¥0.50，任一到限或出现异常立即停止；不借用前批额度，不重试、补发、备用、切协议或调整推理。仅留脱敏证据，禁止触碰共享环境。

**专项已结束，额度关闭：** 同一装置先断网演练 8 组，再真实 POST 3/3，均 HTTP 200、`completed`。首轮调用 → 带 1 对历史追查 → 带 2 对历史且不带工具返回预期终稿，无缺号、重复或重发。隔离 Cloud `no_store`／TTL 0；每次出站前日月预占均可见，事后各 1 次调用、1 笔人民币事件与两期结算相符。输入 1,199（含命中 256）、输出 317 token；三次峰值留量合计 ¥0.422016，按报告用量计 ¥0.00443224，非厂商实扣。三轮 `run_id` 依次为 `run_662e39f0ab724c49902e7a9c1f7bd4dc`、`run_de8286bf87174d52b2d536f107dc74dc`、`run_811ed4e1a36a4c2f93bd1e7636109963`。仅证明该组合成追查成功，不解释上批异常，不代表实站、上游留存或稳定性验收。

**当前安排：A 优先，B 隔离并行。** 内部开发测试可按明确范围重建，允许短停，不为旧测试数据建长期兼容。保留权限、密钥安全、预算、缺价拒发、冻结与防重；按影响定向验证并跑必要门禁，阶段结束综合回归。短停不等于授权清库、共享环境变更或付费。

- **A3 已完成只读交付，用户体验待验（2026-12-16）。** 主控回执：Toolbox `1f82e112`、Toolkit `7c94ef6f`，Addon／Core 不变。签名 GET、16 项只读能力、站点权限与服务端渲染已核验；完成 1,965 篇文章及 8 张表的校验，保留 4 项备份，主控复核 8/8。未在实站浏览器登录或发问，不能据此认定实际问答体验通过。B1／B2／B3 仍隔离，未切流。
- **A2 已切换 M4 开发候选（2026-12-16）。** 锁定 detached `840b07db533de07b2c66b1617ebfd2c5e698b892`，唯一父提交 A1 `0be15d9e`，仅移植 `ebdd6d86` 三个应用文件和一个测试；不含注册表、B1／B2 或后续文档。离线 517 项通过；主控反馈 WP 模拟探针 9/9（3 题、8 读、9 轮）、独立复核 30/30。不是生产或实站验收。
- **实机检查。** 核对互斥、停入口及写方、排空后验证源码备份和数据库归档，正式 `m4:preview:sync` 升 `20261216_0095`。API 与 worker 的 `app`、`migrations` 受控文件逐个哈希匹配。正式 PATCH 预算、PUT 报价均 200；两容器回读 `text.ai` 唯一官方 DeepSeek Flash Responses，每百万输入／命中／输出 ¥2／0.04／8，DeepSeek 日／月 ¥1／5，SiliconFlow ¥3／15。本地向量绑定通过，保留 2,307 段；调用记录仍为 11,324，旧 USD 回执 28 条均已结。首页、live、容器内鉴权 ready 均 200，代理对 ready 按设计 404。未实发模型、未改 WP；[取舍与恢复](simplification-decisions.md#responses-主线与来源取舍)。
- **A1 首次预检（历史停止记录）：** 无法证明实际扣费绝不超过 ¥0.45；此前的输入留量与本地预占不能保证供应商扣费上限。本轮未加载测试凭据，模型请求 0、费用 ¥0；A2 未启动，M4 未变更。
- **B1a 仅离线协议：** `app/domain/web_search/deepseek.py` 只构造 Search／Fetch 请求和解析结果。调用方给不含 `/v1` 的 API 根地址，沿用客户端 `build_request`；产品查询上限 128 字符。协议、搜索预算及运行回归 96 项通过，含拒绝布尔值和空分数。当时未接线；Search 后续见 B5。
- **托管文本归属。** 通用执行器不再反向依赖 WordPress 连接器；接纳、队列及派发共用 `hosted_model_defaults.requires_native_text_pricing`。对照原规则 78 组一致，含原依赖门禁、签名路由、报价与私有 PostgreSQL 在内 319 项通过。未引入独立图片零价派发或账本。
- **B2 Cloud 已实现单选，未切 M4。** `ImageSourceService` 按选定图库只请求一次；`auto`／`cloud` 默认 Pexels，已固定来源时拒绝冲突。无凭据、空结果、失败或预算拒绝均不改选。`fast_first`／`complete` 不再控制并发或补全。托管图库重载不沿用停用密钥；未托管密钥不清除。保留三家鉴权、过滤、来源署名与原预算，未新增人民币费率。图库与连接回归 117 项、相关契约 6 项、PC 12 项通过。Toolbox 基于 `1f82e112` 的独立补丁已验收，合成站 PC 通过，未提交、未部署。
- **A1 后续独立验收通过（2026-12-16）：** 固定 `0be15d9e`，隔离合成站单题经签名 Addon，`list_posts` → `get_post` → 正确终稿，3/3 POST 完成。应用出口预占 ¥0.45，不是绝对扣费上限或实扣；Cloud 按合成目录计量 ¥0.026298，日月不相加。验收许可已关闭。脱敏回执：`smart-ask-testing/a1-wp-0be15d9e-once/README.md`。
- **B2 跨仓补证。** 主控离线发现 Addon 旧 `allow_fallback=true`；独立补丁后有效、停用、严格预算拒绝分别 1/0/0 次 Mock，三例两项回退参数均为 false，未部署。
- **B3 图片报价（开发分支）。** 沿用目录模型、内部授权与幂等、修订锁和当前能力证明，仅 `image_generation` 的 `image_generations` 实例可按张登记 `image_price_cny`（`per_image_cny` / `price_per_image`）。目录展示值不等于派发许可；派发须在原预算和执行链复核实例与路由，不接编辑、视觉或向量，不动 M4。离线 210 + 314 项通过，含 SQLite／私有 PostgreSQL 并发、同名换址与正式探测入口 Mock 后写价；旧证明可能失效，不自动探测。
- **B3 第二批（开发分支，不是 M4）。** `wp-ai.image-generation` 仅 `n=1`。接纳、worker、预占核对目录报价、实例、连接和能力；走原候选循环与日月双凭证。单价明确 0 与未知分开；正价缺证或冲突不交付、不记金额、保守留占。编辑、视觉及独立旧用途未迁移。WP 编辑器仍默认 2 张，Cloud 不代改；切换前须配套 WP 单张补丁、当前能力证明、受控单价、预算和精确图片主机。
- **配套验收：** 封网复验 297 项（含 Kolors 签名 7 例），另外 699 项含私有 PG 预算回归；初次隔离失效见[决策清单](simplification-decisions.md)。WP 先 B2 再 B3，补丁叠加后 PC 编辑器默认 1、显式 3 保留（旧 `cbd8a85b` 合成出口，未部署，不代表 CNY 放行）。Cloud 拒绝多张；Kolors `16:9/high` 离线发 `1536x864`，非官方明确列举的推荐值，待另行授权验证。
- **B3 联验（`106e909e`）：** 主控核对 WP 配套合成请求：默认 1 张，模拟生成和下载各 1 次，明确零价；显式 3 张拒绝。不是供应商实发或 M4 部署。
- **B4 三图库按次人民币（开发分支，未部署）。** 通过原连接保存入口配置 `image_source_provider.config.query_price_cny`，字段 `unit="CNY/query"`、非负数 `amount`、匹配的 `provider_id` 与 `base_url`（去尾斜杠）。唯一启用的执行连接、凭据、地址及本来源日月人民币限额须匹配；不采信请求自报价。一次查询只发一个 GET，出站前提交双期预占，成功（含空列表）记一次 `cost_cny`，失败保守占用、不记金额；保留原接纳及来源积分。无实际费率、未实发。封网门禁 105 项；另在私有 PostgreSQL 验证 7 组签名 Mock 和同 run 两源竞争只发一次。
- **B4 联验 / B5 搜索（开发分支，未部署）。** B4 主控签名 Mock：图库明确零价 1 次，缺价、禁用各 0。B5 直接、自动取证和后台试跑共用[单次搜索及报价契约](../cloud-web-search-runtime-contract-v1.md#cloud-managed-providers)，不再换源或逐页增强。Toolbox `Provider_Web_Search_Service.php` / `Hot_Topic_Pool.php` 的知乎内容、手动热榜分别发 `zhihu_search` / `zhihu_hot_list`；业务 intent 不作类型别名。`62ad1f81` 主控复核跨仓签名 13 项：DeepSeek、知乎内容、手动热榜、DeepSeek 503 各一次模拟，503 不重试换源、不隐式 Fetch，WP 本地另拒 13 例，日月预算、单笔人民币通过。Cloud 封网签名、失败、重放及私有 PostgreSQL 验过；未实发。旧设置选项待清，不能代替新连接报价和日月限额。
- **B6 单页预览（开发分支，未部署）。** 仅签名显式单页 `source_extraction_preview` 用 Fetch；复用 `deepseek_search` 的连接和日月预算，单独核 `page_price_cny`（`CNY/page`）。不得将查询价当页价、自动抓取或将请求 URL 当最终地址。Toolbox `Rest_Editor_Content_Support.php` 的来源起草仍暂停。封网签名核过单发、重放、空内容、超限、失败和未知；[契约](../cloud-web-search-runtime-contract-v1.md#explicit-single-page-preview)约束未核验内容不产出来源。删除旧 Jina Reader 实现、探测和配置；旧外部服务页选项、探测文案、历史连接及五家搜索环境字段未清，不再决定出站。Jina 知识库重排不在此范围。
  - `84d7758c` 与 WP B5 隔离签名联验 12 项通过：仅显式客户端模拟读取一页，未验 URL 不作证；暂停入口 409 零请求，普通测试路由不转发 URL，通搜、知乎及失败均不隐式抓取。不是用户入口。
- **B7 第一批（开发分支，未部署）。** `wp-ai.short-text` 绑定供 editorial、classification 和 `text.ai`（Smart Ask/FAQ）共用；运行时按已验证实例冻结协议，Chat 证明不能用于 Responses。探测和单模型试跑共用 `compatibility.single_user_input`；同型号异协议试跑 409、无预占，未知协议不再隐式走 Chat。封网覆盖签名工具多轮、推理、预算、重放和失败不换协议。`vision.ai` 共享候选不等于文本计费；不改辅助摘要、Qwen、LiteLLM 默认、Ollama 向量、图像及音频专用接口。
- **B7 辅助路径（封网核对）。** 未声明的兼容目录按运营声明→同实例已存协议→新模型默认 Chat，漏列且无证据不可用；LiteLLM `/model/info` 仍用该文本默认，`mode=chat` 不证明 Responses。`get_ops_summary` 白名单摘要硬编码 Chat，Service 和 Portal 入口均暂停，恢复前须另验协议，不能借用 WP 证明。图片提示翻译和规划从 `text.free-gpt55` 或解析失败后的 `text.balanced` 取实例，复用主链的 `text_adapter_matches` 校验选中实例与实际适配器绑定，失配不预占、不转备用。未新增查询，不改协议、价格或重试。
- **B8 搜索退役（分批）。** 联查执行代码、连接配置、后台、环境与部署选择、测试和文档。已关退役搜索及 Reader 新建、重启和探测，旧行允许查看、停用与清凭据。后台仅列两家可配置搜索，按现有连接识别，缺有效报价明确不可用；删除 34 个旧搜索环境字段及校验，不再向 Settings 投影；`web_search_count` 只统计环境投影（零），不代表可用性，按连接与分项报价核对。保留 DeepSeek 通搜／单页、知乎内容／热榜各自计价；当时保留的知识库 Jina 重排现按 P1 退役。
- **B8 美元减法。** 删除无写方的请求级美元下限、预算键隐式币种和孤立美元格式化器。受管文本及图片提示见下两项。接着替换非本地向量及其他非文本旧路径，再收口能力探测和单模型试跑的旧预占；未替换前保留配置级无价保护。尚未替换的调用仍可将正美元成本经 `_runtime_mixin` 和当前 FX 写为 `cost` 与 `cost_cny`；清完正成本写方才撤换汇和后台汇率设置，最后退出旧预占，保留历史凭证及在途防重。
- **B8 受管文本迁移。** 普通文本（含 `text.balanced`、`text.free-gpt55`）经 `RuntimeService` 接纳／worker → `execute_candidate_chain`；旧路径在无价时仍可走美元，有人民币标记反而被拒。改按连接身份要求整链冻结报价与日月限额，不以有无报价选择币种。公开 resolve 不回传内部价格与指纹。签名内联／队列两种普通用途原 18 例中 14 红；修复后补零价，封网变更门禁 247 过、另验契约及运行事务 113 过。另两处图片提示辅助调用原来直接 `execute_provider` → `record_provider_call` 写旧金额：必需翻译失败停止，选用的规划失败退规则；不得借用图片报价或覆盖父运行。
- **B8 图片提示。** `_image_prompt_snapshot` 仅为必需翻译和显式非快速规划冻结首选文本实例，派发前核对连接、协议及适配器。`execute_image_prompt` 用父 `run_id` 下独立的 `prompt:` 凭证，提交预占后才发，计量沿用 `record_native_text_call`。辅助失败仍可能已有运行接纳；无价不发，已发无量保守占用，翻译停止出图、规划退规则。未绑定开发样例不代表付费授权。签名翻译原 6 例中 5 红；封网修后含改价、漂移、超时、零价与图库对照，变更门禁 452 过、另验执行与私有 PG 预算等 398 过。
- **B8 向量方向（批准，未切换）。** 日常回归用 Mock；授权后的本地 WP 效果联调与生产同款硅基流动 `Qwen/Qwen3-VL-Embedding-8B`，测试索引、凭据与预算独立，仅合成或获授权语料。Ollama 仅离线隐私／对照，不强依赖、不自动回退，不改 M4。Cloud 统一模型、计量、索引，WP 负责体验、权限与独立评测，媒体召回另授权。可选文本重排首选 `Qwen/Qwen3-Reranker-0.6B`，4B 仅对照，一次只用一个。`BAAI/bge-m3` 仅免费对照。向量换空间即使同维也不得混索引，换重排不重建；Jina 已按 P1 退役。
- **百炼仅作后续按量 API 评估。** [向量与重排序](https://help.aliyun.com/zh/model-studio/embedding-rerank-model/)中的 `qwen3-vl-embedding` 默认 2560 维，不与硅基流动 4096 维混用，先验证独立索引再决定切换。`qwen3-rerank` 可单独评估，不假定等价于 0.6B。
- **VL-8B 预占验证（离线）。** `tests/domain/test_embedding_transactions.py` 补 7 例：缺报价、缺费率、日或月额度不足均无派发；输出 token 异常、总数矛盾、负用量均保留日月预占，实际费用未知，不写零元。SQLite 合成报价通过，不代表真价或已启用。
- **0.6B 文本重排（#1526 已合并 `e4acb428`，只做协议验证）。** 在 #1535（`3292c4fd`）后收紧 `SiliconFlowSiteKnowledgeReranker`：只接受 `MockTransport`，复用硅基流动固定地址，禁止重定向；查询与检索共用 500 字上限，每组最多 30 条，超限不分批、不派发，复用文章分组、原文档映射和失败保序；按[官方接口](https://api-docs.siliconflow.cn/docs/api/rerank-post)只发纯文本，区分 `meta.tokens` 与 `meta.billed_units`，缺失不补零。当时只验协议；后续受管连接和离线日月凭证见顶部 P1。
- **商业读数（#1528 已合并 `91188084`）。** `_aggregate_meter_events` 仅保留旧对账和 Portal 仍用的总计 `cost`，新汇总不再算 `cost_usd` 副本或家族美元小计；人民币只取已存 `cost_cny`，保留覆盖、缺口和跨家族去重。旧快照读取不改写，显式重建采用新投影。退役次序见[决策清单](simplification-decisions.md)。
- **连接诊断。** `make provider-status` 按已保存连接与实际注册 ID 的并集列出状态，逐连接保留禁用及未注册原因线索，目录只附加统计。验证仅在临时 SQLite 执行脚本内 Python，非远端或模型可用性验收。
- **固定 BGE 探测（#1529 已合并 `11c4c146`）。** 新保存只认适配器 `reported_model_id`，拒绝无型号回显、错型号、全零或数值溢出的向量。失败不替换原连接；读存量不重探、不追认旧响应、不重建索引。验证限合成 HTTP，不代表真实账号可用。
- **向量默认与专槽分开（#1527 已合并 `11ce964e`）。** `core/config.py` 管本地 deterministic 默认与重置；`vector_profile_contract.py` 管固定 BGE 专槽与空间键。后台和运行时核对专槽自身证据，不拿本地默认补远端型号。仍须独立验证 VL 的保存、探测、报价与上界；不借用 BGE 证明、不切槽、不改索引。
- **VL-8B 单条协议（仅封网）。** `SiliconFlowProviderAdapter` 只接受单条文本，严格核对模型、唯一整数索引 0、4096 维有限非零向量并归一化。12 行重复索引样本整包拒绝，不从试验批量推断厂商限制。用量缺失或冲突保持未知；未接报价、媒体、重排或实发。
- **B8 分段与 SQL 发布（仅隔离）。** 双库签名复现内联父任务曾不可见、队列曾持账户写锁且逐篇提交。独立运行先提交接纳／领取；`execute_embedding_segment` 按父 run 与序号预占并提交，摘要绑定输入及冻结价，调用、计量和双期结算同事务。断点保留已花或未知占用，不重发、不自动续做。SQLite／私有 PG 以合成冻结价和 Mock 验证零价、正价、无量、漂移及旧键；正式请求剥离自报价，未有受控报价和可证明上界，仍拒发。
- **[WP 最小签名检索](../site-knowledge-runtime-contract-v1.md#minimal-signed-wordpress-query)。** 受管 VL-8B 目前没有受控报价和含包装计费上界来源。新检索、同步建索引在幂等复用后、商业授权前拒绝，即使日月预算齐全也不建运行；旧成功或失败仍按原键读取。`claim_embedding_segment` 以冻结上界预占、仅按有效输入用量结算；UTF-8 字节检查不证明计费上界。[上线公告](https://www.siliconflow.cn/news/gnuv7wmztvwaq78ozfhjybmi)文本/视觉输入 0.7/1.8 元每百万 token 和 32K 上下文不是运行报价或计费保证。[重排接口](https://api-docs.siliconflow.cn/docs/api/rerank-post)的 `max_chunks_per_doc`、`overlap_tokens` 不适用于 0.6B，不用示例推定限额。
- **[原生文章只读响应](../site-knowledge-runtime-contract-v1.md#wordpress-native-article-list-explicit-opt-in)。** 仅明确 `wordpress_native_articles_v1` 使用文章 ID 投影。证据过滤后按文档去重、截断前计数，精确／语义分组任一重排失败即整批保序；检索失败不是零命中。普通查询不切换。Addon 输入保留标记，Toolbox 仍须在归一化前校验原始标记及回退证据并本地复核权限；未联调、未授权新增外发。
- **知识库发布边界。** 仅独立文本检索及 `postgres_json` 普通文本 refresh，暂存最多 64 段，完成后在父事务锁内复核取消、站点、模型空间及额度，一次发布；不提交中间进度。第二段错维、末篇写入中断、取消均不发布，独立已发计量保留。拒绝媒体、嵌套、重建、维护及外部向量库路径；不推断 SQL 回滚能撤销 Zilliz。状态、删除及本地路径不切换，不代表已接入正式报价或实发。
- **B3 只读结论：** `compatibility.DEFAULT_TEXT_ENDPOINT` 仍供 OpenAI 兼容目录未声明端点时及 LiteLLM 非向量目录使用，迁移这些调用方前不得删除。
- **A2 静态核对：** `m4:preview:sync` 按当前工作树打包，含未忽略的未跟踪文件，不接受指定提交。获准后用独立、干净的 detached 工作树核完整 SHA 与包清单，不能从开发分支 HEAD 同步；依赖或编排不符即停。脚本可在 API 排空前迁移，超时仍能继续，`recover` 只启动容器，不能代替停写或恢复备份。
- **A2 早期预检（历史停止记录）。** 固定干净 `0be15d9e` 打包预演与 M4 镜像、编排、配置指纹匹配；SSH 指纹匹配，检查时无操作锁，`e460e4bc`／0094 健康，运行表仅终态、`claimed` 为 0（不是停写证明）。唯一 Flash Responses 证明有效。已批准 DeepSeek 输入／命中／输出 ¥2／0.04／8 每百万 token，日／月 ¥1／5；SiliconFlow 日／月 ¥3／15，接受旧图片生成暂不可用。旧 USD 0.5／2.5 是 Cloud 预算，非厂商币种。均未写入，未停服、迁移、同步或实发。当时 A3 仅做模拟预检，后续交付见本节首项。
- **固定候选 `0be15d9e` 的预算阻塞。** 隔离 SQLite 走正式保存服务与守卫：双厂商均 `ready`，但 `ollama-m4-embedding` 从宽松无预占变为 `provider.budget_configuration_missing`。站点知识实际投影为本地 `npcink-qwen3-vl-embedding:8b-q4_k_m-mmproj-q8`（2,307 分段、64 条知识调用），不同于 `embed.default` 首选 `embeddinggemma-2:440m`。SiliconFlow 向量专槽未配置，未查到 bge-m3 调用；Kolors 则是图片生成唯一绑定，26 条调用。价格与[恢复条件](simplification-decisions.md#responses-主线与来源取舍)见决策清单。
- **开发知识库本地向量修复（已随 A2 同步）。** M4 只读核实：唯一专槽指向受管 Ollama 监听，`/api/tags` 与本机 manifest `f7bf00e4e668` 一致，`/api/show` 对应本机权重 `a81ec5d9211f` 和投影 `36c44edfbe48`（完整哈希及大小匹配），未见远程模型或主机标记。只证明检查时该模型，不代表整机禁云。正式保存上述两家预算后，隔离 SQLite＋模拟传输验证图文保留用量、不占厂商预算；每次操作只核一次唯一连接，每段核实适配器，错绑、代理、旧回执均不发。
- **不换索引。** M4 只读聚合：2,307 段均为 4,096 维，`image_pixels.v1` 2 段、文本 2,305 段。暂不换[硅基流动 BAAI/bge-m3](https://www.siliconflow.cn/models/BAAI%2Fbge-m3)：远程文本 1,024 维需另批外发、重建与图像处理方案，不能沿用现有图文索引。
- **影响核查（M4 存量调用行，不是当前请求量）。** 9 个启用来源均无连接后备预算。除上述图片与知识库，豆包搜索 21、Pexels／Pixabay／Unsplash 41／45／35，OpenAI 兼容与本地来源还见图像证据、图片生成、图库辅助、视觉及文本调用。Reader 有 10 条历史记录，不据此断言仍启用。旧守卫会拒绝缺策略或 CNY 策略的旧派发；还涉及自动搜索／逐页增强、站点取证、翻译／规划、独立模型、管理试跑／能力探测和使用该守卫的运营摘要，按原路径失败或降级。共享文本走原生计价不等于其辅助调用可用。

**此前 M4 只读记录（2026-12-16，非本轮在线复查）：**

- M4 部署回执为候选 `e460e4bc`、打包时源码干净，API 版本及路由、适配器、预算三个文件摘要相符（非全树证明），实际库 `20261214_0094`。只读事务按是否配置凭据的布尔投影运行原 `text.ai` 解析器：唯一健康候选 `deepseek/deepseek-flash`、Responses，连接就绪、官方 `/v1/responses`，未设推理强度，容器未见 HTTP(S)／ALL 代理环境变量；未发包，不证明网络中间层。每百万 token 输入／命中／输出仍是 USD 0.30／0.006／1.20，无原生人民币标记；预算启用但不严格，显式及连接后备均无该厂商策略，不能把它当作人民币保护。
- **不能只换源码。** `0be15d9e` 包含 P0 和共享文本人民币接纳，缺价／日月限额会拒绝。另获授权后，先停接纳、排空在途与队列、停旧写方（核对时 `claimed` 为 0 不代表已排空），备份并在隔离库验证可恢复的数据库、运行配置与镜像。`20261216_0095` 独占锁两张预算表，四列改中性名、原值标 USD；API 和 worker 同步切换，不混跑。复核精确路由证明、正式人民币报价与日月上限后才验收。若未写 CNY，可验证降级并同步回退；任一预算表已有 CNY 会拒绝降级，先封存差量并另批恢复一致备份或前向修复，不删账。
- **跨仓只用合成数据。** Cloud `no_store`／TTL 0 与 [Responses 无状态 `store:false`](https://api-docs.deepseek.com/zh-cn/guides/responses_api/) 都不证明供应商零留存。按[开放平台隐私政策第六、七、九章](https://cdn.deepseek.com/policies/zh-CN/deepseek-open-platform-privacy-policy.html)，除另有书面约定，加密处理和去标识化后的输入输出可能用于训练、评估等；尚未确认账户例外或业务数据固定删除期限。

**03–05 历史记录（图库并发已由 B2 取代）：** 六家普通搜索共用证据过滤，去掉猜词联网，图库共用请求收尾且保留 `fast_first` 后 `complete`。取舍和验收见[禁止重复建设清单](simplification-decisions.md)。六家**均可配置**，没有证据说六家都在实际使用，也不能因没有点名就下线。只读核对：Toolbox `Provider_Web_Search_Service.php:95–120` 点名知乎，`Hot_Topic_Pool.php` 依赖知乎热榜，`Rest_Editor_Content_Support.php:520–538` 用 Reader 预览；`assets/editor-content-support.js:8427–8658` 先取 `fast_first` 再 `complete` 补全，Addon 校验后透传模式。

**后续 06/07 核对结论（主控独立离线，非真实调用）：** [DeepSeek Fetch 文档](https://api-docs.deepseek.com/zh-cn/api/fetch/)所示 `title`／`content` 不足以证明抓取 URL；只返回二者或返回错 URL 均 `blocked`（0 条），同 URL 才 `ready`（1 条）。Toolbox 还校验 `resolved_url` 和 `matched`，不能拿请求 URL 伪造证据。[DeepSeek Search 文档](https://api-docs.deepseek.com/zh-cn/api/search/)规定 `query` 为 1–10,000 个 Unicode 字符且不能全为空白，选填 `ori_question` 才限 1–128 个字符。128 是拟采用的产品限制，不是厂商查询上限；当前 Cloud 对 128／129／500 字符均保留，不静默截断。这是调整前的离线证据，不代表替换已实施；仍未实测质量、时延或成本，人民币费率与收费单位仍待核。

## 怎样继续

按上面的[开发期执行准则](#开发期简化复盘与执行准则)，每批只负责一个完整场景：盘点入口和数据流 → 核对调用方与反例 → 判定删除 / 合并 / 简化 / 保留 / 待决策 → 最小修改和对照验证 → 在已有维护入口同批记录。不为打勾制造重构。

- 优先删除无消费者且无保留义务的代码、直接调用、复用已有能力。没有变化需求不加配置；未知结果不能靠盲目重发掩盖。不同信任边界、时序、存储和计费语义不强行合并。
- 在已有权威文档简记以后改哪里、为何取舍和如何验证；有真实回退条件或缺口再补。总表只索引必要证据，不重复模块记录。文档与测试不是第二份业务规则。
- 本表新发现的问题只自动处理等价简化。功能取舍、外部契约、费用、历史数据、权限变化和证据不足的删除集中列待决策，继续独立项。外仓只核对契约；不操作共享环境，不付费探测，不发布。常规先 `pnpm run check:changed -- --plan <文件...>`，再定向验证和阶段 `pnpm run check:changed`；界面按 PC 规范另验。

## 顺序与进度

[R] 指 [Runtime 决策](runtime-simplification.md)，[P] 指 [供应商决策](provider-simplification.md)。以下为既有处理台账，当前执行顺序以本页 P0–P7 为准。章节编号指维护入口，不代表线上状态。「基线已核」是已有改动的复查，非全模块无风险声明。

| 号 | 模块 | 状态与证据 / 下一检查点 |
|---|---|---|
| 00 | 已有成果 | 基线已核，见下方 |
| 01 | 供应商与模型接入 | 基线已核；[P] 1–20、24–27、38–39，连接而非旧开关；保留专用协议与历史价格 |
| 02 | 模型选择与路由 | 基线已核；[P] 21–23、28–29、35–36，[R] 14–15，主备与能力证据 |
| 03 | Runtime 主链 | 基线已核；[请求地图](../wordpress-ai-request-path-map-v1.md)、[R] 1–17，契约、幂等、授权、派发、回显各自有主责 |
| 04 | 异常、重试与超时 | 已处理：[P] 32–33、[R] 23，合并目录错误与兼容判定，保留不同层的预算和重试职责 |
| 05 | 校验与转换 | 已处理：[R] 19、24；删除九处重复能力判断，保留可变数据和契约边界 |
| 06 | 数据访问 | 已处理：[R] 20、[P] 28–29、[用量目录](../usage-rollup-batch-statistics-v1.md#interactive-catalog-readers-2026-12-15-simplification-06)；专项和商业读写分到 11、16 |
| 07 | 队列与异步 | 已处理：[R] 17、22、25；入队、领取、终态各一处；旧快照持久修复待决策 |
| 08 | 用量与费用 | 已处理：[R] 21、[P] 30–31、34；计量归属与用量字段，保留预占和实际费用差异 |
| 09 | 配置与环境 | 已处理：[P] 24–27 和下方 09；M4 透传、表单旧响应分别见 18、14 |
| 10 | API 与服务层 | 已处理：[R] 26，服务装配、公开投影和领域错误；用量见下方 10 |
| 11 | 专项业务 | 已处理：11a [搜索与图片响应](../cloud-web-search-provider-integration-standard-v1.md#maintenance-note-2026-12-15-simplification-11a)；11b 合并媒体和知识统计的六个纯函数 |
| 12 | 健康与后台任务 | 已处理：12a 健康扫描与 worker 共用规则；12b 出站回调签名，见下方 |
| 13 | 观测与 CLI | 已处理：[R] 27，共享运行范围、去掉无效分组和完整明细加载；保留网页独有证据 |
| 14 | Admin | 已处理：[服务设置](../provider-account-spend-budget-implementation-v1.md)、[台账](../admin-information-hierarchy-implementation-ledger.md#服务设置等价简化2026-12-15)；跨端重合见 15 |
| 15 | Portal、登录、公共站点 | 已处理：15a 开发入口、Cookie 与本地缺省；15b 展示和下载，见下方 |
| 16 | 账户与商业链路 | 已审查：只去掉新订单限流的纯转发；授权、试用、结算与历史不变，见下方 |
| 17 | 测试 | 已处理：合并两组测试准备，修复联合收集与关闭告警；保留保护性断言 |
| 18 | 工程与部署 | 已处理：删两处失效调试透传；保留真实主机限制、门禁与恢复能力 |
| 19 | 兼容与暂停 | 已核三仓契约；见下方待决策表。保留已有行为，不授权退役、启用或迁移 |
| 20 | 最终验收 | 已完成本地[场景反查](#20-场景反查与本地验收2026-12-15)；不等于编辑器真实采纳或发布验收 |

## 证据与边界

- 00–03（2026-12-15）：本地 `8f49b4b8..4376a8e5` 48 提交，85 文件。刷新后 `origin/master` 仅多 `533877d0` 的开发服务器交接说明（含 AGENTS 独立段），未合并。核对注册、目录、候选、请求映射与执行；15 个文件 609 项通过（目录、上游、连接注册、发布模式、选路、契约、执行/特征/事务、三种适配器、映射、载荷边界、Connector API），1 条 Starlette 弃用警告。不是全仓验证。新建本表并从 AGENTS 链接，避免维护记录缺少跨模块顺序；回退仅移除导航及本表，保留模块决策。
- 04–05：`0a6dadee` 本地 `pnpm run check:changed` 1,061 项通过，1 条 Starlette 弃用警告；Ruff、37 文件 mypy、前端类型、ESLint、Admin 契约和发布策略通过。
- 06：扫描 `app` 循环内 SQL 和仓储调用，排除单次迭代查询、不同健康并列规则、逐项授权/租约/删除与写入事务，不按文本命中数批改。用量两接口确有逐画像查询，已对照处理。
- 先保留：少数直连是方向而非厂商白名单。旧开关失效不说明旧连接可删；未重新核实生产存量。旧快照持久修复须单独核对取消和幂等，不通过提前提交改变事务。

## 09 设置与环境（2026-12-15）

- 对 240 个 `Settings` 字段做精确名称初筛，再核非 Python 入口与动态读取。九个未在其他 Python 文件直接命中的名字中，八个是生产禁止非空的旧凭据（动态 `getattr`），`tei_model_ids` 参与启动验证和运维状态读取；都保留。七份 Compose 不能单凭 Settings 无字段删配置：Next、引导、状态脚本、proof 各有消费者。M4 两份 `LOCAL_DEBUG_DOCK_ALLOWED_HOSTS` 未见当前消费者，18 已核对启动链并删除透传。
- [预算默认值](../provider-account-spend-budget-implementation-v1.md) 与站点换绑天数各自复用已有领域常量。媒体识别计划的读取在 Admin 和运行侧重复；只改 `service_settings_values.media_recognition_config`、`platform_timezone`。只返回允许的字段，不合并实际启用条件、写入校验、跨日窗口和时区计算；保留旧服务模块常量导入。回退整批设置代码即可；只有读取契约分化才拆开，不能借此开放存量配置字段。
- 改前 28 项通过；三项请求 JSON Schema 哈希一致，864 组设置投影与旧版一致。改后设置、预算、图片证据、换绑、部署与安全契约共 164 项通过；补保留常量导入后复验 8 项，1 条 Starlette 弃用警告，Ruff/mypy 通过。无配置写入或发布。

## 10 API 与服务（2026-12-15）

- [R] 26 保留授权与调度差异。用量侧九个纯函数原有九组重命名导入；改为直接标明 `value_helpers` 来源。UTC 时间格式只改 `_format_datetime_or_empty`。按[既有契约](../service-settings-projection-remediation-2026-09-09.md)保留 `UsageService` 的兼容方法和必填 / 可空签名，不把时间窗、查询或计费搬进去。恢复原委派无数据变更；仅在输出格式确实分化时拆分。
- 改前 helper 两项通过，补空值、非 UTC 对照后，用量服务、统计、汇总共 44 项通过，Ruff/mypy 通过。媒体测试的关闭告警在 17 单独复核。
- 06–10 阶段门禁：`7c0a0cfe` 的 `pnpm run check:changed` 本地通过，1,135 项、1 条 Starlette 弃用告警，47 文件 mypy、Ruff 及命中的前端和策略检查通过。

## 11 专项业务（2026-12-15）

- 11a：对专项模块按函数体筛重复，复核调用和边界。合并六家搜索计量、三处缓冲响应大小及两处结果 URL 检查；入口、反例、撤销见上表。搜索、图片、知识、配额、反馈、审阅、排版、音频、站点分析、媒体批次与治理等 22 文件 357 项通过，1 条 Starlette 弃用告警，Ruff/mypy 通过。共用默认错误码带 Tavily 名称，转 19。
- 保留：知识同步按来源检查文档存在、非陈旧分块数，增量媒体才比较哈希与嵌入空间；前一项可替换同一来源，配额锁后还要重查，不用批前快照代替。排版是确定性 inline/no_store，文章审阅要对齐快照与证据，音频暂停不开放。反馈 `_rate` 无样本返回 0，`_quality_rate` 返回空，不能让无证据变成低分。相同异常构造或数字转换也不改变各专项的异常类型、缺省值和信任边界。
- 11b：媒体、知识统计共用 [run_metrics](../../app/domain/observability/run_metrics.py) 的成功率、均值取整、P95、UTC、时间展示和错误摘要。P95 过滤负值后取 `floor((n-1)*0.95)`，用量侧则把负数归零并用另一种排名；插件成功率有下限，不能并入。查询、时长起点与时区处理顺序、分组和分母留在原领域。两边共 484 组值对照一致；媒体及知识观测、门户、留存等 93 项通过，1 条 Starlette 弃用告警，Ruff/mypy 通过。撤销本批仅恢复内联函数；口径分化才拆开。

## 12 健康与后台任务（2026-12-15）

- 12a：逐一对照 `app/workers`，七个 worker 共 17 个同名同实现函数收为 [support.py](../../app/workers/support.py) 四个函数；整数失败回原默认值，列表只取字典、键转字符串，关闭资源不吞异常。独立健康检查与定时任务的装配代码完全相同，改 [provider_healthcheck.run_once](../../app/workers/provider_healthcheck.py) 一处；独立日志保留原结果，定时任务仅摘摘要。
- [健康扫描](../../app/domain/catalog/service.py) 看过去 24 小时调用记录并存快照，不是主动探测。保留启用连接解析与失败边界；刷新目录、延迟摘要、告警和用量汇总各有不同读写。未合并常驻执行、回调、修复时钟、数据库连接恢复、心跳和 13 个 cadence 任务的间隔。回退本批无数据迁移；仅当输入格式或扫描入口语义分化才分拆。
- 17 个原函数逐份比正文、两段扫描逐字对照；workers、连接恢复、健康评分、目录、模型成本和心跳 135 项通过，1 项因本机支持 AVIF 跳过，Ruff/mypy 通过。
- 12b：三个出站回调各拼九行签名原文。现在只改 [signed_callback_headers](../../app/adapters/callbacks/signing.py)。Runtime 仍在 `callbacks/http.py` 取实际路径和查询串，使用稳定派生密钥、批内缓存、独立 trace 与目标固定；未签名分支不变。两个投影 worker 走 `projection_callback_headers`，签 WordPress 固定路由（不含 `/wp-json`），用 SHA-256 派生和各自种子，摘要本身已是 32 位十六进制。诊断按事件、性能按时间戳；保留启用值解析、回调 ID、超时和非 2xx 处置差别。字符串 `false` 的历史解析差异转 19，未改开关。与 `/open` 入站登录和支付无关。
- 改前签名测试和新增两条独立重算断言通过；固定时钟的模拟请求、响应与运行头部 252 行摘要前后一致，未访问外网。workers、签名、队列投递、执行 190 项通过，AVIF 跳过 1 项、Starlette 弃用告警 1 条，Ruff/mypy 通过。回退需同时恢复三处计算；只有签名协议分版才拆开，不能统一密钥派生。

## 13 观测与 CLI（2026-12-15）

- 六条只读命令、服务路由参数、令牌白名单与 M4 代理静态契约由 `cli/tests` 核对；本地假服务器验证 GET，没有连接 M4。当时混跑 pytest 时 `cli/tests/conftest.py` 会遮蔽 `tests.conftest`（17 已修复）。分开跑 50 + 77 项通过，1 条 Starlette 弃用告警。
- [既有分工](../cloud-admin-visual-information-architecture-review-standard-v1.md#operational-web-and-cli-boundary) 不变：异常交接保留问题、范围、样本和精确运行。四类异常只对调用缺口取 context 对照；反馈只有聚合，审计只读元数据，不能替代编辑质量分母、审计详情或运行逐笔费用。没有移走网页入口、改 CLI 安装包或扩权。异常筛选的边界样本转 19。
- 11–13 阶段门禁：`7b210c5a` 的 `pnpm run check:changed` 本地通过，1,152 项、1 条 Starlette 弃用告警、66 文件 mypy、Ruff 及命中的前端和策略检查通过。

## 14 Admin（2026-12-15）

- 对 `frontend/src` 进行 TS/TSX 函数体去空白重复初筛（长度 >130 字符共 21 组），另查 09 的设置回退。服务设置已收口。Admin 内部重复的短渲染回调不能证明请求依赖、草稿生命周期、失效条件相同；不做跨页面通用编辑器。开发入口、登录 Cookie、工单附件、Portal 展示转 15。未改已验收的交互和信息层级。

## 15 Portal、登录和公共站点（2026-12-15）

- 15a：两处开发登录各维护近百行相同来源判断。以后只改 [dev-entry-origin.ts](../../frontend/src/lib/dev-entry-origin.ts)：查询来源、Origin、Referer、转发 Host、Host、请求地址、公共地址依次选择。仅用于跳转/转发来源，不授权；两路仍先检查环境和请求 Host，保留 Admin 密钥登录、Portal 邮箱与二次验证、各自路径约束。开发默认 URL、邮箱和站点只改 `lib/env.ts`，不改生产限制。
- Admin 登录与初始化只复用 [copySessionCookie](../../frontend/src/lib/response-cookies.ts)，各自传入原本唯一允许的名称；通用代理转发全部 Cookie，且空数组回退不同，不能套用。公共站点计划、注册与登录流程不因组件相似共用授权状态。撤销 15a 同时还原路由与辅助文件；仅在跳转优先级或 Cookie 筛选契约分化时拆开。
- 改前 27 项。6,750 组模拟来源分别与两份旧实现一致；改后登录、安装、环境、二次验证等 46 项，开发登录静态契约、ESLint、类型通过。不是远程登录或部署验证。
- 15b：Portal 站点页和账单列表同一连接标签改 `lib/portal-site-display.ts`；站点用量和积分来源的日期解析、当天/跨年显示只改 `lib/portal-credit-sources.ts`，不改今日/时段选择或账本。工单见[台账](../admin-information-hierarchy-implementation-ledger.md#工单共享下载2026-12-15)。函数体重复初筛从 21 组降至 12 组；其余短回调、各自请求状态和按模块翻译的时间线不跨域合并。可独立回退展示和下载；只有产品显示规则、浏览器交付要求不同才拆开。
- 10 文件 72 项单测改前后通过，静态契约、类型、ESLint 通过。PC 定向用例首次 9 通过、1 个 Admin 附件夹具失败，按真实契约修复并单独复测通过；含公共状态、邮箱登录、管理员登录拒绝、站点用量与状态、工单。无外部请求验收、快照更新或真实写入。

## 16 账户与商业（2026-12-15）

- 按[商业冻结与例外](commercial-development-next-stage-v1.md)核对账户、会员、站点授权、订阅、积分包、试用、支付回调、退款、额度和账本。`_portal_new_order_guard` 只有三处调用，不处理错误或状态；三个 `new_order_guard` 直接延迟调用 [enforce_portal_subscription_order_rate_limit](../../app/api/auth.py)。仍在 Portal 授权、回执查找、领域持久重放与紧急停止判断之后执行；不要提前调用或在重放时再占额度。回退只恢复转发；仅当三个入口必须共享新的 Portal 适配逻辑才引入。
- `commercial/mixins`：新单和试用受销售可用性保护，不等于停止既有结算和退款。保留 `_subscription_commerce_mixin` 的共享试用资格、账户锁和套餐恢复，`_payment_mixin` 的通知重放、未知退款对账和累计冲销，`_runtime_mixin` 的授权/用量归属与 `commercial/credits.py` 的积分规则。未合并循环内逐账户或逐订单的权限、锁和状态复核；决策仓储还有独立序列化隔离测试，不能以方法同名改多继承解析顺序。
- 改前共享限流、重放与未知状态 20 项通过。改后本地模拟 467 项通过、1 项缺一次性 M4 PostgreSQL 跳过、1 条 Starlette 弃用告警，Ruff/mypy 通过。没有订单、价格、授权、销售配置或历史数据变更；不证明真实交易、并发 PostgreSQL 或生产。

## 17 测试（2026-12-15）

- AST 函数体筛重后核对断言和故障注入。Portal/Web 的五种邮件记录只改 [RecordingPortalEmailSender](../../tests/api/portal_email_test_support.py)，Portal 子类仍负责工单通知和故障。四处支付宝合成密钥、三处签名只改 [alipay_test_support](../../tests/alipay_test_support.py)，每次新建测试密钥，签名独立于应用，退款不再导入其他用例文件。不合并不同接口的断言、旧配置拒绝与权限反例。
- 原联合收集出现 7 个导入错误；明确 `tests` 包后 `pytest --collect-only -q tests cli/tests` 收到 6,502 项。媒体 flush 错误测试在析构时第二次抛出中断；测试流先真正关闭再抛出预定中断，仍核对主异常身份，新增已关闭断言。以 `-W error::pytest.PytestUnraisableExceptionWarning` 验证，联合小集 53 项通过；邮件、支付、媒体等定向 400 项通过、1 项缺一次性 PostgreSQL 跳过，仍有 Starlette 弃用告警。十文件 Ruff 通过。
- 只改测试；包标识、关闭夹具可分别撤回（将重新暴露上述失败），共用夹具与导入方一起撤回。只有模拟协议或故障语义分化才拆；不以放宽断言、过滤告警或删除用例修复。

## 18 工程与部署（2026-12-15）

- [命令清单](../engineering-command-inventory-standard-v1.md)核对根 132、前端 33 个命令，各自无完全相同命令体。构建、预览、发布、回滚的目标、密钥来源和验收责任不同，不把名字相近的入口折成同一脚本；保留 CI 和恢复门禁。
- 旧调试入口移除后，仓内 `NPCINK_CLOUD_LOCAL_DEBUG_DOCK_ALLOWED_HOSTS` 只剩主预览和前端槽两处透传。核对 `frontend/scripts/m4-preview-start.sh` 的构建/开发分支和槽的直接 Next 命令，删除两行。仍按 [前端开发说明](../../frontend/DEVELOPMENT.md)分别维护 `NEXT_PUBLIC_MINI_DEV_HOST_ALLOWLIST` 和 `NPCINK_CLOUD_FRONTEND_DEV_HOST_ALLOWLIST`；没有放宽缺省值。仅恢复有明确读取方的调试入口才恢复相应透传，不导入旧环境或修改主机。
- 改前后七文件 184 项通过。逐份解析 YAML（保留 `!override`）仅少目标键。工作树没有 `.env`，未解析实际环境；Compose `config --no-env-resolution --quiet` 对 dev + preview 和模拟槽参数均通过，命令清单与发布策略通过。`check:changed -- --plan` 标记 L2，静态验证不代替 M4 构建、部署与人验。

## 19 兼容、暂停与待决策（2026-12-15）

对照[兼容矩阵](../compatibility-matrix.md)、[可逆暂停](../reversible-feature-pauses-v1.md)、[专项 SEO](../seo-specialist-pause-v1.md)和 [R] 第三阶段。仅核本地源码：Cloud `f48f353e`、Addon `5fdbf93`、Toolbox `79a65914` 所在有本地改动的工作树，不代表已安装版本。Addon `class-cloud-runtime-request-guards.php` 仍要求 `wordpress_operation.v1`，兼容路径仍有 `text.balanced`，客户端保留同站点幂等查询。未改契约名、版本地板或发版行；发版另按矩阵更新。

- 集合对照：Cloud 与 Addon 的 10 个专项任务一致；Toolbox 用整体暂停。三仓共有 `advanced_media`、`audio_generation`、`cloud_inspection`；Cloud 另有 `wordpress_image_editing`，Toolbox 另有 `source_drafting`，不是缺项。Advisor 单独暂停。单图 `save_as_new.v1` 仍走有界预览，不能放开批量或授予 Cloud 写权。保留旧结果、播放、普通标题/摘要/ALT、单独生图和本地确定性检查。更新暂停表的差异说明，未改任何开关。
- 本地暂停、单图例外、投影回调、旧幂等与标题脱离旧档位 189 项通过，1 条 Starlette 弃用告警。以下默认**不改行为**，无需逐项批准才能结束等价简化。按优先级列重新评估门槛；仅文档改动，撤回不触碰实现或数据。

| 问题 | 建议与再次处理的条件 |
|---|---|
| 跨仓反馈（20 反查补充） | 经确认另在 Addon `6406492` 修复标题和正文摘要的本地关联；见[断点、跨仓联调与验收条件](../current-wordpress-ai-entry-to-feedback-flow-v1.md#标准文本反馈复核2026-12-15)。未改 Cloud 契约或恢复旧远程任务。 |
| 12b 回调启用值 | 已核通用写入方，见[后续核对](#后续核对2026-12-15)。新增数据用布尔；本次开发库四键全缺失，不能据此更改其他环境的投递。 |
| 旧费用、连接与选路 | [P] 2、4、12、20、27：不恢复空开关，也不删旧连接、价格、`timeout`、`metadata.model_ids`、历史档位或人工留空。旧开发样本并非生产；先核启用/停用连接、绑定、队列、完整价格、历史对账与外部调用。图片翻译仍需备用，少数直连不是运行白名单。 |
| 旧运行和队列 | [R] 17、22：继续兼容旧指纹和缺快照重建。取消复查可刷新掉未落库的补值；有真实待处理样本时，再决定是否持久修复并验证取消、幂等、并发和费用。不能用提前提交换取回填。 |
| 11a 搜索错误码 | 本地模拟 400/404：Bocha、豆包、Apify、知乎共用 `web_search.tavily_http_error` 兜底，AnySearch 独立；401/403、429、5xx 另分。先按调用身份认厂家；改通用错误码前盘点消费方、告警和历史聚合，不重写旧记录。 |
| 13 观测 | [R] 27：调用与运行的窗口、空串、截断及分母不同。建议后续先约定未知 `issue_code` 是否拒绝（直接 API 当前未加异常过滤），再定跨窗样例；不暗改结果，不用 CLI 替代采纳分母、审计详情或逐笔账务。 |
| 暂停功能与音频指定实例 | 继续可逆暂停；若决定永久瘦身，优先评估音频预览指定实例。工作台写入偏好但公开策略只收 `allow_fallback`；两个外仓 `includes` 未检出 `preview_instance_id` 不足以排除已存画像和其他调用方。先核存量、恢复路径与保留义务，不扩大策略白名单。 |

## 20 场景反查与本地验收（2026-12-15）

先找需要改变的**决定**，不是找所有提到它的文件。下列 `test_…` 是可直接复制的完整函数名，仓库根目录执行 `.venv/bin/python -m pytest -q tests -k '函数名'`。不要把 Web 选择、配置持久化、执行校验和历史读数当成同一决定。

| 常见问题 | 只从这里改或查 | 反例和最小复验 |
|---|---|---|
| 换日常主模型 | 已接入且已验证时，只改 `wp-ai.short-text` 的人工主备；共享关系改 `runtime_candidate_source_profile_id`（[P] 22–25） | `test_text_ai_follows_current_text_chain_without_reviving_legacy_binding`：下次选路跟随新绑定，不复活旧绑定。`test_admin_runtime_profiles_updates_hosted_candidates`：刷新不覆盖手选。独立超时、视觉资格、图片和旧队列不随之改写。 |
| 接兼容厂家 | AI 资源建 `openai_compatible` 连接、选完整上游 ID，验证实际端点后再绑定。[P] 5、9–11、13；不新增开关、厂商类或菜单 | `test_admin_provider_connection_test_syncs_catalog_for_openai_compatible_supplier`、`test_text_chain_shares_connection_reads_and_requires_exact_evidence`。有目录不等于获准派发；专用协议另证。 |
| 改普通文本价 | 只用内部 `PUT /internal/admin/v1/provider-connections/{connection_id}/text-price` 核对实例、协议及版本；不以裸价或连接表单补齐。 | `test_native_text_static_preflight_before_commercial_acceptance`：签名内联、队列改价、无价与零价。 |
| 改超时 | 托管画像运行值用毫秒，`apply_managed_policy` 投影；普通契约秒转毫秒看 `policy_with_execution_limits`；连接网络超时见 [P] 27 | `test_managed_policy_projects_profile_runtime_controls`：12,001 ms 只在契约显示 13 秒。`test_site_qa_candidates_share_the_provider_time_budget`：切换不能重置总预算。 |
| 改重试次数 | 普通画像有效上限由 `model_max_retries` 读取，执行看 `execute_candidate_chain`；固定槽约束只改 `enforce_policy_within_execution_contract` | `test_retryable_error_marks_exhaustion_after_the_configured_last_attempt`、`test_commercial_override_cannot_reopen_connector_slot_retries`。上限不是实际次数；显式零与缺省不同。 |
| 查失败和费用 | 先按站点、时间窗、`run_id` 查，见下方；[R] 21、27 | `test_exact_run_lookup_keeps_site_window_and_auth_boundaries`、`test_failed_run_records_metered_provider_cost_and_purge_keeps_ledger`。失败不等于没消耗。 |
| 同一请求为何多次出现 | 分清下方四层；有回执先只读恢复，不盲目重发 | `test_receipt_lookup_recovers_lost_acceptance_without_execution`、`test_inflight_replay_reuses_durable_run_without_another_provider_call`。 |
| 改校验 | `_build_runtime_request` 取公开字段，专项契约负责本域能力名。[R] 10–12、24；商业覆盖、异步重读和站点授权各保留 | `test_untrusted_controls_are_not_copied_to_the_runtime_request`、`test_each_runtime_family_keeps_validation_and_common_limits`、`test_connector_runtime_worker_fails_closed_on_damaged_execution_input`。 |
| 前后端谁说了算 | [预算默认值](../provider-account-spend-budget-implementation-v1.md)在 `provider_budget.py`；旧响应占位、草稿与输入提示在 `service-settings-model.ts`。前端不授权、不决定扣费 | `test_admin_provider_account_spend_budget_save_and_runtime_projection`；`pnpm --dir frontend exec vitest run tests/vitest/admin-service-settings-model.test.ts`。PC 证据见 14–15。 |
| 下一位 AI 从哪里开始 | [AGENTS](../../AGENTS.md) 或 [文档目录](../README.md) → 本表模块号 → [R] / [P] 的维护入口或[请求地图](../wordpress-ai-request-path-map-v1.md) | 先对照 19，再复现对应场景。若目标行为已成立，到此停止；若需改行为，先列真实受影响调用方、费用与回滚，不复刻旧路径。 |

**区分四层**（[P] 33、[R] 22–25）：

1. 一次 OpenAI 适配器调用内：只发一次模型 HTTP 首包；参数拒绝不改包重发，兼容网关需显式调整。`test_responses_rejection_does_not_rewrite_or_resend_payload`。历史调用记录不能据此反推报文数，本机验证也不是外部恰好一次保证。
2. 同一实例再次尝试：看 `provider_call_records.retry_count` 及剩余预算。`test_retryable_candidate_recovers_on_same_instance_with_complete_evidence`。
3. 换备用：看 `instance_id`、`fallback_used` 和当时主槽是否可用。固定槽在允许备用时，上游 503 与 504 的处理不同；主槽不可用也可能只发一次。`test_connector_model_slots_bound_dispatch_and_usage`。
4. 队列恢复：信号只唤醒，数据库原子领取。`test_claim_next_queued_run_uses_atomic_update_returning`、`test_worker_uses_saved_candidates_before_legacy_resolution`。旧快照重建与幂等重放不是重试次数；已有预算回执也不是再次派发许可（见 06c2）。

**按一笔运行核账**：在已授权的只读环境用 `npcink diagnostics runs --site-id <站点> --run-id <运行> --recent-minutes 1440`（窗口按需调整）。查 `status`、`error_code`、模型、`provider_call_count`、`has_meter_event`；空结果先查站点、权限和窗口。CLI 不能证明逐笔金额。另有读取授权时按[数据模型](../../app/core/models.py)核同站点 `run_records` → `provider_call_records.run_id` 的所有尝试 → `usage_meter_events`、`credit_ledger_entries` 的 `run_id` 与可空 `provider_call_id`。不能丢掉无调用 ID 的运行级事件，不能把成本、币种快照、预占和积分相加。

本地改价对照：复用上表失败用例的一次性 SQLite 数据，结果正文已清；用 `CatalogService.store_provider_snapshot` 只改同型号合成输入价 0.4 → 123.456，读回新价，原 `run_id` 的 1 条调用、7 条计量与 2 条积分记录的关联及金额不变（`cost=0.42`、`cost_cny=3.024`）。不是官方报价、线上对账或全部历史迁移验证。

### 本地收尾与复核边界

- 从 `8f49b4b8` 对照：`app/` 净减 2,140 行，`frontend/src/` 净减 243 行；不含测试和说明。此前已有的协议推断、候选资格、预解析顺序、固定槽重试及费用估算修正可能改变行为，不能把整个分支视为纯等价替换。集成前须按 [P] 4、9–11、14 和 [R] 11、14–15 核实际连接、定价、验证、覆盖项及旧队列，保留回退路径。
- `f48f353e` 覆盖全部应用改动的 `pnpm run check:changed`：Python 1,512 通过、1 跳过，mypy 67 文件、Ruff、前端类型、ESLint、Vitest 28 项、Admin 契约及发布策略通过。PC 和页面缺口见台账各批；不累计重复样本。
- `393c178a` 联合 `pytest -q tests cli/tests -rs --tb=short`：6,296 通过、205 跳过、**1 失败**，另有 8 个子测试通过、1 条 Starlette 弃用告警。跳过为一次性 PostgreSQL 180、隔离 Linux 恢复 20、未配置外部模型 3、隔离 Compose 1、AVIF 反向条件 1。没有启用外部依赖补数。
- 唯一失败是 10 新增的装配模块未登记 PR 测试范围。`04f24949` 复用三路由并集，见 [R] 26。修正后选择器与 CI 效率契约 119 项、实际选中 16 文件 574 项、本节 23 个函数 74 例分别通过；重新联合收集 6,503 项。**不是修正后全量重跑**。本地复核 00–20 连续、模块入口与改动文档相对链接、提交差异及发布策略。撤回按对应提交逆序、同撤调用方与测试；文档纠错不改写历史回执。
- 仅本地开发分支。远端 CI、合并、M4 候选、M4 受理、人工验收及生产均无本轮通过结论。旧 M4 只读样本仅作当时依赖判断。外仓只读，未改业务配置或真实订单。

## 后续核对（2026-12-15）

1. **反馈**：00–20 之后另获准改 Addon。按[本地签名联调](../current-wordpress-ai-entry-to-feedback-flow-v1.md#标准文本反馈复核2026-12-15)复验；此次不改 Cloud 应用代码或兼容地板。已验的是接入和重投，不是两款模型的真实质量。按[阶段范围](phase-1-scope.md#wordpress-content-resizing)不把选文改写另立产品或验收项。
2. **投影回调**：`POST /internal/service/sites` → [SiteProvisionPayload.metadata](../../app/api/routes/service.py) → `provision_site` → [upsert_site](../../app/adapters/repositories/commercial_account_site_repository.py) → `sites.metadata_json`。该通用字典保留类型，重建站点会整份替换（省略 metadata 默认空字典），**不要用此接口做局部修补**。未发现这两个开关的专用写入器；`runtime_callbacks` 是另一条终态通知，不是投影配置。
   - 历史核查入口（[现已退役](../paused-capabilities/analytics-read-paths.md)）：`3a8a5449:app/workers/router_diagnostics_summary.py` 与同目录 `router_performance_snapshot.py`的 `_resolve_callback_config`。分别看 `projection_callbacks.router_diagnostics.enabled`、`projection_callbacks.router_performance_snapshot.enabled` 和旧平铺 `router_diagnostics_callback_enabled`、`router_performance_callback_enabled`。嵌套优先；嵌套 `null` 在诊断视为开，性能回读旧值。缺省开，布尔假与数字 0 都停；字符串 `0/false/False/no/off` 诊断停、性能开，空串相反。大写 `FALSE`、带空格的 ` false ` 两边都开。开不代表实际投递，仍看地址、凭据、筛选条件及发送结果。
   - 隔离 SQLite：同一合成站点经请求模型、领域服务和仓库写入，地址及凭据齐全，不调发送器。嵌套/平铺各取缺失、null、两个布尔、数字 0/1、字符串 `0/1/false/False/FALSE/no/off`、空串及 ` false `，交叉 225 组读回。两开 94、两停 32、仅性能开 80、仅诊断开 19；省略 metadata 再写确实清空。**不是线上站点数**。当时未查共享库；开发库补查见下节。其他环境经授权仅聚合四键缺失/类型、冲突和新旧启用判定变化数，不打印值、地址或凭据。未知值先保留，出现变化先备份并明确逐站回退，禁止直接改投递。
3. **集成复核**：以 `533877d0` 为上游快照，`git merge-tree --write-tree` 未发现文本冲突，未执行合并。`df0159f5` 联合 `pytest -q tests cli/tests -rs --tb=short` 6,297 通过、205 跳过、8 子测试通过、1 弃用告警；原选择器通过，另有 1 个模拟隧道超时测试缺 `events.log`。单跑通过；临时副本模拟首探即超时和延迟启动，改前复现、改后按序启动和停止。`435b7adf` 仅使假探针有限等待启动标记，取消空转，未改脚本、超时或断言。改后本地隧道契约及两个投影 worker 共 78 项通过，Ruff、发布策略通过；未再次跑全量。
4. **保留/退役**：按第 19 项，不删历史读路径，不恢复旧开关，不因模拟成功启用备用或解除暂停。

## 集成复核与删除（2026-12-15）

**早期快照（后续已[重新获取主线](#集成收尾2026-12-15)）。** 当时两仓 GitHub 查询和 fetch 均超时；只按本地 `origin/master` 快照模拟合并，不能称最新。Cloud 从 `8f49b4b8` 分出，上游 `533877d0` 仅新增 119 开发规范与索引，未取代 M4；Addon `6406492` 基于 `5fdbf93`。两仓 `git merge-tree --write-tree --name-only HEAD origin/master` 无文本冲突，不等于行为兼容。

### 开发库存量与集成门槛

LAN 严格验证已知主机，核 M4 开发 Compose 项目、Postgres 服务和回环端口，状态 `8f49b4b8`、`source_dirty=false`，**不是候选版本**。限时 `REPEATABLE READ READ ONLY`，每批独立快照，聚合后回滚。未查生产，未改配置、队列或证据。

| 核对 | 实际证据与处置 |
|---|---|
| 文本主备 | [P] 35–36：精确文本证明从旧规则到新规则 **4 → 1**。`wp-ai.short-text` 已允许备用，主选匹配、备用失配。更正：此前只查旧名，漏掉第一槽的 `deepseek-flash` / `responses`。共享文本入口受影响，不可用“有一条能跑”代替双槽验收。**整支暂不适合共享预览**。 |
| 预解析与重试 | 17 个画像均无非空 `preferred_instance_id`；运行中有固定主槽标记的历史记录 9 条，均未见非零重试上限；未见保存的商业覆盖含 `retry_max`、`max_retries` 或 `task_backend`。没有样本不代表规则等价；保留 [R] 11、14–15 反例。 |
| 旧队列 | `run_records` 当时 `queued/running` 均为 0；2,580 条文本记录全为 inline，8 条无候选或列表为空，3 个历史候选缺缓存价格键。不是 8 条积压。未检查 Redis 信号和其他环境写入版本；公开重试入口只指向暂停的夜间巡检，不拿历史失败当可重放任务。保留 [R] 17、22。 |
| 投影 | 8 站点 × 上节 4 键全部缺失，冲突和两种布尔解释差异均为 0。**不能推出无人订阅**，默认开仍取决于地址、凭据和筛选；不统一旧值。 |

### 真实编辑证据与下一步

- 按 `site_id + run_id` 关联运行与反馈，按 `run_id` 逐条比对调用报错、`selected_model_id` 和备用。M4 在 9 月 22–25 日的 16 次旧名 `deepseek-v4-flash` 尝试中，12 次带错误且由另一型号成功接手；4 次无错误且选中 Flash，仅 2 次属短文本，Provider 耗时 1,167 / 1,694 ms，`cost` 合计 0.000202（记录值，非账单）。16 次关联的 1 条 `agent.feedback` 不属于编辑助手；标题/摘要精确采用 0 条。未匹配 Qwen4-Max 调用。来源、真实文章和人工评价未证实，不能据此推算质量、成功率或现价。
- 12 月 12–15 日另按 `deepseek-flash` 精确末段匹配：6 次均选中，全部是 `text.ai`，无备用，耗时 654–5,851 ms，`cost` 均为 0（当前目录缺价，不能据此认定免费）。`wp-ai.short-text` 和关联编辑反馈均为 0。两组不合并，不代表本次标题/摘要已验收。
- [10 月 19 日历史记录](../history/production/2026/deepseek-title-production-acceptance-2026-10-19.md)有一次 Flash 标题人工保存回读，但用的是旧 `title_generation`；[12 月 9 日](../history/engineering/2026/wordpress-ai-standard-connector-local-2026-12-09.md)真实编辑器用的是本地 Qwen2.5。两者都不能替代本次两个候选的验收。本机站点未指向 Addon `6406492`，没有切换。
- [P] 36：本地测试覆盖双槽改为单槽、目录刷新、共享选模及 503 不转发。临时模拟另核计价和验证缓存。`check:changed`、发布策略、Ruff 通过，Connector 文件 211 项通过、1 条 Starlette 弃用告警。未改业务代码或 M4 配置。
- **模拟保存与首轮真实请求分开**：[离线草稿](../current-wordpress-ai-entry-to-feedback-flow-v1.md#标准文本反馈复核2026-12-15)在模拟厂商响应下跑通两次保存匹配。经授权的 M4 隔离实测则使用 `44222c36`、同一篇图片迁移草稿（289 字符，正文去末尾换行后 UTF-8 SHA-256 前 12 位 `6cc6a6082157`）和真实 `deepseek-flash`。标题成功，摘要没有完成。实测未写回建议，无人工采纳或自然上报；不可将两批拼成完整验收。见 [P] 37。
- **首轮额度已关闭**：`pnpm run provider:call-ledger status --experiment-id flash-editor-20261215` 为 `closed`，标题、摘要派发前分别原子 claim，实发 2/2，剩余 0；无探测、重发、备用或 Qwen。输入共 1,012、输出共 783（含推理，缓存命中 0）。按[官方价格](https://api-docs.deepseek.com/quick_start/pricing/)峰值估算 USD 0.0012432，调用时约 12:17 UTC 属非高峰，按半价估算 USD 0.0006216，均低于 USD 0.05；未核账单。[账本](../real-editor-cohort-operations-v1.md)限制次数，不能因失败、剩余金额或换工作树重开。再次调用、额外探测或共享切换均须另行授权。
- **第二轮已关账，剩余 0**：[P] 38–39，另获最多 5 次、USD 0.05 授权。`pnpm run provider:call-ledger status --experiment-id flash-none-20261215` 为 `closed`（`verified-summary-returned`）。2026-12-15 12:50 UTC，逐项 claim、实际 HTTPS POST 5/5，复合验证 4 次、同稿摘要 1 次，无重发或备用。输入 1,005、输出 74，缓存命中和推理均 0。按[官方价格](https://api-docs.deepseek.com/quick_start/pricing/)每百万未命中输入 / 输出 USD 0.30 / 1.20，峰值估算 USD 0.0003903，按调用时非高峰半价估算 USD 0.00019515；未核厂商账单。不得因金额有余而追加。
- **下一步先人工看稿，无需再付费生成**：见[同稿样本初评与验收](provider-simplification.md#同稿样本初评与验收)。未在 WordPress 写回生成结果，未证明自然反馈链。若要切换共享连接，另行确认[切换与回退顺序](provider-simplification.md#40-单主切换与回退2026-12-15)；不可沿用临时库证明。

### 只删除无消费者的实现

`ff7f234d` 在本分支改过的 Python 文件中筛选仅出现一次、没有装饰器的私有函数，再核 Cloud、Addon、Toolbox 引用、动态调用和实际替代路径。7 文件仅删除 **9 个私有函数和 5 个常量，112 行**。相对 `8f49b4b8`，`app/` 与 `frontend/src/` 合计净减 2,495 行，不含文档和测试。外部直接导入私有实现未穷举；回退只撤此提交。

- 去掉目录孤立排序与字段表、注册器闲置环境判断和后台旧 ID 解析。模型列表仍由 `CatalogService.list_models` 读仓库或推荐顺序；样本回退仍只认开发/测试；选择名单只查 `connection_model_ids`。
- 去掉未调用的 QQ 跳转取值、通用 URL 规范化、图片质量评分和运行耗时计算。保留 QQ 实际回调校验、公共根地址校验、图片风险排序和用量窗口原口径。`_tavily_key_token` 有测试消费者，未删。
- 以 `2fffbd67` 为基线，删去目标节点后的 Python AST 与新文件逐一相同。删前协议、资格、价格、队列和固定槽定向 189 通过；删后目录、注册、设置、图片、用量、Connector 及 QQ 定向 408 通过（120 未选），各 1 条 Starlette 弃用告警，样本有交集不相加。Addon 两个行为脚本分别 33、38 条 `[ok]`。7 文件 `check:changed`、Ruff、mypy 通过；未再跑全量。无公开契约变化。未推送、未合并、无本版 CI、M4 候选或受理；不以本机 Docker 代替。

### 集成收尾（2026-12-15）

**切换前结论（后续已获准执行单主和补价，见下节）：当时保留共享双槽。** 若接受主选故障时直接报错，建议分两步：先做单主和计价，不发付费模型请求；关闭推理另约停用窗口和验证额度。离线跨版本演练中，补价后只退代码会让五处各有 **0** 个可用候选。恢复次序和停止条件只维护在[供应商第 40 节](provider-simplification.md#40-单主切换与回退2026-12-15)。

- **主线**：重新 fetch 两仓 `origin/master`。Cloud `37c2c39e` 相对 `533877d0` 多 80、少 1 个提交，分叉点 `8f49b4b8`；`git merge-tree --write-tree` 模拟合并仅带来上游 #1522 的 `AGENTS.md`、文档索引和 119 开发试点说明。Addon `6406492` 比 `5fdbf93` 多 1 个提交。两仓均无文本冲突，未实际合并。Cloud 分支共涉及 168 个文件，无迁移；含本轮换行，相对分叉点 `app/`、`frontend/src/` 分别净减 2,190、243 行，不以行数代替验收。
- **本机**：按整支 `check:changed -- --plan` 逐项核对，发布策略、Shell 语法、变更 Python 质量门禁（含 67 个应用文件 mypy）、前端类型、ESLint、Admin 契约通过。前端 89 文件 1,221 项通过（含定向 28 项）；Addon 标准文本、编辑质量、反馈脚本分别 38、33、27 条 `[ok]`。扩展到完整 Ruff 规则后，仅折行修复 8 文件 12 处 E501；119 个 Python 文件通过，8 文件逐个与 `37c2c39e` 对比 AST 一致，折行后另跑 187 项通过。
- **后端全量**：从 `37c2c39e` 启动 `.venv/bin/python -m pytest -q tests cli/tests -rs --tb=short`，运行期间仅有上述等价折行和文档修改。6,316 通过、8 个子测试通过、0 失败、1 条 Starlette 弃用告警。205 项跳过：180 需一次性 PostgreSQL，20 需隔离 Linux 恢复环境，3 缺外部模型凭据，1 需 Compose 双角色，1 因本机支持 AVIF。未把跳过项算作通过。前次模拟隧道超时用例此次通过。
- **文档**：`check:doc-reachability` 692/692；分支文档抽查 282 个本地链接（含 34 个锚点），进度表 00–20 连续，场景反查 23 个测试名均匹配收集结果，共 74 个用例。
- **M4 开发库只读复核**（上海时间 21:05）：`accepted` 仅指 `8f49b4b8`，`source_dirty=false`。9 条启用连接，当时 `run_records` 中排队和运行均为 0，不代表 Redis 或切换时状态。主备均已选中、目录可用。主连接选 1 个、目录 2 个，`deepseek-flash` / `responses` 未配运行价、覆盖表或默认推理。按两版规则离线复算，主槽均匹配，备用有覆盖表、仅旧版匹配。若无漂移，原文本证明主槽有效至 2027-01-11 08:17 UTC、备用至 2027-01-10 09:16 UTC。主槽模拟补价仅新版仍匹配，再设 `none` 则不匹配；操作前必须重核。
- **受影响范围**：五处共享选模，但策略独立。`wp-ai.short-text`、`wp-ai.editorial`、`wp-ai.classification`、`text.ai`、`vision.ai` 分别为 45/1、60/1、25/1、30/0、60/0（超时秒数/重试上限），当时均允许备用。上限不是实际派发次数，固定槽见 [R] 15。另有 `vision.default` 把主实例列在 20 个候选的首位，历史运行 0；该实例独立视觉证明在当前、模拟补价、加 `none` 三种状态均不匹配，不能推断整个画像不可用，也不要与 `vision.ai` 混同。
- **开发门禁**：整支改动涉及 Compose，获准后按 L2 `pnpm run m4:preview:deploy`，不能只同步源码。本轮无新界面改动，未重跑 PC 浏览器。未推送、未切共享环境、未新增付费请求；本地测试不代表 CI、候选受理、生产或人工验收。

### M4 单主切换回执（2026-12-15）

[配置与回退唯一入口：供应商第 41 节](provider-simplification.md#41-m4-单主与静态估价2026-12-15)。获准后在 M4 开发环境完成单主和计价。**当前是候选，尚未合并或受理。** 下一次覆盖 M4 前核实当前版本、主选资格和覆盖表，不要把切换前的双槽快照当成现状。

- Git fetch 超时，改用 GitHub API 复核 `master=533877d0` 与本地远端跟踪一致。切换前 `8f49b4b8` 已受理、无脏源码、无操作锁、在排及运行均 0；备份及恢复校验后先改绑定，再通过 LAN 直传部署一次（58 秒）。未执行数据库迁移，Alembic 仍为 `20261214_0094`。
- 最后 `m4:preview:status`：`candidate`，`source_dirty=false`，API 和前端均为 `e460e4bc`，五个有健康检查的服务健康、三个 worker 运行，`/` 和 `/health/live` 均 200。单主刷新及失败、Flash 验证失效范围、默认推理、缓存计价四组定向测试，本机和 M4 各 19 项通过、各 1 条 Starlette 弃用告警（M4 命令 4 秒）。不是两批独立覆盖。
- 无新增付费调用、无 WordPress 写回或 PC 人工验收。下一步先审已有稿件，不自动重跑。后续仅文档回执未再次部署，不推送、不合并、不提升为已受理版本，不涉及生产。

### CNY-01 取证回执（2026-12-15）

[供应商第 43 节](provider-simplification.md#43-cny-01写入读回与回退核对2026-12-15仅本机)维护人民币迁移的单位及消费者矩阵、隔离反例、待批边界。**本地证据，不是切换**：不能只换目录价、汇率或界面符号。优先证明原生 CNY 单写与旧账只读、预算周期和在途处理，再议激活窗口；兼容与回退未验前不动 M4 候选或生产，不同时调整推理。

### CNY-02a 共享候选报价修正（2026-12-15）

[供应商第 44 节 CNY-02a](provider-simplification.md#cny-02a按用途与能力保留报价2026-12-15仅本机)维护反例与回归。基线把目录类别 `vision` 误作「不支持文本」，让 Flash 在五用途同时丢报价和拦截。现复用已有文本能力及共享用途判定：五用途保留标记并在入账前阻断；独立视觉、图片、向量不继承文本报价，证明条件不变。本批只做本地验证，不开启写入，不覆盖 M4 候选或进入 CNY-03。

### CNY-03 调用成本单写（2026-12-16，仅本机）

[供应商第 45 节](provider-simplification.md#45-cny-03调用成本与商业计量单写2026-12-16仅隔离回执)记录隔离写链：可信报价 `¥0.001820` 仅生成一笔 `cost_cny`，不查 FX，不进旧 `cost`；同一调用重放不补、不重估，失败但有用量的独立尝试仍计量。旧固化人民币与原生事件各汇总一次，旧 USD、积分及权益保持原义。未增加迁移或开放实际入口；CNY-04 日／月预算、跨周期处置及激活互斥待复核，M4 候选未改动。

### CNY-04 预算迁移前置核对（2026-12-16，仅本机）

[供应商第 46 节](provider-simplification.md#46-cny-04预算单位与切换阻碍2026-12-16仅隔离取证待迁移授权)记录阻碍与最小迁移提案：两张既有预算表只含明确 USD 金额，不能装 CNY；原生写入需要持久区分单位，切换需排净旧写入者及旧在途。隔离复现月超限仍可能留下空计数器，重放锁序可反转；验证了旧预占跨 UTC 周期和人民币单写的隔离，未确认 PostgreSQL 并发。仅提交证据和回归，未改 schema／预算或解除任何实际入口拦截，不进入 CNY-05。

### CNY-04a 预算原子性与重放（2026-12-16，仅本机）

[供应商 §46／CNY-04a](provider-simplification.md#cny-04a预算原子性锁序与重放2026-12-16仅本机)收敛了前一批的共用执行缺陷：拒绝不再留下预算改动，外层失败回执照常提交；同派发有序重放，日／月结算锁序统一、每期告警独立。在隔离 SQLite 和私有 socket PostgreSQL 18.4 验证；未改金额单位、schema、迁移号或入口，未触共享环境，等待 CNY-04b 授权。

### CNY-04b 预算单位落库（2026-12-16，仅本机）

[供应商 §46／CNY-04b](provider-simplification.md#cny-04b预算账显式单位2026-12-16仅本机源码与隔离迁移)记录本地迁移 `0095`：复用预算两表，历史金额原样并显式标 USD；新结构仅允许明确 USD/CNY，旧执行与读方只认 USD。SQLite 与私有 PostgreSQL 验证升降升及有 CNY 时拒绝降级，未应用共享库，也未开启原生人民币预占或派发。等待 04c。

### CNY-04c1 原生预占（2026-12-16，仅本机隔离）

[供应商 §46／CNY-04c1](provider-simplification.md#cny-04c1原生预占与金额精度2026-12-16仅本机隔离) 复用原两表、同一预算算法与事务：可信冻结报价、显式 CNY 限额、精确金额格点、同键跨期重放，拒绝无价／失控多份或覆盖上界的参数。真实保存、接纳、派发及队列门禁未打开；结算和商业单写归 04c2。

### CNY-04c2 原生预算结算与单写（2026-12-16，仅本机隔离）

[供应商 §46／CNY-04c2](provider-simplification.md#cny-04c2原生双期结算与商业单写2026-12-16仅本机隔离) 将可信原生报价、两期预占结算、调用／用量／积分置于同一事务；`¥0.001820` 仅生成一笔 `cost_cny`，不读 FX，不改旧 USD。失配无部分写入，未知保留占用，确知未派发才释放，重交不重记。连接保存、接纳、真实派发和队列仍关闭；未改读方或部署，等待复核，不进入 CNY-05。

### CNY-05a1 商业账本及用量读回（2026-12-16，仅本机）

[供应商 §47／CNY-05a1](provider-simplification.md#cny-05a1商业账本与-statsusage2026-12-16)统一读取既存人民币事件：按调用、run 和站点所有权去重，已知零、未知、缺历史快照及无样本可分辨，微小金额不归零。旧 USD 字段暂保留原义，原账本写方和入口不动。Provider 健康与 Economics 读方归 05a2。

### CNY-05a2 Provider 近期／健康与 Economics（2026-12-16，仅本机）

[供应商 §47／CNY-05a2](provider-simplification.md#cny-05a2provider-近期健康与-economics2026-12-16)统一给出已存人民币金额及完整性，不套用美元告警阈值；坏金额在选证据前排除，不冒充已知零，也不阻塞整窗。保留旧阈值、旧字段与历史账的原义，目录/预算、UI/CLI/外仓和真实接线另批，未部署。

### CNY-05b1 预算只读和旧表单保护（2026-12-16，仅本机）

[供应商 §47／CNY-05b1](provider-simplification.md#cny-05b1provider-预算只读与旧表单保护2026-12-16)按有效单位和 UTC 周期读取明示 CNY 限额与占用，坏账证不会伪装成美元或零；原 USD 保存不得覆盖已有人民币政策或账证。没有新增 CNY 保存或派发入口；目录报价归 05b2。

### CNY-05b2 报价只读和覆盖（2026-12-16，仅本机）

[供应商 §47／CNY-05b2](provider-simplification.md#cny-05b2人民币文本报价只读投影2026-12-16)统一目录及别名、Admin 托管实例和用量元数据的 CNY 报价，区分收费、明确零、缺失、损坏、部分覆盖和无样本；消失的绑定实例不算已覆盖，旧 USD 不混入。普通刷新可能抹掉已存标记；独立模型试跑还可用旧 USD，参考 USD 也不是报价。两项先保留为 06 的切换阻塞。本地后端读方交回复核，不进入 05c、不部署、不开放写入。

### CNY-05c1 运行消费者（2026-12-16，仅本机）

[供应商 §47／CNY-05c1](provider-simplification.md#cny-05c1运行结果诊断和消费者盘点2026-12-16)统一运行结果、Provider 证据及四组诊断的已存人民币费用，去掉诊断通用计量里的重复 CNY 汇总；CLI 默认 JSON 不需改。记录图片、试跑、外仓、暂停项与页面消费者处置；复核后由仓库交付逐笔费用证据，生命周期不直接依赖商业模块。未改权限或费用写方。

### CNY-05c2 套餐评估只读（2026-12-16，仅本机）

[供应商 §47／CNY-05c2](provider-simplification.md#cny-05c2套餐只读费用提示2026-12-16)改为按 30 日窗口内既存人民币判断最高家族，截断前取证；已知超额保留提示，未知或不完整不肯定余量。不改套餐、历史、影子费率、权益、真实扣费或前端。05c1/2 后端交回复核；05c3 页面消费与 06 切换仍待安排。

### CNY-05c3a 服务设置预算（2026-12-16，仅本机）

[供应商 §47／CNY-05c3a](provider-simplification.md#cny-05c3a服务设置的预算只读消费2026-12-16)：Admin 按原单位读取日/月估算占用、限额及余额，零、微额与未知可辨，页头和面板不再对预算报相反状态。原生及受保护数据不生成美元表单；刷新、停用确认和保护 409 后不会重新授权旧草稿。仅纯 USD 保留旧表单至 06。后端连接身份与本地原生预占一致性为独立补漏；AI 资源、Economics、订阅／站点、Portal 及套餐提示由 05c3b/c 处理。未开启任何真实写入或派发。

### CNY-05c3a 后端补漏（2026-12-16，仅本机）

[供应商 §47／CNY-05c3a 补漏](provider-simplification.md#cny-05c3a-补漏预算来源按执行身份解析2026-12-16)：读取与隔离预占共用 CNY 配置解析。有效执行连接按运行 provider 归属，显式设置优先，错误、混币和歧义不回退，保留单一合法兜底和原生保护。不改真实派发、现行 USD 派发、权限与旧账；真实切换留 06。

同批计量夹具补漏：移除两处用于成功准备的混币设置，用纯 USD 旧预占与纯 CNY 设置依次构造；保留旧 USD 账对注入、17 种损坏组合和跨期原精确断言。仅修测试与文档，不改运行或入账规则。主会话以 `f649ac85` 独立归档重跑 340 项全过、6 条警告、零跳过；12 组配置归属及显式限额零冗余查询复验通过。

### CNY-05c3b AI 资源与 Economics 费用只读（2026-12-16，仅本机）

[供应商 §47／CNY-05c3b](provider-simplification.md#cny-05c3b-ai-资源与-economics-费用只读2026-12-16) 将 AI 资源健康表和 Economics 用量表统一投影既存 `provider_cost_cny`，不读当前报价、不读 FX、不重算历史。已知零、无样本、未知、部分已知小计、微额和旧账缺快照分别可见；坏形状或低于 `¥0.000000001` 的非零金额不冒充免费。两条展示链不再读取旧 USD，Economics 删除 `zeroCostWithCalls`，Economics 的本地账单／分摊仍是独立的浏览器本地 CNY 账，不与调用估算相加。

两个 Economics 源必须回显所请求 UTC 月份；前端对缺失或错月响应仅将该来源置为已有 error 态，不遮蔽另一来源，也不清除本机账单。05c3b 未改 ModelTestDialog `amount_usd`、目录参考价、试跑参考 USD、CLI、外仓、真实写入或派发。05c3c 继续处理订阅／站点／Portal 等未覆盖读方；06 收口旧 USD 影子、试跑旁路和保护代码的退出条件。

### CNY-05c3c-1 Admin 站点账期读去重（2026-12-16，仅本机）

[供应商 §47／CNY-05c3c-1](provider-simplification.md#cny-05c3c-1-admin-站点账期读去重2026-12-16)统一站点详情的站点、订阅、时间和账期读证：用量、政策和对账复用一次整窗计量读取及聚合，快照列表只读一次，仍分别保留列表顺序、当前账期快照和最近 20 条明细。已订阅夹具的商业查询由 23 降至 11；合成入账不再让一次响应的三个金额分裂。不是全库快照，不改权限、写入、历史口径、前端或其他读方。总控独立终验 8 组等价、隔离真实 GET、2 项 PostgreSQL 竞态及扩围 129 项通过。

### CNY-05c3c-2a Admin 订阅已存费用（2026-12-16，仅本机）

[供应商 §47／CNY-05c3c-2a](provider-simplification.md#cny-05c3c-2a-admin-订阅已存费用2026-12-16)：移除订阅抽屉重复且不可信的多快照费用，保留快照状态、严格双投影核对及原详情链接。详情既有「预算与用量」表的「已用」单元格改读同账期 `usage_totals.cost_cny` 与覆盖；已知零、未知、无样本、部分、微额和旧缺快照分别显示。旧回复没有覆盖计数时不猜分母，只保留有证据的旧缺口与正额小计。站点和账户页面留 05c3c-2b；套餐与 Portal 后续另核。未改权限、额度、写入、历史、快照兼容及派发边界。

### CNY-05c3c-2b Admin 站点与账户已存费用（2026-12-16，仅本机）

[供应商 §47／CNY-05c3c-2b](provider-simplification.md#cny-05c3c-2b-admin-站点与账户已存费用2026-12-16)：站点常显同站点、同服务端有效账期的 `usage_meter.totals` 人民币，去掉重复费用和 USD／FX；高级证据只保留一处同窗运行次数、Token、历史快照归属和当前账期对账。订阅起止可空，以服务端已解析窗口为准，非空端点仍须一致。账户只在原站点诊断消费该站 `commercial_policy.usage_totals`，在原额度详情消费账户 `/quota-summary.totals`，不串口径。额度、保护和实际操作不变；未开真实写入。套餐、Portal 和 06 另行验收。

### CNY-05c3c-3 Admin 套餐成本诊断（2026-12-16，仅本机）

[供应商 §47／CNY-05c3c-3](provider-simplification.md#cny-05c3c-3-admin-套餐成本诊断2026-12-16)：既有套餐诊断保留同批全部提示、原顺序和严重性。仅由既有详情的 `cost_currency: CNY` 证明当前人民币比较；旧同码无单位或错币不推断，证据不全不说有余量，无样本不说已验证。清楚区分平台近 30 天供应商已知成本与内部阈值、套餐售价和客户支出；不另算、不增请求、不动写入或策略。Portal 与 06 仍未进入。

### CNY-05c3c-4 Portal 用量摘要边界（2026-12-16，仅本机）

[供应商 §47／CNY-05c3c-4](provider-simplification.md#cny-05c3c-4-portal-用量摘要的公开边界2026-12-16)：仅两个现有 Portal 摘要窗口共用输出投影，恢复旧公开形状，不透出供应商人民币金额与完整性；保留授权、选站、汇总、旧 USD `cost_total`、原历史账单与 FX 证据。共享读方、原签名 stats/runtime 和 rollup 的 CNY 证据继续保留。未发版、未改兼容地板与真实入口；06 仍须确认实际消费者、过渡窗口和历史边界后另行处理。

### CNY-06a1 通用连接写权（2026-12-16，仅本机）

[供应商 §48／CNY-06a1](provider-simplification.md#cny-06a1通用连接不拥有预算和原生报价2026-12-16仅本机)：关闭通用连接新增、改写、删除或移交已有预算及 CNY 报价证据的路径；旧回显不写证据，省略保留。暂冻结有标记连接的整张覆盖表，阻断短名／目录长名／空白别名及截断影响，保留无标记编辑、原权限、停用与预检。两个专用向量固定槽的整写旁路已隔离复现，列独立紧随批，本批未动。后续按 §48 退出兼容；本地可回退但会重开通用旁路，未变更实际配置、历史、共享运行时或真实写入口。

### CNY-06a1v 向量固定槽写权（2026-12-16，仅本机）

[供应商 §48／CNY-06a1v](provider-simplification.md#cny-06a1v两个向量固定槽不得整写覆盖存量成本标记2026-12-16仅本机)：两个既有向量 PUT 共用通用连接的成本标记存在判断。在解密／探测前拒绝已标记固定槽，保存事务内锁行重检并保留探测期间写入的证据；不改变无标记保存、权限和索引生命周期。下一小批仅核对向量验证尝试身份，未进入目录、模型试跑或真实写入口。

### CNY-06a1p 向量验证尝试身份（2026-12-16，仅本机）

[供应商 §48／CNY-06a1p](provider-simplification.md#cny-06a1p每次-embedding-验证使用自己的预算尝试-id2026-12-16仅本机)：原固定 ID 让不同授权请求共用一笔旧预算。embedding 探测现在与既有预算共用同一个独立尝试 ID；原授权同键拒绝及预算算法不变。隔离实证包括独立双次、日／月超限、跨 UTC 日与同键重放。留在 06a1 收口，不开始目录刷新、模型试跑、真实派发或活跃 USD／FX 退出。

### CNY-06a2 普通目录发布收口（2026-12-16，仅本机）

[供应商 §48／CNY-06a2](provider-simplification.md#cny-06a2普通目录发布不接收或覆盖原生报价2026-12-16仅本机)：Admin 连接验证发布与普通刷新共用一次事务检查。存量原生标记、坏值和无实例证据不会被空／部分目录或跨厂商主键覆盖；不采信上游新增标记，身份或证据冲突整批拒绝。保留普通未标记发布与下架，不改报价接纳、模型试跑、派发或 FX；待受控运营发布证明原身份与替换／撤销条件，再退出临时冻结。§48 同时记录两个未修的向量同步／WebSearch 尝试复用反例。

### CNY-06a3 Admin 单模型试跑去掉旧 USD 估价（2026-12-16，仅本机）

[供应商 §48／CNY-06a3](provider-simplification.md#cny-06a3admin-单模型试跑删除独立-usd-估价2026-12-16仅本机) 已删除单模型试跑的 `model_test_cost`、reference/catalog/provider-reported USD 估价和 `cost.amount_usd`／`basis` 回包；前端不再显示费用、费率依据或旧 USD，保留真实收费提醒、型号、结果、Token、推理／截断、延迟、试跑 ID、失败和权限。未切换期若当前实际 provider 身份存在原生、混币、损坏或不完整 CNY 报价／预算证据，统一 409，不构造 adapter、不出站、不创建 claim；无关 provider 的证据不误拦纯 USD 旧试跑。当前仅本机 28 项试跑回归和相关后端 166 项通过，主会话另有 1056／1440 中英文 8 项隔离 PC 复验；不代表 M4、生产或真实请求。真实 CNY 接纳、派发身份／单次出站／usage、统一预算接入和活跃 USD／FX 退出留后续批次，未开放任何真实写入或派发。

### CNY-06b1 WebSearch 连接试跑预算身份（2026-12-16，仅本机）

[供应商 §48／CNY-06b1](provider-simplification.md#cny-06b1websearch-连接试跑使用独立预算尝试-id2026-12-16仅本机隔离) 已将 Admin WebSearch 连接试跑从秒级 `run_id` 改为每次 `uuid4` 独立尝试；预算和实际请求复用同一 ID，保留授权与同键重放。固定同秒隔离测试覆盖两次独立成功、第三次预算拒绝；`0.015` 日／月上限与每次 `0.01` 的 WebSearch 预算回归确认第二次不出站。WordPress 取证和 SiteKnowledge 多段向量预算尚未接线，未改真实派发、生产或共享额度。

### CNY-06b2 WordPress site_answer 取证预算接线（2026-12-16，仅本机）

[供应商 §48／CNY-06b2](provider-simplification.md#cny-06b2wordpress-site_answer-取证复用父运行预算上下文2026-12-16仅本机隔离)：修复 WordPress `site_answer` 内联和队列 factual-evidence embedding 构造漏传 `budget_guard`／`budget_run` 的旁路。现在由 RuntimeService 的既有准备路径把同一预算守卫和真实父 `RunRecord` 传入 WordPressOperationRuntime，再传给 SiteKnowledgeService；不复制预算算法，不替代普通 search，保留失败安全降级、错误码、脱敏和文本 provider 不出站。仓内内联／队列回归通过；隔离模拟矩阵另证日／月不足与 strict 缺配置时 0 向量／0 文本出站且无 claim，预算关闭命中时 1 向量／1 文本出站但无 claim，向量请求失败时 1 向量／0 文本出站并保留日／月两条保守 claim。未调用真实供应商，外层事务提交／崩溃恢复未验证；CNY-06b3 已处理同一父 run 多段／多文档／多媒体的尝试身份；文本派发与请求上限仍未进入本批。

### CNY-06b3 SiteKnowledge 多段预算尝试身份（2026-12-16，仅本机）

[供应商 §48／CNY-06b3](provider-simplification.md#cny-06b3siteknowledge-多段-embedding-使用独立有界预算尝试身份2026-12-16仅本机隔离)：修复同一 SiteKnowledge 父 run 的多段、多个文档和媒体 embedding 共用固定预算 replay key 的旁路。现在沿用既有 ProviderBudgetService 与父 run，无后缀且 base≤249 字符时保留旧 key，其余对完整组合生成稳定短键，给 `:month` 留余量；后续以 ordinal 区分同父 run 的实际向量请求；不把 ordinal 伪装成 `retry_count`，不按内容 hash，不创建第二套预算器。既有回执显式标记为 replay，重放在 Provider 出站前停止；预算不足仍无出站，Provider 失败仍保守保留 claim。长 run_id 的 key 长度、日／月边界、同 run 重复和无真实供应商回归已验证。refresh／rebuild、确定性后端、进度、额度和外层事务契约未改；崩溃安全未验证。

### CNY-06b4 SiteKnowledge 运行接线去重（2026-12-16，仅本机）

[供应商 §48／CNY-06b4](provider-simplification.md#cny-06b4siteknowledge-运行接线只改一处2026-12-16仅本机)：普通知识运行、媒体投影、图片上下文和 WordPress 取证复用 `RuntimeService._site_knowledge_for_run`。仅同步保留进度回执，同步和媒体保留两类账户额度；WordPress 惰性构造且复用原 repository，普通文本不初始化检索。取证失败与脱敏、预算身份／结算、外层事务、生产配置及暂停能力边界不变。

### CNY-06c1 OpenAI 去掉适配器内重发（2026-12-16，仅本机）

[供应商 §48／CNY-06c1](provider-simplification.md#cny-06c1openai-适配器不暗中重发2026-12-16仅本机)：一次适配器执行只发首包，收到参数拒绝不改写或重发，旧网关需显式调整。签名 Chat Completions 改前三例多发、改后只发一次；本机签名 WordPress 内联／队列 Responses 10 组中，首包失败直接结束，成功路径原样记录用量，日月 claim 仍各一条。运行层的同槽重试、换备用、队列恢复及 Toolbox 明确单次策略未改；同厂同模型换实例的旧预算身份在 06c2 处理；HTTP 失败的 usage 和实际出站上限仍待处理，未接入真实 CNY。

### CNY-06c2 一笔预算预占只授权一次派发（2026-12-16，仅本机）

[供应商 §48／CNY-06c2](provider-simplification.md#cny-06c2已存预算回执不是再次派发许可2026-12-16仅本机)：同一供应商／模型的首实例保留旧预占标识，其他实例复用有界尝试键，不伪造重试次数。预占重放仍可返回原日月 ID；所有实际派发改用 `claim_for_dispatch`，旧回执不再出站、转备用、记调用或改旧账。签名内联／队列 8 组、私有 PostgreSQL 同键三并发、轮转／超时及独立重试对照通过；显式备用、向量、WebSearch 和图像提示词各保留原入口。无预算且无历史 claim 不做去重，未提交／已回滚不提供外部恰好一次保证。未接真实 CNY；可独立回退源码，但会恢复已知的重复派发风险。

### CNY-06c3a 新文本候选不随连接漂移（2026-12-16，仅本机）

[供应商 §48／CNY-06c3a](provider-simplification.md#cny-06c3a冻结候选绑定实际文本连接2026-12-16仅本机)：能力资格与实际适配器共用连接身份，冻结摘要再绑定模型、实例和协议。内联和 worker 都在取证及预算前对照当前有效配置与已构造适配器；换连接、配置漂移、重复启用源或损坏／改顺序的快照不发、不换备用。名称、价格、无关模型和正常凭据轮转不改身份。旧无标记队列没有这项证明；检查时点不等于出站期间锁定配置。无架构迁移、账户或计价变更；隔离 CNY 预占绑定、出站上限和失败 usage 未完成。

### CNY-06c3b 隔离原生预算绑定同一份路由证据（2026-12-16）

[供应商 §48／CNY-06c3b](provider-simplification.md#cny-06c3b隔离-cny-双期回执绑定冻结协议和连接身份2026-12-16)：仅以唯一冻结文本候选、相符的请求协议和实例摘要预占。协议或连接证明漂移不会给同一次尝试另一对日／月回执，也不能拿原回执释放、结算或重放旧结果；原周期、明确零、未知和旧 USD 不变。不读现行配置重选，不增加表或真实入口。

### CNY-06d1 隔离 CNY 文本上下文、预占和出站共用一个输出上限（2026-12-16）

[供应商 §48／CNY-06d1](provider-simplification.md#cny-06d1隔离-cny-文本共用一个输出上限2026-12-16)：合并顶层、参数与策略里的等值别名，冲突、非法值或超上下文不留预占，只有全部缺省用 `1024`。首次回执带供原适配器使用的规范请求，重放只读原双期回执。三协议的模拟 HTTP 对照 138 组由 61 不符转为全符，私有 PostgreSQL 三并发 18 组全绿，117 组旧 USD 对照不变。未接真实派发；结构化 schema 输入与失败 usage 后置。

### CNY-06d2 文本输入估算计入有效 schema（2026-12-16）

[供应商 §48／CNY-06d2](provider-simplification.md#cny-06d2文本输入估算计入一次有效输出-schema2026-12-16)：现有输入估算按 `params` 优先计一次文本 schema，不计元数据副本或普通 JSON 标志。共享文本上下文可拒绝过去漏算的超长请求；隔离 CNY 有无窗口均计入最高输入价，超上下文时只有隔离 CNY 不留双期预占；旧 USD 仍先预占并保留诊断、保守占用。48 组离线对照改后全绿，旧 USD 金额、非文本和请求包未改。未开真实 CNY 入口；失败 usage 后置。

### CNY-06e1 文本成功和失败共用用量证据（2026-12-16）

[供应商 §48／CNY-06e1](provider-simplification.md#cny-06e1同一次文本响应共用可信用量证据2026-12-16)：三种文本协议从同一份响应保留可验证的输入、输出与缓存计数；缺失／矛盾一律未知，完整零输出保留，推理不额外累加。错误 JSON 只解码一次，不把无已识别消息的整包当作异常消息。364 组模拟对照全过，签名 WordPress 8 组的旧 USD 记录和预算不变；这份证据尚未接入隔离结算或真实 CNY 派发。

### CNY-06e2 隔离 CNY 结算只读可信用量（2026-12-16）

[供应商 §48／CNY-06e2](provider-simplification.md#cny-06e2隔离原生结算仅用当次适配器的可信用量2026-12-16)：候选、原双期回执和适配器结果是唯一输入，不再另传旧命令、用量或计量字典。第一次结算需要原回执和匹配的请求；重放回执不创建结果，只查已结记录。预占不接受无法落库的重试序号。成功或已发失败同价；未知没有 token、金额或对应积分，已有占用保留，明确零价仍与未知区分。私有 PostgreSQL 模拟实际适配器并验证回账、跨期和重放，未接通真实 CNY，也未改旧 USD、FX 或积分规则。

### CNY-06f1 直接 WebSearch 与自动搜索共用预算（2026-12-16）

[供应商 §48／CNY-06f1](provider-simplification.md#cny-06f1签名-websearch-共用预算接线tavily-失败不冒充空结果2026-12-16)：签名直接搜索使用和自动搜索相同的预算接线，由原搜索服务一次预占／结算，运行层只记调用。限额阻止候选时不出站、不造费用或供应商积分；Tavily 只消费状态成功的响应，不把旧失败响应误作空结果。仍是按候选的逻辑搜索预算，密钥轮换不等于按 HTTP 计量。Jina Reader 预览／增强／Admin 试跑和图片检索仍需独立核对；未开真实 CNY。


### CNY-06f2 Jina Reader 按页共用预算

[供应商 §48／CNY-06f2](provider-simplification.md#cny-06f2jina-reader-预览增强和-admin-探测共用按页预算入口2026-12-16)：三个既有 GET 入口共享一个按页来源入口；每页先用既有预算器取得日／月回执，再发送一次，成功与失败均按原旧 USD 保守规则结算。预览／Admin 的预算拒绝明确失败，搜索增强预算不足只降级不旁路。0 单价不代表免费，仍走现有无价保守下界；不开放 CNY。图片来源另批。


### CNY-06f2b WebSearch 查询费与旧预算最低预占

[供应商 §48／CNY-06f2b](provider-simplification.md#cny-06f2bwebsearch-固定查询费与零价保守结算2026-12-16)：既有来源适配器公开一个归一化查询费，预算预占不得低于已知查询费；缺价或 0 仍使用旧无价保守值。仅修旧 WebSearch 预算保护，不扩配置、不接 CNY；图片来源另批。

### CNY-06f3 图片检索按来源预占和结算

[供应商 §48／CNY-06f3](provider-simplification.md#cny-06f3图片检索按实际提交的来源分别预算2026-12-16)：父 run 请求线程只向已获预算许可的来源派发，同一个已有回执的 run 不会换源再发；一次处理覆盖已完成但未采用的结果，慢源／失败／未知保留旧保守占用，不让 worker 访问 Session。显式 `complete` 收集已获准多源，未给模式沿用配置，`fast_first` 不等慢源。缺 key 无预占，发过的失败不会归到被拦来源。原用户计量不拆成多笔。基础矩阵 60 组由 50 红转绿，补充后私有 PostgreSQL／签名共 102 项通过；未开真实 CNY，不是供应商账单证据。

### CNY-06g1 隔离人民币计量只认活结算

[供应商 §48／CNY-06g1](provider-simplification.md#cny-06g1隔离原生文本只由活结算单写2026-12-16)：普通调用命令不再接收人民币，人为金额加 ID 不再是商业计量入口。原双期事务的活结算只在同父 run 和可信 token 数下消费一次，未消费则回滚；已结只读，复制或手拼不可用。私有 PostgreSQL 两条旧旁路 10 红转绿，新增对象错用也被拒绝；未改变旧账、积分规则或真实入口。06f3 总控另复验 732 项加最终图片 28 项通过。

### CNY-06g2 隔离人民币文本不执行旧美元估价

[供应商 §48／CNY-06g2](provider-simplification.md#cny-06g2隔离原生文本不做旧-usd-估价2026-12-16)：旧价混入时无预占；隔离规范请求复用原适配器，只保留可信用量，不跑旧模型兜底或空估价。零占位不是免费，旧 USD 路径和历史不变，实际接纳与派发仍关闭。

### CNY-06h1 隔离候选链接入原生预算

[供应商 §48／CNY-06h1](provider-simplification.md#cny-06h1候选链接入隔离原生预算2026-12-16)：候选链复用冻结快照、原生双期回执和单次结算；有 CNY 证据的链不再走 USD 或降级。RuntimeService 外部接纳／worker 拦截仍保留，旧链路不变。

### CNY-06h2 新候选不再携带旧 USD 报价

[供应商 §48／CNY-06h2](provider-simplification.md#cny-06h2原生候选只携带人民币报价2026-12-16)：候选值边界一次清空与 CNY 标记冲突的旧单价，快照还原复用同一对象不再散落判断；非标准对象仍由原生预占拒绝，旧历史和非文本路径不变。

### CNY-06h3 原生静态校验先于商业接纳

[供应商 §48／CNY-06h3](provider-simplification.md#cny-06h3商业接纳前只读核对原生文本2026-12-16)：复用冻结候选和预算配置读取器，静态缺项和混用不先写 run／积分。隔离私有 PostgreSQL 签名 inline／queue 76 项通过，正向模拟只替换最后停止，实际两处拦截仍关着。切换前另核已接纳但未出站、在途、运行中额度耗尽及配置漂移的处置；不把静态检查当额度许可，不自动改积分。

### CNY-06j／06k 账单验证与汇总接线

[供应商 §48](provider-simplification.md#48-cny-06去掉旧写方再接入现有人民币账链)：06j 定位旧快照和对账的六位取整及当前账期重建重贴 FX；06k 将四处总计组合收至同一函数，40 份隔离前后读写对照未改变输出或 SQL。旧快照、对账和历史证据仍按原义，原生写方未开放。

### CNY-06l 旧派发只检查实际采用的预算来源

[供应商 §48](provider-simplification.md#48-cny-06去掉旧写方再接入现有人民币账链)：已启用的旧预算在当前供应商或实际后备读到 CNY 标记，派发前拒绝；无关或被有效 USD 覆盖的来源不参与判断。签名内联／队列 28 项通过。原有接纳积分可能先于派发拒绝，未改真实入口或计费政策。

### CNY-06m 图片提示直调保留报价边界

[供应商 §48](provider-simplification.md#48-cny-06去掉旧写方再接入现有人民币账链)：共用选模边界禁止图片必需翻译和来源提示规划把带人民币标记的候选交给旧 USD 派发；翻译停止生成，规划仍用规则回退。两处请求共用一处构造，未开放原生写入。

### CNY-06n 图像上下文证据不使用文本报价

[供应商 §48](provider-simplification.md#48-cny-06去掉旧写方再接入现有人民币账链)：在专用接纳与 worker 路径拦截原生文本标记（包括无法还原的快照），无包、无新预占或金额；旧已冻结运行、原指纹、幂等和取消机制保持。

### CNY-06o 探测共用派发与独立结算

[供应商 §48](provider-simplification.md#48-cny-06去掉旧写方再接入现有人民币账链)：能力、向量固定槽和图片交付共用一次预占／发送／结算；发送前预占可见且不持有数据库会话，图片验收失败或连接变更不会撤销已结算的费用。隔离 SQLite／PostgreSQL 43 项通过，未改真实入口及计价政策。

### CNY-06p 探测预算身份从当次请求派生

[供应商 §48](provider-simplification.md#48-cny-06去掉旧写方再接入现有人民币账链)：删除多处 `budget_run` 副本，执行入口只从实际请求构造未持久化的预算身份。原尝试 ID、预算限制、凭据缓存和鉴权不变；SQLite／私有 PostgreSQL 签名 Admin 24 组前后等价。

### CNY-06q Token 估算缺价检查复用金额明细

[供应商 §48](provider-simplification.md#48-cny-06去掉旧写方再接入现有人民币账链)：单价与用量只配对一次，缺价判定和金额共用；保留缓存读写、显式零、模式优先级及旧浮点／CNY 精确金额。20,736 组矩阵和 152 组边界改前后逐字相同，未改价格或真实入口。

### CNY-06r 收口当期计量查询，不改账期

[供应商 §48](provider-simplification.md#48-cny-06去掉旧写方再接入现有人民币账链)：订阅／账户共用当期事件筛选；站点轻读因必填过滤语义不同，保留独立查询。读数、SQL 和 ORM 语义未变。隔离复现恰在续期交界的一条事件可进入两期旧快照，不是重复扣款。当时建议等下一订阅期接管，现已由[开发期计划](#当前计划p0p7)取代；交界取证继续用于校验，不授权重写数据。

## M4 路由收敛与代码化（2026-12-18）

在 M4 开发 API 容器内运行 `python -m scripts.simplify_m4_routes --dry-run`。核对 17 项策略、备份路由表并暂停并发编辑后，显式 `--apply`，再次预览应为零变化。仅适用于已配置的 M4，不作安装种子、生产迁移或自动启动步骤。回滚要恢复两张路由表，单切代码不会恢复数据库。

目录刷新尊重已有 Admin 修订前缀（含空链），未固定项仍自动刷新。`text.ai`、`vision.ai`、`wp-ai.editorial`、`wp-ai.classification` 只保存技术策略，不存独立候选；统一从 `wp-ai.short-text` 取候选。文本和视觉不重试、不换源，视觉需另验能力和预算。供应商见[开发期清单](provider-simplification.md#m4-route-20261218开发期供应商最小集合)。开发候选不代表真实派发、人工体验或生产验收。
