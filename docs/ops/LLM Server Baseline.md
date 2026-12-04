# LLM Server Baseline

Sep 28, 2026 · @Matthew Herradura

State of the `llm` llama-server on `central` as first stood up, what it measured, what it can and can't do yet, and the recommended changes. Companion to [llama-server Tuning Tests](llama-server%20Tuning%20Tests.md) (the procedure) and the [Consolidated Design](../planning/Virgil%20Agentic%20Architecture%20%E2%80%94%20Consolidated%20Design.md)'s Model & Hardware Plan (the intent).

Numbers are marked **measured** or **estimate**. Estimates come from the model's architecture and file sizes, not this box — replace them with log values as they come in.

## Initial State

| | |
|---|---|
| Host | `central` (Linux), Tailscale `100.91.166.111` |
| GPU / RAM / CPU | RTX 5060 Ti 16 GB · 96 GB · Ryzen 7 7700X (8C/16T) |
| Image | `ghcr.io/ggml-org/llama.cpp:server-cuda13` (running build `b11206`) |
| Model | `unsloth/Qwen3.6-35B-A3B-GGUF:UD-Q4_K_M`, 22.1 GB file, pulled via `-hf` |
| Compose | `~/homelab/llama-server/docker-compose.yml`, port bound to the Tailscale IP |

```
-hf unsloth/Qwen3.6-35B-A3B-GGUF:UD-Q4_K_M
--host 0.0.0.0 --port 8081 --jinja
-ngl 99 --n-cpu-moe 20 -c 16384 -b 8192
```

Observed from the API (`/v1/models`, `/props`):

- `n_ctx` 16384, `total_slots` 1
- Capabilities include `multimodal` — the vision projector (mmproj) is loaded, since `-hf` pulls it by default
- **No API key enforced** — `/v1/chat/completions` answers unauthenticated to anything on the tailnet
- CORS allows browser origins (`localhost:3000` preflight passes), so the frontend can call it directly

## Measurements

| Metric | Value | Source |
|---|---|---|
| Generation | 64–68 tok/s | **measured** — built-in web UI, and an 853-token thinking reply at 67.7 tok/s |
| Prefill, cold 6.2k-token prompt | 2,498 tok/s (2.5 s) | **measured** |
| Prefill, same prefix warm | 6,205 tokens from cache, 63 ms | **measured** — prompt cache works without `--cache-reuse` |
| Prefill, tiny prompts | 69–180 tok/s | **measured** — per-request overhead, not meaningful |
| VRAM at idle | 15,014 / 16,311 MiB (llama-server 15,004) | **measured** — `nvidia-smi` |
| TTFT, short chat | ~130–260 ms | **measured** |

Generation beats the design doc's 35–50 tok/s estimate and matches the 5070 Ti community report (~65 tok/s). Q4_K_M (half the bytes per expert of Q8) plus `--n-cpu-moe 20` (the experts of the remaining layers held on GPU) is why.

### VRAM breakdown (estimate)

| Piece | Approx. |
|---|---|
| Routed experts, layers past the first 20 | ~9–10 GB |
| Backbone (attention, shared expert, embeddings) | ~2–2.5 GB |
| mmproj | ~0.6–0.9 GB |
| KV cache at 16k + compute buffers + CUDA overhead | ~1.5–2 GB |
| Experts in system RAM (first 20 layers) | ~10 GB, not VRAM |

Each layer's experts ≈ 0.5 GB at Q4_K_M, so each `--n-cpu-moe` step moves ~0.5 GB between VRAM and RAM. KV cache is small on this model — only ~1 in 4 layers is full attention (~0.3 GB at 16k f16, ~0.65 GB at 32k); the rest keep a fixed-size linear-attention state.

To replace the estimates: `docker compose logs llama-server | grep -iE "KV buffer|RS buffer|compute buffer|model buffer|mmproj"`

## Capability Checks

| Check | Result |
|---|---|
| Plain chat, streaming | ✅ SSE with `delta.content`; `timings` on the final chunk |
| Thinking toggle per request (`chat_template_kwargs.enable_thinking`) | ✅ Reasoning arrives separately as `delta.reasoning_content` |
| Tool call, thinking off (`get_service_status`, "Is immich running?") | ✅ `finish_reason: tool_calls`, args `{"service":"immich"}`, no stray content |
| **Thinking on + `response_format` JSON schema in the same call** | ✅ ~3.1k chars of reasoning, then valid schema-conforming JSON. This was the design doc's flagged risk for Phase 4 rounds 2+ |
| Thinking budget per request (`reasoning_budget_tokens`, `reasoning_budget_message`) | ✅ Oct 18, 2026, non-streaming: budget 200 cut the thinking mid-sentence (~700 chars vs ~2.8k unbudgeted), injected the message, and the answer still finished with `stop`. Server-wide default: `--reasoning-budget N`. Only thinking tokens count |
| Prompt larger than `n_ctx` | ✅ Refused, never truncated: "request (N tokens) exceeds the available context size" (from `server-context.cpp` at `b11206`, not tested live) |
| Long agent-shaped prompts, multi-step tool loops | ⬜ Not yet — needs the orchestrator |
| Reliability over many calls | ⬜ Not yet — single calls only so far |

**Implications for the design:** a thinking round produced ~850 tokens ≈ 13 s. At the round cap of 6, a worst-case all-thinking investigation is ~80 s before synthesis — supports keeping round 1 non-thinking (~2 s for a ~100-token JSON decision).

### Open issues

- A chat in the frontend stopped mid-conversation; cause unconfirmed. Most likely the 16k context filled. The frontend now shows context used (`ctx N / 16,384`) and flags `finish_reason: length`.

## Recommendations

Stay on Q4_K_M. Generation is already fast; what Virgil needs more of is context and prefill.

### Change now

```
-hf unsloth/Qwen3.6-35B-A3B-GGUF:UD-Q4_K_M
--host 0.0.0.0 --port 8081 --jinja
-ngl 99 --n-cpu-moe 20
-c 32768
-np 1 -fa on
-b 2048 -ub 1024
--api-key ${LLM_API_KEY}
```

`LLM_API_KEY` goes in a `.env` next to the compose file, and the same value in the repo-root `.env.local` on each dev machine (the backend's). Never in `frontend/.env.local` — `NEXT_PUBLIC_*` values are bundled into the browser.

| Change | VRAM (estimate) | Buys |
|---|---|---|
| ~~`--no-mmproj`~~ | 0 (kept loaded) | Dropped Dec 1, 2026: [Image Chat](../specs/Image%20Chat.md) needs vision, so the projector stays |
| `-c 16384` → `32768` | +~0.3 GB | 2× context; no speed cost until the context is actually filled |
| `-ub 512` (default) → `1024` | +~0.3–0.5 GB | faster prefill (`-b 8192` alone did little) |
| `-np 1` | 0 | already 1 slot; makes it explicit |
| `-fa on` | ~0 | likely already auto; required if KV is ever quantized |
| `--api-key` | 0 | closes unauthenticated access |
| **Net** | **≈ +0.6 to +0.8 GB** | 32k context + faster prefill. With mmproj kept this no longer nets out: expect to need `--n-cpu-moe 21` or `22` |

Minimum version if leaving the config mostly alone: `--api-key` and `-c 32768`.

After applying: check the log's buffer lines and `nvidia-smi`; target 0.5–1 GB free. If less, go to `--n-cpu-moe 21`.

### Tune later, in this order

Worth doing once the orchestrator sends real long prompts — results on synthetic prompts don't transfer well.

1. **`--n-cpu-moe` down** (19, 18, …) until load fails or the long prompt OOMs; back off one. On Linux expect an error, not a gradual slowdown.
2. **Prefill vs. experts** — try `-ub 2048` while giving back 1–2 expert layers; compare on real agent prompts.
3. **Speculative decoding** — off vs. ngram (near-zero VRAM, helps JSON/tool args) vs. MTP if the build supports it (costs VRAM that would otherwise hold experts). Check flags: `docker exec llama-server /app/llama-server --help | grep -iE "spec|mtp|draft|ngram"`
4. **Threads** — `-t 8` (physical cores) vs. default.

### Skip or defer

| Item | Why |
|---|---|
| Q8 model | Q4 already passed tool-call and thinking+schema checks; Q8 roughly doubles CPU-side expert bytes and would cost real generation speed. Revisit only if Phase 4 shows tool-call/JSON failures. |
| `-ctk/-ctv q8_0` | Saves ~0.15 GB at 16k, ~0.3 GB at 32k (estimate); small quality risk. Worth it at 64k+ or if one layer short. |
| `--cache-reuse 256` | Identical prefixes are already cached without it (measured). Only helps when the middle of a prompt changes. |
| `--fit` | Picks the split automatically — tune by hand instead. Check the log that it isn't adjusting anything during sweeps. |
| Server-side sampling defaults | Set per request: low temperature for decision calls, Qwen's recommended values for thinking. |
| `-t 16`, `-ub 4096`, `--n-cpu-moe 30` from community configs | Tuned to other hardware / too tight on 16 GB. |

### When Virgil moves onto the server

- Switch `-hf` → `-m /path/to/file.gguf` so an unsloth re-upload can't silently change the model.
- Pin the image to a build tag (currently `b11206`) instead of `server-cuda13`, so an update can't rename or drop a flag.

## Change Log

| Date | Change | VRAM after (MiB) | Gen tok/s | Notes |
|---|---|---|---|---|
| Sep 28, 2026 | Initial config (above) | 15,014 | 64–68 | Baseline |
| Dec 1, 2026 | No change. Checked: still the initial config (`n_ctx` 16384, build b11206), `/props` reports `vision: true` | — | — | `--no-mmproj` dropped from "Change now" for [Image Chat](../specs/Image%20Chat.md) |
