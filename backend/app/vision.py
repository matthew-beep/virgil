"""What the vision model costs and, later, what it says about an image.

Kept apart from chat so the library service can reuse it (docs/specs/"Library
Service.md" §3). describe_image comes in Image Chat step 4.
"""

import math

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
