# Cloud Production Release Policy v1

Status: active lightweight gate.

Purpose: define the low-cost production release rules for the current early
validation phase. In the current single-operator model, the exact manual
workflow confirmation is the visible human gate; a second Environment reviewer
is deferred until another independent reviewer would provide real protection.

## Scope

This policy covers changes that may reach `https://cloud.npc.ink`.

It does not create a second WordPress control plane, approval system, ability
registry, workflow registry, local prompt truth, or local runtime-policy
authority. Cloud remains the hosted runtime/service-plane layer and may own
the hosted provider connections, credentials, routing, and execution required
by that runtime.

## Branch Model

- `master` is the development integration branch.
- `production` is the production release source.
- feature and fix branches merge to `master` first.
- production releases are promoted from `master` to `production`.
- **Current release state (2026-10-06): the operator has authorized resuming
  production-candidate validation and preparation of a fresh promotion PR.**
  Actual server deployment remains separately gated by the final exact-SHA
  operator confirmation; no server cutover is authorized by this status.
  The Portal capacity/context restoration reached master through PR #865;
  current registration/Free browser evidence reached master through PR #1073,
  followed by test repair PR #1074 and green exact-master CI. Resume through
  the remaining applicable gates in
  `history/production/2026/pre-production-release-pause-and-user-experience-consolidation-closeout-2026-08-21.md` §7,
  using fresh image security evidence instead of retired CVE exceptions.
  Current scope and evidence limits are recorded in
  [Production Release Readiness Plan](production-release-readiness-plan-2026-10-06.md).

Do not directly edit production application code on the server. Production
database credentials and runtime root secrets are authoritative only in the
protected structured configuration under `shared/config/`; they are never
copied into `.env.deploy`. The deploy environment remains a protected source
for non-secret host, edge, provider, and runtime-tuning inputs. Database-target
or runtime-root changes require their governed operator procedure, not an
in-place Compose restart. Other server-side changes are limited to the
documented first-install/key-rotation helpers and emergency break-glass fixes
that must be backported to Git immediately.

The former P1-E06 Edge-readiness handoff exception is closed as an ordinary
deployment dependency by the PostgreSQL 18 reset. Its evidence and procedure
remain documented in the historical section below; they do not authorize an
active-env edit and are not prerequisites for a fresh PG18 installation or a
later PG18 deployment.

Branch divergence is expected: `production` records the promoted source while
`master` continues development. A production-only patch must not remain an
unexplained long-term fork. Before the next promotion, classify it as already
equivalent on `master`, forward-port it to `master`, or document why the old
deployment behavior is obsolete. Do not merge the accumulated `production`
history back into `master` merely to make the branch graph look aligned.

### Cumulative release baseline

A promotion does not prove installation. Production CI computes the exact
two-revision diff from the last evidenced successful runtime deployment to the
new production SHA, rather than from the previous production push. The bounded
read-only resolver inspects up to 20 recent `Deploy Production` dispatches
and validates the retained runtime timing artifact against the repository, run,
SHA, action, exit status, and successful remote sequence. It needs only Actions
read permission, never production SSH credentials. A `no_deploy` or static
dispatch does not advance the managed runtime baseline.
An active, failed, or cancelled attempt newer than the proven runtime baseline
stops planning: a failed workflow may already have changed the installed release.
The cancelled-upload reconciliation is the separately reviewed, bounded
workstation observation described below; cancellation alone is never evidence
that the host was unchanged. A failed backend tag-finalization has its own
reviewed cleanup reconciliation below; failure alone never proves installation.

Dispatches without timing evidence are skipped only when their exact successful
production CI artifact proves a `no_deploy` or static plan. Missing runtime
evidence, malformed evidence, or a baseline outside the candidate's ancestry
stops plan generation. Artifact retention is an evidence window, not a
permanent deployment registry. After expiration or an out-of-band rollback,
re-establish the installed baseline read-only and repair the evidence in a
separately reviewed change; do not substitute the previous push or hand-edit a
verified bundle. For expired timing artifacts, the resolver may use the reviewed
`.github/production-baseline-recovery.json` observation for at most seven days.
It binds the actual installed source/tree and manifest/observation hashes to the
exact successful deployment run, attempt and update time. It is consulted only
when retained runtime evidence is missing, never when it is malformed. A newer
unproven attempt, rerun, mismatch, future observation or expired window still
blocks planning. This planning recovery neither modifies the host nor authorizes
deployment; the current installed manifest must be checked again at release time.

An operator-authorized standard-script workstation activation has a different
evidence origin from an Actions deployment. Reconcile it in a separately reviewed
change using `.github/production-workstation-baseline.json` and its sanitized
`production-baseline-observations/` sibling; do not rewrite the old recovery
receipt or fabricate a successful Actions dispatch. Bind the installed full
source/tree, exact manifest and bundle hashes, protected activation-log hash,
fresh read-only operational/public health and seven-container observation to the
latest successful Actions run ID, SHA, attempt and update time. Keep original
logs and credentials off-repository. Checksums bind reviewed bytes; review of
the protected originals establishes provenance, not the checksums themselves.

Schema `npcink.production_workstation_baseline.v2` additionally permits the exact
latest **completed, cancelled bundle upload**, with no retained runtime timing
artifact, to anchor a later successful workstation activation of the **same
source SHA**. Bind its run ID, SHA, attempt, update time, status and conclusion;
the activation completion must be strictly after that update and no later than
the fresh observation. Its matching v2 observation also binds the protected
cancelled log hash, last phase `upload deploy bundle`, and reviewed fact that
remote installation never started. Require installation acceptance, no one-off
lock, the matching public revision and exact-bundle image proof for all seven
containers in addition to the existing health checks. Any retained runtime
timing artifact at this cancelled anchor requires separate review and blocks
this path. Active or failed attempts, another SHA, reruns, changed/missing
anchors, an activation before cancellation, and any newer unproven attempt
remain blocked. The v1 successful-Actions anchor remains supported. Neither
schema repairs or relabels the cancelled Actions run as successful.

A failed backend deployment that reached `finalize-rollback-image-tags` may be
reconciled for planning by `.github/production-cleanup-baseline.json` (schema
`npcink.production_cleanup_baseline.v1`) and its checksum-bound sanitized
observation. Bind the exact failed Actions run ID, SHA, attempt, update time,
status, conclusion and workflow identity, retained failed backend timing hash,
installed source/tree, manifest/bundle, original failure marker, and reviewed
cleanup helper source/output hashes. The independently reviewed originals must
prove that the failure was tag finalization, not migration or service startup.
The cleanup must finish after the failed run, preserve all seven intended service
identities (including backend-preserved Redis), and record zero service switches,
migration attempts and Provider calls. Require a later independent operational/
public revision check, installation completion, no deployment/failure/one-off
locks, and seven healthy running containers with no restart or OOM. Keep the
observation window at most seven days; missing/changed retained timing, stale
evidence, another attempt or any newer unproven deployment still blocks planning.
Retain the failed Actions conclusion and any unexecuted formal smoke separately.
This read-only reconciliation authorizes neither host recovery nor deployment;
the cleanup itself requires its own exact human authorization. Do not reuse the
cancelled-upload schema or extend dates without a fresh observation and review.

This workstation observation is valid for at most seven days. The resolver
validates any retained runtime/CI artifacts first; malformed artifacts, changed
or missing anchors, unhealthy observations and newer unproven attempts still
stop planning. A matching reviewed observation may reconcile missing historical
artifacts. Later proven non-runtime dispatches do not advance this baseline; a
later evidenced runtime deployment supersedes it, even after its window expires.
If no later evidenced runtime has superseded it, renew an expired observation
through another read-only check and reviewed change; never just extend its date.
This repairs planning only: host acceptance/finalize, promotion, deployment and
current-manifest checks remain separate gates requiring their existing authority.

Before preserving either application image, the deployment
script requires the current managed manifest source revision to equal the plan
base. A mismatch stops before service mutation or migration. A full plan retains
the existing complete replacement and rollback protections.

For the 2026-10-17 isolated candidate, installed source `2af0074` to the frozen
application candidate comprises the original 91 paths plus the three Milvus
isolation paths: 94 application paths. The separately reviewed cumulative-plan
repair adds seven tool/test/policy paths, giving 101 paths in the complete release
diff. Report their union explicitly; do not call the expanded Git diff 94 paths.
PR #1133 and migration 0088 remain outside
this release envelope.

## Current Promotion Gates

Before merging a feature or fix to `master`, record the focused module and
non-goals, confirm the Cloud/WordPress ownership boundary, keep secrets out of
Git, and run the narrowest relevant local gates plus CI. Before promoting
`master` to `production`, additionally require:

- green CI for the exact `master` commit and an intentional release scope;
- the applicable release checklist, exact-bundle evidence, known rollback
  boundary, and no direct server code edit as source truth;
- before migrating existing user/site data or enabling real-user Portal access,
  a read-only ownership inventory uses counts and opaque IDs only; ambiguous
  multi-user sites remain unbound and fail closed, and their presence stops the
  release rather than triggering inferred or automatic assignment;
- protected server-side configuration and credentials absent from the release
  archive, GitHub logs, process arguments, and `.env.deploy`;
- the production-promotion PR sentence
  `Approved for production validation by operator.`;
- manual production workflow dispatch with the exact operator confirmation
  after the exact `production` revision passes CI. In the current
  single-operator AI-development model, this dispatch confirmation is the one
  human production authorization; the Environment retains secrets and branch
  policy but does not add a second hidden reviewer wait.

The temporary Python and Node CVE exceptions are retired. Production images
must use the digest-locked candidates recorded in
`deploy/image-lock/production-images.json`. The six OpenSSL
`CVE-2026-14456` exceptions expired on `2026-09-19` and are retired as of
2026-09-20. They covered `libcrypto3`/`libssl3` version `3.5.7-r0` in `api`,
`frontend`, and `nginx`. The seventeen redis/nginx exceptions expired on
2026-10-25 and were retired on 2026-10-27.

2026-12-31 operator decision: internal development only. The shared scanner
still reports these five High findings (API scan job 163805399322); this is
risk acceptance, not a fix or a finding of non-applicability. Reachability is
unverified. Do not promote or deploy to production with these entries.
Stop on exposure change, a fixed package or expiry; remove the corresponding
entries and markers, rebuild and rescan the exact image before proceeding.
No automatic renewal. Historical first-install denials remain unchanged:
these findings grant no approval for earlier Python or Node exceptions.

Active image CVE exception: api CVE-2026-120664 libcrypto3 3.5.10-r0 through 2027-01-30 (UTC).
Active image CVE exception: api CVE-2026-120664 libssl3 3.5.10-r0 through 2027-01-30 (UTC).
Active image CVE exception: api CVE-2026-157324 busybox 1.37.0-r35 through 2027-01-30 (UTC).
Active image CVE exception: api CVE-2026-157324 busybox-binsh 1.37.0-r35 through 2027-01-30 (UTC).
Active image CVE exception: api CVE-2026-157324 ssl_client 1.37.0-r35 through 2027-01-30 (UTC).

The Python 3.14.10 exception for
`CVE-2026-119170` (#1439) expired on 2026-11-22 (UTC) and was removed with the
Python base replacement. The original exception accepted risk while the exact
image's OpenSSL FIPS state was unknown. A fresh scan must still pass on the
exact replacement image before merge.

The locked upstream bases carry OpenSSL 3.5.9-r0, pcre2 10.49-r0 and zlib
1.3.2-r1 in nginx, and OpenSSL 3.3.7-r2 and zlib 1.3.2-r1 in redis.
The [bounded service-image patch contract](patched-service-images-v1.md)
builds Redis/NGINX outputs with the available `zlib>=1.4-r0` fix and scans
those exact built outputs. Upstream digest evidence is not substituted for
the patched output identity. `api` and `frontend` retain their minimum-version
in-image package upgrades.
For the Alpine 3.24 Python runtime, the `libcrypto3` and `libssl3` floors are
`3.5.10-r0`, published by Alpine 3.24 stable from aports revision
`cfb6d6707229d0229667025f983ba271d3c02bec`. This release addresses
`CVE-2026-107493`, `CVE-2026-107494`, `CVE-2026-121482`, `CVE-2026-124709`,
and `CVE-2026-84786`. The exact Linux/AMD64 image scan still gates merge;
package availability and a scanner database mismatch do not waive it.
The Python `production` target excludes SQLite's APK library and CPython modules;
the governed production database is PostgreSQL. All other Python base shared-library
dependencies remain explicitly installed. The `runtime` and `development` targets
retain SQLite for local fixtures. Production default and zilliz image smoke checks
verify PostgreSQL DBAPI/app imports and SQLite absence; this does not waive any CVE
finding or change the active exception set. The image smoke also scans the built zilliz
dependency superset (or the default image when zilliz is explicitly excluded)
before merge, using the canonical policy. A fresh exact-release scan is still required.
Retiring exceptions does not establish that any image is fixed or deployed;
fresh platform-specific scans must verify the exact candidates.
Any remaining high/critical, unknown-severity, or unfixed blocking finding
must fail the fresh Linux/AMD64 release scan. The QUIC, HTTP/3, and UDP protocol
guards remain in force. A changed base-image digest still requires rebuilding,
a fresh scan, and exact-bundle replay. Actual deployment still requires fresh
candidate validation and the final exact-SHA operator dispatch confirmation.
Restoring any expired exception, using the historical controlled-validation
receipt, or using the retired no-user internal-validation switch is not an
ordinary recovery lane and does not authorize a release.

Recommended repository gate:

```bash
pnpm run check:release-policy
```

Before manually dispatching `Deploy Production`, run the read-only exact-SHA
release preflight:

```bash
pnpm run production:release:preflight -- --sha <production-sha>
```

Before creating a `master` to `production` promotion PR, the promotion
preflight also performs a local read-only `git merge-tree` compatibility check
between the current production base and the candidate. A conflict fails closed
before PR creation; it does not auto-resolve, rewrite either branch, or treat
historical production-only commits as release fixes. Resolve only the bounded
deployment-path difference in a separately reviewed change, then generate a
fresh promotion PR.

When the complete production tree already equals an ancestor of the frozen
reviewed master source, the bounded
[reviewed-tree integration lane](production-reviewed-tree-integration-v1.md)
may prepare a separately reviewable local `release-fix/*` candidate. It must
prove whole-tree baseline equivalence, exact reviewed source-tree equality,
and exact changed-path scope. It cannot publish, weaken the mergeability or
approval gates, or authorize deployment. Non-equivalent production-only
changes still require separate classification and review. A previously isolated
release may restore a reviewed list of omitted single-parent master commits:
their exact patches must apply without conflict to a temporary production index
and reconstruct the complete historical master baseline. Any unexplained
production-only difference fails closed. The restoration receipt, original PRs
and scope are reviewed separately before the resulting local candidate is used.

The command waits up to 15 minutes for the exact production push Cloud CI and
CodeQL runs, requires the unexpired SHA-bound deploy bundle, rejects another
active deploy for the same revision, and checks only the names of repository
and protected `production` Environment secrets. It never reads or prints secret
values and never dispatches or mutates production. Formal authenticated smoke
secret readiness is always reported and can be made fail-closed with
`--require-formal-smoke`. Copy the reported `dispatch_expected_sha` into the
required `expected_sha` workflow input. The workflow rejects the dispatch
before checkout or host mutation unless that full lowercase SHA still equals
the exact `production` revision selected by GitHub for the run.

The deploy workflow independently waits within one bounded 15-minute window
for both exact-SHA push runs. A run that has not started or is still queued or
in progress remains pending; an explicit non-success conclusion fails
immediately; absence of two successful results at the deadline fails closed.
This defensive wait prevents a valid early dispatch from losing a race with
push CI. It does not replace the read-only preflight, accept another revision,
rerun CI, or weaken either required check.

`run_formal_release_smoke` is default-off because a Portal login code is
single-use and expires after the configured short TTL (10 minutes by default),
while deployment may take longer. Selecting it makes the post-deploy formal
smoke fail closed when any protected credential is absent or stale; it never
silently converts missing credentials into green evidence. Only when separate full acceptance is authorized: if a deployment
may exceed the code TTL, leave it off, complete the deploy, issue and store
a fresh code through the protected operator path, and immediately dispatch the
separate fail-closed `Release Smoke` workflow from `production`. Paste the
successfully deployed application SHA into `expected_deployed_sha`. The workflow
requires a successful `Deploy Production` run for that exact application SHA
before checkout, and its SSH transport checks the installed release manifest
against the same SHA before and after execution. The tool SHA is reported
separately, so a reviewed tooling update does not require replacing a healthy
application just to obtain smoke evidence. Public checks remain on the public
origin; internal checks use a temporary loopback-only SSH forward with the
existing pinned production identity. No internal endpoint is opened publicly.
The default `preflight_only=true` performs no runtime execution or login and is
explicitly not full acceptance; select false only for an authorized real smoke.
A deferred smoke is explicitly recorded as not-passed evidence. See the
[formal smoke entry runbook](formal-release-smoke-entry-v1.md).

### Bounded release verification

#### First three-user free-trial acceptance (operator decision, 2026-10-19)

The first three-person, four-week free trial uses the business acceptance scope in
[the trial plan](trial-stage-commercial-validation-plan-2026-10-06.md#0-2026-10-19首批3人免费试用验收口径).
External Trace is deferred; a complete formal Release Smoke pass is not a start
prerequisite for that bounded trial. Reuse existing runtime, feedback, credit and
supplier-cost evidence, recording missing observations as unknown. Keep the actual
formal smoke result as not passed; do not remove its Trace assertions or change
release gates, authentication, network isolation, budget protection or final-write
ownership. This decision does not authorize deployment, paid or public launch,
expansion, or a claim that formal smoke passed. Reassess the applicable gates before
those later stages.

#### Production PR base and readiness prechecks

Before opening a normal production-promotion PR, run:

```bash
pnpm run production:promotion:preflight
```

The command requires a clean current `master` or bounded `release-fix/*`
candidate, runs complete Ruff and the release-policy contract, predicts the
release lane from the current `origin/production` and candidate trees, checks
deployment secret metadata without exposing names or derived values, and
rejects any active Deploy Production run. Formal-smoke metadata remains outside
this pre-promotion receipt because the short-lived Portal code is obtained
after deployment. For `static` or `runtime` plans, it dispatches the existing
non-mutating
`certificate-readiness` maintenance action with a unique request identifier and
waits for the exact production-SHA run to pass. A `no_deploy` plan skips that
host check. Before the production workflow contains the request-ID contract,
the one-time bootstrap path binds the result through the pre-dispatch run-ID
set, the production SHA, unique new successful run, and the protected
certificate-readiness log marker. The command does not create or merge a PR,
refresh certificate evidence, dispatch Deploy Production, or mutate the
production host. A stale local or GitHub branch, unknown changed path, missing
deployment secret name, concurrent deployment, failed certificate check, or
unbound workflow result blocks promotion.

The operator-approved [2026-11-04 single-release maintenance exception](certificate-maintenance-exception-2026-11-04.md)
now covers the separately operator-approved retention release after the initial
application-release claim was consumed. It may explicitly defer only the dry run,
until 2026-11-05 04:00 UTC. It uses a distinct single-use claim, frozen retention
source, and `maintenance_exception` evidence binding the exact SHA/tree/run. All live TLS, timer and hook checks remain mandatory. Ordinary
readiness remains the default; no failed or unexecuted dry run is labeled passed.
Final Deploy authorization and all other gates remain required.

The resulting `npcink.production_promotion_preflight.v1` receipt is planning
evidence only. Protected production-PR checks, the exact production-push plan,
manual deployment authorization, and post-deploy verification remain required.

Production pull requests targeting `production` run the lightweight
`production-pr-base-precheck` before the aggregate backend check. It fails
closed unless the base is this repository's `production` branch, the head is
the same repository's `master` or an explicitly named `release-fix/*` branch,
and the body contains `Approved for production validation by operator.` This
prevents an incorrectly based or externally sourced candidate from consuming
the expensive production evidence path.

`pnpm run release:readiness -- --json <evidence...>` is a read-only local
summary of already-produced JSON evidence. It does not rerun checks, query
GitHub, dispatch deployment, or replace any required gate. Unknown, failed, or
missing evidence remains blocked; the summary is an operator convenience for
deciding whether to continue before starting a costly release step.

#### Early authoritative CVE conflict precheck

The checked-in `deploy/image-lock/authoritative-not-affected.json` file is a
narrow adjudication contract for scanner/CNA conflicts. It is not a CVE
allowlist or risk acceptance: each entry binds one exact image, CVE, package,
and package version to the CVE Program CNA's exact CPython affected range.
`pnpm run check:authoritative-cve-ranges` fetches each CNA record with bounded
size and time limits and fails closed on identity, range, schema, expiry, or
network errors. CI runs this precheck before any production image build or
scan, so authority drift is found in seconds. The exact image scan still runs;
only a matching, currently verified entry is adjudicated as
`authoritatively_not_affected`. The normal CVE allowlist remains separate and
must stay empty unless an independently reviewed risk exception exists.

Production safety and operator time are both release constraints. A release
session must bind every reusable result to the exact revision, source tree,
bundle digest, platform, scan identity, and target state. Evidence that still
matches those values should be reused; the same exact bundle must not be rebuilt
or rescanned only because an unrelated later assertion failed.

Release verification follows these rules:

- declare the maximum production mutations, migration attempts, Provider calls,
  and full bundle/scan executions before starting the controlled validation;
- after the initial attempt, allow at most one automatic retry for the same
  external download or registry failure; two consecutive failures with the
  same signature require an approved cache/resume recovery, a materially
  different plan, or a blocker report before any third attempt;
- when a combined command fails after bundle verification, scan, replay, or
  health has already passed, retain those exact sub-receipts but keep the
  combined command failed until its remaining required seam is verified;
- do not fix unrelated Portal, Admin, reporting, or product behavior merely to
  make a bounded production repair proceed;
- release smoke contracts must use versioned, server-rendered,
  language-independent markers for non-visual product contracts. Localized
  copy is not a production activation contract and must not gate a release
  unless that exact copy is the explicitly reviewed release requirement;
- a revision, tree, bundle, platform, scan database, production baseline, or
  risk-question change invalidates only the evidence that depends on the
  changed value. It is not authority to replay every other gate.

### Single-operator promotion freeze and observation

In the current single-operator AI-development model, an ordinary production
promotion is a release operation, not another development loop. Once the
`master` to `production` promotion PR is opened, its release envelope is
frozen: it may promote the intended reviewed source and supply required release
metadata, but it must not accumulate new workflow design, documentation
restructuring, product work, or unrelated repairs.

A non-blocking discovery becomes a separately scoped follow-up and does not
delay the current release. A discovery that prevents the current release from
being safe or correct stops the promotion. Its remedy uses a separately
reviewed `release-fix`, follows the normal verification gates, and is
backported to `master`; it is not smuggled into the promotion branch as an
unreviewed convenience change.

The AI release operator must translate the exact release-plan result into an
operator-facing terminal state:

- `no_deploy`: the revision reached `production`; no production-host mutation,
  server update, or health probe is required;
- `static`: name the bounded static publication and its proof;
- runtime action: name the affected runtime scope, expected deployment
  duration, rollback revision, and the exact operator authorization required
  before dispatch;
- blocked or failed: name the failed phase, preserved evidence, retry budget,
  and the next authorized recovery decision.

The session must not finish with an unexplained internal lane name or silently
wait for authorization. After the terminal release state, emit one compact
end-to-end observation receipt covering the durations of fix, local
verification, master PR CI, master merge, production PR preparation,
production PR CI, operator wait, bundle build, bundle transfer, host cutover,
and health verification, plus repeated broad-CI count, deployment-attempt
count, and final state. Fields that do not apply or were not measured are
reported as `not applicable` or `not measured`; exact human effort must not be
inferred from Git or workflow timestamps.

These receipts are natural operational evidence. Do not create a synthetic
runtime change, deployment, paid Provider call, or extra full gate solely to
populate them. Review after the first real runtime deployment and then across
two to three natural runtime releases. Change the release system again only
when the same material bottleneck repeats or a release exceeds its declared
budget for an identified, actionable reason.

### Production PR CI evidence reuse

The exact `production` push Cloud CI may reuse the complete backend, frontend,
and static-terms result from the merged production-promotion PR instead of
running the same complete suites again. This is evidence reuse, not a reduced
production gate, and is valid only when all of the following fail-closed checks
pass:

- the exact production commit is associated with exactly one merged
  same-repository PR whose base is `production`;
- the production PR's successful `Cloud CI` run emitted the versioned
  `npcink.production_pr_ci_evidence.v1` receipt after its applicable secret,
  complete backend/frontend, or static-terms gates passed; every non-static
  production-promotion PR is forced into the complete backend lane regardless
  of ordinary changed-file targeting;
- the receipt PR number, head SHA, workflow run ID, repository, workflow path,
  and gate results match the GitHub API evidence;
- the Git tree tested by the production PR is byte-identical to the exact
  merged production commit tree;
- the exact production push still runs its own secret scan, CodeQL workflow,
  production bundle build/scan, and CI evidence verification before manual
  deployment can consume the SHA-bound bundle; the deploy workflow separately
  requires successful exact-SHA Cloud CI and CodeQL workflow runs.

A missing artifact, expired artifact, forked PR, ambiguous associated PR,
failed or mismatched workflow run, changed tree, or malformed receipt fails the
production push. It must not fall back to trusting a branch name, commit
message, prior `master` run, or an unbound green status. Recovery is a new
reviewed production-promotion PR or restoration of the required exact evidence,
not a manual bypass.

This rule does not permit a failed required gate to be relabeled as passed. It
keeps successful evidence attributable, limits retries to an actual recovery
plan, and prevents broad validation from expanding a narrow production repair.

### Exact production release plan

Every exact `production` push emits a short-lived
`production-release-plan-<sha>` artifact containing the versioned
`npcink.production_release_plan.v2` receipt. The receipt binds the repository,
event-before SHA, production SHA, production tree, sorted changed paths,
stable API/frontend application-image input fingerprints, and the selected
`no_deploy`, `static`, `frontend`, `backend`, `config`,
`migration`, or `full` lane. It separately records whether deployment, backend
or frontend images, migration, runtime configuration, or static payload work
is required so later release stages do not infer scope from the lane name.
The content fingerprints deliberately exclude the release SHA. Frontend source
revision remains exact release evidence, but is injected into the container at
runtime instead of forcing byte-identical frontend source to rebuild for every
promotion commit.

The plan compares the exact event-before and production revisions. Empty or
unknown path sets, Dockerfiles, dependency locks, image locks, and mixed
backend/frontend impact fail closed to `full`. Documentation, tests, CI
workflow-only changes, and explicitly allowlisted repository-policy validators
that are absent from every production image, release bundle, and host runtime
input may select `no_deploy`; pure `site/terms/**` changes may select `static`.
The repository-only allowlist remains path-exact so an unknown `scripts/**`
change continues to fail closed. A missing, malformed, or SHA/tree-mismatched
receipt is not deployment authority.

Production CI resolves the exact same-run plan before deciding whether runtime
bundle work applies. `no_deploy` and `static` actions skip the runtime image
cache restore, build, vulnerability scan, and bundle upload entirely. Runtime
actions download the plan before any image build and emit
`npcink.release-bundle.v2`. The bundle copies the plan to
`release/production-release-plan.json`, hashes it in the payload/checksum table,
and binds its repository, lane, action flags, production SHA, and production
tree in the bundle manifest. A missing or mismatched plan fails before the
costly image build begins.

The manual production workflow downloads and validates the exact plan artifact
first. It requests the SHA-bound runtime bundle only when the validated action
is `runtime`; static publishing uses the checked-out exact revision, and
`no_deploy` performs no host mutation. CI observability accepts a skipped bundle
job only for the validated `no_deploy` or `static` action and fails closed for
unknown action/result combinations.

The mandatory operator preflight follows the same identity chain: it downloads
and validates the exact plan artifact against the production SHA and commit
tree, requires the runtime bundle artifact only for `runtime`, and records the
bundle as not applicable for `no_deploy` or `static`. A missing plan, missing
runtime bundle, or unexpected non-runtime bundle fails closed before dispatch.

This v2 identity chain still produces a complete exact image set. The bundle
job may restore API and frontend archives independently from the disposable
`npcink.production-application-image-cache.v1` Actions cache when the selected
platform, application-input fingerprint, image key, embedded image labels,
archive hash, archive reference, and portable config image ID all match. A
missing, malformed, mismatched, or unloadable cache entry is a cache miss and
rebuilds only that application image. The bundle reports each application
action and `image_work=0|1|2`; `image_work=0` means both exact application
archives were restored, not that release verification was skipped.

The application-image cache is disposable acceleration state, not source,
image, scan, release, or deployment truth. Every restored image still enters
the normal exact-ID scan/evidence path; current Grype database evaluation,
complete bundle verification, external image evidence, and SHA-bound release
manifest remain mandatory. A newly built application image writes a new cache
entry only after the current release scan succeeds. Scan reuse, selective image
transfer, and target-daemon image reuse may accelerate delivery only through
their separately reviewed exact-identity contracts. The remote cutover
consumes the bound plan conservatively. An exact `backend` plan
preserves the running frontend, PostgreSQL, and Redis services, skips the
data-service phase and migration, and replaces the API and worker runtime while
retaining operational readiness and baseline health gates. An exact `migration`
plan preserves the running frontend but retains the data-service phase,
migration, API/worker replacement, and the same health gates. Other lanes,
missing plans, unsupported schemas, and non-exact flag combinations use the
complete cutover path. The complete-bundle transfer path remains the fail-closed
fallback and stage-only behavior remains complete.

An exact `frontend` plan preserves the running API, workers, PostgreSQL, Redis,
and provider projections. It stops and replaces only frontend and proxy traffic
services, and skips the data phase, migration, provider refresh, API/worker
recreation, and the pre-traffic worker-readiness wait. Before restoring public
traffic, the deploy re-proves that every preserved API, worker, and Redis
container is stably running on the daemon image ID currently bound to its exact
governed release tag. Missing, duplicate, unstable, or mismatched preserved
services fail closed before traffic restoration.

The manually authorized deployment workflow reads that exact bundle-bound plan
before opening an SSH session. An exact `no_deploy` plan completes without
production-host mutation or health probing. An exact `static` plan uses the
transactional static-terms publisher, does not upload the runtime bundle, load
images, run migration, replace services, refresh providers, or execute runtime
readiness, and relies on that publisher's exact static-page health proof.
Runtime lanes retain the protected cutover and default read-only lightweight smoke.
Unknown lanes and inconsistent flag combinations fail before host mutation.
The 2026-11-12 operator decision makes `deploy/release-smoke.sh --lightweight`
the default development-stage runtime post-deploy gate (target 2–3 minutes,
zero model calls). It verifies current installed SHA/clean terminal state,
health/workers, pages, anonymous rejection and an existing site-signed catalog
read, without OTP, payment or external Trace dependencies. The deploy already
proves cutover health/terminal state; smoke samples rather than repeats its
waits. Full acceptance stays on demand, retains its strict Trace/login/runtime
gates, and an unexecuted full smoke remains not-run. External Trace/Grafana
setup is deferred rather than a development-stage prerequisite. Login/reconnect,
model, payment and migration changes still require their scoped checks. See
[the smoke entry runbook](formal-release-smoke-entry-v1.md).
This changes neither exact version/bundle/security gates nor human production
authorization, and does not waive the separate first-install acceptance.

Formal release smoke is a runtime-profile gate; selecting it for `no_deploy` or
`static` fails before the plan-scoped action instead of silently adding runtime
health probes.

When a frontend is preserved, the deploy records its actual daemon image ID,
embedded source revision, and previous-release binding in the new release's
private `preserved-runtime-services.json` state before writer shutdown. Read-only
production readiness accepts that exact preserved identity while continuing to
require every replaced service to match the new bundle's target-daemon map.

### Disposable production image scan evidence reuse

Production bundle CI may restore prior per-image scan evidence only as a
disposable acceleration cache. Reuse does not change release, image-lock,
allowlist, scanner, vulnerability-database, or bundle authority. Each reused
image must independently pass the current scan verifier before any cached byte
is copied into the current run.

Reusable evidence is limited to 24 hours and must include the complete retained
set: normalized Docker archive, image inspect, Syft native JSON, CycloneDX SBOM,
Grype JSON, and scan receipt. The current image key, requested and archive
references, source daemon image ID, portable config image ID, platform,
image-lock hash, allowlist hash, scanner versions, artifact hashes, database
identity, database freshness, findings, and receipt status must remain exact.
A missing, stale, incomplete, failed, or mismatched cache entry is a miss and
that image is scanned normally; cache state is never deployment authority.

Every run rebuilds its own complete scan index. The index continues to require
one Grype database identity for the release set. When fresh cache hits and new
scans were produced from different database identities, the scanner may retain
the already verified normalized archive, image inspection, Syft native JSON,
and CycloneDX SBOM for each exact cached image, but it must discard the cached
Grype report and receipt, run Grype again against the current run database, and
re-evaluate the current allowlist before creating the index. This refresh is
not a scan-evidence hit: timing evidence records it separately from both full
scans and unchanged complete-evidence reuse. The scanner must not weaken the
database-identity invariant, combine unverified receipts, or fail a release
merely because the optional cache is absent or unusable.

### Recovery deployment decision envelope

A production recovery deployment is not a generic rerun button. Before each
authorized recovery deployment, classify the exact failed phase:

1. source or production-promotion identity;
2. bundle build, dependency fetch, SBOM, or vulnerability scan;
3. archive transfer, image load, or image-equivalence verification;
4. migration or protected database preflight;
5. service activation, provider refresh, or operational readiness;
6. terminalization, pointer publication, cleanup, or unlock.

The recovery envelope must name the exact production revision, the prior
failure signature, the smallest changed seam, the evidence that remains valid,
the maximum new deployment attempts, and the stop condition. A retry is valid
only when the failure was transient or the owning seam changed materially. A
new commit requires a new production promotion; it must not be smuggled into a
same-revision retry through a server edit or mutable image tag.

Do not rebuild, rescan, retransmit, or reload an unchanged exact artifact when
the failed phase begins later and the earlier receipt remains identity-bound.
Syft and Grype are build/evidence tools, not production application services.
Run them on the governed build workstation, M4, or CI lane as required; the
production host validates the resulting locked evidence and loads the exact
images. Installing scanners as long-lived production services is not a recovery
strategy.

One bounded cleanup-only recovery exists for an ordinary deploy that already
committed the healthy new runtime and then failed exactly at
`finalize-rollback-image-tags` with
`outcome=post_commit_cleanup_incomplete`. The manual
`Repair Production Terminalization` workflow must bind both the reviewed
recovery-source `production` SHA and the separately recorded active-runtime SHA,
plus the exact operator confirmation. The recovery source must have green exact
push Cloud CI and CodeQL evidence. Its helper acquires the retained lock inode,
proves `current` and the bundle manifest match the active-runtime SHA, requires a
frontend-preserving `backend` or `migration` plan, binds the running frontend
to `preserved-runtime-services.json`, scopes every runtime lookup to the active
production Compose project, proves every non-frontend active service against the
release's protected target-daemon map, binds the rollback map, restores that
preserved image's normal frontend tag, and only then removes temporary rollback
tags, re-proves that no governed release one-off lock or container remains, then
removes the rollback map, failure marker, owner proof, and deploy lock. It performs
zero image builds, archive transfers, migrations, service switches, or Provider
calls. Any other phase, outcome, revision, runtime identity, file protection,
Docker query, or health result fails closed with the lock retained. This is a
terminalization repair, not a deployment retry or rollback route.

If the same phase fails twice with the same signature, stop blind recovery
deployments. Choose a materially different cache, resumable-transfer, local
artifact preparation, or source-fix plan, or report the blocker. Time spent on
external downloads, scans, rebuilds, transfers, and repeated health waits must
be included in the closeout receipt.

## Optional Production-host Localhost Candidate Canary

An explicitly authorized production-host localhost canary may rehearse an exact
candidate before production promotion when it follows the
[Production-host Localhost Candidate Canary Standard](production-host-localhost-candidate-canary-standard-v1.md).

This optional lane must use a unique Compose project, candidate-specific image
identities, a disposable unpublished PostgreSQL database, isolated network and
volumes, and one loopback-only proxy binding. It must not connect to production
RDS, consume production protected configuration, modify `current`, recreate a
production service, or change DNS, Cloudflare, public traffic, or first-install
lifecycle artifacts.

Every Compose invocation, including a single-service recreate, must repeat the
complete canary interpolation envelope and re-prove actual image identity and
published ports. Candidate SHA change, production-state reference, non-loopback
binding, non-candidate image, or production baseline drift stops the run.

A passing localhost canary is host-compatibility and synthetic-journey evidence
only. It never completes a Required release-checklist item unless that item
explicitly names this evidence class, and it never implies production
validation, production human acceptance, external-user acceptance, or GA.

Cleanup is part of the gate: remove exact canary resources, stop the tunnel,
and re-prove the production pointer, container identities, and health before
closing the receipt.

## Current PostgreSQL 18 Release Contract

The current production database contract is a fresh external Alibaba Cloud RDS
PostgreSQL 18 database initialized by the one-time installer. The application
and release tooling must fail closed unless all of the following are true:

- `install-state.json` is an explicit, protected state created only by the
  root-owned first-install helper;
- `complete` carries `database_contract=pg18_empty_initialization.v1` and the
  SHA-256 of the exact protected runtime configuration;
- the candidate API image loads that protected configuration, uses private RDS
  transport by default or the explicitly configured existing-installation
  [public RDS transport](public-rds-transport-v1.md), verifies TLS with the stored CA
  and the unchanged certificate hostname using `verify-full`,
  observes PostgreSQL major version 18, and proves exactly one current Alembic
  revision at the candidate head or one of its known ancestors before old
  writers are stopped;
- after old writers stop, the governed migration must establish the exact sole
  candidate head before the candidate API or workers start;
- production Compose contains no PostgreSQL service, image, volume, password,
  database URL, or database startup dependency;
- workers remain behind the install-state gate and cannot connect before
  `complete`.

A first install is a distinct release lifecycle. The deploy stops but preserves
the previous local PostgreSQL container and volume, pins the previous release
and images, and writes a protected pending marker. A second deployment and
safe-prune are forbidden until the operator either rolls back while setup is
still pending or explicitly finalizes a completed, accepted install. Finalize
publishes the permanent completion sentinel before idempotent cleanup and keeps
pruning blocked until cleanup finishes.

One bounded repair exception is available when a defect in the active
first-install release itself prevents completion of a required acceptance
round trip. It is not an ordinary second deployment. The operator must first
record a current RDS backup, protected configuration backup, active release and
image identities, and the exact rollback boundary. The deployment then requires
`--first-install-pending-repair` plus the exact protected approval sentence
`Approved for first-install pending repair by operator.`. The remote guard only
accepts a root-owned mode-0600 `first_install_pending.v1` marker matching the
active managed release, `installation_state=complete`, no permanent completion
sentinel, and an existing active release. The repair snapshots the original
marker, establishes the active release as the candidate's matched rollback
release before migration, preserves rollback images and the replacement pending
marker after success, and continues to report `installation_state=pending`.
Failure after migration starts remains fail-closed and requires the recorded RDS
backup plus the matched release; it never auto-starts old code against a changed
database. The repair must remain scoped to the acceptance blocker and does not
authorize unrelated application, Admin, provider, or product changes.
Because the authenticated Setup transaction has already committed
`installation_state=complete`, `first-install-rollback.sh` intentionally remains
unavailable for this exception. Repair rollback is a separate matched recovery:
restore the recorded RDS backup, the previous release/configuration, and the
repair rollback images while public/write services remain stopped.

A separate, narrower lifecycle repair exists only for a finalized installation
whose active parameterized runtime release predates its protected
`runtime-network.env` and `nginx.runtime.conf` state. Ordinary deployment never
reconstructs this state. The operator must explicitly enable
`--finalized-runtime-network-repair` and provide the exact protected approval
sentence `Approved for finalized runtime-network repair by operator.`. The
remote gate requires `installation_state=complete`, a valid permanent
installation-complete sentinel, no pending first-install marker, an active
direct managed release, and a root-owned mode-0600 `.cutover-failed` record
whose `phase=initialize`, `outcome=validation_failed_before_mutation`, and
`previous_release` exactly match that active release. Only then may deployment
derive the subnet, gateway, and proxy address from one unique live Compose
network and atomically publish the missing mode-0600 state files in the
existing root-owned mode-0700 release-state directory. Existing inconsistent
state, missing or ambiguous live network evidence, or mismatched failure
evidence fails closed before image, container, migration, or WordPress
mutation. This exception repairs release lifecycle evidence only; it does not
authorize Admin, provider, database, product, or infrastructure expansion.

An empty replacement host retaining an existing completed PG18 database may
instead use the explicit [same-database replacement-host recovery](replacement-host-recovery-v1.md).
It requires an operator-confirmed old-host writer fence, a fresh matched dump,
preserved original protected configuration/roots, an exact-source protected
recovery receipt and the separate exact recovery approval. It accepts only a
full release and the already-current exact schema head, retains all normal
image/TLS/release gates, and never fabricates a previous release or historical
completion sentinel. New-target acceptance remains a separate finalize step.
This bounded trusted-workstation recovery is not an ordinary deployment bypass.

After installation, the ordinary deployment order is:

```text
validate exact bundle and candidate images
-> validate complete-state/config digest
-> candidate-image RDS PostgreSQL 18/TLS/Alembic preflight
-> stop public and write-capable application services
-> run the candidate migration against RDS
-> activate API
-> activate workers and prove heartbeats
-> pass operational readiness
-> restore frontend/proxy traffic
```

Once a migration starts, old code must not automatically connect to the changed
database. Recovery requires a matched application release, protected runtime
configuration, and RDS restore point. The validation Basic Edition instance is
not approved for real users, paid workloads, or irreplaceable data; upgrade it
to a high-availability edition first.

The required gates for this contract are the focused Setup/Auth/frontend tests,
PostgreSQL 18 schema and semantic proof, production Compose and exact-bundle
contracts, release-policy checks, current CI, real RDS private/TLS smoke, and a
WordPress text/media round trip. The retired Python and Node CVE exceptions
cannot authorize this database cutover; the exact release must instead contain
the digest-locked fixed candidates and pass the fresh image scan.

The canonical procedures are:

- [Cloud First Install Contract](cloud-first-install-contract-v1.md);
- [Cloud First Install with Alibaba RDS PostgreSQL 18](cloud-first-install-rds-pg18-runbook.md);
- [ADR-022](decisions/022-one-time-cloud-install-and-rds-postgresql-18.md).

## Historical PG16 and P1-E06 Policy (non-normative)

Everything from this heading through the next `Emergency Rule` heading is the
preserved pre-PG18 production policy. It records how the former local
PostgreSQL 16 and P1-E06 cutover were governed, but it is no longer an active
ordinary-deployment requirement and must not be used to reopen compatibility
paths or require legacy activation receipts.

### Pre-refactor Production Reconciliation

The production-only patches below were reconciled against development
`master` on 2026-07-14. Their behavior is present in the current development
line with contract coverage, so no reverse merge or duplicate cherry-pick is
required:

- `9aca0dc0`: deployment workflows call the SSH deploy script directly;
- `9c160ed5`: remote deploy arguments are shell-quoted;
- `5a2cf130`: production proxy preserves forwarded host/protocol headers;
- `6dff10a5`: ready probes derive the required host/origin headers;
- `559e032f`: `/terms` resolves the static terms entrypoint and is smoke-tested;
- `4e532f0c`: admin bootstrap is routed directly to the API with forwarded origin;
- `c9f3036b`: frontend runtime backend variables are not frozen into the build.

This is a semantic reconciliation record, not a claim that the two branch
histories or trees should be identical.

### Historical Required Gates Before `master`

For normal feature and fix PRs:

- describe the focused module and explicit non-goals;
- confirm Cloud boundary impact, especially that Cloud is not becoming a
  WordPress write owner or second local control plane;
- keep public legal and policy pages under `site/terms/*` in the production
  static release path when those pages change;
- state explicitly when needed: Cloud is not becoming a WordPress write owner;
- run the narrowest useful local gate, or explain why GitHub CI is the gate;
- keep production secrets, SMTP passwords, provider keys, DB credentials, and
  internal tokens out of Git.

Recommended command:

```bash
pnpm run check:release-policy
```

### Historical Required Gates Before `production`

Before promoting `master` to `production`:

- `master` CI is green;
- the promotion contains only intended release changes;
- `deploy/RELEASE_CHECKLIST.md` has no newly relevant unchecked blocker for the
  release scope;
- no direct server code edit is being used as source truth;
- public static legal pages, including `/terms/en/terms.html`, remain covered
  by the deploy smoke when the release changes legal, policy, or proxy files;
- rollback path is known before merging;
- production secrets remain server-side or in GitHub Secrets, not committed.
- the frontend does not inherit the backend `.env.deploy`; only its reviewed
  runtime allowlist may be present. Both Service Settings and Runtime Data
  target root/key-ID pairs belong to `api`, `worker`, `callback-worker`, and
  `ops-worker`; all four variables must remain absent from `frontend`;
- the release payload contains no `.env.deploy`; each managed release resolves
  its backend environment from
  `${REMOTE_DIR}/.release-state/<release-name>/env.deploy`, with both state
  directories mode `0700` and the env file mode `0600`. Post-load image identity
  is stored only at the fixed sibling path
  `${REMOTE_DIR}/.release-state/<release-name>/target-daemon-images.json`, also
  mode `0600`; that path is derived from the release name and is not
  configurable, and the release name is part of the map's cryptographic
  binding;
- the old and new Compose project names must match before any image or container
  mutation, and the running old writers' actual Compose labels must match that
  project; an ordinary deploy must not silently rename the project and orphan
  old writers;
- a P1-E06 encryption cutover has count-only inventory/dry-run/apply/verify
  evidence for both domains and exactly 30 legacy rows: Runtime Data
  `18 = 17 + 1` and Service Settings `12 = 8 + 4`. It also has a
  checksum-verified and restore-tested backup plus the matching old code,
  external env, and both old-root recovery point;
- before P1-E06 is invoked, the independent production Edge topology hard gate
  proves active host NGINX, `nginx -t`, exact-host loopback-resolved HTTPS, and
  stopped retired Caddy; it also records a certificate-renewal owner, enabled
  automatic renewal service/timer,
  root-owned persistent deploy hook in `renewal-hooks/deploy`, successful
  renewal dry run and direct hook/reload execution, and at least 30 days of
  validity for both the named PEM and the leaf actually served by
  `127.0.0.1:443`. The two leaf SHA256 fingerprints must match. The exact
  NGINX TLS server must reference the matching Certbot live-lineage
  `fullchain.pem` and `privkey.pem` paths directly, never copied certificate
  files. Those live symlinks must resolve to root-owned non-symlink targets
  inside the same `/etc/letsencrypt/archive` lineage, with no group/other
  private-key permissions. Readiness must parse and evidence-bind the effective
  `nginx -T` certificate/key directives and prove their keypair match. Initial
  Edge activation is one remote transaction holding
  `/opt/npcink-ai-cloud/.deploy-lock`: it freezes old NGINX state and exact
  project-Caddy IDs, stops those IDs, validates the new NGINX Edge, and on any
  failure restores NGINX plus restarts/verifies only those original IDs.
  `--prepare-only` must restore the exact prior files and must not consume the
  only rollback evidence, stop Caddy, or switch traffic. Final Edge health is
  marked committed while the shared lock is still held; lock-release failure
  retains the healthy Edge, lock, and evidence and must never trigger a
  rollback. The operator then prepares the separate exact-five-key
  Edge-readiness input but does not edit the active env. P1-E06's first
  lock-held preflight durably snapshots the recovery anchors, publishes only
  those five keys to the active env, and re-verifies certificate readiness;
  neither image nor database mutation may begin before both handoff and verify
  pass. The exact
  staged release must generate fresh
  `npcink_cloud_certificate_renewal_readiness.v1` evidence as root with host
  Python `>=3.11`; the receipt is root-owned mode `0600`, expires after seven
  days, and is verified before formal image snapshot/tag/load or cutover work.
  For Alibaba Cloud Linux 3 the selected EPEL unit is
  `certbot-renew.timer`; tooling accepts another safe timer only when it is
  explicitly configured and evidence-bound. The active env must explicitly
  record `NPCINK_CLOUD_CERTIFICATE_RENEWAL_CERT_PATH`,
  `NPCINK_CLOUD_CERTIFICATE_RENEWAL_EVIDENCE_PATH`,
  `NPCINK_CLOUD_CERTIFICATE_RENEWAL_TIMER`, and
  `NPCINK_CLOUD_CERTIFICATE_RENEWAL_HOOK_PATH`; none has a formal-runtime
  default. The encryption cutover must
  not create or repair the public Edge. Pure stage-only archive upload/verification
  may precede this gate, but no image mutation or cutover command may;
- production release tooling uses an explicitly selected
  `/usr/bin/python3.11` host interpreter and verifies Python `>=3.11` before any
  remote mkdir, upload, or lock. This host contract is separate from the Cloud
  application image's Python `>=3.12` contract;
- `/opt/npcink-ai-cloud` is a root-managed `root:root` tree with no group- or
  world-writable managed path; `/var/backups/npcink-ai-cloud` and
  `/run/npcink-ai-cloud` are root-owned mode `0700` directories.

For the current early validation phase, the manual sign-off is:

```text
Approved for production validation by operator.
```

Put that sentence in the production promotion PR body and enter it again in the
manual `Deploy Production` dispatch.

### Historical Deployment Rule

Merging or pushing to `production` runs validation only; it must never mutate
the host. The production CI run builds, scans, and retains one exact SHA-bound
deploy bundle as a short-lived artifact. After that exact `production`
revision passes `Cloud CI`, the operator manually dispatches
`Deploy Production` and enters the exact approval sentence. That explicit
dispatch is the single human production authorization for the current
single-operator model. The GitHub `production` Environment remains the owner
of protected secrets and the production branch policy, but must not add an
unannounced required-reviewer wait. The workflow confirms the successful CI
run, downloads its exact artifact, re-verifies the bundle and checksum, and
deploys with `--skip-bundle-build`.
The workflow is `workflow_dispatch` only; there is no push or `workflow_run`
deployment path.

Production SSH host identity is pinned in the protected Environment through a
pre-verified `PROD_SSH_KNOWN_HOSTS` secret. The deployment workflow must not
derive trust with runtime `ssh-keyscan`; SSH and SCP require
`StrictHostKeyChecking=yes`. Host-key rotation is an explicit operator action
after independent fingerprint verification.

The ordinary production deploy is one serialized, fail-closed cutover. The
release payload must never contain `.env.deploy`; a separately uploaded or
previously protected env source is installed into the new release's external
state directory before the first mutation. The enforced order is:

```text
prepare exact images
-> stop old public and write-capable application services
-> start/retain PostgreSQL and Redis
-> migrate and refresh through exact-image one-off staged API containers
-> atomically point current at the new release
-> start and verify API
-> start workers and prove container stability plus heartbeat timestamps newer than the cutover cutoff
-> pass generic operational-ready
-> restore frontend/proxy traffic
```

The previous and new Compose project names and the actual old writer container
labels must match before image loading or container mutation begins.
`--skip-frontend-image` additionally requires exactly one running old frontend
to preserve; it is invalid for a first deploy or a missing frontend. Ordinary
production deployment automatically applies the same preservation contract for
an exact `backend` or `migration` release plan. Only the exact `backend` plan may
skip the data-service start/recreate phase and migration; provider refresh,
worker operational readiness, traffic restoration, and baseline status remain
enabled according to their existing deployment controls. Unknown or mismatched
plan input does not authorize a partial cutover. Ordinary production deployment
is never an implicit host bootstrap: a missing managed
`current` release fails before image mutation. Before the first image load, the
deploy reads the current PostgreSQL Alembic revision through the frozen previous
release. Revision `20260710_0058` always fails and can advance only through the
P1-E06 orchestrator. Formal production dispatch additionally requires the
root-owned global P1-E06 activation receipt, its digest-bound complete
per-release evidence, and a current database revision that is `0068` or a
descendant proven from the staged bundle's Alembic graph. Receipt enforcement
is mandatory for every ordinary production deployment and is explicitly pinned
by the production workspace target. Only archive-only staging may omit it.
Once migration starts, any failure leaves public and
write-capable application services stopped; the deploy must not automatically
restart the old application against a possibly changed schema. Recovery must
prove stopped services, the restored `current` pointer, and a restricted failure
marker. Reconstructing the old release must isolate the new release environment
so only the previous env controls old Compose interpolation, and every restored
or removed image tag must be verified. If that evidence is incomplete, the
deployment lock remains for manual operator recovery. On success, retain the
per-release external env state and remove the temporary rollback-image map and
rollback tags.
After the new runtime has passed activation checks, failure to clean protected
incoming state, rollback tags, the rollback map, stale failure evidence, or the
deploy lock is a post-commit terminalization failure. It must not roll back the
healthy active runtime; it returns nonzero, writes restricted failure evidence,
and retains the rollback map and deploy lock. Success is reported only after
tag/map removal and lock release are each proved.

Ordinary migration/provider one-offs use the profiled `release-one-off` API
service. Compose pins that service to the recorded target-local daemon ID and
uses `up --no-start --pull never --no-build --no-deps --force-recreate` to
create exactly one stopped candidate. Post-load verification first proves
the loaded image's portable Config image ID and platform against the exact
bundle, then records the corresponding target-local daemon ID only in
`${REMOTE_DIR}/.release-state/<release-name>/target-daemon-images.json`.
Release tooling compares the current tag and stopped candidate's `.Image` with
this recorded target-local ID before starting that captured container ID. It
then rechecks the running container and executes the payload through
`docker exec -i` on the same ID before removing it.
One fixed mode-`0700` lock under the managed `.release-state` root serializes
one-offs across release directories. Signal cleanup is mandatory; incomplete
container or protected-stdin cleanup retains that lock for operator recovery.
Runtime Compose sets `pull_policy: never` for every explicit-image service.

The loader accepts only the explicit `prepare-only`, `data-only`, `api-only`,
`workers-only`, and `traffic-only` phases; no default or aggregate phase exists.
`prepare-only` loads and proves images but starts no service. Each subsequent
phase freezes all required daemon IDs from the fixed map, pins Compose to those
IDs, creates force-recreated candidates with
`up --no-start --pull never --no-build --no-deps --force-recreate`, captures exactly one stopped container ID per service, and verifies every candidate's
`.Image`. It then re-proves the complete phase's
governed tags against the map before using `docker start` on only the captured
IDs. The same container IDs and image IDs must still be running before any
health or readiness gate succeeds.

Before `prepare-only` loads an archive, it may reuse an already-present image
only when the current daemon tag is proved to represent the same portable
Config image ID required by the new exact bundle. The preferred proof reuses
the previous managed release's private, bundle-bound target-daemon image map:
the role, release reference, portable Config image ID, recorded target-daemon
ID, current tag ID, managed sibling release path, and platform-bound manifest
must all agree. A classic Docker daemon ID that directly equals the required
portable Config ID is also sufficient. Missing, stale, malformed, mismatched,
or unavailable reuse evidence is only a cache miss and must load the governed
archive normally; it must never weaken post-load verification, target-daemon
map publication, rollback tagging, or the exact bundle identity chain. The
loader reports reused/loaded archive counts and bytes for release timing
evidence. This reuse state is disposable delivery acceleration, not release,
image, Git, runtime, or product truth.

Before an ordinary full deployment uploads the large archive, the SSH deployer
may send a bounded inventory request derived from the already verified complete
bundle. The remote plan binds the original bundle SHA, manifest and checksum
hashes, source revision, platform, release name, and every archive path, size,
hash, role, reference, and portable Config image ID. Only archives whose current
daemon identity passes the same proof above may be omitted from the transfer
archive. The transfer archive must retain the original manifest, complete
checksum table, source/config payload, and scan evidence; its exact member set is
the original payload minus only those planned image archives.

The target rechecks the plan and current daemon identities before extraction
and again before image preparation. The plan is copied into the private
per-release state and remains external to the exact source payload. Missing,
malformed, stale, mismatched, or non-reusable inventory is a cache miss and the
deployer uploads the original complete bundle. A reuse race detected after a
selective upload fails closed before Docker load or service mutation. Selective
transfer never weakens post-load portable identity proof, target-daemon map
publication, rollback, or the exact release chain. Exact bundles whose bundled
loader, verifier, and manifest helper do not all declare the selective-transfer
contract remain on the complete-transfer path, preserving older rollback and
replay bundles.

For a complete transfer from Actions, the deployer may instead let the host
download the same exact CI artifact from GitHub's HTTPS blob storage. Resolve a
single unexpired artifact bound to the successful production CI run and full
source SHA, after local complete-bundle verification. Send its short-lived URL
only through protected stdin over the already pinned SSH connection; never
forward the GitHub token, log the URL, or pass it in process arguments. Accept
only the bounded GitHub Actions blob origin, with TLS validation and no redirects.
Before publishing any downloaded bundle, verify the Actions ZIP digest/size,
the exact two-file member set, and the bundle digest/size/checksum against the
locally verified original. The existing remote full verification, scan, source
identity and deployment gates still run. Selective image transfer takes priority;
workstation and stage-only uploads retain SCP. An unavailable or invalid direct
download cleans its temporary files and falls back once to the original verified
SCP path, without starting installation or changing application state. Bound
the HTTPS download to 2 GiB and ten minutes; larger bundles use SCP.

The Service Settings pair
`NPCINK_CLOUD_SERVICE_SETTINGS_SECRET` /
`NPCINK_CLOUD_SERVICE_SETTINGS_ENCRYPTION_KEY_ID` and the Runtime Data pair
`NPCINK_CLOUD_RUNTIME_DATA_ENCRYPTION_SECRET` /
`NPCINK_CLOUD_RUNTIME_DATA_ENCRYPTION_KEY_ID` are exempt from ordinary
configuration-only rotation. Each target root must be canonical padded
URL-safe Base64 decoding to exactly 32 random bytes, and each domain has its own
valid key ID. The pairs may change only in one planned stopped-writer
maintenance window. The first dual-domain raw-ciphertext migration is executed
only by `deploy/runtime-data-encryption-cutover.sh`; it must not be reconstructed
as a manual sequence.

Prepare the exact Linux/AMD64 archive with
`deploy/deploy-to-ssh-host.sh --stage-only`. That mode rejects any env input,
uploads and pre-load verifies only the archive, releases its own lock, and
returns `staged_release=/absolute/release-path`. It must not inspect or change
`current`, create release state, call Docker, load images, stop or start
containers, migrate, refresh, seed, smoke, or restore traffic. The one-time
orchestrator may then use the governed `remote-load-and-up.sh` `prepare-only`
mode internally; this is not permission for an operator to invoke a
traffic-starting load mode as a shortcut.

Stage-only accepts only bundle/platform, SSH connection, managed-root, and
host-Python inputs. Its remote argument envelope contains no runtime or tenant
value. It verifies `/usr/bin/python3.11` at Python `>=3.11` before any remote
mkdir, upload, or lock, and cleans incoming/partial release/lock artifacts on
every later failure.

The orchestrator must keep secrets outside the bundle, require a mode-`0600`
maintenance env containing exactly six keys (two target root/key-ID pairs and
the two corresponding old roots):

- `NPCINK_CLOUD_RUNTIME_DATA_ENCRYPTION_SECRET`;
- `NPCINK_CLOUD_RUNTIME_DATA_ENCRYPTION_KEY_ID`;
- `NPCINK_CLOUD_RUNTIME_DATA_OLD_ROOT_SECRET`;
- `NPCINK_CLOUD_SERVICE_SETTINGS_SECRET`;
- `NPCINK_CLOUD_SERVICE_SETTINGS_ENCRYPTION_KEY_ID`;
- `NPCINK_CLOUD_SERVICE_SETTINGS_OLD_ROOT_SECRET`.

The orchestrator freezes that exact six-key file under the lock. A
post-migration/pre-activation failure retains the root-owned mode-`0600`
maintenance snapshot and records its SHA-256 in `.cutover-failed`; naming the
two old-root variables without this bound snapshot is not recovery evidence.
Pre-migration failure and successful activation remove the private copy.

It separately requires `--edge-readiness-env` outside the managed release
tree. That root-owned mode-`0600`, non-symlink file contains exactly five
non-secret keys: `NPCINK_CLOUD_EXTERNAL_EDGE_READY=true` plus the certificate
path, certificate-readiness evidence path, renewal timer, and persistent deploy
hook path. Under `.deploy-lock`, the orchestrator freezes this input, snapshots
the original current env, proves that only those five keys change, atomically
publishes the augmented env, and records
`p1_e06_edge_readiness_env_handoff.v1` without values. The augmented digest is
the cutover baseline copied to the staged env. Before migration, handled
failures and catchable signals restore the exact original bytes. An
uncatchable `SIGKILL` or host power loss instead leaves the persistent snapshot
and deploy lock for manual recovery. After migration starts, the lock, original
snapshot, digest, and both old roots from the retained maintenance snapshot
remain part of the mandatory whole
recovery point. After activation commits, the healthy new runtime is never
rolled back merely to restore the former env.

It then stops and fences public plus all four writer services, publishes a fresh
custom PostgreSQL backup and checksum, and pauses in the same process for
independent off-host acknowledgement. The operator must pull the
backup and checksum with `scp`, verify SHA-256 on independent storage, then
atomically publish a new mode-`0600`
`p1_e06_off_host_backup_receipt.v1` receipt containing the matching checksum.
A same-host copy, pre-created receipt, or acknowledgement without that pull is
not backup evidence. Persist the validated receipt content, source path, and
receipt SHA-256 in `off-host-receipt-verified.json`; terminal evidence carries
that digest.

Only after the receipt may the script perform an independent PostgreSQL 16
restore and rehearse `0058 -> 0068`. In that same restore rehearsal and then in
production it separately runs count-locked `inventory`, `dry-run`, `apply`, and
new-key-only `verify` through `python -m app.ops.reencrypt_runtime_data` for 18
rows and `python -m app.ops.reencrypt_service_secrets` for 12 rows. Each
`apply` is an independent database transaction, but both applies and both
verifies are one 30-row activation gate. The gate also freezes each sorted
non-secret row-identifier set by canonical-JSON SHA-256; matching counts with a
different identity set must fail closed. An intentional inventory change
requires a newly reviewed digest, never a bypass. Before production migration, it then
switches PostgreSQL and Redis to exact target image IDs and proves both healthy
plus PostgreSQL still at `0058`. Every production/rehearsal API one-off uses
the governed `release-one-off` stopped candidate: Compose creates it with
`up --no-start --pull never --no-build --no-deps --force-recreate`, the host
proves its exact image ID and never-started state, starts that captured ID, and
passes only variable names to `docker exec -i --env VARIABLE_NAME`. Secret
values never enter arguments or an env-file run option. Runtime Compose
`pull_policy: never` and exact image-ID proof bind the command to the staged
image. Inventory and new-key-only `verify` receive no old root; each old
root is exposed only to its matching `dry-run` and `apply`. The first
raw-ciphertext cutover omits `--old-key-id`.
Future `rde.v1`
rotations remain a separate manually approved procedure: pass each old key ID
to `inventory`, then positionally pair every old root with the same explicit
key ID in `dry-run` and `apply`.

After active-release validation, the script durably publishes
`activation-commit.json`; this is the irreversible activation commit point.
Before production migration begins, pre-migration recovery may restore the old
application. If data services were switched, it first restores their recorded
tags, recreates PostgreSQL/Redis, and proves health plus `0058`; otherwise it
proves the existing dependencies before restoring the old application. Every
recreated service must bind its previous Compose image reference to exactly one
valid rollback-map SHA256 and prove the running container `.Image` matches it;
an application mismatch is re-fenced and an incomplete recovery retains the
deployment lock. The complete protected runtime env continues to reach Compose
and backend containers by file, while only explicitly reviewed keys may be
imported into the root host shell. Once
production migration begins and before activation commits, do not downgrade or
restart old code. Restore the matched whole `0058` database backup, old
application revision, original external env snapshot, and the two old roots
from the digest-bound maintenance snapshot together. Failure of
either independently transactional `apply`, or of any later pre-activation
step, requires that whole recovery point; retaining only one newly encrypted
domain is forbidden. A database-only, code-only, env-only, or root-only
rollback is forbidden.

After activation commits, cleanup, private/global evidence, or unlock failure keeps the
healthy new runtime and pointer. It must not stop writers, restore tags, or
attempt destructive rollback. Retain or reacquire `.deploy-lock` and record
`activation_committed_terminalization_incomplete`, then repair terminalization.
Terminal success order is fixed: clean rollback tags/maps, publish the final
mode-`0600` `cutover-result.json` with the persistent receipt digest, publish
the global activation receipt bound to activation/result digests, release
`.deploy-lock`, then mark complete. Success evidence must not coexist with
unresolved failure evidence.
Normal runtime has no legacy or dual-read path. It accepts only active `rde.v1`
and `sse.v1` envelopes and rejects raw Fernet. The Runtime Data tool supports a
separately approved future `rde.v1` rotation. The Service Settings tool supports
only the first raw-Fernet to `sse.v1` cutover; a later `sse.v1` rotation requires
a new approved old-key-ID contract.

If an exact green `production` revision changes only public static legal/policy
content under `site/terms/*`, an operator may manually run the static terms fast
path without rebuilding Docker images, running migrations, refreshing
providers, or restarting runtime services. The fast path must use a unique
root-owned mode-`0600` protected upload, acquire the normal remote
`.deploy-lock`, freeze and validate one direct managed `release-*` target, and
perform the terms replacement transactionally through `terms.previous`. Public
terms and liveness checks run before transaction cleanup and proved unlock. A
pre-commit failure restores the prior terms state and writes private failure
evidence; any incomplete recovery, cleanup, or unlock returns nonzero and
retains the shared lock and evidence for operator repair. This exception is
limited to static terms content; proxy, compose, application, runtime,
provider, database, and workflow changes must use the full production deploy
path.

## Emergency Rule

If production is broken and SSH hotfixing is unavoidable:

1. record the command or file changed;
2. verify `https://cloud.npc.ink/health/live`;
3. backport the fix to Git before the next deploy;
4. note whether rollback is still possible from the previous release.

## Upgrade Trigger

Add enforced GitHub branch protection and an independent Environment reviewer
when any of these become true:

- production has meaningful external users;
- more than one person can merge or deploy;
- paid customers or credits are active;
- production incidents would create material support or trust cost.
