#!/usr/bin/env bash
# The slot script with slots 1 and 2 only: slot 3 is reserved for sentry-python's paid loop (orchestrator, 2026-11-19
# 17:25 UTC). Runs a command while holding one of them, trying both every 20 s. usage: slot12.sh <command> [args...]
set -euo pipefail
slots_dir=/tmp/claude-1000/blamingo-heavy-slots
while true; do
  for slot in 1 2; do
    exec {fd}>"$slots_dir/slot-$slot.lock"
    if flock -n "$fd"; then
      echo "heavy: slot $slot taken at $(date -u +%H:%M:%S), load $(cut -d' ' -f1-3 /proc/loadavg)" >&2
      "$@"
      status=$?
      flock -u "$fd"
      exit "$status"
    fi
    exec {fd}>&-
  done
  sleep 20
done
