"""vision_agent and look_at_image: which image a query names, scope from the
turn, notes kept and trimmed, and how notes show in later prompts. The database
and the model are stubbed; no network. See app/tools/vision.py, app/agents/
vision.py and docs/specs/agents/"Vision Agent.md" §6."""

import asyncio
import contextvars
import uuid

import pytest

from app import attachments, request_context, vision
from app.agents import AGENTS
from app.agents.base import ToolCall
from app.agents.vision import choose_images
from app.context import image_reference
from app.models import Attachment
from app.tools import TOOLS, run_tool
from app.tools.vision import NOTES_MAX_CHARS, add_note, look_at_image, resolve

ID_A = uuid.UUID("7f3a91c2-0000-4000-8000-000000000001")
ID_B = uuid.UUID("0badcafe-0000-4000-8000-000000000002")
# Shares ID_A's first 7 characters, not its 8.
ID_C = uuid.UUID("7f3a91c3-0000-4000-8000-000000000003")
USER = uuid.UUID("00000000-0000-4000-8000-0000000000aa")
CONVERSATION = uuid.UUID("00000000-0000-4000-8000-0000000000bb")


# --- Which image -----------------------------------------------------------------


def test_a_short_id_resolves_by_prefix():
    assert resolve("img_7f3a91c2", [ID_A, ID_B, ID_C]) == ID_A
    assert resolve(" IMG_0BADCAFE ", [ID_A, ID_B]) == ID_B


def test_no_id_means_the_newest_image():
    assert resolve(None, [ID_A, ID_B]) == ID_B


def test_an_unknown_id_lists_the_conversations_images():
    error = resolve("img_deadbeef", [ID_A, ID_B])
    assert isinstance(error, str)
    assert "isn't an image in this conversation" in error
    assert "img_7f3a91c2, img_0badcafe" in error


def test_a_malformed_id_is_unknown():
    assert isinstance(resolve("7f3a91c2", [ID_A]), str)
    assert isinstance(resolve("img_7f3a", [ID_A]), str)


def test_an_ambiguous_id_is_refused():
    twin = uuid.UUID("7f3a91c2-ffff-4000-8000-000000000009")
    error = resolve("img_7f3a91c2", [ID_A, twin])
    assert isinstance(error, str) and "more than one" in error


def test_no_images_at_all():
    assert resolve(None, []) == "There are no images in this conversation."


# --- Notes -------------------------------------------------------------------------


def test_a_note_is_question_then_answer_on_one_line():
    assert add_note(None, "What's the label?", "It says\nUSB-C 240W.") == "What's the label? → It says USB-C 240W."


def test_notes_build_up_oldest_first():
    notes = add_note(add_note(None, "q1", "a1"), "q2", "a2")
    assert notes.splitlines() == ["q1 → a1", "q2 → a2"]


def test_the_oldest_notes_are_dropped_first():
    notes = None
    for n in range(40):
        notes = add_note(notes, f"question {n}", "x" * 40)
    assert len(notes) <= NOTES_MAX_CHARS
    lines = notes.splitlines()
    assert lines[-1].startswith("question 39 →")
    assert not any(line.startswith("question 0 →") for line in lines)


def test_one_long_note_is_cut_to_fit():
    notes = add_note("old → note", "q", "y" * 1500)
    assert len(notes) == NOTES_MAX_CHARS
    assert notes.startswith("q → y") and notes.endswith("…")


def test_notes_show_in_the_reference_before_the_caption():
    a = Attachment(id=ID_A, notes="label? → USB-C 240W\nlength? → 2 m", caption="A black cable")
    assert image_reference(a) == "[Image img_7f3a91c2, not shown. Known: label? → USB-C 240W; length? → 2 m; A black cable]"
    assert image_reference(Attachment(id=ID_A)) == "[Image img_7f3a91c2, not shown]"


# --- The agent ---------------------------------------------------------------------


def test_one_look_per_named_image():
    query = "Which is newer, the router in img_7f3a91c2 or IMG_0BADCAFE?"
    assert choose_images(query) == [
        ToolCall("look_at_image", {"question": query, "image": "img_7f3a91c2"}),
        ToolCall("look_at_image", {"question": query, "image": "img_0badcafe"}),
    ]


def test_at_most_two_looks_and_no_repeats():
    query = "img_7f3a91c2 img_7f3a91c2 img_0badcafe img_7f3a91c3"
    assert [c.args["image"] for c in choose_images(query)] == ["img_7f3a91c2", "img_0badcafe"]


def test_no_id_looks_at_the_newest():
    assert choose_images("look at the photo again") == [
        ToolCall("look_at_image", {"question": "look at the photo again"})
    ]


def test_registered_for_the_orchestrator():
    assert AGENTS["vision_agent"].tools == [TOOLS["look_at_image"]]


# --- The tool, end to end with stubs ------------------------------------------------


@pytest.fixture
def stubs(monkeypatch):
    """Two images in the turn's conversation; records what was loaded, asked and noted."""
    seen = {"loaded": [], "asked": [], "notes": {}}

    async def in_conversation(user_id, conversation_id):
        assert (user_id, conversation_id) == (USER, CONVERSATION)
        return [ID_A, ID_B]

    async def image_for(user_id, attachment_id):
        seen["loaded"].append(attachment_id)
        return "image/png", b"png bytes"

    async def look(mime, data, question):
        seen["asked"].append(question)
        return "It says USB-C 240W."

    async def update_notes(attachment_id, change):
        seen["notes"][attachment_id] = change(seen["notes"].get(attachment_id))

    monkeypatch.setattr(attachments, "in_conversation", in_conversation)
    monkeypatch.setattr(attachments, "image_for", image_for)
    monkeypatch.setattr(vision, "look", look)
    monkeypatch.setattr(attachments, "update_notes", update_notes)
    return seen


def in_turn(coro_fn, *args, **kwargs):
    """Run as run_turn would: with the user and conversation set."""

    def run():
        request_context.user_id.set(USER)
        request_context.conversation_id.set(CONVERSATION)
        return asyncio.run(coro_fn(*args, **kwargs))

    return contextvars.copy_context().run(run)


def test_looks_at_the_named_image_and_keeps_the_answer(stubs):
    result = in_turn(look_at_image, "What's the label?", "img_7f3a91c2")
    assert result == {"image": "img_7f3a91c2", "question": "What's the label?", "answer": "It says USB-C 240W."}
    assert stubs["loaded"] == [ID_A]
    assert stubs["notes"] == {ID_A: "What's the label? → It says USB-C 240W."}


def test_no_image_looks_at_the_newest(stubs):
    assert in_turn(look_at_image, "What's the label?")["image"] == "img_0badcafe"
    assert stubs["loaded"] == [ID_B]


def test_an_id_from_elsewhere_is_a_failed_result(stubs):
    result = in_turn(run_tool, TOOLS["look_at_image"], {"question": "q", "image": "img_7f3a91c3"})
    assert not result.ok
    assert "img_7f3a91c2, img_0badcafe" in result.error
    assert stubs["loaded"] == [] and stubs["asked"] == []


def test_refuses_outside_a_turn(stubs):
    result = contextvars.copy_context().run(
        asyncio.run, run_tool(TOOLS["look_at_image"], {"question": "q"})
    )
    assert not result.ok
    assert "only runs inside a chat turn" in result.error
    assert stubs["loaded"] == []


def test_an_empty_answer_isnt_kept(stubs, monkeypatch):
    async def blank(mime, data, question):
        return ""

    monkeypatch.setattr(vision, "look", blank)
    assert in_turn(look_at_image, "q")["answer"] == ""
    assert stubs["notes"] == {}
