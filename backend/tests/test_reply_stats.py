"""A finished reply is saved with its `done` stats, so its details survive a reload."""

import asyncio
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from app import turns
from app.models import Message
from app.schemas import MessageOut


class FakeSession:
    def __init__(self, added: list):
        self.added = added

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def add(self, row):
        self.added.append(row)

    async def execute(self, statement):
        return None

    async def commit(self):
        return None


@pytest.fixture
def saved(monkeypatch) -> list:
    added: list = []
    monkeypatch.setattr(turns, "get_sessionmaker", lambda: lambda: FakeSession(added))

    async def model_name():
        return "qwen"

    monkeypatch.setattr(turns.llm, "get_model_name", model_name)
    return added


def test_finished_reply_keeps_stats_without_type(saved):
    done = {"type": "done", "finish_reason": "stop", "ttft_ms": 210, "gen_tokens": 88, "gen_per_sec": 41.5}
    asyncio.run(turns._save_reply(uuid.uuid4(), "Hello", stats=done))
    [message] = saved
    assert isinstance(message, Message)
    assert message.stats == {"finish_reason": "stop", "ttft_ms": 210, "gen_tokens": 88, "gen_per_sec": 41.5}
    # The event itself is untouched: it's still sent to the client after saving.
    assert done["type"] == "done"


def test_cut_short_reply_has_no_stats(saved):
    asyncio.run(turns._save_reply(uuid.uuid4(), "Hel", stopped=True))
    assert saved[0].stats is None


def test_message_out_carries_stats():
    row = SimpleNamespace(
        id=1,
        role="assistant",
        content="Hello",
        model="qwen",
        stopped=False,
        truncated=False,
        stats={"ttft_ms": 210, "gen_per_sec": 41.5},
        created_at=datetime.now(UTC),
    )
    out = MessageOut.model_validate(row)
    assert out.stats == {"ttft_ms": 210, "gen_per_sec": 41.5}
    assert MessageOut.model_validate({**vars(row), "stats": None}).stats is None
