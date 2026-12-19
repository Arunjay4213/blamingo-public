#!/usr/bin/env bash
# Issue #212: the 4 tasks of tasks.txt at --jobs 4, 3, 2 and 1, one run-set command per level, each under its own
# label, with the host sampled once a second. Each level's cap is $8.00 less what the earlier levels counted.
# usage: levels.sh <scratch run dir> <output dir>
set -euo pipefail
export PATH=$HOME/.local/bin:$PATH
R=$1
OUT=$2
HERE=$HOME/blamingo-orch/.claude/worktrees/agent-affbcaabcaa6eceea
EXP=$HERE/experiments/jobs-foundry-2026-11
TASKS=$(grep -v '^#' "$EXP/tasks.txt" | paste -sd,)
LABELS=(jobs4-foundry jobs3-foundry jobs2-foundry jobs1-foundry)
mkdir -p "$OUT"
cd "$HERE/engine"
for JOBS in 4 3 2 1; do
  LABEL=jobs$JOBS-foundry
  LEFT=$(python3 -I "$EXP/spend.py" "$R" "${LABELS[@]}" | sed 's/.*left \$//')
  LOG=$OUT/level$JOBS.log
  # Other agents share a Linux VM; a level starts only once the 1-minute load is under 3, waiting at most 30 minutes.
  for _ in $(seq 180); do
    awk '{exit !($1 < 3)}' /proc/loadavg && break
    sleep 10
  done
  echo "=== start $(date -u +%FT%TZ) engine $(git rev-parse --short HEAD); jobs $JOBS; tasks $TASKS; cap $LEFT; $(uptime); $(free -m | sed -n 2p); $(df -h / | tail -1)" >> "$LOG"
  python3 -I "$EXP/sample.py" "$OUT/samples$JOBS.jsonl" &
  SAMPLER=$!
  set +e
  uv run blamingo-engine run-set --run "$R" --tasks "$TASKS" --attempts 1 --max-cost "$LEFT" --jobs "$JOBS" \
    --model claude-opus-5-5 --effort medium --arm "$LABEL=none,ContainerShell" >> "$LOG" 2>&1
  code=$?
  set -e
  kill "$SAMPLER"
  echo "=== exit $code $(date -u +%FT%TZ); $(uptime); $(df -h / | tail -1)" >> "$LOG"
  echo "--- images after the level" >> "$LOG"
  uv run blamingo-engine images list >> "$LOG" 2>&1
  docker images --format '{{.Repository}}:{{.Tag}} {{.Size}}' >> "$LOG"
done
python3 -I "$EXP/spend.py" "$R" "${LABELS[@]}" >> "$OUT/spend.txt"
