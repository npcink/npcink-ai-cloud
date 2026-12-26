# 开发期耗时诊断恢复记录 — 2026-12-26

Status: history
Owner: Cloud repository engineering
Authority: [运行时简化决策](runtime-simplification.md)
Evidence date: 2026-12-26

## 目的与边界

本记录只保存从旧 119 候选中提取的最小开发期耗时诊断。它用于内部
`development` / `test` 排查文章知识库、原生媒体检索和运行执行耗时，
不是用户功能，也不是生产观测方案。

保留的诊断字段只有 `run_id`、搜索 surface/intent 和阶段毫秒数；不记录正文、
提示词、密钥、账户信息，不改变请求契约、权限、计费、队列、消费者数量或
业务返回结果。`production` 环境直接跳过诊断日志。

旧 119 候选中的文章同步、媒体回执、额度锁、失败恢复、M4/Ollama 预览等业务
差异仍不整体恢复；只有出现可复现失败，才按具体场景提取最小修复。

## 本次实现

隔离分支 `codex/dev-timing-diagnostics-1226` 基于 Cloud `master`
`195e469bf12547075e1af816c7d34914434dfbf6`，仅修改：

- `app/api/routes/runtime.py`：运行执行的认证、构造、服务解析、执行、响应和总耗时；
- `app/domain/site_knowledge/service.py`：文章知识搜索的 embedding、检索和总耗时；
- `app/domain/site_knowledge/native_media.py`：原生媒体搜索的 embedding、检索和总耗时；
- `tests/domain/test_site_knowledge_timing.py`：development/test 输出、production 不输出的回归。

## 证据分层

- **local**：定向回归 `200 passed, 42 skipped`；Ruff、Python 编译和差异检查通过。
- **CI**：本次未运行，不能宣称 CI 通过。
- **119 candidate**：本次未修改、未重新部署或切换 119；不能宣称 119 已包含诊断。
- **merged**：本次尚未 push、建 PR 或合并。
- **production**：未涉及；实现明确禁止 production 输出诊断日志。
- **human acceptance**：此前 119 development 实机检查反馈功能正常；本次新增诊断尚未人工检查。

## 恢复与退出条件

若后续发现诊断造成敏感信息、性能或日志噪声问题，优先回退本隔离提交，
不触碰业务链路。若未来要进入生产观测，必须另行提出生产级观测契约、脱敏
审查和明确授权，不能把本记录或 development 日志当作生产依据。
