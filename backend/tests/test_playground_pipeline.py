"""The Playground pipeline end to end, with a scripted model and the real build
and run checks (Node, esbuild and Playwright's Chromium from frontend/).
See app/agents/playground_pipeline.py."""

import asyncio
import shutil

import pytest

from app import llm
from app.agents import playground_pipeline as pp
from app.tools.workspace import RUN_SCRIPT

pytestmark = pytest.mark.skipif(
    not shutil.which("node") or not RUN_SCRIPT.exists(), reason="needs Node and the frontend's Playground scripts"
)

GOOD_APP = "export default function App() {\n  return <div className=\"p-4\">Hello</div>;\n}"
CRASHING_APP = "export default function App() {\n  return <div>{missing.value}</div>;\n}"


def _script(monkeypatch, replies):
    """Each model call gets the next reply: a str, or (text, "length") for a cut-off one."""
    calls = []
    queue = list(replies)

    async def fake_stream(messages, max_tokens, temperature=None, think=False):
        calls.append(messages)
        reply = queue.pop(0)
        text, reason = reply if isinstance(reply, tuple) else (reply, "stop")
        yield {"type": "text", "text": text}
        yield {"type": "finish", "reason": reason, "tokens": len(text) // 4}

    async def fake_ctx():
        return 32_768

    monkeypatch.setattr(llm, "stream_text", fake_stream)
    monkeypatch.setattr(llm, "get_context_size", fake_ctx)
    return calls


def _run(**kwargs):
    async def go():
        return [ev async for ev in pp.run_playground(**kwargs)]

    return asyncio.run(go())


def _done(events):
    assert events[-1]["type"] == "done"
    return events[-1]


def test_builds_runs_and_returns_bundle(monkeypatch):
    _script(monkeypatch, [f"A greeting.\n\n### App.tsx\n```tsx\n{GOOD_APP}\n```"])
    events = _run(prompt="say hello")
    done = _done(events)
    assert done["build_ok"] and done["run_ok"] and done["bundle"]
    assert done["repairs"] == 0
    assert [e["op"] for e in events if e["type"] == "step"] == ["generate", "write", "build", "run"]
    assert {"type": "summary", "text": "A greeting."} in events


def test_runtime_crash_is_repaired(monkeypatch):
    calls = _script(
        monkeypatch,
        [
            f"### App.tsx\n```tsx\n{CRASHING_APP}\n```",
            "It read an undefined variable.\n\n### App.tsx\n<<<<<<< SEARCH\n"
            "  return <div>{missing.value}</div>;\n=======\n  return <div>fixed</div>;\n>>>>>>> REPLACE",
        ],
    )
    done = _done(_run(prompt="x"))
    assert done["run_ok"] and done["repairs"] == 1
    assert "fixed" in done["files"]["App.tsx"]
    repair_prompt = calls[1][1]["content"]
    assert "missing is not defined" in repair_prompt and "### App.tsx" in repair_prompt


def test_prose_reply_gets_one_nudge(monkeypatch):
    calls = _script(
        monkeypatch, ["I can't use the CDN in this sandbox.", f"### App.tsx\n```tsx\n{GOOD_APP}\n```"]
    )
    done = _done(_run(prompt="use cdn.tailwindcss.com"))
    assert done["run_ok"]
    assert calls[1][-1]["content"] == pp.NUDGE_PROMPT


def test_cut_off_reply_is_continued(monkeypatch):
    first = "### App.tsx\n```tsx\nexport default function App() {\n  return <div className=\"p-4\">Hel"
    calls = _script(monkeypatch, [(first, "length"), "lo</div>;\n}\n```"])
    events = _run(prompt="x")
    done = _done(events)
    assert done["run_ok"]
    assert done["files"]["App.tsx"] == GOOD_APP
    assert calls[1][-1]["content"] == pp.CONTINUE_PROMPT
    assert "continue" in [e["op"] for e in events if e["type"] == "step"]


def test_failed_edit_asks_for_whole_file(monkeypatch):
    calls = _script(
        monkeypatch,
        [
            "### App.tsx\n<<<<<<< SEARCH\nnot in the file\n=======\nx\n>>>>>>> REPLACE",
            f"### App.tsx\n```tsx\n{GOOD_APP.replace('Hello', 'Hi')}\n```",
        ],
    )
    done = _done(_run(prompt="say hi", files={"App.tsx": GOOD_APP}))
    assert done["run_ok"] and "Hi" in done["files"]["App.tsx"]
    assert "Write the complete file instead" in calls[1][1]["content"]
    assert done["edited_lines"] == {"App.tsx": [2]}


def test_gives_up_after_max_repairs(monkeypatch):
    crash = f"### App.tsx\n```tsx\n{CRASHING_APP}\n```"
    _script(monkeypatch, [crash] * (1 + pp.MAX_REPAIRS))
    done = _done(_run(prompt="x"))
    assert not done["run_ok"] and done["bundle"] is None
    assert done["repairs"] == pp.MAX_REPAIRS
    assert "missing is not defined" in done["problem"]


def test_fix_error_goes_straight_to_repair(monkeypatch):
    calls = _script(monkeypatch, [f"### App.tsx\n```tsx\n{GOOD_APP}\n```"])
    done = _done(_run(prompt="", files={"App.tsx": CRASHING_APP}, fix_error="missing is not defined"))
    assert done["run_ok"] and done["repairs"] == 1
    assert "The live preview reported this error" in calls[0][1]["content"]


def test_switching_to_react_drops_old_html(monkeypatch):
    _script(
        monkeypatch,
        [
            "### index.html\n```html\n<html><head><script src=\"https://cdn.tailwindcss.com\"></script></head></html>\n```",
            f"### App.tsx\n```tsx\n{GOOD_APP}\n```",
        ],
    )
    events = _run(prompt="landing page with the tailwind cdn")
    done = _done(events)
    assert done["run_ok"] and set(done["files"]) == {"App.tsx"}
    assert any(e["type"] == "step" and e["op"] == "delete" and e["target"] == "index.html" for e in events)
