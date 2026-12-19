#!/bin/bash
# The progress of the newest validate in the log: tasks done and their states since its last `validate start` line.
# bash progress.sh <validate log>
set -euo pipefail
awk '/^validate start/ {buf=""} {buf = buf $0 "\n"} END {printf "%s", buf}' "$1" > /tmp/claude-1000/xarray226-progress.txt
done=$(grep -cE '^pydata__xarray-[0-9]+: .*\| [0-9]+/[0-9]+' /tmp/claude-1000/xarray226-progress.txt || true)
echo "done $done; load $(cut -d' ' -f1-3 /proc/loadavg)"
grep -oE '^pydata__xarray-[0-9]+: (Validated|Rejected [A-Za-z]+)' /tmp/claude-1000/xarray226-progress.txt | awk '{print $2, $3}' | sort | uniq -c || true
grep -E '^validate (end|exit)|StoppedBy' /tmp/claude-1000/xarray226-progress.txt || true
