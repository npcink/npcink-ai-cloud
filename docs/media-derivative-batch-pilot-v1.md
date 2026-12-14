# Media derivative batch pilot v1

Scope (2026-12-14): the two-item Smart Ask Cloud execution pilot. No old-route
unpause, capability advertising, production enablement, plan change, WordPress
writes or separate scheduler. Toolbox should remain presentation-only.

## Request and read contract

- Set `NPCINK_CLOUD_MEDIA_DERIVATIVE_BATCH_PILOT_ENABLED=true` only on a
  disposable Cloud API and worker sharing the same PostgreSQL and artifact
  storage. The default is off; the runtime also rejects production environments
  and non-PostgreSQL databases even if set. Use a homogeneous API/worker revision
  and setting in the fixture. Do not toggle off with unfinished pilot jobs.
- First finish both signed existing uploads. `POST /v1/runtime/media/batches`
  uses the existing site signature, `runtime:execute`, and submission key.
  Body: `{"sources":[{"artifact_id":"art_…","sha256":"sha256:…"}, …],"quality":82}`.
  Exactly two distinct JPEG/PNG upload references, WebP only, no resizing or
  WordPress operation; quality defaults to 82. A source must have over 630
  seconds left at admission, matching the two five-minute worker attempts plus
  a buffer, and pass the existing byte limits and checksums. It must still be
  available when the worker reads it. It is not safe to promise completion for
  unuploaded images or a queue that outlasts the upload TTL.
- One registered `run_id` occupies one activity slot. The same site and key
  with the exact request returns the same receipt; changing the manifest or
  settings with that key returns 409. Accepted items contribute the existing
  media acceptance charge each, not a third fee for the parent. This includes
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
Redis as a wake-up hint only. The worker checks the same site execution cap for
live item leases and ordinary single-image jobs. PostgreSQL transaction locks
serialize slot checks and admission uses the existing commercial checks on the
whole bounded candidate. The worker commits its item claim before encoding,
and fences publication by attempt and lease under the parent lock. An expired
lease can be reclaimed once, without redoing completed siblings or billing a
second time; invalid input is terminal. Bytes can be encoded again after a
worker dies; the contract is one published item result, not exactly-once CPU
execution. Generic run cancellation/repair of the parent is not exposed in
this pilot. Future scale tests must cover physical stalls beyond the lease,
source transfer, storage capacity and multi-worker/multi-site fairness.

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
and stops its own cluster on exit. Do not point tests at shared DBs. Passing
this gate is not a browser acceptance, shared preview, or throughput promise
for 20, 100 or 1000 images. The next step is Addon/Smart Ask receipt integration
before a representative staged Cloud load test.
