# CI Pytest Sharding v1

Status: active engineering standard.

## Purpose and boundary

The default branch keeps the complete backend pytest gate, but distributes
`tests/core`, `tests/api`, `tests/contract`, `tests/domain`, and `tests/workers` across four deterministic
weighted shards. Opt-in integration suites remain separate gates. Core/worker source changes also
select their unit suites in the targeted PR lane. Files remain the normal scheduling unit. A file whose rolling
weight exceeds 15 percent of the per-shard target may be divided by statically
discoverable pytest node ID when the same rolling evidence contains complete
node weights; otherwise selection fails safe to the whole file. The bounded
threshold prevents several material files from becoming an indivisible bundle
on one shard, including when pull-request-only instrumentation changes their
relative cost.
Before emitting node selectors, the scheduler compares current pytest
collection with static source discovery. Any imported, generated, hidden, or
otherwise unmatched test makes that file fall back to whole-file selection.

Production-promotion pull requests still execute this complete gate. After a
successful production PR records its exact tested Git tree in the governed CI
evidence receipt, the byte-identical production push reuses that result and
does not create a duplicate pytest timing sample. Only natural successful
`master` push artifacts remain scheduling-weight input.

This mechanism is CI scheduling evidence only. It must not change test
assertions, skip coverage, weaken release gates, or introduce a second runtime
control plane. The stable required check remains `backend`.

Targeted pull requests use a separate five-lane fast gate:

1. changed-source static and anti-drift checks;
2. deterministic contract shard 1;
3. deterministic contract shard 2;
4. deterministic contract shard 3;
5. impacted API/domain tests selected from changed paths.

The three contract lanes keep the same complete contract test set while
reducing the critical path of the persistent encryption-cutover hotspot. Their
total pytest work is unchanged; the incremental cost is one bounded environment
bootstrap. All lanes run in parallel and still aggregate into the stable
required `backend` check. `scripts/select-pr-backend-tests.py` owns the impacted-test
mapping. Central API/bootstrap files intentionally select all `tests/api`;
unknown future `app/api/**` files also fall back to all API tests with a
warning. A missing mapping therefore costs time but cannot silently reduce
coverage.

The complete backend lane uses four shards and is still selected for CI
configuration, dependencies, migrations, core models, and other high-risk
surfaces. Targeted-lane optimization must not change that authority.

The fourth shard was activated after runs `32087229487` and `32088789753`
repeatedly timed out shard 1 at 1200 seconds without a test assertion failure.
Collected pytest case counts now provide a one-second-per-case scheduling floor
so new and parameterized cases cannot appear nearly free when historical timing
weights are stale. With that floor, the three-shard assignment was balanced at
953, 947, and 970 collected cases but still predicted roughly 1078 seconds per
shard, satisfying the documented capacity trigger for a fourth shard.

## Weight source

`ci/pytest-backend-durations.json` is generated from complete
`pytest-backend-timing-shard-*` artifacts belonging to successful `master`
pushes.

The normal source is the five most recent full runs:

```bash
pnpm run ci:pytest:weights:refresh -- --recent-master 5
```

For a reproducible investigation, provide the exact successful run IDs:

```bash
pnpm run ci:pytest:weights:refresh -- \
  <run-id-1> <run-id-2> <run-id-3> <run-id-4> <run-id-5>
```

The generator first sums all shard reports within each run. For every file and
test node it stores the five-run mean plus population standard deviation. This
safety margin prevents a high-variance file from being grouped with several
other hotspots merely because its median run was fast. Runs without all four shard reports
are rejected in explicit mode and skipped in recent-master discovery mode. The
checked-in payload records every source run ID and the aggregation method.

One run must not become the durable weight source. GitHub-hosted runner speed
can vary enough to make one otherwise successful run an outlier.

Median aggregation remains available in the Python generator for bounded
diagnostics, but it is not the checked-in scheduling default.

## Drift observation

Every full CI run uploads its JUnit XML and selected-file list. The
`CI observability` job downloads those artifacts after the stable backend gate
finishes and reports:

- selected file count by shard;
- predicted and actual recorded test seconds;
- predicted and actual maximum-to-minimum ratio;
- files whose absolute drift exceeds 10 seconds and relative drift exceeds
  25 percent.

An actual shard ratio above `1.30`, or any material file drift, creates an
advisory Actions warning. This warning does not fail the required gate because
one runner can be temporarily slow.

## Changed-code coverage observation

Pull requests that enter the complete backend pytest lane and change Python
under `app/**` also collect branch coverage while the existing four shards
run. No separate coverage-only pytest execution is added. Each shard uploads one coverage.py
data file; `CI observability` combines the four files and compares the result
with the pull request diff. Pull requests without changed `app/**` Python keep
the original pytest command and publish a no-app-changes observation without
installing or running coverage.py.

The report is intentionally bounded:

- source scope is Python under `app/**` only;
- coverage.py traces only the changed Python files plus the lightweight
  `app/__init__.py` combine sentinel, not every `app/**` module executed by the
  test suite;
- the diff uses the checked-out PR merge candidate so changed line numbers
  match the source revision exercised by pytest;
- line coverage counts changed executable lines, excluding comments, blank
  lines, and other non-executable lines;
- branch coverage counts coverage.py branch arcs whose source line changed;
- the Markdown summary and JSON artifact are trend evidence only;
- no percentage threshold is configured and low coverage does not fail CI;
- missing, malformed, or incomplete coverage artifacts fail the reporting seam
  rather than publishing a misleading percentage.

Coverage collection runs only for pull requests. Natural `master` pushes keep
the existing timing and weight-refresh loop without paying the coverage
instrumentation cost. The stable required check remains `backend`; this pilot
does not change test selection, assertions, or release authority.

### Changed-code coverage observation cycle

Treat changed-code coverage as a bounded pilot until several naturally
occurring pull requests change Python under `app/**`. Do not manufacture pull
requests or full CI runs to complete the sample.

For each useful natural sample, retain enough evidence to distinguish test
cost from hosted-runner variation:

- changed Python file count, changed executable lines, and changed branch arcs;
- whether the report identified a real missing test or changed a review
  decision;
- each shard's wall time and JUnit recorded test time;
- `CI observability` time and any artifact, combine, rename, or diff-mapping
  anomaly.

Do not infer coverage overhead from one run. Compare multiple natural samples
and separate runner setup or scheduling variance from recorded pytest time and
coverage instrumentation. The initial implementation and cost correction are
recorded in the
[2026-08-08 changed-code coverage retrospective](history/engineering/2026/ai-development-changed-code-coverage-retrospective-2026-08-08.md).

Keep `threshold=null` during this observation cycle. A low percentage remains
advisory; incomplete or invalid evidence remains fail closed. Introducing a
merge threshold requires a separate reviewed change with stable natural
samples, critical-module justification, false-positive analysis, and an
explicit rollback.

Keep the pilot while its reports are accurate, its incremental cost remains
small, and it sometimes changes testing or review decisions. First narrow or
repair it, then remove it if natural samples show persistent material PR
latency, repeated artifact or line-mapping errors, or maintenance cost greater
than review value. Those conditions do not by themselves justify a dashboard,
database, external coverage service, or another test execution.

## Refresh and escalation rules

### SQLite fixture initialization

Before changing shard capacity, profile repeated schema creation. SQLite's
legacy driver transaction mode does not begin a transaction for DDL, even
inside SQLAlchemy's transaction context. Passing an engine to `create_all`
therefore commits each table and index separately. `app/core/db.py:init_schema`
explicitly begins the SQLite transaction and creates the complete schema on
that connection. This helper serves tests and development harnesses; production
schema changes remain governed Alembic migrations. Do not optimize this by
disabling journaling, reducing synchronous durability, sharing mutable fixture
databases, or changing production connection behavior.

Investigation of PR #944 run `35042814911` on 2026-09-16 found shard 1 timed out
twice at 1200 seconds without assertion failures (257 and 570 tests passed).
The first attempt's incomplete JUnit report attributed 644.2 seconds to the
connector API tests. These incomplete artifacts are diagnostic evidence, not
eligible scheduling weights. A local Python 3.14 probe of the same 64 tables
and 496 table/index DDL statements measured about 0.150 seconds without the
explicit transaction and 0.019 seconds with it. The profiled 13-case connector
validation group decreased from 6.07 to 4.34 seconds. These local measurements
do not predict hosted-runner wall time; the repaired PR's required backend
check remains the completion authority.

Guard the optimization with real SQLite tests for transactional DDL, complete
tables/indexes, rollback of a partial schema failure, idempotent initialization,
preserved data, and independent database files. Keep all API assertions, shard
counts, timing weights, and timeout limits intact.

### Scheduling evidence

1. Refresh weights through a focused PR; never push generated weights directly
   to `master`.
2. After a refresh, observe three naturally occurring successful full
   `master` runs. Do not manufacture an expensive run solely for timing data.
3. Treat the three-run median as the decision value. The target is
   `max/min <= 1.30`, with the slowest shard normally below 10 minutes.
4. If imbalance remains, first split consistently slow test files by coherent
   test scenario or remove repeated expensive fixture setup. When one stable
   hotspot is a material share of an entire shard target and a source split
   would only duplicate a large test harness, generated node weights may divide
   that file without a hand-maintained node manifest. The scheduler's
   material-share threshold is 15 percent of the predicted shard target.
   Static discovery must include new test functions, current pytest collection
   must match static discovery, and incomplete/dynamic discovery must fall back
   to the whole file. Keep all assertions and recovery semantics.
5. The fourth shard is justified only while collected-case-aware three-shard
   assignment remains balanced but the critical path still misses the agreed
   feedback target. Four jobs increase runner concurrency by 33 percent; do not
   add a fifth shard without a new natural-run capacity review.

The first files to investigate are the sustained timing leaders shown by the
rolling report, not files selected from one isolated run. Node-ID sharding is a
last resort. It must reuse the generated rolling weight payload rather than add
a hand-maintained scheduling manifest.

## Verification

For changes to this mechanism, run:

```bash
.venv/bin/python -m pytest -q \
  tests/dev/test_select_pytest_shard.py \
  tests/contract/test_select_pr_backend_tests.py \
  tests/dev/test_wait_pr_readiness.py \
  tests/dev/test_report_changed_code_coverage.py \
  tests/contract/test_ci_efficiency_contract.py
bash -n scripts/check-pr-backend-gate.sh scripts/refresh-pytest-duration-weights.sh
```

When `.github/workflows/ci.yml` or `ci/pytest-backend-durations.json` changes,
or when `scripts/select-pytest-shard.py` changes the scheduler itself, the pull
request intentionally enters the complete backend lane. That exact GitHub
Actions run is the orchestration and integration authority; do not duplicate
it with local Docker or M4.

Before committing generated weights, inspect `source_run_ids`, verify that each
run is a successful `master` push with four timing artifacts, and replay the
new assignment against a held-out run when diagnosing a regression.

For changed-code coverage policy or reporting changes, also verify the empty
target path, fully unexecuted changed-module fallback, malformed/incomplete
artifact failure, and Markdown/JSON agreement. GitHub Actions remains the
runtime evidence for CI orchestration; M4 is not part of this mechanism.
