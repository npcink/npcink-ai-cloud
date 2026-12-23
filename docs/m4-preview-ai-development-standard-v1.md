# M4 Preview AI Development Standard v1

> M4 专用命令与自动晋升流程已退役，下文相关内容仅供追溯。开发环境以[119 操作说明](119-development-migration-v1.md)为准；[移除记录](paused-capabilities/engineering-closeout-v39.md)。

Status: historical.

## 1. Purpose and Authority

This document is the normative execution standard for AI-assisted development
when Npcink AI Cloud uses the office M4 as its Docker integration runtime.
`MUST`, `MUST NOT`, `SHOULD`, and `MAY` are requirements with their usual
normative meanings.

The documents have separate responsibilities:

- [ADR-023](decisions/023-m4-preview-candidate-acceptance-promotion.md)
  records why one runtime has candidate and accepted states.
- [ADR-024](decisions/024-risk-tiered-development-validation-authority.md)
  records why focused feedback, GitHub integration gates, and M4 runtime
  acceptance have separate responsibilities.
- [ADR-025](decisions/025-source-only-authoring-and-ai-m4-checkpoint-dispatch.md)
  records why the authoring Mac is source-only and why an agent dispatches M4
  automatically at a coherent task checkpoint.
- [ADR-026](decisions/026-private-source-relay-transfer.md) records why source
  bundles use a transient Tailscale-only file relay instead of one
  endpoint-to-endpoint SFTP session.
- [ADR-051](decisions/051-managed-private-source-relay-service.md) records why
  a relay HTTP service may remain available while every source bundle remains
  per-operation, integrity-checked, and transient.
- [ADR-052](decisions/052-pgy-primary-m4-access.md) records why Pgy is the
  earlier default M4 SSH/direct source-transfer path.
- [ADR-060](decisions/060-lan-first-m4-operation-routing.md) records the current
  operator priority: LAN, then Pgy, then Tailscale. For commands without
  automatic route selection, probe SSH first and explicitly pass the selected
  `NPCINK_CLOUD_M4_SSH_HOST`; pin it through the entire operation. Transfer mode
  remains independent and a failed in-flight operation is not replayed on
  another route automatically.
- [ADR-027](decisions/027-m4-package-proxy-streaming-cache.md) records why
  public package artifacts stream through a bounded disposable M4 cache.
- [ADR-035](decisions/035-ephemeral-m4-frontend-preview-slots.md) records why
  two normal, frontend-only leases may share the accepted primary runtime
  without creating another backend or persistence stack.
- [M4 Preview Development Workflow](m4-preview-development-v1.md) is the
  operational runbook for hosts, ports, commands, recovery, and implementation
  details.
- [M4 Remote Development and Overlay Network Standard](m4-remote-development-and-overlay-network-standard-v1.md)
  consolidates the M5/M4/Ollama topology, Pgy route, mobile SSH workflow, and
  measured network lessons.
- This standard tells an AI agent which path to select, what evidence to
  collect, and when it may report the work complete.

When the documents appear to conflict, preserve product and security
boundaries first, then follow this standard for the development lifecycle and
the runbook for command mechanics.

## 2. Fixed Ownership Boundaries

| Surface | Owns | Must not become |
| --- | --- | --- |
| Authoring Mac | source edits, source/static checks, Git worktrees, commits, pull requests, operator commands | a routine Cloud Docker runtime |
| GitHub `master` | reviewed development integration truth | proof that an unpromoted M4 candidate is accepted |
| M4 | disposable Docker build, runtime, migration, test, and preview evidence | source or Git truth |
| Private source relay | transient byte transfer for one active M4 operation | source truth, accepted revision cache, runtime, or deployment authority |
| M4 package cache | disposable public package artifacts for build retries | source, dependency, accepted-revision, or private-package truth |
| Local WordPress | abilities, workflows, approval, preflight, final writes, local settings truth | dependent on Cloud for its control-plane truth |
| Npcink AI Cloud | hosted runtime execution and bounded runtime/service evidence | a second WordPress control plane |

M4 MUST NOT become source or Git truth. Do not edit source, create commits, or
resolve merge conflicts on M4. A runtime-only failure must be reproduced or
diagnosed there, then fixed in the authoring worktree.

WordPress remains the local control plane and final write truth. M4 and Cloud
may execute and report runtime behavior, but they do not acquire approval,
publishing, ability-registry, workflow-registry, prompt, preset, or router
ownership.

## 3. Required Session Entry

Before changing this repository, an AI agent MUST:

1. run `git status --short --branch`;
2. read `README.md`, `AGENTS.md`, this standard, and the boundary documents
   relevant to the requested module;
3. fetch `origin` when the task depends on the current integration baseline;
4. preserve all existing user changes;
5. create a clean `codex/*` worktree from current `origin/master` when the
   active worktree is dirty, on another branch, or not synchronized;
6. immediately lock any auxiliary worktree created by the session with
   `git worktree lock --reason "codex:<task-id>" <absolute-worktree-path>` and
   verify its reason in `git worktree list --porcelain`;
7. report a compact change envelope before editing.

The change envelope MUST state:

- repository and focused module;
- intended outcome;
- explicit non-goals;
- public contracts touched;
- expected files;
- files, services, environments, and external systems that must not change;
- verification gates;
- whether a cross-repository matrix is required;
- rollback method.

An agent MUST NOT use `reset`, `stash`, checkout-based cleanup, or overwrite
user changes merely to obtain a clean worktree.

This Git worktree lock protects the task's authoring state from accidental
cleanup; it is not the M4 operation lock and does not grant shared-runtime
ownership. Keep it while the task or PR is open. Unlock it only after the task
has ended, the PR is confirmed merged, and the worktree is clean, using the
no-deliverable, handoff, and stale-lock recovery rules in
[Single-Session Worktree Lifecycle](single-session-worktree-lifecycle-v1.md).
Explicit parallel handoffs add the coordination rules in the parallel
collaboration standard.

## 4. Select the Smallest Valid Lane

M4 Preview is an integration runtime, not a mandatory inner loop. Classify the
change before selecting commands.

| Lane | Typical change | Required runtime action |
| --- | --- | --- |
| Local-only | documentation; repository policy; WordPress-only PHP/UI behavior; tests that do not need the Cloud runtime | no M4 sync by default; run the narrowest local gate |
| Cloud source | ordinary `app/**`, `frontend/**`, worker, migration, or runtime integration behavior | focused local gate, then `pnpm run m4:preview:sync` |
| Build/runtime | dependency manifests or locks; Dockerfiles; Compose, proxy, base-image, or M4 deployment-script inputs | focused local gate, then `pnpm run m4:preview:deploy` |

When the operator explicitly enables the parallel collaboration mode,
frontend-only visual work MAY use an ephemeral frontend slot instead of
replacing the primary candidate when all of these are true:

- the change needs no API, migration, worker, persistence, dependency, image,
  proxy, or shared runtime-config change;
- the primary runtime is accepted, clean, unlocked, fingerprint-compatible,
  and healthy;
- the slot owner and TTL are explicit;
- product mutations are not required;
- the browser uses the slot's foreground loopback tunnel.

Use `m4:frontend:up` for the first checkpoint and `m4:frontend:sync` for later
coherent checkpoints. A slot is frontend candidate evidence only. It does not
change the primary `acceptance_state` and cannot be promoted. If any condition
above is false, use or wait for the serialized primary lane.

Risk and command choice are related but not identical:

- a database migration normally travels through `sync`, but it is high risk
  and requires migration-head and persistence verification;
- a documentation-only change may alter M4 governance contracts, but it does
  not need a runtime deployment unless runtime behavior is also being tested;
- if `sync` detects a changed build/runtime fingerprint, it MUST fail closed
  and the agent must switch to the `deploy` lane only if its gates permit it;
- an agent MUST NOT choose `deploy` merely as a substitute for understanding
  the changed files.

**`sync` ≠ `deploy`.** `m4:preview:sync` updates candidate source against a
compatible runtime; `m4:preview:deploy` rebuilds or recreates runtime when
images, Compose, proxy, dependencies, or deployment scripts change—or when
live containers still run an older revision after a merge. A green sync exit
and a clean `master` tip are not enough: confirm the **running** preview via
`m4:preview:status` / `/health/live` `source_revision` before claiming a merged
fix is live. Lesson (2026-10-23, #1200 / `8f47e4d5`): sync left the M4 runtime
on an older rev (`d566744`); spot-check still showed assist-driven
`latency_high` until `m4:preview:deploy` rebuilt runtime and
`/health/live` matched a tip that contained #1200. Evidence filenames (not in
repo): `/workspace/preview-sync-1200-2026-10-23.md`,
`/workspace/preview-1200-redeploy-spotcheck-2026-10-23.md`.


Within a valid source sync, successful content-bound markers select runtime
operations independently. Unchanged migration source skips Alembic only after
the live database revision equals the expected Alembic head. Unchanged worker
source preserves the runtime, callback, and ops workers, and unchanged live
proxy configuration skips proxy reload. Missing or stale markers, database
revision drift, or repaired proxy-file drift use the conservative operation;
markers advance only after the complete runtime health gate succeeds. These
skips reuse evidence for the exact content and do not weaken migration, worker,
proxy, image, Compose, or configuration drift checks.

Use the full M4 gate only when the change is high risk, M4-specific, or GitHub
CI cannot represent the required runtime evidence. Do not run the
approximately nine-minute full gate after every small edit, before and after
the same PR, or merely to duplicate a green GitHub gate for the same revision.

### Continue development during an image security block

An expired CVE exception, blocking scan result, or pending upstream fix does
not freeze independent development. Keep the blocked image candidate in its
own branch and draft PR. Start unrelated work from current `origin/master`,
not from the image candidate. Apply the existing worktree and shared M4
ownership rules.

| Scenario | Required action |
| --- | --- |
| Independent business code, tests, or documentation | Continue focused local checks, commits, and PR publication. Merge only after that PR passes its own required checks and review. A shared CI policy failure can still block the merge. |
| Ordinary Cloud source preview | Use `pnpm run m4:preview:sync` from the intended clean source checkout when M4 is healthy and the runtime inputs match. Verify the running revision and the target behavior before reporting a successful preview. |
| Sync reports dependency, image, Compose, proxy, or orchestration drift | Stop and report the exact reason. Runtime-input changes belong in the `deploy` lane with its existing ownership and validation checks. Do not override fingerprints or relabel the change as source-only. |
| Blocked image candidate | Keep it out of the shared M4 preview runtime and do not merge or release it. Isolated builds, smoke tests, and scans may continue. Resume rollout evaluation only after the exact candidate clears the required security checks. |
| M4 ownership or connectivity failure | Report it separately from image security. Ollama ownership preflight for source operations applies to `deploy`, not ordinary `sync`. Never take over an unknown listener or use `sync` to evade a required `deploy`. |

Do not extend an expired CVE exception, add findings to the allowlist, or
weaken a required check just to restore a green result. PR publication, merge,
M4 candidate preview, M4 accepted, and production are separate states.
Production still requires separate, explicit operator authorization.

## 5. Candidate Development Loop

For Cloud changes that need the M4 runtime, use this loop:

1. reproduce or state the failing behavior and expected result;
2. edit only in the authoring worktree;
3. run the narrowest useful local test or static gate;
4. run `m4:preview:sync`, or `m4:preview:deploy` for build/runtime inputs;
5. when the test needs the container runtime, run one or more exact targets
   through `m4:preview:test -- --focused ...`;
6. inspect `m4:preview:status`, focused logs, and the relevant HTTP or
   WordPress behavior;
7. repeat from the authoring worktree until the behavior is correct;
8. review the diff, commit, push, and open a pull request;
9. let the required GitHub checks provide the merge gate while any manual
   browser or WordPress acceptance proceeds in parallel;
10. merge only after required review and CI;
11. promote the merged revision from the stable clean operations worktree.

Direct sync and deploy operations create a candidate:

```text
acceptance_state=candidate
```

A candidate proves the packaged worktree behaved on M4. It does not prove the
change was committed, reviewed, merged, or accepted. The agent MUST use
"candidate validated" language and MUST NOT report the task as repository-
complete at this point.

Do not commit every experimental iteration. Commit once the focused behavior,
diff, and relevant gates are coherent enough for review.

### 5.1 Default task-checkpoint dispatch

When the user has authorized a Cloud source or build/runtime change, the agent
MUST treat that authorization as including the corresponding candidate preview
action. It MUST NOT wait for a second user message asking why the preview has
not changed.

Dispatch at a coherent task checkpoint:

- the intended edit batch is internally consistent;
- the narrowest useful local source, static, or contract check has completed;
- the current diff is suitable for runtime observation;
- no immediately planned edit would knowingly make the candidate stale.

Automatic dispatch means the active agent explicitly runs
`m4:preview:sync` or `m4:preview:deploy` from the current authoring worktree.
It does not mean a per-save watcher, background daemon, Git hook, hosted CI
callback, or second deployment controller. Agents SHOULD batch related edits
instead of transferring every saved file. If source changes after candidate
validation, the agent MUST dispatch the candidate again before claiming that
M4 represents the current worktree.

The authoring Mac MUST NOT become the fallback Cloud Docker runtime. If M4 is
unavailable or the operation fails, preserve the source and Git work, diagnose
safe in-scope causes, and report M4 candidate evidence as incomplete. Use local
Docker only after separate explicit operator authorization changes the selected
workflow for that task.

## 6. Command Selection

Run M4 commands from an authoring-Mac worktree:

```bash
# Local browser and disposable WordPress connector path
pnpm run m4:preview:tunnel

# Ordinary Cloud source update
pnpm run m4:preview:sync

# Frontend-only appearance work against the accepted primary backend
pnpm run m4:frontend:up -- --slot 1 --owner <task-id>
pnpm run m4:frontend:sync -- --slot 1 --owner <task-id>
pnpm run m4:frontend:tunnel -- --slot 1 --auto
pnpm run m4:frontend:status -- --slot 1
pnpm run m4:frontend:release -- --slot 1 --owner <task-id>

# Dependency, image, Compose, proxy, or deployment-script update
pnpm run m4:preview:deploy

# Read-only evidence and focused diagnosis
pnpm run m4:preview:status
pnpm run m4:preview:logs -- <service>

# Inner-loop container test: one or more exact pytest paths/node ids
pnpm run m4:preview:test -- --focused tests/domain/test_example.py::test_case

# Explicit partial integration suites
pnpm run m4:preview:test -- --contract
pnpm run m4:preview:test -- --domain

# Full contract + domain integration gate; unchanged no-argument form is equal
pnpm run m4:preview:test -- --full
pnpm run m4:preview:test

# Validate test selection without SSH or Docker mutation
pnpm run m4:preview:test -- --dry-run --focused tests/domain/test_example.py

# Existing-container recovery after M4 or Docker restart
pnpm run m4:preview:recover

# Exact service lifecycle actions
pnpm run m4:preview:restart -- <service>
pnpm run m4:preview:stop
```

Use `logs` only through the checked-in redaction path. Do not replace it with a
remote command that prints protected environment files or unredacted container
configuration.

## 7. Browser and WordPress Integration

The two access paths serve different consumers:

| Consumer | URL | Reason |
| --- | --- | --- |
| Human browser preview | `https://cloud.mqzjmax.top` | Cloudflare Access protects the public preview |
| Disposable local WordPress connector | `http://127.0.0.1:18010` | foreground SSH tunnel returns the JSON API without an Access login redirect |

For local WordPress integration:

1. keep `pnpm run m4:preview:tunnel` running in a foreground terminal;
2. open the local WordPress fixture, normally `https://magick-ai.local/`;
3. configure only the disposable test connection to use
   `http://127.0.0.1:18010`;
4. validate the WordPress-to-Cloud request and the resulting local review/write
   behavior;
5. close the tunnel with `Ctrl+C` when finished.

Do not point an automated WordPress connector at
`https://cloud.mqzjmax.top`: Cloudflare Access may return an HTML login
redirect where the connector expects JSON. Do not place Cloudflare Access
service tokens in the addon, add a permanent tunnel daemon, or replace an
already verified non-disposable WordPress connection for a preview trial.

## 8. Verification by Scope

Every completion report MUST distinguish local evidence, candidate M4
evidence, Git/PR evidence, and accepted M4 evidence.

### 8.1 Local-only lane

Run the narrowest applicable contract, lint, type, or documentation gate.
Confirm links and commands referenced by the changed documentation. M4 runtime
evidence is not required unless the change claims to alter runtime behavior.
A pull request containing only approved Markdown documentation paths uses the
repository's docs-only CI lane. Adding tests, scripts, workflow files, fixtures,
or runtime source intentionally exits that lane and restores the applicable
targeted or full gate.

### 8.2 Cloud source lane

At minimum:

- run focused tests for the changed seam;
- run `m4:preview:sync`;
- verify the relevant API, frontend, worker, or WordPress behavior;
- inspect `m4:preview:status`;
- rely on the required GitHub checks as the repository merge gate;
- run `m4:preview:test -- --full` only when the change is high risk,
  M4-specific, or focused and GitHub evidence cannot cover the claimed
  behavior.

### 8.3 High-risk integration

For migrations, auth, networking, persistence, worker lifecycle, secrets,
exposure, or recovery behavior, also verify the applicable items:

- Alembic is at the current head;
- `/health/live` and the intended browser route return HTTP `200`;
- API, frontend, proxy, PostgreSQL, Redis, and required workers are healthy;
- restart policy is `unless-stopped`;
- published ports remain loopback-only;
- LAN, Pgy, and Tailscale direct access to published ports fails;
- logs contain no secrets;
- restart or recovery behavior is proved;
- failure containment touches only the named M4 Compose project.

For build/runtime operations on an M4 with the managed Ollama plist installed,
the Ollama listener owner MUST be checked before source transfer, image build,
migration, or container mutation. An unmanaged listener MUST fail closed with
an actionable status/install path. An AI agent MUST NOT automatically stop,
replace, or take over that listener; the standard Ollama.app handoff requires
explicit operator approval, and an unknown process requires read-only
investigation. After deployment, the operation MUST use a read-only postflight
to verify the API, loopback binding, managed LaunchAgent ownership, and an
unchanged healthy preflight PID. A missing preflight listener MAY recover through
LaunchAgent KeepAlive, but the postflight MUST NOT bootstrap, enable, kickstart,
stop, install, or take over Ollama. Explicit restart and recovery commands keep
their existing lifecycle authority.

Local Site Knowledge's `ollama-m4-embedding` native embedding requests keep
the model resident for 10 minutes of inactivity to reduce repeated editor-check
cold starts. This is finite residency, not guaranteed warm performance: the first
request and requests after expiry or memory eviction can still load the model.
Other Ollama connections retain their existing residency. The 8B/4096-dimensional
local model occupies about 7 GB on the current 16 GB M4; do not make it permanently
resident or extend residency further without checking competing model/build load.
Local `postgres_json` scans are a development fallback, not evidence of hosted
embedding API/vector-database latency. Model/vector-space changes require matching
indexes and a separate hosted-path validation before production use.

M4 source application MUST validate the fully extracted incoming Compose and
Nginx inputs before changing the live source mirror. A configuration failure
MUST retain the previous complete bind-mounted configuration and running
services. The Nginx bind-mount source MUST be committed by same-filesystem
atomic rename rather than live rsync overwrite; existing deployment, relay,
slot, candidate/accepted, promotion, and post-commit fail-closed boundaries
remain in force.

Production validation, Cloudflare configuration, and external WordPress
acceptance require separate explicit authorization.

### 8.4 Validation authority and duplicate-work stop rule

Each layer owns a different question:

| Layer | Question answered | Normal evidence |
| --- | --- | --- |
| Focused source test | Did the changed seam behave as intended? | exact pytest node/file, frontend contract, lint, or type gate |
| M4 candidate runtime | Does that source work in the real development containers and WordPress/browser path? | sync, focused M4 test when needed, status, HTTP or human behavior |
| GitHub required checks | Is the revision eligible to merge? | required PR checks, including targeted or full repository gates selected by CI |
| Accepted M4 runtime | Is clean merged `master` now the visible development runtime? | promote, status, and relevant smoke |

Do not run the same full contract/domain gate more than once for the same
revision without recording a distinct reason, such as M4-only architecture,
database, worker, networking, persistence, or recovery evidence. A green
GitHub gate does not replace M4 runtime behavior, and M4 runtime behavior does
not replace GitHub merge checks; neither distinction requires duplicating the
same full pytest suite.

CI-only contracts that require Git metadata may skip in the M4 source bundle
because `.git` is intentionally excluded. They MUST still run in GitHub CI and
in a normal Git worktree. Such a skip is not a waiver for product, domain,
API, migration, or runtime behavior.

## 9. Git Review and Accepted Promotion

Before staging:

```bash
git status --short --branch
git diff --stat
```

Stage only the task files. Before committing, inspect:

```bash
git diff --cached --stat
git diff --cached --name-only
```

After committing, inspect:

```bash
git show --name-status --stat HEAD
```

Push the feature branch, open a focused pull request into `master`, and wait
for required CI and review. Production is not part of this workflow.

After the PR is merged, use the stable operations worktree:

```bash
cd /Users/muze/gitee/npcink-ai-cloud-m4-ops
git status --short --branch
git pull --ff-only origin master
pnpm run m4:preview:promote -- --pr <merged-pr-number>
pnpm run m4:preview:status
```

Promotion uses source sync by default. Add `--deploy` only when the command
reports changed build/runtime fingerprints:

```bash
pnpm run m4:preview:promote -- --pr <merged-pr-number> --deploy
```

Do not rerun the full M4 test suite after promotion when the same merged
revision already passed the required GitHub checks and candidate runtime
behavior. Post-merge acceptance normally needs only promotion, status, and the
relevant HTTP, browser, worker, migration, or WordPress smoke. Record a reason
when high-risk runtime behavior requires another M4 integration gate.

The M4 work is accepted only when status shows:

```text
acceptance_state=accepted
promotion_pr=<merged-pr-number>
source_branch=master
source_dirty=false
source_revision=<current-origin-master-revision>
```

GitHub rebase merge may replace the feature commit SHA. Bind completion to the
merged PR, current `origin/master`, and deployed source revision rather than
requiring the pre-merge commit SHA to remain in history.

## 10. Failure and Recovery Rules

- If a candidate is broken, fix it in the authoring worktree or restore a
  known-good Git revision. Do not patch M4 source.
- If merged `master` is broken, use a reviewed fix or revert PR, then promote
  the corrected `master`. Do not create an untracked server hotfix.
- After M4 or Docker restart, run `m4:preview:status`, then
  `m4:preview:recover` when all expected containers exist.
- If an expected container is missing, use `m4:preview:deploy`.
- If an operation reports a stale lock, inspect its recorded owner and active
  processes before removing only the exact lock directory.
- Stop only the managed preview with `m4:preview:stop`.
- Destruction of the exact disposable Compose project and its volumes is a
  separate operator action and requires a fresh inventory.

An agent MUST NOT use broad Docker prune commands, wildcard volume deletion,
or commands that could affect unrelated M4 workloads.

## 11. Forbidden Actions

Without separate explicit authorization, an AI agent MUST NOT:

- deploy or modify production;
- modify Cloudflare DNS, Access, or Tunnel configuration;
- expose Docker, PostgreSQL, Redis, Ollama, or preview ports to LAN or
  Tailscale;
- print, commit, or copy secrets into logs, commands, documentation, or source;
- put M4 SSH credentials in GitHub-hosted CI;
- add a second permanent preview stack, deployment controller, or control
  plane; ADR-035's bounded ephemeral frontend-only leases are not a second
  backend runtime and are the only approved exception;
- migrate WordPress approval, write, ability, workflow, prompt, preset, or
  router truth into Cloud;
- perform source development or Git operations on M4;
- report candidate validation as accepted completion.

## 12. Efficiency Guardrails

The workflow is useful only while it saves more local Docker cost than it adds
coordination cost.

Current measured reference values from 2026-07-24 are:

- private relay proof, upload start through M4 SHA-256 verification: 18 seconds;
- ordinary candidate source sync before private-relay integration: about
  18.41 seconds when a direct path was available, but three to seven minutes
  on the observed endpoint-to-endpoint Peer Relay path;
- post-merge source promotion: about 23.05 seconds;
- full M4 contract + domain gate: about nine minutes.

These are observations, not service-level guarantees. Keep M4 as the normal
Cloud integration runtime while:

- ordinary source sync normally completes within 60 seconds and MUST be
  investigated when it exceeds two minutes;
- a focused bug-fix feedback loop normally completes within five minutes;
- required PR checks and accepted promotion normally complete within
  15 minutes, but run asynchronously from unrelated authoring work;
- cold image rebuilds are exceptional and may take 20-40 minutes; they are
  justified only by a changed dependency/runtime fingerprint;
- ordinary edit-to-preview remains under two minutes;
- network, tunnel, and synchronization friction remains under ten minutes per
  working day;
- the full gate is reserved for closeout or high-risk changes;
- single-operator use does not create material queueing.
- explicitly enabled parallel work may use the two bounded frontend-only
  visual slots without multiplying the backend, database, workers, or
  accepted-state authority.

Reassess the setup when the thresholds are repeatedly exceeded, M4 downtime
costs more than 30-60 minutes per week, multiple developers need concurrent
isolated environments, public webhook stability becomes essential, x86_64
production parity reveals architecture-specific defects, tests routinely take
more than 15 minutes, or Docker memory pressure remains above roughly 70%.

Reassessment does not automatically mean buying a cloud server. First identify
whether the bottleneck is source transfer, tunnel use, image rebuilds, test
scope, resource limits, concurrency, or architecture parity, then choose the
smallest remedy.

## 13. Required Completion Report

The final handoff MUST include:

- changed files and intended scope;
- focused local gates and exact results;
- candidate M4 revision and behavior, when M4 was used;
- feature commit and pull request;
- merged `origin/master` revision;
- accepted M4 evidence, when runtime promotion was required;
- known limitations and any human/external acceptance still pending;
- confirmation that unrelated user work and production were not changed.
- when M4 evidence is incomplete, the exact failed checkpoint and confirmation
  that no silent local-Docker substitution occurred.

Use precise state labels:

- `local verified`;
- `candidate validated on M4`;
- `merged into master`;
- `accepted on M4`;
- `production not changed`;
- `human/external acceptance pending`.

Never collapse these into a single unqualified "done".

## 14. AI Checklist

```text
[ ] Worktree state inspected; user changes preserved
[ ] Every auxiliary task worktree created by this session was immediately locked as codex:<task-id>
[ ] README, AGENTS, this standard, and relevant boundaries read
[ ] Change envelope reported
[ ] Change classified as local-only, Cloud source, or build/runtime
[ ] Narrowest local gate passed
[ ] Authorized Cloud code reached a coherent checkpoint and was dispatched to M4 without a second prompt
[ ] M4 sync/deploy used only when the selected lane requires it
[ ] No per-save watcher, Git hook, hosted-CI deploy, or silent local-Docker fallback was introduced
[ ] Focused M4 test used instead of full gate during the inner loop
[ ] Full gate was not duplicated for the same revision without a recorded reason
[ ] Candidate behavior and status verified
[ ] Diff reviewed; only task files staged
[ ] Focused commit pushed; PR reviewed and CI green
[ ] Task worktree stayed locked while its PR was open and was unlocked only after documented closeout
[ ] Merged master promoted with status/relevant smoke when M4 acceptance is required
[ ] Accepted status matches clean current origin/master
[ ] Production, Cloudflare, unrelated M4 workloads, and secrets untouched
[ ] Final report separates each evidence state
```
