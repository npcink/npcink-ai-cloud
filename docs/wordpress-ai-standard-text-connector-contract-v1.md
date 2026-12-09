# WordPress AI standard text connector — development candidate

The existing connector uses `cloud_connector_runtime.v1` with a
`wordpress_operation.v1` operation. The candidate adds `task: text_generation`.
It is not a new endpoint, generic chat API, or claim of current production support.

| Request field | Contract |
| --- | --- |
| `source_text` | Required; the AI Client's single user prompt, up to 50,000 characters, not a reconstruction from post metadata. |
| `system_instruction` | Optional string, up to 12,000 characters, kept separate from user content. |
| `output_mime_type` | Optional `text/plain` or `application/json`. |
| `output_schema` | Optional, nonempty JSON object, up to 12,000 compact UTF-8 bytes; implies JSON output and cannot accompany `text/plain`. |
| `max_tokens`, `temperature` | Optional integer 1–16,384, finite number 0–2 respectively. One output candidate only. |

Outer whitespace is trimmed. Existing Addon/Cloud transport and model capacity
limits still apply. The schema describes output, not tools or instructions: Cloud
passes a format constraint to the adapter and checks JSON syntax and the existing
structural schema subset (basic types, properties and bounds). It does not
implement a second full schema engine or rewrite the result. JSON MIME without a
schema requires an object. The WordPress parser and review remain authoritative.

The operation admits only the listed fields: no task projection or scene gate,
Site Knowledge reference, conversation history, tools, credentials, site
identity overrides or write controls. The runtime can construct internal system
and user messages; callers cannot supply that wire shape. It uses existing
`wp-ai.short-text` routing, signed site binding, entitlement and usage paths,
PII posture, and the task-bound suggestion-only result envelope. Errors preserve
Cloud run evidence when available. Definite and ambiguous failures do not trigger
a legacy re-dispatch in the same request.

## Execution and verification

Local source defaults to `text_generation` in the Addon. Cloud Admin → Runtime
Profiles presents **Text model** (`wp-ai.short-text`) and **Image generation
model** (`wp-ai.image-generation`) first. Both reuse existing settings and
verification; no new tables, routes or per-button selection. Text availability
does not prove image input. ALT and media recognition remain on verified
`vision.ai`, even if the same multimodal model can serve both profiles. Image
editing keeps its distinct input/output capability check.

Standard text and native connector image generation use at most one attempt per
saved slot, in order. A filtered-out primary can only be replaced by an enabled
fallback, which is recorded as fallback. After dispatch only a missing endpoint
or explicitly recorded upstream HTTP 503 qualifies. Timeout, network failure,
ambiguous gateway responses, auth, rate/credit/budget limits, content refusal
and invalid output do not redispatch. Failed attempts and the resulting model
and usage use existing records. Toolbox image calls and legacy connector tasks
keep their execution behavior.

Isolated WordPress 7.1.4 / AI 1.5.0 exercised seven native Abilities with
synthetic replies and no flag. The
[2026-12-09 real local model check](history/engineering/2026/wordpress-ai-standard-connector-local-2026-12-09.md)
then verified native title, excerpt and body-summary buttons on the same text
route, and ALT on the existing vision route. Image generation had no eligible
local model. A later [development closeout](history/engineering/2026/wordpress-ai-capability-connector-closeout-2026-12-09.md)
verified Portal authorization and native Kolors preview and explicit save with
the M4 candidate; three editorial samples ran separately with local Ollama.
Neither establishes human adoption, paid settlement or production readiness.
Use matched builds in development. If a release is separately approved, deploy
Cloud first and roll back Addon first. Do not retry a request whose original
dispatch is unknown.

## Retirement record

The [legacy mapping matrix](wordpress-ai-capability-compatibility-matrix-v1.md)
preserves original request fields, routing and evaluation evidence. Inspect
Cloud's previous implementation at Git `5eab5127` and Addon's previous scene
implementation at `8417ed184b4a45dac42c47d1334e228fc3e7920b`.

| Disposition | Previous path | Replacement or reason to restore |
| --- | --- | --- |
| Stopped for native text; retained for registered callers | Editor Ability → Addon task projection → `app/domain/wordpress_ai_connector/routing_profiles.py` → `runtime.py` prompt preparation, style reference lookup, translation structure and output checks. | Use the native prompt and schema with `text_generation`; do not add another task when upstream adds a text button. Revisit only for repeated editor failures with measured improvement in correction effort or adoption. |
| Moved out of the default view; not deleted | `frontend/src/app/admin/runtime-profiles/page.tsx` displayed all uses in one table. | Open **Compatibility profiles** or use the existing `?profile=…` URL for editorial (including Smart Ask), classification, Vision, image editing and paused audio. Keep existing settings, evidence and pauses. Promote a profile only when the operator needs it regularly. |
| Replaced retry behavior for two native capabilities | `app/domain/runtime/provider_execution.py` applied the generic candidate retry and fallback taxonomy. | Use fixed slots and the bounded rule above. Restore other behavior only with evidence of improved recovery and no duplicate work or charges. |
