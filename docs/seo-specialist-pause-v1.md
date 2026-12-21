# SEO Specialist Runtime Pause

> 内部开发更新：下文关于运营顾问和专项 SEO 的暂停、历史读取与恢复方式已失效。以[移除记录](paused-capabilities/README.md)为准。其他暂停项不变。

Status: merged implementation; production-source candidate validated, 2026-10-19.
This status does not claim that the production server has loaded the change.

Cloud temporarily rejects dedicated SEO/AEO/GEO tasks at the WordPress
operation contract boundary, with `wordpress_operation.feature_paused` (HTTP
400). The check precedes both legacy task handling and task-contract validation,
so a local task contract does not bypass availability. Local Ability definitions,
WordPress approvals and final writes remain outside Cloud.

The paused identifiers are recorded in `PAUSED_DISCOVERABILITY_TASKS` in
`app/domain/wordpress_ai_connector/contracts.py`. Ordinary title, summary,
excerpt, translation, classification, slug and ALT tasks stay available. This
is a runtime availability list, not an Ability registry or prompt-keyword ban.
An article or image request may still discuss SEO as ordinary subject matter.

SEO-only editorial review is refused. Mixed review retains grammar,
readability and accessibility; result normalization removes specialist review
types. New Nightly inspection results use `nightly_content_quality_score.v3`
and do not penalize absent or short SEO descriptions. Existing v2 results are
not rewritten, and result/history read endpoints remain unchanged.

There is no migration, destructive cleanup, data backfill, new service or
runtime configuration. Existing specialist implementations remain for a future
reviewed restoration. Restore by reverting this focused change and repeating
the current contract, consumer and runtime gates; do not treat old approvals,
caches or historical scores as new execution permission.

The corresponding product and transport pause belongs to Workflow Toolbox and
Cloud Addon. Toolkit, Core, Adapter and Eval are not modified by this task, so
this record does not claim a platform-wide SEO write prohibition. See the
[three-repository implementation record](../../npcink-workflow-toolbox/docs/seo-specialist-pause-implementation-2026-10-18.md)
for the exact evidence state and remaining runtime limitations.

Cross-repo task-id / runtime-key对照, error-code differences, publish order
(Cloud → Addon → Toolbox), and smoke matrix row map (Cloud owns **D7–D8, C6,
A5, M5**) live in the
[Cross-repo对照 section of reversible-feature-pauses-v1.md](reversible-feature-pauses-v1.md#cross-repo对照-parallel-lists).
Addon inventory (Tables A–C):
[npcink-cloud-addon `docs/reversible-feature-pauses-v1.md`](https://github.com/npcink/npcink-cloud-addon/blob/master/docs/reversible-feature-pauses-v1.md)
via [Addon PR #309](https://github.com/npcink/npcink-cloud-addon/pull/309) until
merge. Addon has no `$paused_specialist_tasks` property — the ten ids are
inline in `Npcink_Cloud_Discoverability_Pause::is_task_paused()`. This
document does not authorize unfreeze.

已注册任务投影中的 `seo_headline` 同样属于暂停任务；通用自定义任务投影仍可传输。回归使用通用 article_headline 正向样例和 SEO 别名零调用负向样例，避免依靠旧的 SEO 成功样例证明暂停完整。

## Merge and Deferred Deployment Record

Implementation [PR #1141](https://github.com/npcink/npcink-ai-cloud/pull/1141)
merged into master. Isolated production-source
[PR #1143](https://github.com/npcink/npcink-ai-cloud/pull/1143) merged as
`16747c401d2d1fc9d07bfbf5c530d3aca4a9cfa4`; its tree matches the reviewed
candidate. Exact production CI, CodeQL, image-scan policy, bundle archive
verification and metadata preflight passed. Production deployment was deferred;
the observed installed baseline was `b8cc6049`.

The verified candidate bundle SHA-256 is
`5891faec512cb256ecf775b25a8f2b17debf3d69a372b88cffe0e3115c8940cf`;
artifact 12147245141 belongs to
[CI run 39155089398](https://github.com/npcink/npcink-ai-cloud/actions/runs/39155089398).
The verified offline b8 rollback bundle SHA-256 is
`641bf54c7c2a052464f8f9dde42f951bca3c986afe725770f60eae8ea60cc898`.
These are dated identities, not a guarantee of future artifact availability.

The historical baseline
[smoke run](https://github.com/npcink/npcink-ai-cloud/actions/runs/39154517793)
expected readiness `200` and recorded `403`. Preserve this as a failed check
for that run, not as evidence of a current outage, an accepted release, or the
cause of the denial. An unauthenticated public probe is not the formal
readiness check: the [release checklist](../deploy/RELEASE_CHECKLIST.md#5-formal-release-smoke)
distinguishes public liveness from readiness with internal authorization.
Use the [current release policy](cloud-production-release-policy-v1.md) for
exact-revision smoke and rollout requirements.

At that checkpoint the 17 Redis/Nginx scan exceptions were set to expire on
2026-10-25 UTC; policy passed with zero unallowlisted blocking findings, not
zero vulnerabilities. These historical results neither authorize deployment
nor prove current scan validity, host image mappings, or rollback compatibility.
