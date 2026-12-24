# Documentation Authoring Standard v1

Status: active engineering standard.

Owner: repository engineering and AI development workflow.
Authority: self; referenced by `AGENTS.md` for documentation changes.

Purpose: make repository documentation a durable part of normal development,
not a final afterthought. This standard applies to AI agents and humans writing
or materially changing Cloud documentation. It preserves reasoning, decisions,
negative results, evidence limits, and recovery conditions while preventing a
second undocumented source of truth.

## 1. Before writing

1. Read [`AGENTS.md`](../AGENTS.md), this standard, and the
   [Documentation Authority Map](documentation-authority-map-v1.md).
2. Identify the domain and current authority before creating a new file.
3. Search for an existing document that should be updated instead of creating
   a parallel plan, contract, checklist, or retrospective.
4. Check the current worktree and other active worktrees before editing shared
   indexes such as `docs/README.md`; use an isolated worktree when another
   session owns the same documentation conflict domain.
5. State the document's purpose, lifecycle class, owner, evidence boundary,
   and non-goals in the change envelope.

## 2. One topic, one current authority

For each durable topic, keep one current authority. Other documents may be
useful, but they must be labeled as one of these:

- `current` — current normative contract, boundary, runbook, or other active
  source of truth;
- `plan` — approved direction, not proof of implementation;
- `history` — dated decision, result, closeout, acceptance, retrospective, or
  retained negative guard;
- `draft` — proposal not authorized as current behavior.

Do not create a second current authority merely because a topic has a new
feature, UI surface, or validation run. Update the existing authority or add a
small companion that clearly points back to it.

## 3. Required header

Every new or materially revised Markdown document must place these fields near
the top, after the title when practical:

```text
Status: current | plan | history | draft
Owner: <team, repository boundary, or named responsibility>
```

Add these fields when applicable:

```text
Authority: <current authority path, or self if this is the authority>
Evidence date: YYYY-MM-DD
Successor: <path to the current replacement>
Decision: <ADR or current decision path>
```

Rules:

- `current` documents must name their authority and avoid claiming more than
  their scope proves;
- `history` must preserve its original date and recorded facts;
- add `Successor` when a document has been replaced;
- `draft` must not be linked as current authority or execution permission;
- missing metadata in older documents is migration debt, not permission to
  rewrite history in bulk.

## 4. Choose the right document type

| Need | Use | Must contain |
| --- | --- | --- |
| Durable ownership or boundary | authority / contract | scope, non-goals, owner, current behavior, compatibility and recovery boundary |
| Approved direction | plan | decision basis, scope, non-goals, gates, stop/reopen conditions |
| Why a choice was made | ADR or decision record | alternatives, rejected options, consequences, decision date and authority |
| What actually happened | historical evidence | exact date/revision/environment, commands or receipts, result, limits, follow-up |
| How to perform a bounded action | runbook | prerequisites, read/write boundary, stop conditions, rollback and verification |
| A prohibited or removed path | retired guard | forbidden behavior, replacement entry, regression check and restoration condition |

Do not use a historical closeout as a current implementation contract. Do not
use a plan or checklist as evidence that work was delivered.

## 5. Evidence and wording

Every operational or implementation claim must distinguish:

- source inspection from execution;
- local checks from CI;
- development candidate from merged source;
- 119 candidate from 119 accepted;
- production evidence from human acceptance;
- a failed query from an empty result;
- a proposed action from an authorized write.

If a command was not run, say so. If a result came from an older revision,
keep the revision and date. Do not refresh old evidence merely to make the
current status look cleaner.

For a removal or simplification, record the original implementation, reason
for removal, replacement entry, retained boundary, verification scenarios,
rollback/recovery path, and conditions for reopening the work.

## 6. Navigation and links

- Add the new document to the owning section of `docs/README.md` or the
  relevant domain/history index.
- Link to current authority before historical evidence.
- Use repository-relative links for repository files; do not use absolute local
  filesystem paths for durable links.
- Cross-repository links must name the repository and remain understandable
  when the sibling checkout is absent.
- When moving a document, update inbound links in the same change.
- Keep historical link repair separate from historical content rewriting.

Run the single public check before handoff:

```bash
pnpm run check:docs
```

## 7. AI handoff protocol

Before handing the work to a human, the AI must report:

1. documents created, updated, or intentionally not changed;
2. lifecycle class and authority for each new or materially revised document;
3. whether the document records current authority, a plan, or historical
   evidence;
4. evidence actually run and evidence not run;
5. unresolved links, status debt, or cross-repository assumptions;
6. whether the work is local, candidate, CI, merged, 119, production, or human
   accepted;
7. rollback or recovery path for any content move or lifecycle change.

The AI must not commit, push, publish, move another session's document, or
rewrite history unless that exact action is authorized.

## 8. Legacy migration

Older documents may lack the required header or use older status wording. Treat
them as a tracked migration backlog. When an older document is next touched,
add the minimum metadata without changing its historical claims. Prefer small,
domain-scoped batches over a repository-wide rewrite.
