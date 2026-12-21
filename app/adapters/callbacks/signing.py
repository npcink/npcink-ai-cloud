"""Signed outbound callbacks. The caller owns route selection and delivery."""
from __future__ import annotations

import hashlib

from app.core.security import build_hmac_signature


def signed_callback_headers(
    *,
    route: str,
    site_id: str,
    key_id: str,
    signing_key: str,
    timestamp: str,
    event: str,
    callback_id: str,
    traceparent: str,
    body: bytes,
) -> dict[str, str]:
    canonical = "\n".join(
        [
            "POST",
            route,
            site_id,
            key_id,
            timestamp,
            event,
            callback_id,
            traceparent,
            hashlib.sha256(body).hexdigest(),
        ]
    )
    return {
        "X-Npcink-Site-Id": site_id,
        "X-Npcink-Key-Id": key_id,
        "X-Npcink-Timestamp": timestamp,
        "X-Npcink-Signature": build_hmac_signature(signing_key, canonical),
        "X-Npcink-Cloud-Event": event,
        "X-Npcink-Callback-Id": callback_id,
        "traceparent": traceparent,
    }
