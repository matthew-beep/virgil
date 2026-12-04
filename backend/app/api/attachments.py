"""/api/attachments: upload a chat image, and fetch one back.

An image is uploaded when it's attached in the composer, before the message is
sent; POST /api/chat claims it by id (Image Chat step 3). See app/attachments.py
and docs/specs/"Image Chat.md" §5.
"""

import asyncio
from typing import NoReturn
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response, UploadFile, status

from app import attachments
from app.attachments import ImageTooLarge, UnsupportedImage
from app.auth import CurrentUserId
from app.event_log import record_event
from app.schemas import AttachmentOut

router = APIRouter(prefix="/attachments", tags=["attachments"])

# An attachment never changes once stored, so the browser can keep it for good.
# private: it's behind the user's session.
CACHE_IMAGE = "private, max-age=31536000, immutable"

# Room for the multipart framing around the file.
MULTIPART_OVERHEAD = 64 * 1024


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses={
        status.HTTP_413_CONTENT_TOO_LARGE: {"description": "Over 10 MB, or too many pixels"},
        status.HTTP_415_UNSUPPORTED_MEDIA_TYPE: {"description": "Not a PNG, JPEG or WebP"},
    },
)
async def upload(file: UploadFile, request: Request, user_id: CurrentUserId) -> AttachmentOut:
    """Upload one image. It's resized and stripped of metadata before it's stored."""
    # The declared length first, so an oversized upload is refused by its header.
    # The read below is the real check: the header can be missing or wrong.
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > attachments.MAX_UPLOAD_BYTES + MULTIPART_OVERHEAD:
        _reject("too_large", status.HTTP_413_CONTENT_TOO_LARGE, "The image is over 10 MB.", bytes=int(declared))
    data = await file.read(attachments.MAX_UPLOAD_BYTES + 1)

    try:
        # Decoding and resizing take tens of milliseconds of CPU: off the event loop.
        prepared = await asyncio.to_thread(attachments.prepare, data)
    except ImageTooLarge as exc:
        _reject("too_large", status.HTTP_413_CONTENT_TOO_LARGE, f"The image is too large: {exc}.", bytes=len(data))
    except UnsupportedImage as exc:
        _reject("unsupported", status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, f"Unsupported image: {exc}.", bytes=len(data))

    attachment_id = await attachments.save(user_id, prepared)
    # Sizes only: never the filename or anything about what the image shows
    # (Image Chat §3.2).
    record_event(
        "attachment.uploaded",
        attachment_id=str(attachment_id),
        source_format=prepared.source_format,
        source_bytes=len(data),
        source_size=f"{prepared.source_width}x{prepared.source_height}",
        mime=prepared.mime,
        stored_bytes=len(prepared.data),
        stored_size=f"{prepared.width}x{prepared.height}",
    )
    return AttachmentOut(id=attachment_id, mime=prepared.mime, width=prepared.width, height=prepared.height)


@router.get(
    "/{attachment_id}",
    response_class=Response,
    responses={
        200: {"content": {"image/png": {}, "image/jpeg": {}}, "description": "The image"},
        404: {"description": "No such attachment, or not yours"},
    },
)
async def get_image(attachment_id: UUID, user_id: CurrentUserId) -> Response:
    found = await attachments.image_for(user_id, attachment_id)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Attachment not found")
    mime, data = found
    return Response(data, media_type=mime, headers={"Cache-Control": CACHE_IMAGE, "X-Content-Type-Options": "nosniff"})


def _reject(reason: str, code: int, message: str, **data) -> NoReturn:
    record_event("attachment.rejected", "warning", reason=reason, status=code, **data)
    raise HTTPException(code, message)
