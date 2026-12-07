# Qwen4-35B-A3B vs Qwen3.6-35B-A3B on Virgil's workload

Run Dec 6, 2026 on central (RTX 5060 Ti 16 GB, 93 GB DDR5). Plan, hardware and window 1 tuning: [docs/ops/Qwen4 Evaluation.md](../../docs/ops/Qwen4%20Evaluation.md). Virgil's `LLM_URL` is unchanged: it still points at Qwen3.6 on :8081.

## Recommendation: wait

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
