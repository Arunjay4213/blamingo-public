#!/usr/bin/env bash
# usage: diskguard.sh <tmux session>: sends Ctrl-C to the session's command (run-set stops, and the same command
# resumes it) when / has under 6 GB free. A copy of experiments/zarr-lint-rule-2026-11/runs/diskguard.sh.
set -euo pipefail
while tmux has-session -t "=$1" 2>/dev/null; do
  free_kb=$(df --output=avail / | tail -1 | tr -d ' ')
  if (( free_kb < 6 * 1024 * 1024 )); then
    echo "$(date -u +%FT%TZ) only ${free_kb} kB free on /, stopping $1"
    tmux send-keys -t "=$1:" C-c
    exit 0
  fi
  sleep 20
done
