# Media derivative batch pilot v1

Scope (2026-12-14): the default two-item Smart Ask Cloud execution pilot and
isolated 20/100/1000-item scale gates. No old-route unpause, capability
advertising, production enablement, live plan change, WordPress writes or
separate scheduler. Toolbox should remain presentation-only.

## Request and read contract

- Set `NPCINK_CLOUD_MEDIA_DERIVATIVE_BATCH_PILOT_ENABLED=true` only on a
  disposable Cloud API and worker sharing the same PostgreSQL and artifact
  storage. The default is off; the runtime also rejects production environments
  and non-PostgreSQL databases even if set. Use a homogeneous API/worker revision
  and setting in the fixture. Do not toggle off with unfinished pilot jobs.
- First finish all signed existing uploads. `POST /v1/runtime/media/batches`
  uses the existing site signature, `runtime:execute`, and submission key.
  Body: `{"sources":[{"artifact_id":"art_…","sha256":"sha256:…"}, …],"quality":82}`.
  Exactly two distinct JPEG/PNG upload references by default. The disposable
  scale fixture may set `NPCINK_CLOUD_MEDIA_DERIVATIVE_BATCH_PILOT_MAX_ITEMS`
  up to 1000. This is not the older planning chunk setting and does not raise
  the independently enforced queue or commercial quotas. The signed manifest
  is stream-capped at 16 KiB normally, or 160 KiB for a pilot explicitly sized
  above 100 in a development/test environment. A compact 1000-reference manifest
  is about 135 KiB; sources use the existing separate signed upload transport.
  To recover an already admitted run after a configuration change, prefer the
  signed GET lookup; an older manifest can exceed the current POST byte cap.
  WebP only, no resizing or WordPress operation; quality defaults to 82.
  A source must have over 630 seconds left at admission, matching the two
  five-minute worker attempts plus a buffer, and pass the existing byte limits
  and checksums. It must still be available when the worker reads it. It is not safe to promise completion for
  unuploaded images or a queue that outlasts the upload TTL.
- One registered `run_id` occupies one activity slot. The same site and key
  with the exact request returns the same receipt; changing the manifest or
  settings with that key returns 409. Accepted items contribute the existing
  media acceptance charge each, not a third fee for the parent. Admission
  reserves this same run-meter amount; the batch never calls a model and
  does not reserve image-recommendation provider credits. This includes
  items which subsequently fail processing, like existing individually
  accepted media jobs. No second charge on replay, worker retry or lookup.
- If the submission response is lost, use the existing signed
  `GET /v1/runs/by-idempotency/{idempotency_key}`, then
  `GET /v1/runtime/media/batches/{run_id}` (`runtime:read`) for the item statuses
  and available artifact previews. `outcome` is `pending`, `complete`,
  `partial_success` or `failed`; never equate a terminal parent with all items
  succeeding. Available batch artifact descriptors serialize expiry in UTC
  regardless of the PostgreSQL session time zone, without changing the expiry
  instant. Artifacts use the same signed download and ACK services, with the
  existing expiry rules. After expiry the receipt is not permission to
  recreate or deliver the artifact. Neither read dispatches work.

## Execution and recovery

The existing Cloud queue worker polls the durable parent/child records, with
Redis as a wake-up hint only. Each worker alternates its first choice between
batch items and ordinary queued runs across polls, even with a one-run drain.
This is not a global fairness/SLA guarantee. The worker checks the same site
execution cap for live item leases and ordinary single-image jobs. PostgreSQL
transaction locks serialize slot checks and admission uses the existing
commercial checks on the whole bounded candidate. The worker commits its item claim before encoding,
and fences publication by attempt and lease under the parent lock. An expired
lease can be reclaimed once, without redoing completed siblings or billing a
second time; invalid input is terminal. Bytes can be encoded again after a
worker dies; the contract is one published item result, not exactly-once CPU
execution. Item completion aggregates statuses without reading siblings'
artifacts; receipt reads bulk-load the present artifacts owned by the batch. Generic run
cancellation/repair of the parent is not exposed. Future scale tests must
cover physical stalls beyond the lease, remote transfer, storage capacity and
multi-worker/multi-site fairness.

## Reproduce

With the repository's Python dependencies and local PostgreSQL binaries:

```sh
PG_BIN=/absolute/postgresql/bin PYTHON=/absolute/venv/bin/python \
  ./scripts/media-derivative-batch-pilot-proof.sh
```

The script creates a private Unix-socket-only PostgreSQL cluster, validates
migration up/down/up and exercises signed upload, admission, idempotency,
worker overlap with 1/2 slots, process exit and fenced recovery, cross-site
isolation, another site's single work, partial failure, expiry and default-off
behavior. It prints the source identity, executes no provider fixture requests,
and stops its own cluster on exit. Do not point tests at shared DBs.

The default 20-item gate uses real signed loopback HTTP and mixed synthetic JPEG/PNG
files, two runtime workers on the disposable PostgreSQL, and filesystem
artifacts. At both 1 and 2 execution slots it requires one acceptance/ledger
entry, all 20 WebPs delivered and decoded at their original dimensions, no
changed-manifest replay, positive source/output validity headroom, and a
separate site's ordinary small job completing without waiting through most of
the batch. It emits transfer, SQL, codec, overall processing and small-job
timings, sequential upload spool peak, retained artifact bytes and process
high-water RSS. The transfer timings are not WAN/object-store timings; RSS is
cumulative for the fixture process and the spool metric covers media ingress,
not the peak disk usage of the whole system. The test takes no
model calls and does not exercise WordPress mutations.

Set `NPCINK_TEST_MEDIA_BATCH_SCALE_ITEMS=100` when running the same proof
script for the larger fixture. It replaces the 20-image pair with a 100-image
pair and normally takes several minutes. It deliberately waits one standard
rate window plus one second after the first 80 source uploads and again after
the first 80 downloads; the same key and default 90/key/60s guards remain in
force. Pace metrics are separate from I/O and encoding metrics. This pacing
lives in the fixture, not a new client workflow.

`NPCINK_TEST_MEDIA_BATCH_SCALE_ITEMS=1000` selects one two-slot experiment
(the 20/100-item gates compare both slots). It increases the queue ceiling and
sets a finite, exactly 1000-credit allowance only in its disposable database.
Rate windows stay unchanged, so allow around 25–30 minutes for segmented
upload and delivery. The fixture aborts on a low free-disk reserve, staged byte
budgets, inadequate source validity before admission, expiring outputs, or
lack of worker completion within its processing deadline. It checks a fresh
signed observer sees the same run while it is executing, plus exact verified
files, one charged parent and progress for the other site's small task. The
scale gate does not establish WAN/object-store performance, shared previews,
customer limits, or approval/replacement. Do not enable it on a live site.
