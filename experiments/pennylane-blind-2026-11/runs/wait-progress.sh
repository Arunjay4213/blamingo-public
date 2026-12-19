#!/usr/bin/env bash
# Wait up to 165 s for `n` more finished tasks in the Validate log, then print the count and the last result line.
# Usage: wait-progress.sh <n>
log=$HOME/blamingo-runs/pl226/validate.log
count() { rg -c '\| [0-9]+/120' "$log" 2>/dev/null || echo 0; }
start=$(count) end=$(( $(date +%s) + 165 ))
while [ "$(count)" -lt $((start + $1)) ] && [ "$(date +%s)" -lt "$end" ]; do
  if rg -q '^validate took' <(tail -n 1 "$log"); then break; fi
  sleep 10
done
echo "$(count)/120 at $(date -u +%H:%M), load $(cut -d' ' -f1 /proc/loadavg)"
rg '\| [0-9]+/120|^validate took|StoppedBy' "$log" | tail -n 1 | cut -c1-140
