# Qwen4-35B-A3B vs Qwen3.6-35B-A3B on Virgil's workload

Run Dec 6, 2026 on central (RTX 5060 Ti 16 GB, 93 GB DDR5). Plan, hardware and window 1 tuning: [docs/ops/Qwen4 Evaluation.md](../../docs/ops/Qwen4%20Evaluation.md).

> **Update Dec 10: switched.** Window 3 (Dec 9–10) tested Qwen4 on the **Basalt** engine (NVFP4 pack). It is 3–6× faster than either llama.cpp model and scores at least as well. Virgil now runs it on :8081, so `LLM_URL` is unchanged, and Qwen3.6 on llama.cpp stays one command away. See [Window 3](#window-3-dec-910-basalt-and-llamacpp-tuning). The Dec 6 sections below are kept as they were.

## Window 3 (Dec 9–10): Basalt and llama.cpp tuning

**Decision: switch Virgil to Qwen4-35B-A3B on Basalt, thinking off.** Done Dec 10, 04:4x UTC. `low` for routing is a follow-up (it needs Virgil to send `reasoning_effort`).

### Setup
- **Basalt** v0.7.2 ([jesdga95/basalt](https://github.com/jesdga95/basalt), MIT).
  - Container built on central from tag `v0.7.2` (commit `c696074a`) with `BASALT_MODELS=qwen4exp;qwen35moe`. No system packages.
  - Pack `jesdga/Qwen4-35B-A3B-Basalt` → `Qwen4-35B-A3B-NVFP4.basalt`, revision `4fb875b2`, SHA-256 checked. It has the Dec 7 MTP weights and a DFlash 2 drafter.
  - Config: 64k context, `kv int8`, `ple-io ram`, `vision dynamic`, DFlash 2 drafter, alias `default`, `--api-key`.
- **llama.cpp:** build 13043 (`server-cuda13@sha256:9f64fc94…`, includes PR #33702). The Dec 7 MTP weights were grafted into shard 1 with Unsloth's `graft_mtp.py` (SHA-checked); the original is kept as `….gguf.pre-mtp-1207`.
- **Decision cap:** both Qwen4 runs used Virgil's current decision cap of **800** tokens (raised from 400 on Dec 6, commit `06e5f07`).

### Quality (single calls, same 212 cases, 3 runs)

| Model | Arm | All ok | Routing | Decision JSON | Tool calls parsed / args valid | Median s, decision / agent step |
|---|---|---|---|---|---|---|
| Qwen3.6 (llama.cpp, Dec 6) | off_t02 | 97% | 93% | 99% | 100% / 100% | 3.8 / 2.2 |
| Qwen4 llama.cpp b13043, cap 800 | off_t02 (decisions only, 300) | 94%\* | 95% | 100% | – | 4.3 / – |
| **Qwen4 Basalt** | **off_t02** | **98%** | 95% | 100% | 100% / 100% | **1.2 / 0.8** |
| **Qwen4 Basalt** | **low_t02** | **99%** | **99%** | 100% | 100% / 100% | 2.9 / 0.9 |

\* The 8 failures are network timeouts from the outage below. The 292 completed decisions had **0 cut off** at the 800 cap, so the cap fix works.

**Tool-call gate:** on the 14 hand cases, 5 of 5 expected calls were parsed, including parallel calls. No HTTP errors. The image case quoted the screenshot's error exactly.

### Live agent loops (Virgil's real loop and tools, 5 queries × 2 runs)

| | Web: finished | Web: median s | Crashes |
|---|---|---|---|
| Qwen3.6 off | 3 / 10 | 38 | 0 |
| Qwen4 llama.cpp off / low | 7 / 10 · 7 / 10 | 41 · 47 | 0 |
| **Qwen4 Basalt off / low** | 7 / 10 · 6 / 10 | **14 · 13** | 0 |

**GitHub loops.** Virgil's GitHub token was rejected (HTTP 401) during the window, so they were rerun on Dec 10 after the token was renewed. The rerun used Basalt as the live server on :8081 with Virgil's API key (`live.py q4p --agents github_agent`):

| | GitHub: finished | answered | median s | Crashes |
|---|---|---|---|---|
| Qwen3.6 off (Dec 6) | 8 / 10 | 5 | 9 | 0 |
| Qwen4 llama.cpp off / low | 6 / 10 · 7 / 10 | 4 · 5 | 15 · 13 | 0 |
| **Qwen4 Basalt off / low** | **8 / 10 · 8 / 10** | **6 · 6** | **6 · 4** | 0 |

The tool errors that remain also appeared on Dec 6 with the other models: a private repo the token can't see (`homelab-configs`), and a guessed `owner/owner` profile repo that doesn't exist.

### Speed (same prompts, 256 tokens decoded, median, cold)

| Server | Short decode | 14k TTFT | 14k decode | 30k TTFT | 30k decode | VRAM peak |
|---|---|---|---|---|---|---|
| Qwen3.6 llama.cpp (16k ctx) | 67.8 | 5.95 s | 62.9 | – | – | ~15 GB |
| Qwen4 llama.cpp v1.1.1 (Dec 6) | 57.7 | 9.52 s | 53.6 | 21.1 s | 49.5 | 14.6 GB |
| Qwen4 llama.cpp b13043, same settings | 58.4 | 9.51 s | 54.2 | 20.8 s | 49.8 | 14.6 GB |
| … `-ub 4096` | 58.4 | **7.28 s** | 54.0 | **16.0 s** | 49.8 | 15.3 GB |
| … `-ub 8192` | out of VRAM (2.9 GB compute buffer) | | | | | |
| … `--n-cpu-moe 21` | 59.1 | 9.11 s | 55.2 | 20.3 s | 50.5 | 15.1 GB |
| … `--n-cpu-moe 24` + `--moe-cache-mib 1024` | 44.0 | 9.50 s | 40.7 | 21.0 s | 39.1 | 14.7 GB |
| … MTP, `--n-cpu-moe 25`, n-max 2 | 70.2 | 10.3 s | 66.2 | 22.9 s | 65.8 | 14.7 GB |
| … MTP, `--n-cpu-moe 25`, n-max 3 | 78.8 | 10.3 s | 64.5 | 23.0 s | 58.5 | 14.7 GB |
| … MTP, `--n-cpu-moe 22`, `-c 32768`, n-max 3 | **90.0** | 9.69 s | **70.5** | 21.4 s | 61.5 | 15.2 GB |
| **Qwen4 Basalt, DFlash 2** | **361** | **1.45 s** | 151 | **3.02 s** | 163 | 15.1 GB |
| Qwen4 Basalt, MTP | 246 | 1.44 s | **245** | 3.05 s | 167 | 15.0 GB |

- **Measurement:** Basalt is measured on the client through `/v1/completions` (TTFT to the first token, decode over the tokens after it). llama.cpp uses its server timings, with TTFT on the client for both.
- **Drafting on Basalt:** the drafter makes decode vary from run to run (145–400 tok/s on DFlash 2).
- **llama.cpp MTP:** with the new weights, draft acceptance was 52–56% (mean accepted length ~2.6).

**Stability:** Basalt started 5 of 5 times in 15–19 s (3 deliberate cold starts). No errors in its logs.

### Virgil compatibility (checked against `app/llm.py` itself)
Basalt serves everything Virgil uses:
- `/props` (`n_ctx`, model), `/apply-template` and `/tokenize`, so prompt counting and B16's fitting work.
- `timings` in the stream.
- `chat_template_kwargs.enable_thinking` and `reasoning_budget_tokens`.
- `json_schema` (grammar-enforced).
- Tools, with a second round after the result is sent back.

No code change was needed.

### How it's run (on central)
- `~/homelab/basalt-qwen4/`: compose file (port `100.91.166.111:8081`, `restart: unless-stopped`), `data/dflash2.json` and `data/mtp.json`, and `.env` (chmod 600) with Virgil's `LLM_API_KEY`.
- `~/bin/llm-switch basalt|qwen36|status`:
  - Runs a GPU check first, then stops the other server and the Qwen4 test server.
  - Starts the target and waits for a real chat reply.
  - Rolls back if the target doesn't answer in 5 minutes.
  - The first switch took 16 s.
- Qwen3.6's compose file and model are untouched. A container stopped by hand stays down after a reboot, so the last server switched to is the one that comes back.

### Risks and follow-ups
- **Maturity.** Basalt is about 2 months old, mostly one developer, with frequent releases and 339 open issues. Watch it for a few days of real use; `llm-switch qwen36` is the way back.
- **GitHub token** renewed Dec 10; GitHub loops rerun (above). It still cannot see `homelab-configs`.
- **Routing at `low`:** 99% vs 95%, at 2.9 s vs 1.2 s per decision. It needs Virgil to send `reasoning_effort`.
- **Pin and update Basalt deliberately.** Rebuild at a new tag and re-check the pack SHA. Keep `basalt:v0.7.2` until a new build passes the gate.
- **Model name:** the UI shows `default` (Basalt reports the alias). Cosmetic.
- **Outage during the window:** the dev Mac slept (lid closed) and the window paused for ~21 h with Qwen4 holding the GPU, so Virgil was down. Move windows to central (docs/ops/Scheduled Evals.md).

## Recommendation (Dec 6): wait

Qwen4 routes at least as well as Qwen3.6, but switching today would make Virgil worse:

1. **About 11% of Qwen4's decisions get cut off as-is.** With thinking off, 32 of 299 decisions hit Virgil's 400-token `MAX_TOKENS` cap and return broken JSON. All 32 come from real turns, and 23 of them from the 101 later-round decisions. Qwen3.6 hits the cap 2 times. Qwen4 isn't looping: it writes longer `query` fields for the agents. Raising the cap would fix this, but that's a code change.
2. **It's slower on this card.** Decode is 15% slower (57.7 vs 67.8 tok/s). Cold prefill of a 14k prompt runs at 39% lower throughput (1,491 vs 2,430 tok/s), so the first token takes about 60% longer (9.5 s vs 6.0 s). The model doesn't fit in 16 GB, so 22 layers of experts are read from system RAM, and MTP, its main speed feature, doesn't fit next to them.
3. **Thinking at `low` is the best on quality but costs time.** It scores 98% on all checks, 98% on routing and almost never gets cut off. But the median decision takes 9.5 s, against 3.8 s on Qwen3.6 today.

**Switch when:** decision `MAX_TOKENS` is raised to about 800 (or the prompt asks for shorter queries), and a later window shows speed improving with `-ub 4096`/`8192` plus a llama.cpp build that has PR #33702 (MTP prefill). If prefill gets close to Qwen3.6, Qwen4 with thinking off is the better router. Keep Q4 (UD-Q4_K_XL): larger quants would push more experts into RAM.

**Caveats:**
- The routing labels for real turns (`LABELS` in `build_cases.py`) were written by Claude and reviewed Dec 6. Two changed: `real-351` and `real-355`, follow-ups in a conversation that asked for GitHub research, now also accept `github_agent`. All tables here are rescored.
- The live-loop sample is 5 queries per agent, run twice each.

## Launch command (final)

Compose project `~/homelab/llama-server-qwen4/` on central. Image `ghcr.io/ggml-org/llama.cpp:server-cuda13-v1.1.1` (build 12977). Port `100.91.166.111:8085`. No restart policy: it only runs during test windows.

```
-m /models/UD-Q4_K_XL/Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf
--mmproj /models/mmproj-F16.gguf --no-mmproj-offload
-ot per_layer_token_embd=CPU -ngl 99 --n-cpu-moe 22
-c 65536 -np 1 -fa on -ctk q8_0 -ctv q8_0 -b 2048 -ub 2048 -t 8
--jinja --host 0.0.0.0 --port 8085
```

All flags exist in `--help` on v1.1.1. Changes from the starting command:

| Flag | Change | Why |
|---|---|---|
| `--ple` | Dropped | Shard 2 (the n-gram table) sits next to shard 1 and loads on its own |
| `--load-mode mmap` | Dropped | Already the default |
| `--lazy-mode on` | Left at the default `auto` | `auto` already applies to the table. `off` measured the same speed |
| `--spec-type draft-mtp` | Off | At `--n-cpu-moe 22` it ran out of VRAM on the first request. At 25 it fit but was no faster and 10% slower at prefill |
| `-c 262144 -np 2` | `-c 65536 -np 1` | Virgil uses 1 slot. 64k leaves room for experts |
| `--moe-cache-*` | Not used | Not tested yet |

## Resources

| | Qwen4 (Q4) |
|---|---|
| VRAM | 14,360 MiB idle, 14,634 MiB after the eval, 14,618 MiB peak at 30k (window 1). Qwen3.6 uses ~15 GB alone, so only one model fits at a time |
| RAM | Process RSS ~34 GB, nearly all mmapped file pages; ~87 GB stayed available |
| Disk | 35 GB in `/mnt/data/models/qwen4` (shard 1 24.7 GB, n-gram table 11.5 GB, mmproj 0.9 GB) |
| Load | ~10 s |

## Speed

Same prompt text for both models, 256 tokens decoded (`ignore_eos`), median of 3. TTFT is measured on the client. Cold = new prefix, warm = same prompt again. Qwen3.6 runs at 16k context, so it has no 30k row.

| Prompt | Tokens | TTFT Qwen3.6 | TTFT Qwen4 | Prefill Qwen3.6 | Prefill Qwen4 | Decode Qwen3.6 | Decode Qwen4 |
|---|---|---|---|---|---|---|---|
| Short, cold | 550 | 0.92 s | 0.92 s | 653 tok/s | 615 tok/s | **67.8** | 57.7 |
| Short, warm | 550 | 0.08 s | 0.08 s | | | 67.8 | 57.5 |
| 14k, cold | 14,046 | **5.95 s** | 9.52 s | **2,430 tok/s** | 1,491 tok/s | **62.9** | 53.6 |
| 14k, warm | 14,046 | 0.10 s | 0.09 s | | | 62.9 | 53.5 |
| 30k, cold | 30,044 | – | 21.1 s | – | 1,435 tok/s | – | 49.5 |
| 30k, warm | 30,044 | – | 0.09 s | | | – | 49.4 |

Qwen4's settings: MTP off (it doesn't fit, see above) and `-ub 2048` (Qwen3.6 runs 8192). The large `-ub` probably explains much of Qwen3.6's prefill lead, because llama.cpp copies the CPU-side experts to the GPU once per ubatch. Not tested yet.

## Eval: single calls

212 frozen cases, 3 runs each:

| Kind | Cases | Source |
|---|---|---|
| Real orchestrator decisions | 78 | Rebuilt from real turns |
| Routing set | 18 | `decision_test.py` |
| Real agent steps | 102 | |
| Hand-written | 14 | |

The `off_t02` and `low_t02` arms ran every case. The card arms ran a subset (see below). 3,000 calls in all.

| Model | Arm | Calls | Decision JSON valid | Routing | Tool call parsed | Args valid | Agent step ok | All ok | Median s, decision | Median s, agent step | Median thinking tokens |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Qwen3.6 | **off_t02 (Virgil today)** | 636 | 99% | 93% | 100% | 100% | 98% | **97%** | **3.8** | 2.2 | 0 |
| Qwen4 | off_t02 | 636 | 89% | 96% | 100% | 100% | 98% | 93% | 4.5 | 2.1 | 0 |
| Qwen4 | **low_t02** | 636 | **100%** | **98%** | 100% | 100% | 98% | **98%** | 9.5 | 2.5 | 34 |
| Qwen3.6 | think_card | 228 | 84% | 96% | 100% | 100% | 71%\* | 80% | 15.9 | 2.4 | 682 |
| Qwen4 | think_card (`high`) | 228 | 99% | 96% | 100% | 100% | 71%\* | 93% | 7.4 | 2.3 | 96 |
| Qwen4 | low_card | 228 | 100% | 97% | 100% | 100% | 76%\* | 96% | 5.9 | 2.0 | 44 |
| Qwen3.6 | off_card | 96 | 100% | 92% | 100% | 100% | 71%\* | 89% | 2.9 | 1.9 | 0 |
| Qwen3.6 | off_card_p0 | 96 | 100% | 91% | 100% | 100% | 71%\* | 88% | 2.9 | 1.8 | 0 |
| Qwen4 | off_card | 96 | 100% | 97% | 100% | 100% | 67%\* | 91% | 2.4 | 1.7 | 0 |
| Qwen4 | off_card_p0 | 96 | 100% | 100% | 100% | 100% | 86%\* | 97% | 2.2 | 1.8 | 0 |

Arms: `off` = thinking off; `low` / `high` = Qwen4 `reasoning_effort`; `t02` = temperature 0.2 (what Virgil sends); `card` = the model card's sampling. Thinking arms get 4,096 extra tokens.

\* The card arms ran only part of the set:
- `think_card` and `low_card`: first-round real decisions (44 of the 78), routing and hand cases. No later rounds, which is where most of Qwen4's cut-offs happen.
- `off_card` and `off_card_p0`: routing and hand cases only.

So their "agent step ok" covers just the 7 hand-written agent cases. Two of those fail on both models in every arm (see below). Compare agent steps on the `t02` rows.

**Routing by source:**

| Model | Arm | Real turns | Later rounds | Routing set | Hand |
|---|---|---|---|---|---|
| Qwen3.6 | off_t02 | 91% | 100% | 93% | 100% |
| Qwen4 | off_t02 | 94% | 100% | 100% | 100% |
| Qwen4 | low_t02 | 97% | 100% | 100% | 100% |

**Flakiness** (cases whose result changed between the 3 runs):

| Model | Arm | Flaky cases |
|---|---|---|
| Qwen3.6 | off_t02 | 27 / 212 |
| Qwen4 | off_t02 | 42 / 212 |
| Qwen4 | low_t02 | 33 / 212 |

Most of Qwen4's extra flaky cases come from the token cap: a long decision gets cut off on some runs and not others.

## Eval: live agent loops

Virgil's own `run_agent` loop with its real tools (GitHub API, SearXNG, page fetch). Nothing was written to the database. 5 real queries per agent, 2 runs each, so 20 runs per arm. "Finished" means the agent returned findings within its step limit.

| Model | Arm | GitHub finished | Web finished | Median s, GitHub | Median s, web | Median tool calls, web | Crashes |
|---|---|---|---|---|---|---|---|
| Qwen3.6 | off_t02 | 8 / 10 | 3 / 10 | 9 | 38 | 11 | 0 |
| Qwen4 | off_t02 | 6 / 10 | 7 / 10 | 15 | 41 | 11 | 0 |
| Qwen4 | low_t02 | 7 / 10 | 7 / 10 | 13 | 47 | 8 | 0 |

Every unfinished run used all its steps. None crashed or sent a malformed call. Qwen4 finished noticeably more web research runs: it stops searching and writes findings, where Qwen3.6 keeps fetching. Tool errors (403/429 pages, one repo the token can't see) hit all arms alike.

## Failures

All raw outputs are in `data/runs-*.jsonl` and `data/failures.txt`, which are git-ignored. Raw outputs from real conversations are left out of this file because the repo is public.

| Failure | Qwen3.6 | Qwen4 | Raw output |
|---|---|---|---|
| Decision cut off at the token cap (`finish_reason: length`) | off_t02 2, think_card 32 | off_t02 32, low_t02 1, think_card 2 | Valid JSON up to the cap, then stops mid-string, mostly in `query`. No repetition |
| Thinking ran past 4,496 tokens (`routing-17` and others) | think_card 9 of the 32 above | – | `{"content": "", "tool_calls": [], "finish": "length"}`: all budget spent on thinking |
| Decision in a ```` ```json ```` fence (no grammar case) | think_card 2 | 0 | Valid JSON inside a code fence |
| Wrong route | off_t02 14, think_card 6, cards 11 | off_t02 7, low_t02 3, low_card 5, think_card 8, off_card 2 | 56 in all. Most common: `ask_user` where the label says answer (13), GitHub (9) or answer/web (8) |
| `hand-direct-web`: answer from the snippet given | 12 / 12 | 18 / 18 | Both call `fetch_page` or `web_search` again instead of answering. Arguably fine; the case may be too strict |
| `hand-multi-3`: cite as `[[path:line]]` | 12 / 12 | 18 / 18 | Both answer correctly (`MAX_DECISIONS` … line 48 … **3**) but without the `[[…]]` citation |
| `hand-multi-2`: read the file after a search hit | 0 / 12 | 14 / 18 | Qwen4 repeats `search_code` instead of calling `get_file` |
| HTTP read timeout (240 s) | 0 | 2 | Not the model: the dev Mac went to sleep mid-run (gaps of 1,841 s and 328 s). Fixed with `caffeinate` in `window_q4.sh` |

Leaked tool-call markup in content: 0 on both. Tool-call arguments failing their schema: 0 on both.

## Follow-ups (not done)

- Decision `MAX_TOKENS` raised from 400 to 800 in PR #4. Rerun Qwen4's decisions with the new cap in the next window.
- Next Qwen4 window: `-ub 4096`/`8192`, a llama.cpp build with #33702, `--moe-cache-mib`, and MTP at `-c 32768`.
- Easy model switching: an `llm-switch` script or llama-server router mode (`--models-preset`). Not decided.
- Blacklist `nvidia-` and `libnvidia-` in unattended-upgrades (driver incident, see spec §6.2a).
