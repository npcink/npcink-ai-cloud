# Admin Quiet、Portal 幂等与 mypy 收尾记录（2026-12-09）

这是 2026-12-09（上海时间）对 12 月 7–8 日交付的收尾记录。它记录本次
PR、M4、分支与 worktree 的当前证据，不代表整个仓库的历史问题已经清零，
也不授权生产部署、生产主机变更或真实交易。

## 1. 本次交付状态

| 交付 | PR / 合并提交 | 当前结论 |
| --- | --- | --- |
| Admin Quiet UX 第 38–42 批 | [#1484](https://github.com/npcink/npcink-ai-cloud/pull/1484) / `b77ea66b6252e34ca9fe7298525177d19bcad278` | 已 squash 合并；订阅运营表格、密度、登录页和通知堆叠改动已进入 `master` |
| Portal 幂等错误响应修复 | [#1490](https://github.com/npcink/npcink-ai-cloud/pull/1490) / `ec723bc9b48e9403fe7c276db325116617688d65` | 已 squash 合并；错误响应按 `bytes` 保存并逐字节重放 |
| mypy 2.4.1 | [#1481](https://github.com/npcink/npcink-ai-cloud/pull/1481) / `5eab5127926ab639923b128d796d51015e51e23f` | 已 squash 合并；依赖锁定文件和 CI 检查已进入 `master` |

截至本记录生成时，远端 `origin/master` 为
`5eab5127926ab639923b128d796d51015e51e23f`，与 M4 验收源版本一致。

## 2. M4 与验证边界

M4 当前回执显示：

- `acceptance_state=accepted`
- `promotion_pr=1481`
- `source_branch=master`
- `source_dirty=false`
- `source_dirty_paths=0`
- `/health/live=200`
- M4 API 容器实际安装 `mypy==2.4.1`、`sqlalchemy==2.0.51`
- Portal 幂等错误响应持久化与重放定向测试通过

这些证据证明合并版开发预览可运行，不等于生产部署、真实用户价值、
真实交易或完整历史问题均已验收。生产仍由人类单独授权。

## 3. 清理结果

### 已清理

- `ui/admin-subscription-ops-quiet` 本地分支、远端分支和对应 worktree 已退休。
- 本次合并使用的候选分支已经与 squash 合并树核对；没有将未合并的独有改动
  带入清理。
- M4 运维 worktree 保留但当前干净，因为它仍作为本次 M4/master 证据入口。

### 有意保留

- 主目录 `/Users/muze/gitee/npcink-ai-cloud` 是 detached 且有用户内容；不得
  reset、stash、覆盖或代替清理。
- 其他任务的锁定 worktree、仍有消费者的候选分支和历史审计交接资源不属于本次
  清理范围。
- `codex/portal-idempotency-mypy2` 只剩一个本地分支引用；其 patch-id 与
  #1490 的合并提交一致，远端已删除。删除该引用需在确认没有其他会话消费者后
  单独执行。

因此，“本次交付资源已收口”与“全仓库所有 worktree/分支均已清空”必须分开
报告。后者截至本记录不是事实。

## 4. 尚未完成或暂缓

- [#1482](https://github.com/npcink/npcink-ai-cloud/pull/1482) SQLAlchemy
  2.1.9 仍开放，按现行约定暂缓；当前运行仍保持 SQLAlchemy 2.0.x。
- [#1476](https://github.com/npcink/npcink-ai-cloud/pull/1476) 已关闭且未合并，
  不是本次遗漏。
- 历史收尾记录中的生产 503、真实编辑器自然使用样本、部分 Admin 历史项和生产
  复核仍按原文保留，不能由本次 CI/M4 证据代替。
- 本记录不清理其他任务的 stale 分支；后续需按工作树生命周期逐项核对归属、
  独有提交、锁定状态和消费者，再做最小删除。

## 5. 可复用的收尾规则

1. 先用当前 `origin/master`、PR 合并提交和 M4 `source_revision` 交叉确认，
   再说“已合并”或“已验收”。
2. squash 合并后不能只看祖先关系；删除候选分支前要比较提交树、patch-id、
   工作树消费者和是否存在独有文档/测试。
3. 本地 clean 只说明一个 checkout 干净，不代表远端分支、PR、M4 或生产已经完成。
4. 脏的 detached 主目录和被锁定的其他任务 worktree 不是可回收垃圾；清理动作
   必须限定到已证明无消费者、无独有交付的资源。
5. M4、CI、合并、M4 accepted、生产和人工验收分开记账；任何一层都不能替代另一层。
6. 决策文档记录“为什么不重复开发”与复用边界；实现、验收和发布记录另行保留，
   不把上游已有能力误写成 Npcink 链路已支持。

## 6. 当前会话关闭条件

本次 PR 合并与 M4 验收会话可以归档，但归档摘要必须明确：

- 本次三个 PR 已合并；
- M4 已验收，未部署生产；
- #1482 仍暂缓；
- 全仓库分支/worktree 尚未完成统一清理；
- 主目录脏内容及其他任务资源被刻意保留。
