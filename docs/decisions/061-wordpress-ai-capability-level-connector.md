# ADR-061: Use a capability-level WordPress AI text connector

**Status:** Implemented in local development source; not released.

## Context

The existing WordPress integration projects individual editor Abilities into
Cloud tasks, carrying scene-specific prompts, output checks, routing, and in
some cases Site Knowledge style references. Earlier work included draft-aware
or style-aware titles, excerpt projection, rewrite-length and translation
structure checks, and Ability-specific output extraction. That helped establish
the initial loop, but makes each new native editor feature a cross-repository
change.
The [legacy compatibility matrix](../wordpress-ai-capability-compatibility-matrix-v1.md)
preserves the mapping and evaluation record. It is not a backlog for new features.

## Decision

Expose bounded text generation behind the existing Npcink Cloud card in
WordPress **Settings → Connectors** (`wp-admin/options-connectors.php`). The
page is the connection entry, not an inference URL. WordPress owns the Ability,
prompt, schema, output interpretation, review and final write. Addon preserves the
host's caller approval and validated local context, and signs the bounded request.
Cloud owns model execution and routing, site authorization and quota, run IDs and
usage. It does not infer a task from the prompt, add editor-specific instructions,
fetch style context, or write WordPress content. See the [candidate contract and
rollout gates](../wordpress-ai-standard-text-connector-contract-v1.md).

On 2026-12-09 the operator approved direct simplification in local development.
Addon defaults to standard text and removes its native per-feature branch and
temporary flag. Receipt recovery is generalized, not removed. Use matching
Cloud and Addon builds; do not retry an uncertain dispatch through legacy.
Specialty pauses, Editorial Notes, Toolbox and artifact-backed Vision remain.
The development-only compatibility phase ends with the paired retirement:
remove dispatch for legacy native text task IDs, including projected forms, and
remove optional writing-style lookup and its evaluator. This is a scoped
exception to the normal transition window, not a new version gate. Keep the
explicit registered Ability path used by Toolbox factual answers and its
required evidence validation.
Cloud's default model configuration is text and image generation, each with one
primary and one optional fallback. See the
[retirement record](../wordpress-ai-standard-text-connector-contract-v1.md#retirement-record).

## Revisit only with evidence

Reintroduce a scene enhancement only for a recurring editor problem that native
configuration cannot handle, with measured improvement in adoption or edit effort
and explicit ownership, privacy and rollback. One successful model invocation or
one weak answer is not sufficient. Prefer implementing instructions and adoption
policy in WordPress rather than maintaining a second prompt in Cloud.
