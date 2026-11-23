"""Site icons for citations: fetched from an icon service, kept in site_icons.

The browser asks GET /api/icons/{host} for each site in a reply's Sources list
(app/api/icons.py). We only answer for hosts the asking user has cited, so the
endpoint can't be used to look up arbitrary sites. The icon comes from Google's
favicon service, then DuckDuckGo's, never from the site itself, so this makes
no requests to sites the agent didn't already read. Icons are kept 7 days; a
miss is kept 1 hour. See docs/specs/agents/"Web Search Agent.md" §6.1.
"""

import asyncio
import hashlib
import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import urljoin, urlsplit
from uuid import UUID

import httpx
from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert

from app.db import get_sessionmaker
from app.models import SiteIcon

logger = logging.getLogger("virgil.site_icons")

KEEP = timedelta(days=7)
KEEP_MISS = timedelta(hours=1)
TIMEOUT_S = 3
MAX_BYTES = 16_000
MAX_REDIRECTS = 2
# Raster images only: an SVG can carry script.
IMAGE_TYPES = {"image/png", "image/x-icon", "image/vnd.microsoft.icon", "image/gif", "image/jpeg", "image/webp"}
# Tried in order. 64px, shown at 16px, so it's sharp on a high-density screen.
SOURCES = [
    "https://www.google.com/s2/favicons?domain={host}&sz=64",
    "https://icons.duckduckgo.com/ip3/{host}.ico",
]
# Where those may redirect (Google sends you on to t0–t3.gstatic.com).
SERVICE_HOSTS = ("www.google.com", ".gstatic.com", "icons.duckduckgo.com")
# Google's grey globe, its "no icon" placeholder. It comes with a 404 today;
# this catches it if it ever comes with a 200.
PLACEHOLDERS = {"59bfe9bc385ad69f50793ce4a53397316d7a875a7148a63c16df9b674c6cda64"}
USER_AGENT = "Virgil/0.1 (personal homelab assistant; https://github.com/matthew-beep)"

# A DNS name: dot-separated labels of letters, digits and inner hyphens. No
# ports, no IP literals' colons, nothing that could add to the services' URLs.
HOST = re.compile(r"(?=.{1,253}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+")


@dataclass
class Icon:
    image: bytes
    content_type: str


def normalize(host: str) -> str | None:
    """`host` in the form icons are kept under, or None if it isn't a host name."""
    host = host.strip().lower().removeprefix("www.")
    return host if HOST.fullmatch(host) else None


# The host of each URL this user's agents cited, in the same form as normalize()
# (and the frontend's host()): lowercase, "www." dropped. A jsonpath that finds
# nothing (a step with no citations) gives no rows rather than an error.
# The pattern is a parameter: written into the SQL, ":www" reads as one.
URL_HOST = r"^[a-zA-Z][a-zA-Z0-9+.-]*://(?:[^/@]*@)?(?:www\.)?([^/:?#]+)"
_CITED = text(
    r"""
    SELECT EXISTS (
        SELECT 1
        FROM decision_log d, jsonb_path_query(d.decision, '$.citations[*].url') AS u(url)
        WHERE d.user_id = :user_id
          AND d.decision ? 'citations'
          AND lower(substring(u.url #>> '{}' from :url_host)) = :host
    )
    """
)


async def cited(user_id: UUID, host: str) -> bool:
    """Whether any of this user's turns cited a page on `host`."""
    async with get_sessionmaker()() as session:
        return bool(await session.scalar(_CITED, {"user_id": user_id, "host": host, "url_host": URL_HOST}))


async def icon_for(host: str) -> Icon | None:
    """The icon for `host`, from site_icons or fetched now. None: it has none."""
    async with get_sessionmaker()() as session:
        row = await session.get(SiteIcon, host)
    now = datetime.now(UTC)
    if row is not None and row.check_after > now:
        return _icon(row.image, row.content_type)

    # Outside any session: no connection is held while we wait on the network.
    got = await download(host)
    if got is not None:
        values = {"image": got.image, "content_type": got.content_type, "fetched_at": now, "check_after": now + KEEP}
    elif row is not None and row.image is not None:
        # The services failed this time: keep the icon we have, try again later.
        values = {"check_after": now + KEEP_MISS}
        got = _icon(row.image, row.content_type)
    else:
        values = {"image": None, "content_type": None, "fetched_at": None, "check_after": now + KEEP_MISS}
    async with get_sessionmaker()() as session:
        # Upsert: two tabs asking for a new host at once both land here.
        # (The keep-the-old-icon case only arises when the row exists, so its
        # insert never runs.)
        stmt = insert(SiteIcon).values(host=host, **values)
        await session.execute(stmt.on_conflict_do_update(index_elements=[SiteIcon.host], set_=values))
        await session.commit()
    return got


def _icon(image: bytes | None, content_type: str | None) -> Icon | None:
    return Icon(image, content_type) if image is not None and content_type else None


async def download(host: str) -> Icon | None:
    """The host's icon from the first service that has one."""
    async with httpx.AsyncClient(timeout=TIMEOUT_S, follow_redirects=False, trust_env=False) as client:
        for source in SOURCES:
            url = source.format(host=host)
            try:
                async with asyncio.timeout(TIMEOUT_S):
                    icon = await _get(client, url)
            except (httpx.HTTPError, TimeoutError) as exc:
                logger.info("icon for %s from %s failed: %s", host, urlsplit(url).hostname, exc)
                continue
            if icon is not None:
                return icon
    return None


async def _get(client: httpx.AsyncClient, url: str) -> Icon | None:
    for _ in range(MAX_REDIRECTS + 1):
        if not _is_service(url):
            return None
        async with client.stream("GET", url, headers={"User-Agent": USER_AGENT}) as resp:
            if resp.is_redirect:
                url = urljoin(url, resp.headers["location"])
                continue
            ctype = resp.headers.get("content-type", "").split(";")[0].strip().lower()
            # A 404 is how both services say "no icon" (with a placeholder image).
            if resp.status_code != 200 or ctype not in IMAGE_TYPES:
                return None
            body = b""
            async for chunk in resp.aiter_bytes():
                body += chunk
                if len(body) > MAX_BYTES:
                    return None
            if not body or hashlib.sha256(body).hexdigest() in PLACEHOLDERS:
                return None
            return Icon(body, ctype)
    return None


def _is_service(url: str) -> bool:
    parts = urlsplit(url)
    host = parts.hostname or ""
    return parts.scheme == "https" and any(
        host == h or (h.startswith(".") and host.endswith(h)) for h in SERVICE_HOSTS
    )
