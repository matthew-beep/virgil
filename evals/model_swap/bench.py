"""Speed: identical prompts to each model, prefill and decode, cold and warm, with TTFT.

    python evals/model_swap/bench.py prompts           # freeze the prompts (once, any server up)
    python evals/model_swap/bench.py q36 --reps 3
    python evals/model_swap/bench.py q4 --reps 3 --long30k

The prompt *text* is frozen to data/bench_prompts.json, cut to ~500 and ~14k
tokens with whichever tokenizer is up; each model reports its own token count.
Cold = a unique first line, so nothing is reused from the cache. Warm = the
same prompt again. Every run decodes exactly 256 tokens (ignore_eos). TTFT is
measured on the client, from sending the request to the first streamed token.
"""

import argparse
import json
import statistics
import time
import uuid
from pathlib import Path

import httpx

from common import DATA, ENDPOINTS, NOT_LLAMACPP

CORPUS = Path(__file__).resolve().parents[2] / "docs"
N_DECODE = 256


def freeze_prompts(url: str) -> None:
    text = "\n\n".join(p.read_text() for p in sorted(CORPUS.rglob("*.md")))
    h = httpx.Client(timeout=120)

    def tok(s):
        return len(h.post(f"{url}/tokenize", json={"content": s}).json()["tokens"])

    def cut(n):
        lo, hi = 0, len(text)
        while lo < hi:
            mid = (lo + hi) // 2
            if tok(text[:mid]) < n:
                lo = mid + 1
            else:
                hi = mid
        return text[:lo]

    prompts = {name: cut(n) + "\n\nSummarize the above in a few paragraphs." for name, n in (("short", 500), ("long14k", 14000), ("long30k", 30000))}
    DATA.mkdir(exist_ok=True)
    (DATA / "bench_prompts.json").write_text(json.dumps(prompts))
    print({k: tok(v) for k, v in prompts.items()})


def run_once(h: httpx.Client, url: str, prompt: str) -> dict:
    body = {"prompt": prompt, "n_predict": N_DECODE, "ignore_eos": True, "cache_prompt": True, "stream": True,
            "temperature": 0.7, "top_k": 20, "top_p": 0.8}
    start = time.perf_counter()
    ttft = None
    timings = {}
    with h.stream("POST", f"{url}/completion", json=body) as resp:
        for line in resp.iter_lines():
            if not line.startswith("data: "):
                continue
            chunk = json.loads(line[6:])
            if ttft is None and chunk.get("content"):
                ttft = time.perf_counter() - start
            if chunk.get("stop"):
                timings = chunk.get("timings") or {}
    total = time.perf_counter() - start
    return {
        "prompt_n": timings.get("prompt_n"), "cache_n": timings.get("cache_n", 0),
        "ttft_s": round(ttft, 3) if ttft else None, "total_s": round(total, 2),
        "prefill_tps": round(timings.get("prompt_per_second", 0), 1), "decode_n": timings.get("predicted_n"),
        "decode_tps": round(timings.get("predicted_per_second", 0), 1),
    }


def run_once_openai(h: httpx.Client, url: str, prompt: str) -> dict:
    """The same measurement through /v1/completions, for engines without llama.cpp's
    /completion. Everything is timed on the client: TTFT to the first token, decode
    rate over the tokens after it. Prefill = prompt tokens / TTFT (includes the
    request's overhead, so it slightly understates the engine)."""
    body = {"model": "default", "prompt": prompt, "max_tokens": N_DECODE, "ignore_eos": True, "stream": True,
            "stream_options": {"include_usage": True}, "temperature": 0.7, "top_k": 20, "top_p": 0.8}
    start = time.perf_counter()
    first = last = None
    usage = {}
    with h.stream("POST", f"{url}/v1/completions", json=body) as resp:
        resp.raise_for_status()
        for line in resp.iter_lines():
            if not line.startswith("data: ") or line == "data: [DONE]":
                continue
            chunk = json.loads(line[6:])
            if chunk.get("usage"):
                usage = chunk["usage"]
            if any(c.get("text") for c in chunk.get("choices") or []):
                last = time.perf_counter()
                first = first or last
    total = time.perf_counter() - start
    n_out = usage.get("completion_tokens")
    n_in = usage.get("prompt_tokens")
    ttft = (first - start) if first else None
    cached = ((usage.get("prompt_tokens_details") or {}).get("cached_tokens")) or 0
    return {
        "prompt_n": n_in, "cache_n": 0, "cached_reported": cached,
        "ttft_s": round(ttft, 3) if ttft else None, "total_s": round(total, 2),
        "prefill_tps": round((n_in - cached) / ttft, 1) if ttft and n_in else 0, "decode_n": n_out,
        "decode_tps": round((n_out - 1) / (last - first), 1) if n_out and last and last > first else 0,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("target", choices=["prompts", *ENDPOINTS])
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--long30k", action="store_true", help="also the 30k prompt (Qwen4 only: Qwen3.6 runs 16k)")
    ap.add_argument("--openai", action="store_true", help="measure through /v1/completions on the client, as for Basalt")
    ap.add_argument("--label", default="", help="server config under test, e.g. 'ub8192' or 'mtp-n3'")
    a = ap.parse_args()
    if a.target == "prompts":
        freeze_prompts(ENDPOINTS["q36"])
        return
    url = ENDPOINTS[a.target]
    prompts = json.loads((DATA / "bench_prompts.json").read_text())
    names = ["short", "long14k"] + (["long30k"] if a.long30k else [])
    # Slowest request is a cold 30k prompt: ~21 s prefill + ~5 s decode on Qwen4.
    h = httpx.Client(timeout=httpx.Timeout(connect=5, read=180, write=30, pool=5))
    out = DATA / "bench.jsonl"
    rows = []
    for name in names:
        for rep in range(1, a.reps + 1):
            prompt = f"[run {uuid.uuid4()}]\n{prompts[name]}"
            for state in ("cold", "warm"):
                once = run_once_openai if (a.openai or a.target in NOT_LLAMACPP) else run_once
                r = {"model": a.target, "prompt": name, "state": state, "rep": rep, "label": a.label,
                     "via": "openai" if once is run_once_openai else "native", **once(h, url, prompt)}
                rows.append(r)
                with out.open("a") as f:
                    f.write(json.dumps(r) + "\n")
                print(json.dumps(r), flush=True)
    print("\n| model | prompt | state | prompt tokens | TTFT s | prefill tok/s | decode tok/s |")
    print("|---|---|---|---|---|---|---|")
    for name in names:
        for state in ("cold", "warm"):
            g = [r for r in rows if r["prompt"] == name and r["state"] == state]
            m = lambda k: statistics.median([r[k] for r in g if r[k] is not None])  # noqa: E731
            print(f"| {a.target} | {name} | {state} | {g[0]['prompt_n'] + g[0]['cache_n']} | {m('ttft_s'):.2f} | {m('prefill_tps'):.0f} | {m('decode_tps'):.1f} |")


if __name__ == "__main__":
    main()
