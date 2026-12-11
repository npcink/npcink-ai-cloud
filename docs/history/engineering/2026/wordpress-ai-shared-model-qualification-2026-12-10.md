# WordPress AI shared-model qualification (2026-12-10)

Status: isolated development evidence. The shared text binding was saved only
in the disposable local fixture; there was no shared M4 configuration change,
production deployment, or paid Provider test, and no merge or release follows
from this record. [Target contract](../../../wordpress-ai-standard-text-connector-contract-v1.md#unified-text-model-configuration).

## What passed

On local WordPress 7.1.4 / AI 1.5.0 with Addon candidate `f9438ae` and Cloud
candidate `3e64b114` plus the readiness correction, WP-CLI executed the official
Abilities as a local fixture user. Addon made real signed requests to isolated
Cloud, which called the existing local Ollama model through `ollama_chat`.
Both existing profiles were seeded with the same exact catalog instance,
`ollama-local-global-ollama-local-qwen2-5vl-3b`. The fixture used seeded site
authorization; this was not a fresh Portal connection or a browser acceptance.

| Official Ability | Observed result | Cloud run |
| --- | --- | --- |
| `ai/title-generation` | Plain-text Provider output, returned as a title by WordPress. | `run_2b595157eb8346f9a4e86996d50403d6` |
| `ai/slug-generation` | Request includes `output_schema` and `output_mime_type`; WordPress parsed the nonempty `slugs` array. | `run_4b9017fa58974d95b5e77b7c404d71a1` |
| `ai/alt-text-generation` | WordPress supplied a local test attachment; recognized both shapes in the image. Earlier run verified the attachment ALT remained unchanged. | `run_78dda4a4dc8b40648271491812e050f6` |

Each run succeeded on `ollama-local/qwen2.5vl:3b` with one Provider call. A
second isolated run then qualified and saved the shared text chain with the
same instance as its primary. The Cloud read-back showed that
`wp-ai.editorial`, `wp-ai.classification`, `text.ai`, and `vision.ai` inherited
the saved candidate without copying their own model choices. The follow-up
official Ability run produced these additional Cloud receipts:

| Official Ability | Cloud run | Result |
| --- | --- | --- |
| `ai/title-generation` | `run_96fcac08c4fa449a882aacfe40fc1c4f` | 200; returned a title suggestion. |
| `ai/slug-generation` | `run_a58ae19c70c24859bfd2f6b77250253d` | 200; WordPress parsed three slugs. |
| `ai/alt-text-generation` | `run_3404a12955eb4d9b9f6a814331499374` | 200; returned ALT text. |

The follow-up kept the post fields and attachment ALT unchanged. The Cloud
ledger recorded one `ollama-local/qwen2.5vl:3b` Provider call per execution,
all on the saved primary; the ALT run still had `vision.ai` / `vision`. It
used the disposable seeded authorization and local Ollama; it is not normal
Portal authorization, M4 acceptance, production evidence, or fallback proof.
No model fallback or image editing was exercised.

The reusable qualification now runs from the existing internal Admin
capability probe (`capability: text`). It tests plain output, the JSON schema,
and two different images under one overall time budget. Each dispatch has
its own spend reservation; the probe stops at the first failure, does not
retry, and stores route-bound evidence, not the inputs or model outputs.
Via the Cloud adapter and local Ollama, `qwen2.5vl:3b` passed all four checks;
the text-only `qwen2.5:3b` did not pass the image step. This is not a change
to the legacy Vision probe, non-opted-in bindings, or frontend save rules.

## What changed and why

The signed capability snapshot used to resolve **all** text profiles. In the
single-model fixture, `wp-ai.short-text` resolved but unused editorial and
classification routes were empty. WordPress hid the native text model and
rejected title and slug before inference even though native ALT worked. The
snapshot now resolves the one route associated with each advertised capability;
missing specialty routes no longer suppress ordinary text. Provider execution,
entitlement policies, and specialty admission are unchanged. After refreshing
the cached signed snapshot, the official text Abilities reached Cloud.

The initial fixture also exposed a setup detail: catalog refresh can regenerate
unmanaged bindings. Verify actual saved bindings **after** catalog refresh, then
refresh the WordPress capability snapshot. Do not compensate for an empty or
stale route by faking positive connector availability.

## Historical note: shared-chain experiment retired

The initial experiment described below is preserved for evidence only. During
follow-up implementation on December 10, 2026, the operator removed the
`share_text_candidates` user switch. The durable design is now one canonical
Text model chain plus one Image generation chain; no user-facing shared-model
mode remains. The old details are intentionally not current instructions.

## Historical Admin shared-chain surface (retired)

The historical Cloud Admin runtime-profile page exposed the same decision without
creating another model picker for every WordPress use. `wp-ai.short-text` is the
only editable source: the operator selects and verifies the primary and optional
fallback, then explicitly enables **Share this model chain**. Editorial,
classification and `vision.ai` show the inherited primary/fallback and are
read-only. Their task, execution, policy, permission and write boundaries are
not merged into the source profile.

Local Playwright coverage added two checks: an inherited consumer cannot expose
candidate radios or save controls, and enabling/disabling sharing sends a
standalone PATCH for `wp-ai.short-text` with `share_text_candidates: true` or
`false`. The complete Admin workspace suite passed 48/48 on the local fixture;
this is browser/UI evidence with mocked Admin responses, not shared M4 or
production evidence. The focused Cloud suite remains 340 passed.

## What is still gated

- The current Vision probe only checks that image input is accepted and text
  comes back. Its existing evidence does not prove that a model used the image,
  handles ordinary text, or satisfies structured output. Do not use that probe
  alone as admission to a shared text slot. Apply the same qualification to
  primary and fallback; an unavailable fallback may be left unset.
- The existing SiliconFlow adapter inherits the generic `image_edits` request;
  its provider-specific branch only handles Z-Image generation. No WordPress AI
  edit run with `Kwai-Kolors/Kolors` was verified. Its earlier live generation
  receipt is not edit evidence. Preserve the working generation binding until a
  model and adapter pass both output-image paths.
- Keep WordPress and Toolbox in charge of permissions, workflow, review and
  writes. Keep one candidate chain per model group only after the backend and
  Admin can enforce the agreed capability floor. Previously configured
  specialty policies and history were not deleted; they remain consumer-level
  execution contracts over the shared model choice.

## Reusable implementation record

- The operator opts in by saving `wp-ai.short-text` with one primary and an
  optional fallback plus `share_text_candidates=true`. The Cloud backend
  validates every populated slot against the composite `text` evidence before
  saving; the save path itself does not call a Provider.
- Runtime resolution uses the shared chain for WordPress text profiles,
  Toolbox `text.ai`, and `vision.ai`. It still keeps each profile's execution
  kind, task contract, permissions, evidence, usage and local write boundary.
- An unqualified, expired, changed-connection, or non-text-capable slot is
  filtered from runtime; a new save that includes it is rejected. Disabling the
  opt-in leaves the prior dedicated bindings available for rollback.
- A catalog refresh does not replace an operator-managed shared binding. The
  Admin API read-back reports the source profile and inherited candidates. The
  Admin page exposes the source opt-in and marks inherited candidates read-only;
  the browser proof remains local fixture evidence and does not authorize a
  shared M4 change.
- Image generation remains its own chain. Image editing remains separately
  gated until a real reference-image input, output-image decoding, and edit
  effect are verified for the exact Provider route.

Focused automated verification: 340 tests passed across connector runtime,
routing, capability qualification and budget, WordPress operation runtime,
and catalog refresh. The tests cover rejection of each unqualified slot,
save without inference, fallback eligibility after expiration, route changes,
and rollback. The simulated fallback evidence does not establish live fallback.

## Follow-up native image-generation evidence — 2026-12-11

The paired Addon history record is `docs/history/wordpress-ai-image-generation-native-acceptance-2026-12-10.md`
in `npcink-cloud-addon`. The runtime was the existing M4 Preview `628747e474ba`
(clean), queried read-only. WordPress 7.1.4 / AI 1.5.0 ran the installed Addon
0.4.5 acceptance snapshot, not the full source candidate. No new M4
deployment or setting change was made.

The matched Cloud receipts are:

| Request | Cloud run | Provider | Model | Status | Artifact evidence |
| --- | --- | --- | --- | --- | --- |
| 2026-12-11 01:53 Asia/Shanghai, CLI acceptance | `run_67227c2cbdc74f76bbc499659a5b3127` | `siliconflow` | `siliconflow/Kwai-Kolors/Kolors` | succeeded | one call, zero retries/fallback; 1024×1024 PNG, delivery ACK and byte verification |
| 2026-12-11 09:15 Asia/Shanghai, official page retry | `run_addc5ba3f76542d18f3819a25cc1e062` | `siliconflow` | `siliconflow/Kwai-Kolors/Kolors` | succeeded | one call, zero retries/fallback; 1024×1024 PNG, delivery ACK and byte verification |

The preceding run `run_5b9a0ca45b85429184a6b7761d25bbc3` (09:13 Asia/Shanghai)
reached the same Provider/model, but Cloud logged `host_resolution_failed` for
`s3.siliconflow.cn` before artifact materialization. The provider call was not
retried automatically and there was no fallback. A DNS check in the existing
API container resolved the same host afterward; one explicit browser retry
succeeded. This proves recovery on that attempt, not a permanent DNS fix.
Do not widen the output-host allowlist, weaken public-address checks, or
resubmit generation automatically after a Provider call succeeds. If it
recurs, correlate by `run_id` and record resolver errors and elapsed time in
the API container before changing infrastructure. The preview was visibly
rendered; `Save to Media Library` was not pressed and image editing was not run.

### Candidate verification and deployment prerequisite

- Cloud: the broad changed-seam backend suite passed 754 tests (one Starlette
  deprecation warning); changed Python correctness/type, Admin UI and document
  reachability gates passed. Local Admin runtime-profile Playwright fixture
  passed 46/46, including the 1440px and 1056px PC widths.
- Addon: `composer run test:all` passed. The receipt helper reports only PNG,
  JPEG, or WebP dimensions, bytes and checksum on the image result. Malformed
  or raw artifact envelopes are omitted, not logged verbatim.
- Cross-repo boundary: retired native operation IDs remain only as rejects;
  the separately registered factual and specialty contracts retain their own
  policies; image editing is not in the generation probe. No new runtime URL,
  third model group, WordPress prompt owner, or write path was added.
- **Do not blindly sync the candidate to M4.** The read-only M4 audit on
  December 11 found 2 configured `wp-ai.short-text` slots and zero composite
  `text` evidence rows for them. The candidate would filter both slots,
  affecting native text and other consumers including ALT and Smart Ask. On an
  isolated copy, qualify each proposed slot against the exact provider route
  (plain text, schema, image understanding), read back the effective chain,
  and check native text and ALT before scheduling any shared M4 cutover.
  Preserve the existing saved binding information and last accepted runtime
  for rollback; do not auto-qualify or replay live requests on rollout.

Local test and browser evidence are not exact-SHA CI, M4 acceptance of the
unified-model candidate, a merge, production, or human acceptance. The
existing M4 evidence covers only the observed installed image-generation path.
