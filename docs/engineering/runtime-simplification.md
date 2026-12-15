# Runtime 简化决策与维护入口

状态：开发维护记录。起点 `8f49b4b8`，2026-12-15。先查本页再补分支或恢复旧入口。
每次改变规则归属时，在同一提交记录原因、替代入口、不可合并的差异与验证方法。
需要撤销时按提交反向回退并重跑对应测试；本页不代表部署、生产或人工验收。

## 1. 执行契约的六个公共字段

普通模型和八个专项路径各自拼装相同的能力名、契约版本、存储模式、超时、重试、保留时间，
容易只改到一条路径。现在只改 [build_base_execution_contract](../../app/domain/runtime/contract_validation.py)，
每次产生独立字典，后三项仍以零为下限。不要把它做成新的校验器或能力注册表。

[专项策略](../../app/domain/runtime/service.py)仍负责各自的 profile 回退、执行模式、数据分类、
队列和写入边界；普通模型保留回调校验、来源证据和单次调用约束。暂停入口仍暂停。
本地对照：八条专项路径 768 组策略快照与改前相同（按 JSON 字段值比较）；
`tests/domain/test_runtime_contract_validation.py` 及八个对应 `tests/api/test_*_runtime.py`
文件合计 181 项通过。快照用于本次对照，不把整份输出固化成新契约。

## 2. 请求归类只走一条分支

以前四个解析器分别遍历相同的能力判断，改一种能力很容易漏掉另一列。现在 `resolve` 和
`execute` 都经 [runtime.py 的 _resolve_runtime_fields](../../app/api/routes/runtime.py)，
按能力一次给出 family、kind、profile 和数据分类。不要恢复逐字段分派或引入第二份路由表。

显式 kind/profile 不一定有效，但普通路径应保留给后续校验；Connector 由服务端映射，
托管生图只强制 profile，不因此扩大托管重试策略。保留 ALT、图片编辑、素材来源及敏感分类差异。
`tests/api/test_runtime_request_mapping.py` 在改前和改后均通过，覆盖上述强制值与默认值差异。
本地另对照 4,032 组请求映射（含未知能力、敏感分类、空值及畸形 operation），结果相同；
请求映射、载荷边界、执行和 WordPress Connector 四个 API 测试文件合计 302 项通过。
