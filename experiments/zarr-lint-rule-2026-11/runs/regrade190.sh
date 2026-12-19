#!/usr/bin/env bash
# On the CI lint environment: the gate records of every Validated zarr task and the gate of the stored opus working
# label, then `signals --lint` on that label for the known-answer cross-check. Containers only, one image at a time.
set -euo pipefail
export PATH=$HOME/.local/bin:$PATH
R=$HOME/blamingo-runs/zarr-developers__zarr-python/v1
LOG=$HOME/blamingo-runs/lint190/regrade190.log
cd $HOME/blamingo-orch/.claude/worktrees/agent-aaaf5c07ac5c59672/engine
echo "=== gate start $(date -u +%FT%TZ) engine $(git rev-parse --short HEAD); $(df -h / | tail -1)" >> "$LOG"
set +e
uv run blamingo-engine gate --run "$R" --label opus-working --jobs 3 >> "$LOG" 2>&1
code=$?
echo "=== gate exit $code $(date -u +%FT%TZ); $(df -h / | tail -1)" >> "$LOG"
[ "$code" -eq 0 ] || exit "$code"
uv run blamingo-engine signals --run "$R" --label opus-working --lint --jobs 3 \
  --json $HOME/blamingo-runs/lint190/signals-ci.json >> "$LOG" 2>&1
echo "=== signals exit $? $(date -u +%FT%TZ); $(df -h / | tail -1)" >> "$LOG"
