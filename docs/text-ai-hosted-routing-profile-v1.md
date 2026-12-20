# Text AI Hosted Routing Profile V1

Status: Historical routing design (2026-06-09). The tier order below is retired.

## Current routing

Callers still request `text.ai` with `execution_kind=text`. To change which
models it uses, configure the [shared Text model chain](wordpress-ai-standard-text-connector-contract-v1.md#unified-text-model-configuration)
(`wp-ai.short-text`). Do not change the caller profile to the configuration ID.
`wp-ai.editorial` also consumes that chain; it does not supply candidates to
`text.ai`. The retired `text.free-gpt55` profile is not a fallback.

See the [candidate source mapping](../app/domain/hosted_model_defaults.py)
and [routing regression test](../tests/domain/test_routing_selection.py).

## June 2026 design (historical)

The original design separated the stable caller profile `text.ai` from the
then-available free offer `text.free-gpt55`. It selected candidates by tier:

```json
{
  "strategy": "ordered",
  "ordered_tiers": ["hosted-free", "free-gpt55"]
}
```

## Boundary

This profile belongs to Cloud hosted runtime metadata. It does not create:

- a second WordPress control plane;
- a second ability registry;
- a workflow or Agent registry;
- a prompt/preset truth owner;
- a WordPress write owner.

Local plugins still own the product surface, final enablement, reviewed
handoff, and final WordPress write path. Cloud only resolves and executes the
hosted runtime request.

## Caller Contract

Public runtime callers that use `text.ai` must send a text execution contract.
The minimum fields are:

```json
{
  "profile_id": "text.ai",
  "execution_kind": "text",
  "execution_pattern": "inline",
  "policy": {
    "allow_fallback": false
  }
}
```

If `execution_kind` is missing or differs from `text`, Cloud rejects the request
with an execution-kind mismatch. This is intentional fail-closed behavior.

## June 2026 integration record

The local Toolbox hosted content-support path originally called Cloud with
`profile_id=text.ai`, but Cloud did not yet seed that profile. After adding the
profile, the next failure showed that Toolbox omitted `execution_kind=text`.

At that checkpoint:

1. Cloud seeded `text.ai` as a hosted text profile.
2. `text.ai` used `hosted-free` first, with `free-gpt55` as compatibility.
3. Toolbox sent `execution_kind=text`.
4. Runtime responses preserved `hosted_profile` and `model_id` so downstream UI
   can show honest metadata.

## Historical verification

These commands record the June closeout, not the current test suite:

```bash
uv run python -m py_compile app/domain/hosted_model_defaults.py app/domain/catalog/service.py
uv run python -m pytest \
  tests/domain/test_catalog_service.py::test_free_gpt55_profile_filters_to_free_hosted_model \
  tests/domain/test_catalog_service.py::test_text_ai_profile_filters_to_hosted_free_model_without_exact_model_pin \
  tests/api/test_runtime_execute.py::test_execute_route_defaults_text_requests_to_free_gpt55 \
  tests/api/test_runtime_execute.py::test_execute_route_accepts_text_ai_profile_alias
git diff --check
```

The local Docker catalog was also refreshed. At the time of verification,
`text.ai` resolved to the following hosted-free candidate:

```text
profile_id=text.ai
execution_kind=text
ordered_tiers=["hosted-free","free-gpt55"]
candidate_instance_ids=["openai-global-gpt-5-5"]
```

This was a local catalog sample, not a model guarantee or a production receipt.

## Historical stop rule

Do not expand this into a workflow platform, Agent platform, or second router
control surface. The proposed June smoke check covered:

- `profile_id=text.ai`;
- `execution_kind=text`;
- non-empty `model_id`;
- `direct_wordpress_write=false`;
- `final_write_path=core_proposal_required`.

No feature expansion is needed after this routing contract is stable.
