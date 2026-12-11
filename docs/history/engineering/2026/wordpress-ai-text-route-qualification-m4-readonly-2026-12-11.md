# WordPress AI Text route qualification and M4 read-only inspection (2026-12-11)

Status: read-only development evidence. No M4 source sync, database mutation,
Provider configuration change, pull request, merge, or production operation was
performed by this checkpoint.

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
- one local multimodal model currently passes the probe;
- a second local model may pass only after a separately reviewed adapter
  option, which is not part of this qualification checkpoint;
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
2. explicitly select two free/local Text candidates and implement only the
   minimal adapter option needed for their exact route, then qualify both in an
   isolated Cloud fixture and validate WordPress official Abilities.

The project must not silently mix these paths or treat a direct Ollama probe as
Cloud adapter, M4, or production acceptance.
