import httpx

import flight_search as fs


def _response(status=200, text="", headers=None):
    return httpx.Response(status, text=text, headers=headers or {})


# --- redirect extraction ---------------------------------------------------


def test_extract_redirect_from_location_header():
    resp = _response(302, headers={"location": "https://airline.example/book?x=1"})
    assert fs._extract_redirect_url(resp) == "https://airline.example/book?x=1"


def test_extract_redirect_from_meta_refresh():
    html = '<html><head><meta http-equiv="refresh" content="0; url=\'https://ota.example/a?b=1&amp;c=2\'"></head></html>'
    assert fs._extract_redirect_url(_response(200, html)) == "https://ota.example/a?b=1&c=2"


def test_extract_redirect_ignores_unrelated_meta_and_returns_none():
    html = '<meta charset="utf-8"><meta name="viewport" content="width=device-width">'
    assert fs._extract_redirect_url(_response(200, html)) is None


def test_extract_offer_prefers_together_then_departing():
    assert fs._extract_offer({"together": {"price": 1}, "departing": {"price": 2}}) == {"price": 1}
    assert fs._extract_offer({"departing": {"price": 2}}) == {"price": 2}
    assert fs._extract_offer({}) is None


# --- cheapest-seller selection ----------------------------------------------


def _option(seller, price, with_request=True):
    offer = {"book_with": seller, "price": price}
    if with_request:
        offer["booking_request"] = {"url": f"https://g.example/{seller}", "post_data": "x"}
    return {"together": offer}


async def test_resolve_picks_cheapest_not_first(monkeypatch):
    options = [_option("Airline", 300), _option("CheapOTA", 120), _option("OtherOTA", 200)]

    async def fake_search(params):
        return {"booking_options": options}

    resolved = []

    async def fake_redirect(req):
        resolved.append(req["url"])
        return "https://vendor.example/" + req["url"].rsplit("/", 1)[1]

    monkeypatch.setattr(fs, "_run_search", fake_search)
    monkeypatch.setattr(fs, "_resolve_redirect", fake_redirect)

    link, raw = await fs._resolve_booking_link({"booking_token": "t"}, {})
    assert link == {"url": "https://vendor.example/CheapOTA", "book_with": "CheapOTA", "price": 120}
    assert raw == options
    assert resolved == ["https://g.example/CheapOTA"]  # only the winner is resolved


async def test_resolve_skips_offers_without_request_or_price(monkeypatch):
    options = [
        _option("NoRequest", 50, with_request=False),
        {"together": {"book_with": "NoPrice", "booking_request": {"url": "u", "post_data": "x"}}},
        _option("Real", 400),
    ]

    async def fake_search(params):
        return {"booking_options": options}

    async def fake_redirect(req):
        return "https://vendor.example/real"

    monkeypatch.setattr(fs, "_run_search", fake_search)
    monkeypatch.setattr(fs, "_resolve_redirect", fake_redirect)
    link, _ = await fs._resolve_booking_link({"booking_token": "t"}, {})
    assert link["book_with"] == "Real"


async def test_resolve_without_token_makes_no_search(monkeypatch):
    async def boom(params):
        raise AssertionError("should not search")

    monkeypatch.setattr(fs, "_run_search", boom)
    assert await fs._resolve_booking_link({}, {}) == (None, [])


async def test_resolve_keeps_raw_options_when_redirect_fails(monkeypatch):
    options = [_option("A", 100)]

    async def fake_search(params):
        return {"booking_options": options}

    async def no_redirect(req):
        return None

    monkeypatch.setattr(fs, "_run_search", fake_search)
    monkeypatch.setattr(fs, "_resolve_redirect", no_redirect)
    link, raw = await fs._resolve_booking_link({"booking_token": "t"}, {})
    assert link is None
    assert raw == options  # still usable for "Compare sellers"


# --- the redirect POST to Google's click-redirector --------------------------------


import httpx as _httpx  # noqa: E402  (kept next to the tests that use it)
import serpapi  # noqa: E402


_REAL_ASYNC_CLIENT = _httpx.AsyncClient  # captured once, so patching twice in one test can't nest the fakes


def _mock_http(monkeypatch, handler):
    def factory(**kwargs):
        return _REAL_ASYNC_CLIENT(transport=_httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(fs.httpx, "AsyncClient", factory)


async def test_redirect_posts_the_booking_request_and_returns_the_vendor_url(monkeypatch):
    seen = {}

    def handler(request):
        seen.update(method=request.method, url=str(request.url), body=request.content, ctype=request.headers["content-type"])
        return _httpx.Response(302, headers={"location": "https://www.goindigo.in/book?x=1"})

    _mock_http(monkeypatch, handler)
    url = await fs._resolve_redirect({"url": "https://www.google.com/travel/clk/f", "post_data": "u=abc&t=1"})
    assert url == "https://www.goindigo.in/book?x=1"
    assert seen == {"method": "POST", "url": "https://www.google.com/travel/clk/f", "body": b"u=abc&t=1", "ctype": "application/x-www-form-urlencoded"}


async def test_redirect_follows_a_meta_refresh_page_too(monkeypatch):
    page = "<html><head><meta content=\"0;url='https://ota.example/a?b=1&amp;c=2'\" http-equiv=\"refresh\"></head></html>"
    _mock_http(monkeypatch, lambda request: _httpx.Response(200, text=page))
    assert await fs._resolve_redirect({"url": "https://g/x", "post_data": "p"}) == "https://ota.example/a?b=1&c=2"


async def test_redirect_failures_return_none_instead_of_raising(monkeypatch):
    def boom(request):
        raise _httpx.ConnectError("network down")

    _mock_http(monkeypatch, boom)
    assert await fs._resolve_redirect({"url": "https://g/x", "post_data": "p"}) is None
    _mock_http(monkeypatch, lambda request: _httpx.Response(200, text="<html>no redirect here</html>"))
    assert await fs._resolve_redirect({"url": "https://g/x", "post_data": "p"}) is None


# --- _resolve_booking_link failure branches ----------------------------------------


async def test_booking_link_serpapi_failures_degrade_to_no_link(monkeypatch):
    for error in (serpapi.SerpApiError("quota"), RuntimeError("SERPAPI_API_KEY is not set")):

        async def failing(params, error=error):
            raise error

        monkeypatch.setattr(fs, "_run_search", failing)
        assert await fs._resolve_booking_link({"booking_token": "t"}, {}) == (None, [])


async def test_booking_link_with_no_options_or_nothing_resolvable(monkeypatch):
    async def empty(params):
        return {"booking_options": []}

    monkeypatch.setattr(fs, "_run_search", empty)
    assert await fs._resolve_booking_link({"booking_token": "t"}, {}) == (None, [])

    unresolvable = [{"together": {"book_with": "NoRequest", "price": 100}}]

    async def no_requests(params):
        return {"booking_options": unresolvable}

    monkeypatch.setattr(fs, "_run_search", no_requests)
    assert await fs._resolve_booking_link({"booking_token": "t"}, {}) == (None, unresolvable)  # raw options still kept


async def test_booking_search_sends_the_token_alongside_the_original_params(monkeypatch):
    seen = {}

    async def capture(params):
        seen.update(params)
        return {"booking_options": []}

    monkeypatch.setattr(fs, "_run_search", capture)
    await fs._resolve_booking_link({"booking_token": "tok-9"}, {"engine": "google_flights", "currency": "INR"})
    assert seen == {"engine": "google_flights", "currency": "INR", "booking_token": "tok-9"}


# --- the SerpAPI client and a malformed redirect page --------------------------------------


async def test_serpapi_client_is_built_once_and_searches_run_off_the_event_loop(monkeypatch):
    import threading

    built = []

    class FakeClient:
        def __init__(self, api_key):
            built.append(api_key)

        def search(self, params):
            return {"echo": params, "thread": threading.current_thread().name}

    monkeypatch.setattr(fs.serpapi, "Client", FakeClient)
    monkeypatch.setattr(fs, "_client", None)
    monkeypatch.setenv("SERPAPI_API_KEY", "key-123")

    first = await fs._run_search({"q": 1})
    second = await fs._run_search({"q": 2})
    assert built == ["key-123"]  # one client, reused
    assert first["echo"] == {"q": 1} and second["echo"] == {"q": 2}
    assert first["thread"] != threading.current_thread().name  # the blocking HTTP call didn't run on the event loop


def test_meta_refresh_without_a_usable_content_attribute_yields_no_url():
    for page in ('<meta http-equiv="refresh">', '<meta http-equiv="refresh" content="5">', '<meta name="viewport" content="width=device-width">'):
        assert fs._extract_redirect_url(_httpx.Response(200, text=page)) is None


# --- only real web URLs ever become links ---------------------------------------------------


import pytest as _pytest  # noqa: E402

SAFE_URLS = [
    "https://www.goindigo.in/book?x=1&y=2",
    "http://staging.vendor.example/pay",
    "HTTPS://WWW.EXAMPLE.COM/UPPER",
    "  https://padded.example/x  ",
    "https://user@host.example:8443/p?q=1#frag",
]
UNSAFE_URLS = [
    "javascript:alert(document.cookie)",
    "JaVaScRiPt:alert(1)",
    "java\tscript:alert(1)",  # a tab inside the scheme is stripped by URL parsers
    "  javascript:alert(1)",
    "data:text/html,<script>alert(1)</script>",
    "vbscript:msgbox(1)",
    "file:///etc/passwd",
    "ftp://files.example/x",
    "//evil.example/protocol-relative",
    "/just/a/path",
    "https://",  # no host
    "http:///no-host",
    "http://[::1",  # malformed IPv6 host: the URL parser itself raises ValueError
    "",
    "   ",
    "not a url",
]


@_pytest.mark.parametrize("url", SAFE_URLS)
def test_real_web_urls_are_allowed(url):
    assert fs.is_safe_web_url(url) is True


@_pytest.mark.parametrize("url", UNSAFE_URLS)
def test_script_data_relative_and_hostless_urls_are_refused(url):
    assert fs.is_safe_web_url(url) is False


@_pytest.mark.parametrize("hostile", ["javascript:alert(1)", "data:text/html,x", "//evil.example/x", "/relative"])
async def test_a_hostile_redirect_is_never_turned_into_a_booking_link(monkeypatch, hostile):
    _mock_http(monkeypatch, lambda request: _httpx.Response(302, headers={"location": hostile}))
    assert await fs._resolve_redirect({"url": "https://g/x", "post_data": "p"}) is None


async def test_a_hostile_meta_refresh_is_refused_too(monkeypatch):
    page = '<meta content="0;url=\'javascript:alert(1)\'" http-equiv="refresh">'
    _mock_http(monkeypatch, lambda request: _httpx.Response(200, text=page))
    assert await fs._resolve_redirect({"url": "https://g/x", "post_data": "p"}) is None


async def test_the_booking_link_falls_back_to_unavailable_not_to_a_hostile_url(monkeypatch):
    async def booking_options(params):
        return {"booking_options": [{"together": {"book_with": "Evil OTA", "price": 1, "booking_request": {"url": "https://g/evil", "post_data": "x"}}}]}

    monkeypatch.setattr(fs, "_run_search", booking_options)
    _mock_http(monkeypatch, lambda request: _httpx.Response(302, headers={"location": "javascript:alert(1)"}))
    link, raw = await fs._resolve_booking_link({"booking_token": "t"}, {})
    assert link is None and len(raw) == 1  # no link, but the other sellers' data is still kept


async def test_seller_comparison_drops_a_hostile_seller_and_keeps_the_rest(monkeypatch):
    def handler(request):
        target = "javascript:alert(1)" if request.url.path.endswith("evil") else "https://vendor.example/ok"
        return _httpx.Response(302, headers={"location": target})

    _mock_http(monkeypatch, handler)
    state = fs.SessionState(user_id="u")
    state.search_params = {"currency": "INR"}
    state.raw_booking_options = {
        1: [
            {"together": {"book_with": "Evil", "price": 100, "booking_request": {"url": "https://g/evil", "post_data": "x"}}},
            {"together": {"book_with": "Fine", "price": 200, "booking_request": {"url": "https://g/fine", "post_data": "x"}}},
        ]
    }
    from helpers import invoke_tool

    await invoke_tool(fs.get_reseller_options, state, itinerary_number=1)
    assert [s["book_with"] for s in state.reseller_options[1]] == ["Fine"]
    assert state.reseller_options[1][0]["url"] == "https://vendor.example/ok"
