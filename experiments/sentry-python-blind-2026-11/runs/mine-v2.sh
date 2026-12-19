#!/bin/bash
# Mines sentry-python again as run v2, for the validation under decision 186's images (the v1 verdicts were made in
# images of one fixed date and are not used).
set -euo pipefail
export PATH=$HOME/.local/bin:$PATH
log=$HOME/blamingo-runs/sentry226/mine-v2.log
cd $HOME/blamingo-orch/.claude/worktrees/agent-a55f2db1fe840f420/engine
{
  echo "---- mine v2, engine $(git rev-parse --short HEAD), $(date -u +%FT%TZ), load $(cut -d' ' -f1-3 /proc/loadavg)"
  /usr/bin/time -f "%e s" uv run blamingo-engine mine --repo getsentry/sentry-python --since 2026-06-01 --until 2026-11-18 --run-id v2
} >> "$log" 2>&1
tail -16 "$log"
