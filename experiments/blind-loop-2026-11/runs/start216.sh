#!/usr/bin/env bash
# usage: start216.sh baseline|pilot|proof <cap>: starts the stage in tmux session blind216-<stage>, with its disk guard
# in blind216-guard-<stage>, once no other `blamingo-engine run-set` runs on the machine for two checks a minute apart.
set -euo pipefail
EXP=$HOME/blamingo-orch/.claude/worktrees/w216-step2/experiments/blind-loop-2026-11
session=blind216-$1
free_twice=0
while (( free_twice < 2 )); do
  if pgrep -f 'blamingo-engine run-set' > /dev/null; then free_twice=0; else free_twice=$((free_twice + 1)); fi
  sleep 60
done
echo "$(date -u +%FT%TZ) no run-set for two checks; starting $session; $(df -h / | tail -1)"
tmux new-session -d -s "$session" "bash $EXP/runs/stage216.sh $1 $2"
tmux new-session -d -s "blind216-guard-$1" \
  "bash $EXP/runs/diskguard.sh $session > $HOME/blamingo-runs/blind216/diskguard-$1.log 2>&1"
