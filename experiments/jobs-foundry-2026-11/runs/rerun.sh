#!/usr/bin/env bash
# Issue #212, comment on the rerun: levels 4, 3 and 2 again under new labels, because other agents' CPU-busy work ran
# during them and not during level 1; then the sustained --jobs 4 command of comment 6987775918.
# A command starts only once the 1-minute load is under 1.5 and no other agent's container runs, waiting at most
# 30 minutes. Each cap is what is left of the $8.00.
# usage: rerun.sh <scratch run dir> <output dir>
set -euo pipefail
export PATH=$HOME/.local/bin:$PATH
R=$1
OUT=$2
HERE=$HOME/blamingo-orch/.claude/worktrees/agent-affbcaabcaa6eceea
EXP=$HERE/experiments/jobs-foundry-2026-11
TASKS=$(grep -v '^#' "$EXP/tasks.txt" | paste -sd,)
LABELS=(jobs4-foundry jobs3-foundry jobs2-foundry jobs1-foundry jobs4r-foundry jobs3r-foundry jobs2r-foundry
        jobs4s-a-foundry jobs4s-b-foundry)
cd "$HERE/engine"

quiet() {
  for _ in $(seq 180); do
    if awk '{exit !($1 < 1.5)}' /proc/loadavg \
       && [ -z "$(docker ps --format '{{.Names}}' | grep -Ev '^blamingo-[0-9a-f]{12}$' || true)" ]; then
      return 0
    fi
    sleep 10
  done
}

level() {
  local NAME=$1 JOBS=$2 ATTEMPT_COST=$3
  shift 3
  local LOG=$OUT/level$NAME.log
  quiet
  local LEFT
  LEFT=$(python3 -I "$EXP/spend.py" "$R" "${LABELS[@]}" | sed 's/.*left \$//')
  echo "=== start $(date -u +%FT%TZ) engine $(git rev-parse --short HEAD); jobs $JOBS; tasks $TASKS; cap $LEFT; attempt cost $ATTEMPT_COST; $(uptime); $(free -m | sed -n 2p); $(df -h / | tail -1)" >> "$LOG"
  python3 -I "$EXP/sample.py" "$OUT/samples$NAME.jsonl" &
  local SAMPLER=$!
  local ARMS=()
  for LABEL in "$@"; do ARMS+=(--arm "$LABEL=none,ContainerShell"); done
  set +e
  uv run blamingo-engine run-set --run "$R" --tasks "$TASKS" --attempts 1 --max-cost "$LEFT" --jobs "$JOBS" \
    --max-attempt-cost "$ATTEMPT_COST" --model claude-opus-5-5 --effort medium "${ARMS[@]}" >> "$LOG" 2>&1
  local code=$?
  set -e
  kill "$SAMPLER"
  echo "=== exit $code $(date -u +%FT%TZ); $(uptime); $(df -h / | tail -1)" >> "$LOG"
  echo "--- images after the level" >> "$LOG"
  uv run blamingo-engine images list >> "$LOG" 2>&1
  docker images --format '{{.Repository}}:{{.Tag}} {{.Size}}' >> "$LOG"
}

level 4r 4 1.00 jobs4r-foundry
level 3r 3 1.00 jobs3r-foundry
level 2r 2 1.00 jobs2r-foundry
# The sustained command needs 4 x its attempt limit of the cap free to keep 4 at once, with $0.90 room for what its
# first attempts spend. Its limit is the most that allows, at most $1.00; under $0.50, above the dearest attempt so
# far ($0.43), it is not run.
LEFT=$(python3 -I "$EXP/spend.py" "$R" "${LABELS[@]}" | sed 's/.*left \$//')
SUSTAINED=$(awk -v left="$LEFT" 'BEGIN { c = int((left - 0.90) / 4 * 20) / 20; if (c > 1) c = 1; printf "%.2f", c }')
if awk -v c="$SUSTAINED" 'BEGIN { exit !(c >= 0.50) }'; then
  level 4s 4 "$SUSTAINED" jobs4s-a-foundry jobs4s-b-foundry
else
  echo "=== not run $(date -u +%FT%TZ): \$$LEFT left gives an attempt limit of \$$SUSTAINED, under \$0.50" >> "$OUT/level4s.log"
fi
python3 -I "$EXP/spend.py" "$R" "${LABELS[@]}" > "$OUT/spend.txt"
