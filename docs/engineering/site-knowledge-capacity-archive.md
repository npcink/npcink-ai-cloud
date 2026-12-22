# 标准套餐账户知识库容量替换前技术归档

2026-12-22，代码核对基线 Cloud `5de97784`、Addon `95f2ad4`（独立工作树）、Toolbox `5950f6d`。这是移除前记录，不是已上线说明。按[七项决定](site-knowledge-budget-plan.md)执行。

## 旧入口及依赖

1. [plan_catalog.public_runtime_limits](../../app/domain/commercial/plan_catalog.py) 将 800 篇、1,000 张写入各标准版本。[Billing](../../app/domain/commercial/mixins/_billing_mixin.py) 从版本和配置取上限，账户摘要 `resource_limits` 的 `vector_documents`、`media_images` 供 [Runtime](../../app/domain/runtime/service.py) `_resolve_site_knowledge_account_limit` 读取。通用同步在 [SiteKnowledgeService](../../app/domain/site_knowledge/service.py) 统计非媒体账户文档及媒体、检查净新增，已有单站文档/分块保护。后台图像任务 `_admit_background_media_image_capacity` 还会筛选批次，不能只改表单。
2. [原生媒体](../../app/domain/site_knowledge/native_media.py) `_capacity` 在派发前及写入时锁账户，已存在附件可更新。`_index` 检查来源及同账户，`media_index_id` 是派生站；[原生文章](../../app/domain/site_knowledge/article_embedding.py) 检查 `article_source_site`。不得按派生 ID 各自发首建资格。原生媒体 `admit_media` 只准 test/development 且 postgres_json，**不能把 Zilliz Free 账户视为这条链路的实际后端**，不绕过保护或恢复退役槽。没有读取共享库、供应商账单或实测 vCU。
3. `claim_embedding_segment` 和 `claim_media_input` 经 [ProviderBudgetService](../../app/domain/runtime/provider_budget.py) `_claim_input_tokens` 以可信上界预占，`_native_settlement` 核销；同路径还有检索。仅服务端同步能力的建索引派发可计入补贴；[商业运行计量](../../app/domain/commercial/mixins/_runtime_mixin.py) 已给同步分类，查询不可借此免费，撤回不消费模型。`FirstConnectionBonus` 是会到期的账户赠分，不可复用为不失效的建库资格。`ProviderBudgetClaim` 按日/月成对，不能将两行费用相加。
4. [Portal](../../frontend/src/lib/portal-billing-status.ts) 按旧键判断阻塞，Admin 有版本配置、账户详情和历史用量；Addon `includes/class-cloud-entitlement-summary.php` 规范化 `media_images`，缺失时为不可用，不能将账户字段静默改成单站。保留历史版本、消耗记录、非标准契约和统计键。Toolbox PHP 搜索三个旧容量键未见直接消费，不等于跨仓验收通过。
5. Addon `class-cloud-site-knowledge-change-bridge.php` 区分 `request_manual_index_operation`、自动变更和定时核对；`class-cloud-site-knowledge-runtime-bridge.php` 检查交付回执；媒体另经 `class-cloud-native-media-transport.php` 限制尺寸与授权。主动补录必须能和自动重送区分，不恢复已退役的旧全量任务。

## 替代顺序、代价及回退

账户共享图片上限无法覆盖目标 2,000 张，且同账户一站占用会挤压另一站。先约束成本及在途调用，再统一按真实站点保护图文和向量；替换所有已确认执行点后才能去掉标准套餐的旧配置。保留原有授权、批次、查询计费、共享供应商总限、数据隔离和只读历史。代价是多站总资源可能增加；不许自动提升供应商或存储额度。未覆盖的消费者先停止对应删除。

必验：同站并发及重试、同账户两站、重绑/换站/升降档、跨周期保留首建但月额重置、明确补录与自动更新、单站和全平台预算边界、未知成本、超限更新/删除、1,001–2,000 张、跨站拒绝、前端部分覆盖提示。结果另记，不把代码阅读当实测。异常时先停新增派发，按独立提交逆序回退到上述基线逻辑，不回收已写数据、不清除补贴证据；有记录时禁止破坏性降级。仅出现实际资源争抢、合同消费者或新的商业授权时重开账户共享方案。

## 实施结果（本地分支 codex/knowledge-site-budget）

独立归档 `fb4cd9e6` → 预占归属 `d0dece8f` → 标准账户执行限制替换与状态展示。Addon 独立归档 `d9d0c83` → `c42ee07`。真实计量对象是已归属的硅基流动同步日侧预占；平台按 UTC 日、自然月，站点按订阅周期，首建按原始站点 ID 终身计。消耗按回执，未知保留上界。`PlanVersion.plan_id` 判定标准三档，非标准保留明确合同上限，不占用三档首建席位，专项平台上限仍生效。重绑必须仍是相同站点 ID，不根据域名猜测迁移；跨账户不转移首建余额。

单站写前以同账户且来源匹配的主站、文章和图片索引 SQL 实际文档与分块行计数，不将这些 ID 用于检索。账户聚合键继续读历史用量；`limit=0` 代表没有账户上限，结合 `limit_source=per_site` 解释。Addon 只对已暂停的历史批次经管理员操作续送；原生图片仅提供显式宿主参数，不创建新调用方。未修改 Toolbox，不恢复已移除的同步发起方。验证与剩余事项见[实施计划回填](site-knowledge-budget-plan.md#本地实施回填)。
