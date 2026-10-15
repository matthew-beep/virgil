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

    # Stand-in for real auth until Phase 6: every request is treated as this
    # user. Must match a row created with `python -m app.scripts.create_user`.
    dev_username: str

    # A chat reply job is stopped with an error after this long. Long enough for a
    # thinking-mode reply at full max_tokens; revisit once those are measured.
    job_deadline_s: float = 600


@lru_cache
def get_settings() -> Settings:
    # Cached so .env.local is read once per process, not once per request.
    return Settings()
