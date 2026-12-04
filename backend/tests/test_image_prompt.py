"""Images in the prompt: the question being answered carries its images, every
other message a reference; text appended after them lands in the text part;
counting takes image parts out and adds their size. No network, no database.
See app/context.py and docs/specs/"Image Chat.md" §4."""

import io
import uuid

import pytest
from PIL import Image
from pydantic import ValidationError

from app.agents.orchestrator import Evidence, with_evidence
from app.context import IMAGE_ONLY, append_text, build_prompt, image_reference, message_text, pending_image_tokens
from app.llm import _without_images
from app.models import Attachment, Message
from app.schemas import ChatRequest
from app.titles import placeholder_title
from app.vision import data_url, image_tokens_for

ID_A = uuid.UUID("7f3a91c2-0000-4000-8000-000000000001")
ID_B = uuid.UUID("0badcafe-0000-4000-8000-000000000002")


def png(width: int, height: int) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (width, height), "white").save(out, "PNG")
    return out.getvalue()


def message(id: int, role: str, content: str) -> Message:
    return Message(id=id, role=role, content=content)


def attachment(id: uuid.UUID, message_id: int, width=1264, height=790, caption=None) -> Attachment:
    return Attachment(id=id, message_id=message_id, mime="image/png", width=width, height=height, caption=caption)


# --- build_prompt --------------------------------------------------------------


def test_the_question_carries_its_images():
    history = [message(1, "user", "what does this error say?")]
    attached = {1: [attachment(ID_A, 1)]}
    prompt = build_prompt(None, history, attached, {ID_A: png(4, 3)})
    content = prompt[-1]["content"]
    assert content[0] == {"type": "text", "text": "what does this error say?"}
    assert content[1]["type"] == "image_url"
    assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")


def test_older_images_are_a_reference():
    history = [
        message(1, "user", "what does this error say?"),
        message(2, "assistant", "CUDA ran out of memory."),
        message(3, "user", "how do I fix it?"),
    ]
    attached = {1: [attachment(ID_A, 1)]}
    prompt = build_prompt(None, history, attached, {})
    assert prompt[1]["content"] == "what does this error say?\n\n[Image img_7f3a91c2, not shown]"
    # Nothing in the prompt is an image part.
    assert all(isinstance(m["content"], str) for m in prompt)


def test_after_the_reply_nothing_is_an_image():
    # The after-reply count: the last message is the assistant's.
    history = [message(1, "user", "what is this?"), message(2, "assistant", "A cable.")]
    prompt = build_prompt(None, history, {1: [attachment(ID_A, 1)]}, {ID_A: png(4, 3)})
    assert all(isinstance(m["content"], str) for m in prompt)


def test_an_image_only_question_says_there_is_no_message():
    history = [message(1, "user", "")]
    prompt = build_prompt(None, history, {1: [attachment(ID_A, 1), attachment(ID_B, 1)]}, {ID_A: png(4, 3), ID_B: png(4, 3)})
    content = prompt[-1]["content"]
    assert [part["type"] for part in content] == ["text", "image_url", "image_url"]
    assert content[0]["text"] == IMAGE_ONLY


def test_without_the_bytes_the_question_falls_back_to_a_reference():
    history = [message(1, "user", "what is this?")]
    prompt = build_prompt(None, history, {1: [attachment(ID_A, 1)]}, {})
    assert prompt[-1]["content"] == "what is this?\n\n[Image img_7f3a91c2, not shown]"


def test_a_prompt_without_images_is_unchanged():
    history = [message(1, "user", "hi"), message(2, "assistant", "hello")]
    assert build_prompt("notes", history)[1:] == [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "hello"},
    ]


def test_what_is_known_follows_the_reference():
    ref = image_reference(attachment(ID_A, 1, caption="a black USB-C cable"))
    assert ref == "[Image img_7f3a91c2, not shown. Known: a black USB-C cable]"


def test_message_text_of_an_image_only_message():
    assert message_text(message(1, "user", ""), {1: [attachment(ID_A, 1)]}) == "[Image img_7f3a91c2, not shown]"


def test_pending_image_tokens():
    history = [message(1, "user", "what is this?")]
    attached = {1: [attachment(ID_A, 1, 1568, 980), attachment(ID_B, 1, 1264, 790)]}
    assert pending_image_tokens(history, attached) == 1521 + 40 * 25 + 2
    assert pending_image_tokens([*history, message(2, "assistant", "x")], attached) == 0


# --- Appending after images ----------------------------------------------------


def test_append_text_to_plain_content():
    assert append_text({"role": "user", "content": "hi"}, "!") == {"role": "user", "content": "hi!"}


def test_append_text_goes_in_the_text_part():
    image = {"type": "image_url", "image_url": {"url": "data:,"}}
    original = {"role": "user", "content": [{"type": "text", "text": "what is this?"}, image]}
    appended = append_text(original, "\n\nEvidence")
    assert appended["content"] == [{"type": "text", "text": "what is this?\n\nEvidence"}, image]
    # Not changed in place: the decision calls and the reply share the prompt.
    assert original["content"][0]["text"] == "what is this?"


def test_append_text_to_an_image_only_message_adds_a_text_part():
    image = {"type": "image_url", "image_url": {"url": "data:,"}}
    appended = append_text({"role": "user", "content": [image]}, "Evidence")
    assert appended["content"] == [{"type": "text", "text": "Evidence"}, image]


def test_evidence_after_an_image():
    image = {"type": "image_url", "image_url": {"url": "data:,"}}
    prompt = [{"role": "system", "content": "s"}, {"role": "user", "content": [{"type": "text", "text": "q"}, image]}]
    evidence = Evidence(ask_user=["which GPU?"])
    out = with_evidence(prompt, evidence)
    assert out[-1]["content"][0]["text"].startswith("q")
    assert "which GPU?" in out[-1]["content"][0]["text"]
    assert out[-1]["content"][1] is image


# --- Counting -------------------------------------------------------------------


def test_image_tokens_from_a_data_url():
    assert image_tokens_for(data_url("image/png", png(1568, 980))) == 1521


def test_counting_takes_image_parts_out():
    messages = [
        {"role": "system", "content": "s"},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "what is this?"},
                {"type": "image_url", "image_url": {"url": data_url("image/png", png(1568, 980))}},
            ],
        },
    ]
    text_only, tokens = _without_images(messages)
    assert text_only == [{"role": "system", "content": "s"}, {"role": "user", "content": "what is this?"}]
    assert tokens == 1521


# --- The request ------------------------------------------------------------------


def test_images_without_content():
    body = ChatRequest(attachment_ids=[ID_A])
    assert body.content is None


@pytest.mark.parametrize(
    "fields",
    [
        {},  # nothing to send
        {"content": "hi", "attachment_ids": [uuid.uuid4() for _ in range(5)]},  # over the cap
        {"content": "hi", "attachment_ids": [ID_A, ID_A]},  # duplicates
        {"conversation_id": uuid.uuid4(), "regenerate": True, "attachment_ids": [ID_A]},
    ],
)
def test_bad_requests(fields):
    with pytest.raises(ValidationError):
        ChatRequest(**fields)


def test_an_image_only_message_is_titled_image():
    assert placeholder_title("") == "Image"
    assert placeholder_title("   ") == "Image"
