# llama-server Tuning Tests

Sep 28, 2026 · @Matthew Herradura

Goal: find out what is actually using the 15 GB of VRAM, then pick the `--n-cpu-moe` / context / cache settings that fit your needs. This is the procedure for the Phase 0 model benchmark in the [Rebuild Roadmap](../planning/Virgil%20Rebuild%20Roadmap.md).

Setup: RTX 5060 Ti 16 GB, `unsloth/Qwen3.6-35B-A3B-GGUF:UD-Q4_K_M`, llama.cpp `server-cuda13`, compose project at `~/homelab/llama-server`.

Baseline config (Test 0):

```
-hf unsloth/Qwen3.6-35B-A3B-GGUF:UD-Q4_K_M --host 0.0.0.0 --port 8081 --jinja
-ngl 99 --n-cpu-moe 20 -c 16384 -b 8192
```

---

## Ground rules

1. **Change one thing at a time**, and only from the previous known-good config.
2. **No `#` comments inside the `command: >` block.** The block is folded into one line, so a comment becomes literal arguments and breaks the server.
3. Use `docker compose up -d --force-recreate`, not `restart`.
4. Wait for `listening on http://0.0.0.0:8081` in the logs before benchmarking.
5. Run each benchmark **twice** and record the second run (first run may include warmup).
6. Make sure nothing else is using the GPU while testing.

## Helper: recreate and capture

```bash
cd ~/homelab/llama-server
docker compose up -d --force-recreate
docker compose logs -f llama-server   # Ctrl+C once you see "listening on"
```

Capture the memory breakdown after each load:

```bash
docker compose logs llama-server | grep -iE "KV buffer|compute buffer|model buffer|RS buffer|offloaded|flash"
nvidia-smi --query-gpu=memory.used,memory.total --format=csv
```

Install `jq` if missing: `sudo apt install jq`

## Helper: bench script

Save as `~/homelab/llama-server/bench.sh` and `chmod +x bench.sh`.

```bash
#!/usr/bin/env bash
# Usage: ./bench.sh [repeat_count_for_long_prompt]
URL=http://100.91.166.111:8081/v1/chat/completions
N=${1:-1000}   # ~10 tokens per repetition, so 1000 is roughly 10k prompt tokens

echo "== Generation speed (short prompt, 400 tokens out) =="
curl -s $URL -H 'Content-Type: application/json' -d '{
  "messages":[{"role":"user","content":"Explain how TCP congestion control works in detail."}],
  "max_tokens":400, "temperature":0, "cache_prompt":false
}' | jq '.timings | {prompt_n, prompt_per_second, predicted_n, predicted_per_second}'

echo "== Prefill speed (long prompt, 64 tokens out) =="
LONG=$(yes "The quick brown fox jumps over the lazy dog." | head -n "$N" | tr '\n' ' ')
jq -n --arg p "Summarize the repeated text in one sentence: $LONG" \
  '{messages:[{role:"user",content:$p}], max_tokens:64, temperature:0, cache_prompt:false}' \
| curl -s $URL -H 'Content-Type: application/json' -d @- \
| jq '.timings | {prompt_n, prompt_per_second, predicted_n, predicted_per_second}'

echo "== VRAM =="
nvidia-smi --query-gpu=memory.used,memory.total --format=csv,noheader
```

Key numbers: `predicted_per_second` (generation tok/s), `prompt_per_second` (prefill tok/s), VRAM used.

If the long prompt errors with a context-exceeded message, lower `N` (for example 500 for `-c 8192`).

---

## Test 0: Baseline

No changes. Run the log capture and `./bench.sh`.

Goal: see how the 15 GB splits between weights, KV cache, and compute buffers. This tells you which tests below matter.

Also watch VRAM while the long prompt runs: `watch -n 1 nvidia-smi` in another terminal. Compare idle vs peak.

## Test 1: Add flash attention and single slot

Add:

```
-fa on -np 1
```

Why: flash attention reduces compute buffer size and is needed for quantized KV cache. `-np 1` prevents context from being split across parallel slots. Recent builds may already default flash attention to auto, so check the log for a flash-attention line.

Compare against Test 0: VRAM, gen tok/s, prefill tok/s.

## Test 2: Quantized KV cache

Keep Test 1 flags, add:

```
-ctk q8_0 -ctv q8_0
```

Compare the `KV buffer` line in the log against Test 1. If the KV buffer was already small, expect little change. Note any drop in output quality on your usual prompts.

## Test 3: Batch sizes

Keep Test 2 flags. Change only batch settings:

| Run | Flags |
|-----|-------|
| 3a | `-b 2048 -ub 512` |
| 3b | `-b 2048 -ub 1024` |
| 3c | `-b 4096 -ub 2048` |

Compare `compute buffer` size in the log, VRAM, and **prefill** tok/s. `-ub` is the physical batch and mostly determines compute buffer size. Larger `-ub` usually speeds up prefill at the cost of VRAM.

## Test 4: `--n-cpu-moe` sweep

Keep the best flags from Tests 1-3 and vary only `--n-cpu-moe`:

| Run | `--n-cpu-moe` |
|-----|---------------|
| 4a | 12 |
| 4b | 16 |
| 4c | 20 (baseline) |
| 4d | 24 |
| 4e | 28 |
| 4f | 32 |
| 4g | 40 |

Lower values put more experts on the GPU (more VRAM, usually faster). Higher values push experts to system RAM (less VRAM, usually slower). Stop going lower when the server fails to load, hits out-of-memory during the long prompt, or tok/s drops sharply. Stop going higher once you have the VRAM headroom you want.

Also check system RAM during these runs with `free -h`, since the CPU-side experts live there.

## Test 5: Context size sweep

Use the best `--n-cpu-moe` from Test 4 and vary only `-c`:

| Run | `-c` |
|-----|------|
| 5a | 8192 |
| 5b | 16384 |
| 5c | 32768 |
| 5d | 65536 |

For each, record the `KV buffer` size and total VRAM. Run the bench script with a long prompt scaled to fit (for example `./bench.sh 2500` for about 25k tokens on the 32k run). This shows how much each doubling of context really costs on this model.

## Test 6: Optional extras

Only if you have a reason to:

- `--no-mmap`: avoids the model file also being held in page cache. Check `free -h` before and after.
- `-t N`: CPU threads for the CPU-side experts. Try your physical core count, then a couple of values around it. Watch gen tok/s.
- `--cache-reuse 256`: helps when successive requests share a long prefix (agent loops). Test by sending the same long system prompt twice with `"cache_prompt": true` and comparing prefill time.

---

## Real-workload sanity check

Once you have a candidate config, test the thing you actually care about instead of synthetic prompts:

1. Send your usual agent system prompt plus tool definitions and check `prompt_n` to see how many tokens it consumes on its own.
2. Run a typical multi-step task and watch whether the context fills up (server log lines like `n_tokens = ...`).
3. Confirm the server stays stable across ~10 consecutive requests with no out-of-memory errors.

## Results log

| Test | Flags changed | Idle VRAM (MiB) | Peak VRAM (MiB) | KV buffer | Compute buffer | Gen tok/s | Prefill tok/s | Notes |
|------|---------------|-----------------|-----------------|-----------|----------------|-----------|---------------|-------|
| 0 | baseline | | | | | | | |
| 1 | `-fa on -np 1` | | | | | | | |
| 2 | `-ctk/-ctv q8_0` | | | | | | | |
| 3a | `-b 2048 -ub 512` | | | | | | | |
| 3b | `-b 2048 -ub 1024` | | | | | | | |
| 3c | `-b 4096 -ub 2048` | | | | | | | |
| 4a | `--n-cpu-moe 12` | | | | | | | |
| 4b | `--n-cpu-moe 16` | | | | | | | |
| 4d | `--n-cpu-moe 24` | | | | | | | |
| 4e | `--n-cpu-moe 28` | | | | | | | |
| 4f | `--n-cpu-moe 32` | | | | | | | |
| 4g | `--n-cpu-moe 40` | | | | | | | |
| 5a | `-c 8192` | | | | | | | |
| 5c | `-c 32768` | | | | | | | |
| 5d | `-c 65536` | | | | | | | |

## Deciding

- **Want free VRAM for other GPU services:** pick the lowest `--n-cpu-moe` that leaves your target headroom and still gives acceptable gen tok/s. Keep context as large as the KV buffer allows.
- **Want max speed:** pick the lowest `--n-cpu-moe` that survives the long-prompt test with a few hundred MiB spare.
- **Agentic coding:** prioritize context (32k or more) over a few extra tok/s.
