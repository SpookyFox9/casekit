"""Bounded HTTP fetching: the one module in casekit that touches the network.

Every request is checked against a scheme + host allowlist before it is sent. Responses are
read in chunks under a size cap and one total deadline (shared by all redirect hops), on top
of the per-operation socket timeout. Redirects are refused unless `max_redirects` > 0; then
every hop is checked against the allowlist, https -> http is refused, and on any origin
change (scheme, host or port) only SAFE_HEADERS survive and a request body is never resent.
URLs with userinfo, whitespace or control characters are refused. The default transport
ignores proxy environment variables, so traffic can't leave through a proxy the allowlist
never saw.

Not covered (caller's job): DNS rebinding / internal addresses behind an allowed name. Only
allowlist names you control or trust.

The transport is injectable (stdlib by default, no HTTP client dependency): a callable
`transport(request, timeout=...)` returning a context-managed response with `.status`,
`.headers` and `.read(n)`, raising urllib.error.HTTPError/URLError like `urlopen`.
Error messages carry the method, host and path only: never the query string or headers.
"""

from __future__ import annotations

import http.client
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

DEFAULT_MAX_BYTES = 10 * 1024 * 1024
DEFAULT_TIMEOUT_S = 30.0  # per socket operation
DEFAULT_TOTAL_TIMEOUT_S = 120.0  # whole call, all hops
CHUNK_BYTES = 64 * 1024
REDIRECT_CODES = frozenset({301, 302, 303, 307, 308})
SAFE_HEADERS = frozenset({"accept", "accept-language", "user-agent", "content-type"})
_HOSTNAME = re.compile(
    r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$"
)
_UNSAFE_URL = re.compile(r"[\x00-\x20\x7f]")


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


# ProxyHandler({}) = ignore HTTP(S)_PROXY from the environment.
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)
_DEFAULT_TRANSPORT: Callable[..., Any] = _OPENER.open


def _redact(url: str) -> str:
    parts = urllib.parse.urlsplit(url)
    return f"{parts.scheme}://{parts.hostname or ''}{parts.path}"


def _names(value: Iterable[str], what: str) -> frozenset[str]:
    if isinstance(value, (str, bytes)):
        raise TypeError(f"{what} must be a collection of names, not a single string")
    return frozenset(str(v).lower().rstrip(".") for v in value)


def _allowlist(hosts: Iterable[str]) -> frozenset[str]:
    names = _names(hosts, "allowed_hosts")
    if not names:
        raise ValueError("allowed_hosts must name at least one host")
    bad = sorted(n for n in names if not _HOSTNAME.match(n))
    if bad:
        raise ValueError(f"allowed_hosts entries must be bare hostnames: {bad[:3]}")
    return names


Origin = tuple[str, str, int]


def _checked(url: str, schemes: frozenset[str], hosts: frozenset[str]) -> Origin:
    if _UNSAFE_URL.search(url):
        raise FetchError("URL contains whitespace or control characters")
    try:
        parts = urllib.parse.urlsplit(url)
        host = (parts.hostname or "").lower().rstrip(".")
        port = parts.port
    except ValueError:
        raise FetchError("malformed URL") from None
    scheme = parts.scheme.lower()
    if scheme not in schemes:
        raise FetchError(f"scheme {parts.scheme!r} is not allowed")
    if parts.username is not None or parts.password is not None:
        raise FetchError("credentials in the URL are not allowed; send them as a header")
    if host not in hosts:
        raise FetchError(f"host {host!r} is not allowed")
    return scheme, host, port or (443 if scheme == "https" else 80)


def _headers_of(obj: Any) -> dict[str, str]:
    return {k.lower(): v for k, v in (obj.items() if obj is not None else [])}


def _read_body(resp: Any, where: str, max_bytes: int, deadline: float) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        if time.monotonic() > deadline:
            raise FetchError(f"{where}: total deadline exceeded")
        chunk = resp.read(min(CHUNK_BYTES, max_bytes + 1 - total))
        if not chunk:
            return b"".join(chunks)
        total += len(chunk)
        if total > max_bytes:
            raise FetchError(f"{where}: response too large (limit {max_bytes} bytes)")
        chunks.append(chunk)


def _send(
    transport: Callable[..., Any],
    request: urllib.request.Request,
    timeout: float,
    max_bytes: int,
    deadline: float,
) -> tuple[int, dict[str, str], bytes]:
    where = f"{request.get_method()} {_redact(request.full_url)}"
    try:
        with transport(request, timeout=timeout) as resp:
            headers = _headers_of(resp.headers)
            status = int(getattr(resp, "status", 200))
            if status in REDIRECT_CODES:
                return status, headers, b""
            length = headers.get("content-length", "")
            if length.isdigit() and int(length) > max_bytes:
                raise FetchError(f"{where}: response too large (limit {max_bytes} bytes)")
            return status, headers, _read_body(resp, where, max_bytes, deadline)
    except urllib.error.HTTPError as exc:
        headers = _headers_of(exc.headers)
        exc.close()
        if exc.code in REDIRECT_CODES:
            return exc.code, headers, b""
        raise FetchError(f"{where}: HTTP {exc.code}", status=exc.code) from None
    except urllib.error.URLError as exc:
        raise FetchError(f"{where}: {exc.reason}") from None
    except (OSError, http.client.HTTPException, ValueError) as exc:
        raise FetchError(f"{where}: {type(exc).__name__}") from None


def _next_hop(
    status: int, url: str, location: str | None, method: str, body: bytes | None
) -> tuple[str, str, bytes | None]:
    if not location:
        raise FetchError(f"{method} {_redact(url)}: redirect without a Location")
    if status == 303 or (status in (301, 302) and method == "POST"):
        method, body = "GET", None
    return urllib.parse.urljoin(url, location), method, body


def fetch(
    url: str,
    *,
    allowed_hosts: Iterable[str],
    method: str = "GET",
    headers: Mapping[str, str] | None = None,
    body: bytes | None = None,
    max_bytes: int = DEFAULT_MAX_BYTES,
    timeout: float = DEFAULT_TIMEOUT_S,
    total_timeout: float = DEFAULT_TOTAL_TIMEOUT_S,
    max_redirects: int = 0,
    schemes: Iterable[str] = ("https",),
    transport: Callable[..., Any] | None = None,
) -> Response:
    """One bounded request (plus at most `max_redirects` checked hops)."""
    hosts = _allowlist(allowed_hosts)
    allowed_schemes = _names(schemes, "schemes")
    if max_bytes <= 0 or timeout <= 0 or total_timeout <= 0 or max_redirects < 0:
        raise ValueError("max_bytes and timeouts must be positive; max_redirects >= 0")
    deadline = time.monotonic() + total_timeout
    send = transport or _DEFAULT_TRANSPORT
    current_headers = dict(headers or {})
    origin = _checked(url, allowed_schemes, hosts)
    for hop in range(max_redirects + 1):
        # S310: the scheme and host of this hop were checked by _checked.
        request = urllib.request.Request(url, data=body, headers=current_headers, method=method)  # noqa: S310
        status, response_headers, data = _send(send, request, timeout, max_bytes, deadline)
        if status not in REDIRECT_CODES:
            return Response(status=status, url=url, body=data, headers=response_headers)
        if max_redirects == 0:
            raise FetchError(f"{method} {_redact(url)}: got a redirect; redirects are disabled")
        if hop == max_redirects:
            break
        url, method, body = _next_hop(status, url, response_headers.get("location"), method, body)
        new_origin = _checked(url, allowed_schemes, hosts)
        if origin[0] == "https" and new_origin[0] != "https":
            raise FetchError(f"{method} {_redact(url)}: refusing an https -> http downgrade")
        if new_origin != origin:
            if body is not None:
                raise FetchError(f"{method} {_redact(url)}: refusing to resend a body cross-origin")
            current_headers = {
                k: v for k, v in current_headers.items() if k.lower() in SAFE_HEADERS
            }
            origin = new_origin
    raise FetchError(f"{method} {_redact(url)}: too many redirects (limit {max_redirects})")
