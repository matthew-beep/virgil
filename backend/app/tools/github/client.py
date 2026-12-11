"""Talking to GitHub: one shared client, the headers, repo names, and errors as
messages a model can act on. See docs/specs/agents/"GitHub Agent.md" §3-§4.

A failure raises GitHubError with a message written for the model ("virgil not
found, or the token can't see it"); run_tool turns it into a failed result. The
error map follows the agents repo's tools/api.py, plus rate limits.
"""

import re
from datetime import datetime
from typing import Any
from urllib.parse import quote

import httpx

from app.config import get_settings
from app.connectors import get_credential

API = "https://api.github.com"
# Pinned so a change of GitHub's default can't change responses under us.
API_VERSION = "2026-03-10"
TIMEOUT_S = 15

JSON = "application/vnd.github+json"
# A file's bytes as they are, which also works for files over 1 MB.
RAW = "application/vnd.github.raw+json"

_REPO = re.compile(r"^[\w.-]+(/[\w.-]+)?$")

_client: httpx.AsyncClient | None = None


class GitHubError(Exception):
    """A failure, worded for the model that called the tool."""


def get_client() -> httpx.AsyncClient:
    # One client for every tool call, so connections to GitHub are reused.
    global _client
    if _client is None:
        _client = httpx.AsyncClient(base_url=API, timeout=TIMEOUT_S, follow_redirects=True)
    return _client


async def close() -> None:
    """Close the shared GitHub HTTP client. Called from main.py's lifespan."""
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


def full_name(repo: str) -> str:
    """"owner/name" as given, or a bare "name" under the default owner."""
    repo = repo.strip().removeprefix("https://github.com/").strip("/")
    if not _REPO.match(repo) or any(part in (".", "..") for part in repo.split("/")):
        raise GitHubError(f"'{repo}' isn't a repo: use 'owner/name', or just 'name' for {get_settings().github_default_owner}'s")
    return repo if "/" in repo else f"{get_settings().github_default_owner}/{repo}"


def url_part(value: str, *, slashes: bool = False) -> str:
    """A model-chosen value made safe to put in a URL path. Each segment is
    percent-encoded, so a `?`, `#` or `%` can't change which endpoint is called,
    and `.`/`..` segments are refused (Bugs and Issues B3). With `slashes`, `/`
    is kept as a separator, for file paths and branch names like `feature/x`."""
    parts = value.split("/") if slashes else [value]
    if any(part in ("", ".", "..") for part in parts):
        raise GitHubError(f"'{value}' isn't a valid name or path")
    return "/".join(quote(part, safe="") for part in parts)


async def get(path: str, *, what: str, params: dict[str, Any] | None = None, accept: str = JSON) -> Any:
    """GET from the REST API: parsed JSON, or text with the RAW media type.
    `what` names the thing asked for, for the not-found message."""
    try:
        resp = await get_client().get(path, params=params, headers=await _headers(accept))
    except httpx.TimeoutException:
        raise GitHubError(f"GitHub didn't answer in {TIMEOUT_S} s") from None
    except httpx.HTTPError as exc:
        raise GitHubError(f"Couldn't reach GitHub: {type(exc).__name__}") from None
    if message := error_message(resp.status_code, resp.headers, _body_message(resp), what):
        raise GitHubError(message)
    return resp.text if accept == RAW else resp.json()


async def graphql(query: str, variables: dict[str, Any], *, what: str) -> dict[str, Any]:
    """POST a GraphQL query; its `data`. Used where REST would take a request
    per file (search_code)."""
    try:
        resp = await get_client().post(
            "/graphql", json={"query": query, "variables": variables}, headers=await _headers(JSON), timeout=30
        )
    except httpx.TimeoutException:
        raise GitHubError("GitHub didn't answer in 30 s") from None
    except httpx.HTTPError as exc:
        raise GitHubError(f"Couldn't reach GitHub: {type(exc).__name__}") from None
    if message := error_message(resp.status_code, resp.headers, _body_message(resp), what):
        raise GitHubError(message)
    body = resp.json()
    if body.get("errors") and not body.get("data"):
        raise GitHubError(f"GitHub rejected the query: {body['errors'][0].get('message')}")
    return body["data"]


def error_message(status: int, headers: httpx.Headers | dict[str, str], body_message: str, what: str) -> str | None:
    """The message for a failed response, or None if it succeeded. No retrying:
    a turn can't wait out a rate limit, so the model is told when instead."""
    if status < 400:
        return None
    if status == 404:
        return f"{what} not found, or the token can't see it"
    if status == 401:
        return "GitHub token missing or invalid"
    if status in (403, 429):
        if retry := headers.get("retry-after"):
            return f"GitHub rate limit: retry in {retry} s"
        if headers.get("x-ratelimit-remaining") == "0":
            reset = headers.get("x-ratelimit-reset")
            when = datetime.fromtimestamp(int(reset)).strftime("%H:%M") if reset and reset.isdigit() else "later"
            return f"GitHub rate limit reached until {when}"
        return f"GitHub refused: {body_message or status}"
    if status == 422:
        return f"GitHub rejected the request: {body_message}"
    return f"GitHub error {status}: {body_message}".rstrip(": ")


async def _headers(accept: str) -> dict[str, str]:
    headers = {"Accept": accept, "X-GitHub-Api-Version": API_VERSION}
    if token := await get_credential("github"):
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _body_message(resp: httpx.Response) -> str:
    # GitHub's errors are {"message": ...}; anything else isn't worth showing.
    if resp.status_code < 400:
        return ""
    try:
        return str(resp.json().get("message", ""))
    except ValueError:
        return ""
