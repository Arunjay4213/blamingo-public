#!/bin/bash
# In one heavy slot: the agent's lint forms again in a real ContainerShell workspace of a Validated task (on the
# engine after decision 188), then the whole suite with no change at 10 seeded Validated bases (`suite`, decision 181).
# bash after_validate.sh <task id>
set -uo pipefail
export PATH=$HOME/.local/bin:$PATH
here=$HOME/blamingo-orch/.claude/worktrees/agent-a537fe2ee2580960f
logs=$HOME/blamingo-runs/xarray226
bash "$here/experiments/xarray-blind-2026-11/runs/agent_tools.sh" "$1" "$logs/agent-tools-$1.txt"
cd "$here/engine"
{
  echo "suite start $(date -u +%FT%TZ): load $(cut -d' ' -f1-3 /proc/loadavg)"
  s=$(date +%s)
  uv run blamingo-engine suite --run $HOME/blamingo-runs/pydata__xarray/v1 || echo "suite exit $?"
  echo "suite end $(date -u +%FT%TZ), $(( $(date +%s) - s )) s: load $(cut -d' ' -f1-3 /proc/loadavg)"
} > "$logs/suite.log" 2>&1
