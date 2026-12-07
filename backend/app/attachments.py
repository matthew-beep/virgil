"""Chat image attachments: checking and resizing an upload, storing it, and
clearing out the ones never sent. See docs/specs/"Image Chat.md" §3 and §5.

An upload is stored straight away with no message; POST /api/chat claims it
when the message is sent (step 3). Anything never claimed is deleted at startup.
"""

import io
import logging
import math
import warnings
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from PIL import Image, ImageOps, UnidentifiedImageError
from collections.abc import Callable, Sequence

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_sessionmaker
from app.models import Attachment, Message

logger = logging.getLogger("virgil.attachments")

# What an upload may be. Checked from the bytes, never the filename or header.
ACCEPTED_FORMATS = {"PNG", "JPEG", "WEBP"}

# Upload size, before resizing. A phone photo is 2–6 MB.
MAX_UPLOAD_BYTES = 10 * 1024 * 1024

# Refused before decoding: a small compressed file can claim billions of pixels
# (a decompression bomb). 50 MP is above any phone camera.
MAX_SOURCE_PIXELS = 50_000_000

# The stored image's limits. 1568 px on the long edge is what the vision model
# reads well; the pixel cap keeps one image near 1,000 tokens, so four fit in a
# 16k context (Image Chat §2.1 and Q5).
MAX_EDGE = 1568
MAX_PIXELS = 1_000_000

JPEG_QUALITY = 85

# A PNG kept as PNG (sharp screenshot text) unless it comes out bigger than
# this, as a photo saved as PNG would; then it becomes a JPEG.
MAX_PNG_BYTES = 1_500_000

# Unsent uploads older than this are deleted at startup.
UNCLAIMED_TTL = timedelta(days=1)


class UnsupportedImage(Exception):
    """Not a PNG, JPEG or WebP we can read."""


class ImageTooLarge(Exception):
    """Over MAX_UPLOAD_BYTES, or claims more than MAX_SOURCE_PIXELS."""


class AttachmentsUnavailable(Exception):
    """Some attachment ids sent with a message aren't the caller's, don't exist,
    or were already sent with another message."""


@dataclass(frozen=True)
class Prepared:
    data: bytes
    # Only PNG and JPEG are stored: llama-server decodes images with stb_image,
    # which doesn't read WebP.
    mime: str
    width: int
    height: int
    source_format: str
    source_width: int
    source_height: int


def target_size(width: int, height: int) -> tuple[int, int]:
    """The size an image is stored at: within MAX_EDGE and MAX_PIXELS, aspect
    ratio kept, never enlarged."""
    scale = min(1.0, MAX_EDGE / max(width, height), math.sqrt(MAX_PIXELS / (width * height)))
    if scale >= 1.0:
        return width, height
    # Floor, so rounding can't push it back over either limit.
    return max(1, math.floor(width * scale)), max(1, math.floor(height * scale))


def _has_transparency(image: Image.Image) -> bool:
    if image.mode in ("RGBA", "LA"):
        lowest, _ = image.getchannel("A").getextrema()
        return lowest < 255
    return False


def prepare(data: bytes) -> Prepared:
    """Check an upload and turn it into what's stored.

    Upright (EXIF orientation applied), with no metadata (EXIF, GPS, ICC, text
    chunks), resized to target_size. PNG when it has transparency or it's a
    PNG that stays small; JPEG otherwise. CPU-bound: call it off the event loop.
    Raises UnsupportedImage or ImageTooLarge.
    """
    if len(data) > MAX_UPLOAD_BYTES:
        raise ImageTooLarge(f"{len(data)} bytes; the limit is {MAX_UPLOAD_BYTES}")
    try:
        # Image.open reads only the header: the size is known before any decoding.
        # Pillow's own bomb check warns past ~89 MP; ours (below) is stricter,
        # so the warning is noise.
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            source = Image.open(io.BytesIO(data))
    except Image.DecompressionBombError as exc:
        # Past ~179 MP Pillow refuses in open, before our check runs.
        raise ImageTooLarge(str(exc)) from exc
    except (UnidentifiedImageError, OSError) as exc:
        raise UnsupportedImage("not an image") from exc
    if source.format not in ACCEPTED_FORMATS:
        raise UnsupportedImage(f"{source.format} isn't accepted; use PNG, JPEG or WebP")
    source_format = source.format
    source_width, source_height = source.size
    if source_width * source_height > MAX_SOURCE_PIXELS:
        raise ImageTooLarge(f"{source_width}×{source_height} pixels")

    try:
        # Decodes the image. An animated WebP keeps only its first frame.
        image = ImageOps.exif_transpose(source)
    # Malformed data can surface as SyntaxError ("broken PNG file") or
    # ValueError while decoding, not only OSError.
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as exc:
        raise UnsupportedImage("the image couldn't be read") from exc

    # One of RGB or RGBA from here: palette, greyscale, CMYK and 16-bit modes
    # all convert, and a palette's transparency becomes a real alpha channel.
    has_alpha = image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info
    image = image.convert("RGBA" if has_alpha else "RGB")
    if has_alpha and not _has_transparency(image):
        image = image.convert("RGB")

    size = target_size(*image.size)
    if size != image.size:
        image = image.resize(size, Image.Resampling.LANCZOS)

    # Saved without exif=, icc_profile= or pnginfo=, so no metadata is written.
    out = io.BytesIO()
    if image.mode == "RGBA" or source_format == "PNG":
        image.save(out, "PNG", optimize=True)
        if image.mode == "RGBA" or out.tell() <= MAX_PNG_BYTES:
            return Prepared(out.getvalue(), "image/png", *size, source_format, source_width, source_height)
        out = io.BytesIO()
    image.save(out, "JPEG", quality=JPEG_QUALITY, optimize=True)
    return Prepared(out.getvalue(), "image/jpeg", *size, source_format, source_width, source_height)


async def save(user_id: UUID, prepared: Prepared) -> UUID:
    """Store a prepared upload, not yet attached to a message. Returns its id."""
    async with get_sessionmaker()() as session:
        attachment_id = await session.scalar(
            insert(Attachment)
            .values(
                user_id=user_id,
                mime=prepared.mime,
                width=prepared.width,
                height=prepared.height,
                image=prepared.data,
            )
            .returning(Attachment.id)
        )
        await session.commit()
    return attachment_id


async def image_for(user_id: UUID, attachment_id: UUID) -> tuple[str, bytes] | None:
    """(mime, bytes) of this user's attachment, or None if there's none."""
    async with get_sessionmaker()() as session:
        row = (
            await session.execute(
                select(Attachment.mime, Attachment.image).where(
                    Attachment.id == attachment_id, Attachment.user_id == user_id
                )
            )
        ).one_or_none()
    return None if row is None else (row.mime, row.image)


async def delete_unclaimed() -> int:
    """At startup: delete uploads never sent with a message. Returns how many."""
    async with get_sessionmaker()() as session:
        result = await session.execute(
            delete(Attachment).where(
                Attachment.message_id.is_(None),
                Attachment.created_at < func.now() - UNCLAIMED_TTL,
            )
        )
        await session.commit()
    if result.rowcount:
        logger.info("deleted %d unsent attachments", result.rowcount)
    return result.rowcount


# --- Sending with a message (POST /api/chat, app/turns.py) -------------------


async def unsent_sizes(user_id: UUID, ids: Sequence[UUID]) -> list[tuple[int, int]]:
    """(width, height) of each of these attachments, for the size check before
    the message is saved. Raises AttachmentsUnavailable unless every one is the
    caller's and not yet sent."""
    if not ids:
        return []
    async with get_sessionmaker()() as session:
        rows = (
            await session.execute(
                select(Attachment.width, Attachment.height).where(
                    Attachment.id.in_(ids), Attachment.user_id == user_id, Attachment.message_id.is_(None)
                )
            )
        ).all()
    if len(rows) != len(ids):
        raise AttachmentsUnavailable
    return [(row.width, row.height) for row in rows]


async def claim(session: AsyncSession, user_id: UUID, ids: Sequence[UUID], message_id: int) -> None:
    """Attach these to a message, in the caller's transaction. Raises
    AttachmentsUnavailable, and the caller rolls back, if any was taken since
    unsent_sizes (two sends racing for the same image)."""
    if not ids:
        return
    result = await session.execute(
        update(Attachment)
        .where(Attachment.id.in_(ids), Attachment.user_id == user_id, Attachment.message_id.is_(None))
        .values(message_id=message_id)
    )
    if result.rowcount != len(ids):
        raise AttachmentsUnavailable


# --- Building the prompt (app/context.py) ------------------------------------


async def for_messages(session: AsyncSession, message_ids: Sequence[int]) -> dict[int, list[Attachment]]:
    """Each message's attachments, oldest first, without the image bytes."""
    if not message_ids:
        return {}
    rows = await session.scalars(
        select(Attachment)
        .where(Attachment.message_id.in_(message_ids))
        .order_by(Attachment.message_id, Attachment.created_at, Attachment.id)
    )
    found: dict[int, list[Attachment]] = {}
    for row in rows:
        found.setdefault(row.message_id, []).append(row)
    return found


async def images_of(session: AsyncSession, message_id: int) -> dict[UUID, bytes]:
    """The image bytes of one message's attachments: only ever the message
    whose images the model sees this turn (Image Chat §3.1)."""
    # Columns, not entities: the same rows may already be loaded without their
    # bytes in this session, and a plain column select doesn't depend on how
    # the ORM refreshes them.
    rows = await session.execute(select(Attachment.id, Attachment.image).where(Attachment.message_id == message_id))
    return {row.id: row.image for row in rows}


async def in_conversation(user_id: UUID, conversation_id: UUID) -> list[UUID]:
    """The ids of this user's images in this conversation, oldest first. What
    look_at_image resolves a short id against (Vision Agent §3)."""
    async with get_sessionmaker()() as session:
        rows = await session.scalars(
            select(Attachment.id)
            .join(Message, Attachment.message_id == Message.id)
            .where(Message.conversation_id == conversation_id, Attachment.user_id == user_id)
            .order_by(Message.id, Attachment.created_at, Attachment.id)
        )
        return list(rows)


async def update_notes(attachment_id: UUID, change: Callable[[str | None], str]) -> None:
    """Rewrite an image's notes from what they are now. The row is locked
    while it's read and written, so two looks at once don't lose one."""
    async with get_sessionmaker()() as session, session.begin():
        notes = await session.scalar(
            select(Attachment.notes).where(Attachment.id == attachment_id).with_for_update()
        )
        await session.execute(
            update(Attachment).where(Attachment.id == attachment_id).values(notes=change(notes))
        )
