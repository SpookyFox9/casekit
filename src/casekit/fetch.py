"""Bounded HTTP fetching: the one module in casekit that touches the network.

Every request is checked against a scheme + host allowlist before it is sent; responses are
size-capped; each request has a timeout. Redirects are refused unless `max_redirects` > 0,
and then every hop is checked against the allowlist and sensitive headers (credentials) are
dropped when the host changes. URLs with userinfo (`user:pw@host`) are refused.

The transport is injectable (stdlib by default, no HTTP client dependency): a callable
`transport(request, timeout)` returning a context-managed response with `.status`, `.headers`
and `.read(n)`, raising urllib.error.HTTPError/URLError like `urllib.request.urlopen`.
Error messages carry the method, host and path only: never the query string or headers.
"""

from __future__ import annotations

import http.client
import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

DEFAULT_MAX_BYTES = 10 * 1024 * 1024
DEFAULT_TIMEOUT_S = 30.0
REDIRECT_CODES = frozenset({301, 302, 303, 307, 308})
SENSITIVE_HEADERS = frozenset({"authorization", "cookie", "proxy-authorization", "x-apikeys"})


class FetchError(RuntimeError):
    """A fetch failed or was refused. `status` is the HTTP status when there was one."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Response:
    status: int
    url: str
    body: bytes
    headers: Mapping[str, str] = field(default_factory=dict)  # lower-cased names

    def text(self, encoding: str = "utf-8") -> str:
        return self.body.decode(encoding, errors="replace")

    def json(self) -> Any:
        try:
            return json.loads(self.body)
        except (ValueError, RecursionError):
            raise FetchError(f"{_redact(self.url)} returned invalid JSON") from None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow a redirect inside urllib: it would copy credentials to the new host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        return None


_DEFAULT_TRANSPORT: Callable[..., Any] = urllib.request.build_opener(_NoRedirect).open


def _redact(url: str) -> str:
    parts = urllib.parse.urlsplit(url)
    return f"{parts.scheme}://{parts.hostname or ''}{parts.path}"


def _checked(url: str, schemes: frozenset[str], hosts: frozenset[str]) -> str:
    try:
        parts = urllib.parse.urlsplit(url)
        host = (parts.hostname or "").lower()
        _ = parts.port  # raises ValueError on a malformed port
    except ValueError:
        raise FetchError("malformed URL") from None
    if parts.scheme.lower() not in schemes:
        raise FetchError(f"scheme {parts.scheme!r} is not allowed")
    if parts.username is not None or parts.password is not None:
        raise FetchError("credentials in the URL are not allowed; send them as a header")
    if host not in hosts:
        raise FetchError(f"host {host!r} is not allowed")
    return host


def _send(
    transport: Callable[..., Any], request: urllib.request.Request, timeout: float, max_bytes: int
) -> tuple[int, dict[str, str], bytes]:
    where = f"{request.get_method()} {_redact(request.full_url)}"
    try:
        with transport(request, timeout=timeout) as resp:
            headers = {k.lower(): v for k, v in resp.headers.items()}
            status = int(getattr(resp, "status", 200))
            if status in REDIRECT_CODES:
                return status, headers, b""
            length = headers.get("content-length", "")
            if length.isdigit() and int(length) > max_bytes:
                raise FetchError(f"{where}: response too large (limit {max_bytes} bytes)")
            body = resp.read(max_bytes + 1)
    except urllib.error.HTTPError as exc:
        headers = {k.lower(): v for k, v in (exc.headers or {}).items()}
        if exc.code in REDIRECT_CODES:
            return exc.code, headers, b""
        raise FetchError(f"{where}: HTTP {exc.code}", status=exc.code) from None
    except urllib.error.URLError as exc:
        raise FetchError(f"{where}: {exc.reason}") from None
    except (OSError, http.client.HTTPException, ValueError) as exc:
        raise FetchError(f"{where}: {type(exc).__name__}") from None
    if len(body) > max_bytes:
        raise FetchError(f"{where}: response too large (limit {max_bytes} bytes)")
    return status, headers, body


def fetch(
    url: str,
    *,
    allowed_hosts: Iterable[str],
    method: str = "GET",
    headers: Mapping[str, str] | None = None,
    body: bytes | None = None,
    max_bytes: int = DEFAULT_MAX_BYTES,
    timeout: float = DEFAULT_TIMEOUT_S,
    max_redirects: int = 0,
    schemes: Iterable[str] = ("https",),
    transport: Callable[..., Any] | None = None,
) -> Response:
    """One bounded request (plus at most `max_redirects` checked hops)."""
    hosts = frozenset(h.lower() for h in allowed_hosts)
    allowed_schemes = frozenset(s.lower() for s in schemes)
    if not hosts:
        raise ValueError("allowed_hosts must name at least one host")
    if max_bytes <= 0 or timeout <= 0 or max_redirects < 0:
        raise ValueError("max_bytes and timeout must be positive; max_redirects >= 0")
    send = transport or _DEFAULT_TRANSPORT
    current_headers = dict(headers or {})
    host = _checked(url, allowed_schemes, hosts)
    for hop in range(max_redirects + 1):
        # S310: the scheme and host of this hop were checked by _checked before the loop/redirect.
        request = urllib.request.Request(url, data=body, headers=current_headers, method=method)  # noqa: S310
        status, response_headers, data = _send(send, request, timeout, max_bytes)
        if status not in REDIRECT_CODES:
            return Response(status=status, url=url, body=data, headers=response_headers)
        if hop == max_redirects:
            break
        location = response_headers.get("location")
        if not location:
            raise FetchError(f"{method} {_redact(url)}: redirect without a Location")
        url = urllib.parse.urljoin(url, location)
        new_host = _checked(url, allowed_schemes, hosts)
        if new_host != host:
            current_headers = {
                k: v for k, v in current_headers.items() if k.lower() not in SENSITIVE_HEADERS
            }
            host = new_host
        if status == 303 or (status in (301, 302) and method == "POST"):
            method, body = "GET", None
    raise FetchError(f"{method} {_redact(url)}: too many redirects (limit {max_redirects})")
