#!/usr/bin/env bash
# The held-out proof of issue #192: #190's 21 held-out tasks, 2 rounds, the three arms mixed in every command.
# usage: proof192.sh <proof cap in USD>
# Run as commands of 6 tasks in the order of the task file, as #190 ran, because each command holds one prepared and one
# CI lint image per task (about 1.9 GB) at the end of round 1. Each command gets what is left of the proof cap.
set -euo pipefail
export PATH=$HOME/.local/bin:$PATH
R=$HOME/blamingo-runs/zarr-developers__zarr-python/v1
LOG=$HOME/blamingo-runs/stop192/proof192.log
HERE=$HOME/blamingo-orch/.claude/worktrees/agent-ae6ddc22e59b249e1
SPEND=$HERE/experiments/zarr-lint-rule-2026-11/spend.py
PROOF_CAP=$1
mapfile -t ALL < <(grep -v '^#' "$HERE/experiments/zarr-lint-rule-2026-11/heldout-tasks.txt")
cd "$HERE/engine"
for start in 0 6 12 18; do
  TASKS=$(IFS=,; echo "${ALL[*]:$start:6}")
  spent=$(python3 -I "$SPEND" "$R" stop-none stop-line stop-hook | tail -1 \
          | sed -E 's/.*counted against the cap \$([0-9.]+).*/\1/')
  cap=$(python3 -I -c "print(f'{$PROOF_CAP - $spent:.2f}')")
  echo "=== start $(date -u +%FT%TZ) engine $(git rev-parse --short HEAD); tasks $start to $((start + 5)); counted $spent; cap $cap; $(df -h / | tail -1)" >> "$LOG"
  set +e
  uv run blamingo-engine run-set --run "$R" --tasks "$TASKS" --attempts 2 --max-cost "$cap" --jobs 2 \
    --model claude-opus-5-5 --effort medium \
    --arm stop-none=none,ContainerShell --arm stop-line=zarr-lint-rule,ContainerShell \
    --arm stop-hook=none,ContainerShell,RepoChecks >> "$LOG" 2>&1
  code=$?
  set -e
  echo "=== exit $code $(date -u +%FT%TZ); $(df -h / | tail -1)" >> "$LOG"
  [ "$code" -eq 0 ] || exit "$code"
done
echo "=== proof done $(date -u +%FT%TZ)" >> "$LOG"
