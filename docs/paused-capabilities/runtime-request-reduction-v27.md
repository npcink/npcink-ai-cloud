# V27–30｜一次普通文本执行：哪些读可以省

基线 `dcdbeddc`，2026-12-21。以下先记录决策，不代表已实施。使用 `tests/api/test_wordpress_ai_connector_runtime.py` 的有报价夹具，临时 SQLite、签名 TestClient 和模拟上游。在建库后监听 before_cursor_execute，只数带 FROM/UPDATE/INTO 表名的语句，不记参数。相同请求和幂等键：首次成功 90 条，换 trace/nonce 重放成功 20 条，再用相同 nonce 被拒 409 / 12 条。不是生产耗时或费用样本。

1. **V27 调用**：`routes/runtime.execute_runtime` 验签 → `runtime_service_for_request` 装配 → `RuntimeService.execute` 检查站点、幂等、路由、准入、报价和存储 → `provider_execution.execute_candidate_chain`。循环前和首次尝试前连续 `cancel_if_requested` 都刷新同一 run，中间没有外部操作。用每次尝试前的检查替代外层刷新；空链仍检查。验证首次、重试前取消及切换候选。不合并预算预留、派发前路由复核或超时判断。
2. **V28 配置**：`registry.resolve_execution_provider_adapters` 在一次装配内先为 `runtime_settings` 读全部连接，再读启用的执行来源。改用同一有序快照，禁用行仍参与清除旧投影，仅 enabled 且 execution_source/dual_source 可构建执行适配器。继续使用原解密、环境限制和覆盖顺序，失败时不重试装配读，不跨请求缓存。目录严格报错路径不变。验证查询次数、禁用后重载、密钥与角色隔离。路由和派发独立查证，不把连接启用当作模型已报价或已验证。
3. **V29 数据**：`_finalize_provider_output` 为 Connector 用量加载全量 `ProviderCallRecord`，`_build_execution_response` 再取详情。第一次仅投影 tokens_in/out，仍合计全部调用、区分无记录与零，第二次保留失败详情和状态。路由日志的状态、错误码和 run/trace 定位仍有用途，不删；不动 no_store、队列临时数据、账本、历史表及清理周期。验证多行、零值、空结果和错误响应。
4. **V30 分工**：Addon `class-cloud-wordpress-ai-text-model.php::generateTextResult` 适配 WordPress AI Client，`class-cloud-runtime-client.php::execute_wordpress_ai_connector_runtime` 负责签名调用。Toolbox 的 `assets/editor-content-support.js` 保留编辑交互；OpenClaw Adapter 的 `Rest/Upstream_Dispatch.php` 是独立的站内 REST 分发，不是普通生成的前置步骤。普通 `text_generation` 不需要 Cloud 提供标题、摘要或选区改写任务。`_build_execution_response` 已用 `run.input_json` 调 `build_analysis_result_envelope`，随后 `_apply_analysis_envelope` 仅对 openclaw 再调用一次，RunRecord 无 input_payload，第二次无新增交接字段。移除第二次包装；保留原始输出和结构化结果的写入措辞检测、脱敏、交接、本地批准标识及独立读回保护。验证两种输入及普通文本透传。Cloud 不审批、不写站点。

回退：按项恢复基线对应调用及测试，无迁移、无数据重放。仅当取消间隔出现实际工作、连接需不同一致性时点、用量新增必要证据列或出现未受保护的交接样本时，带复现重开对应项；不以新模型能力为由恢复编辑任务。

## 本地验证回填

归档 `0f600a7f` → 实现 `c42ec1eb`。相同夹具依次为 **88 / 19 / 12** 条，HTTP 200 / 200 / 409。首笔取消刷新 2 → 1、装配查询 2 → 1；重放仅省装配查询。用量读取仍是一次 SELECT，但只取两列。无耗时、存储空间或成本下降结论。

14 个测试文件 597 项通过，补充断言后重跑三个变更测试文件 92 项通过（有重叠，不累加）。覆盖重试及空链取消、连接角色和撤销、零用量与重放、no_store、结构化交接和写入措辞脱敏。Ruff、五个实现文件的 mypy 和 anti-drift 通过。跨仓仅只读核对源码，未验真实上游、PostgreSQL、119、生产或人工操作。CI 与合并状态以 PR 为准。
