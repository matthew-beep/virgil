#!/bin/zsh
# Test window for Qwen4: stop Qwen3.6, start Qwen4, run the Qwen4 half of the
# eval, then bring Qwen3.6 back. Qwen3.6 comes back on any exit, including a
# failure or Ctrl-C (the trap). Ask before running: Virgil has no model meanwhile.
#
# A step that fails doesn't end the window by itself: /health decides. If
# Qwen4 still answers, the failure is logged and the next step runs (run.py and
# live.py skip what's done, so a rerun fills the gaps). If it doesn't, the
# window ends. Qwen4's own log is saved before it's torn down either way.
# The Mac running this must not sleep (its idle sleep is 1 minute): a sleeping
# client looks exactly like a hung server. Re-run under caffeinate.
[[ -n ${CAFFEINATED:-} ]] || CAFFEINATED=1 exec caffeinate -i -s "$0" "$@"
cd "${0:a:h}"
set -uo pipefail
PY=/Users/matthewherradura/Documents/code/virgil/backend/.venv/bin/python
[[ -x $PY ]] || { echo "Backend Python environment not found: $PY" >&2; exit 1; }
CENTRAL=matt@100.91.166.111
LOG=data/window_q4.log
Q4=http://100.91.166.111:8085

restore() {
  {
  echo "== restore Qwen3.6 $(date -u +%T)"
  ssh -o BatchMode=yes $CENTRAL 'cd ~/homelab/llama-server-qwen4
    docker logs -t llama-server-qwen4 > "window-$(date -u +%Y%m%dT%H%M).log" 2>&1 && echo "Qwen4 log saved on central: ~/homelab/llama-server-qwen4/window-*.log"
    docker compose down 2>&1 | tail -1
    cd ~/homelab/llama-server && docker compose start 2>&1 | tail -1
    for i in $(seq 1 60); do [ "$(curl -s -o /dev/null -w "%{http_code}" http://100.91.166.111:8081/health)" = 200 ] && echo "Qwen3.6 healthy" && exit 0; sleep 5; done; echo "QWEN3.6 NOT HEALTHY"'
  } >> $LOG 2>&1
}
trap restore EXIT

# step NAME COMMAND...: run it; on failure, carry on only while Qwen4 still answers /health.
step() {
  local name=$1; shift
  echo "== $name $(date -u +%T)"
  "$@"
  local rc=$?
  if (( rc != 0 )); then
    local health=$(curl -s -m 10 -o /dev/null -w "%{http_code}" $Q4/health)
    echo "!! $name failed (exit $rc), Qwen4 /health: $health"
    [[ $health == 200 ]] || { echo "!! Qwen4 isn't answering: ending the window"; exit 1; }
  fi
}

{
echo "== open window $(date -u +%T)"
ssh -o BatchMode=yes $CENTRAL 'nvidia-smi >/dev/null || { echo "GPU PRE-CHECK FAILED"; exit 1; }
  cd ~/homelab/llama-server && docker compose stop 2>&1 | tail -1
  cd ~/homelab/llama-server-qwen4 && docker compose up -d 2>&1 | tail -1
  for i in $(seq 1 72); do [ "$(curl -s -o /dev/null -w "%{http_code}" http://100.91.166.111:8085/health)" = 200 ] && echo "Qwen4 healthy" && exit 0; sleep 5; done
  echo "QWEN4 DID NOT START"; docker logs --tail 20 llama-server-qwen4; exit 1' || exit 1

step speed          $PY bench.py q4 --reps 3 --long30k
step off_t02_all    $PY run.py q4 --arms off_t02 --runs 3
step low_t02_all    $PY run.py q4 --arms low_t02 --runs 3
step card_arms      $PY run.py q4 --arms off_card,off_card_p0 --sources routing,hand --runs 3
step live_loops     zsh -c "cd ../../backend && PYTHONPATH=. $PY ../evals/model_swap/live.py q4 --arms off_t02,low_t02 --runs 2 2>&1 | grep -E '^(off_t02|low_t02) run|Traceback|Error'"
step low_card_core  $PY run.py q4 --arms low_card --sources real,routing,hand --runs 3
step think_core     $PY run.py q4 --arms think_card --sources real,routing,hand --runs 3
ssh -o BatchMode=yes $CENTRAL 'echo "VRAM at end: $(nvidia-smi --query-gpu=memory.used --format=csv,noheader)"'
echo "== window done $(date -u +%T)"
} >> $LOG 2>&1
