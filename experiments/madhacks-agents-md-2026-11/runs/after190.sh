#!/usr/bin/env bash
# Starts the section run (resumed) only once the #190 pilot has started and no run-set of any experiment is running.
set -euo pipefail
D=$HOME/blamingo-orch/.claude/worktrees/agent-af49264bed92d159e/experiments/madhacks-agents-md-2026-11/runs
busy() { pgrep -f '[b]lamingo-engine run-set' >/dev/null || tmux ls 2>/dev/null | grep -v diskguard | grep -q '^lint190-'; }
echo "$(date -u +%FT%TZ) waiting for the #190 run-set to start"
waited=0
until busy; do
  sleep 20; waited=$((waited + 20))
  if (( waited >= 1800 )); then echo "$(date -u +%FT%TZ) no #190 run-set started in 30 minutes; not starting"; exit 2; fi
done
echo "$(date -u +%FT%TZ) #190 run-set running; waiting for it to end"
while busy; do sleep 30; done
echo "$(date -u +%FT%TZ) no run-set running; disk $(df -h / | tail -1)"
free_kb=$(df --output=avail / | tail -1 | tr -d ' ')
if (( free_kb < 8 * 1024 * 1024 )); then echo "under 8 GB free, not starting"; exit 1; fi
tmux new-session -d -s ag180-sections "CAP=19.97 bash $D/run.sh sections >> $HOME/blamingo-runs/ag180/sections.log 2>&1"
tmux new-session -d -s ag180-diskguard3 "bash $D/diskguard.sh ag180-sections >> $HOME/blamingo-runs/ag180/diskguard-sections.log 2>&1"
echo "$(date -u +%FT%TZ) section run resumed"
