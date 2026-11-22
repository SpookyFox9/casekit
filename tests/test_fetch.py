"""fetch: every network fact is faked through the injectable transport; no test opens a socket."""

from __future__ import annotations

import email.message
import io
import urllib.error
import urllib.request

import pytest

from casekit import fetch

HOSTS = ("api.example.com", "cdn.example.com")


class FakeResponse:
    def __init__(self, status: int = 200, body: bytes = b"{}", headers: dict | None = None):
        self.status = status
        self.headers = email.message.Message()
        for k, v in (headers or {}).items():
            self.headers[k] = v
        self._body = io.BytesIO(body)

    def read(self, n: int = -1) -> bytes:
        return self._body.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class Transport:
    """Plays back responses in order and records each request it was given."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests: list[urllib.request.Request] = []

    def __call__(self, request: urllib.request.Request, timeout: float):
        self.requests.append(request)
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def http_error(code: int, headers: dict | None = None) -> urllib.error.HTTPError:
    msg = email.message.Message()
    for k, v in (headers or {}).items():
        msg[k] = v
    return urllib.error.HTTPError("https://x", code, "err", msg, io.BytesIO(b""))


def get(url: str, transport, **kw):
    return fetch.fetch(url, allowed_hosts=HOSTS, transport=transport, **kw)


def test_ok_response() -> None:
    t = Transport(FakeResponse(body=b'{"a": 1}', headers={"Content-Type": "application/json"}))
    resp = get("https://api.example.com/v1?q=1", t)
    assert resp.status == 200 and resp.json() == {"a": 1}
    assert resp.headers["content-type"] == "application/json"


@pytest.mark.parametrize(
    "url",
    [
        "http://api.example.com/",  # scheme
        "https://evil.example.net/",  # host
        "https://api.example.com.evil.net/",  # suffix trick
        "https://user:pw@api.example.com/",  # credentials in URL
        "file:///etc/passwd",
        "not a url",
    ],
)
def test_disallowed_urls_never_reach_the_transport(url: str) -> None:
    t = Transport()
    with pytest.raises(fetch.FetchError):
        get(url, t)
    assert t.requests == []


def test_size_cap_by_body_and_by_content_length() -> None:
    with pytest.raises(fetch.FetchError, match="too large"):
        get("https://api.example.com/", Transport(FakeResponse(body=b"x" * 11)), max_bytes=10)
    big = FakeResponse(body=b"", headers={"Content-Length": "999"})
    with pytest.raises(fetch.FetchError, match="too large"):
        get("https://api.example.com/", Transport(big), max_bytes=10)


def test_redirects_are_refused_by_default() -> None:
    t = Transport(http_error(302, {"Location": "https://cdn.example.com/x"}))
    with pytest.raises(fetch.FetchError, match="redirect"):
        get("https://api.example.com/", t)


def test_cross_host_redirect_drops_credentials() -> None:
    t = Transport(
        FakeResponse(status=307, headers={"Location": "https://cdn.example.com/x"}),
        FakeResponse(body=b"ok"),
    )
    resp = get(
        "https://api.example.com/",
        t,
        max_redirects=1,
        headers={"Authorization": "Bearer t", "Accept": "*/*"},
    )
    assert resp.body == b"ok" and resp.url == "https://cdn.example.com/x"
    second = {k.lower() for k in t.requests[1].headers}
    assert "authorization" not in second and "accept" in second


def test_same_host_redirect_keeps_credentials() -> None:
    t = Transport(
        http_error(301, {"Location": "/moved"}),
        FakeResponse(body=b"ok"),
    )
    get("https://api.example.com/a", t, max_redirects=1, headers={"Authorization": "Bearer t"})
    assert t.requests[1].full_url == "https://api.example.com/moved"
    assert t.requests[1].get_header("Authorization") == "Bearer t"


def test_redirect_to_disallowed_host_is_refused() -> None:
    t = Transport(FakeResponse(status=302, headers={"Location": "https://evil.example.net/"}))
    with pytest.raises(fetch.FetchError, match="not allowed"):
        get("https://api.example.com/", t, max_redirects=3)
    assert len(t.requests) == 1


def test_redirect_limit() -> None:
    hop = {"Location": "https://api.example.com/again"}
    t = Transport(FakeResponse(status=302, headers=hop), FakeResponse(status=302, headers=hop))
    with pytest.raises(fetch.FetchError, match="redirect"):
        get("https://api.example.com/", t, max_redirects=1)


def test_303_turns_post_into_get_without_body() -> None:
    t = Transport(
        FakeResponse(status=303, headers={"Location": "/result"}),
        FakeResponse(body=b"done"),
    )
    get("https://api.example.com/jobs", t, method="POST", body=b"{}", max_redirects=1)
    assert t.requests[1].get_method() == "GET" and t.requests[1].data is None


def test_http_error_keeps_status_and_hides_query() -> None:
    t = Transport(http_error(403))
    with pytest.raises(fetch.FetchError) as info:
        get("https://api.example.com/v1?token=s3cret", t)
    assert info.value.status == 403
    assert "s3cret" not in str(info.value)


def test_transport_failure_is_wrapped() -> None:
    t = Transport(urllib.error.URLError("boom"))
    with pytest.raises(fetch.FetchError, match="boom"):
        get("https://api.example.com/", t)
    t = Transport(TimeoutError())
    with pytest.raises(fetch.FetchError, match="TimeoutError"):
        get("https://api.example.com/", t)


def test_invalid_json_is_a_fetch_error() -> None:
    resp = get("https://api.example.com/", Transport(FakeResponse(body=b"{nope")))
    with pytest.raises(fetch.FetchError, match="JSON"):
        resp.json()


def test_default_opener_never_follows_redirects() -> None:
    handler = fetch._NoRedirect()
    req = urllib.request.Request("https://api.example.com/")
    assert handler.redirect_request(req, None, 302, "Found", {}, "https://x/") is None


def test_options_are_validated() -> None:
    with pytest.raises(ValueError):
        get("https://api.example.com/", Transport(), max_bytes=0)
    with pytest.raises(ValueError):
        fetch.fetch("https://api.example.com/", allowed_hosts=())
