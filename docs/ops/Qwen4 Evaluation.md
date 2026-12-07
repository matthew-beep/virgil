# Qwen4 Evaluation

Dec 4, 2026 · @Matthew Herradura

Status: **evaluated Dec 6, 2026 — wait.** Qwen4 routes at least as well as Qwen3.6, but with thinking off 11% of its decisions hit the token cap, and its prefill is slower on this card. Results, switch criteria and follow-ups: [REPORT.md](../../evals/model_swap/REPORT.md). Virgil's default model stays Qwen3.6. Decision `MAX_TOKENS` was raised from 400 to 800 in PR #4; the next test window reruns Qwen4 with it (§10).
Related: [LLM Server Baseline](LLM%20Server%20Baseline.md) (the current server and why it's on Q4), [llama-server Tuning Tests](llama-server%20Tuning%20Tests.md) (the tuning procedure reused in §6), [Image Chat](../specs/Image%20Chat.md) §2.1 (image token counts), [Central Idle Freeze](Central%20Idle%20Freeze.md)

Numbers are marked **measured** or **estimate**, as in the Baseline. Estimates come from the model card and file sizes; §6 replaces them with log values.

## 1. Goal

Run Qwen4-35B-A3B next to the current Qwen3.6-35B-A3B on central, replay Virgil's real tool-calling workload against both, and decide one of three: **switch**, **wait** (for builds, template fixes or benchmarks), or **stay**. The output is `evals/model_swap/REPORT.md` (§8).

Out of scope: changing Virgil's default endpoint, changing the Qwen3.6 server or its compose project, and serving both models at once in production.

## 2. Rules

- The Qwen3.6 server (`~/homelab/llama-server/`, its compose file and its config) is not edited, restarted or removed. It's only **stopped and started**, during test windows (§5.3), each one agreed first.
- Ask first before: installing system packages, editing a compose file that's in use, deleting anything, each test window.
- Every flag is checked against `llama-server --help` on the build used. Flags from community posts that don't exist are dropped, not guessed at (§4.3).
- Models go on NVMe, never on the RAID (`/mnt/bulk`).
- Repo changes go on a new branch, never `main`.

## 3. The model

From the [Qwen card](https://huggingface.co/Qwen/Qwen4-35B-A3B) and the [Unsloth GGUF card](https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF):

| | Qwen3.6-35B-A3B (now) | Qwen4-35B-A3B |
|---|---|---|
| Parameters | 35B, 3B active | 35B, 3B active, **plus 20B n-gram embedding and 2B MTP** |
| Layers | 40 | 40: 10 × (3 × Gated DeltaNet → MoE, 1 × Qwen Sparse Attention → MoE) |
| Experts | | 256, 8 routed + 1 shared, intermediate 512 |
| Full attention | ~1 in 4 layers | Qwen Sparse Attention, 1 in 4 layers: 16 Q / 2 KV heads, dim 256, budget 2,048 tokens |
| Context | 262k | 1,048,576 native |
| Thinking control | `enable_thinking` | `reasoning_effort`: `xhigh`, `high` (default), `low`, `off`. `enable_thinking=false` still works and equals `off` |
| GGUF arch | `qwen35moe` | `qwen4exp` |

**The n-gram table ("engram", PLE).** `per_layer_token_embd.weight`, 128 × 160M values. It's looked up, not multiplied, so it can live in system RAM or on disk without slowing the GPU much. Every Unsloth quant is two files: **shard 2 holds only this table** (Q8_0 for Q6/Q8 quants, Q5_1 for Q5, IQ4_NL for Q4 and below). The files in `engram/` are the same tables at other precisions, for swapping, not an extra download.

**MTP** (multi-token prediction) is built into every quant. It's a speculative-decoding head, turned on with `--spec-type draft-mtp`; no separate draft model is needed. The `MTP/` file in the repo isn't needed.

**Sampling** (model card, same as Qwen3.6's):

| Mode | temp | top_p | top_k | min_p | presence |
|---|---|---|---|---|---|
| Thinking | 1.0 | 0.95 | 20 | 0 | 0 |
| Non-thinking | 0.7 | 0.8 | 20 | 0 | 1.5 |

The card warns presence_penalty can cause language mixing, so non-thinking is also tested at presence 0 (§7.2).

## 4. Software

### 4.1 llama.cpp build

The current server runs image `server-cuda13`, build **b11206**, which has no Qwen4 support. The new server uses a **separate pinned image**, so nothing about the current one changes:

```
ghcr.io/ggml-org/llama.cpp:server-cuda13-v1.1.1    # build 12977, commit 1579b0254
```

Pulled on central Dec 4, 2026. Chosen over a source build because central has no CUDA toolkit or cmake, and installing them needs system packages. What it contains, checked against the commit history:

| Feature | PR | In v1.1.1 |
|---|---|---|
| Qwen4 model (`qwen4exp`: Gated DeltaNet, Qwen Sparse Attention, gated residual, n-gram table, MTP head) | [#33626](https://github.com/ggml-org/llama.cpp/pull/33626), merged Dec 3 | ✅ |
| `--ple` / `--shard`: extra shard files from any path | [#31185](https://github.com/ggml-org/llama.cpp/pull/31185), merged Nov 9 | ✅ |
| CUDA sparse flash attention for Qwen4 | [#28770](https://github.com/ggml-org/llama.cpp/pull/28770) | ✅ |
| MTP `eh_proj` as one matmul (prefill with MTP on, ~2–3% faster) | [#33702](https://github.com/ggml-org/llama.cpp/pull/33702), merged Dec 5 | ❌ not in any published image yet. Speed only, same output |

### 4.2 Chat template

The GGUF embeds **Qwen's `tokenizer-compat` template**, the one the Qwen card says is "for backward compatibility only": the text is the same as the reference tokenizer's, but token ids can differ because Jinja can't mark control tokens. Unsloth's copy changes one line (past assistant turns render `<think>…</think>` inside the generation block instead of before it), and the rendered text is identical. **Unsloth has posted no template fixes**: the repo has its 3 release-day commits only (checked Dec 4).

What matters for Virgil:

- **Tool-call arguments must be a dict.** The template raises on anything else (`Unexpected argument types. Expected dict.`). Virgil sends past calls' `arguments` back as JSON strings (`app/llm.py`, `complete_with_tools`). llama.cpp is expected to parse them for templates that need objects. **First check in §6**, with a two-round tool call: if it fails, every agent with more than one round breaks.
- **Conflicting thinking settings raise.** `enable_thinking=false` with `reasoning_effort` other than `off` (or `true` with `off`) is an error. Virgil sends only `enable_thinking`; the eval sends one or the other, never both.
- **No anti-injection.** Message text can contain control tokens like `<|im_end|>` and be read as one. Same as Qwen3.6's template; noted, not tested.

### 4.3 Flags

Every flag from the starting command, checked against `--help` on v1.1.1:

| Flag | Exists | What it does on this build | Use |
|---|---|---|---|
| `--ple FILE` | ✅ | Alias for `--shard`: extra shard files, from any path | Not needed when shard 2 sits next to shard 1. Only to swap in a different table (§5.1) |
| `--load-mode mmap` | ✅ | `auto` (default) already means mmap | Leave out: no change |
| `--lazy-mode on` | ✅ | Reads rows of big tensors from disk on demand instead of keeping them in RAM. `auto` (default) = on for tensors over 4 GiB, which includes the table | Test `auto` vs `off` (§6) |
| `--moe-cache-*` | ✅ | `--moe-cache-mib N`: a GPU cache for experts kept on the CPU. `--moe-cache-cpu-share F`: share of cache misses computed on the CPU | Test against plain `--n-cpu-moe` (§6) |
| `-ot "per_layer_token_embd=CPU"` | ✅ | Keeps the n-gram table off the GPU | Keep |
| `--mmproj FILE`, `--no-mmproj-offload` | ✅ | Vision projector, kept on the CPU | Keep: saves ~0.9 GB VRAM. Check image prefill speed |
| `-ngl`, `--n-cpu-moe`, `-fa`, `-ctk/-ctv`, `-np`, `-b/-ub`, `-t`, `--jinja` | ✅ | As before | Keep, tuned in §6 |
| `--spec-type draft-mtp` | ✅ | MTP speculative decoding | Test on vs off. `draft-dflash2` is also listed: **not used** |

Sampling is left out of the server command: Virgil sends it per request.

## 5. Hardware

### 5.1 What central has

**Measured** Dec 4, 2026, with Qwen3.6 loaded and idle:

| | Total | Free / used |
|---|---|---|
| GPU, RTX 5060 Ti | 16,311 MiB | **15,268 MiB used** by Qwen3.6, ~1 GB free |
| RAM, DDR5 | 93 GB | 86 GB available (7 GB used) |
| CPU, Ryzen 7 7700X | 8C/16T | Qwen3.6 runs `-t 12` |
| `/mnt/data`, 4 TB NVMe | 3.7 TB | 3.5 TB free. Holds Docker's data root and the models |
| `/`, 1 TB NVMe | 100 GB LVM | 53 GB free |
| `/mnt/bulk`, 2 × 8 TB RAID 1 | | Not used for models |

Jellyfin isn't running (no container, no service) and isn't on the GPU.

### 5.2 Requirements per quant

**Estimates.** Shard 1 holds everything but the table; the experts are almost all of it, so each `--n-cpu-moe` step moves about shard 1 ÷ 40 between VRAM and RAM.

| Quant | Download (shard 1 + table + mmproj) | Experts per layer | Fits 14.5 GB VRAM at | RAM for CPU experts | Table |
|---|---|---|---|---|---|
| **UD-Q4_K_XL** | 24.7 + 11.5 + 0.9 = **37.1 GB** | ~0.55 GB | `--n-cpu-moe` ~22–26 | ~12–14 GB | IQ4_NL, on disk (lazy) or 11.5 GB RAM |
| UD-Q6_K_XL | 30.5 + 21.8 + 0.9 = 53.2 GB | ~0.7 GB | ~26–30 | ~19–21 GB | Q8_0, on disk or 21.8 GB RAM |
| UD-Q8_K_XL | 40.5 + 21.8 + 0.9 = **63.2 GB** | ~0.95 GB | ~30–34 | ~29–32 GB | Q8_0, on disk or 21.8 GB RAM |

VRAM besides experts (**estimate**): backbone and MTP head ~2.5–3.5 GB; compute buffers at `-ub 2048` ~1–2 GB; KV cache is small because only 10 of 40 layers have attention, with 2 KV heads: about 11 KB per token at q8_0, so **~0.35 GB at 32k, ~1.4 GB at 128k, ~2.9 GB at 262k**. The Gated DeltaNet layers keep a fixed state of ~60 MB per slot. `-c 262144 -np 2` from the starting command splits that context between 2 slots and costs ~3 GB of expert room; Virgil uses 16k today on 1 slot. Start at 64k, 1 slot.

**Speed (estimate).** Decode is bound by reading the active experts from RAM for the CPU layers. Q8 reads roughly twice the bytes of Q4 per token and keeps more layers on the CPU, so **Q8 decode is expected well below Qwen3.6's 64–68 tok/s** (measured, Baseline). Q4_K_XL is the like-for-like comparison with what runs today.

### 5.3 Both at once: no

Qwen3.6 alone leaves ~1 GB of VRAM, less than Qwen4's backbone. Running Qwen4 almost entirely on the CPU would fit but make its speed numbers meaningless. So Qwen4 runs in **test windows**:

1. Agree the window (Virgil chats, titles and agents fail while it's open).
2. `docker compose stop` in `~/homelab/llama-server/`. This stops the container; its config and model volume stay as they are.
3. `docker compose up -d` in `~/homelab/llama-server-qwen4/` (§6.1).
4. Test. The eval runs all of one model's requests, then the other's, so each loads once.
5. `docker compose down` in the Qwen4 project, then `docker compose start` in `~/homelab/llama-server/`. Check `/health` and the MCP's `get_service_health`.

## 6. Plan

### 6.0 Done

- [x] Phase 0 inventory: server, backend config, resources, test set (§5.1, §7.1)
- [x] SSH from the dev Mac to central as `matt` (key-based)
- [x] File list of `unsloth/Qwen4-35B-A3B-GGUF` (§3), template check (§4.2), PR check and image pull (§4.1), flag check (§4.3)
- [x] `/mnt/data/models/` created, owned by `matt`

### 6.1 Setup

- [x] **Quant: UD-Q4_K_XL** (decided Dec 4, 2026), like for like with Qwen3.6's Q4_K_M. Q8_K_XL only if Q4 shows tool-call or JSON failures.
- [x] Downloaded to `/mnt/data/models/qwen4/` Dec 4 in ~6 min, all three SHA-256 OK: shard 1, shard 2 (the IQ4_NL table) and `mmproj-F16.gguf`, 37.1 GB, from repo commit `85a5118`. `download.sh` there uses `wget -c` (resumable; rerun it to resume) and checks `SHA256SUMS`, taken from Hugging Face's LFS ids. Log: `download.log`.
- [ ] Compose project `~/homelab/llama-server-qwen4/docker-compose.yml`: the pinned image, `/mnt/data/models/qwen4` mounted read-only, port bound to the Tailscale IP, **no `restart:` policy** so it never comes up by itself after a reboot and takes the GPU from Qwen3.6.

### 6.2 Run and tune (one test window)

Starting command, flags fixed per §4.3:

```
llama-server
  -m /models/UD-Q4_K_XL/Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf
  --mmproj /models/mmproj-F16.gguf --no-mmproj-offload
  -ot "per_layer_token_embd=CPU"
  -ngl 99 --n-cpu-moe 24
  -c 65536 -np 1 -fa on -ctk q8_0 -ctv q8_0
  -b 2048 -ub 2048 -t 8
  --jinja --host 0.0.0.0 --port <port>
```

1. **Template check first**: a two-round tool call with string `arguments` in the history (§4.2). Stop here if it fails.
2. Buffer sizes from the log (`model buffer`, `KV buffer`, `compute buffer`) to replace §5.2's estimates.
3. `--n-cpu-moe` down until VRAM sits at ~14.5 GB with a long prompt in flight; back off one.
4. Speed: prefill and decode tok/s on ~500-token and ~30k-token prompts, cold and warm (warm = same prefix again).
5. Variants, one at a time, on the same prompts: MTP on (`--spec-type draft-mtp`) vs off; `--lazy-mode auto` vs `off` (RAM vs speed); `--moe-cache-mib` vs plain `--n-cpu-moe`; `-t 8` vs `-t 12`.
6. Image check: `prompt_n` for the two sizes measured for Qwen3.6 (1568×980 → 1,521, 1568×1568 → 2,403). `app/vision.py` assumes 32×32 patches; if Qwen4's encoder differs, Virgil's image token counts are wrong for it.

### 6.2a Window 1 results (Dec 5, 2026, 07:59–08:18 UTC)

**Measured.** Compose project `~/homelab/llama-server-qwen4/` (port 8085, no restart policy, `N_CPU_MOE` / `SPEC_TYPE` / `LAZY_MODE` / `THREADS` settable per run).

- **Template: passes.** A two-round tool call with round 1's `arguments` sent back as a JSON string (as `app/llm.py` does) rendered and answered correctly. llama.cpp converts the string for the template.
- **Image tokens: unchanged.** `prompt_n` for 1568×980, 1568×1568 and 800×600 images = 1,521, 2,403, 477, exactly what `app/vision.py` predicts. No code change needed.
- Loads in ~10 s (mmap; the table is read lazily). Block 40 (the MTP head) logs "unused tensor" warnings when MTP is off: expected.

| Config | VRAM idle / peak (MiB) | Short decode | 30k decode | 30k cold prefill |
|---|---|---|---|---|
| `--n-cpu-moe 24` | 13,362 / 13,620 | 57.2 | 48.9 | 1,393 tok/s (21.6 s) |
| **`--n-cpu-moe 22`** (chosen) | 14,360 / **14,618** | 58.9 | 50.1 | 1,457 tok/s |
| `--n-cpu-moe 21` | 14,856 / 15,114 | 60.0 | 50.9 | 1,491 tok/s |
| 22 + MTP (`draft-mtp`) | 15,812 idle | crashed on first request (VRAM) | | |
| 25 + MTP | 14,254 / 14,688 | 57.7–62.1 (acceptance 46–54%) | 46–47 (acceptance 36%) | 1,310 tok/s |
| 22, `--lazy-mode off` | 14,360 / 14,618 | 57.8 | 49.4 | 1,467 tok/s |
| 22, `-t 12` | 14,360 / 14,618 | 57.3 | 49.1 | 1,454 tok/s |

Short = ~550-token prompt, 256 tokens decoded (`ignore_eos`). Warm prefill hits the cache (4 new tokens) in every config. Process RSS ~34 GB, nearly all of it mmapped file pages, not allocations; ~87 GB stayed available.

**Chosen: `--n-cpu-moe 22`, MTP off, lazy mode and threads at defaults.** MTP needs ~1.5 GB of VRAM that otherwise holds 3 layers of experts, and at equal VRAM it's no faster and ~10% slower at prefill. Lazy off and 12 threads change nothing.

**Qwen3.6, same script** (live server, 16k context, so "long" = 14k): short decode **67.8**, 14k decode **63.0**, 14k cold prefill **2,437 tok/s**. Window 2 (Dec 6) measured both on the same prompts: Qwen4 14k cold 9.5 s TTFT (1,491 tok/s) vs Qwen3.6 6.0 s (2,430 tok/s); decode 53.6 vs 62.9. Full table in [REPORT.md](../../evals/model_swap/REPORT.md).

**Incident.** An unattended upgrade at 06:15 UTC Dec 5 moved the NVIDIA userspace from 595.99 to 595.112 while the 595.99 kernel module stayed loaded. The running Qwen3.6 was unaffected, but no new GPU container could start, so stopping Qwen3.6 to open this window left Virgil without a model until the modules were reloaded (`rmmod` / `modprobe`, no reboot) at ~08:05. **Before each window: check that a GPU container can start** (`nvidia-smi` without a mismatch error). Suggested: add `nvidia-` and `libnvidia-` to unattended-upgrades' `Package-Blacklist`.

### 6.3 Eval (one test window per model)

§7, then the report (§8). **Done Dec 6: results and recommendation (wait) in [REPORT.md](../../evals/model_swap/REPORT.md).**

- **Window 2** ran 06:44–10:53 UTC with no failed step. Qwen3.6 came back on its own, and its half finished at 12:37.
- **Mac sleep.** The dev Mac's 1-minute idle sleep paused the eval mid-window: two calls timed out after gaps of 1,841 s and 328 s, and earlier runs looked like hangs. `window_q4.sh` now re-runs itself under `caffeinate -i -s`.
- **Token cap.** With thinking off, Qwen4 writes longer decisions, and 32 of 299 (11%) hit Virgil's 400-token `MAX_TOKENS`, all from real turns (23 of the 101 later rounds). Raised to 800 in PR #4.

## 7. Eval

Script in `evals/model_swap/`, Python, run from the dev Mac against both endpoints in turn.

### 7.1 Test set

- **Real prompts, ~40–100.** `decision_log` has 1,268 rows across 109 jobs (Nov 4 – Dec 4), but it stores the model's **outputs**, not prompts. Prompts are rebuilt with the backend's own `build_prompt` from the 43 real user turns in `messages`; later rounds add the tool results recorded in `decision_log`. The logged decisions are kept as Qwen3.6's reference answers.
- **The 18 routing cases** in `app/scripts/decision_test.py`, with their expected agent.
- **~20 hand-written cases**: single tool call, multi-round tool call, parallel tool calls, a direct answer with no tool, strict JSON (`response_format` with the orchestrator's schema), one image.

### 7.2 Arms

Each case, each model, **3 runs**:

| Arm | Thinking | Sampling |
|---|---|---|
| Virgil as it is | off | temp 0.2, server defaults otherwise (`app/agents/orchestrator.py`, `base.py`) |
| Card, router-style | off (`reasoning_effort: off` / `enable_thinking: false`) | 0.7 / 0.8 / 20 / presence 1.5 |
| Card, router-style, no presence | off | 0.7 / 0.8 / 20 / presence 0 |
| Card, background-style | on (`high`) | 1.0 / 0.95 / 20 / presence 0 |
| Qwen4 only | `low` | 1.0 / 0.95 / 20 / presence 0 |

Qwen3.6 has no `low`, so that arm is Qwen4-only.

### 7.3 Scores

Per call: tool call parses; right tool (against the expected agent or the logged decision); arguments valid against the tool's schema; JSON valid against the schema (structured cases); rounds to finish (multi-round cases); latency, TTFT; prompt and completion tokens; thinking tokens. Every raw response is saved as JSONL, one line per call.

## 8. Report

`evals/model_swap/REPORT.md`, short:

- The final working launch command, and the flags that didn't exist or were changed (§4.3)
- VRAM, RAM and disk in use
- Speed table: prefill and decode, short and long, cold and warm, MTP on and off
- Side-by-side eval table per arm
- Every parse failure with its raw output
- Recommendation: **switch**, **wait** or **stay** (and which quant)

Then stop. Virgil's `LLM_URL` stays on the Qwen3.6 server.

## 9. Open questions

1. ~~**Quant.**~~ Decided Dec 4: UD-Q4_K_XL (§6.1).
2. ~~**Port.**~~ Decided Dec 4: **8085**. 8082 is Seafile, and the [Roadmap](../planning/Virgil%20Rebuild%20Roadmap.md) reserves 8083 for the `embed` llama-server.
3. ~~**Context.**~~ Decided Dec 4: **64k on 1 slot** (§5.2). Virgil runs 16k today.

## 10. Next test window

Agree it first, and check that a GPU container starts before stopping Qwen3.6 (§6.2a, Incident).

- Prefill: `-ub 4096` and `8192` (Qwen3.6 runs 8192; llama.cpp copies CPU-side experts to the GPU once per ubatch).
- An image with PR #33702 (MTP prefill), if one has been published; MTP at `-c 32768`.
- `--moe-cache-mib` against one more expert layer on the GPU.
- Rerun the decision cases, thinking off, with `MAX_TOKENS` at 800 and the routing labels reviewed.

## 11. Background: community evidence and rejected options

Collected Dec 3–6, 2026, before the eval, from r/Qwen_AI and r/LocalLLaMA setup posts and the [Family Hub Scoreboard](https://claude.ai/artifact/QoDe498tascc1vnSjKRk7f). Our measured row is added for comparison.

| Setup | Quant | Context | Decode | Prefill | Notes |
|---|---|---|---|---|---|
| **Central: RTX 5060 Ti 16GB, 93 GB DDR5 (measured)** | UD-Q4_K_XL | 64k | 57.7 t/s (49.5 at 30k) | ~1,490 t/s | `--n-cpu-moe 22`, MTP off, `-ub 2048` |
| RTX 3060 12GB, 16GB RAM | UD-IQ4_XS | 262k | ~44 t/s | ~780 t/s | `--n-cpu-moe 25`, q4_0 KV; same speed as Qwen3.6 at 150k |
| RTX 4070 Laptop 8GB, 16GB RAM | UD-IQ2_S + Q8_0 n-gram | 32k | 21.5 cold / 36–42 warm | ~626 t/s | `--moe-cache-cpu-share 0.90`; MTP slower |
| RTX 5080 16GB, 32GB DDR4 | UD-Q4_K_XL + Q8_0 n-gram | 131k | ~47 t/s (27 at 187k) | ~1,050 t/s | `-ncmoe 34`, `--moe-cache-mib 2048` (+4 t/s) |
| Family Hub agentic benchmark (M5 Macs) | Q8_0 / Q6 | – | 120–177 t/s (unified memory) | – | Q8 avg 94.75, Q6 avg 91 (Opus 5: 98); low effort; DFlash2 drafter worse (87) |

Not used:

| Option | Why not |
|---|---|
| AtomicChat "Uncensored" GGUF | Abliteration tends to hurt tool calling; its "99.7% quality" is general-text similarity, not tool use; loses the official-weight evidence; Virgil runs unattended agents |
| Mia-AiLab EXL3 16GB | Experts at ~2.67 bpw; tool-domain top-1 agreement only ~91–98%; no speed data; needs a non-llama.cpp engine; card says 35B, metadata 28B |
| ISTA-DASLab GSQ-RCO GGUF | 2.75–3.5 bpw for smaller rigs; evaluated on AIME/GPQA/LCB only, no tool calling; still offloads on 16 GB |
| Strata engine | Built for models that don't fit in VRAM + RAM; `--n-cpu-moe` + `--moe-cache-mib` cover the useful part here |
| DFlash2 drafter | 16% acceptance in Family Hub; slower and lower score than MTP |
| UD-Q8_K_XL | More experts in system RAM on 16 GB, so slower than Q4; Q4 showed no tool-call or JSON problems to fix |

## Aside: the Baseline is out of date

[LLM Server Baseline](LLM%20Server%20Baseline.md) lists the initial command. The compose file on central (read Dec 4) actually runs:

```
-hf unsloth/Qwen3.6-35B-A3B-GGUF:UD-Q4_K_M --host 0.0.0.0 --port 8081 --jinja
-ngl 99 --n-cpu-moe 20 -c 16384 -b 8192 -ub 8192 -np 1 -fa on
-ctk q8_0 -ctv q8_0 -t 12 --cache-reuse 256 --cache-ram 2048 --ctx-checkpoints 4
```

No `--api-key`. The container shows "unhealthy" because the image's built-in health check calls port 8080; the server is on 8081 and `/health` answers ok. Worth a Change Log row in the Baseline.
