#!/usr/bin/env bash
# usage: start-when-free.sh <session> <script> [args]: starts <script> in tmux <session>, with its disk guard, once no
# other `blamingo-engine run-set` runs on the machine. The orchestrator's rule of 2026-11-18: two experiments at once
# would put 4 attempts of 8 GB each on the 32 GB machine. A run that follows another under a new session name (ag180-main,
# then ag180-sections) holds this too, so it waits on the processes, not on a session name.
set -euo pipefail
HERE=$HOME/blamingo-orch/.claude/worktrees/agent-aaaf5c07ac5c59672/experiments/zarr-lint-rule-2026-11/runs
session=$1
shift
free_twice=0
while (( free_twice < 2 )); do
  if pgrep -f 'blamingo-engine run-set' > /dev/null; then free_twice=0; else free_twice=$((free_twice + 1)); fi
  sleep 60
done
echo "$(date -u +%FT%TZ) no run-set for two checks a minute apart; starting $session; $(df -h / | tail -1)"
tmux new-session -d -s "$session" "bash $* "
tmux new-session -d -s "lint190-diskguard-$session" \
  "bash $HERE/diskguard.sh $session > $HOME/blamingo-runs/lint190/diskguard-$session.log 2>&1"
