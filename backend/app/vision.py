"""What the vision model costs and, later, what it says about an image.

Kept apart from chat so the library service can reuse it (docs/specs/"Library
Service.md" §3). look_at_image comes with the Vision Agent, describe_image
with the background image job (Image Chat §9).
"""

import base64
import io
import math

from PIL import Image

# Qwen3.6's vision encoder on central reads an image in 32×32-pixel patches, one
# token each, plus two tokens marking where the image starts and ends. Measured
# Dec 1, 2026 against llama-server's prompt_n (b11206): 1568×980 → 1,521 and
# 1568×1568 → 2,403, both exact. Re-measure if the model or the build changes
# (docs/specs/"Image Chat.md" §2.1).
PATCH = 32
IMAGE_MARKERS = 2


def image_tokens(width: int, height: int) -> int:
    """Tokens an image of this size takes in the prompt."""
    return math.ceil(width / PATCH) * math.ceil(height / PATCH) + IMAGE_MARKERS


def image_tokens_for(data_url: str) -> int:
    """Tokens a `data:<mime>;base64,…` image part takes, from its header alone."""
    _, _, encoded = data_url.partition(",")
    with Image.open(io.BytesIO(base64.b64decode(encoded))) as image:
        return image_tokens(*image.size)


def data_url(mime: str, data: bytes) -> str:
    """An image as the `url` of an OpenAI-style `image_url` part."""
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"
