#!/usr/bin/env bash
# The pilot of issue #192: the 5 tasks of pilot-tasks.txt, 1 round, the three arms mixed in one run-set.
# usage: pilot192.sh <cap in USD>
set -euo pipefail
export PATH=$HOME/.local/bin:$PATH
R=$HOME/blamingo-runs/zarr-developers__zarr-python/v1
LOG=$HOME/blamingo-runs/stop192/pilot192.log
HERE=$HOME/blamingo-orch/.claude/worktrees/agent-ae6ddc22e59b249e1
TASKS=$(grep -v '^#' "$HERE/experiments/zarr-stop-hook-2026-11/pilot-tasks.txt" | paste -sd,)
cd "$HERE/engine"
echo "=== start $(date -u +%FT%TZ) engine $(git rev-parse --short HEAD); tasks $TASKS; cap $1; $(df -h / | tail -1)" >> "$LOG"
set +e
uv run blamingo-engine run-set --run "$R" --tasks "$TASKS" --attempts 1 --max-cost "$1" --jobs 2 \
  --model claude-opus-5-5 --effort medium \
  --arm stop-pilot-none=none,ContainerShell --arm stop-pilot-line=zarr-lint-rule,ContainerShell \
  --arm stop-pilot-hook=none,ContainerShell,RepoChecks >> "$LOG" 2>&1
code=$?
set -e
echo "=== exit $code $(date -u +%FT%TZ); $(df -h / | tail -1)" >> "$LOG"
exit "$code"
