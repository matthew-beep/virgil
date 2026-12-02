"""Chat image attachments: what an upload becomes, and how the table is set up
to load and delete. Images are made in the test; no network, no database. See
app/attachments.py and docs/specs/"Image Chat.md" §3 and §5."""

import io
import os

import pytest
from PIL import Image
from sqlalchemy import inspect, select
from sqlalchemy.orm import undefer

from app import attachments
from app.attachments import ImageTooLarge, UnsupportedImage, prepare, target_size
from app.models import Attachment, Message
from app.vision import image_tokens

# EXIF tags.
ORIENTATION = 0x0112
GPS_INFO = 0x8825
MAKE = 0x010F


def encode(image: Image.Image, fmt: str, **kwargs) -> bytes:
    out = io.BytesIO()
    image.save(out, fmt, **kwargs)
    return out.getvalue()


def noisy(width: int, height: int) -> Image.Image:
    """Random pixels: compresses as badly as anything can."""
    return Image.frombytes("RGB", (width, height), os.urandom(width * height * 3))


def photo(width: int, height: int) -> Image.Image:
    """Smooth like a real photo, so it encodes to a few MB as one does."""
    return Image.linear_gradient("L").resize((width, height)).convert("RGB")


def opened(prepared) -> Image.Image:
    return Image.open(io.BytesIO(prepared.data))


# --- Size ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("size", "expected"),
    [
        ((800, 600), (800, 600)),  # within both limits: unchanged, never enlarged
        ((1000, 1000), (1000, 1000)),  # exactly 1 MP
        ((4032, 3024), (1154, 866)),  # a phone photo: the pixel cap binds
        ((1568, 400), (1568, 400)),  # long and thin: within both
        ((4000, 500), (1568, 196)),  # the edge cap binds
    ],
)
def test_target_size(size, expected):
    assert target_size(*size) == expected


def test_target_size_never_over_the_limits():
    for width, height in [(4032, 3024), (3000, 3001), (1569, 1569), (12345, 678), (999, 1001)]:
        w, h = target_size(width, height)
        assert max(w, h) <= attachments.MAX_EDGE
        assert w * h <= attachments.MAX_PIXELS


def test_a_phone_photo_is_resized_to_jpeg():
    prepared = prepare(encode(photo(4032, 3024), "JPEG", quality=95))
    assert prepared.mime == "image/jpeg"
    assert (prepared.width, prepared.height) == (1154, 866)
    assert opened(prepared).size == (1154, 866)
    assert (prepared.source_width, prepared.source_height) == (4032, 3024)


# --- Metadata and orientation ----------------------------------------------------


def test_exif_and_gps_are_stripped():
    exif = Image.Exif()
    exif[MAKE] = "TestPhone"
    exif[GPS_INFO] = {1: "N", 2: (51.0, 30.0, 0.0)}
    prepared = prepare(encode(Image.new("RGB", (300, 200), "red"), "JPEG", exif=exif))
    stored = opened(prepared)
    assert len(stored.getexif()) == 0
    assert "exif" not in stored.info


def test_orientation_is_applied():
    # 300 wide × 200 tall as stored, tagged "rotate 90° to view": it should
    # come out 200 wide × 300 tall, upright, with no orientation tag left.
    exif = Image.Exif()
    exif[ORIENTATION] = 6
    prepared = prepare(encode(Image.new("RGB", (300, 200), "blue"), "JPEG", exif=exif))
    assert (prepared.width, prepared.height) == (200, 300)
    assert ORIENTATION not in opened(prepared).getexif()


# --- Formats -----------------------------------------------------------------------


def test_a_screenshot_png_stays_png():
    shot = Image.new("RGB", (1200, 800), (30, 30, 36))
    prepared = prepare(encode(shot, "PNG"))
    assert prepared.mime == "image/png"
    assert opened(prepared).format == "PNG"


def test_a_png_with_transparency_stays_png():
    icon = Image.new("RGBA", (64, 64), (255, 0, 0, 0))
    prepared = prepare(encode(icon, "PNG"))
    assert prepared.mime == "image/png"
    assert opened(prepared).mode == "RGBA"


def test_a_photo_saved_as_png_becomes_jpeg():
    prepared = prepare(encode(noisy(1000, 1000), "PNG"))
    assert prepared.mime == "image/jpeg"


def test_webp_is_accepted_and_converted():
    # llama-server can't decode WebP, so it's never stored.
    prepared = prepare(encode(noisy(400, 300), "WEBP"))
    assert prepared.mime == "image/jpeg"
    assert prepared.source_format == "WEBP"


def test_palette_png_with_transparency_keeps_it():
    image = Image.new("P", (32, 32), 0)
    image.putpalette([255, 0, 0, 0, 255, 0] + [0] * 762)
    prepared = prepare(encode(image, "PNG", transparency=0))
    assert prepared.mime == "image/png"
    assert opened(prepared).mode == "RGBA"


# --- Refusals ------------------------------------------------------------------------


def test_a_text_file_named_png_is_refused():
    with pytest.raises(UnsupportedImage):
        prepare(b"just some text, renamed to look like an image\n" * 20)


def test_other_image_formats_are_refused():
    with pytest.raises(UnsupportedImage, match="GIF"):
        prepare(encode(Image.new("RGB", (10, 10)), "GIF"))


def test_a_truncated_image_is_refused():
    data = encode(noisy(400, 300), "JPEG")
    with pytest.raises(UnsupportedImage):
        prepare(data[: len(data) // 3])


def test_too_many_bytes_is_refused():
    with pytest.raises(ImageTooLarge):
        prepare(b"\x00" * (attachments.MAX_UPLOAD_BYTES + 1))


def test_a_huge_bomb_is_refused_too():
    # Past ~179 MP Pillow refuses in Image.open, before our own check.
    with pytest.raises(ImageTooLarge):
        prepare(encode(Image.new("1", (15_000, 15_000)), "PNG"))


def test_a_decompression_bomb_is_refused_before_decoding():
    # A tiny file claiming 10,000 × 10,000 pixels: refused from its header.
    bomb = encode(Image.new("1", (10_000, 10_000)), "PNG")
    assert len(bomb) < 100_000
    with pytest.raises(ImageTooLarge):
        prepare(bomb)


# --- Token cost --------------------------------------------------------------------


def test_image_tokens_matches_the_measurement():
    # llama-server's prompt_n on Dec 1, 2026 (Image Chat §2.1).
    assert image_tokens(1568, 980) == 1521
    assert image_tokens(1568, 1568) == 2403


def test_the_largest_stored_image_is_about_a_thousand_tokens():
    assert image_tokens(*target_size(4032, 3024)) <= 1100


# --- Loading and deleting ------------------------------------------------------------


def test_image_is_left_out_of_a_normal_select():
    sql = str(select(Attachment).compile())
    assert "attachments.image" not in sql
    assert "attachments.caption" in sql


def test_image_is_selected_when_asked_for():
    assert "attachments.image" in str(select(Attachment).options(undefer(Attachment.image)).compile())
    assert "attachments.image" in str(select(Attachment.mime, Attachment.image).compile())


def test_reading_an_unloaded_image_raises():
    # A row loaded without the image: the attribute isn't there, and reading it
    # must raise, not quietly load (Image Chat §3.1).
    image = inspect(Attachment).attrs["image"]
    assert image.deferred
    assert ("raiseload", True) in image.strategy_key


def test_deleting_a_message_removes_its_attachments():
    # Postgres does the delete (ON DELETE CASCADE); SQLAlchemy mustn't load the
    # rows first (passive_deletes), as with conversations' messages.
    (fk,) = Attachment.__table__.c.message_id.foreign_keys
    assert fk.column is Message.__table__.c.id
    assert fk.ondelete == "CASCADE"
    (messages_fk,) = Message.__table__.c.conversation_id.foreign_keys
    assert messages_fk.ondelete == "CASCADE"
    assert inspect(Message).relationships["attachments"].passive_deletes is True
