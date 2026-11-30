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


@pytest.fixture
def handled_log(monkeypatch):
    """A logger with a MonitorHandler, and the lines it wrote to the file."""
    written = []
    monkeypatch.setattr(monitor, "_write_line", written.append)
    log = logging.getLogger("virgil.test_monitor.sending")
    log.setLevel(logging.INFO)
    log.propagate = False
    log.addHandler(handler := monitor.MonitorHandler(logging.INFO))
    yield log, written
    log.removeHandler(handler)


def test_a_line_logged_while_sending_a_stream_goes_to_the_file_only(handled_log):
    log, written = handled_log

    async def go():
        gen = await open_stream({"log"})
        task = await started(gen)

        async def sending():
            request_context.monitor_stream.set(True)
            log.warning("socket.send() raised exception.")

        await asyncio.create_task(sending())
        log.info("an ordinary line")
        return await task

    assert run(go())["message"] == "an ordinary line"
    assert [w["message"] for w in written] == ["socket.send() raised exception.", "an ordinary line"]


def test_a_stream_whose_sends_fail_doesnt_feed_itself_or_hold_the_loop(handled_log):
    """The lockup in Bugs and Fixes: the client is gone, a few lines are
    queued, and each send logs a warning, as asyncio does for a closed socket."""
    log, _ = handled_log

    async def go():
        sends = 0
        seen_by_other = None

        async def stream():
            nonlocal sends
            async for _ in monitor.subscribe(ME, is_admin=True, topics=frozenset({"log"})):
                sends += 1
                log.warning("socket.send() raised exception.")
                if sends > 100:
                    return

        async def other_request():
            nonlocal seen_by_other
            seen_by_other = sends

        task = asyncio.create_task(stream())
        await asyncio.sleep(0)  # registered and waiting
        for i in range(5):
            log.info("line %d", i)
        asyncio.create_task(other_request())
        await asyncio.sleep(0.05)
        queued = monitor._subscribers.copy().pop().queue.qsize()
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        return sends, seen_by_other, queued

    sends, seen_by_other, queued = run(go())
    assert sends == 5  # the five lines, none of its own warnings
    assert queued == 0
    assert seen_by_other is not None and seen_by_other < 5  # got a turn mid-backlog


# ---- Step 2: events, steps and jobs (spec §7–8) ----

from app import event_log, jobs  # noqa: E402

CONV = uuid.uuid4()


def a_job(user=ME) -> jobs.Job:
    return jobs.Job(uuid.uuid4(), user, CONV, "chat_reply")


async def collect(topics, action, *, user=ME, is_admin=True, replay=None) -> list[dict]:
    """Open a stream, run `action`, return everything it received."""
    gen = monitor.subscribe(user, is_admin=is_admin, topics=frozenset(topics), replay=replay)
    got = []
    task = await started(gen)
    action()
    try:
        async with asyncio.timeout(0.05):
            got.append(await task)
            while True:
                got.append(await anext(gen))
    except TimeoutError:
        pass
    return got


TOOL_CALL = {
    "type": "tool_call", "agent": "github_agent", "name": "get_file", "args": {"path": "x"},
    "ok": True, "result": {"text": "a whole file"}, "error": None, "latency_ms": 812,
}
AGENT_DECISION = {
    "type": "agent_decision", "latency_ms": 300,
    "decision": {"findings": "it's fine", "outcome": "ok", "excerpts": [{"text": "long"}], "citations": []},
}


def test_a_jobs_steps_reach_the_hub_but_never_its_tokens():
    job = a_job()

    def action():
        job.publish({"type": "status", "message": "Thinking…"})
        job.publish({"type": "thinking", "content": "hmm"})
        job.publish({"type": "token", "content": "Hel"})
        job.publish(TOOL_CALL)
        job.publish({"type": "token", "content": "lo"})

    got = run(collect({"step"}, action))
    assert [m["event"]["type"] for m in got] == ["status", "tool_call"]
    assert got[0]["job_id"] == str(job.id)
    assert got[0]["user_id"] == str(ME)
    assert got[0]["conversation_id"] == str(CONV)
    assert got[0]["at"] is not None


def test_results_and_excerpts_are_trimmed_but_the_job_keeps_them():
    job = a_job()
    got = run(collect({"step"}, lambda: (job.publish(TOOL_CALL), job.publish(AGENT_DECISION))))
    assert got[0]["event"]["result"] is None
    assert got[0]["event"]["latency_ms"] == 812
    assert "excerpts" not in got[1]["event"]["decision"]
    assert got[1]["event"]["decision"]["findings"] == "it's fine"
    # The job's own stream and the trace still have everything.
    assert job.log[0]["result"] == {"text": "a whole file"}
    assert job.log[1]["decision"]["excerpts"] == [{"text": "long"}]


def test_finishing_publishes_the_last_step_and_the_jobs_end():
    job = a_job()
    got = run(collect({"step", "job"}, lambda: job.finish({"type": "done", "total_ms": 900})))
    assert got[0]["type"] == "step" and got[0]["event"]["type"] == "done"
    assert got[1]["type"] == "job" and got[1]["status"] == "done"
    assert got[1]["job_type"] == "chat_reply"


def test_starting_a_job_publishes_running(monkeypatch):
    async def no_run(job, body, deadline_s):
        pass

    monkeypatch.setattr(jobs, "_registry", {})
    monkeypatch.setattr(jobs, "_run", no_run)

    def action():
        jobs.start_job(uuid.uuid4(), type="chat_reply", user_id=ME, conversation_id=CONV, body=None, deadline_s=60)

    got = run(collect({"job"}, action))
    assert [(m["type"], m["status"], m["conversation_id"]) for m in got] == [("job", "running", str(CONV))]


def test_the_sidebar_topic_gets_jobs_not_steps_or_lines():
    job = a_job()

    def action():
        monitor.publish(line("a server line"))
        job.publish(TOOL_CALL)
        job.finish({"type": "done"})

    got = run(collect({"job"}, action))
    assert [(m["type"], m["status"]) for m in got] == [("job", "done")]


def test_a_late_stream_gets_running_jobs_and_their_steps(monkeypatch):
    running, finished, someone_elses = a_job(), a_job(), a_job(user=OTHER)
    for job in (running, finished, someone_elses):
        job.log += [{"type": "status", "message": "…"}, {"type": "token", "content": "x"}, TOOL_CALL]
    finished.terminal = {"type": "done"}
    monkeypatch.setattr(jobs, "_registry", {j.id: j for j in (running, finished, someone_elses)})

    got = run(collect({"job", "step"}, lambda: None, replay=lambda: jobs.monitor_replay(ME)))
    assert {m["job_id"] for m in got} == {str(running.id)}
    assert [(m["type"], m.get("status") or m["event"]["type"]) for m in got] == [
        ("job", "running"),
        ("step", "status"),
        ("step", "tool_call"),
    ]
    # Replayed from the log, which keeps no times.
    assert got[1]["at"] is None
    assert got[2]["event"]["result"] is None


def test_replay_is_filtered_by_topic():
    job = a_job()
    job.log.append(TOOL_CALL)
    replay = lambda: [monitor.job_message(job, "running"), monitor.step_message(job, TOOL_CALL, live=False)]  # noqa: E731
    got = run(collect({"job"}, lambda: None, replay=replay))
    assert [m["type"] for m in got] == ["job"]


def test_recording_an_event_publishes_it(monkeypatch):
    monkeypatch.setattr(event_log, "_queue", None)  # no writer: terminal and hub only

    def action():
        event_log.record_event("llm.call", user_id=ME, conversation_id=CONV, total_ms=812)

    got = run(collect({"event"}, action))
    assert len(got) == 1
    event = got[0]
    assert event["type"] == "event"
    assert event["kind"] == "llm.call"
    assert event["level"] == "info"
    assert event["user_id"] == str(ME)
    assert event["data"] == {"total_ms": 812}
    assert uuid.UUID(event["id"]).version == 7


def test_one_user_never_sees_anothers_jobs_steps_or_events(monkeypatch):
    monkeypatch.setattr(event_log, "_queue", None)
    theirs = a_job(user=OTHER)

    def action():
        theirs.publish(TOOL_CALL)
        theirs.finish({"type": "done"})
        event_log.record_event("llm.call", user_id=OTHER)

    assert run(collect({"event", "step", "job"}, action, is_admin=False)) == []
