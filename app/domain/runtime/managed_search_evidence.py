"""Bind an existing tool receipt without exposing its contents."""

import hashlib
import json

from app.core.models import RunRecord


def binding_digest(parent: RunRecord, call_digest: str, child: RunRecord) -> str:
    # Consistency check against accidental cross-task reassignment, not a signature.
    fields = [
        "managed-search.v1",
        parent.site_id,
        parent.run_id,
        call_digest,
        child.run_id,
        child.account_id,
        child.idempotency_key,
        child.request_fingerprint,
    ]
    return hashlib.sha256(json.dumps(fields).encode()).hexdigest()
