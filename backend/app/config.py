"""App settings, loaded from the repo-root .env.local.

On a dev machine .env.local points at central's Tailscale IP. When the backend
eventually runs on central itself, it'll use .env instead (Docker service names).
"""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/app/config.py -> parents[2] is the repo root. Resolving it this way means
# `fastapi dev` finds the file no matter which directory it's launched from.
REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env.local",
        # .env.local also holds DATABASE_URL, QDRANT_URL, etc. for later phases —
        # ignore anything this pass doesn't declare instead of erroring on it.
        extra="ignore",
    )

    # llama-server base URL, without the /v1 suffix (e.g. http://100.91.166.111:8081).
    llm_url: str
    # Sent as a Bearer token. llama-server ignores it until it's started with --api-key.
    llm_api_key: str = ""

    # postgresql://user:password@host:5432/virgil
    database_url: str
    # Qdrant base URL (e.g. http://100.91.166.111:6333) and the key set on central
    # via QDRANT__SERVICE__API_KEY.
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

    # Stand-in for real auth until Phase 6: every request is treated as this
    # user. Must match a row created with `python -m app.scripts.create_user`.
    dev_username: str

    # The server's log lines as JSON, one file a day, kept 7 days
    # (docs/specs/Monitor.md §6). Relative paths are from the repo root. Blank:
    # no file, and only the last 1,000 lines (in memory) can be looked back on.
    log_dir: str = "backend/logs"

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


@lru_cache
def get_settings() -> Settings:
    # Cached so .env.local is read once per process, not once per request.
    return Settings()
