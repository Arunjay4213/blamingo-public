#!/usr/bin/env bash
# The held-out proof of issue #190: 21 held-out tasks, 2 rounds, the line against none. Only after a passed pilot.
# usage: proof190.sh <cap in USD>: the $50 total less what lint-pilot-* and lint2-pilot-* counted.
# Run in commands of 6 tasks in the order of heldout-tasks.txt, for the reason in pilot190.sh; each command gets what is
# left of the cap.
set -euo pipefail
export PATH=$HOME/.local/bin:$PATH
R=$HOME/blamingo-runs/zarr-developers__zarr-python/v1
LOG=$HOME/blamingo-runs/lint190/proof190.log
HERE=$HOME/blamingo-orch/.claude/worktrees/agent-aaaf5c07ac5c59672
PROOF_CAP=$1
mapfile -t ALL < <(grep -v '^#' "$HERE/experiments/zarr-lint-rule-2026-11/heldout-tasks.txt")
cd "$HERE/engine"
for start in 0 6 12 18; do
  TASKS=$(IFS=,; echo "${ALL[*]:$start:6}")
  spent=$(python3 -I "$HERE/experiments/zarr-lint-rule-2026-11/spend.py" "$R" lint-none lint-rule | tail -1 \
          | sed -E 's/.*counted against the cap \$([0-9.]+).*/\1/')
  cap=$(python3 -I -c "print(f'{$PROOF_CAP - $spent:.2f}')")
  echo "=== start $(date -u +%FT%TZ) engine $(git rev-parse --short HEAD); tasks $start to $((start + 5)); counted $spent; cap $cap; $(df -h / | tail -1)" >> "$LOG"
  set +e
  uv run blamingo-engine run-set --run "$R" --tasks "$TASKS" --attempts 2 --max-cost "$cap" --jobs 2 \
    --model claude-opus-5-5 --effort medium \
    --arm lint-none=none,ContainerShell --arm lint-rule=zarr-lint-rule,ContainerShell >> "$LOG" 2>&1
  code=$?
  set -e
  echo "=== exit $code $(date -u +%FT%TZ); $(df -h / | tail -1)" >> "$LOG"
  [ "$code" -eq 0 ] || exit "$code"
done
echo "=== proof done $(date -u +%FT%TZ)" >> "$LOG"
