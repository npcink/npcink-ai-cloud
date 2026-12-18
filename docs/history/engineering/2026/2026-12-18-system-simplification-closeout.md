# System simplification closeout — 2026-12-18

## Scope

This record closes the current supplier-configuration simplification and editor
capability de-duplication batch. It is an evidence record, not a production
release approval.

## Completed

- Cloud PR #1570 merged as `e6931f175ca7194b89a06f99eca92fafcfb71003`.
- Cloud Admin now keeps one DeepSeek account/secret for text, Search and Fetch,
  while capability pricing and verification remain separate.
- Zhihu content search and hot list use the dedicated Zhihu Access Secret.
- Budget display and accounting are RMB-oriented; a configured quote is not
  presented as proof of live availability.
- M4 development preview was synchronized to `e6931f175ca7`, with health `ok`
  and `source_dirty=false`. This is a development candidate, not production or
  human acceptance.
- Toolbox PR #490 merged as
  `85df5b93e8e4992aa4cc339da95f6533cda166f7`; editor image generation is fixed
  to one image per request.
- WordPress AI capability de-duplication froze `polish_notes` as read-only
  paragraph review. No selection rewrite or duplicate Content Resizing path is
  to be added.

## Verification states

- Local targeted TOTP test after the CI investigation: passed.
- `tests/api/test_portal_totp.py`: 42 passed locally.
- The replay test was repeated 20/20 locally after making its setup proof
  deterministic.
- The post-merge Cloud master run `50328466943` had one backend pytest failure
  in shard 2 before this fix:
  `tests/api/test_portal_totp.py::test_counter_across_setup_login_and_attempt_commit`
  failed because the test recomputed a TOTP code after the setup flow and could
  cross a 30-second boundary. This was a test race, not a production route
  change. The fix retains and replays the exact setup proof.
- The fix is committed locally as `c50c788e` on `codex/totp-ci-fix`. GitHub push
  and PR creation were attempted twice on 2026-12-18 but were blocked by a
  GitHub HTTPS connection timeout. It is not yet a merged or CI-verified fix.

## Documentation and non-goals

Long-term simplification decisions are recorded in:

- `docs/engineering/system-simplification.md`
- `docs/engineering/simplification-decisions.md`
- `docs/admin-information-hierarchy-implementation-ledger.md`
- the Toolbox editor de-duplication receipt under the local task receipts.

Do not use this closeout to claim that all historical tasks, all worktrees, or
all open PRs are complete. Other sessions have dirty or locked worktrees; they
must be inventoried and released by ownership, not reset or deleted blindly.
No production deployment or real paid provider call was part of this batch.

## Remaining actions

1. Restore GitHub connectivity, push `c50c788e`, open the PR, and wait for the
   required checks. Merge only after the required checks pass.
2. Re-run the full Cloud master gate and record the resulting green SHA.
3. Perform a read-only worktree/branch inventory. Delete only worktrees with
   no active owner, no unmerged work, no uncommitted work, and no open PR.
4. Keep unrelated Dependabot and historical PRs out of this batch.
5. Keep M4 at the verified development candidate until a separate human
   experience or production authorization is given.
