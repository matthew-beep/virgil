"""App settings, loaded from the repo-root .env.local.

On a dev machine .env.local points at central's Tailscale IP. When the backend
eventually runs on central itself, it'll use .env instead (Docker service names).
"""

from datetime import datetime, tzinfo
from functools import lru_cache
from pathlib import Path
from typing import Self
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/app/config.py -> parents[2] is the repo root. Resolving it this way means
# `fastapi dev` finds the file no matter which directory it's launched from.
REPO_ROOT = Path(__file__).resolve().parents[2]

# The old template placeholder (docs/ops/"Security Cleanup.md" #11). Refused anywhere
# in the settings so a half-filled .env.local can't run with a guessable secret.
PLACEHOLDER = "changeme"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env.local",
        # .env.local also holds DATABASE_URL, QDRANT_URL, etc. for later phases —
        # ignore anything this pass doesn't declare instead of erroring on it.
        extra="ignore",
        # A config error must never print the values it was given: they include secrets.
        hide_input_in_errors=True,
    )

    # llama-server base URL, without the /v1 suffix (e.g. http://100.91.166.111:8081).
    llm_url: str
    # Sent as a Bearer token; must match LLAMA_API_KEY on central. Required.
    llm_api_key: str = ""

    # postgresql://user:password@host:5432/virgil
    database_url: str
    # Qdrant base URL (e.g. http://100.91.166.111:6333) and the key set on central
    # via QDRANT__SERVICE__API_KEY. Required.
    qdrant_url: str
    qdrant_api_key: str = ""

    # Read-only fine-grained token for the GitHub agent's tools (Contents: read).
    # Read through app/connectors.py, which moves to per-user storage later
    # (docs/specs/Connectors.md). Blank: public repos only, at 60 requests an hour.
    github_token: str = ""
    # Whose repos a bare name like "virgil" means.
    github_default_owner: str = "matthew-beep"

    # SearXNG on central, for web_search (docs/specs/agents/"Web Search Agent.md" §3).
    # Blank: web_search says it isn't set up.
    searxng_url: str = ""

    # Monid workspace key for the Reddit, TikTok and YouTube sources
    # (docs/specs/research-sources.md). Blank: those tools say they aren't set up.
    monid_api_key: str = ""
    # The budget gate (app/budget.py). Monid's free social tier allows 50 calls
    # an hour and 200 a day, shared with its other free tools and manual use;
    # these leave headroom.
    monid_free_per_hour: int = 45
    monid_free_per_day: int = 190
    # YouTube through yt-dlp, run here, before Monid. Off: straight to Monid
    # (for when YouTube is blocking this address).
    ytdlp_enabled: bool = True

    # Stand-in for real auth until Phase 6: every request is treated as this
    # user. Must match a row created with `python -m app.scripts.create_user`.
    dev_username: str

    # The server's log lines as JSON, one file a day, kept 7 days
    # (docs/specs/Monitor.md §6). Relative paths are from the repo root. Blank:
    # no file, and only the last 1,000 lines (in memory) can be looked back on.
    log_dir: str = "backend/logs"

    # The user's time zone, an IANA name such as America/Los_Angeles. The log
    # tools show times in it and read a time without an offset as in it, so
    # "yesterday at 2pm" means yours. Blank: this machine's own zone.
    timezone: str = ""

    # A chat reply job is stopped with an error after this long. Long enough for a
    # thinking-mode reply at full max_tokens; revisit once those are measured.
    job_deadline_s: float = 600

    # Context budget, as in docs/specs/"Conversations and Chat.md" §4.7. The prompt
    # is kept at or under this fraction of n_ctx; the reply uses the rest. Lower it
    # (e.g. 0.1) to test the size check without a huge paste.
    summary_trigger: float = 0.75
    # Summarizing folds the oldest messages until the prompt is at or under this
    # fraction of n_ctx. Well below the trigger, so summaries are rare and the
    # prompt's cached prefix survives for long stretches.
    summary_target: float = 0.45
    # Exchanges always kept word for word, unless the prompt can't fit under the
    # cap without folding them.
    summary_keep_turns: int = 2
    # Cap on a conversation summary, and the room the size check keeps for one.
    summary_max_tokens: int = 1024
    # On thinking turns, the room the thinking budget leaves for the answer (§4.3).
    thinking_answer_allowance: int = 2048

    @model_validator(mode="after")
    def _check_secrets(self) -> Self:
        """Refuse to start with a missing or placeholder secret.

        Without this, a blank or `changeme` LLM key passes /api/health and only
        fails later, as a 401 on the first chat.
        """
        required = {
            "LLM_API_KEY": self.llm_api_key,
            "QDRANT_API_KEY": self.qdrant_api_key,
            "the password in DATABASE_URL": urlsplit(self.database_url).password or "",
        }
        problems = [f"{name} is empty" for name, value in required.items() if not value.strip()]
        problems += [
            f"{name} is the placeholder '{PLACEHOLDER}'"
            for name, value in required.items()
            if value.strip().lower() == PLACEHOLDER
        ]
        # Anything else (GITHUB_TOKEN, ...) may be blank, but never the placeholder.
        problems += [
            f"{name.upper()} is the placeholder '{PLACEHOLDER}'"
            for name, value in self.model_dump().items()
            if name not in {"llm_api_key", "qdrant_api_key", "database_url"}
            and isinstance(value, str)
            and value.strip().lower() == PLACEHOLDER
        ]
        if self.timezone:
            try:
                ZoneInfo(self.timezone)
            except (ZoneInfoNotFoundError, ValueError):
                problems.append(f"TIMEZONE {self.timezone!r} isn't a time zone name (like America/Los_Angeles)")
        if problems:
            raise ValueError(
                "Fix .env.local before starting: "
                + "; ".join(problems)
                + ". Real values live on central (docs/ops/\"Dev Machine Setup.md\", "
                "\"Where secrets live\")."
            )
        return self


@lru_cache
def get_settings() -> Settings:
    # Cached so .env.local is read once per process, not once per request.
    return Settings()


def local_zone() -> tzinfo:
    """TIMEZONE, or this machine's zone when it's blank."""
    if name := get_settings().timezone:
        return ZoneInfo(name)
    return datetime.now().astimezone().tzinfo
