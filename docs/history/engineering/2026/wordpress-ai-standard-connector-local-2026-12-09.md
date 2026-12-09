# WordPress AI connector: local real-model check, 2026-12-09

Historical evidence, not a release decision. The disposable PC-browser site ran
WordPress 7.1.4 and the official AI plugin 1.5.0 with the matched local Addon
and Cloud candidates. No Toolbox, synthetic provider response, shared M4 or
production environment was used. The site's one-time key and binding were
seeded locally; Addon made a real signed entitlement read and model requests.
This does not test the Portal authorization or connection handshake.

The text source was the first five prose paragraphs of the published OSS Upload
article (npc.ink, article 399), copied into an isolated draft. All three text
actions ran from the official editor UI and sent only `source_text` and
`system_instruction` in the `text_generation` contract. The Cloud profile was
`wp-ai.short-text` with `ollama-local/qwen2.5:3b`; there was no per-button model
configuration. ALT used the unchanged source-upload and `vision.ai` path on
`ollama-local/qwen2.5vl:3b` with a simple two-shape image as a known input.

| WordPress button | Cloud run ID | Provider time | Input/output tokens | WordPress result |
| --- | --- | ---: | ---: | --- |
| Generate title | `run_9e8b8bd992154d93ab0413035c4e9e0a` | 2,465 ms | 504 / 15 | Review dialog; not inserted. Identified the plugin and OSS media library, but framed the specific storage benefit vaguely as optimization. |
| Generate excerpt | `run_a0a0d32943d1443b9014bcfa36997e34` | 1,774 ms | 622 / 44 | Applied and persisted to the draft. Covered OSS-backed storage, custom directories, HTTPS/CDN and reduced server storage pressure. |
| Generate Summary | `run_b69505f2e2d946a290c83da94c14d1bb` | 4,115 ms | 626 / 138 | Inserted a summary block that persisted to the draft. Largely grounded in the sample but repeated the central claims across two paragraphs. |
| Generate ALT | `run_55738f201b4c44c8b238b34b8b45b371` | 3,680 ms | 1,096 / 9 | Correctly identified a red circle and a blue square; filled the media form, but the attachment ALT was not saved. |

All four model runs succeeded, each with one recorded Provider call and no
retry or fallback. Cloud recorded run and token usage. These times are Provider
latency only. No paid inference, real billing, or credit settlement was tested.
No Publish action was taken and the article remained a draft. The browser
applied the two summary outputs; neither Addon nor Cloud wrote to WordPress.
Automatic draft updates are not human adoption.

The official Generate Image page correctly displayed that it needed an
image-generation connector. Signed Cloud capability data reported
`no_eligible_model`; no image-generation inference took place. This is
unavailable-state evidence, not successful image generation. Next use an
eligible image model for one native generation check. Keep ALT separate
unless a selected text model passes image-input verification. Judge editorial
quality with representative drafts and human review before considering any
per-feature logic. The [connector retirement record](../../../wordpress-ai-standard-text-connector-contract-v1.md#retirement-record)
preserves the previous mappings and restoration criteria.
