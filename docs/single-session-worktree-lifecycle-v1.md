# Single-Session Worktree Lifecycle v1

Status: current
Owner: Cloud Engineering

Purpose: keep the default one-AI workflow small while protecting dirty work,
operations checkouts, and scheduled cleanup from ambiguous worktree state.

## Default Topology

The repository defaults to one active AI development session. Prefer:

1. one clean current development worktree;
2. at most one auxiliary AI task worktree when the visible checkout is dirty,
   stale, or contains unrelated work.

The [119 migration](119-development-migration-v1.md) and
[M4 tooling retirement](paused-capabilities/engineering-closeout-v39.md)
supersede the former standing M4 checkout requirement. Do not recreate it
for routine development. This does not release any other operations lock
or authorize automated removal of protected worktrees.

Old registered worktrees do not enable parallel-development mode. Multiple AI
builders, integrators, merge queues, conflict-domain owners, and frontend slots
are used only when the operator explicitly enables the
[Parallel AI Collaboration Standard](parallel-ai-collaboration-standard-v1.md).

## Conversation Count Is Not Repository Topology

The number of open AI conversations is not evidence for the number of Git
worktrees that should exist. A conversation can end while its worktree, lock,
branch, ignored build state, or uncommitted deliverable remains registered.
An active operations checkout remains protected regardless of session count.

At session entry and before explaining a stale-looking preview, reconcile these
facts independently:

1. the browser route and environment being observed;
2. the source checkout path, branch, exact revision, and dirty state;
3. the current `origin/master` revision and relevant merged PR;
4. the candidate or accepted source revision for the observed environment; and
5. every registered worktree's owner, deliverable state, and release condition.

Do not infer the rendered source from a familiar URL, directory name, active
conversation count, or the latest local edit. A preview claim must name the
source identity that produced it. If source changed after the last candidate
dispatch, dispatch and verify the coherent checkpoint again before asking the
operator to review it.

## Task Worktree Rule

Reuse the current worktree when it is clean, current, and focused on the task.
If isolation is required, create one `codex/*` worktree from current
`origin/master`, immediately lock it as `codex:<task-id>`, and verify the lock
before editing. The lock protects the task from scheduled cleanup as well as
operator error; it does not grant shared development or production authority.

Keep the task worktree locked until the task ends, its PR is confirmed merged
when applicable, and the worktree is clean with no unpreserved deliverable.
Unlocking, removal, and branch deletion are separate actions and require fresh
exact-path evidence.

## Closeout Cases

### Merged and clean

After confirming the exact PR is merged, fetch current `origin/master`, verify
the task worktree is clean, and verify that its task commits are represented by
the merged PR. The session may then unlock and remove only that exact worktree
without force. Branch deletion remains a separate action and is not implied by
worktree removal.

Perform this closeout while the task and PR context are still available. A
merged worktree left registered without an owner or release condition becomes
future ambiguity: it can be mistaken for current source, reused by a dev
server, or treated as an active AI session even though none exists.

### No deliverable

A task with no deliverable may close only after fresh evidence shows all of the
following:

- the worktree has no tracked, staged, or untracked task content;
- it has no task commit absent from current Git history;
- it has no open PR, active task, or handoff owner;
- it is not a primary, M4, preview, production, acceptance, runtime, or
  operations checkout.

When every condition is proven, unlock and remove only the exact worktree
without force. If any condition is unknown, retain the lock and report the
missing evidence.

### Retained deliverable or handoff

If a task ends with an unmerged commit, dirty file, open PR, or explicit
handoff, keep the worktree locked. Record its absolute path, branch, HEAD,
status, lock reason, owner, deliverable state, and the condition that permits a
later closeout. A handoff transfers responsibility only when the receiving
owner acknowledges it; it does not itself authorize unlocking or removal.

### Stale-lock recovery

Age, a missing process, or an inactive-looking path does not prove a lock is
stale. Recovery requires the same clean-tree, Git-history, PR, task, handoff,
and protected-role evidence as no-deliverable closeout. If all evidence is
complete, remove only the exact stale lock, re-run the read-only audit, and
then make a separate non-force removal decision. If ownership or deliverable
evidence is unavailable, leave the worktree protected.

## Repository Phase Transitions

Routine task closeout handles one worktree. A deliberate development-stage
transition that consolidates many historical worktrees, branches, archives, or
generated-state directories must follow the
[Repository Stage-Transition Cleanup Standard](repository-stage-transition-cleanup-standard-v1.md).

That process inventories worktrees before branches, preserves dirty and
detached state before registration changes, keeps Git cleanup separate from
runtime-data cleanup, and targets the default topology defined above. It does
not relax the current-worktree, exact-path, non-force, lock, ownership, or
protected-role rules in this standard.

## Read-Only Audit

Use:

```bash
pnpm run worktree:audit
pnpm run worktree:audit -- --format json
pnpm run worktree:audit -- --require-locked
```

The audit classifies the current task, primary/locked/dirty/long-lived
worktrees, and clean unlocked auxiliaries needing manual review. Its JSON and
text output also reconcile each readable worktree with its branch upstream,
ahead/behind counts, patch-equivalent and unique commits against
`origin/master`, matching GitHub pull request when available, protected-role
markers, and a conservative `retain` or `manual_review` disposition. It never
unlocks, removes, prunes, or changes a worktree. With `--require-locked`, the
audit fails when an auxiliary `codex/*` task worktree is unlocked; sessions
use it at closeout to prove lock discipline without changing any worktree.

GitHub authentication, missing upstreams, unreadable paths, or unavailable
`origin/master` evidence are reported as evidence gaps. An evidence gap fails
closed to `retain`; it must never be interpreted as proof that no open PR or
unique deliverable exists.

`manual_review` is not deletion authorization. Before exact non-force removal,
separately prove that the worktree is non-primary, unlocked, unoccupied,
clean, inactive, fully represented in current Git history, has no unique
commit or open PR, has no task/handoff owner, and is not a long-lived M4,
preview, production, acceptance, runtime, or operations checkout.

If task or PR evidence is unavailable, keep the worktree protected and report
the missing evidence. Never use age, path name, a clean status, or an apparent
stale registration alone as removal authority.

## Closeout Receipt

A normal single-session closeout reports only:

- task worktree and lock state;
- changed files and highest evidence state reached;
- whether the worktree remains required for an open PR or handoff;
- the exact missing evidence when cleanup is deferred.

No-deliverable and stale-lock receipts also record the evidence used to prove
that no unique work, owner, protected role, or open PR remains. Retained-work
receipts record the acknowledged owner and release condition.

Do not add builder, integrator, conflict-domain, merge-queue, or frontend-slot
fields unless the operator explicitly enabled parallel mode.

## 每次合并后的防积压检查

在原任务收尾时完成，不等下一次专项清理。执行 `pnpm run worktree:audit -- --format json`，把本任务的结果记在原有交付记录，不另建长期台账。

1. 核对 PR 编号、合并目标、PR 最终 HEAD、本地 HEAD 和当前主线。压缩合并后不能只看 `git branch --merged`；若目录树不同，逐项解释差异，不能把后续本地提交当成已交付。
2. 按上面的条件单独判断工作树、分支和远端引用。清理本任务后重查注册列表；远端跟踪引用失效不等于本地成果可删。未获授权不删除远端分支。
3. 未能关闭时，明确谁在用、要保留什么以及何时能释放。未知就标为待核实，不用锁龄替代确认。下一次进入同一任务先复查释放条件，避免为同一交付反复创建目录。
