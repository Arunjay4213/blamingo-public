#!/usr/bin/env bash
# The known-effect pilot of issue #190: 20 working tasks, 2 rounds, the line against none, on the stored zarr run.
# Labels on the CI lint environment (commit b6e510a); lint-pilot-* ran on the prepared environment and are not judged.
# Run in 4 commands of 5 tasks, in the order of pilot-tasks.txt: a command keeps every image it builds until it ends,
# and a prepared image with its CI lint image is about 1.9 GB, so 20 tasks in one command filled / (stopped by the disk
# guard at 05:09 UTC). Arms stay interleaved inside each command. The pilot's cap is $22.00 over all commands (the $50
# less $4.5539 counted for lint-pilot-*, leaving the proof the rest); each command gets what is left of it.
set -euo pipefail
export PATH=$HOME/.local/bin:$PATH
R=$HOME/blamingo-runs/zarr-developers__zarr-python/v1
LOG=$HOME/blamingo-runs/lint190/pilot190.log
HERE=$HOME/blamingo-orch/.claude/worktrees/agent-aaaf5c07ac5c59672
PILOT_CAP=22.00
mapfile -t ALL < <(grep -v '^#' "$HERE/experiments/zarr-lint-rule-2026-11/pilot-tasks.txt")
cd "$HERE/engine"
for start in 0 5 10 15; do
  TASKS=$(IFS=,; echo "${ALL[*]:$start:5}")
  spent=$(python3 -I "$HERE/experiments/zarr-lint-rule-2026-11/spend.py" "$R" lint2-pilot-none lint2-pilot-rule | tail -1 \
          | sed -E 's/.*counted against the cap \$([0-9.]+).*/\1/')
  cap=$(python3 -I -c "print(f'{$PILOT_CAP - $spent:.2f}')")
  echo "=== start $(date -u +%FT%TZ) engine $(git rev-parse --short HEAD); tasks $start to $((start + 4)); counted $spent; cap $cap; $(df -h / | tail -1)" >> "$LOG"
  set +e
  uv run blamingo-engine run-set --run "$R" --tasks "$TASKS" --attempts 2 --max-cost "$cap" --jobs 2 \
    --model claude-opus-5-5 --effort medium \
    --arm lint2-pilot-none=none,ContainerShell --arm lint2-pilot-rule=zarr-lint-rule,ContainerShell >> "$LOG" 2>&1
  code=$?
  set -e
  echo "=== exit $code $(date -u +%FT%TZ); $(df -h / | tail -1)" >> "$LOG"
  [ "$code" -eq 0 ] || exit "$code"
done
echo "=== pilot done $(date -u +%FT%TZ)" >> "$LOG"
