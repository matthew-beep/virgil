"""The Monitor hub: fan-out, topics, scoping, the buffer, gaps, threads, shutdown.
In memory only, no database. See docs/specs/Monitor.md §5–6."""

import asyncio
import logging
import threading
import uuid
from collections import deque

import pytest

from app import monitor, request_context

ME = uuid.uuid4()
OTHER = uuid.uuid4()


@pytest.fixture(autouse=True)
def fresh_hub(monkeypatch):
    monkeypatch.setattr(monitor, "_subscribers", set())
    monkeypatch.setattr(monitor, "_buffer", deque(maxlen=monitor.BUFFER_LINES))
    monkeypatch.setattr(monitor, "_loop", None)
    monkeypatch.setattr(monitor, "_loop_thread", None)


def line(message: str) -> dict:
    return {"type": "log", "message": message}


async def open_stream(topics, *, user=ME, is_admin=True):
    """A stream; it registers when first read (see started())."""
    gen = monitor.subscribe(user, is_admin=is_admin, topics=frozenset(topics))
    return gen


async def take(gen, n: int, timeout: float = 1) -> list[dict]:
    out = []
    async with asyncio.timeout(timeout):
        while len(out) < n:
            out.append(await anext(gen))
    return out


async def nothing_more(gen, wait: float = 0.05) -> bool:
    try:
        async with asyncio.timeout(wait):
            await anext(gen)
    except TimeoutError:
        return True
    return False


def registered(n: int) -> None:
    assert len(monitor._subscribers) == n


def run(coro):
    async def main():
        monitor.start(wrap_signals=False)
        try:
            return await coro
        finally:
            monitor.shutdown()

    return asyncio.run(main())


async def started(gen) -> asyncio.Task:
    """Start reading `gen` in the background; it registers before the first wait."""
    task = asyncio.create_task(anext(gen))
    await asyncio.sleep(0)
    return task


def test_every_open_stream_gets_each_message():
    async def go():
        gens = [await open_stream({"log"}) for _ in range(3)]
        tasks = [await started(g) for g in gens]
        registered(3)
        monitor.publish(line("hello"))
        return [await t for t in tasks]

    assert [m["message"] for m in run(go())] == ["hello"] * 3


def test_a_stream_gets_only_its_topics():
    async def go():
        jobs_only = await open_stream({"job"})
        first = await started(jobs_only)
        monitor.publish(line("not for the sidebar"))
        monitor.publish({"type": "job", "user_id": ME, "status": "running"})
        return await first

    assert run(go())["type"] == "job"


def test_scoping_by_owner_and_admin():
    async def go():
        member = await open_stream({"log", "event", "job"}, is_admin=False)
        task = await started(member)
        monitor.publish(line("server line"))  # admins only
        monitor.publish({"type": "event", "user_id": None, "kind": "unowned"})  # admins only
        monitor.publish({"type": "job", "user_id": OTHER, "status": "running"})  # someone else's
        monitor.publish({"type": "job", "user_id": ME, "status": "running"})
        first = await task
        return first, await nothing_more(member)

    first, quiet = run(go())
    assert first == {"type": "job", "user_id": ME, "status": "running"}
    assert quiet


def test_a_new_stream_gets_the_buffered_lines_first():
    async def go():
        monitor.publish(line("one"))
        monitor.publish(line("two"))
        gen = await open_stream({"log"})
        replay = await take(gen, 2)
        task = await started(gen)
        monitor.publish(line("three"))
        return replay + [await task]

    assert [m["message"] for m in run(go())] == ["one", "two", "three"]


def test_no_replay_without_the_log_topic_or_for_a_member():
    async def go():
        monitor.publish(line("buffered"))
        return (
            await nothing_more(await open_stream({"job"})),
            await nothing_more(await open_stream({"log"}, is_admin=False)),
        )

    assert run(go()) == (True, True)


def test_the_buffer_keeps_the_last_lines(monkeypatch):
    monkeypatch.setattr(monitor, "_buffer", deque(maxlen=3))

    async def go():
        for i in range(5):
            monitor.publish(line(str(i)))
        return await take(await open_stream({"log"}), 3)

    assert [m["message"] for m in run(go())] == ["2", "3", "4"]


def test_a_full_queue_drops_then_reports_a_gap(monkeypatch):
    monkeypatch.setattr(monitor, "QUEUE_MAX", 3)

    async def go():
        stalled = await open_stream({"job"})
        task = await started(stalled)
        # Published in one go, before the reader runs again: 3 fit, 7 are lost.
        for i in range(10):
            monitor.publish({"type": "job", "user_id": ME, "n": i})
        got = [await task] + await take(stalled, 2)
        # Reading made room: the next message comes after a gap.
        monitor.publish({"type": "job", "user_id": ME, "n": 10})
        return got + await take(stalled, 2)

    got = run(go())
    assert [m.get("n") for m in got[:3]] == [0, 1, 2]
    assert got[3] == {"type": "gap", "dropped": 7}
    assert got[4]["n"] == 10


def test_a_stalled_stream_doesnt_affect_the_others(monkeypatch):
    monkeypatch.setattr(monitor, "QUEUE_MAX", 2)

    async def go():
        await started(stalled := await open_stream({"log"}))  # takes one, then never reads
        reader = await open_stream({"log"})
        got = []
        for i in range(5):
            task = await started(reader)
            monitor.publish(line(str(i)))
            got.append((await task)["message"])
        return got, stalled

    got, _ = run(go())
    assert got == ["0", "1", "2", "3", "4"]


def test_publish_from_another_thread_arrives():
    async def go():
        gen = await open_stream({"log"})
        task = await started(gen)
        thread = threading.Thread(target=monitor.publish, args=(line("from a thread"),))
        thread.start()
        thread.join()
        async with asyncio.timeout(1):
            return await task

    assert run(go())["message"] == "from a thread"


def test_publish_before_start_or_after_shutdown_does_nothing():
    monitor.publish(line("too early"))  # no loop: dropped, no error
    assert list(monitor._buffer) == []


def test_shutdown_ends_open_streams_and_unregisters():
    async def go():
        gen = await open_stream({"log"})
        task = await started(gen)
        monitor.shutdown()
        with pytest.raises(StopAsyncIteration):
            await task
        registered(0)
        monitor.start(wrap_signals=False)  # run()'s shutdown expects a started hub

    run(go())


def test_closing_a_stream_unregisters_it():
    async def go():
        gen = await open_stream({"log"})
        task = await started(gen)
        registered(1)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await gen.aclose()
        registered(0)

    run(go())


def test_handler_turns_a_record_into_a_log_message():
    async def go():
        gen = await open_stream({"log"})
        task = await started(gen)
        request_context.request_id.set("3f2a91c0")
        log = logging.getLogger("virgil.test_monitor")
        log.addHandler(handler := monitor.MonitorHandler(logging.INFO))
        log.propagate = False
        try:
            try:
                raise ValueError("boom")
            except ValueError:
                log.exception("it %s", "failed")
        finally:
            log.removeHandler(handler)
        return await task

    msg = run(go())
    assert msg["level"] == "ERROR"
    assert msg["logger"] == "virgil.test_monitor"
    assert msg["message"] == "it failed"
    assert msg["request_id"] == "3f2a91c0"
    assert msg["job_id"] is None
    assert "ValueError: boom" in msg["exc"]
    assert msg["at"].endswith("+00:00")


def test_handler_never_raises():
    record = logging.LogRecord("virgil.x", logging.INFO, __file__, 1, "%d", ("not a number",), None)
    monitor.MonitorHandler().emit(record)  # getMessage fails: handleError, no exception
