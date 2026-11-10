"""fetch_page and its guard, with DNS and HTTP answered by the tests: no network.
See docs/specs/agents/"Web Search Agent.md" §5.2 and §5.3."""

import asyncio

import httpx
import pytest

from app.tools.web import fetch, guard
from app.tools.web.search import WebError

PUBLIC = "93.184.215.14"
# One per range the guard must refuse (spec §5.3), plus the tricky spellings.
PRIVATE = [
    "127.0.0.1",  # loopback
    "::1",
    "10.1.2.3",  # private
    "172.16.0.1",
    "192.168.1.1",
    "fc00::1",
    "169.254.169.254",  # link-local: cloud metadata
    "fe80::1",
    "100.91.166.111",  # Tailscale: central
    "100.64.0.1",
    "0.0.0.0",
    "224.0.0.1",  # multicast
    "::ffff:127.0.0.1",  # loopback written as IPv6
    "fe80::1%eth0",
]


@pytest.fixture
def dns(monkeypatch):
    """Host → addresses, for the guard's lookups. Unknown hosts are public."""
    answers: dict[str, list[str]] = {}

    async def resolve(host, port):
        return answers.get(host, [PUBLIC])

    monkeypatch.setattr(guard, "_resolve", resolve)
    return answers


@pytest.fixture
def web(monkeypatch):
    """Serve requests from a handler instead of the network. Requests arrive
    at the pinned IP, so the handler reads the Host header for the site."""
    state = {"handler": None, "requests": []}
    real = httpx.AsyncClient

    def handler(request):
        state["requests"].append(request)
        return state["handler"](request)

    monkeypatch.setattr(fetch.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(fetch, "_cache", {})
    return state


def run(coro):
    return asyncio.run(coro)


HTML = (
    "<html><head><title>Release notes</title><meta name='date' content='2026-11-01'></head><body>"
    "<nav>Home | Docs | Blog</nav><article><h1>Release notes</h1>"
    + "<p>Version 18.1 fixes several bugs in the planner and the <a href='https://example.com/wal'>WAL writer</a>. "
    "Upgrading is recommended for everyone running 18.0.</p>" * 3
    + "</article><footer>© Example</footer></body></html>"
)


# ---- the guard ----


@pytest.mark.parametrize("address", PRIVATE)
def test_private_addresses_are_not_public(address):
    assert not guard.is_public(address)


@pytest.mark.parametrize("address", [PUBLIC, "8.8.8.8", "2606:4700:4700::1111"])
def test_public_addresses_are_public(address):
    assert guard.is_public(address)


@pytest.mark.parametrize(
    ("url", "match"),
    [
        ("file:///etc/passwd", "Only http and https"),
        ("ftp://example.com/x", "Only http and https"),
        ("http:///nohost", "no host"),
        ("http://user:pw@example.com/", "credentials"),
    ],
)
def test_bad_urls_are_refused(dns, url, match):
    with pytest.raises(guard.BlockedURL, match=match):
        run(guard.check(url))


@pytest.mark.parametrize("address", PRIVATE)
def test_hosts_resolving_to_private_addresses_are_refused(dns, address):
    dns["sneaky.example"] = [address.split("%")[0]]
    with pytest.raises(guard.BlockedURL, match="private or local"):
        run(guard.check("http://sneaky.example/"))


def test_one_private_address_among_public_ones_is_refused(dns):
    dns["mixed.example"] = [PUBLIC, "10.0.0.1"]
    with pytest.raises(guard.BlockedURL, match="private or local"):
        run(guard.check("https://mixed.example/"))


def test_ip_literals_are_checked_too(dns):
    dns["100.91.166.111"] = ["100.91.166.111"]
    with pytest.raises(guard.BlockedURL):
        run(guard.check("http://100.91.166.111:8081/v1/models"))


def test_pinned_url_connects_to_the_checked_address(dns):
    target = run(guard.check("https://docs.example:8443/a/b?q=1"))
    assert target.pinned_url() == f"https://{PUBLIC}:8443/a/b?q=1"
    assert (target.host, target.netloc) == ("docs.example", "docs.example:8443")
    dns["v6.example"] = ["2606:4700:4700::1111"]
    assert run(guard.check("http://v6.example/")).pinned_url() == "http://[2606:4700:4700::1111]/"


# ---- download ----


def test_redirect_into_the_homelab_is_refused(dns, web):
    dns["internal.example"] = ["100.91.166.111"]
    web["handler"] = lambda r: httpx.Response(302, headers={"location": "http://internal.example:5432/"})
    with pytest.raises(guard.BlockedURL):
        run(fetch.fetch_page("https://public.example/"))
    assert len(web["requests"]) == 1  # the private address was never contacted


def test_redirect_to_metadata_ip_is_refused(dns, web):
    dns["169.254.169.254"] = ["169.254.169.254"]
    web["handler"] = lambda r: httpx.Response(301, headers={"location": "http://169.254.169.254/latest/meta-data/"})
    with pytest.raises(guard.BlockedURL):
        run(fetch.fetch_page("https://public.example/"))


def test_redirects_are_followed_and_capped(dns, web):
    def handler(request):
        n = int(request.url.path.strip("/") or 0)
        return httpx.Response(302, headers={"location": f"/{n + 1}"})

    web["handler"] = handler
    with pytest.raises(WebError, match="More than 5 redirects"):
        run(fetch.fetch_page("https://loop.example/"))
    assert len(web["requests"]) == fetch.MAX_REDIRECTS + 1


def test_requests_carry_the_real_host_and_no_cookies(dns, web):
    def handler(request):
        if request.url.path == "/":
            return httpx.Response(302, headers={"location": "/page", "set-cookie": "session=abc; Path=/"})
        return httpx.Response(200, html=HTML)

    web["handler"] = handler
    out = run(fetch.fetch_page("https://docs.example/"))
    first, second = web["requests"]
    assert first.url.host == PUBLIC
    assert first.headers["host"] == "docs.example"
    assert first.extensions["sni_hostname"] == "docs.example"
    assert first.headers["user-agent"].startswith("Virgil/")
    assert "cookie" not in second.headers
    assert "authorization" not in second.headers
    assert out["url"] == "https://docs.example/page"


def test_pdfs_are_refused(dns, web):
    web["handler"] = lambda r: httpx.Response(200, headers={"content-type": "application/pdf"}, content=b"%PDF")
    with pytest.raises(WebError, match=r"Can't read this type \(application/pdf\)"):
        run(fetch.fetch_page("https://papers.example/x.pdf"))


def test_huge_pages_stop_at_the_cap(dns, web, monkeypatch):
    monkeypatch.setattr(fetch, "MAX_BYTES", 1000)
    web["handler"] = lambda r: httpx.Response(200, headers={"content-type": "text/plain"}, content=b"x" * 5000)
    with pytest.raises(WebError, match="over 5 MB"):
        run(fetch.fetch_page("https://big.example/"))


def test_error_status_is_reported(dns, web):
    web["handler"] = lambda r: httpx.Response(404)
    with pytest.raises(WebError, match="answered 404"):
        run(fetch.fetch_page("https://gone.example/"))


def test_pages_are_cached_for_reading_on(dns, web):
    web["handler"] = lambda r: httpx.Response(200, headers={"content-type": "text/plain"}, content=b"line\n" * 4000)
    run(fetch.fetch_page("https://long.example/"))
    out = run(fetch.fetch_page("https://long.example/", start=8000))
    assert len(web["requests"]) == 1
    assert out["start"] == 8000


# ---- extract and slice ----


def test_html_becomes_markdown_with_links():
    page = fetch.extract("https://docs.example/", "text/html", HTML.encode())
    assert "Version 18.1 fixes" in page["text"]
    assert "https://example.com/wal" in page["text"]
    assert "Home | Docs" not in page["text"]
    assert page["title"] == "Release notes"


def test_javascript_pages_say_so():
    shell = b"<html><body><div id='root'></div><script src='/app.js'></script></body></html>"
    with pytest.raises(WebError, match="JavaScript"):
        fetch.extract("https://app.example/", "text/html", shell)


def test_slice_ends_on_a_line_break_and_says_how_to_read_on():
    text = "".join(f"line {n:05d} " + "x" * 80 + "\n" for n in range(300))
    out = fetch.slice_page({"url": "u", "title": None, "date": None, "text": text}, 0)
    assert len(out["text"]) <= fetch.PAGE_MAX_CHARS
    assert out["text"].endswith("\n")
    assert out["total_chars"] == len(text)
    assert f"start={len(out['text'])}" in out["more"]


def test_last_slice_has_no_more():
    out = fetch.slice_page({"url": "u", "title": None, "date": None, "text": "short page"}, 0)
    assert out["text"] == "short page"
    assert "more" not in out


def test_start_past_the_end_is_refused():
    with pytest.raises(WebError, match="past the end"):
        fetch.slice_page({"url": "u", "title": None, "date": None, "text": "short"}, 100)
