# Agent Personas

Dec 10, 2026 · @Matthew Herradura

Status: research and concept. Nothing is built. The mockup is a static HTML render, not app code.
Related: [Paper and Key](Paper%20and%20Key.md), [Agents](agents/README.md), [Orchestrator](Orchestrator.md), [Conversations and Chat](Conversations%20and%20Chat.md)

How other products give agents faces and personalities, and what a version that fits Virgil could look like.

![Agent personas concept](mockups/agent-personas-concept.png)

*Concept: Virgil's four expression states, a roster of specialist personas, and how they'd show up in a chat turn. Source: `mockups/agent-personas-concept.html` (render it with headless Chrome at 1600×960, scale 2). The chat text is made up to fill the layout. It doesn't describe a real incident.*

## 1. What others are doing

From quietest to most lifelike:

| Approach | Examples | How it works | Cost |
|---|---|---|---|
| **Ambient orb** | ChatGPT voice orb, Hume EVI, ElevenLabs, Microsoft **Mico** | A shader or SVG shape that pulses and changes colour with state or voice | Close to nothing |
| **2D vector face** | Duolingo, **Copilot Appearance** | **Rive** state machines: inputs like `isThinking`, `isSpeaking`, `sentiment` blend between poses | Tiny files, runs on the CPU |
| **Portrait swaps** | **SillyTavern** VN mode, character cards | 6–28 drawn emotion sprites per character. A small classifier or tag picks one for each reply | Static images |
| **Pixel office / desk pet** | **Pixel Agents**, Meowffice, AIOffice, **Clawd on Desk**, AI Town, **Stack-chan** (hardware) | Reads agent logs (e.g. Claude Code `.jsonl`) and animates sprites: typing, reading, a bubble when waiting for approval | Low |
| **Rigged 2.5D/3D** | **Open-LLM-VTuber** (Live2D), **AIRI** (Live2D + VRM), **TalkingHead** (Three.js), **Tolan**, Grok Companions | Live2D or VRM rigs driven by blendshapes, with lip sync from audio visemes | GPU in the browser |
| **Photoreal video** | **Tavus**, **HeyGen** LiveAvatar, **Simli**, **Anam**, Copilot Portraits | Cloud GPU renders a face and streams it over WebRTC | Roughly \$0.01–0.37 a minute, cloud only |

## 2. How it's wired

Two separate parts: **who the agent is** and **what moves its face**.

**Who it is.** Agent frameworks (OpenClaw, Hermes, SillyTavern) keep the persona apart from the task prompt, in a `SOUL.md`/`IDENTITY.md` or a character card: voice, temperament, what the agent likes and dislikes, its limits. With several agents, giving each one its own silhouette and colour makes it faster to see who did what than reading role labels.

**What moves the face.** Three ways, most reliable first:

1. **From what the agent is doing.** Map runtime events straight to states: idle, reading, calling a tool, waiting for approval, error, done. No extra tokens, no added latency, and it can't misreport what's happening. This is what the pixel-office tools do.
2. **Tags in the reply.** The model writes `[expr:skeptical]` while streaming. The client strips the tag and changes the face. This adds emotion but costs prompt space and depends on the model following the format.
3. **A classifier or visemes.** SillyTavern runs a small sentiment model on each reply to choose a portrait. Voice setups take a phoneme or viseme timeline from the TTS (`AA`, `PP`, `sil`) and move the mouth with it.

## 3. What's been learned (2025–2026)

- **Realism raises expectations.** A human-looking face makes users assume human judgement. When the agent gets something wrong, they lose more trust than they would with a stylised one. Small timing or gaze glitches also land in the uncanny valley.
- **Stylised characters wear better.** Tolan, Duolingo and the pixel offices avoid the uncanny valley and the over-attachment problems that companion apps like Dot ran into, and people still find them warm.
- **Characters that are always on screen get pulled back.** Microsoft moved Mico out of general Copilot Voice and into tutoring. xAI retired its 3D Companions. Faces stay when they **tell you something**: which of four agents is stuck, or pacing in a live voice or tutoring session.

## 4. A version that fits Virgil

Paper and Key says *calm by default; things move when something changes*, and Virgil runs locally. So: **an editorial line-art SVG rig driven by what the agent is doing (§2.1), with no streaming and no GPU.**

### 4.1 Virgil's states

| State | Face | Rim | Triggered by (SSE events in `backend/app/events.py`) |
|---|---|---|---|
| Idle | Lids lowered, still | none | No active turn |
| Thinking | Brow up, eyes looking up | `--slow` amber | `status`, `thinking`, `decision` |
| Working | Eyes down, focused | `--stage-agent` | `agent_decision`, `tool_call` |
| Needs you | Brows raised, looking at you | `--attention` | `error`, or a later approval prompt |

Replying uses the Idle face with the margin rule already in place. `token` events don't animate the face. Moving it per token would break "calm by default".

### 4.2 Specialist personas

Each agent in [Agents](agents/README.md) gets a silhouette, an archetype, and one line about its voice:

| Agent | Archetype | Mark | Voice |
|---|---|---|---|
| `github_agent` | The archivist | Wire glasses | Terse, diffs first, cites commits and line ranges |
| `web_search_agent` | The scout | Cap brim | Curious and skeptical, cross-checks sources |
| `vision_agent` | The observer | Viewfinder ring | Pays attention to detail |
| `observability_agent` | The watchkeeper | Pulse line on the collar | Measured and quiet |

The voice line could go into each agent's instructions. For a first version it's optional: findings are summarised by the orchestrator anyway.

### 4.3 Where they appear

- **Chat:** a small portrait on each specialist's finding row and on Virgil's reply, next to the margin rule. A presence strip at the top shows who took part in the turn.
- **Only during a turn.** Portraits show while a turn is running or on the turn they belong to. Nothing moves at rest.
- **A setting:** Portraits / Compact (dots only) / Text only, saved in `Appearance.tsx` like the other display choices.
- **Later:** the same states could drive the Home ring, Step away, or a "Needs you" toast.

### 4.4 Rules it has to keep

- **Blue means Virgil.** Only Virgil's portrait gets `--virgil`. Specialists use status colours or neutral line work.
- **Faces never replace text.** Status still shows as words and dots, so the portraits are purely decoration (`aria-hidden`), and the Text only setting loses nothing.
- **Reduced motion:** swap states without transitions.

## 5. Build order (if pursued)

1. `AgentFace` component: inline SVG, a `state` prop, four poses, CSS transitions. No dependencies.
2. Map the SSE events from the job stream to states (§4.1) in the chat view.
3. Specialist portraits on finding rows and the presence strip.
4. The display setting and reduced motion.
5. Optional: persona voice lines in agent instructions. Check they don't hurt answer quality on the [Qwen4 Evaluation](../ops/Qwen4%20Evaluation.md) prompts.

If hand-drawn SVG looks too stiff, try Rive next (a ~150 KB runtime and a `.riv` file per character). Its state machine fits §4.1 directly.

## 6. Open questions

- **Line art, or something else?** Other options are ASCII glyph faces (to match the koi pond in [Step Away Pond](Step%20Away%20Pond.md)), abstract marks with no faces, or Rive characters.
- **Should Virgil itself have a face, or only the specialists?** A face on the orchestrator is the most visible choice and the easiest to overdo.
- **Voice.** If Virgil ever talks, visemes (§2.3) are the next step, and TalkingHead or Live2D become relevant.
