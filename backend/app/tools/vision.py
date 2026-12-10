"""Tools that look at images. See docs/specs/agents/"Vision Agent.md" §3.

look_at_image looks again at an image from earlier in the conversation, which
later prompts only carry as a reference (Image Chat §4). In its own file so the
library's agent can list it later (Library Service §3).
"""

import re
from typing import Any
from uuid import UUID

from app import attachments, request_context, vision
from app.tools.base import Tool

# How the prompt names an image: "img_" and the first 8 hex characters of its
# uuid (app/context.py image_reference).
SHORT_ID = re.compile(r"img_([0-9a-f]{8})")

# An image's notes keep the newest entries that fit in this many characters
# (Vision Agent §3 step 4). They're repeated in every later prompt that names
# the image, so they stay short.
NOTES_MAX_CHARS = 1000


def short_id(attachment_id: UUID) -> str:
    return f"img_{attachment_id.hex[:8]}"


def resolve(image: str | None, ids: list[UUID]) -> UUID | str:
    """The image `image` names among this conversation's `ids` (oldest first),
    or what's wrong as a message. None means the newest image."""
    if not ids:
        return "There are no images in this conversation."
    if image is None:
        return ids[-1]
    match = SHORT_ID.fullmatch(image.strip().lower())
    found = [i for i in ids if match and i.hex.startswith(match.group(1))]
    if len(found) == 1:
        return found[0]
    listed = ", ".join(short_id(i) for i in ids)
    reason = "matches more than one image" if found else "isn't an image in this conversation"
    return f"{image!r} {reason}. This conversation's images: {listed}."


def add_note(notes: str | None, question: str, answer: str) -> str:
    """The notes with this look added: one "<question> → <answer>" line each,
    oldest first. The oldest are dropped first to stay within NOTES_MAX_CHARS;
    a single entry longer than that is cut at the end."""
    entry = " ".join(f"{question} → {answer}".split())
    entries = [*(notes or "").splitlines(), entry]
    while len(entries) > 1 and len("\n".join(entries)) > NOTES_MAX_CHARS:
        entries.pop(0)
    kept = "\n".join(entries)
    if len(kept) > NOTES_MAX_CHARS:
        kept = kept[: NOTES_MAX_CHARS - 1].rstrip() + "…"
    return kept


async def look_at_image(question: str, image: str | None = None) -> dict[str, Any]:
    """Look at one of this conversation's images to answer `question`, and keep
    the answer as a note on the image.

    Scope comes from the turn (request_context), never from the arguments, so
    nothing outside the user's current conversation can be named. A problem the
    next decision can fix (an unknown id) raises, which run_tool turns into
    ok: false with the message."""
    user_id = request_context.user_id.get()
    conversation_id = request_context.conversation_id.get()
    if user_id is None or conversation_id is None:
        raise RuntimeError("look_at_image only runs inside a chat turn")

    resolved = resolve(image, await attachments.in_conversation(user_id, conversation_id))
    if isinstance(resolved, str):
        raise LookupError(resolved)
    loaded = await attachments.image_for(user_id, resolved)
    if loaded is None:  # Deleted since it was listed.
        raise LookupError(f"{short_id(resolved)} is no longer available.")
    mime, data = loaded

    answer = await vision.look(mime, data, question)
    if answer:
        await attachments.update_notes(resolved, lambda notes: add_note(notes, question, answer))
    return {"image": short_id(resolved), "question": question, "answer": answer}


TOOLS = [
    Tool(
        name="look_at_image",
        description=(
            "Look at an image from earlier in this conversation to answer a question about it: "
            "a label, a number, exact text. Name the image by its id (img_…); without one, "
            "the most recent image."
        ),
        args_schema={
            "type": "object",
            "properties": {
                "question": {"type": "string", "description": "What to find out from the image."},
                "image": {"type": "string", "description": "The image's id from the conversation, e.g. img_7f3a91c2."},
            },
            "required": ["question"],
            "additionalProperties": False,
        },
        run=look_at_image,
        # It keeps its answer as a note on the image, but that only records what
        # it saw: nothing the user made or sees changes (Vision Agent §3).
        mutating=False,
        provenance="observed",
    ),
]
