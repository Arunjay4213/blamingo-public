#!/bin/bash
# usage: progress.sh <logname>   Counts of finished and Errored attempts of a run-set log, never an outcome.
log=~/blamingo-runs/exp35/$1.log
echo "$(date -u +%T) finished $(grep -cE ' (Graded|Errored)\(' "$log") errored $(grep -c ' Errored(' "$log") rounds started $(grep -c 'round .* starts' "$log") ended $(grep -c '^=== .* exit' "$log") load $(cut -d' ' -f1 /proc/loadavg) free $(df -h --output=avail / | tail -1)"
