#!/usr/bin/env bash
# Wait up to 165 s for either log to grow, then print the last useful line of each.
v=$HOME/blamingo-runs/pl226/validate.log p=$HOME/blamingo-runs/pl226/probes.log
size() { cat "$v" "$p" 2>/dev/null | wc -c; }
start=$(size) end=$(( $(date +%s) + 165 ))
while [ "$(size)" -eq "$start" ] && [ "$(date +%s)" -lt "$end" ]; do sleep 10; done
echo "$(date -u +%H:%M) load $(cut -d' ' -f1 /proc/loadavg)"
echo "validate: $(tail -n 1 "$v" | cut -c1-140)"
echo "probes: $(tail -n 1 "$p" 2>/dev/null | cut -c1-140)"
