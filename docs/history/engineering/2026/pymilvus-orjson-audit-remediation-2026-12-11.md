# PyMilvus / orjson dependency audit remediation (2026-12-11)

Status: development candidate; not shared Zilliz, M4, or production acceptance.

## Why

The existing `zilliz` extra resolves `pymilvus 2.6.16` → `orjson 3.13.0`.
The locked Zilliz audit on Cloud PR #1493 reported `PYSEC-2026-4403` through
`PYSEC-2026-4406`. Its manifest and lock were unchanged from `628747e4`.
At candidate preparation PyPI had no newer `orjson` release, and upgrading
PyMilvus within the newer 2.6 or published 3.x releases did not remove the
dependency. No advisory is suppressed; both default and Zilliz audits remain required.

## Scope and compatibility

Pin only the optional `zilliz` extra to upstream `pymilvus==2.6.2`, the last
published 2.6 patch before the switch to `orjson`. It uses `ujson` and does
not require Milvus Lite for remote use. The adapter, HTTPS cluster and token
configuration, collection/schema, and default `postgres_json` selection
are unchanged. Do not remove Zilliz from the production package or downgrade
to a different SDK minor just to silence an audit.

Local evidence on the resolved graph: both locked audits passed; the package
resolved with hashed binary distributions for Python 3.15 x86-64 musl; SDK
methods and signatures used by the adapter are present. The unchanged Cloud
adapter ran against a disposable Milvus Lite store with PyMilvus 2.6.2:
create and describe collection, upsert, scoped query/search/delete, and
retention of a second site's row. Milvus Lite and its setuptools compatibility
pin were used only in the scratch smoke environment, not added to the project
lock. Neither the local store nor the wheel dry run proves live hosted compatibility.

## Exit and rollback

Wait for the exact candidate's GitHub backend and production-image checks.
Before a separate runtime promotion, verify the live compatible Zilliz route
in an authorized environment, without using customer data for the smoke.
Rollback is a revert with the prior locked image; it restores the outstanding
audit issue and must not be used to bypass a protected release. Remove the
pin once a newer compatible PyMilvus resolves to an audited serializer and
passes the same focused vector check.
