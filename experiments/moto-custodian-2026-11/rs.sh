#!/bin/bash
# usage: rs.sh <moto|custodian> <logname> <run-set args...>
# Runs one run-set from the experiment's engine checkout, with output in ~/blamingo-runs/exp35/<logname>.log.
set -u
export PATH=$HOME/.local/bin:$PATH
case $1 in
  moto) run=~/blamingo-runs/getmoto__moto/v1 ;;
  custodian) run=~/blamingo-runs/cloud-custodian__cloud-custodian/v1 ;;
  *) echo "unknown repo $1" >&2; exit 2 ;;
esac
log=~/blamingo-runs/exp35/$2.log
shift 2
cd ~/blamingo-exp2/engine
echo "=== $(date -u +%FT%TZ) start: $*; $(df -h / | tail -1)" >> "$log"
uv run blamingo-engine run-set --run "$run" "$@" >> "$log" 2>&1
echo "=== $(date -u +%FT%TZ) exit $?; $(df -h / | tail -1)" >> "$log"
