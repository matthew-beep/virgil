"""fetch_page: a web page as markdown, in parts. See
docs/specs/agents/"Web Search Agent.md" §4 and §5.2.

download() gets the bytes through the guard; extract() turns them into text;
slice_page() hands back one part. The tests cover all three without the
network (tests/test_web_fetch.py).
"""

import asyncio
import time
from http.cookiejar import CookieJar, DefaultCookiePolicy
from typing import Any
from urllib.parse import urljoin

import httpx
import trafilatura

from app.tools.base import Tool
from app.tools.web import guard
from app.tools.web.search import WebError

PAGE_MAX_CHARS = 8000
MAX_BYTES = 5_000_000
MAX_REDIRECTS = 5
TIMEOUT_S = 10
CACHE_S = 600
CACHE_MAX_PAGES = 50
READABLE = {"text/html", "application/xhtml+xml", "text/plain"}
# Honest, so sites know what's reading them; Wikipedia refuses fake browser strings.
USER_AGENT = "Virgil/0.1 (personal homelab assistant; https://github.com/matthew-beep)"
JS_PAGE = "This page builds its content with JavaScript and can't be read; try another result"

# url → (when read, page), so reading on with start doesn't fetch again.
_cache: dict[str, tuple[float, dict[str, Any]]] = {}


async def fetch_page(url: str, start: int = 0) -> dict[str, Any]:
    hit = _cache.get(url)
    if hit and time.monotonic() - hit[0] < CACHE_S:
        page = hit[1]
    else:
        final_url, ctype, body = await download(url)
        # trafilatura is CPU work (~0.1 s on a big page): off the event loop.
        page = await asyncio.to_thread(extract, final_url, ctype, body)
        _remember(url, page)
    return slice_page(page, max(0, int(start)))


def _new_client() -> httpx.AsyncClient:
    # New per call, with a cookie policy that accepts none, so nothing is ever
    # sent back. trust_env=False: no proxy or .netrc credentials from the env.
    return httpx.AsyncClient(
        timeout=TIMEOUT_S,
        follow_redirects=False,
        trust_env=False,
        cookies=CookieJar(policy=DefaultCookiePolicy(allowed_domains=[])),
    )


async def download(url: str) -> tuple[str, str, bytes]:
    """The page's final URL, content type and bytes. Redirects are followed by
    hand, so each one goes through the guard."""
    try:
        async with asyncio.timeout(TIMEOUT_S), _new_client() as client:
            for _ in range(MAX_REDIRECTS + 1):
                target = await guard.check(url)
                async with client.stream(
                    "GET",
                    target.pinned_url(),
                    headers={"Host": target.netloc, "User-Agent": USER_AGENT, "Accept": "text/html,text/plain;q=0.9"},
                    extensions={"sni_hostname": target.host},
                ) as resp:
                    if resp.is_redirect:
                        url = urljoin(url, resp.headers["location"])
                        continue
                    if resp.status_code >= 400:
                        raise WebError(f"The page answered {resp.status_code}")
                    ctype = resp.headers.get("content-type", "").split(";")[0].strip().lower()
                    if ctype not in READABLE:
                        raise WebError(f"Can't read this type ({ctype or 'unknown'})")
                    body = bytearray()
                    async for chunk in resp.aiter_bytes():
                        body += chunk
                        if len(body) > MAX_BYTES:
                            raise WebError("The page is over 5 MB")
                    return url, ctype, bytes(body)
    except TimeoutError:
        raise WebError(f"The page didn't load in {TIMEOUT_S} s") from None
    except httpx.HTTPError as exc:
        raise WebError(f"Couldn't load the page: {type(exc).__name__}") from None
    raise WebError(f"More than {MAX_REDIRECTS} redirects")


def extract(url: str, ctype: str, body: bytes) -> dict[str, Any]:
    if ctype == "text/plain":
        text, title, date = body.decode(errors="replace"), None, None
    else:
        text = trafilatura.extract(body, url=url, output_format="markdown", include_links=True) or ""
        meta = trafilatura.extract_metadata(body, default_url=url)
        title, date = (meta.title, meta.date) if meta else (None, None)
    if not text.strip():
        raise WebError(JS_PAGE)
    return {"url": url, "title": title, "date": date, "text": text}


def slice_page(page: dict[str, Any], start: int) -> dict[str, Any]:
    text, total = page["text"], len(page["text"])
    if start >= total:
        raise WebError(f"start={start} is past the end ({total} characters)")
    end = min(start + PAGE_MAX_CHARS, total)
    if end < total and (cut := text.rfind("\n", start + PAGE_MAX_CHARS // 2, end)) != -1:
        end = cut + 1  # end on a line break, not mid-sentence
    out = {**page, "text": text[start:end], "start": start, "total_chars": total}
    if end < total:
        out["more"] = f"{total - end} more characters: ask again with start={end}"
    return out


def _remember(url: str, page: dict[str, Any]) -> None:
    now = time.monotonic()
    for key in [k for k, (at, _) in _cache.items() if now - at >= CACHE_S]:
        del _cache[key]
    if len(_cache) >= CACHE_MAX_PAGES:
        del _cache[min(_cache, key=lambda k: _cache[k][0])]
    _cache[url] = (now, page)


TOOLS = [
    Tool(
        name="fetch_page",
        description=(
            "Read a web page as text, links kept. Long pages come in parts: ask again with start= as the "
            "result says. Pages built by JavaScript can't be read; try another result."
        ),
        args_schema={
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "The page's full URL, from a search result or the user"},
                "start": {"type": "integer", "minimum": 0, "description": "Character to start from, for the next part"},
            },
            "required": ["url"],
            "additionalProperties": False,
        },
        run=fetch_page,
        mutating=False,
        provenance="web",
        citation=lambda page: {"url": page["url"], "title": page.get("title"), "date": page.get("date")},
    ),
]
