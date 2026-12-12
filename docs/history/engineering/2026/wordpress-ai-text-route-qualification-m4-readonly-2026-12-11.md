# WordPress AI Text route qualification and M4 read-only inspection (2026-12-11)

Status: read-only development evidence. No M4 source sync, database mutation,
Provider configuration change, pull request, merge, or production operation was
performed by this checkpoint.

For the later operator-approved M4 change and official plugin evidence, see
[the post-merge smoke receipt](wordpress-ai-minimal-loop-closeout-2026-12-11.md).

## Purpose

The unified Text model design requires every Text primary and fallback route to
support the same bounded contract:

1. plain text output;
2. structured JSON output;
3. image input with a text answer, exercised with two distinct images.

This checkpoint first inspected the existing M4 binding and evidence, then ran
zero-cost local Ollama probes without changing the M4 Cloud database. It does
not replace the required exact Cloud adapter and WordPress Ability acceptance.

## Existing M4 state (read-only)

The M4 preview status reported the accepted runtime revision
`628747e474ba9633542059e3d81d6f6b55905dce`, not the current Cloud candidate
branch. The running source was clean and the runtime services were healthy.

The current `wp-ai.short-text` binding is still:

| Position | Instance | Provider / model | Endpoint |
| --- | --- | --- | --- |
| primary | `openai-global-gpt-6-2-sol` | `openai / gpt-6.2-sol` | `chat_completions` |
| fallback | `openai-global-xai-grok-4-6` | `openai / xai/grok-4.6` | `chat_completions` |

Both instances are marked healthy. The inspected database has only a prior
single-capability `vision` evidence row for `openai-global-gpt-6-2-sol`; neither
current Text candidate has fresh composite Text evidence. The existing M4
`wp-ai.image-generation` binding remains a separate SiliconFlow Kolors route.

This explains why the current unified Text candidate must not be deployed to
M4 yet: doing so without fresh evidence could make the existing Text candidates
ineligible and affect title, summary, ALT, Smart Ask, and other WordPress text
or visual-understanding calls.

## Zero-cost local Ollama probes

The probes used the M4-hosted Ollama HTTP API directly and did not write Cloud
configuration or routing rows. They checked the same semantic four-step shape:
plain output, JSON output, circle recognition, and square recognition. Results
were recorded as metadata and short response classifications only; no full
model output or image base64 was persisted.

| Local model | Result | Interpretation |
| --- | --- | --- |
| `qwen3-vl:2b-instruct` | 4/4 passed | Viable local multimodal Text candidate for the current bounded probe. |
| `qwen3-vl:2b` | failed plain/JSON/circle checks | Not a valid candidate under this probe. |
| `qwen3.5:9b` with `think=false` | 4/4 passed | Model capability is sufficient when hidden reasoning is disabled. |
| `qwen3.5:9b` without `think=false` in a raw direct call | failed plain/JSON checks, image checks passed | The raw Ollama route needs the provider option. This is not the Cloud adapter path. |
| `npcink-vision:qwen35-4b-instruct-16k-v1` | non-empty but contract-mismatched plain/vision responses | A specialized image-context route, not a generic unified Text model. |

The existing Cloud `ollama_chat` adapter path already sends `think=false` for
native Ollama requests and maps bounded JSON schemas to Ollama `format`. Its
regression test is `test_ollama_native_text_disables_thinking_and_preserves_structured_output`.
The raw direct-call result above was therefore not sufficient to judge Cloud
adapter eligibility.

## Cloud adapter-equivalent qualification

After the read-only inspection, an SSH loopback tunnel was used only to route
local probe traffic to the M4 Ollama listener. The Cloud adapter and the
existing `probe_text_model` function were used; no Cloud database or M4
configuration row was changed.

| Model | Cloud adapter probe | Result |
| --- | --- | --- |
| `qwen3-vl:2b-instruct` | `endpoint_variant=ollama_chat`, four checks | `verified` |
| `qwen3.5:9b` | `endpoint_variant=ollama_chat`, four checks | `verified` |

The focused adapter and qualification tests also passed:

```text
9 passed, 101 deselected
12 passed, 311 deselected, 1 warning
```

This is local-to-M4 provider evidence through the current Cloud adapter, not
M4 Cloud database evidence, M4 candidate acceptance, or production evidence.

## Decision and boundary

Do not alter the current M4 Text binding from this checkpoint. Do not call the
paid OpenAI primary or fallback solely to manufacture composite evidence.

The evidence supports only these bounded conclusions:

- Cloud's composite qualification rule is behaving as intended;
- both `qwen3-vl:2b-instruct` and `qwen3.5:9b` passed via the existing native
  Cloud `ollama_chat` adapter; raw `qwen3.5:9b` without `think=false` is not the
  Cloud route and does not imply a new adapter feature is needed;
- the current M4 paid primary/fallback chain remains unqualified for the new
  composite rule;
- no M4 deployment should be requested yet.

WordPress remains the owner of Abilities, prompts, editor preview, review, and
final writes. Cloud remains the hosted runtime and provider-evidence layer. No
WordPress-specific model mapping was added.

## Next gate

Before M4 candidate deployment, choose one of these explicit paths:

1. obtain authorized composite evidence for the existing paid primary and
   fallback through a real acceptance budget; or
2. explicitly select two free/local Text candidates and qualify both through
   the existing native adapter and the actual Cloud binding API in an isolated
   fixture. WordPress official Ability acceptance on shared M4 is a separate
   step after approval. See the [follow-up](#follow-up-two-slot-qualification-on-merged-cloud).

The project must not silently mix these paths or treat a direct Ollama probe as
Cloud adapter, M4, or production acceptance.

## Follow-up: two-slot qualification on merged Cloud

Status on 2026-12-11: **isolated route qualification and save/readback passed**;
shared M4 Cloud was not changed or accepted. Cloud source `eb468584` on
`origin/master` contains the WordPress AI simplification (`#1496`, `840ca9eb`).
No Addon, application code, or deployment configuration changed in this step.

Use one temporary local SQLite database and the existing M4 Ollama listener
through a temporary loopback-only SSH tunnel. No model pull, paid provider
call, or shared Cloud database access is needed to repeat this check. Set a
secretless `openai_compatible` connection with just the two explicit model IDs,
`vision` model metadata (text and image-input support), and native
`endpoint_variant=ollama_chat`. Keep the normal adapter's `think=false` and
JSON schema mapping. Use the current Cloud admin API:

1. Sync the connection catalog. Attempt to save `wp-ai.short-text` with both
   candidates before qualification: the save must fail for an unverified slot.
2. `POST /internal/service/admin/runtime-profiles/capability-probe` for each
   instance with `capability=text`. Check non-cached `verified` evidence against
   the exact connection identity, model, and endpoint variant. The first
   probe must not edit the existing binding; an incomplete pair must still
   be rejected on save.
3. `PATCH /internal/service/admin/runtime-profiles` with both slots in order,
   then `GET` it back. Do not save separate vision or editor-use model lists.
   The saved Text route was set to `timeout_ms=60000`, `allow_fallback=true`;
   probe timeout was `120000`. A first dry attempt that used the probe timeout
   for the saved route was correctly rejected by the profile's 60-second cap.

| Slot | Model | Composite probe | Elapsed for all four checks |
| --- | --- | --- | --- |
| Primary | `qwen3.5:9b` | HTTP 200, `verified`, not cached | 15.08 s |
| Fallback | `qwen3-vl:2b-instruct` | HTTP 200, `verified`, not cached | 10.42 s |

The four checks are plain text, structured JSON, and two distinct synthetic
image-input cases. Both save and GET returned HTTP 200. Resolution preserved
primary and fallback order for `wp-ai.short-text`, `wp-ai.editorial`,
`wp-ai.classification`, `text.ai`, and `vision.ai`. The image-generation binding
was unchanged in the fixture. No model response text, images, credentials, or
private target addresses are retained in this record. This was not a load test
or a new fallback failure-path test; both models share the same Ollama host.
The temporary tunnel was closed after the check.

### Shared M4 handoff (approval required)

A read-only post-check still showed a healthy API (HTTP 200) running
`acceptance_state=candidate`, `source_revision=9b56974df123`, the Admin CLI
candidate, not the merged WordPress AI revision. The local `magick-ai.local`
Addon mount still points at the older `screenshot.Qdjsz8` snapshot. Addon `#393`
is merged as `2d2e913`; use matched source for the WordPress smoke instead of
assuming the runtime is loading it. Restore the original mount after the smoke
unless separately asked to keep the new one.

- Confirm handoff of the current M4 candidate before replacing it. Record the
  source, runtime fingerprints, and recoverable backup of existing bindings and
  database. `pyproject.toml` and `uv.lock` differ across the observed revisions;
  **do not assume source-only sync**. Use the documented M4 preview gates and
  the deploy path only if the runtime fingerprints require it. Do not start a
  second long-lived Cloud stack or deploy production.
- During the approved window, use the live Cloud admin API to qualify only the
  two selected native routes and save the Text binding; isolated evidence is
  not transferable to the shared connection's route fingerprint. Do not run
  the generic Ollama bootstrap to set this pair: it has a different default
  model and also touches embedding configuration. Leave Kolors and Site
  Knowledge unchanged. If the exact pair cannot become eligible or the smoke
  fails, stop and restore the prior source/bindings rather than leaving an
  unusable Text route.
- Run one official WordPress title/ALT/image-preview sample each: title and ALT
  use the Text group, image preview uses Kolors, and neither article changes
  nor new media are saved. Do not fault-inject the shared provider or add an
  image-editing or per-feature test matrix. Record the actual Cloud and Addon
  revisions after this step; promotion and production remain separate states.
