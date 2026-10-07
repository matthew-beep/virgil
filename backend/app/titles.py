"""Conversation titles.

A conversation gets a placeholder from its first message when it's created, so
the sidebar always has something to show. After its first reply is saved, a
short model call replaces it. Failures only log: the placeholder stays.
See docs/specs/"Conversations and Chat.md" §4.3.
"""

import logging
import re
from uuid import UUID

from sqlalchemy import update

from app import llm
from app.db import get_sessionmaker
from app.models import Conversation

logger = logging.getLogger("virgil.titles")

PLACEHOLDER_LENGTH = 50
MAX_TITLE_LENGTH = 80
# Enough of the answer to tell what the conversation is about, without making
# the call slow.
ANSWER_EXCERPT = 1000

TITLE_PROMPT = (
    "Write a 3-6 word title for this conversation. "
    "Reply with the title only: no quotes, no trailing punctuation."
)


def placeholder_title(content: str) -> str:
    """The message's first line, cut at a word boundary."""
    line = content.strip().splitlines()[0]
    if len(line) <= PLACEHOLDER_LENGTH:
        return line
    cut = line[:PLACEHOLDER_LENGTH]
    # A single long word has no space to cut at — fall back to a hard cut.
    cut = cut.rsplit(" ", 1)[0] or cut
    return cut.rstrip(" ,.;:") + "…"


def clean_title(raw: str) -> str:
    """Tidy what the model returned; "" if nothing usable is left."""
    lines = raw.strip().splitlines()
    title = lines[0] if lines else ""
    title = re.sub(r"^\s*title\s*:\s*", "", title, flags=re.IGNORECASE)
    title = " ".join(title.split()).strip("\"'`*").rstrip(".").strip()
    return title[:MAX_TITLE_LENGTH]


async def generate_title(conversation_id: UUID, question: str, answer: str) -> None:
    """Replace the placeholder with a model-written title. Never raises."""
    try:
        raw = await llm.complete(
            [
                {"role": "system", "content": TITLE_PROMPT},
                {"role": "user", "content": f"Question:\n{question}\n\nAnswer:\n{answer[:ANSWER_EXCERPT]}"},
            ],
            max_tokens=20,
        )
        title = clean_title(raw)
        if not title:
            logger.warning("title generation returned nothing usable: %r", raw)
            return
        # No user_id filter: the id comes from a turn that already checked ownership.
        # If the conversation was deleted meanwhile, this matches no rows.
        async with get_sessionmaker()() as session:
            await session.execute(update(Conversation).where(Conversation.id == conversation_id).values(title=title))
            await session.commit()
        logger.info("title: %s", title)
    except Exception:
        # Cancellation (the client disconnected) is not an Exception, so it isn't
        # swallowed here — it still stops the generator.
        logger.warning("title generation failed", exc_info=True)
