# WordPress AI unified text-routing gate (2026-12-11)

Status: development closeout evidence only. This record does not authorize a
Cloud push, pull request, merge, M4 deployment, M4 acceptance, or production
promotion.

## Scope

This checkpoint follows the decision to keep one canonical Text model chain
(main plus fallback) for WordPress text generation and visual understanding,
and one separate Image-generation chain. It verifies the next integration
preconditions without reintroducing per-Ability model mappings or moving
WordPress control-plane responsibilities into Cloud.

Non-goals for this checkpoint:

- no new M4 deployment;
- no production deployment;
- no paid Provider call made only to manufacture evidence;
- no image editing or media-library write;
- no WordPress post or attachment write;
- no human-value, editorial-quality, or time-saving assessment.

## Evidence

### Isolated Text qualification

The reusable isolated qualification record remains:

- [WordPress AI shared-model qualification (2026-12-10)](wordpress-ai-shared-model-qualification-2026-12-10.md)
- local Ollama route: `ollama-local/qwen2.5vl:3b`;
- checks: plain output, structured JSON output, and two distinct image inputs;
- result: the multimodal route passed all four bounded checks;
- the text-only `qwen2.5:3b` route did not pass the image step.

The record is isolated development evidence, not shared M4 configuration or
fallback proof. In particular, it does not establish that both current M4
Text candidate slots have fresh composite evidence.

The focused regression gate for the current Cloud candidate was rerun:

```text
.venv/bin/python -m pytest -q \
  tests/domain/test_model_capability_contracts.py \
  tests/api/test_wordpress_ai_connector_runtime.py \
  -k 'text_model_probe or multimodal or composite'

5 passed, 208 deselected, 1 warning
```

The warning is the existing Starlette/httpx deprecation warning.

### Addon gate

The cross-repository matrix was run against the clean Addon checkout and the
clean Cloud candidate worktree:

```text
composer quality:matrix:run \
  -- --repo=npcink-cloud-addon \
  --repo=npcink-ai-cloud \
  --repo-path=npcink-ai-cloud:/Users/muze/.codex/worktrees/retire-native-scenes/npcink-ai-cloud
```

Result:

- `npcink-cloud-addon`: `composer test:all` passed;
- the Addon checkout was clean;
- no Addon source changes were made in this checkpoint.

### Cloud exact-SHA CI

Cloud source authority is GitHub CI for the exact clean Cloud revision. The
candidate is local only:

- branch: `codex/retire-native-scenes`;
- implementation HEAD tested by the matrix: `a6601b71db1acfe2e5ff9193c30be029f98a76b9`;
- current documentation closeout HEAD: `e146d100` (documentation-only follow-up);
- based on `origin/master` and three local commits ahead at closeout;
- no pull request exists for the branch;
- no GitHub Actions run exists for either exact SHA.

The matrix therefore reported `blocked_environment`, not a Cloud test failure.
The implementation candidate and the documentation follow-up are not CI-accepted.

### M4 and production

No new M4 source sync or deployment was performed. The previously recorded
M4 preview revision remains historical evidence only; it is not evidence that
`a6601b71` is running or accepted on M4. No production operation was attempted.

## Boundary confirmation

- WordPress remains the owner of Abilities, prompts, editor preview, review,
  approval, and final writes.
- Addon remains the signed transport and connector seam.
- Cloud remains hosted runtime execution, provider calls, usage/error evidence,
  capability evidence, and artifacts.
- Cloud does not become a second WordPress workflow, prompt, approval, or write
  control plane.
- The image-generation chain remains independently testable; image editing is
  deferred.

## Next gate

Before considering a new M4 candidate, complete all of the following without
changing shared M4 state:

1. obtain composite evidence for the intended Text primary and fallback
   routes, using isolated fixtures and no paid calls solely for observation;
2. save and read back the intended two-slot Text chain in the disposable
   fixture, including fallback ordering;
3. obtain exact-SHA GitHub CI evidence for the clean Cloud revision;
4. only then request explicit authorization for an M4 candidate deployment and
   verify the native WordPress text/visual-understanding loop separately from
   the already verified image-generation loop.
