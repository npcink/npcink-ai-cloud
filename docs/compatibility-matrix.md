# 最低配兼容表（内测）

Status: active documentation sole source of truth for recommended Cloud ↔ Addon ↔ Toolbox floors during the closed beta. **Docs only** — no runtime hard reject and no dual-phase gate.

## 决策摘要

- **一人开发、用户少**：不做运行时硬拒 / 双阶段版本门禁。
- **兼容**：以本表为单一真相源；发版手改一行；契约字符串精确匹配仍是唯一硬门。
- **排障**：从 Cloud / 门户往下，优先 `run_id`；勿用 Toolbox / Addon 本地可读 trace 直接搜 Cloud。
- **边界**：Toolbox = 能力库；ai-cloud = 编排 / 门户；Addon = 站内插件。
- **契约变更默认**：旧契约保留约 **3 个 Cloud 小版本**（约 3–6 周）——期间提示升级但功能正常，到期硬切停旧；**不做长期双契约**。
- **联调环境（Cloud）**：`18010` → 119 dxy Rootless Docker；M4 已退役，[119 小模型](119-model-retirement.md)只作隔离连通性验证。Cloud 源码用 [dev119:sync](119-development-migration-v1.md) 查看同步计划。
- **联调环境（Addon / Toolbox）**：不进 M4；本机 Local `magick-ai` 插件目录 symlink → gitee 仓。
- **联调方式**：开本机隧道 + magick-ai Base URL 指 `127.0.0.1:18010`；纯 PHP 改动默认不触发 Cloud 重建。
- **完善时机**：有真实痛再补；避免提前设计。
- **Phase 2–3 backlog（Cloud）**：master e2e 债 / orphan running 清理 / Portal 502·busy 文案；生产仍需人类授权。见 [phase-2-3-follow-on-v1.md](engineering/phase-2-3-follow-on-v1.md)。

## 119 知识库预算联调（2026-12-22，非发布下限）

Cloud 0097、API `a5da123c`、前端 `710a4b40` ↔ Addon `4268660`（运行文件同 `e289f3c`）。标准会员媒体容量的 `limit_source=per_site` 表示按站点保护，不能将账户限额 0 显示为无限；合同原值保留。只在预算暂停时允许管理员明确 `admin_continue`，容量暂停不放行。Toolbox 无新增要求。见[验证与回退](engineering/site-knowledge-budget-plan.md)。

## 规则（必读）

1. **内测阶段仅文档。** 本表记录推荐最低配与发版顺序备注；不实现、也不授权实现运行时硬拒、双阶段门禁或 `minimum_supported_connector_version`。
2. **契约字符串精确匹配仍是唯一硬门。** Cloud 与 Addon 对 `contract_version`（及同类身份字段）做精确字符串匹配；不匹配即结构化拒绝。版本号推荐不能替代契约匹配。
3. **发版必须改本表一行。** 每次 Cloud / Addon / Toolbox 联合发版（或任一仓改动活跃契约名、推荐地板），在本表**新增或更新一行**，并填写当日日期与 Cloud 发布标识（SHA 或 tag）。
4. **与 ADR-053 的关系。** [ADR-053](decisions/053-defer-bounded-contract-compatibility-until-public-ecosystem-distribution.md) 接受在公开分发前保持 `ONE_ACTIVE_CONTRACT_VERSION`，并预宣告触发后才引入有界兼容窗口与 `minimum_supported_connector_version`。本表是**文档先行**的操作台账：触发条件未满足前，不引入该机制；本表不改变 ADR-053 的决策。

## 兼容表

| Cloud 发布标识(SHA/tag) | 活跃契约名 | 推荐 Addon≥ | 推荐 Toolbox≥ | WP 地板 | 发布顺序备注 | 更新日期 |
| --- | --- | --- | --- | --- | --- | --- |
| `codex/profile-contract-replacement`（开发候选，未发布） | WordPress AI 统一运行边界：`cloud.text-runtime` / `cloud.vision-runtime`；文本候选来源 `cloud.text-model-source`；旧 profile 不再存在；任务由 `task` 表达 | 同分支 Addon 替换候选 | 同分支 Toolbox 替换候选 | WP ≥ 7.0 | Cloud → Addon → Toolbox；内部开发无真实用户，一次性替换，不保留别名；本行不表示合并、119、生产或人工验收。 | 2027-01-01 |
| PR #1676（`b94855ca`，已合入）；`codex/native-zilliz-runtime`（生产装配候选，未部署） | 现有 WordPress / Runtime / Site Knowledge 契约不变；向量实现切换为 `zilliz_cloud`，开发连接 Docker Milvus、生产目标 Zilliz Cloud | **0.4.4** | **0.6.0** | **WP ≥ 7.0** | Cloud 内部实现变更；Addon/Toolbox 无需升级。PostgreSQL 保留内容、权限、版本、撤回和可恢复向量事实；不自动回退、不长期双写、不隐式降级。候选、主线合并、119 accepted、生产和人工验收分别记账。 | 2026-12-30 |
| `codex/review-ownership-1223`（开发候选，非发布） | `article_review_cloud_request.v2` / `article_review_cloud_result.v2` | v2 签名端 | v2 提示与证据消费端 | WP ≥ 7.0 | 内部无用户，审阅单独硬切 Cloud → Addon → Toolbox；错版只停远程审阅，本地检查继续。见[职责归档](engineering/runtime-simplification.md)。 | 2026-12-23 |
| Cloud #1443 / `620e65b7`（master 已合入、M4 accepted；非生产） | 现行 WordPress / Runtime 契约不变；仅 Admin 能力验证超时语义和精确代理等待；无替换 | **0.4.4** | **0.6.0** | **WP ≥ 7.0** | **Cloud** 独立集成；Addon/Toolbox 无需升级，保留 WordPress 写权和付费显式重试。见[专项验收与退休回执](history/engineering/2026/capability-probe-timeout-acceptance-2026-11-19.md)；不是 M4 全页面或生产通过。 | 2026-11-19 |
| Cloud #1438 / `637a6524`、#1440 / `1d0887a1`；Addon #361 / `077f8c8c`、#360 / `e8fca93b`（各自 master 已合入，非生产） | 摘要、翻译既有契约不变；标题草稿字段向后兼容；同站点签名只读 `GET /v1/runs/by-idempotency/{key}`；图片编辑 `wp-ai.image-editing` + `image.edit.v1` | **0.4.4**；须含相应合并源码，版本号不证明包含 | **0.6.0**；预算与翻译须含 Toolbox [#411](https://github.com/npcink/npcink-workflow-toolbox/pull/411) / `201ea51f` 和 [#412](https://github.com/npcink/npcink-workflow-toolbox/pull/412) / `73d9caf6` | **WP ≥ 7.0**；AI 1.5.0 本机四份补丁独立维护 | **Cloud → Addon → Toolbox**。Cloud M4 `ebad39c7` 已接受；本机 Addon 模拟回归和已安装图片输入校验通过。跨环境的回执、工单和图片采纳仍需配套验收。见[交接记录](history/engineering/2026/wordpress-translation-and-feature-followthrough-2026-11-18.md#2026-11-20-跨仓收尾)。 | 2026-11-20 |
| Cloud / Addon 编辑器首批修复 candidate（未合入、非生产） | `wordpress_operation.v1` additive optional `request.rewrite_action=shorten/expand/rephrase`；AI 1.5 摘要保留原始 source message；title JSON 仅作传输封装 | **0.4.4**；须含本轮 action 与 AI 1.5 excerpt projection 源码 | **0.6.0**；本轮无需改动 | **WP ≥ 7.0**；本轮 Local AI 1.5.0 | **Cloud → Addon**；旧 caller 不传 action 兼容，旧 Cloud 虽接受额外字段但仍可能含等长冲突指令，须配套升级才能宣称修复。只完成本地确定性与真实 WP / fake HTTP 证据；M4、模型质量及生产未验。见[首批审计](history/engineering/2026/wordpress-editor-feature-audit-2026-11-17.md)。 | 2026-11-17 |
| Cloud / Addon / Toolbox 文本预算落实 candidate（未合入、非生产） | 现行契约名不变；全文转换动态输出预算，问答 2,000 字符，编辑上下文 50k / 选区 12k，排版 50k 字符且 256 KiB 输入 / 512 KiB 输出 | **0.4.4**；需本轮终止原因提示与排版 guards 源码 | **0.6.0**；需 `codex/editor-text-budgets` 源码，版本号不证明包含 | **WP ≥ 7.0** | **Cloud → Addon → Toolbox**；较新发送端配旧 Cloud 可能被旧限制拒绝。保留短建议与暂停边界；见[落实契约与证据](wordpress-text-budget-followthrough-2026-11-17.md)。旧的 12k 输出独立裁剪与 Toolbox 未整改结论属于前一审计检查点。 | 2026-11-17 |
| Cloud / Addon 同类限制审计 candidate（未合入、非生产） | 现行文本/图片/文章检查契约名不变；Unicode 字符限制与 UTF-8 caller bytes 对齐；输出上限独立保留 12,000 字符 | **0.4.4**；需本轮 Unicode 传输/裁剪修复源码 | **0.6.0**；本轮仅源码审计，未改 Toolbox | **WP ≥ 7.0** | Cloud 输出常量拆分；Addon 图片 64 KiB、其他文字 128 KiB，字符/模型预算不变。问答 2,000 字节等待后续消费者验证，见[限制审计](wordpress-input-limit-audit-2026-11-17.md)。 | 2026-11-17 |
| Cloud 翻译语言定向修复（2026-11-18 source candidate，非生产） | `wordpress_operation.v1` 不变；翻译不再追加源中文输出兜底 | **0.4.4**，现有 target_language 投影保留 | **0.6.0** | **WP ≥ 7.0** | **Cloud** 修复；旧 system-only 目标语言保留，其余任务语言行为不变；见[后续记录](history/engineering/2026/wordpress-translation-and-feature-followthrough-2026-11-18.md)。 | 2026-11-18 |
| Cloud `codex/support-ticket-prefill` 50k text candidate（未合入、非生产） | `wordpress_operation.v1` / `cloud_connector_runtime.v1` 不变；source_text 上限扩大至 50,000 字符 | **0.4.4**；需本轮 50k / UTF-8 JSON transport 源码，版本号本身不证明包含 | **0.6.0**；Ability 输入原样保留 | **WP ≥ 7.0** | **Cloud → Addon**；先放宽 Cloud 再更新发送端，旧输入兼容；指令 12,000、图片、输出及 60 秒超时不变，模型容量另验。见[长文输入契约](wordpress-text-input-limits-v1.md)。 | 2026-11-17 |
| Cloud `codex/support-ticket-prefill` source candidate（未合入、非生产） | additive signed `GET /v1/runs/by-idempotency/{key}`；既有 run detail / `site_knowledge_sync.v1` 不变 | **0.4.4**；须包含回执 CAS/查询恢复源码，版本号不证明包含 | **0.6.0** | **WP ≥ 7.0** | **Cloud → Addon**；只读回执查询不执行任务；未知/运行中旧 writer 继续保护。见 [回执恢复契约](site-knowledge-runtime-contract-v1.md#dispatch-receipt-recovery-2026-11-16-candidate)。 | 2026-11-16 |
| Cloud `6ef9e100b62ce591855c15d5eb3db56b922f2cce`（维护前后端已部署并复验） | 活跃 WordPress / Runtime / Site Knowledge 契约不变；无新增替换或业务配置 | **0.4.4**；device 使用含 #357 / `f5dbf29c` 的源码包，版本号本身不证明包含 inactive 检查恢复修复 | **0.6.0** | **WP ≥ 7.0** | [Deploy 43171431374](https://github.com/npcink/npcink-ai-cloud/actions/runs/43171431374)成功；精确 installed source、worker 心跳、健康及锁清除通过；device 详细检查就绪，Portal 取消/关闭及人工 Escape 焦点通过。未重复付费编辑验收，完整 formal smoke 未运行。见[生产回执](history/production/2026/connection-maintenance-release-2026-11-12.md)。 | 2026-11-12 |
| Cloud master `8a7a2a067e7b0eb12682699944e26e4e2af74f8a`（维护发布准备；未晋级、未部署） | 活跃 WordPress / Runtime / Site Knowledge 契约不变；统计读取、worker连接获取重试、Redis清理及重命名焦点修复；无替换或新增业务配置 | **0.4.4**；inactive详细检查提示的配套修复另在Addon集成，不构成Cloud硬依赖 | **0.6.0** | **WP ≥ 7.0** | 应用修复已CI/M4接受；取证工具按runtime none交付。历史分支冲突须经现有reviewed-tree integration工具构造精确候选；具名生产晋级、部署和前端复验仍分开。见[后继收尾](history/engineering/2026/connection-maintenance-release-closeout-2026-11-12.md)。 | 2026-11-12 |
| Cloud `35bb9908e262b1e1c2be3938bdfa9bc5a1daba77`（摘要后端已安装；清理恢复与草稿补验完成） | 现行 WordPress / Runtime / Site Knowledge 契约不变；仅 #1413 默认非推理修复，无替换或业务配置变更 | **0.4.4** | **0.6.0** | **WP ≥ 7.0** | **Cloud** 独立后端发布，保留前端；[Deploy42997960375](https://github.com/npcink/npcink-ai-cloud/actions/runs/42997960375)在激活后因Redis回退标签清理失败，原run保持failure；#1421经独立授权cleanup-only恢复，七服务应运行身份、健康及锁清除通过。零模型连接认证、真实草稿post_excerpt/首段改写各一次及数据库回读通过（共9积分）。默认完整formal smoke未运行；#1420前端修复未包含。各项状态见[接续台账§5.1](history/engineering/2026/activation-flow-closeout-and-lessons-2026-11-11.md#51-接回执行更新2026-11-11)。 | 2026-11-11 |
| Cloud `15ae3f4efc7bf41f3ab42b6b71b9458a16a3b90c`（激活流程生产已安装；业务验收另验） | 现行 WordPress / Runtime / Site Knowledge 契约不变；#1407 显式连接/激活、#1408 焦点恢复；无新增替换或运行配置变更 | **0.4.4**；新返回/未激活恢复流程须含 Addon #350 / `1c8f5207` 或后继源码，版本号本身不证明已包含 | **0.6.0** | **WP ≥ 7.0** | **Cloud → Addon**；旧客户端交换契约兼容。应用源码冻结 `8fe0b88a`，不含摘要修复 #1413；生产扫描规则已恢复，仅精确过滤已审查误报。[Deploy Production #54](https://github.com/npcink/npcink-ai-cloud/actions/runs/42977066716)成功，精确安装与七服务/公网健康已核验；客户插件更新与真实绑定/激活/返回验收另验。见[发布回执](history/production/2026/activation-flow-release-2026-11-11.md)。 | 2026-11-11 |
| Cloud `ce3c032d`（摘要修复应用源码候选，基于 `8fe0b88a`；未生产发布） | 现行 WordPress / Runtime / Site Knowledge 契约不变；含 #1407 显式连接/激活与 #1408 焦点恢复，无替换 | **0.4.4**；显式未激活恢复入口须含 Addon #350 或后继源码，版本号本身不证明已包含 | **0.6.0** | **WP ≥ 7.0** | **Cloud → Addon**；旧客户端交换契约兼容。DeepSeek 原生标题/文章摘要默认非推理，保留显式推理配置及原输出预算；不改变 WordPress 审阅/保存权、费用或冻结范围。候选、合并、M4 accepted、生产与真实编辑复验分别记账。 | 2026-11-11 |
| Cloud `7d05ce20ee717e581071634c42219a02a306d752`（Portal 两批修复的应用源码候选；含已合入 #1401，非生产） | 现行 WordPress / Runtime / Site Knowledge 契约不变；无替换 | **0.4.4** | **0.6.0** | **WP ≥ 7.0** | **Cloud** 独立发布；确认框明确对象和后果，未激活/无观测中性但真实错误保留；知识检索/更新失败不被空态或已有页面掩盖，失败尝试时间不冒充成功更新时间。Addon/Toolbox 无需升级；合并、M4 accepted 与生产另验。见[知识区修复及前轮接续](history/portal/2026/portal-knowledge-state-correction-2026-11-10.md)。 | 2026-11-10 |
| Cloud #1400 / `9f7fe0916499`（master 已合入、M4 accepted；非生产） | `site_knowledge_status.v1` additive `media_source_page`；既有 typed delete/presence 不变 | **0.4.4**；须含 Addon #347 / `a55ca329` 或后继源码，版本号不证明已包含 | **0.6.0**（通用 refresh guard 不变） | **WP ≥ 7.0** | **Cloud → Addon**；WordPress SQL 确认缺失后自动撤回。开发站 69 条失效 media 已由定时回调删除，2 条有效 media 和全部非 media 行摘要不变，删除模型调用为零。历史 writer 人工终止不构成执行结束证据，撤回意图仍 pending；未执行生产。见[分页契约](site-knowledge-runtime-contract-v1.md#bounded-media-identity-reconciliation-2026-11-10-candidate)和[跨仓回执](https://github.com/npcink/npcink-workflow-toolbox/blob/master/docs/maintenance-acceptance-2026-11-10.md#media-source-repair-and-historical-writer-limit)。 | 2026-11-10 |
| Cloud `codex/text-ai-routing-20261110` candidate（未合入、非生产） | `text.ai` 候选与 revision 跟随 `wp-ai.editorial`；Admin 只读投影 additive source/status；公开 runtime envelope 不变 | **0.4.4** | **0.6.0** | **WP ≥ 7.0** | 修复已配置新模型但通用文本仍绑旧模型；空配置及供应商禁用继续失败关闭，无新增模型设置或 WordPress 写入。 | 2026-11-10 |
| Cloud `codex/portal-status-correction`（Portal 修复候选；非生产） | 现行 WordPress / Runtime 契约不变；无替换 | **0.4.4** | **0.6.0** | **WP ≥ 7.0** | **Cloud** 独立发布；站点满额不报现有服务故障，未激活中性显示，账户容量与用户可见列表分范围说明；历史归属/权限不变。见[修复回执](history/portal/2026/portal-capacity-status-correction-2026-11-10.md)。 | 2026-11-10 |
| Cloud #1393 / `86be17ed14da`（替换主机已部署；人工目标验收待完成） | `wordpress_operation.v1`; `cloud_connector_runtime.v1`; `ai_task_contract.v1` 不变；原权威 PG18 / `20261103_0092` | **0.4.4** | **0.6.0** | **WP ≥ 7.0** | **Cloud** 独立发布；公网 RDS 保留原证书主机名与 CA，原生 `verify-full` 通过；七服务、内部就绪及公网检查通过，保留规则已实际执行、日志轮转已生效。未做登录提交、付费/签名业务 smoke 或人工目标 finalize。见[发布记录](history/production/2026/replacement-host-release-2026-11-10.md)。 | 2026-11-10 |
| Cloud #1385 / `82311b02` 公网 RDS 支持（master 已合入、M4 accepted；非生产） | `wordpress_operation.v1`; `cloud_connector_runtime.v1`; `ai_task_contract.v1` 不变；已有安装可由受保护配置选择公网传输，仍校验原证书主机名及 CA | **0.4.4** | **0.6.0** | **WP ≥ 7.0** | **Cloud** 独立发布；Setup 仍只支持私网首次安装，不新增替换。需正式 AMD64 包、新鲜扫描、替换主机恢复及精确镜像原生 TLS/schema 验证。保留原权威 RDS 与全部运行密钥；工作站隧道和 M4 结果不等于新机生产验收。见[公网传输契约](public-rds-transport-v1.md)。 | 2026-11-09 |
| Cloud `codex/production-sqlite-runtime-20261105` candidate（非生产） | `wordpress_operation.v1`; `cloud_connector_runtime.v1`; `ai_task_contract.v1` 不变；仅生产 Python 镜像排除 SQLite，保留 PostgreSQL 及开发 SQLite | **0.4.4** | **0.6.0** | **WP ≥ 7.0** | 无替换或 WordPress 契约变化；需精确镜像构建、启动/DBAPI smoke 和新鲜安全扫描。旧证书暂缓绑定原冻结树，不适用于本镜像修复；生产和服务器目标另验。 | 2026-11-05 |
| Cloud 本次保留规则续期演练例外（工具候选；待发布） | 现行应用契约不变；冻结 #1368 / #1369，无新增替换 | **0.4.4** | **0.6.0** | **WP ≥ 7.0** | **Cloud** 独立发布；仅本次暂缓证书续期演练，新建单次claim，旧claim不复用；线上TLS、精确镜像、回滚及健康门禁保留。2026-11-05 12:00北京时间到期，实际上线另记。见[限时契约](certificate-maintenance-exception-2026-11-04.md)。 | 2026-11-04 |
| Cloud #1368 / `80620142` 运维保留规则（master 已合入；待生产发布） | 现行应用契约不变；无新增替换 | **0.4.4** | **0.6.0** | **WP ≥ 7.0** | **Cloud** 独立发布；健康历史至少30天、成功Worker心跳至少90天，每小时分批清理并保留最后状态；容器日志3×20MiB。系统日志限额及一次性历史清理已实施，自动数据库保留和容器轮转须以实际部署回执为准。见[保留维护规则](production-retention-maintenance-v1.md)。 | 2026-11-04 |
| Cloud `codex/certificate-maintenance-exception-20261104`（发布工具候选；非生产） | 现行应用契约不变 | **0.4.4** | **0.6.0** | **WP ≥ 7.0** | 冻结 #1365 应用树；仅本次证书维护例外，2026-11-05 12:00 北京时间到期；完整 TLS/镜像/数据库门禁和最终部署授权仍必需。见[限时契约](certificate-maintenance-exception-2026-11-04.md)。 | 2026-11-04 |
| Cloud #1365 / `a556b689` 镜像候选（非生产；最终晋级 SHA 另记） | `cloud_connector_runtime.v1` / `ai_task_contract.v1` / `site_knowledge_sync.v1` 保留现行契约；既有 knowledge evidence 增量要求沿用下列对应行 | **0.4.4**；相关全文投递/撤回需 #336/#337 或后继源码，版本号本身不证明包含 | **0.6.0**；本站内容问答需 #344 或后继源码 | **WP ≥ 7.0** | **Cloud → Addon → Toolbox**；生产实际基线 `b8cc6049`、替换 0087→0092，须先完成精确镜像/数据库门禁及生产授权。新通知/诊断页不改变 WordPress 写权或启用暂停功能。见[发布准备](history/production/2026/release-preparation-2026-11-03.md)。 | 2026-11-03 |
| Cloud `codex/article-review-language` development candidate（未合入、非生产） | `article_review_cloud_request.v1` / `article_review_cloud_result.v1`，仅 `checks=[language]` | 待固定 review facade 源码；现有版本号不代表已接通 | 待只读报告 consumer 源码；#346 仅消费契约草案 | **WP ≥ 7.0**（后续联合链路） | **Cloud → Addon → Toolbox**；当前仅后端候选，原文引文逐字验证，作者人工修改；逻辑/内容风险未启用。见 [语言检查契约](article-review-language-runtime-v1.md)。 | 2026-10-30 |
| Cloud `codex/vision-timeout-20261030` `7e2229a8`（未合入开发候选） | `image_context_evidence.v1` unchanged；开发loopback显式延长识图等待 | **0.4.4**；需原会话本地Addon timeout候选或后继源码，版本号本身不证明包含 | **0.6.0** | **WP ≥ 7.0** | **Cloud → Addon → Toolbox**。原会话记录180秒预算下原尺寸单图32.390秒、双图63.303秒成功，预览图/OCR亦有通过样例；临时代理覆盖持久化和源码集成仍归该候选，生产/default预算不变，不等于clean-master或生产接受。见[结果与来源](content-evidence-loop-v1.md#reconciled-development-results-and-acceptance-ownership--2026-10-31)。 | 2026-10-31 |
| Cloud #1317/#1322/#1323 `fe283b66`（M4 accepted；非生产） | `site_knowledge_delivery_evidence.v1` additive `wordpress_public_text_bytes.v2`（48,000 bytes）；`ai_task_contract.v1` additive `site_knowledge_evidence` / `site_factual_evidence`；`grounded_answer_evidence.v1` | **0.4.4**；需 Addon #336 全文投递及 #337 `cc312720` 重复撤回修复或后继源码，版本号本身不证明包含 | **0.6.0**；本站内容问答需 Toolbox #344 或后继源码；Ability `npcink-toolbox/answer-site-content` | **WP ≥ 7.0** | **Cloud → Addon → Toolbox**。开发问答、引用、撤回及 PC 浏览器通过；2 张原图通过 4096D 像素检索，单图理解通过；历史30秒原图超时已有识图候选的开发成功记录（未合入）。69 张旧图按[2026-10-31 决定](content-evidence-loop-v1.md#accepted-legacy-image-limitation--2026-10-31)保持 metadata-only，恢复待办关闭，不计像素成功。生产、正式安装包、代表性准确率与自然采用另验；见[真实验收回执](content-evidence-loop-v1.md#actual-answer-and-image-acceptance--2026-10-30)。 | 2026-10-31 |
| Cloud `codex/media-pixel-refresh-20261029` candidate（非生产） | `site_knowledge_sync.v1` 不变；同空间 metadata-only 旧图片补齐原图后仍重建像素向量 | **0.4.4** | **0.6.0** | **WP ≥ 7.0** | #1310 的窄恢复修复；不增加端点、供应商或数据库。 | 2026-10-29 |
| Cloud #1310 `7daca608` 已合入（非生产） | `site_knowledge_sync.v1` additive `media_items[].source_artifact_id`；本地 4096D 图文同空间，Admin additive `runtime` 只读投影 | **0.4.4**；artifact 可选，旧公开 HTTPS producer 保留 | **0.6.0** | **WP ≥ 7.0** | Cloud 源码 → 小批量真实验证 → 开发索引重建与同供应商切换；生产配置及发布不变。 | 2026-10-29 |
| Cloud `codex/site-knowledge-refresh-safety` candidate（未合入、非生产） | `site_knowledge_sync.v1` additive `withdrawn_post_ids` / `withdrawn_comment_ids`；refresh 漏传保留旧索引 | **0.4.4**；需配套 explicit-withdrawal 源码，版本号本身不证明包含 | **0.6.0** | **WP ≥ 7.0** | 本次例外 **Addon → Cloud**：先替换明确撤回 producer，再启用 preserve-on-omission；其它 producer 同样替换；显式 delete/rebuild 保留。见 [刷新安全契约](site-knowledge-runtime-contract-v1.md#refresh-safety-and-explicit-withdrawal-2026-10-28-candidate)。 | 2026-10-28 |
| Cloud `codex/wordpress-schema-validation-closeout-20261026` candidate（未合入、非生产） | `wordpress_operation.v1`; `cloud_connector_runtime.v1`; `ai_task_contract.v1` 不变；title property enum/长度及JSON数值边界校验修复 | **0.4.4** | **0.6.0** | **WP ≥ 7.0** | Cloud返回校验修复；title-only投影与WordPress schema/写权不变；不构成Provider-native schema能力证明。见 [合同说明](ai-task-runtime-contract-v1.md#bounded-schema-validation-for-connector-results)。 | 2026-10-26 |
| Cloud #1280/#1281 开发集成 `7390fa0532b3d14de8355b1d6cdea92c5f544d35`（M4 accepted；非生产发布） | `site_knowledge_sync.v1`; `site_knowledge_status.v1` additive `source_items` / `source_presence`；pure `media_items` refresh 无需 `post_ids`，同内容 unchanged、变更精确替换旧 SQL/vector chunks | **0.4.4**；typed CAS/producer/UI 源码需 #331 `1b2d305a` 或后继（#332 `4641ec12`为补测；版本号本身不证明含该源码） | **0.6.0**（不放宽通用 refresh guard） | **WP ≥ 7.0** | **Cloud → Addon**；文本/图片原生排除/恢复已交付，Portal仅只读；保留legacy、mixed/rebuild既有边界，SQL/vector无跨库原子承诺。Cloud M4与Addon合入/CI分别记录；未证明正式安装包、生产或自然采用。见 [runtime contract](site-knowledge-runtime-contract-v1.md#bounded-typed-deletion-and-storage-presence)及[交付记录](history/engineering/2026/portal-self-service-and-knowledge-delivery-2026-10-26.md)。 | 2026-10-26 |
| `c1278c11` (`c1278c11ea2e73cd6a89ba70ea8bee013b46bc67`, `origin/master` @ 2026-10-20) | `wordpress_operation.v1`; `cloud_connector_runtime.v1`; `ai_task_contract.v1` | **0.4.4** | **0.6.0** | **WP ≥ 7.0**（取 Addon 地板；Toolbox readme 为 6.9，联合部署以 Addon 为准） | 内测推荐顺序：**Cloud → Addon → Toolbox**。契约不匹配仍失败；本行不构成运行时版本硬门。 | 2026-10-20 |

### 示例行来源（可核查）

| 字段 | 来源 |
| --- | --- |
| Cloud SHA | `origin/master` @ `c1278c11ea2e73cd6a89ba70ea8bee013b46bc67`（2026-10-20 fetch） |
| `wordpress_operation.v1` / `ai_task_contract.v1` | Cloud `app/domain/wordpress_ai_connector/contracts.py`（`WORDPRESS_OPERATION_CONTRACT` / `AI_TASK_CONTRACT`）；ADR-053 亦列举 |
| `cloud_connector_runtime.v1` | ADR-053 Context；Addon 行为测试与请求体 `contract_version` |
| Addon ≥ 0.4.4 | Addon `readme.txt` Stable tag / `npcink-cloud-addon.php` Version `0.4.4` |
| Toolbox ≥ 0.6.0 | Toolbox `readme.txt` Stable tag `0.6.0` |
| WP ≥ 7.0 | Addon `Requires at least: 7.0`（`readme.txt` 与插件头）；联合部署地板取 Addon |

## 非目标

- 不实现 `minimum_supported_connector_version` / `minimum_supported_contract_version` / `upgrade_required` 运行时路径（见 ADR-053 触发条件）。
- 不替代各仓契约测试或 pause 对照表；pause 清单仍以 [Reversible Feature Pauses](reversible-feature-pauses-v1.md) 与 Addon/Toolbox 同名文档为准。
- 不声称生产机已加载某 SHA；本表是发版推荐台账，不是部署证明。

## 相关文档

- [ADR-053: Defer Bounded Contract Compatibility Until Public Ecosystem Distribution](decisions/053-defer-bounded-contract-compatibility-until-public-ecosystem-distribution.md)
- [Reversible Feature Pauses](reversible-feature-pauses-v1.md)
- [WordPress AI 能力兼容矩阵](wordpress-ai-capability-compatibility-matrix-v1.md)（Ability/task 投影矩阵；与本表的「发布地板」不同维）

### Article review context extension (2026-11-01 source candidate)

The existing v1 checks list expands to the ordered subset language/logic/content_risk.
Old language-only consumers remain compatible. New combined callers require the
updated Cloud, Addon guard and Toolbox consumer; older components reject the new
selection without fallback. See [bounded contract](article-review-context-runtime-v1.md).
This is not a production deployment or a new Addon version floor.

### WordPress AI standard text (source candidate)

Cloud first added `text_generation` alongside the old operation forms. The
operator approved removal of those old native forms on 2026-12-09 while there
were no external consumers of the development paths. The paired retirement
does not add a version gate or retire the explicit `ai_task_contract.v1`
used by Toolbox factual answers. Use matched source builds for development.
An old Cloud rejects `text_generation`; there is no automatic legacy
redispatch. The initial local candidate code pair was Cloud
`6879c063` and Addon `e459406`; see [the development evidence](history/engineering/2026/wordpress-ai-capability-connector-closeout-2026-12-09.md)
for the exact tested source identities. No released version floor or production
posture changed.

### WordPress AI two model groups (development only, 2026-12-11)

| Scope | Matched evidence | Integration gate |
| --- | --- | --- |
| Canonical Text (primary/optional fallback) for text and image understanding; independent Image generation chain. `text_generation` and `image_generation_request.v1` keep their identities; image editing is deferred. | WordPress 7.1.4 / AI 1.5.0, installed Addon 0.4.5 snapshot, and existing M4 Preview `628747e474ba` passed native image preview on SiliconFlow/Kolors. This is not a test of the full source candidate pair. | Use matched source in development. Before moving the unified-model candidate to a shared runtime, qualify and verify the effective Text slots in an isolated candidate environment. At this checkpoint, the two M4 short-text slots lacked composite text evidence and would be rejected by the new runtime. |

The local Addon acceptance tooling is checkpointed at `d8bd715`; it is not the
installed 0.4.5 snapshot. See [observed runtimes and verification](history/engineering/2026/wordpress-ai-shared-model-qualification-2026-12-10.md#follow-up-native-image-generation-evidence--2026-12-11).
No change to published version floors, release order, or production status.

### M4 development route checkpoint (2026-12-18)

| Cloud change | Contract | Compatibility |
| --- | --- | --- |
| PR #1554 | Existing WordPress v1; no new version floor | [M4 replay](engineering/system-simplification.md#m4-路由收敛与代码化2026-12-18) pins the shared text chain and keeps editing empty. No live provider or production acceptance implied. |

开发分支 V19：签名 GET `/v1/observability/plugin-summary` 输出切换为事实型 `magick-plugin-observability-summary-v2`，不再提供评分和分组；POST 不变。Addon `607e20e` 未见读取旧字段的产品调用。先升级 Cloud，再收窄 Addon 上报。见[兼容影响与验证](paused-capabilities/plugin-event-facts.md)。

### 开发联调候选：智能问答列表选读（非已发布下限）

Cloud markdown.v4 → Addon 验证 Toolbox usage-v7 → Toolkit 1647de2 现有公开投影。先 Cloud、再配套插件；仅新任务生效。禁止通过轮询升级旧任务。开发绑定不代表普通客户已可用。
