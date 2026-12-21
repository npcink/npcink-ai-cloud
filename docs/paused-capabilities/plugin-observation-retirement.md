# V18 · 插件观测独立看板退役决策（2026-12-21）

先记录决策，再移除实现。基线 `48e00a00`，范围是 Cloud Admin，不是关闭站点监测。历史设计和截图不是恢复需求。后续 AI 先读本文，再用 `git show 48e00a00:路径` 查原实现。不要从旧验收文档重新生成看板。

## 原实现与移除理由

- Toolkit、Governance、Adapter 的事件经 Addon `class-cloud-observability-collector.php` 按授权缓冲，签名 POST `/v1/observability/plugin-events`。Cloud `app/domain/observability/plugin_events.py` 校验元数据、去重、按接收时间留存。一条运行可能对应多条事件，也可能只有插件错误没有运行。没有上报不能推断成功或失败。
- `frontend/src/app/admin/plugin-observability/page.tsx` 曾调用 `GET /internal/admin/v1/plugin-observability`。`get_admin_summary` 按站点、插件、活动/状态、测试范围和窗口做跨站聚合，计算错误排行、时序、缺失提示、分数、摘要及最近活动。与已有插件记录重复取数；跨站排名不对应日常必须执行的动作，临时分析交给本地 AI。移除页面、专属查询和代理许可，不把图表搬进抽屉。旧书签仅转到记录。
- 人工工作流通过 `POST /internal/admin/v1/plugin-observability/attention-state` 按异常代码、站点、插件、事件种类和错误码生成的键确认、静音、解决、清除，要求内部授权和幂等。仅影响 Cloud 展示，不修复站点。站点摘要曾回读状态，门户 `site_monitoring_overview.py` 跳过相同键的静音和已解决项。取消处置和状态回读，按当前窗口重新判断；以前被遮住的提示可能重现，不代表新增故障。旧状态表和迁移原样留存，不清库、不重放、不把写权限给 CLI。站点签名摘要保留原字段形状，当前提醒均 active，人工计数为零。

## 替代入口与不可删边界

- 人工看 `/admin/usage-statistics?group=plugins`。`GET /internal/admin/v1/plugin-observability/history` 走 `plugin_event_history.py`，按站点、时段和范围查分组或分页快照。保留全部、业务、技术验证区分，异常、加载失败、空样本分开。既有短窗口和插件过滤不能默默放宽。只将同站点运行关联到明细。
- 只读 CLI `diagnostics events --dataset plugins` 通过 `cli_events.py` 取版本、状态、延迟、错误码、接收时间及可关联运行，不提供原文、网址或处置权限。保留门户站点隔离、反馈状态投影、站点签名摘要 `GET /v1/observability/plugin-summary` 和独立 Agent 反馈。站点接口与跨仓生产者另审，不因管理 GET 退役顺带删除。
- `ops_cadence.py` 的插件任务按接收时间清过期事件（默认 180 天），不是生成看板；配置间隔还用于知识库清理。禁止删除授权、隐私校验、去重、费用或留存机制。

## 复验与重开条件

验收旧管理 GET/POST 均不可达且代理拒绝，历史仍需授权；旧链接、全量/测试切换、窄 PC、翻页及失败重试；带旧静音状态的同键异常仍可见，门户不得跨站。回退只反转对应实现提交，先评估旧处置重新生效影响。只有真实重复故障无法由记录和 CLI 判断，且有明确处置责任人、授权、到期和再次发生规则时才评估最小补充，不恢复整套模块。
