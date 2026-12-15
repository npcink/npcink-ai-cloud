from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urlsplit

import httpx

from app.adapters.callbacks.base import (
    RuntimeCallbackDispatchError,
    RuntimeCallbackDispatchRequest,
    RuntimeCallbackDispatchResult,
)
from app.adapters.callbacks.signing import signed_callback_headers
from app.core.callback_security import (
    ResolvedRuntimeCallbackTarget,
    RuntimeCallbackTargetValidationError,
    resolve_runtime_callback_target,
)
from app.core.security import derive_stable_secret_digest


@dataclass(frozen=True, slots=True, repr=False)
class _BatchSigningKey:
    identity: tuple[str, str, bytes] | None
    key: str


class HttpRuntimeCallbackDispatcher:
    def __init__(
        self,
        *,
        timeout_seconds: float = 10.0,
        transport: httpx.BaseTransport | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self.timeout_seconds = timeout_seconds
        self.transport = transport
        self._client = client
        self._owns_client = client is None
        self._batch_signing_key: ContextVar[_BatchSigningKey | None] = ContextVar(
            "runtime_callback_batch_signing_key", default=None
        )

    @contextmanager
    def signing_batch(self) -> Iterator[None]:
        """Reuse at most one derived key in this context, never across batches."""
        token = self._batch_signing_key.set(_BatchSigningKey(None, ""))
        try:
            yield
        finally:
            self._batch_signing_key.reset(token)

    def _get_signing_key(self, request: RuntimeCallbackDispatchRequest) -> str:
        cached = self._batch_signing_key.get()
        if cached is None:
            return derive_stable_secret_digest(request.secret)
        # Registration is still read per attempt; rotation invalidates this entry
        # even when the operator retains the same site and key ID.
        identity = (
            request.site_id,
            request.key_id,
            hashlib.sha256(request.secret.encode("utf-8")).digest(),
        )
        if cached.identity == identity:
            return cached.key
        key = derive_stable_secret_digest(request.secret)
        self._batch_signing_key.set(_BatchSigningKey(identity, key))
        return key

    def _get_client(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(
                timeout=self.timeout_seconds,
                transport=self.transport,
                follow_redirects=False,
            )
        return self._client

    def dispatch(
        self,
        request: RuntimeCallbackDispatchRequest,
    ) -> RuntimeCallbackDispatchResult:
        try:
            resolved_target = resolve_runtime_callback_target(request.callback_url)
        except RuntimeCallbackTargetValidationError as error:
            raise RuntimeCallbackDispatchError(
                "runtime.callback_target_invalid",
                str(error),
                retryable=False,
            ) from error
        body = json.dumps(
            request.payload,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        headers = self._build_headers(request, body=body)
        try:
            client = self._get_client()
            outbound_request = client.build_request(
                "POST",
                request.callback_url,
                content=body,
                headers=headers,
            )
            self._pin_outbound_target(outbound_request, resolved_target=resolved_target)
            response = client.send(outbound_request, follow_redirects=False, stream=True)
        except httpx.TimeoutException as error:
            raise RuntimeCallbackDispatchError(
                "runtime.callback_timeout",
                f"callback delivery timed out: {error}",
                retryable=True,
            ) from error
        except httpx.HTTPError as error:
            raise RuntimeCallbackDispatchError(
                "runtime.callback_transport_error",
                f"callback delivery transport error: {error}",
                retryable=True,
            ) from error

        try:
            if 200 <= response.status_code < 300:
                return RuntimeCallbackDispatchResult(status_code=response.status_code)

            raise RuntimeCallbackDispatchError(
                "runtime.callback_delivery_failed",
                f"callback endpoint returned HTTP {response.status_code}",
                retryable=response.status_code >= 500 or response.status_code in {408, 409, 429},
                status_code=response.status_code,
            )
        finally:
            response.close()

    @staticmethod
    def _pin_outbound_target(
        request: httpx.Request,
        *,
        resolved_target: ResolvedRuntimeCallbackTarget,
    ) -> None:
        original_authority = request.url.netloc.decode("ascii")
        request.headers["Host"] = original_authority
        request.headers["Connection"] = "close"
        request.extensions["sni_hostname"] = resolved_target.host
        request.url = request.url.copy_with(host=str(resolved_target.ip_address))

    def close(self) -> None:
        if self._client is None or not self._owns_client:
            return
        self._client.close()
        self._client = None

    def _build_headers(
        self,
        request: RuntimeCallbackDispatchRequest,
        *,
        body: bytes,
    ) -> dict[str, str]:
        headers = {
            "content-type": "application/json",
            "X-Npcink-Cloud-Event": request.event,
            "X-Npcink-Run-Id": request.run_id,
            "X-Npcink-Trace-Id": request.trace_id,
        }
        if not request.key_id or not request.secret:
            return headers

        timestamp = request.timestamp or str(int(datetime.now(UTC).timestamp()))
        traceparent = request.traceparent or self._build_traceparent(request.trace_id)
        callback_id = request.callback_id or request.run_id
        parsed = urlsplit(request.callback_url)
        path = parsed.path or "/"
        headers.update(
            signed_callback_headers(
                route=path if not parsed.query else f"{path}?{parsed.query}",
                site_id=request.site_id,
                key_id=request.key_id,
                signing_key=self._get_signing_key(request),
                timestamp=timestamp,
                event=request.event,
                callback_id=callback_id,
                traceparent=traceparent,
                body=body,
            )
        )
        return headers

    def _build_traceparent(self, trace_id: str) -> str:
        normalized = str(trace_id or "").lower().replace("-", "")
        normalized = normalized.ljust(32, "0")[:32]
        parent_id = hashlib.sha256(f"{normalized}|runtime-callback".encode()).hexdigest()[:16]
        return f"00-{normalized}-{parent_id}-01"
