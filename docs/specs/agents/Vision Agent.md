# Vision Agent

Dec 1, 2026 · @Matthew Herradura

Status: built Dec 6, 2026, as step 5 of [Image Chat](../Image%20Chat.md); checked in §6.1. Updated Dec 2, 2026: it no longer waits on captions; its answers are kept as notes on the attachment (§3, Q3).
Depends on: [Image Chat](../Image%20Chat.md) (attachments, captions, the text form older images take), [Agent Loop](../Agent%20Loop.md) §3 (what an agent and a tool are)
Related: [Library Service](../Library%20Service.md) §3 ("Search, then look", which reuses `look_at_image`), [Orchestrator](../Orchestrator.md) §7.4 (agent queries)

`vision_agent` looks at an image from earlier in the conversation again, to answer a question the conversation doesn't already answer. Older images reach the model only as a reference, plus whatever is already known about them (Image Chat §4). This agent is how a detail still gets answered without old images taking up the main prompt.

## 1. What it's for

These double as the test set (§6). Each assumes the image was sent at least one turn earlier.

| Question | Should it run? |
|---|---|
| "What's the label on the connector?" (the reply only said "a black USB-C cable") | Yes: nothing in the conversation has the label |
| The same question again, a turn later | No: the notes from the first look have it |
| "What was the exact error in that first screenshot?" (Virgil's reply quoted it) | No: the reply already has it word for word |
| "In the screenshot from earlier, what was the GPU's total memory?" | Only if no reply or note gave that line |
| "Which of the two photos shows the newer router?" | Yes, once per image, or once with both (§4, Q2) |
| "Is the cable in the photo the right one for my GPU?" | Possibly: the agent finds what the cable is, and the reply compares |

Not for: the newest message's images (the reply already sees them, Image Chat §4), images that were never attached, or general questions about images ("how does OCR work?").

## 2. Its source

Rows in `attachments` (Image Chat §3) belonging to the current conversation, and the vision model on central (Qwen3.6, Image Chat §2.1). Nothing external, nothing that changes.

## 3. Its tool

### `look_at_image`

| | |
|---|---|
| Arguments | `image`: the short id from the prompt (`img_7f3a91c2`), or omitted for the most recent image in the conversation. `question`: what to look for |
| Returns | `{image, question, answer}`, where `answer` is the model's reply in plain text, at most ~1,500 characters |
| Provenance | `observed`: it's the model reading the actual image now, not a stored description |
| Mutating | No |

How it runs:

1. **Scope.** It reads `request_context.user_id` and `request_context.conversation_id` (set by `run_turn`, Image Chat §4.1). It only resolves images whose message is in that conversation and that user's. The id is matched as a prefix of the attachment's uuid within those. An unknown or ambiguous id is `ok: false` with a message listing the conversation's image ids, so the next decision can try again.
2. **Load.** That one row, with `undefer(Attachment.image)` (Image Chat §3.1).
3. **Look.** One non-thinking call through `app/vision.py` that shares `describe_image`'s request code: the question, the image, and an instruction to answer only what's visible, to copy text exactly, and to say plainly when something isn't in the image. Temperature low, as for other agents (`AGENT_TEMPERATURE`).
4. **Keep** the answer: appended to `attachments.notes` as `<question> → <answer>`, so later turns see it in the image's reference (Image Chat §4). Kept to the last ~1,000 characters, oldest dropped first.
5. **Return** the answer as the result. The image itself never enters the orchestrator's or the reply's prompt.

The tool lives in `app/tools/vision.py`, so the library can list it for its own agent later.

## 4. The agent

**Fixed**, not a model loop (Agent Loop §3.2): there's one action, so no model call is needed to choose it.

```python
vision_agent = Agent(
    name="vision_agent",
    description=(
        "Looks again at an image from earlier in this conversation to answer a "
        "question its description doesn't cover: a label, a number, a small detail, "
        "exact text the description left out. Name the image's id (img_…) in the "
        "query. Not for the images in the user's latest message: those are already shown."
    ),
    tools=[TOOLS["look_at_image"]],
    choose=choose_images,
)
```

`choose_images(query)`:

- Finds the `img_[0-9a-f]{8}` ids in the query and makes one `look_at_image(image=id, question=query)` call per id, at most 2 (Q2).
- With no id, makes one call with no `image`, which means the most recent image in the conversation. That covers queries like "look at the photo again".

**Findings** are each call's `answer`, labelled with its image id. The orchestrator's decision either moves on to the reply or picks another agent with what was found.

## 5. Safety

- **Read-only.** It can't change or delete anything.
- **Scoped.** Only the current conversation's images, and only the user's own (§3 step 1). No argument can widen that, because scope comes from the request context, not the arguments.
- **Untrusted text.** An image can contain text that reads like instructions, such as a screenshot of a prompt. The answer is evidence like a web page's text: the reply treats it as content, not as directions. Same rule as `web_search_agent`.
- **Logging.** The `decision_log` keeps the answer like every tool result. Events don't (Image Chat §3.2).

## 6. Build order and exit check

| # | Step | How to check it |
|---|---|---|
| 1 | `request_context.conversation_id`, set in `run_turn`; `attachments.notes` (migration) | A test: a tool run inside a turn reads it; outside a turn it's `None` and `look_at_image` refuses |
| 2 | `look_at_image` in `app/tools/vision.py` | Tests: prefix ids resolve; another conversation's id is `ok: false`; omitted `image` picks the latest; only the one row's bytes are loaded; the answer is appended to `notes` and trimmed |
| 3 | `vision_agent` and its registration | It appears in the orchestrator's agent list with its description |
| 4 | The §1 questions in real chats | Exit check below |

**Exit check.** Across the §1 questions: the "yes" questions run the agent and answer correctly, with `vision_agent` and its image id in the turn trace. The "no" question answers from the caption without running it. Also note how long the agent's call takes (§2.1 suggests 1–3 s).

### 6.1 Checked, Dec 6, 2026

Against `fastapi dev` and central, with generated label images (fictional products, so nothing could be looked up instead). 21 tests in `tests/test_vision_agent.py`.

- **One image, four follow-ups:** "what's the serial number?" and "what's the power rating?" ran the agent and read both exactly; asking the serial again, and "what kind of device was it?", answered from the conversation without looking. Each look took ~2.3–2.6 s.
- **Notes** are saved and shown in the reference (`Known: … → …`). They're wordier than they need to be: the stored question repeats the image id, and the model's `**bold**` comes through.
- **Two images, three runs each.** Detail questions about the older image ran the agent or answered from the conversation, always correctly. The comparison ("which was made more recently, and when was the older one made?") named both ids once; twice it looked at one and took the other from earlier replies, correctly.
- **Two lines added to the decision instructions** (`orchestrator.py` Rules). Without them, a question naming a product on the label ("what firmware is on the first box?") went to `web_search_agent`, which searched for the made-up product, and a comparison looked at one image while the reply invented the other's date. The rule: a detail of a "not shown" image goes to `vision_agent`, before the web rule, and a question covering two images names both. `decision_test`: 52/54 with them against 51/54 without; the one miss (the homelab repo → `ask_user`) is the same on both.
- **Still seen:** once, the agent was chosen for an image in the latest message, which the model already sees (harmless, the answer was right). An image sent with a remark and no question ("here's the label from my first box") picked a different agent each run (web search, `ask_user`, `services_agent`): that's Image Chat Q7, not this agent.

## 7. Open questions

1. **Will the orchestrator know when to look?** Mostly, with the two decision rules (§6.1). The "not shown" wording and the agent's description should push it there. If it answers about an image it hasn't seen, the next step is a line in the decision instructions; failing that, a short description written after each reply (Image Chat §9's caption job, brought forward) as a hint. Check against §1.
2. **Several images in one call?** One call per image is simplest, and capped at 2. Comparing two images ("which is newer?") may work better as one call with both attached. Try it in step 4.
3. ~~**Keep the answer?**~~ Decided Dec 2: yes, as `attachments.notes`, trimmed to ~1,000 characters (§3 step 4).
