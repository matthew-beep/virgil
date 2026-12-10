# Model swap eval

Replays Virgil's real workload against two llama-servers and scores them side by side. Plan and results: [docs/ops/Qwen4 Evaluation.md](../../docs/ops/Qwen4%20Evaluation.md).

**`data/` is git-ignored and must stay that way**: it holds real conversations and raw model responses, and this repo is public.

Run everything from this folder with the backend's venv (`PY=../../backend/.venv/bin/python`). `build_cases.py` and `live.py` import the backend, so they run from `backend/` with `PYTHONPATH=.`.

| Step | Command | Needs |
|---|---|---|
| 1. Freeze the test set | `cd ../../backend && PYTHONPATH=. $PY ../evals/model_swap/build_cases.py` | Postgres (read only) |
| 2. Freeze the speed prompts | `$PY bench.py prompts` | Qwen3.6 up (its tokenizer) |
| 3. Speed | `$PY bench.py q36` / `$PY bench.py q4 --long30k` | that model up |
| 4. Single calls | `$PY run.py <model> --arms … --sources … --runs 3` | that model up |
| 5. Live agent loops | `cd ../../backend && PYTHONPATH=. $PY ../evals/model_swap/live.py <model> --arms … --runs 2` | that model up, GitHub token, SearXNG |
| 6. Score | `$PY score.py --failures` | |

`run.py` and `live.py` append and skip what's already done, so a run cut short resumes.

## Cases (`build_cases.py`)

| Kind | Source | What |
|---|---|---|
| `decision` | `real` | Every real user turn, rebuilt with `build_prompt` and decide()'s instructions, dated as sent. Routing labels in `LABELS` (Claude's, reviewed Dec 6). If you change one, also update `expect_action` in `data/cases.jsonl` (or rebuild it) and rescore |
| `decision` | `real_later` | Later orchestrator rounds, with the evidence the earlier agent logged |
| `decision` | `routing` | `app/scripts/decision_test.py`'s 18 cases |
| `agent_step` | `real_query` | Every distinct query the orchestrator sent `github_agent` or `web_search_agent`, first step |
| `agent_step` | `real_replay` | Real agent runs replayed to step 2 with their real results |
| all | `hand` | Single, parallel and multi-round tool calls, findings with citations, stop / ask decisions, JSON without a grammar, an image |

## Arms (`common.py`)

| Arm | Thinking | Sampling |
|---|---|---|
| `off_t02` | off | temperature 0.2, server defaults otherwise (Virgil today) |
| `off_card` | off | 0.7 / top_p 0.8 / top_k 20 / presence 1.5 |
| `off_card_p0` | off | same, presence 0 |
| `think_card` | on (Qwen3.6 `enable_thinking`, Qwen4 effort `high`) | 1.0 / 0.95 / 20 / presence 0 |
| `low_t02` | Qwen4 effort `low` | temperature 0.2 |
| `low_card` | Qwen4 effort `low` | 1.0 / 0.95 / 20 / presence 0 |

Thinking arms get 4,096 extra max tokens on top of the call's own cap.
