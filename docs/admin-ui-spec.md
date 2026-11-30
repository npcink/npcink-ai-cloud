# Admin Quiet 队列契约索引

Status: current contract index; #1292（壳层 workspace tab + 账号 Quiet）已合入；
2026-10-30 操作者授权统一 Quiet 队列布局规矩（§2.2）；
2026-11-26 操作者授权第一批字号尺度、共享图标与队列页默认 compact 页眉（§2.3）；
同日续授第二批：去掉页眉独立大卡、收紧概览待办与零值胶囊、诊断指标墙（§2.4）；
同日续授第三批：详情分区标题尺度、概览扩展证据紧凑指标、品牌重量、经济学刷新图标与套餐订阅单元格（§2.5）。
2026-11-27 操作者授权第四批：默认密度页头摘要行不再用 justify-between 拉满行宽，同类配置页一起收，标题仍保持 20–22px（§2.6）。
2026-11-27 操作者授权第五批：概览警示/直达队列改为 meta 12px；卡内标题与旁侧不拉满行宽；「刷新访问证据」改为图标钮；补齐已实拍观测页分区标题尺度（§2.7）。
2026-11-27 操作者授权第六批：默认密度共享页头收紧纵向节奏（内边距与标题/说明/摘要间距），同类页面一起继承；标题仍保持 20–22px，标题行右侧动作不动（§2.8）。
2026-11-27 操作者授权第七批：概览默认页头改为横向构图，结论仍在左侧，正式就绪检查与辅助说明移到右侧（与标题行动作同侧），打包计数仍左对齐不拉满（§2.9）。
2026-11-27 操作者授权第八批：将订阅详情、网站合规表单与客户商业卡中残留的卡内/分区标题统一到 16px/semibold，残留 kicker 统一到 12px 且不加宽 tracking（§2.10）。
2026-11-27 操作者授权第九批：将共享工作流元数据面板、插件抽屉标题与媒体空状态等残留标题统一到 16px/semibold，工作流 kicker 统一到 12px 且不加宽 tracking、不用宽距大写（§2.11）。
2026-11-28 操作者授权第十批：紧凑页头在仅有 freshness、没有 scope 时，不再单独占一行拉满的上下文行；freshness 并入摘要行或标题簇；插件观测把筛选与声明收进页头簇（§2.12）。
2026-11-28 操作者授权第十一批：插件观测筛选改为标签与控件同一行，并收掉重复/过密说明（§2.13）。
2026-11-28 操作者授权第十二批：审计证据主筛选标签与控件同一行；媒体观测空状态不再重复衍生任务已暂停的声明（§2.14）。
2026-11-28 操作者授权第十三批：插件观测「近期上报」使用可读事件名，并改为与站点概况同类的紧凑表格（§2.15）。
2026-11-28 操作者授权第十四批：媒体交付操作名、媒体失败/向量错误队列与插件问题列表的错误名改为可读主文本，原始代码作次级；媒体失败改为紧凑表格（§2.16）。
2026-11-28 操作者授权第十五批：运行诊断时段评估带改为紧凑簇，历史说明改到结论旁提示；问题队列行收紧，检查器宽屏把「按功能拆分」放到指引右侧（§2.17）。
2026-11-30 操作者授权第十六批：运行诊断检查器指引收紧恢复核验与限制说明，保留下一步与可见动作按钮（§2.18）。

2026-10-30 对账基线：`92a736d236bb94c53c7bbbbfedbbad2d2c439a2a`（含 #1292 `57bf8827`）。
本文补齐旧 #1215 的文档入口，记录已合入的路由契约与旧提案处置；
不将未经确认的 161 行 draft 整体升级为实现要求，不新增产品范围。

## 1. 权威分工

- [UI Standard](cloud-admin-ui-standard-v1.md)：共享表面、工具条、摘要、行操作与密度。
- [IA v2](cloud-admin-information-architecture-v2.md)：主导航、workspace tab、面包屑及页面模型。
- [Customer Operations Workspace](cloud-admin-customer-operations-workspace-standard-v1.md)：客户、订阅、Coverage 路由边界与排序所有权。
- [Review and Delivery Playbook](cloud-admin-ui-review-and-delivery-playbook-v1.md)：视觉审查、风险分级与 preview/closeout。
- [Frontend Engineering Standard](cloud-admin-frontend-engineering-standard-v1.md)：状态、请求、组件与测试职责。

本文是入口；具体行为由下列路由契约约束。产品所有权、安全、审计与无障碍
边界优先于视觉偏好；更新实现时同步核对契约，勿另造一套 Quiet 状态或分页器。

## 2. 当前路由契约

| 路由及契约 | 分页 | 搜索与操作 |
| --- | --- | --- |
| [Support](../frontend/tests/unit/admin-support-requests-queue-v2-contract.mjs) | 固定 10；不读取 URL `limit` | 单一互斥 view-pills；显式 Apply（Enter 提交表单）；Inspect 为可见行操作 |
| [Accounts](../frontend/tests/unit/admin-accounts-queue-v2-contract.mjs) | 固定 10；不读取 URL `limit` | Quiet 样板：客户总数并入标题，边界说明收进标题帮助；搜索/状态/排序宽屏同行、窄屏换行；账户状态与登录身份分列；目录保留站点数，订阅数留在详情；详情为文字链接；搜索 250ms debounce + Enter；大蓝「搜索」降为 sr-only；清除筛选用文字链；表框标题与页标题同义时 `headerVisibility="sr-only"`；不承接服务风险队列职责 |
| [Subscriptions](../frontend/tests/unit/admin-subscriptions-queue-v2-contract.mjs) | 固定 10；不读取 URL `limit` | Quiet（对齐账号 §2.2）：响应式任务 list；独立命名风险/生命周期 pills、drawer 与 URL focus；总数并入标题；摘要仅 Critical/Warning；搜索/套餐/到期 250ms debounce + Enter；大蓝 Apply 降为 sr-only；清除筛选用文字链；嵌套队列标题 sr-only；不丢掉风险/生命周期 URL/focus/drawer 所有权 |
| [Coverage](../frontend/tests/unit/admin-coverage-workspace-contract.mjs) | 默认 10；保留 URL `limit` 的 `1..500`（队列里唯一 URL limit 例外） | 保留状态 pills、250ms 搜索 debounce 与服务端排序/分页；分页展示与共享 `ListPagination` 对齐见 §2.2 |
| [Audit](../frontend/tests/unit/admin-audit-workspace-contract.mjs) | 固定 10；不读取 URL `limit` | 只读 diagnostic 证据；11 个 URL 筛选与语义表同一工作区，显式 Apply；范围来自成功响应，深页恢复遵循服务端 `last_offset`；非 Quiet 客户队列主战场 |

Support、Accounts、Subscriptions 及 Audit 的固定页大小忽略 URL `limit`，不承诺页大小覆盖；Coverage 保留已有
有界参数。Subscriptions 按操作任务使用 list，不为统一名称强制改成 table。
URL 筛选、offset、focus、返回上下文及请求失败后的展示范围均按各路由契约保留。

保留旧稿有用的不变量，并继续由上列权威与契约维护：

- Admin 保持宽桌面工作区；顶栏不重复面包屑，详情保留自身返回上下文，不复制 Portal 56rem 壳层、IA、组件套件或聊天形态。
- 工具条位于主工作表面上方；一个页面标题，事实摘要帮助判断当前处理对象，避免装饰指标墙。
- 可见范围/总数如实对应已加载结果；单页/空页策略与共享分页器边界按 §2.2 与路由契约统一，不另造分页器。
- 服务端先做全局筛选/排序再分页；浏览器不得对单页重排冒充全局风险顺序。
- drawer、键盘导航、焦点恢复与等待对象等既有操作契约不得因密度调整回退。
- Portal 未发送的草稿附件与 Admin 隔离；队列展示不改变附件 API 或 WordPress 最终写入权。

## 2.1 壳层二级导航（2026-10-26 操作者授权）

- 移除顶栏「运营工作台 / 当前栏目」重复定位文字，保留可折叠侧栏按钮和各详情页自己的返回操作。
- 客户、商业记录、外部能力、服务设置、观测、诊断六组二级导航由壳层同一组件承载，内容区不再重复渲染隐藏菜单。
- 按内容区整体中心对齐，不随左侧按钮和右侧工具宽度偏移。空间足够时放顶栏首行；不足时整组在顶栏下一行居中，依据实际菜单与工具宽度判断，不硬编码设备断点。
- 保留每组原有路由、唯一选中项和观测/诊断跳转时的有效时间窗与站点上下文；观测页时间筛选继续由页面拥有。
- 商业记录 Tab 组下必须挂一条安静的 Phase 1 freeze note（文案键 `admin.commercial_freeze_hint`；IA v2 要求）。壳层承接二级导航后，该说明由壳层商业 Tab 组渲染，不得因 tab 上移而失踪。
- 本规则针对 PC；不扩展到 Portal 导航，不恢复已暂停入口。

## 2.2 Quiet 队列布局统一（2026-10-30 操作者授权）

账号目录（#1292）为客户队列 Quiet 样板。下列规矩约束后续实现；**本文件合入本身不交付 UI**，只授权下一轮按顺序改订阅 → 覆盖 → 标题去重 / freeze note；工单若再收 Apply/Inspect/双列徽章，须另开操作者授权（仍不默认采纳旧 #1223）。

### MUST

1. **一页一个主标题**：壳层 Tab、`BackofficePageHeader` h1、表框/`AdminDataTableFrame` 标题不得同义三层叠读。嵌套面板标题与页标题同义时，表框用 `headerVisibility="sr-only"`（账号样板），或等价只保留一处可见主标题。
2. **摘要帮助判断对象**：客户队列默认摘要 ≤2 个行动向指标，或把总数并入标题（账号）；禁止与顶栏胶囊语义叠床架屋的装饰指标墙。
3. **筛选工具条 Quiet 默认（客户队列）**：状态/视图胶囊即时生效；搜索约 250ms debounce + Enter；在胶囊与 debounce 已覆盖时，大蓝「搜索」/Apply 降为 sr-only 或不渲染；**清除筛选统一为文字链**（账号），不采用图标钮与 secondary 按钮混用。
4. **分页展示统一**：共享 `ListPagination` 与覆盖自建底栏须同一策略——单页仍显示「起止 / 共 N」（Quiet「单页也显示范围」），或覆盖改回共享组件并让共享组件满足该展示。URL `limit` 仅 Coverage 保留 `1..500`；其它客户队列固定 10、忽略 URL `limit`。
5. **商业 freeze note**：见 §2.1；实现须挂到壳层商业 Tab 组。
6. **密度**：客户队列（账号、订阅、覆盖、工单）页眉默认 `BackofficePageHeader density="compact"`，与观测/诊断 compact 面在同 workspace 内视觉连贯；账号 Quiet 仍为队列参考。配置长页（`ai-resources` / `service-settings` / `runtime-profiles` 等）仍属 configuration 模型，不因本条改成 compact。细则见 §2.3。

### MUST NOT

- 不复制 Portal 窄壳、聊天详情、Portal 组件套件；不拆掉 Admin 宽桌工具条。
- 不因本轮 Quiet 重开旧 #1223 对 **support-requests** 的双组胶囊 / hover-only Inspect / 弱化 status 组合；Support 互斥 view、显式 Apply、可见 Inspect 仍按已合入契约，除非操作者另授。
- 不引入跨路由统一 URL page-size override（旧 #1215 提案仍不采纳）。

### MAY / 实现顺序

1. 以账号为样板收 **subscriptions**（摘要、工具条、清除筛选）。
2. 收 **coverage**（工具条已较克制；重点统一分页与清除筛选）。
3. 队列表框标题去重；队列页 compact `PageHeader` 已由 2026-11-26 授权并在 §2.3 落地，不再作为可选项。
4. 壳层商业 Tab 补 freeze note（改动小、IA 缺口）。
5. 观测站点筛可学账号 debounce；Overview 多面板仪表盘收敛放后（P2）。


## 2.3 图标、字号与队列 compact 页眉（2026-11-26 操作者授权）

本条只收第一批共享尺度与原语，不提前做第二/三批布局收敛（去掉概览等默认密度页的独立页眉大卡、todo 数字拉伸、零值 coverage 胶囊、商业 tab freeze note、新鲜度进页眉、诊断指标墙、配置/详情页深改、logo 与线性图标对齐）。

### 字号尺度

尺度写入 `frontend/src/app/globals.css` 的 `--admin-font-*` token，禁止在页标题上使用 `32px` / `md:text-[2rem]` / 等价 `text-2xl` 放大：

| 角色 | Token | 尺度 |
| --- | --- | --- |
| 队列/诊断 compact 页标题 | `--admin-font-title-compact` | 20px / semibold |
| 概览/配置等默认页标题 | `--admin-font-title` | 20–22px / semibold（实现取 22px） |
| 区块标题 | `--admin-font-section` | 16px / semibold |
| 正文、表格主文、按钮、表单标签 | `--admin-font-body` | 14px |
| 辅助、表头、徽章、新鲜度、侧栏分组名 | `--admin-font-meta` / `--admin-font-meta-leading` | 12px / leading-5 |

`.admin-shell .glass-panel h1` 必须使用 `--admin-font-title`，不得再写死大于该尺度的字号。

### 图标与刷新

Admin 使用共享 `AdminIcon`：24 格点、outline、`strokeWidth` 1.75–2，默认 16/20px，`currentColor`。不要把 Portal 图标套件拷进 Admin。关闭与溢出（close / more）走同一套图标，不用「×」「X」「⋯」字符充当图标。

工具条「刷新」改为图标钮（`AdminRefreshButton`，`data-ui="admin-refresh-action"`），必须同时提供 tooltip 与可访问名称（`aria-label` / `title`，名称仍为「刷新」/ `Refresh` 或该面既有 refresh 文案）。主操作、Support「应用」/「检查」、审计「应用筛选」保持可见文字。

### 队列页页眉

账号、订阅、覆盖、工单队列默认 `density="compact"`。compact 页眉在未显式设置 `descriptionDisplay="visible"` 时，把说明收进标题帮助（hint），不要把长说明铺在标题右侧。默认密度页（概览等）仍保留现有页眉卡片，不在本批去掉。

### MUST NOT

- 「清除筛选」保持文字链（§2.2），不得改为图标钮。
- Support 「应用」和审计 「应用筛选」保持可见的显式 Apply。
- Support 「检查」/Inspect 保持可见（不是仅图标、不是仅 hover）。
- 不改 Support view-pill 契约。


## 2.4 页眉平铺、待办密度与指标收紧（2026-11-26 操作者授权）

本条在 §2.3 字号与图标之上做第二批层级收敛。空白与对齐优先，不要把普通内容再卡一层。不提前做第三批（配置/详情页字号深改、logo 与线性图标对齐）。不回退 §2.3 的 token、队列 compact 页眉与刷新图标钮；「清除筛选」、Support Apply / Inspect / view-pill 仍按 §2.2 / §2.3 MUST NOT。

### MUST

1. **页眉不再使用独立大卡**：`BackofficePageHeader` 默认密度改为与队列一致的平铺页眉，去掉 `glass-panel` / 大圆角独立卡片。字号仍按 §2.3：概览/配置默认标题 20–22px，队列/诊断 compact 标题 20px。
2. **概览待办不拉伸**：待办行的数量不得被 `justify-between`（或等价）拉满行宽。数量与行动紧挨标题组，采用贴边密度或中圆点行。
3. **覆盖零值胶囊**：计数为 0 且非当前选中的次要状态（如「正常」「未激活」）不得与有值品类同等高对比常驻；收入「更多状态」一类披露，选中零值时强制展开。有值品类、「需要处理」与「全部服务状态」保持可发现。
4. **诊断指标墙**：`runtime-diagnostic-metrics` 改为紧凑排列（中圆点行或等价），不要用大字号指标墙。不改变诊断数据含义、查询参数或 URL 窗口逻辑。页内时间窗仍由 `AdminObservationWindow` 唯一操作；跨路由窗口调整提示可保留在目标 Tab 上，但不另做一套当前窗口选择器。
5. **新鲜度进页眉**：队列/诊断等已有更新时间的页面，把新鲜度放在 `BackofficePageHeader` 的 `freshness`（或既有 compact 新鲜度槽），不要再单独做成与结论争权重的摘要胶囊。

### 本批不做

商业 Tab 的 Phase 1 冻结说明（`admin.commercial_freeze_hint`）暂不改呈现、也不重新挂回壳层。现行可执行契约已将这条说明标为退役（操作者恢复商业开发后不得再显示），与 §2.1 旧文存在张力，留给后续对账，避免在本批引入文案/契约争议。



## 2.5 详情分区标题、紧凑指标与品牌重量（2026-11-26 操作者授权）

本条在 §2.3 / §2.4 之上做第三批层级收敛。不回退前两批的 token、平铺页眉、刷新图标钮与指标密度；「清除筛选」、Support Apply / Inspect / view-pill 仍按 §2.2 / §2.3 MUST NOT。不重挂或删除 `admin.commercial_freeze_hint`，也不在本批对这条契约做对账。不要把未实拍的站点详情、观测子页独有布局和登录页 `text-3xl` 一次性改完；共享原语的收敛可以顺带影响引用页，但不要扩散改那些页的独有布局。

### MUST

1. **分区标题不是页内英雄**：客户详情各分栏（访问、商业套餐、站点、积分、审计等）与概览「平台用量与扩展证据」里的 eyebrow + `text-xl` 标题，统一为 `--admin-font-section`（16px）标题与 `--admin-font-meta`（12px）引题和定义项标签，去掉 uppercase 宽距 tracking。保留警示条和动作，不要再做页内英雄标题。页标题仍按 §2.3（概览/详情默认 20–22px）。共享分区引题（含 `BackofficeLayer` 的 eyebrow）走同一套 meta 尺度。
2. **紧凑指标变体**：`BackofficeMetricStrip` 增加 `density="compact"`：标签用 meta 12px，不要 `0.68rem` 宽距大写；值用 `--admin-font-body` 或 `--admin-font-section`，不要 `text-[1.45rem]`。概览扩展证据必须启用该变体；其中「平台健康」「商业关注项」等问句标题降为 16px。不改 portal variant。本批不必迁移所有调用点。
3. **品牌字标与标记**：侧栏与登录品牌字标使用 `--admin-font-meta`（12px），取消 `0.24–0.3em` 宽距与强制全大写。`.brand-mark` 减薄投影与填充反差，与顶栏线性图标同一重量体系。不必重做法彩 logo。不在本批改登录页 `text-3xl` 标题。
4. **单位经济学刷新**：工具条「刷新数据」改为 `AdminRefreshButton` 图标钮（`data-ui="admin-refresh-action"`），tooltip 与可访问名称保留既有 `admin.economics.refresh` 文案，只改视觉、不改含义。
5. **套餐活跃订阅单元格**：活跃计数与「全部订阅」链在同一单元格内紧凑排列，不要折成带多余逗号（或易被读成逗号的尾随标记）的两行。全部订阅行动仍须保留可发现的链接示意（现有 `›` 契约）。


## 2.6 页头摘要行不拉满行宽（2026-11-27 操作者授权）

本条在 §2.3–§2.5 之上收紧默认密度页头的摘要行布局。问题是版式拉伸，不是字号。宽屏下 `BackofficePageHeader` 不得再用 `justify-between`（或等价）把 `summaryItems` 和 `summaryAside` 左右撑满，中间留下大块空白。二者应在同一左对齐、可自然换行的紧凑组里。通过改共享页头落地，同类页面一起继承；`BackofficeConfigurationHeader` 仍是透传别名。不回退前三批；「清除筛选」、Support Apply / Inspect / view-pill 仍按 §2.2 / §2.3 MUST NOT。不重挂或删除 `admin.commercial_freeze_hint`。

### MUST

1. **摘要行不拉伸**：默认密度页头的摘要行（`summaryItems` 与 `summaryAside`）使用左对齐、紧凑、可换行的分组，不得使用 `justify-between`、`flex-1` 拉满或把 aside 右对齐到行尾。计数与旁侧内容（如运行配置的「站内媒体识别」）紧挨排列，空间不够时自然折行。
2. **配置页字号不变**：配置页继续使用默认密度标题 20–22px（`--admin-font-title`），不要改成队列 compact 标题（§2.3）。标题行的次要动作可以留在右侧（例如「模型供应商」「技术信息」）。
3. **站内媒体识别保持可见**：运行配置页头里的「站内媒体识别」摘要与配置入口必须保持可见，不得收入 disclosure，也不得下移到表格。


## 2.7 卡内标题旁侧、概览字号、访问刷新与观测分区（2026-11-27 操作者授权）

本条在 §2.3–§2.6 之上做第五批收敛。不回退前四批的 token、平铺页眉、刷新图标钮、指标密度与页头摘要行打包；「清除筛选」、Support Apply / Inspect / view-pill 仍按 §2.2 / §2.3 MUST NOT。不重挂或删除 `admin.commercial_freeze_hint`。本批不改登录页 `text-3xl`、订阅详情「刷新本期账单统计」，也不改已暂缓的表框计数/积分包状态胶囊/覆盖分页、站点合规「设置目录」tracking、套餐 0.68rem 徽章或审计等宽 ID。

### MUST

1. **概览首屏字号收口**：「警示」严重度胶囊与「直达队列」引题改用 `--admin-font-meta`（12px）与 `admin-meta-label`（或等价），去掉 uppercase 宽距 tracking。不改待办逻辑、已打包的待办计数，也不改队列跳转目标。
2. **卡内标题与旁侧不拉满行宽**：概览「平台用量与扩展证据」里的分区标题行（「警告」、「客户 →」、「服务状态 →」、「检查运行时来源 →」），以及客户详情访问/商业分栏里把状态徽章或动作拉到行尾的标题行（「缺失」、「暂停账户」、「打开套餐选项 / 打开 Agency 操作 / 打开订阅修复」，以及同一模式的覆盖「活跃」徽章）必须改成左对齐、可换行的紧凑组，不得再用 `justify-between`（或 `flex-1` / 末端对齐）把标题与旁侧撑满行宽。通过共享原语落地，不要在各页各写一套。不改这些动作的可见性、文案或含义。页标题行的次要动作（如「发送通知」「返回客户列表」）可以继续留在右侧，本批不要动。
3. **刷新访问证据统一为图标钮**：客户访问里的「刷新访问证据」改为 `AdminRefreshButton`（`data-ui="admin-refresh-action"`），tooltip 与可访问名称保留既有 `admin.customer_ops.recheck_access` 文案，只改视觉、不改含义。不改「返回服务状态复核」或「暂停账户」。本批不要把订阅详情「刷新本期账单统计」改成图标钮。
4. **已实拍观测页补齐 §2.5 分区尺度**：插件观测、媒体观测、向量观测与 Agent 反馈中残留的 eyebrow + `text-xl` 英雄标题，以及 `0.16–0.18em` 宽距标签（含 disclosure / 折起区），改用已有 `admin-section-title` / `admin-section-kicker` / `admin-meta-label`（16px / 12px，无宽距 tracking）。不改查询逻辑、时间窗口筛选或 compact 页标题。不在本批改登录页 `text-3xl`。



## 2.8 默认密度页头纵向节奏（2026-11-27 操作者授权）

本条在 §2.3–§2.7 之上收紧默认密度页头的纵向节奏。问题是标题、说明/范围、状态与摘要之间的内边距和间距偏松，不是字号，也不是 §2.6 已收掉的左右拉满。通过改共享 `BackofficePageHeader` 的默认密度落地，同类默认密度页头一起继承。配置/默认标题仍为 20–22px（`--admin-font-title`），不要改成队列 compact 标题。标题行右侧的主/次动作（如「添加模型供应商」「检查运行时遥测」、刷新）保持在右侧，不移动、不改含义。概览的「正式就绪检查」与其下辅助说明（「部分指标未返回…」）收成更紧的一组，不改文案或可见性。队列 compact 页头保持自己的 20px 标题尺度，不必为了本批再压一档。不回退前五批；「清除筛选」、Support Apply / Inspect / view-pill 仍按 §2.2 / §2.3 MUST NOT。不重挂或删除 `admin.commercial_freeze_hint`。本批不改已暂缓项（登录 `text-3xl`、订阅详情「刷新本期账单统计」、表框计数/积分包胶囊/覆盖分页、站点合规「设置目录」tracking、套餐 0.68rem 徽章、审计等宽 ID，以及共享工作流元数据面板 20px 与插件抽屉 18px 标题）。

### MUST

1. **默认密度纵向更紧**：共享默认密度页头使用更紧的垂直间距（更小的堆叠 gap，去掉多余的摘要顶距或等效内边距），让标题、可见说明或范围、摘要贴得更近。不要改标题字号。
2. **标题行动作仍在右侧**：默认密度标题行的主/次动作继续留在右侧（既有 title-row `justify-between` 可以保留）。
3. **概览就绪行成组**：概览「正式就绪检查」与紧随其后的辅助说明收进更紧的堆叠组，不改含义或可见性。


## 2.9 概览默认页头横向构图（2026-11-27 操作者授权）

本条在 §2.8 纵向节奏之上，只调整概览默认页头的横向构图。操作者在硬刷后指出：左侧堆着结论、就绪检查、辅助说明和计数，中间留下大块空区，标题行动作远在右侧。问题不是字号，也不是 §2.8 已收紧的纵向间距，而是把就绪组留在左侧造成的空旷。本批只改概览，不改共享默认密度页头，也不把该构图套到模型供应商、运行配置、服务设置、单位经济学等其他默认密度页。

结论（「平台仍在承载流量…」/ `admin-overview-conclusion`）仍在左侧，作为普通说明行。正式就绪检查（「正式就绪检查」与运营就绪徽章/时间）与其下辅助说明（「部分指标未返回…」）保持 §2.8 的更紧组成（`data-ui="admin-overview-readiness"`，`space-y-0.5`），整组移到右侧，与标题行的刷新和「检查运行时遥测」同侧。打包计数（活跃站点 / 活跃订阅 / Provider 调用 / 运行任务）仍按 §2.6 左对齐、自然折行，不得用 `justify-between` / `flex-1` / `xl:text-right` 拉满。标题仍为 22px（`--admin-font-title`）。标题行右侧动作不移动、不改含义。§2.8 的默认纵向节奏（`space-y-1`、可见说明 `leading-5`、摘要无额外顶距）保持有效。不回退前六批；「清除筛选」、Support Apply / Inspect / view-pill 仍按 §2.2 / §2.3 MUST NOT。不重挂或删除 `admin.commercial_freeze_hint`。本批不改已暂缓项（登录 `text-3xl`、订阅详情「刷新本期账单统计」、表框计数/积分包胶囊/覆盖分页、站点合规「设置目录」tracking、套餐 0.68rem 徽章、审计等宽 ID，以及共享工作流元数据面板 20px 与插件抽屉 18px 标题）。

### MUST

1. **结论在左、就绪组在右**：概览页头中，结论留在左侧；正式就绪检查与辅助说明作为同一更紧组出现在右侧。不改文案或可见性。
2. **计数不拉满**：打包计数仍左对齐、自然折行；不得重新用 `justify-between` / `flex-1` / `xl:text-right` 拉满行宽。
3. **标题行动作与共享页头不动**：标题保持 22px；标题行右侧动作留在右侧；不要改共享默认密度页头去迁就本批构图。


## 2.10 残留卡内分区标题尺度（2026-11-27 操作者授权）

本条在 §2.3 / §2.5 / §2.7 的分区标题尺度之上，补齐仍停在 18–20px 的卡内/表单标题。操作者授权将以下三处统一到 `--admin-font-section`（16px / semibold），残留 kicker 使用 `admin-section-kicker` / `admin-meta-label`（12px，不加宽 tracking）。不改共享默认密度页头，不重开已暂缓的 CTA 或共享抽屉/工作流元数据面板字号。§2.8 纵向节奏与 §2.9 概览横向构图保持有效。不回退前七批；「清除筛选」、Support Apply / Inspect / view-pill 仍按 §2.2 / §2.3 MUST NOT。不重挂或删除 `admin.commercial_freeze_hint`。本批不改已暂缓项（登录 `text-3xl`、订阅详情「刷新本期账单统计」、表框计数/积分包胶囊/覆盖分页、站点合规「设置目录」tracking、套餐 0.68rem 徽章、审计等宽 ID，以及共享工作流元数据面板 20px、插件抽屉 18px 标题，和媒体空状态「暂无衍生处理历史」18px）。

### MUST

1. **订阅详情卡内标题与 kicker**：「预算与用量」「关联站点」使用 16px / semibold 分区标题；「当前结论」「关联证据」使用 12px kicker，不加宽 tracking。不改「刷新本期账单统计」作为主恢复 CTA 的样式或含义。
2. **网站合规表单分区标题**：「运营主体与联系方式」等表单分区标题使用 `admin-section-title`（16px / semibold）。不改「设置目录」的 tracking。
3. **客户商业卡标题**：默认落地与商业套餐页的「付费套餐已覆盖」，以及「套餐与 Agency 操作」，使用与访问页相同的 16px 分区标题。



## 2.11 残留共享/特殊标题尺度（2026-11-27 操作者授权）

本条在 §2.10 之后，补齐先前暂缓的共享/特殊标题。操作者授权将以下三处统一到 `--admin-font-section`（16px / semibold），工作流 kicker 使用 `admin-section-kicker` / `admin-meta-label`（12px，不加宽 tracking，不用宽距大写，除非已采纳的 token 另有规定）。不改共享默认/compact 页头。不重开其他已暂缓项。§2.8–§2.10 保持有效。不回退前八批；「清除筛选」、Support Apply / Inspect / view-pill 仍按 §2.2 / §2.3 MUST NOT。不重挂或删除 `admin.commercial_freeze_hint`。本批不改登录 `text-3xl`、订阅详情「刷新本期账单统计」、表框计数/积分包胶囊/覆盖分页、站点合规「设置目录」tracking、套餐 0.68rem 徽章、审计等宽 ID、向量观测 KPI 数字字号，以及 `AdminContextDrawer` 的 20px 标题或检查抽屉 eyebrow 的 tracking。

### MUST

1. **共享 `CloudWorkflowMetadataPanel`**：标题（如「媒体衍生工件生成」）使用 `admin-section-title`（16px / semibold）；kicker（如「工作流元数据」「写入姿态」「步骤」「停止条件」）使用 12px token，不加宽 tracking、不用宽距大写。此为共享组件，媒体观测已打开的披露区继承该尺度。
2. **插件抽屉标题**：共享 `AdminInspectorDrawer` 标题（如「提醒与更多记录」）使用 16px 分区标题 token。不改抽屉正文、筛选、分区结构，也不改抽屉 eyebrow tracking。
3. **媒体空状态标题**：「暂无衍生处理历史」使用 16px 分区标题。若源在共享 `BackofficeEmptyState`，在该原语上修改，且不改变空状态含义或可见性。


## 2.12 紧凑页头 freshness 与插件观测页头簇（2026-11-28 操作者授权）

本条在 §2.11 之后，收紧紧凑页头在「只有 freshness、没有 scope」时的横向空旷，以及插件观测页头区下方多出来的稀疏条带。问题不是缺一块右侧控件：「提醒与更多记录」已经在标题行右侧，应保持在那里。根因是共享 compact `BackofficePageHeader` 在只有 freshness 时仍走 `BackofficePageContext` 的 `justify-between` 整行，更新时间单独占满一行；插件观测又把插件/站点筛选和「未发现上报的错误…」等声明作为 `BackofficePageStack spacing="compact"`（`space-y-3`）的兄妹节点，形成四条左对齐的通栏。不发明右侧控件去填空。不改默认密度页头，也不改已接受的概览构图（§2.9：结论在左，就绪组在右）。当 scope 与 freshness 同时存在时，仍保持 scope 在左、freshness 在右（`BackofficePageContext` / `justify-between` 对使用统计、运行诊断仍然正确）。§2.8–§2.11 保持有效。不回退前九批；「清除筛选」、Support Apply / Inspect / view-pill 仍按 §2.2 / §2.3 MUST NOT。不重挂或删除 `admin.commercial_freeze_hint`。本批不改登录 `text-3xl`、订阅详情「刷新本期账单统计」、表框计数/积分包胶囊/覆盖分页、站点合规「设置目录」tracking、套餐 0.68rem 徽章、审计等宽 ID、向量观测 KPI 数字字号，以及已锁定的共享/特殊标题尺度。

### MUST

1. **紧凑页头 freshness 不单独通栏**：共享 compact `BackofficePageHeader` 在有 freshness、没有 scope 时，不得再渲染单独的通栏上下文行。若存在 `summaryItems` 或 `summaryAside`，freshness 作为紧凑 meta 放在打包的摘要/计数行上，与计数左对齐、自然折行，不得用 `justify-between` 拉到行尾填空。若没有摘要，freshness 作为 muted meta 放在标题行附近（紧挨标题或同一紧凑簇里紧贴标题下方），仍居左，不是一条单独通栏。同时有 scope 与 freshness 时，保持 scope 在左、freshness 在右。此共享改动惠及当前「freshness 而无 scope」的紧凑页（至少包括插件观测、覆盖、媒体观测、向量观测），不得回归同时拥有二者的页面。
2. **插件观测页头簇**：插件/站点筛选和声明（「未发现上报的错误，不代表所有功能均已验证正常」及其无记录/有错误变体）收入页头簇，不再作为两条额外的 `space-y-3` 堆叠兄妹。筛选紧贴在指标行下方；声明成为筛选下方更紧的辅助/meta 文本。全部左打包、自然折行，不用 `justify-between` 拉满。「应用」保持可见按钮（`btn` 文本，不得做成仅图标、sr-only 或仅悬停可见）。「提醒与更多记录」保持在标题行右侧，不搬到页头主体的右侧空白里。不改筛选行为、URL 所有权，以及抽屉/刷新契约。


## 2.13 插件观测筛选行与文案密度（2026-11-28 操作者授权）

本条在 §2.12 页头簇之上，只改插件观测本页。不改媒体/向量/覆盖页，也不改共享紧凑页头。筛选区里「插件」「站点」标签原先叠在控件上方，和旁边的「应用」对不齐。同一页还有重复的零错误说明，以及过长的表框副标题、近期上报封顶复述和逐行「未关联运行」。§2.8–§2.12 保持有效。不回退前十批；「清除筛选」、Support Apply / Inspect / view-pill 仍按 §2.2 / §2.3 MUST NOT。不重挂或删除 `admin.commercial_freeze_hint`。本批不改登录 `text-3xl` 及其他已暂缓项。「提醒与更多记录」保持在标题行右侧。

### MUST

1. **筛选同一行**：插件观测筛选是一条工具条：`插件 [select]  站点 [input]  应用`。标签与控件同一行、垂直居中（如标签使用 `inline-flex items-center gap-2`）。行本身仍可在窄宽下换行，但不得再把标签叠在控件上方。「应用」保持可见按钮（`btn btn-secondary btn-sm` 文本，不得做成仅图标、sr-only 或仅悬停可见）。筛选激活时仍显示重置/清除。不改筛选行为、URL 所有权、datalist 或回车即应用。
2. **零错误只说一次**：页头指标已有「错误记录 0」时，不得再同时用长声明和问题列表空状态各说一遍「没有错误」。问题列表空状态用一句短句（如「暂无上报错误」）。「没有上报错误不代表所有功能均已验证正常」这一层含义只保留一次，优先作为页头短 meta，且不再重复宣布「未发现上报的错误」。有错误或无记录时的变体仍须准确，不得删掉仍有用的警告。站点概况「当前线索」单元格的有用内容保留。
3. **收紧表框与近期上报文案**：问题列表副标题「按站点、插件、记录类型和原因归并；仅显示返回的错误分组。」不得再作为始终可见的 resultLabel；须大幅缩短、改到标题旁的信息提示，或仅在有分组结果时出现。站点概况副标题「当前筛选范围内返回的站点」去掉，或改成短计数（如「1 个站点」）。近期上报的 resultLabel 只保留标题旁计数（如「5 / 50」或「最近 5 条（共 N）」），不得再附加「最近 50 条以内」之类的封顶复述。两条叠放说明（上报时间/时区，以及未关联运行不代表失败）收成一条紧凑 meta（或一行加信息提示）。在已有节级说明后，不得在每一行再重复「未关联运行」；行内仍可保留时间/事件/插件/站点，已关联运行的查看入口不得隐藏。


## 2.14 审计主筛选同行标签与媒体空状态文案（2026-11-28 操作者授权）

本条只改两处，且都是第十二批授权的页面局部调整。不改共享页头，不改账户/订阅列表表格下方的「更新时间」，不改向量观测左侧留白，也不把打包计数重新拉满，不把标题行右侧动作移进页头主体。§2.8–§2.13 保持有效。不回退前十一批；「清除筛选」仍是文本链接（Spec §2.2），Support 「应用」/ Inspect / view-pill 仍按 §2.2 / §2.3 MUST NOT。审计「应用筛选」保持可见的带标签 Apply，不得改成仅图标、sr-only 或仅悬停可见。不重挂或删除 `admin.commercial_freeze_hint`。本批不改登录 `text-3xl`、订阅详情「刷新本期账单统计」、审计 mono ID、媒体空状态标题尺度及其他已暂缓项。不改审计「更多筛选」里的次级字段，也不改其他审计表框/分页。

### MUST

1. **审计主筛选标签与控件同一行**：紧凑「审计证据」页的主筛选（事件类型、结果、站点 ID、客户 ID）标签与控件同一行、垂直居中（如标签使用 `inline-flex items-center gap-2`）。行本身仍可在窄宽下换行，但不得再把这四个标签叠在控件上方。「应用筛选」保持可见的带标签按钮。「清除筛选」保持文本链接（`<a>` / `Link`，不得改成 `<button>`）。不改筛选行为、URL 所有权或「更多筛选」披露的展开规则。
2. **媒体空状态不重复暂停声明**：媒体观测页头/筛选簇已说明「图片衍生处理为只读历史；新衍生及优化任务已暂停。」空状态标题可保持「暂无衍生处理历史」。空状态正文不得再出现「新衍生任务已暂停」或等价英文 “New derivative jobs are paused”。若仍需指引，只保留「媒体交付证据在上方单独显示。」这类短句。不改页头暂停声明，也不把该声明再写进空状态。

## 2.15 插件观测近期上报可读事件名与紧凑表格（2026-11-28 操作者授权）

本条只改插件观测「近期上报」及相关事件名标签来源。为避免两套地图漂移，可读事件名应使用共享辅助函数（供本页近期列表与 `PluginHistory` 共用），不另起一套互相漂移的名称表。不改共享页头，不把打包计数重新拉满，不把标题行右侧动作移进页头主体。不改分类筛选、展开/收起、「上报时间说明」披露，以及页头筛选簇与问题列表的既有契约。§2.8–§2.14 保持有效。不回退前十二批；「清除筛选」仍是文本链接（Spec §2.2），Support 「应用」/ Inspect / view-pill 仍按 §2.2 / §2.3 MUST NOT。审计「应用筛选」保持可见。不重挂或删除 `admin.commercial_freeze_hint`。本批不改登录 `text-3xl` 及其他已暂缓项。不新增始终可见的说明文案。

### MUST

1. **可读事件名作为主文本**：近期上报的事件主文本使用人类可读名称，而不是把原始 event kind（如 `abilities.callback.completed`、`addon.monitoring.state_projected`）当作标题。上述两例分别显示为「能力回调完成」/ Ability callback completed，以及「插件状态同步」/ Plugin state sync。原始 event kind 作为名称下方的次级 mono/meta，不得作为主标题。仍未知的类型不得把带点英文键当作主标题，应使用短回退「其他运行记录」/ Other runtime record，并把原始代码放在次级位置。已知种类须覆盖 `PluginHistory` 与 `docs/plugin-observability-event-catalog.md` 中已命名的常见事件，避免回归。
2. **紧凑表格，而不是中点拼行**：用与「站点概况」同类的紧凑表替换 `成功 · 事件 · 插件 · 站点` 再加第二行时间的布局。列至少包括：结果 / 事件 / 插件 / 站点 / 收到上报。已关联运行的状态与「查看此运行」作为行操作（或最后一列的紧凑操作），不得再塞进标题行。保留「展开本次返回的全部记录」、表框头部的类别筛选、既有时间 meta，以及「上报时间说明」披露。不得在每一行再重复「未关联运行」。


## 2.16 观测页可读操作名与错误名及媒体失败紧凑表（2026-11-28 操作者授权）

本条只改同类可读标识问题：媒体观测的交付操作名与失败/错误标题、向量错误队列标题、以及插件观测「问题列表」的错误标题。原始操作码或错误码作为名称下方的次级 mono/meta，不得作为主标题。不改共享页头，不把打包计数重新拉满，不把标题行右侧动作移进页头主体。不把通过 `BackofficeIdentifier` 展示的站点 ID 当作本批范围。§2.8–§2.15 保持有效。不回退前十三批；「清除筛选」仍是文本链接（Spec §2.2），Support 「应用」/ Inspect / view-pill 仍按 §2.2 / §2.3 MUST NOT。审计「应用筛选」保持可见。不重挂或删除 `admin.commercial_freeze_hint`。本批不改登录 `text-3xl` 及其他已暂缓项。不新增始终可见的说明文案。

### MUST

1. **媒体交付操作名**：媒体交付表的「操作」主文本使用短中文/英文名称，而不是把 `image.edit.v1`、`image.generate.v1` 或其他操作码当作主文本。上述两例分别显示为「图片编辑」/ Image edit，以及「图片生成」/ Image generation。原始操作码作为名称下方的次级 mono/meta。仍未知的操作不得把带点英文键当作主标题，应使用短回退「其他媒体操作」/ Other media operation，并把原始代码放在次级位置。交付表结构可保持。
2. **媒体最近失败紧凑表与错误名**：不得把 `errorCode` 当作半粗标题，也不得再用 `站点 · 大小 · 时间` 的中点拼行。「最近失败」改为紧凑表，列至少包括：错误 / 格式 / 站点 / 大小 / 时间 / 操作（全部行均为失败时可省略「结果」列）。错误主文本使用人类可读名称，原始错误码作为次级 mono/meta。检查器标题与高级「错误代码」排行同样遵守可读名优先、原始代码次级，不得再用 mono `font-semibold` 代码作为标题。错误名须与 `app/domain/media_derivatives/errors.py` 的域含义对齐并提供中文 UI 标签，不得编造与目录矛盾的含义。仍未知的错误使用短回退「其他媒体错误」/ Other media error，原始代码保持次级。
3. **向量错误队列**：队列与检查器标题不得把「索引 · 原始错误码」或带点键当作主标题。可读名称作为主文本，原始错误码作为次级。类型 / 次数 / 最后发生作为独立列或结构化 meta，不得再塞进标题。无错误码时仍使用既有「未提供错误码」/ No error code provided。仍未知的错误使用短回退「其他向量错误」/ Other vector error。
4. **插件问题列表错误名**：「问题列表」与检查器标题不得在未知错误时把原始/带点 `errorCode` 当作主标题。为常见目录错误码补齐人类可读名称（含 `abilities.callback_timeout` 等）。仍未知的错误使用短回退「其他运行错误」/ Other runtime error，并把原始代码放在次级位置。问题列表已有表格列，本项只修正标签与回退。优先使用共享辅助函数，避免再出现互相漂移的名称表。


## 2.17 运行诊断时段评估带与检查器布局（2026-11-28 操作者授权）

本条只改运行诊断页的两处布局：时段评估带的中缝空隙与始终可见的历史说明行，以及左侧问题队列行密度与右侧检查器概览的空白。不改共享页头，不把打包计数重新拉满，不把标题行右侧动作移进页头主体。§2.8–§2.16 保持有效。不回退前十四批；「清除筛选」仍是文本链接（Spec §2.2），Support 「应用」/ Inspect / view-pill 仍按 §2.2 / §2.3 MUST NOT。审计「应用筛选」保持可见。不重挂或删除 `admin.commercial_freeze_hint`。本批不改登录 `text-3xl` 及其他已暂缓项。不新增始终可见的说明文案。

### MUST

1. **时段评估带紧凑簇**：`data-ui="runtime-period-assessment"` 不得再用 `min-[1280px]:grid-cols-[minmax(0,1fr)_minmax(24rem,0.85fr)]` 或等效的 `1fr / 0.85fr`、`justify-between` 把结论与打包指标拉出中缝空隙。结论与「从现在开始复核」（`admin.troubleshooting.start_review`）留在左侧；运行次数与完整性等打包指标紧挨其右侧，可自然折行，不得为填满行宽而拉伸。宽屏上指标与结论同一行起排，窄屏再折到下方。
2. **历史说明改为结论旁提示**：`admin.troubleshooting.history_not_recovery`（「当前窗口包含历史错误，仍有历史记录不代表问题持续发生。」）不得再作为始终可见的整行主文本。改为结论旁的提示（hint / help tip），含义不得删除。已开始复核时，仍可显示复核起始时间等状态文案。「从现在开始复核」必须保持可见文本动作，不得改成仅图标。
3. **紧凑问题队列行**：左侧问题按钮在约 20rem 宽队列内，把标题、次数与严重程度放在同一行，能力范围作为下一行 meta；可略减垂直内边距。避免标题、次数、能力再上下堆成偏高的卡片。保留既有 `data-ui="runtime-diagnostic-issue"`、选中态与计数/能力文案，供既有诊断契约使用。
4. **宽屏检查器两列概览**：宽屏（约 1280px 及以上）下，`data-ui="runtime-diagnostic-overview-grid"` 把「按功能拆分」（`data-ui="runtime-issue-evidence"`）放到 `AdminActionGuidance` 右侧，而不是整列向下堆叠后留下大块空白。不得为填满面板而拉伸拆分表或指引正文。影响说明已有的 `max-w-[100ch]` 约束保持。窄屏仍可上下堆叠。


## 2.18 运行诊断检查器指引文案密度（2026-11-30 操作者授权）

本条只改运行诊断检查器左侧指引块（`AdminActionGuidance`）的文案密度：把按钮下方三条始终可见的恢复核验/限制段落收成提示或一句短说明。不改共享页头，不把打包计数或拆分表重新拉满，不把标题行右侧动作移进页头主体。§2.8–§2.17 保持有效，尤其是 §2.17 的时段评估带紧凑簇、问题队列行与宽屏两列概览。不回退前十五批；「清除筛选」仍是文本链接（Spec §2.2），Support 「应用」/ Inspect / view-pill 仍按 §2.2 / §2.3 MUST NOT。审计「应用筛选」保持可见。不重挂或删除 `admin.commercial_freeze_hint`。本批不改登录 `text-3xl` 及其他已暂缓项。不开始其余页面的布局再走查。不新增始终可见的说明文案。

### MUST

1. **保留下一步与动作按钮**：指引块须保留一行清晰的下一步说明（例如「通过运行记录详情中的请求编号和发生时间检查服务日志，先定位原因。」，可略收但仍须是一句可见指引）。「查看失败记录」（主按钮）、「查看供应商连接」、「查看运行配置」、「下载排查资料」等动作须保持可见的标签文本，不得改成仅图标或隐藏。
2. **恢复核验改为提示**：`admin.troubleshooting.verify_outcome` / `verify_evidence`（「处理后点「从现在开始复核」，下一次同类自然业务运行后刷新…」）不得再作为检查器内始终可见的单独段落。该含义改到「从现在开始复核」旁的提示（或本块内的简短提示）。「从现在开始复核」本身必须仍是页头评估带上的可见文本动作。
3. **限制说明不再堆叠成段**：`admin.troubleshooting.verify_outcome_limits` / `verify_evidence_limits` 与 `verify_wordpress`（无新样本不能证明已恢复；WordPress 收件/采纳需站点侧确认）不得再作为两条或三条始终可见的正文段落。改为标题旁提示，或合并成一句短说明；含义不得删除。证据缺口类问题可不展示 WordPress 句，与现有条件保持一致。
4. **样本范围说明可保留一次**：指引标题下「仅针对最近返回的失败样本；其他失败请逐条核查。」如仍出现，只保留一次，不在本块重复。不得为填满右侧空白而拉伸指引块、拆分表或正文。队列宽度默认保持约 20rem。

## 3. 旧提案与后续实现

Support 由 #1235/#1237、Accounts 由 #1239、Subscriptions 由 #1240、Coverage
由 #1242 承接。它们是后续实现，不代表旧 #1218/#1219/#1221/#1222/#1223
的 exact heads 原样合入，或每项旧视觉提案均已实现。壳层 tab + 账号 Quiet 已由 #1292 合入。

本轮保持当前已合入契约：不采纳旧 #1215 的跨路由统一 URL page-size override；
不采纳旧 #1223 对 **support-requests** 的独立 attention/status 双组、hover-only Inspect
及弱化 status 的组合改版。Support 互斥 view / 显式 Apply / 可见 Inspect 仍按已合入契约。

**已合入授权（Accounts + 壳层，#1292）**：账号目录允许总数并入标题、筛选区响应式同行、明确账户/登录状态、未命名客户回退、窄操作列与文字详情链、边界说明收进标题帮助、搜索 debounce+Enter、
降级蓝「搜索」、清除筛选用文字链、表框同义标题 sr-only；workspace tab 允许上移顶栏（见 §2.1）。

**本会话新增授权（§2.2）**：允许下一轮 UI 按 §2.2 实现顺序改订阅、覆盖、标题去重与商业 freeze note；不因此重开 support #1223 全量视觉提案，也不冒称旧 closed PR heads 已合入。
本文档 PR 合入只更新契约，不交付 frontend；UI 变更须硬刷自检对照 Spec 后再请操作者点头合入。

旧 #1215 的逐批点头流程不替代操作者当前授权；是否可自动合入按会话有效授权
及现行 review/CI 规则执行。

## 4. 证据与后续验收

按 [M4 标准](m4-preview-ai-development-standard-v1.md) 核对源码、编译产物、
`source_revision` 与运行身份；bind-mount/同步成功不能单独证明镜像或生产已对齐。
local、CI、M4 candidate、merged、M4 accepted、production、human evidence 分别报告。

历史 Admin Quiet 审计的 130-test 选集记录为 125 PASS / 5 截图 FAIL；
没有同基线比较时不能认定为旧基线问题或候选回归。后续 15-spec/121-test
选集范围不同，不能据此抹掉五项失败或拼成全量 green。它们仍需在对应范围核实，
不得借文档结案自动更新截图、放宽断言或跳过用例。

完整 master 重扫继续按 [Phase 2–3 follow-on](engineering/phase-2-3-follow-on-v1.md)
单独验收；合入、CI 或 M4 通过均不等于生产部署或真实使用验收完成。
