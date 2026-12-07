"""Settings refuses missing or placeholder secrets (docs/ops/"Security Cleanup.md" #11)."""

import pytest
from pydantic import ValidationError

from app.config import Settings

GOOD = {
    "llm_url": "http://llm:8081",
    "llm_api_key": "real-llm-key",
    "database_url": "postgresql://postgres:real-pw@postgres:5432/virgil",
    "qdrant_url": "http://qdrant:6333",
    "qdrant_api_key": "real-qdrant-key",
    "dev_username": "matthew",
}


def make(**overrides: str) -> Settings:
    # _env_file=None: only what the test passes, never the real .env.local.
    return Settings(_env_file=None, **{**GOOD, **overrides})


@pytest.fixture(autouse=True)
def _no_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in [*GOOD, "github_token", "searxng_url"]:
        monkeypatch.delenv(name.upper(), raising=False)


def test_real_values_pass() -> None:
    assert make().llm_api_key == "real-llm-key"


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({"llm_api_key": "changeme"}, "LLM_API_KEY is the placeholder"),
        ({"llm_api_key": ""}, "LLM_API_KEY is empty"),
        ({"qdrant_api_key": "CHANGEME"}, "QDRANT_API_KEY is the placeholder"),
        ({"qdrant_api_key": "  "}, "QDRANT_API_KEY is empty"),
        (
            {"database_url": "postgresql://postgres:changeme@postgres:5432/virgil"},
            "the password in DATABASE_URL is the placeholder",
        ),
        (
            {"database_url": "postgresql://postgres:@postgres:5432/virgil"},
            "the password in DATABASE_URL is empty",
        ),
        ({"github_token": "changeme"}, "GITHUB_TOKEN is the placeholder"),
    ],
)
def test_bad_secret_refused(overrides: dict[str, str], expected: str) -> None:
    with pytest.raises(ValidationError, match=expected):
        make(**overrides)


def test_every_problem_listed_at_once() -> None:
    with pytest.raises(ValidationError) as exc:
        make(llm_api_key="changeme", qdrant_api_key="")
    assert "LLM_API_KEY" in str(exc.value) and "QDRANT_API_KEY" in str(exc.value)


def test_optional_secrets_may_be_blank() -> None:
    assert make(github_token="").github_token == ""
