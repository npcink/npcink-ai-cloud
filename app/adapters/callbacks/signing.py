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


def projection_callback_headers(
    *,
    route: str,
    site_id: str,
    key_id: str,
    secret: str,
    timestamp: str,
    event: str,
    callback_id: str,
    trace_seed: str,
    body: bytes,
) -> dict[str, str]:
    # Projection workers use the WordPress route and SHA-256, not the runtime key.
    trace_id = hashlib.sha256(trace_seed.encode()).hexdigest()[:32]
    parent_id = hashlib.sha256(f"{trace_id}|parent".encode()).hexdigest()[:16]
    return {
        "content-type": "application/json",
        **signed_callback_headers(
            route=route,
            site_id=site_id,
            key_id=key_id,
            signing_key=hashlib.sha256(secret.encode()).hexdigest(),
            timestamp=timestamp,
            event=event,
            callback_id=callback_id,
            traceparent=f"00-{trace_id}-{parent_id}-01",
            body=body,
        ),
    }
