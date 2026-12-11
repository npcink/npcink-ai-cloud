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

For this connector milestone, pass on **technical usability from the official
WordPress AI plugin**, not editorial value:

1. Start with normal site authorization through the Addon and Portal (not seeded
   signing credentials); the intended capability must be available in the native UI.
2. Invoke one representative native action per capability under test. Match the
   signed request to a Cloud `run_id` and verify the actual model and outcome. A
   connection card, HTTP 200 or a synthetic provider reply alone is not sufficient.
3. Verify the native UI can parse and display or use the returned result. For
   image generation, verify preview and explicit WordPress-local save separately.
   This checks behavior, not whether an editor likes, adopts or saves time with
   the output. No task-by-task mapping or editorial scoring is required.

Local source defaults to `text_generation` in the Addon. Cloud Admin → Runtime
Profiles offers two model configurations: **Text model** (`wp-ai.short-text`) and
**Image generation model** (`wp-ai.image-generation`). Both reuse existing settings and
verification; no new tables, routes or per-button selection. Text availability
alone does not prove image input. ALT and media recognition retain the
`vision.ai` execution contract and always use the Text model candidates.
Image editing stays paused and is not qualified by the generation probe.

### Unified text-model configuration

The final Admin model concept is deliberately smaller than the WordPress task
catalog: configure one **Text model** chain (primary plus optional fallback)
and one **Image generation model** chain. The Text chain is the canonical
candidate source for plain text, structured output, and multimodal image-to-text
understanding. This includes titles, summaries, translation, rewriting, ALT,
Editorial Notes, Smart Ask and other WordPress text/vision consumers.

The former `share_text_candidates` switch and per-use candidate ownership were
an implementation experiment, not a product contract. They are removed from the
current save payload and projection. Consumer profiles still retain their task,
execution, permission, evidence, usage and WordPress write contracts, but they
cannot choose another model chain. Existing local rows containing the retired
field are ignored when resolving runtime; the next Text model save rewrites the
canonical selection policy without that field.

Image generation remains independent. Image editing remains deferred; its
separate endpoint and input/output contract is retained but not part of this
phase's acceptance.


### Provider attempts

Standard text and native connector image generation use at most one attempt per
saved slot, in order. A filtered-out primary can only be replaced by an enabled
fallback, which is recorded as fallback. After dispatch only a missing endpoint
or explicitly recorded upstream HTTP 503 qualifies. Timeout, network failure,
ambiguous gateway responses, auth, rate/credit/budget limits, content refusal
and invalid output do not redispatch. Failed attempts and the resulting model
and usage use existing records. Toolbox image calls and still-supported
registered capabilities keep their own routing and write boundaries.

Isolated WordPress 7.1.4 / AI 1.5.0 exercised seven native Abilities with
synthetic replies and no flag. The
[2026-12-09 real local model check](history/engineering/2026/wordpress-ai-standard-connector-local-2026-12-09.md)
then verified native title, excerpt and body-summary buttons on the same text
route, and ALT on the existing vision route. Image generation had no eligible
local model. A later [development closeout](history/engineering/2026/wordpress-ai-capability-connector-closeout-2026-12-09.md)
verified Portal authorization and native Kolors preview and explicit save with
the M4 candidate, and native summary display on a normally authorized site
using real Ollama in a separate M4 instance of the candidate. Earlier local
Ollama samples used seeded credentials and are not evidence of normal site
authorization. Neither M4 check establishes paid settlement or production
readiness; the isolated text result does not establish unified M4 text routing.
Use matched builds in development. If a release is separately approved, deploy
Cloud first and roll back Addon first. Do not retry a request whose original
dispatch is unknown.

### Development smoke checklist

Use this checklist when a relevant WordPress, official AI, Addon or Cloud change
can affect an existing capability. Test the affected row; repeat authorization
when the authorization path changes or the fixture is new.

| Check | Action and pass condition |
| --- | --- |
| Target and route | Record WordPress and AI plugin versions, the Addon mounted source or package, Cloud source revision or source package, and the environment. Use an isolated development instance without shared credentials when the selected Text model binding is unsuitable. Verify the resolved model and any reachable fallback before clicking. For a no-cost smoke, stop if any reachable route is not approved for that test. |
| Normal authorization | Start disconnected. Enter through the Addon, confirm in Portal and return to WordPress. Verify the Addon connection and the card in Settings → Connectors. No seeded site keys. Use a canonical test site URL without a non-default port; compare it to the bound site URL if Cloud rejects the signed site. |
| Text generation | Create a synthetic draft longer than the validated plugin's summary minimum (250 characters in AI 1.5.0). Enable the native summary feature if needed, click once and confirm the native summary block shows nonempty text. Match the Cloud `run_id` returned to WordPress to the successful run and provider call for `wp-ai.short-text`; record the actual model, attempts and fallback. Do not save or publish the draft. |
| Image generation | In Media → Generate Image, enter a synthetic prompt and confirm a decodable preview and the `wp-ai.image-generation` run. Check the preview creates no attachment; intentionally save once using the official UI and verify one WordPress attachment, with bytes matching the Cloud artifact. |
| Closeout | Keep only the run ID, model, status, attempts, versions and UI evidence needed to reproduce the result; do not retain credentials, request bodies or customer content. On an error, check for a run or attempt before repeating the action. Record local, isolated M4, shared M4 and production evidence separately. |

Do not rerun title, excerpt, rewrite or translation just to repeat a Text model
capability check. ALT and other image-input paths are not covered by
either row; verify them separately if that capability changes or enters scope.

## Retirement record

The [legacy mapping matrix](wordpress-ai-capability-compatibility-matrix-v1.md)
preserves original request fields, routing and evaluation evidence. Inspect
Cloud's previous implementation at Git `5eab5127` and Addon's previous scene
implementation at `8417ed184b4a45dac42c47d1334e228fc3e7920b`.

| Disposition | Previous path | Replacement or reason to restore |
| --- | --- | --- |
| Retired, with no redispatch or version gate | Editor Ability → Addon task projection → `app/domain/wordpress_ai_connector/routing_profiles.py` → `runtime.py` prompt preparation, style reference lookup, translation structure and output checks. The retired identifiers remain only to reject old requests, including requests with a valid task projection. | With no external consumers of these development routes, use the native prompt and schema with `text_generation`. Do not add another Cloud task when upstream adds a text button. |
| Removed style-context runtime | Cloud `generation_context.py` built task-bound references and applied relevance, dedupe and context budgets. Addon supplied an opt-in hint and a paired evaluator compared variants. | The prompt belongs to WordPress. Keep historical evidence and public Site Knowledge delivery; neither requires injecting writing style into native model calls. |
| Kept explicit registered capabilities | Toolbox site content answer uses `site_answer` with `site_knowledge_evidence` through the registered Ability helper. Editorial Notes, artifact-backed ALT, Smart Ask and media paths have separate contracts. | Preserve factual retrieval, citation validation, run history and pauses. Text/vision consumers now use the canonical Text model candidates. These are not aliases for old native text. |
| Moved out of the default view; not deleted | `frontend/src/app/admin/runtime-profiles/page.tsx` displayed all uses in one table. | Open **Usage details** (用途详情) or the existing `?profile=…` link for editorial (including Smart Ask), classification, Vision, image editing and paused audio. Keep consumer-specific policy, evidence and pauses; text/vision candidate editing lives only under **Text model**. Promote a profile only when the operator needs it regularly. |
| Replaced retry behavior for two native capabilities | `app/domain/runtime/provider_execution.py` applied the generic candidate retry and fallback taxonomy. | Use fixed slots and the bounded rule above. Restore other behavior only with evidence of improved recovery and no duplicate work or charges. |
