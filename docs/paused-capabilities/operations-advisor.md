# Operations Advisor — Archive Note

Status: retired in the local development candidate.

## Original purpose

Generate Cloud-side operations summaries and diagnostic recommendations for
operator-facing surfaces.

## Why it is not retained in the Cloud runtime

The Cloud should provide compact facts and evidence. It should not become a
second AI analysis console that duplicates local AI/CLI correlation and
interpretation.

## Reusable lessons

- Preserve anomaly-critical facts, scope, affected objects and next evidence
  entry points.
- Do not preserve a large analysis workflow merely because the underlying data
  remains useful.
- Keep human business pages separate from operational diagnostics.

## 技术交接

原链路：Admin 页面 → 4 个 BFF 代理 → `/internal/service/advisor/*`（10 个接口）；
Portal 另有站点级 `ai-insights/history`、`ai-insights/analyze`。原服务从运行、供应商、
计量和知识检索汇总信号，按范围生成规则基线，再选择性生成摘要，缓存后允许人工复核。
旧逻辑见 Cloud 基线 `app/domain/advisor/service.py` 与 [早期设计](../internal-ai-advisor-v1.md)。

误区：读取历史与生成摘要不是同一权限；缓存命中不证明当前健康；跨站点或时间窗汇总不可直接对比。
如未来确有重复诊断需求，先用运行 ID 和只读 CLI 验证缺口。禁止把用户正文、密钥或原始响应送入摘要；
显式授权生成和费用，单独验证租户隔离、缓存过期、复核身份与重放。不允许自动修复、改价或写入 WordPress。

回归入口：`tests/api/test_removed_surfaces.py` 和 `tests/api/test_agent_workflow_metadata.py`。
保留只读站点知识和工作流投影，不用删除整套元数据检查的方式清理一个 Agent。
