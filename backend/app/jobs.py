"""Jobs: work that runs independently of the request that started it.

A job's progress is one append-only log. Each watcher (one open stream) holds
only its position in that log: it sends everything from there to the end, then
sleeps until the job changes. See docs/specs/"Job Execution.md" §5.

Not wired in yet: the registry, the task wrapper and the endpoints come next.
"""

import asyncio
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, field
from uuid import UUID

# Text kinds: consecutive entries of one kind are sent as a single event.
JOINED = {"thinking", "token"}
# Send a keepalive when a watcher has sent nothing for this long.
KEEPALIVE_S = 15

# What `watch()` yields: (event id, event). The id is the watcher's position
# after this event, sent so a reconnect can resume there; `None` for `end` and
# keepalives. Kept out of the event dict so payloads match app/events.py.
Watched = tuple[int | None, dict]


# eq=False: a job is compared by identity, never field by field (its log grows).
@dataclass(eq=False)
class Job:
    """One running or recently finished job, as its watchers see it.

    Written only by the job's own task (`publish`, `finish`, `mark_ended`) and
    read by any number of `watch()` calls. One event loop, so no locks.
    """

    id: UUID
    user_id: UUID
    conversation_id: UUID | None
    # Every published event, in order. Never edited, only appended to.
    log: list[dict] = field(default_factory=list)
    # done / error / cancelled. Set once; the log is frozen after it.
    terminal: dict | None = None
    # The task is over, follow-up work (a chat's title) included.
    ended: bool = False
    # Set on every change, then replaced; watchers sleep on it. See `_wake`.
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task | None = None

    def publish(self, event: dict) -> None:
        """Append one event and wake watchers."""
        if self.terminal is not None:
            # A watcher that has sent the terminal event never reads the log
            # again, so this entry would be silently lost.
            raise RuntimeError(f"publish after the terminal event: {event.get('type')}")
        self.log.append(event)
        self._wake()

    def finish(self, terminal: dict) -> None:
        """Set the terminal event (done, error or cancelled)."""
        if self.terminal is not None:
            raise RuntimeError("finish called twice")
        self.terminal = terminal
        self._wake()

    def mark_ended(self) -> None:
        """The task is over: watchers send `end` and stop."""
        self.ended = True
        self._wake()

    def _wake(self) -> None:
        # set() wakes everyone waiting on the current event. An Event stays set,
        # so a fresh one replaces it: the next wait sleeps until the next change.
        self.changed.set()
        self.changed = asyncio.Event()

    async def watch(self, after: int = 0) -> AsyncIterator[Watched]:
        """Everything from position `after` on, then live events, until `end`.

        The same loop serves a first connection (0), a reconnect (its last
        event id) and a viewer that joins mid-job. A disconnect just closes the
        generator; the job doesn't know who is watching.
        """
        while True:
            # Take the event before reading any state: a change after this line
            # sets this very event, so the wait below can't miss it.
            changed = self.changed

            if after < len(self.log):
                for event_id, event in join(self.log, after):
                    yield event_id, event
                after = len(self.log)

            # The terminal event's id is one past the log. A position at or
            # before the end of the log means it hasn't been sent yet.
            if self.terminal is not None and after <= len(self.log):
                yield len(self.log) + 1, self.terminal
                after = len(self.log) + 1

            if self.ended:
                yield None, {"type": "end"}
                return

            try:
                async with asyncio.timeout(KEEPALIVE_S):
                    await changed.wait()
            except TimeoutError:
                yield None, {"type": "ping"}


def join(log: list[dict], start: int) -> Iterator[Watched]:
    """Events for log[start:], with each run of one text kind merged into one.

    Each event's id is the position just past the last entry it covers, so a
    watcher resuming at that id gets exactly what came next. Other kinds (a
    `status`, later an agent's steps) pass through one per event.
    """
    i = start
    while i < len(log):
        kind = log[i].get("type")
        if kind in JOINED:
            j = i
            while j < len(log) and log[j].get("type") == kind:
                j += 1
            yield j, {"type": kind, "content": "".join(e["content"] for e in log[i:j])}
            i = j
        else:
            yield i + 1, log[i]
            i += 1
