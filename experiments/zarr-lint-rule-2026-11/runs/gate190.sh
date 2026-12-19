#!/usr/bin/env bash
# The merge gate with zarr-python's ruff-check, ruff-format and mypy hooks, on the stored run: a gate record per
# Validated task, and a gate result for every Graded attempt of the stored opus working label. Containers only.
set -euo pipefail
export PATH=$HOME/.local/bin:$PATH
R=$HOME/blamingo-runs/zarr-developers__zarr-python/v1
LOG=$HOME/blamingo-runs/lint190/gate190.log
cd $HOME/blamingo-orch/.claude/worktrees/agent-aaaf5c07ac5c59672/engine
echo "=== start $(date -u +%FT%TZ) engine $(git rev-parse --short HEAD); $(df -h / | tail -1)" >> "$LOG"
set +e
uv run blamingo-engine gate --run "$R" --label opus-working --jobs 3 >> "$LOG" 2>&1
code=$?
set -e
echo "=== exit $code $(date -u +%FT%TZ); $(df -h / | tail -1)" >> "$LOG"
