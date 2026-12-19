#!/bin/bash
# usage: driver.sh <working|held_out> <label> <variant> <attempts> <cap per chunk>
# Runs the set as chunks of at most 4 images each, one run-set per chunk, so each command removes its images at its end.
set -u
export PATH=$HOME/.local/bin:$PATH
which=$1 label=$2 variant=$3 attempts=$4 cap=$5
# An attempt killed at its time limit has no cost and counts $1.00 against the cap, so a few slow-test timeouts could
# end a $3.00 chunk early; chunks run one at a time, so $6.00 keeps spent plus open caps far under $20.
cap=6.00
X=~/blamingo-runs/zarr-exp
log=$X/$label.log
cd ~/blamingo/engine
# 5 images per chunk (about 2.3 GB): fewer chunk ends, where one slow task runs its last attempts alone.
uv run python $X/chunks.py $which 5 > $X/$label.chunks
n=0
while read -r tasks; do
  n=$((n+1))
  free=$(df --output=avail -BG / | tail -1 | tr -dc 0-9)
  if [ "$free" -lt 5 ]; then echo "=== $(date -u +%FT%TZ) STOP: only ${free}G free before chunk $n" >> $log; exit 3; fi
  # Shared with the conan experiment: 4 jobs only while the 5-minute load average is well under 8 (lead, 2026-11-16).
  if awk "{exit !(\$2 < 4.5)}" /proc/loadavg; then jobs=4; else jobs=3; fi
  echo "=== $(date -u +%FT%TZ) chunk $n jobs $jobs free ${free}G" >> $log
  $X/rs.sh $label --tasks "$tasks" --label $label --variant $variant --attempts $attempts --jobs $jobs --max-cost $cap
  if tail -3 $log | grep -q "StoppedByErrors\|StoppedByBudget"; then echo "=== $(date -u +%FT%TZ) STOP after chunk $n" >> $log; exit 2; fi
done < $X/$label.chunks
echo "=== $(date -u +%FT%TZ) ALL CHUNKS DONE $label" >> $log
