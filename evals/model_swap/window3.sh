#!/bin/zsh
# Test window 3 (Dec 9): Qwen4 on Basalt (NVFP4) first, then llama.cpp tuning on
# the newer build. Stops Qwen3.6 for the whole window and brings it back on any
# exit (the trap), including a failure or Ctrl-C.
#
# A: Basalt, port 8086 (~/homelab/basalt-qwen4)
#    gate (hand cases: parsed tool calls, no HTTP errors), speed, eval off/low x3
#    at the 800 decision cap, live loops, MTP drafter speed, cold starts.
#    If the gate fails, the rest of A is skipped.
# B: llama.cpp build 13043, port 8085 (~/homelab/llama-server-qwen4)
#    new build at the old settings, decisions at the 800 cap, then one variable
#    at a time: -ub 4096/8192, --n-cpu-moe 21, the MoE cache, MTP (Dec 7 weights).
#
# A server that won't come up (VRAM, crash) is logged and skipped, not fatal.
# The Mac must not sleep: a sleeping client looks like a hung server.
[[ -n ${CAFFEINATED:-} ]] || CAFFEINATED=1 exec caffeinate -i -s "$0" "$@"
cd "${0:a:h}"
set -uo pipefail
PY=/Users/matthewherradura/Documents/code/virgil/backend/.venv/bin/python
[[ -x $PY ]] || { echo "Backend Python environment not found: $PY" >&2; exit 1; }
CENTRAL=matt@100.91.166.111
LOG=data/window3.log
HOST=100.91.166.111
CAP=800
remote() { ssh -o BatchMode=yes -o ServerAliveInterval=30 $CENTRAL "$@"; }

# which test server is up: "" | q4 | basalt, and its run label (for log names)
UP=""; LABEL=""

save_log() {
  [[ -z $UP ]] && return
  local c=$([[ $UP == basalt ]] && echo basalt-qwen4 || echo llama-server-qwen4)
  remote "mkdir -p ~/homelab/window3-logs && docker logs -t $c > ~/homelab/window3-logs/$LABEL.log 2>&1"
}

down_all() {
  save_log
  remote 'cd ~/homelab/llama-server-qwen4 && docker compose down 2>&1 | tail -1
          cd ~/homelab/basalt-qwen4 && docker compose down 2>&1 | tail -1'
  UP=""; LABEL=""
}

restore() {
  {
  echo "== restore Qwen3.6 $(date -u +%T)"
  down_all
  remote 'cd ~/homelab/llama-server && docker compose start 2>&1 | tail -1
    for i in $(seq 1 60); do [ "$(curl -s -o /dev/null -w "%{http_code}" http://100.91.166.111:8081/health)" = 200 ] && echo "Qwen3.6 healthy" && exit 0; sleep 5; done; echo "QWEN3.6 NOT HEALTHY"'
  } >> $LOG 2>&1
}

# ready URL: a real one-token chat reply, up to ~10 min (Basalt loads behind its HTTP server).
ready() {
  local url=$1 i
  for i in {1..120}; do
    [[ $(curl -s -m 30 -o /dev/null -w "%{http_code}" "$url/v1/chat/completions" -H 'Content-Type: application/json' \
         -d '{"model":"default","messages":[{"role":"user","content":"hi"}],"max_tokens":1}') == 200 ]] && return 0
    sleep 5
  done
  return 1
}

vram() { remote 'nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits'; }

# up_q4 LABEL VAR=VALUE...: (re)start llama.cpp Qwen4 with these settings.
up_q4() {
  local label=$1; shift
  down_all
  echo "== up q4 $label ($*) $(date -u +%T)"
  remote "cd ~/homelab/llama-server-qwen4 && env $* docker compose up -d 2>&1 | tail -1"
  UP=q4; LABEL=q4-$label
  local t0=$SECONDS
  if ready http://$HOST:8085; then echo "ready in $((SECONDS-t0)) s, VRAM $(vram) MiB"; return 0; fi
  echo "!! q4 $label did not come up"; remote "docker logs --tail 15 llama-server-qwen4 2>&1"; down_all; return 1
}

# up_basalt LABEL CONFIG: (re)start Basalt with data/CONFIG.
up_basalt() {
  local label=$1 config=$2
  down_all
  echo "== up basalt $label ($config) $(date -u +%T)"
  remote "cd ~/homelab/basalt-qwen4 && CONFIG=$config docker compose up -d 2>&1 | tail -1"
  UP=basalt; LABEL=basalt-$label
  local t0=$SECONDS
  if ready http://$HOST:8086; then echo "ready in $((SECONDS-t0)) s, VRAM $(vram) MiB"; return 0; fi
  echo "!! basalt $label did not come up"; remote "docker logs --tail 25 basalt-qwen4 2>&1"; down_all; return 1
}

# peak COMMAND...: run it while sampling VRAM on central every 0.5 s; print the peak.
peak() {
  remote 'nohup nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 500 > /tmp/vram.txt 2>&1 < /dev/null & echo $! > /tmp/vram.pid'
  "$@"; local rc=$?
  echo "VRAM peak: $(remote 'kill $(cat /tmp/vram.pid); sort -n /tmp/vram.txt | tail -1') MiB"
  return $rc
}

step() {
  local name=$1; shift
  echo "== $name $(date -u +%T)"
  "$@" || echo "!! $name failed (exit $?)"
}

# Gate: on the hand cases, no HTTP errors and every agent case that expects a call got a parsed one.
gate() {
  $PY run.py q4b --arms off_t02 --sources hand --runs 1 --decision-cap $CAP || return 1
  $PY - <<'EOF'
import json, sys
recs = [json.loads(l) for l in open("data/runs-q4b.jsonl")]
cases = {c["id"]: c for c in map(json.loads, open("data/cases.jsonl"))}
hand = [r for r in recs if r["source"] == "hand" and r["arm"] == "off_t02" and r["run"] == 1]
errors = [r["case"] for r in hand if r.get("error")]
want = [r for r in hand if cases[r["case"]].get("expect_call")]
called = [r["case"] for r in want if r.get("tool_calls")]
print(f"gate: {len(hand)} hand calls, HTTP errors {errors or 'none'}, tool calls parsed {len(called)}/{len(want)}")
sys.exit(0 if hand and not errors and len(called) >= len(want) - 1 else 1)
EOF
}

trap restore EXIT
{
echo "== open window 3 $(date -u +%T)"
remote 'nvidia-smi > /dev/null || { echo "GPU PRE-CHECK FAILED"; exit 1; }
  docker image inspect basalt:v0.7.2 > /dev/null || { echo "BASALT IMAGE MISSING"; exit 1; }
  cd ~/homelab/llama-server && docker compose stop 2>&1 | tail -1' || exit 1

# ---------------- A: Basalt
if up_basalt dflash2 dflash2.json; then
  if step gate gate; then
    step speed-basalt-dflash2  peak $PY bench.py q4b --reps 3 --long30k --label dflash2
    step eval-basalt-off       $PY run.py q4b --arms off_t02 --runs 3 --decision-cap $CAP
    step eval-basalt-low       $PY run.py q4b --arms low_t02 --runs 3 --decision-cap $CAP
    step live-basalt           zsh -c "cd ../../backend && PYTHONPATH=. $PY ../evals/model_swap/live.py q4b --arms off_t02,low_t02 --runs 2 2>&1 | grep -E '^(off_t02|low_t02) run|Traceback|Error'"
    up_basalt mtp mtp.json && step speed-basalt-mtp peak $PY bench.py q4b --reps 2 --long30k --label mtp
    for i in 1 2 3; do up_basalt cold$i dflash2.json; done
  else
    echo "!! Basalt failed the tool-call gate: skipping the rest of A"
  fi
fi

# ---------------- B: llama.cpp build 13043
if up_q4 base N_CPU_MOE=22 UB=2048; then
  step speed-q4-base     peak $PY bench.py q4 --reps 3 --long30k --label b13043-base
  step eval-q4-cap800    $PY run.py q4c --arms off_t02 --kinds decision --runs 3 --decision-cap $CAP
fi
up_q4 ub4096 N_CPU_MOE=22 UB=4096 && step speed-q4-ub4096 peak $PY bench.py q4 --reps 2 --long30k --label ub4096
up_q4 ub8192 N_CPU_MOE=22 UB=8192 && step speed-q4-ub8192 peak $PY bench.py q4 --reps 2 --long30k --label ub8192
up_q4 ncmoe21 N_CPU_MOE=21 UB=2048 && step speed-q4-ncmoe21 peak $PY bench.py q4 --reps 2 --long30k --label ncmoe21
up_q4 moecache N_CPU_MOE=24 UB=2048 MOE_CACHE_MIB=1024 && step speed-q4-moecache peak $PY bench.py q4 --reps 2 --long30k --label ncmoe24-cache1024
up_q4 mtp25n2 N_CPU_MOE=25 UB=2048 SPEC_TYPE=draft-mtp DRAFT_N=2 && step speed-q4-mtp25n2 peak $PY bench.py q4 --reps 2 --long30k --label mtp-ncmoe25-n2
up_q4 mtp25n3 N_CPU_MOE=25 UB=2048 SPEC_TYPE=draft-mtp DRAFT_N=3 && step speed-q4-mtp25n3 peak $PY bench.py q4 --reps 2 --long30k --label mtp-ncmoe25-n3
up_q4 mtp22c32 N_CPU_MOE=22 UB=2048 CTX=32768 SPEC_TYPE=draft-mtp DRAFT_N=3 && step speed-q4-mtp22c32 peak $PY bench.py q4 --reps 2 --long30k --label mtp-ncmoe22-c32k-n3

echo "== window 3 done $(date -u +%T)"
} >> $LOG 2>&1
