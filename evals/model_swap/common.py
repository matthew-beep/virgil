"""Shared by the model-swap eval scripts: endpoints, arms, and one chat call.

The calls mirror app/llm.py (model "default", thinking through
chat_template_kwargs) so a case sees what Virgil would send, except for the
sampling and thinking settings each arm changes. See docs/ops/"Qwen4 Evaluation.md" §7.
"""

import json
import time
from pathlib import Path
from typing import Any

import httpx

HERE = Path(__file__).resolve().parent
# Real conversations and raw responses: git-ignored, never committed (public repo).
DATA = HERE / "data"

ENDPOINTS = {
    "q36": "http://100.91.166.111:8081",  # Qwen3.6-35B-A3B UD-Q4_K_M, Virgil's server
    "q4": "http://100.91.166.111:8085",  # Qwen4-35B-A3B UD-Q4_K_XL, test windows only
    "q4c": "http://100.91.166.111:8085",  # Qwen4 llama.cpp again, newer build, decisions at the 800 cap
    "q4b": "http://100.91.166.111:8086",
    "q4p": "http://100.91.166.111:8081",  # Qwen4 on Basalt as Virgil's live server (since Dec 10; needs LLM_API_KEY)  # Qwen4-35B-A3B NVFP4 on Basalt, test windows only
}
# Engines that aren't llama.cpp: no `timings` in replies, no native /completion.
NOT_LLAMACPP = {"q4b"}

# Card sampling (Qwen model cards, same for both models).
CARD_OFF = {"temperature": 0.7, "top_p": 0.8, "top_k": 20, "min_p": 0.0, "presence_penalty": 1.5}
CARD_THINK = {"temperature": 1.0, "top_p": 0.95, "top_k": 20, "min_p": 0.0, "presence_penalty": 0.0}

# think: "off" | "on" (Qwen3.6 enable_thinking / Qwen4 reasoning_effort high) | "low" (Qwen4 only)
ARMS: dict[str, dict[str, Any]] = {
    # Virgil today: thinking off, temperature 0.2, the server's defaults otherwise.
    "off_t02": {"think": "off", "sampling": {"temperature": 0.2}},
    "off_card": {"think": "off", "sampling": CARD_OFF},
    "off_card_p0": {"think": "off", "sampling": {**CARD_OFF, "presence_penalty": 0.0}},
    "think_card": {"think": "on", "sampling": CARD_THINK},
    # Qwen4's low effort, at Virgil's temperature and at the card's.
    "low_t02": {"think": "low", "sampling": {"temperature": 0.2}},
    "low_card": {"think": "low", "sampling": CARD_THINK},
}
MODEL_ARMS = {
    "q36": ["off_t02", "off_card", "off_card_p0", "think_card"],
    "q4": ["off_t02", "off_card", "off_card_p0", "think_card", "low_t02", "low_card"],
    "q4c": ["off_t02", "low_t02"],
    "q4p": ["off_t02", "low_t02"],
    "q4b": ["off_t02", "off_card", "off_card_p0", "think_card", "low_t02", "low_card"],
}

# Max tokens with thinking: room for the thinking plus the answer's own cap.
THINK_EXTRA_TOKENS = 4096


def thinking_kwargs(model: str, think: str) -> dict[str, Any]:
    if think == "off":
        # What Virgil sends today, for both models (Qwen4's template maps it to effort "off").
        return {"enable_thinking": False}
    if model == "q36":
        if think != "on":
            raise ValueError(f"Qwen3.6 has no reasoning effort {think!r}")
        return {"enable_thinking": True}
    # Qwen4: effort only. Sending enable_thinking too raises in its template if they disagree.
    return {"reasoning_effort": "high" if think == "on" else think}


def chat(
    http: httpx.Client,
    model: str,
    arm: str,
    messages: list[dict],
    *,
    max_tokens: int,
    tools: list[dict] | None = None,
    response_format: dict | None = None,
) -> dict[str, Any]:
    """One non-streaming chat call. Returns a flat record: the reply, timings,
    and any HTTP error as text (never raises for a bad answer)."""
    spec = ARMS[arm]
    thinking = spec["think"] != "off"
    body: dict[str, Any] = {
        "model": "default",
        "messages": messages,
        "max_tokens": max_tokens + (THINK_EXTRA_TOKENS if thinking else 0),
        "chat_template_kwargs": thinking_kwargs(model, spec["think"]),
        **spec["sampling"],
    }
    if tools:
        body["tools"] = tools
    if response_format:
        body["response_format"] = response_format
    start = time.perf_counter()
    rec: dict[str, Any] = {"model": model, "arm": arm}
    try:
        resp = http.post(f"{ENDPOINTS[model]}/v1/chat/completions", json=body)
    except httpx.HTTPError as exc:
        rec.update(error=f"{type(exc).__name__}: {exc}", ms=_ms(start))
        return rec
    rec["ms"] = _ms(start)
    if resp.status_code != 200:
        rec.update(error=f"HTTP {resp.status_code}: {resp.text[:2000]}")
        return rec
    data = resp.json()
    choice = data["choices"][0]
    msg = choice["message"]
    rec.update(
        finish_reason=choice.get("finish_reason"),
        content=msg.get("content") or "",
        reasoning=msg.get("reasoning_content") or "",
        tool_calls=[
            {"id": c.get("id"), "name": c["function"]["name"], "arguments": c["function"].get("arguments") or ""}
            for c in (msg.get("tool_calls") or [])
        ],
        usage=data.get("usage"),
        timings=data.get("timings") or _timings_from_usage(data.get("usage")),
    )
    return rec


def _timings_from_usage(usage: dict | None) -> dict | None:
    """llama.cpp-style token counts from an OpenAI `usage` block (Basalt sends no `timings`)."""
    if not usage:
        return None
    return {"prompt_n": usage.get("prompt_tokens"), "predicted_n": usage.get("completion_tokens"), "from_usage": True}


def load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _ms(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)
