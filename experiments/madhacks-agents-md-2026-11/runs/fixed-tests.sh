#!/usr/bin/env bash
set -euo pipefail
export PATH=$HOME/.local/bin:$PATH
ENGINE=$HOME/blamingo-orch/.claude/worktrees/agent-af49264bed92d159e/engine
R=$HOME/blamingo-runs/Arunjay4213__MadHacks/v1
cd "$ENGINE"
echo "engine commit $(git -C "$ENGINE" rev-parse HEAD)  start $(date -u +%FT%TZ)"
uv run blamingo-engine fixed-tests --run "$R" \
  --label planted-none --label planted-rule --label planted-none-2 --label planted-rule-2 --jobs 2
echo "exit $?  end $(date -u +%FT%TZ)"
