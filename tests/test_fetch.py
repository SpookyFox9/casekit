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


# --- review hardening (security review 2026-11-22) -------------------------------------


@pytest.mark.parametrize("bad", ["api.example.com", b"api.example.com"])
def test_allowlist_given_as_a_string_is_refused(bad) -> None:
    with pytest.raises(TypeError, match="allowed_hosts"):
        fetch.fetch("https://a/", allowed_hosts=bad, transport=Transport())
    with pytest.raises(TypeError, match="schemes"):
        get("https://api.example.com/", Transport(), schemes="https")


@pytest.mark.parametrize(
    "entry", ["api.example.com/x", "api.example.com:443", "u@api.example.com", "a b", ""]
)
def test_allowlist_entries_must_be_bare_hostnames(entry: str) -> None:
    with pytest.raises(ValueError, match="hostname"):
        fetch.fetch("https://api.example.com/", allowed_hosts=[entry], transport=Transport())


def test_allowlist_entries_are_normalized() -> None:
    t = Transport(FakeResponse(body=b"ok"))
    resp = fetch.fetch("https://api.example.com/", allowed_hosts=["API.Example.COM."], transport=t)
    assert resp.body == b"ok"


@pytest.mark.parametrize(
    "url",
    ["https://api.example.com/a\tb", "https://api.example.com/\n", "https://api.ex ample.com/"],
)
def test_urls_with_whitespace_or_controls_are_refused(url: str) -> None:
    t = Transport()
    with pytest.raises(fetch.FetchError, match="whitespace or control"):
        get(url, t)
    assert t.requests == []


def test_downgrade_redirect_to_http_is_refused_even_when_http_is_allowed() -> None:
    t = Transport(FakeResponse(status=302, headers={"Location": "http://api.example.com/b"}))
    with pytest.raises(fetch.FetchError, match="downgrade"):
        get("https://api.example.com/a", t, max_redirects=1, schemes=("https", "http"))
    assert len(t.requests) == 1


@pytest.mark.parametrize(
    "location", ["https://api.example.com:8443/b", "https://cdn.example.com/b"]
)
def test_origin_change_keeps_only_safe_headers(location: str) -> None:
    t = Transport(
        FakeResponse(status=302, headers={"Location": location}), FakeResponse(body=b"ok")
    )
    sent = {
        "Authorization": "x",
        "X-API-Key": "k",
        "Private-Token": "p",
        "Accept": "*/*",
        "User-Agent": "u",
    }
    get("https://api.example.com/a", t, max_redirects=1, headers=sent)
    assert {k.lower() for k in t.requests[1].headers} == {"accept", "user-agent"}


def test_cross_origin_307_with_a_body_is_refused() -> None:
    t = Transport(FakeResponse(status=307, headers={"Location": "https://cdn.example.com/x"}))
    with pytest.raises(fetch.FetchError, match="body"):
        get("https://api.example.com/", t, method="POST", body=b"secret", max_redirects=1)


class SlowResponse(FakeResponse):
    """Each read advances a fake clock by one second."""

    def __init__(self, clock: list[float], body: bytes):
        super().__init__(body=body)
        self.clock = clock

    def read(self, n: int = -1) -> bytes:
        self.clock[0] += 1.0
        return self._body.read(min(n, 1) if n and n > 0 else 1)


def test_total_deadline_bounds_a_slow_body(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = [0.0]
    monkeypatch.setattr(fetch.time, "monotonic", lambda: clock[0])
    t = Transport(SlowResponse(clock, b"x" * 100))
    with pytest.raises(fetch.FetchError, match="deadline"):
        get("https://api.example.com/", t, total_timeout=5)


def test_size_cap_is_enforced_while_reading() -> None:
    with pytest.raises(fetch.FetchError, match="too large"):
        get(
            "https://api.example.com/",
            Transport(FakeResponse(body=b"x" * 200_000)),
            max_bytes=100_000,
        )


def test_disabled_redirects_say_so() -> None:
    t = Transport(FakeResponse(status=302, headers={"Location": "/x"}))
    with pytest.raises(fetch.FetchError, match="redirects are disabled"):
        get("https://api.example.com/", t)


def test_default_opener_ignores_proxy_environment() -> None:
    # build_opener skips the env-reading default ProxyHandler when one is passed, and drops an
    # empty ProxyHandler({}) (it has no protocol methods): so no handler proxies anything.
    proxies = [h for h in fetch._OPENER.handlers if isinstance(h, urllib.request.ProxyHandler)]
    assert all(h.proxies == {} for h in proxies)
    assert not any(name.endswith("_proxy") for h in fetch._OPENER.handlers for name in dir(h))
