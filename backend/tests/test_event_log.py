"""record_event puts a row on the writer's queue: no database. See docs/specs/"Event Log.md"."""

import asyncio
import uuid

from app import event_log


def test_record_event_queues_a_row(monkeypatch):
    queue = asyncio.Queue()
    monkeypatch.setattr(event_log, "_queue", queue)
    event_log.record_event("test.event", user_id=uuid.uuid4(), detail={"n": 1})
    row = queue.get_nowait()
    assert row.kind == "test.event"
    assert row.id.version == 7  # time-ordered, as the events API's paging needs
    assert row.data == {"detail": {"n": 1}}
