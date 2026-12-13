from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

from .config import is_loopback_host
from .errors import EXIT_AUTH, EXIT_RATE_LIMIT, EXIT_UPSTREAM, CliError


@dataclass(slots=True)
class ApiResponse:
    status: int
    headers: Mapping[str, str]
    body: bytes


class Transport(Protocol):
    def get(self, url: str, headers: Mapping[str, str], timeout: float) -> ApiResponse: ...


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    # The token is scoped to the explicitly configured API and fixed service path.
    def redirect_request(self, *args: object, **kwargs: object) -> None:
        return None


class UrllibTransport:
    """The only transport shipped with the CLI; every request is a GET."""

    def __init__(self) -> None:
        self._opener = urllib.request.build_opener(_NoRedirects())
        self._loopback_opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), _NoRedirects()
        )

    def get(self, url: str, headers: Mapping[str, str], timeout: float) -> ApiResponse:
        request = urllib.request.Request(url, headers=dict(headers), method="GET")
        local = is_loopback_host(urllib.parse.urlsplit(url).hostname)
        opener = self._loopback_opener if local else self._opener
        try:
            with opener.open(request, timeout=timeout) as response:
                return ApiResponse(
                    status=int(response.status),
                    headers=dict(response.headers),
                    body=response.read(),
                )
        except urllib.error.HTTPError as error:
            with error:
                return ApiResponse(
                    status=int(error.code),
                    headers=dict(error.headers or {}),
                    body=error.read(),
                )
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise CliError(EXIT_UPSTREAM, "cli.network_error", str(error)) from error


@dataclass(slots=True)
class ApiClient:
    base_url: str
    token: str
    transport: Transport
    timeout: float = 30.0

    def get(self, path: str, params: Mapping[str, str]) -> dict[str, object]:
        url = f"{self.base_url}{path}"
        if params:
            url = f"{url}?{urllib.parse.urlencode(sorted(params.items()))}"
        response = self.transport.get(
            url,
            {"Authorization": f"Bearer {self.token}", "Accept": "application/json"},
            self.timeout,
        )
        if 300 <= response.status < 400:
            raise CliError(EXIT_UPSTREAM, "cli.redirect_refused", "set the final API base URL")
        if response.status >= 400:
            raise _error_from_response(response)
        try:
            envelope = json.loads(response.body)
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            raise CliError(
                EXIT_UPSTREAM,
                "cli.response_invalid",
                "response is not valid JSON",
            ) from error
        if not isinstance(envelope, dict) or not isinstance(envelope.get("status"), str):
            raise CliError(EXIT_UPSTREAM, "cli.response_invalid", "response envelope is invalid")
        if envelope.get("status") != "ok":
            code = str(envelope.get("error_code") or "cli.upstream_error")
            message = str(envelope.get("message") or "upstream request failed")
            raise _error_for_status(200, code, message)
        return envelope


def _error_from_response(response: ApiResponse) -> CliError:
    code = "cli.http_error"
    message = f"upstream returned HTTP {response.status}"
    try:
        envelope = json.loads(response.body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        envelope = None
    if isinstance(envelope, dict):
        code = str(envelope.get("error_code") or code)
        message = str(envelope.get("message") or message)
    return _error_for_status(response.status, code, message)


def _error_for_status(status: int, code: str, message: str) -> CliError:
    if status in (401, 403):
        return CliError(EXIT_AUTH, code, message)
    if status == 429:
        return CliError(EXIT_RATE_LIMIT, code, message)
    return CliError(EXIT_UPSTREAM, code, message)
