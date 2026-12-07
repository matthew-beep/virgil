"""vision_agent: looks again at an image from earlier in the conversation.
Fixed: its one action is look_at_image, so no model call is needed to choose
it. See docs/specs/agents/"Vision Agent.md" §4."""

from app.agents.base import Agent, ToolCall
from app.tools import TOOLS
from app.tools.vision import SHORT_ID

# Images looked at per query (Vision Agent Q2): "which of the two photos…"
# needs two; more is more likely a confused query than a real need.
MAX_IMAGES = 2


def choose_images(query: str) -> list[ToolCall]:
    """One look per image the query names, in the order named, at most
    MAX_IMAGES; with none named, one look at the newest image."""
    ids = list(dict.fromkeys(f"img_{m}" for m in SHORT_ID.findall(query.lower())))[:MAX_IMAGES]
    if not ids:
        return [ToolCall("look_at_image", {"question": query})]
    return [ToolCall("look_at_image", {"question": query, "image": image}) for image in ids]


vision_agent = Agent(
    name="vision_agent",
    description=(
        "Looks again at an image from earlier in this conversation to answer a "
        "question that what's known about it doesn't cover: a label, a number, a small "
        "detail, exact text the conversation left out. Name the image's id (img_…) in "
        "the query. Not for the images in the user's latest message: those are already shown."
    ),
    tools=[TOOLS["look_at_image"]],
    choose=choose_images,
)
