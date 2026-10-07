# Backend Plan — Thin LLM Proxy

Sep 28, 2026 · @Matthew Herradura

Plan for the first backend pass: a small local FastAPI server that sits between the frontend and the homelab's llama-server. No database, no persistence, no frontend changes — the backend is built and tested on its own (curl), and the frontend is wired to it in a separate step after the code has been reviewed.

## Where things stand

- `llm` llama-server running on `central:8081` — see [LLM Server Baseline](../ops/LLM%20Server%20Baseline.md)
- `frontend/` — single Next.js page calling `/v1/chat/completions` directly; history lives in React state; the API key would be in the browser bundle
- No backend

## Shape

```
Mac / desktop                                 central (Tailscale 100.91.166.111)
┌──────────────────────────────┐             ┌───────────────────────────┐
│ browser → localhost:3000     │             │ llama-server  :8081       │
│        ↓  (wired later)      │   tailnet   │                           │
│ FastAPI → localhost:8000  ───┼────────────→│                           │
└──────────────────────────────┘             └───────────────────────────┘
```

The backend runs on the dev machine (`fastapi dev`, hot reload) and only talks to llama-server over Tailscale. It holds no state — the client still sends the full message history on each request, same as the frontend does today.

## Decisions for this pass

| Decision | Choice | Why |
|---|---|---|
| LLM client | `openai` SDK, `base_url=LLM_URL/v1` | Serving backend stays a config value (design doc) |
| Stream format out | NDJSON, one event per line: `thinking` / `token` / `done` / `error` | Simpler to parse than SSE; `agents`' protocol, trimmed |
| Where llama-server parsing lives | Backend (`llm.py`) | Clients stop needing to know llama-server's wire format |
| System prompt | Backend | Behavior lives server-side, not in the browser |
| Config | `pydantic-settings`, reads repo-root `.env.local` | Same file already templated in `.env.local.example` |
| State | None | No database this pass; history is whatever the client sends |

## Files

```
backend/
  requirements.txt      # fastapi[standard], openai, pydantic-settings
  app/
    main.py             # app, CORS for localhost:3000, mounts routers
    config.py           # LLM_URL, LLM_API_KEY from ../.env.local
    events.py           # token / thinking / done / error + emit()
    llm.py              # AsyncOpenAI; stream_chat(messages, think) → events
    api/
      chat.py           # POST /chat → NDJSON stream
      health.py         # GET /health
```

- [x] `config.py`: `LLM_URL`, `LLM_API_KEY`. Resolves `.env.local` relative to the repo root regardless of working directory
- [x] `events.py`: trimmed from `agents/backend/agents/events.py` — four event types, `emit()` → one JSON line
- [x] `llm.py`: the only file that talks to llama-server. `delta.content` → `token`, `delta.reasoning_content` → `thinking`, final chunk's `timings` + `finish_reason` → `done`. Thinking toggled per request via `chat_template_kwargs.enable_thinking`
- [x] `api/chat.py`: prepends the system prompt, streams events, converts connect errors / non-200 into an `error` event, logs TTFT (athena's pattern)
- [x] `api/health.py`: `{"llm": "ok" | "<error>"}` via llama-server `/health`
- [x] `main.py`: CORS allows `http://localhost:3000` so the frontend can call it once wired

## API

```
POST /chat  {messages: [{role, content}], think: bool}
→ {"type":"thinking","content":"..."}
  {"type":"token","content":"..."}
  {"type":"done","ctx_used":9812,"ctx_max":32768,"ttft_ms":210,"gen_tokens":412,
   "gen_per_sec":66.1,"prompt_tokens":38,"prompt_per_sec":2400,"finish_reason":"stop"}
  {"type":"error","message":"..."}

GET /health → {"llm": "ok"}
```

## Running

```
cd backend
python -m venv .venv
.venv/Scripts/activate          # Windows; source .venv/bin/activate on Mac
pip install -r requirements.txt
fastapi dev app/main.py         # → localhost:8000, docs at /docs
```

## Exit criteria

- `curl localhost:8000/health` → `{"llm":"ok"}`
- `curl -N -X POST localhost:8000/chat -H "Content-Type: application/json" -d '{"messages":[{"role":"user","content":"hi"}],"think":false}'` streams `token` lines then exactly one `done`
- Same with `"think": true` streams `thinking` lines before the `token` lines
- A conversation long enough to hit the context limit ends with `finish_reason: "length"` in `done`, not silently
- Pointing `LLM_URL` at an unreachable address yields an `error` event, not a hang or a 500
- The frontend is untouched and still works as before (direct to llama-server)

## Not in this pass

- ~~**Frontend wiring**~~ — done Sep 28, 2026: `fetch` points at `localhost:8000/chat`, NDJSON parser replaces SSE, `NEXT_PUBLIC_LLM_URL` / `NEXT_PUBLIC_LLM_API_KEY` dropped; the sidebar's model name comes from a new `GET /model`
- **Postgres + server-side history** — after that: Postgres on `central` (ParadeDB, own compose file, Tailscale-bound), then conversations/messages persisted so history survives refresh and syncs across machines
- **Decision object, `decision_log`, `orchestrator/`** — rest of Phase 1. `api/chat.py`'s call to `llm.stream_chat` is the seam that becomes `orchestrator.run()`
- Qdrant, embeddings, tools, auth, Docker deploy — later phases per the roadmap
