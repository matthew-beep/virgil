"""Site icons: which hosts we accept, what counts as an icon, and when we ask the
services again. HTTP is answered by the tests and the table is a dict: no
network, no database. See app/site_icons.py."""

import asyncio
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app import site_icons
from app.models import SiteIcon

PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 100


def run(coro):
    return asyncio.run(coro)


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("github.com", "github.com"),
        ("WWW.Postgresql.org", "postgresql.org"),
        ("docs.python.org", "docs.python.org"),
        ("localhost", None),  # one label: not a site name
        ("github.com:443", None),
        ("100.91.166.111", "100.91.166.111"),  # looks like a name; never cited, so 404
        ("::1", None),
        ("a b.com", None),
        ("github.com/../x", None),
        ("-bad.com", None),
        ("", None),
    ],
)
def test_normalize(given, expected):
    assert site_icons.normalize(given) == expected


@pytest.fixture
def web(monkeypatch):
    """URL → response, for the icon services. Unlisted URLs are a 404."""
    routes: dict[str, httpx.Response] = {}
    requests: list[str] = []
    real = httpx.AsyncClient

    def handler(request):
        requests.append(str(request.url))
        return routes.get(str(request.url), httpx.Response(404))

    monkeypatch.setattr(
        site_icons.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw)
    )
    return routes, requests


GOOGLE = "https://www.google.com/s2/favicons?domain=github.com&sz=64"
GSTATIC = "https://t0.gstatic.com/faviconV2?url=http://github.com&size=64"
DDG = "https://icons.duckduckgo.com/ip3/github.com.ico"


def test_google_via_its_redirect(web):
    routes, _ = web
    routes[GOOGLE] = httpx.Response(302, headers={"location": GSTATIC})
    routes[GSTATIC] = httpx.Response(200, content=PNG, headers={"content-type": "image/png"})
    icon = run(site_icons.download("github.com"))
    assert icon is not None and icon.image == PNG and icon.content_type == "image/png"


def test_duckduckgo_when_google_has_none(web):
    routes, requests = web
    routes[DDG] = httpx.Response(200, content=PNG, headers={"content-type": "image/x-icon"})
    icon = run(site_icons.download("github.com"))
    assert icon is not None and icon.content_type == "image/x-icon"
    assert requests == [GOOGLE, DDG]


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(404, content=PNG, headers={"content-type": "image/png"}),  # the services' "no icon"
        httpx.Response(200, content=b"<svg/>", headers={"content-type": "image/svg+xml"}),  # can carry script
        httpx.Response(200, content=b"<html>", headers={"content-type": "text/html"}),
        httpx.Response(200, content=b"x" * 20_000, headers={"content-type": "image/png"}),  # too big
        httpx.Response(200, content=b"", headers={"content-type": "image/png"}),
    ],
)
def test_not_an_icon(web, response):
    routes, _ = web
    routes[GOOGLE] = routes[DDG] = response
    assert run(site_icons.download("github.com")) is None


def test_googles_globe_is_no_icon(web, monkeypatch):
    routes, _ = web
    monkeypatch.setattr(site_icons, "PLACEHOLDERS", {site_icons.hashlib.sha256(PNG).hexdigest()})
    routes[GOOGLE] = httpx.Response(200, content=PNG, headers={"content-type": "image/png"})
    assert run(site_icons.download("github.com")) is None


def test_redirect_away_from_the_services_is_refused(web):
    routes, requests = web
    routes[GOOGLE] = httpx.Response(302, headers={"location": "https://github.com/favicon.ico"})
    assert run(site_icons.download("github.com")) is None
    assert "https://github.com/favicon.ico" not in requests


# The cache: icon_for against a dict standing in for site_icons.


class FakeSession:
    def __init__(self, table):
        self.table = table

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, model, host):
        return self.table.get(host)

    async def execute(self, stmt):
        values = {c.key: v.value for c, v in stmt._values.items()}
        host = values.pop("host")
        row = self.table.get(host)
        if row is None:
            self.table[host] = SiteIcon(host=host, **values)
        else:
            for key, value in values.items():
                setattr(row, key, value)

    async def commit(self):
        pass


@pytest.fixture
def table(monkeypatch):
    rows: dict[str, SiteIcon] = {}
    monkeypatch.setattr(site_icons, "get_sessionmaker", lambda: lambda: FakeSession(rows))
    return rows


@pytest.fixture
def services(monkeypatch):
    """What download() returns, and how many times it was called."""
    state = {"icon": site_icons.Icon(PNG, "image/png"), "calls": 0}

    async def download(host):
        state["calls"] += 1
        return state["icon"]

    monkeypatch.setattr(site_icons, "download", download)
    return state


def test_first_time_fetches_and_keeps_it(table, services):
    icon = run(site_icons.icon_for("github.com"))
    assert icon.image == PNG and services["calls"] == 1
    row = table["github.com"]
    assert row.image == PNG and row.check_after > datetime.now(UTC) + timedelta(days=6)
    # Asked again: from the table.
    assert run(site_icons.icon_for("github.com")).image == PNG
    assert services["calls"] == 1


def test_a_miss_is_kept_an_hour(table, services):
    services["icon"] = None
    assert run(site_icons.icon_for("github.com")) is None
    row = table["github.com"]
    assert row.image is None and row.check_after < datetime.now(UTC) + timedelta(hours=2)
    assert run(site_icons.icon_for("github.com")) is None
    assert services["calls"] == 1


def test_old_icon_is_refreshed(table, services):
    past = datetime.now(UTC) - timedelta(days=1)
    table["github.com"] = SiteIcon(
        host="github.com", image=b"old", content_type="image/png", fetched_at=past, check_after=past
    )
    assert run(site_icons.icon_for("github.com")).image == PNG
    assert table["github.com"].image == PNG


def test_old_icon_kept_when_the_services_fail(table, services):
    past = datetime.now(UTC) - timedelta(days=1)
    table["github.com"] = SiteIcon(
        host="github.com", image=b"old", content_type="image/png", fetched_at=past, check_after=past
    )
    services["icon"] = None
    assert run(site_icons.icon_for("github.com")).image == b"old"
    row = table["github.com"]
    assert row.image == b"old" and datetime.now(UTC) < row.check_after < datetime.now(UTC) + timedelta(hours=2)
