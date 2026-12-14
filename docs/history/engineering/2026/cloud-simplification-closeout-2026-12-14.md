# Cloud 复杂度治理：阶段收尾与复盘（2026-12-14）

状态：历史记录，不是新重构计划、产品验收或生产授权。基线为截至本轮收尾的代码版本 `ab2e34be`。

## 审计项对账

| 原审计项 | 已落地 | 剩余事项及重启条件 |
| --- | --- | --- |
| 无调用方的前端脚手架 | [#1503](https://github.com/npcink/npcink-ai-cloud/pull/1503) 移除未使用的监控、错误跟踪、重试 Hook、空态组件和聚合导出；保留仍被使用的骨架屏实现。 | 不是全站无引用证明。后续只删已核对直接、动态和外部调用方的模块。 |
| 退役的 Portal 诊断顾问入口 | [#1500](https://github.com/npcink/npcink-ai-cloud/pull/1500) 落实旧分析入口的暂停边界与只读运行摘要；[#1502](https://github.com/npcink/npcink-ai-cloud/pull/1502) 删除诊断顾问 GET、对应前端方法和过期测试。 | 保留其他诊断与历史证据，不把一个 GET 的退役扩大成批量删接口。 |
| 商业默认值与巨型服务 | [#1504](https://github.com/npcink/npcink-ai-cloud/pull/1504) 去掉 `CommercialService` 门面里的重复默认值。 | 计费、授权、支付及 Mixin 隐式依赖没有整体拆分。只在明确的缺陷、规则重复或调用方需求出现时评估，先锁定业务行为。 |
| 数据库默认值和配置错觉 | [#1515](https://github.com/npcink/npcink-ai-cloud/pull/1515) 统一 Settings、配置投影和引擎参数的默认值。 | 普通应用 Session 仍用共享默认值；没有把 Settings 覆盖接入普通 Session。若出现实际调参需求，先明确可调入口和生效范围，再选接入或移除，不能宣称 #1515 已使覆盖生效。历史供应商开关也尚未逐项核对。 |
| Runtime 重复生命周期 | [#1516](https://github.com/npcink/npcink-ai-cloud/pull/1516) 合并网页搜索和图片来源的站点校验、幂等、商业授权、run/用量证据和提交；保留各自契约、策略、估算与执行。 | 没有迁移其他能力，也没引入新调度框架。只有能证明事务与故障语义相同，且确实减少重复时，才考虑下一条路径。 |
| Portal 与 Service 大路由 | [#1505](https://github.com/npcink/npcink-ai-cloud/pull/1505) 移除跨路由私有辅助函数依赖。 | 大路由未按域拆完。若真实需求触发，可先评估 Portal 只读审计端点；保留权限、路由和响应契约，不顺带移动支付或写操作。 |
| 源码形状测试与工程入口 | [#1516](https://github.com/npcink/npcink-ai-cloud/pull/1516) 用行为回归守住重放、冲突、停用站点和落库，再确认两个入口通过同一生命周期；[#1506](https://github.com/npcink/npcink-ai-cloud/pull/1506)、[#1514](https://github.com/npcink/npcink-ai-cloud/pull/1514) 分别修复模型接入夹具及诊断遥测契约；`bbef3c97` 单独将 `check:changed` 确立为日常验证入口。 | 未迁移全仓源码形状测试，也未把所有命令做成统一入口。后续随改动替换锁死实现的断言，保留授权、只读与跨层依赖等有价值的静态约束。 |
| i18n、Compose 等低优先级候选 | 未做系统性清理。 | 静态无字面引用不是可删证明；先核对动态键与兼容入口。没有可复核的配置漂移或维护痛点，不为了消除重复合并 dev、M4、prod。 |

## 验证及回滚边界

- #1515：`a974dace` 合入 `master`；M4 接受该版本并通过 10 项数据库定向测试。
- #1516：`ab2e34be` 合入 `master`；本地 73 项通过，PR 受影响测试 437 项通过，6 项必需检查全过；合并后 [Cloud CI](https://github.com/npcink/npcink-ai-cloud/actions/runs/49244251399) 与 [CodeQL](https://github.com/npcink/npcink-ai-cloud/actions/runs/49244251429) 均通过。M4 以干净 `master` 标记为 `accepted`，`/health/live=200`，两条核心 API 回归及生命周期边界测试共 3 项通过。
- Cloud/WordPress 能力分工及开发环境实测见 [WordPress AI 最小闭环复盘](wordpress-ai-minimal-loop-closeout-2026-12-11.md)；后台与只读 CLI 边界见 [Admin CLI 收尾复盘](../../admin/2026/admin-cli-observability-closeout-2026-12-14.md)。这些证据不证明用户采纳、节时、付费意愿或生产运行。
- 每个已合入切口均可按其 PR 独立回查；需要回滚时优先走独立 revert 并重跑相应门禁，不直接改 M4 或生产。收尾文档不改变运行时，无需再次同步 M4。

## 下次怎么做

1. **先查调用方，再删或搬。** 没有业务消费的代码才可能直接删；兼容、写幂等、计费、权限和审计不因代码长而削减。
2. **重复规则只保留一个来源；明确谁真正使用它。** 默认值去重解决漂移，并不等于把配置接入实际消费者。验证时沿配置、调用和效果走一遍。
3. **先固定外部行为，再抽共性。** 优先保护权限、冲突码、事务顺序和计量，不通过扩大抽象来消除表面重复。不为省几行复制代码跨越不同生命周期。
4. **只在有交付成本的地方继续。** 先验证官方 WordPress 编辑路径的真实采用和耗时；下一轮重构要说明能减少哪处重复修改、故障或排查成本。
5. **合并、运行验证、工作区清理分开。** Squash 后用整树等同或任务补丁等同确认交付，不凭分支名、锁龄或旧 `origin/*` 推断。权限不明、未提交成果及独有证据先保留，不碰主检出；运行验收和生产授权始终分开。

通用规则以现行 [结构整改规范](../../../structural-remediation-delivery-standard-v1.md)、[仓库清理规范](../../../repository-hygiene-and-documentation-lifecycle-standard-v1.md)、[工作树生命周期](../../../single-session-worktree-lifecycle-v1.md) 和 [验证命令](../../../engineering/verification-commands.md) 为准。本页不新增门禁。

## 后续独立记录

- [Cloud API 商业服务构造入口收敛（2026-12-14）](cloud-commercial-service-factory-convergence-2026-12-14.md)
  — 三处重复工厂的本地简化、调用方、保留行为与验证边界；不改变上文的合并或环境证据。
