"""The only module that talks to llama-server.

llama-server speaks the OpenAI chat-completions API, so this uses the `openai`
SDK pointed at LLM_URL/v1 — swapping the serving backend later is a config
change, not a code change. Everything llama-server-specific (reasoning_content,
the `timings` block, /props, chat_template_kwargs) is translated here into our
own events, so nothing downstream needs to know the wire format.
"""

import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from functools import lru_cache

import httpx
from openai import AsyncOpenAI

from app import vision
from app.config import get_settings
from app.events import DoneEvent, Event, thinking_event, token_event


def _base_url() -> str:
    return get_settings().llm_url.rstrip("/")


def _auth_headers() -> dict[str, str]:
    key = get_settings().llm_api_key
    return {"Authorization": f"Bearer {key}"} if key else {}


_http: httpx.AsyncClient | None = None


def _get_http() -> httpx.AsyncClient:
    """One shared HTTP client (and connection pool) for llama-server's
    non-OpenAI endpoints (/apply-template, /tokenize, /props)."""
    global _http
    if _http is None:
        _http = httpx.AsyncClient(base_url=_base_url(), headers=_auth_headers())
    return _http


async def close() -> None:
    """Close the shared HTTP and OpenAI clients. Called from main.py's lifespan."""
    global _http
    if _http is not None:
        await _http.aclose()
        _http = None
    if get_client.cache_info().currsize:
        await get_client().close()
        get_client.cache_clear()


@lru_cache
def get_client() -> AsyncOpenAI:
    """One shared client (and connection pool) for the whole process."""
    settings = get_settings()
    return AsyncOpenAI(
        base_url=f"{_base_url()}/v1",
        # Never empty: Settings refuses to start without it.
        api_key=settings.llm_api_key,
        # Fail fast if central is unreachable, but allow long gaps between chunks —
        # a thinking-mode reply can take a while and a cold long prompt takes seconds
        # to process before the first chunk arrives.
        timeout=httpx.Timeout(connect=5.0, read=300.0, write=30.0, pool=5.0),
        # No silent retries: a retried stream would just look like a long stall.
        max_retries=0,
    )


async def stream_chat(
    messages: list[dict], think: bool, thinking_budget: int | None = None
) -> AsyncIterator[Event]:
    """Stream one chat completion as our events.

    Yields `thinking` / `token` events as chunks arrive, then one `done` event.
    `thinking_budget` caps the thinking at that many tokens (None: no cap).
    Errors are raised as `openai` exceptions — the caller decides how to report them.
    """
    # Qwen's thinking switch, applied per request through the chat template.
    # This is the "one model, two modes" toggle from the design doc.
    extra_body: dict = {"chat_template_kwargs": {"enable_thinking": think}}
    if thinking_budget is not None:
        # At the budget, llama-server injects the message, closes the thinking
        # itself, and the model goes on to answer. Only thinking tokens count.
        extra_body["reasoning_budget_tokens"] = thinking_budget
        extra_body["reasoning_budget_message"] = " Time to answer."

    start = time.perf_counter()
    ttft_ms: int | None = None
    finish_reason: str | None = None
    timings: dict | None = None

    stream = await get_client().chat.completions.create(
        # llama-server serves whichever model it loaded and ignores this name, but
        # the SDK requires the field.
        model="default",
        messages=messages,
        stream=True,
        extra_body=extra_body,
    )

    # `async with` closes the HTTP stream on exit — including when the job is
    # cancelled mid-reply (stop, deadline, shutdown), which lets llama-server
    # notice and stop generating instead of finishing to nobody.
    async with stream:
        async for chunk in stream:
            if chunk.choices:
                choice = chunk.choices[0]
                delta = choice.delta
                # llama-server (--reasoning-format auto) puts thinking in a
                # non-standard field; the SDK keeps unknown fields as attributes.
                reasoning = getattr(delta, "reasoning_content", None)

                if (reasoning or delta.content) and ttft_ms is None:
                    ttft_ms = _ms_since(start)
                if reasoning:
                    yield thinking_event(reasoning)
                if delta.content:
                    yield token_event(delta.content)
                if choice.finish_reason:
                    finish_reason = choice.finish_reason

            # llama-server attaches a `timings` block to the final chunk.
            chunk_timings = getattr(chunk, "timings", None)
            if chunk_timings:
                timings = chunk_timings

    yield _done_event(start, ttft_ms, finish_reason, timings, await get_context_size())


async def complete(messages: list[dict], max_tokens: int, temperature: float | None = None) -> str:
    """One short, non-streaming completion with thinking off — for small internal
    calls like titles, where the whole answer is a few words, and a look at one
    image (vision.look). `temperature` None keeps the server's default.

    Errors are raised as `openai` exceptions, like stream_chat.
    """
    resp = await get_client().chat.completions.create(
        model="default",
        messages=messages,
        max_tokens=max_tokens,
        temperature=temperature,
        # Thinking would spend the tiny token budget before writing anything.
        extra_body={"chat_template_kwargs": {"enable_thinking": False}},
    )
    return resp.choices[0].message.content or ""


async def complete_json(
    messages: list[dict], schema: dict, max_tokens: int, temperature: float | None = None
) -> tuple[str, dict | None]:
    """One non-streaming completion with thinking off, its output limited to
    this JSON schema. Returns the raw text and llama-server's `timings` block.
    `temperature` None keeps the server's default (1.0 on central).

    Errors are raised as `openai` exceptions, like stream_chat.
    """
    resp = await get_client().chat.completions.create(
        model="default",
        messages=messages,
        max_tokens=max_tokens,
        temperature=temperature,
        response_format={
            "type": "json_schema",
            "json_schema": {"name": "decision", "schema": schema},
        },
        extra_body={"chat_template_kwargs": {"enable_thinking": False}},
    )
    return resp.choices[0].message.content or "", getattr(resp, "timings", None)


async def stream_text(
    messages: list[dict], max_tokens: int, temperature: float | None = None, think: bool = False
) -> AsyncIterator[dict]:
    """Stream one completion as plain dicts, for callers that parse the text
    themselves (the Playground pipeline): `{"type": "thinking", "text"}` and
    `{"type": "text", "text"}` as chunks arrive, then one
    `{"type": "finish", "reason", "tokens"}` — reason "length" means the
    reply was cut off by max_tokens.

    Errors are raised as `openai` exceptions, like stream_chat.
    """
    stream = await get_client().chat.completions.create(
        model="default",
        messages=messages,
        stream=True,
        max_tokens=max_tokens,
        temperature=temperature,
        extra_body={"chat_template_kwargs": {"enable_thinking": think}},
    )
    finish_reason: str | None = None
    tokens = 0
    async with stream:
        async for chunk in stream:
            if chunk.choices:
                choice = chunk.choices[0]
                reasoning = getattr(choice.delta, "reasoning_content", None)
                if reasoning:
                    yield {"type": "thinking", "text": reasoning}
                if choice.delta.content:
                    yield {"type": "text", "text": choice.delta.content}
                if choice.finish_reason:
                    finish_reason = choice.finish_reason
            chunk_timings = getattr(chunk, "timings", None)
            if chunk_timings:
                tokens = int(chunk_timings.get("predicted_n", 0) or 0)
    yield {"type": "finish", "reason": finish_reason or "stop", "tokens": tokens}


@dataclass(frozen=True)
class ModelCall:
    """One tool the model asked for. `arguments` is the raw JSON text it wrote:
    the caller parses it, so bad JSON becomes a failed result, not a crash."""

    id: str
    name: str
    arguments: str


@dataclass(frozen=True)
class ToolTurn:
    """The model's answer to one step of an agent's loop: tools to run, or no
    calls and its final text."""

    text: str
    calls: list[ModelCall]
    # The reply as the next request must include it: tool calls and any text
    # together, so the model sees what it asked for before the results.
    message: dict
    # Cut off by max_tokens: the text or a call may be incomplete.
    truncated: bool
    timings: dict | None
    thinking: str = ""


async def complete_with_tools(
    messages: list[dict],
    tools: list[dict],
    max_tokens: int,
    temperature: float | None = None,
    think: bool = False,
) -> ToolTurn:
    """One non-streaming step for a model-loop agent: the model sees the
    conversation so far and the tools it may use (OpenAI `tools` format), and
    either asks for some or answers in text. Thinking defaults to off; pass
    `think=True` to enable it (e.g. coding_agent when Think is toggled on).
    An empty `tools` list asks for text only. `temperature` None keeps the
    server's default (1.0 on central).

    Errors are raised as `openai` exceptions, like stream_chat.
    """
    resp = await get_client().chat.completions.create(
        model="default",
        messages=messages,
        tools=tools or None,
        max_tokens=max_tokens,
        temperature=temperature,
        extra_body={"chat_template_kwargs": {"enable_thinking": think}},
    )
    choice = resp.choices[0]
    text = choice.message.content or ""
    thinking = getattr(choice.message, "reasoning_content", None) or ""
    calls = [
        ModelCall(id=c.id, name=c.function.name, arguments=c.function.arguments or "{}")
        for c in (choice.message.tool_calls or [])
    ]
    message: dict = {"role": "assistant", "content": text}
    if calls:
        message["tool_calls"] = [
            {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": c.arguments}} for c in calls
        ]
    return ToolTurn(
        text=text,
        calls=calls,
        message=message,
        truncated=choice.finish_reason == "length",
        timings=getattr(resp, "timings", None),
        thinking=thinking,
    )


async def count_prompt(messages: list[dict], think: bool) -> int:
    """How many tokens these messages take in the context window as a chat request.

    Exact, not an estimate: the messages are rendered through the loaded model's
    chat template (/apply-template, the same rendering /v1/chat/completions does,
    template tokens included) and the result is tokenized (/tokenize). `think`
    must match the request's: Qwen's template renders the two modes differently.
    Checked against llama-server's own prompt_n on Oct 18, 2026: identical.

    Images: /apply-template renders each as a random text marker, which
    tokenizes to ~30 junk tokens. So image parts are taken out, the text counted
    as above, and each image added by its size (vision.image_tokens, measured
    exact against prompt_n, docs/specs/"Image Chat.md" §2.1).

    Errors are raised as httpx exceptions — the caller decides what a failed
    count means.
    """
    text_only, image_tokens = _without_images(messages)
    http = _get_http()
    resp = await http.post(
        "/apply-template",
        json={"messages": text_only, "chat_template_kwargs": {"enable_thinking": think}},
        timeout=10.0,
    )
    resp.raise_for_status()
    resp = await http.post("/tokenize", json={"content": resp.json()["prompt"]}, timeout=10.0)
    resp.raise_for_status()
    return len(resp.json()["tokens"]) + image_tokens


def _without_images(messages: list[dict]) -> tuple[list[dict], int]:
    """The messages with image parts taken out, each content back to plain
    text, and the tokens those images take."""
    tokens = 0
    text_only = []
    for message in messages:
        content = message["content"]
        if isinstance(content, list):
            texts = []
            for part in content:
                if part.get("type") == "image_url":
                    tokens += vision.image_tokens_for(part["image_url"]["url"])
                else:
                    texts.append(part.get("text", ""))
            # The parts' texts are rendered back to back, with nothing between.
            message = {**message, "content": "".join(texts)}
        text_only.append(message)
    return text_only, tokens


async def count_text(text: str) -> int:
    """Tokens in a bare string, without any chat-template tokens around it. For
    sizing individual messages; a whole prompt is counted with count_prompt.

    Errors are raised as httpx exceptions, like count_prompt.
    """
    resp = await _get_http().post("/tokenize", json={"content": text}, timeout=10.0)
    resp.raise_for_status()
    return len(resp.json()["tokens"])


def _done_event(
    start: float,
    ttft_ms: int | None,
    finish_reason: str | None,
    timings: dict | None,
    ctx_max: int | None,
) -> DoneEvent:
    event: DoneEvent = {"type": "done", "total_ms": _ms_since(start)}
    if finish_reason:
        event["finish_reason"] = finish_reason
    if ttft_ms is not None:
        event["ttft_ms"] = ttft_ms
    if ctx_max:
        event["ctx_max"] = ctx_max
    if timings:
        # prompt_n only counts tokens processed this request; cache_n is the part
        # of the prompt reused from the previous request. Together with the reply
        # they're everything currently occupying the context window.
        event["ctx_used"] = (
            timings.get("cache_n", 0) + timings.get("prompt_n", 0) + timings.get("predicted_n", 0)
        )
        event["prompt_tokens"] = timings.get("prompt_n", 0)
        event["prompt_per_sec"] = round(timings.get("prompt_per_second", 0.0), 1)
        event["gen_tokens"] = timings.get("predicted_n", 0)
        event["gen_per_sec"] = round(timings.get("predicted_per_second", 0.0), 1)
    return event


async def _get_props() -> dict | None:
    """llama-server's /props, or None if unavailable.

    Fetched per call rather than cached: it's a few ms over the tailnet, and it
    stays correct when llama-server is restarted with a different model or -c
    during tuning.
    """
    try:
        resp = await _get_http().get("/props", timeout=5.0)
        resp.raise_for_status()
        return resp.json()
    except (httpx.HTTPError, ValueError):
        return None


def _parse_context_size(props: dict | None) -> int | None:
    return (props or {}).get("default_generation_settings", {}).get("n_ctx")


def _parse_model_name(props: dict | None) -> str | None:
    if not props:
        return None
    # model_alias is set by --alias; otherwise fall back to the GGUF filename.
    path = props.get("model_alias") or props.get("model_path")
    if not path:
        return None
    return path.replace("\\", "/").rsplit("/", 1)[-1].removesuffix(".gguf")


async def get_context_size() -> int | None:
    """The server's context window (-c). None if unavailable — the stats are
    nice-to-have, never a failure."""
    return _parse_context_size(await _get_props())


async def get_model_name() -> str | None:
    """The loaded model's name, e.g. "Qwen3.6-35B-A3B-UD-Q4_K_M". None if unavailable."""
    return _parse_model_name(await _get_props())


async def get_model_info() -> tuple[str | None, int | None]:
    """The loaded model's name and context window from a single /props fetch."""
    props = await _get_props()
    return _parse_model_name(props), _parse_context_size(props)


async def check_health() -> str:
    """'ok' if llama-server answers /props with our key, otherwise a short reason.

    /props, not /health: /health answers without a key, so it can't tell a wrong
    LLM_API_KEY from a right one.
    """
    try:
        resp = await _get_http().get("/props", timeout=5.0)
    except httpx.HTTPError as exc:
        return f"unreachable: {type(exc).__name__}"
    if resp.status_code == 401:
        return "rejected: LLM_API_KEY doesn't match central"
    # llama-server returns 503 while the model is still loading.
    return "ok" if resp.status_code == 200 else f"HTTP {resp.status_code}"


def _ms_since(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)
