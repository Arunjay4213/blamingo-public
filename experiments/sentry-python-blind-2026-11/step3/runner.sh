#!/usr/bin/env bash
# Holds machine slot 3 for the whole of sentry-python's step 3 (the orchestrator's brief): started as
#   flock /tmp/claude-1000/blamingo-heavy-slots/slot-3.lock bash runner.sh <queue dir>
# it runs each `<queue dir>/NN-*.cmd` in name order, one at a time, as `bash stage.sh <the file's words>`, writes
# `<file>.exit` with the exit code beside it, and ends when `<queue dir>/END` exists. Each stage is put in the queue only
# after its plan is posted on #226.
set -uo pipefail
Q=$1
EXP=$HOME/blamingo-orch/.claude/worktrees/agent-a63f6f22c537c4ea5/experiments/sentry-python-blind-2026-11/step3
LOG=$HOME/blamingo-runs/sentry226/step3/runner.log
mkdir -p "$(dirname "$LOG")"
echo "slot 3 held from $(date -u +%FT%TZ), load $(cut -d' ' -f1-3 /proc/loadavg)" >> "$LOG"
while [[ ! -e $Q/END ]]; do
  for cmd in "$Q"/*.cmd; do
    [[ -e $cmd && ! -e $cmd.exit ]] || continue
    read -r -a words < "$cmd"
    echo "$(date -u +%FT%TZ) start $(basename "$cmd"): ${words[*]}" >> "$LOG"
    bash "$EXP/stage.sh" "${words[@]}"
    code=$?
    echo "$code" > "$cmd.exit"
    echo "$(date -u +%FT%TZ) end $(basename "$cmd"): exit $code" >> "$LOG"
  done
  sleep 15
done
echo "slot 3 released at $(date -u +%FT%TZ)" >> "$LOG"
