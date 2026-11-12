"""Writing a turn's steps to decision_log: one row for each decision and each
tool run, numbered in order. See docs/specs/"Agent Loop.md" §3.6.

One Steps per turn. The orchestrator loop saves its decisions through it and
run_agent saves its tool runs, so the ids are given once and the round numbers
can't collide.
"""

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from app.db import get_sessionmaker
from app.event_log import record_event
from app.models import DecisionLog

logger = logging.getLogger("virgil.steps")

# Longer than this (no free connection, a hung server) and the row is given up
# on, so the turn doesn't wait behind it. The pool alone would wait 30 s.
WRITE_TIMEOUT_S = 5


@dataclass
class Steps:
    job_id: UUID
    user_id: UUID
    conversation_id: UUID
    message_id: int
    # The last round handed out. Rounds start at 1.
    _round: int = 0
    # Pages read this turn, URL → their [n]. In memory only: the numbers are
    # saved with the results and findings that use them.
    _citations: dict[str, int] = field(default_factory=dict)

    def citation_number(self, url: str) -> int:
        """The page's number for this turn, from 1. The same URL keeps its
        number, so two agents or two reads of one page can't disagree."""
        return self._citations.setdefault(url, len(self._citations) + 1)

    async def save(self, step: dict[str, Any], latency_ms: int) -> None:
        """Save one step as the turn's next round. A failure is logged and
        ignored: a missing row must never cost the reply.

        The round is taken before the write, so a failed write leaves a gap
        rather than letting the next row reuse its number.
        """
        self._round += 1
        row = DecisionLog(
            job_id=self.job_id,
            round=self._round,
            user_id=self.user_id,
            conversation_id=self.conversation_id,
            message_id=self.message_id,
            decision=step,
            latency_ms=latency_ms,
        )
        # Every Exception, not just SQLAlchemyError: an unreachable database
        # raises a plain OSError or TimeoutError, and neither may reach the reply.
        try:
            async with asyncio.timeout(WRITE_TIMEOUT_S):
                async with get_sessionmaker()() as session:
                    session.add(row)
                    await session.commit()
        except Exception as exc:
            logger.exception("saving step %s failed", self._round)
            record_event(
                "decision.save_failed",
                "error",
                user_id=self.user_id,
                conversation_id=self.conversation_id,
                round=self._round,
                kind=step.get("kind"),
                error_type=type(exc).__name__,
                error=str(exc),
            )
