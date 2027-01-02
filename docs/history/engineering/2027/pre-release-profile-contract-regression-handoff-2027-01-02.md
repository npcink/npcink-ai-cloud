# Pre-release Profile Contract Regression Handoff — 2027-01-02

Status: history
Owner: Cloud runtime / WordPress integration
Authority: [Early Product Validation and Minimal Telemetry Standard v1](../../../early-product-validation-and-minimal-telemetry-standard-v1.md)
Evidence date: 2027-01-02
Decision: [Phase 1 scope](../../../engineering/phase-1-scope.md)

## Purpose

This record is the first compact handoff for the post-profile-contract
pre-release regression pass. It preserves what was checked, which revisions
were used, what the checks prove, and the smallest next action for a later AI
or developer. It is not a production release record, model-quality result, or
human-acceptance record.

## Scope

The pass checked the current Cloud candidate after the hosted runtime profile
contract migration and task-policy documentation changes:

```text
cloud.text-runtime
cloud.text-model-source
cloud.vision-runtime
```

The active caller boundaries remain in the Cloud Addon and Workflow Toolbox
candidate worktrees. Historical `wp-ai.*`, `text.*`, `vision.ai` and related
product-profile names are not active runtime specs.

Task families considered:

- `editor_text`: title, summary, rewrite and editorial review mapping;
- `classification`: structured classification and tag-related contracts;
- `conversation`: Smart Ask and read-only workspace mapping;
- `vision`: ALT text and image-context execution mapping.

## Revisions and environments

| Area | Revision | Environment |
| --- | --- | --- |
| Cloud | `6bba9c4d9c07c5d949d0bfe9be9be3f632caa30a` | isolated local candidate worktree |
| Cloud Addon | `1d482c3571ec8949ddc68ed467d8626b6c6264d1` | isolated local candidate worktree |
| Workflow Toolbox | `73f60a75c80082cbdaf78a112ea9b9762ac22089` | isolated local candidate worktree |

All three candidate worktrees were clean at handoff. The Cloud candidate is
three commits ahead of its local `origin/master` reference; Addon and Toolbox
are each two commits ahead. The original Cloud worktree was not overwritten.

## Checks run

Cloud focused regression:

```text
uv run pytest -q \
  tests/contract/test_model_runtime_profile_contract.py \
  tests/contract/test_ai_quality_regression_samples.py \
  tests/api/test_runtime_request_mapping.py \
  tests/api/test_runtime_execute.py \
  tests/api/test_wordpress_ai_connector_runtime.py \
  tests/api/test_image_context_evidence_runtime.py

450 passed, 1 warning in 85.24s
```

The checks covered task-to-runtime mapping, active versus historical profile
boundaries, runtime execution, WordPress Connector execution, image-context
execution, and the existing deterministic quality metadata report.

Previously completed on the merged candidate revisions:

- Cloud profile/runtime focused regression: `523 passed, 1 warning`;
- Cloud documentation reachability: `744/744`, current and historical broken
  links `0`;
- Cloud `git diff --check`: passed;
- Cloud Addon `composer run test:all`: passed;
- Workflow Toolbox `composer run test:all`: passed;
- all three candidate worktrees merged their current local `origin/master`
  reference without conflicts.

## Evidence interpretation

This pass proves:

- active task calls still resolve to the unified text or vision runtime
  boundaries;
- historical product profile names are rejected by the active contract;
- runtime request mapping, execution, Connector behavior and image-context
  behavior have no regression in the selected local checks;
- the existing deterministic quality report still remains metadata-only and
  report-only;
- no new model selector, product tier, automatic router mutation or prompt
  mutation was introduced.

This pass does not prove:

- DeepSeek Flash or another model is best for any task family;
- generated text is factually or editorially useful to a human;
- a real WordPress user saves or adopts the result;
- 119 candidate, 119 accepted, production, or human acceptance;
- current Provider availability, price or external network behavior;
- end-to-end behavior in a currently mounted WordPress site.

No paid Provider call, 119 operation, production operation or WordPress content
write was performed for this handoff.

## Next smallest action

Before adding more tests, run one explicitly authorized isolated WordPress
closed-loop candidate using the three current worktree revisions. Reuse the
existing WordPress/Addon smoke and editor loop; do not build a new evaluator.
Record at least one title or summary task and one adjacent task only if the
first path is healthy. Capture the actual Provider/model, fallback state,
`run_id`, review/accept/save outcome and any failure layer. If the closed loop
is healthy, stop pre-release expansion and begin the bounded model/task-family
observation set. If it is not healthy, fix the smallest owning seam and add a
regression test before trying another model comparison.

## Handoff rules

A later AI must read this record and the current validation standard before
repeating the checks. It must not infer production readiness from the `450`
pass result, repeat paid calls merely to enlarge the sample, or change routing,
prompts, model defaults or shared environments without a new evidence-based
reason and explicit authorization.
