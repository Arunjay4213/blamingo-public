#!/bin/bash
# usage: rs.sh <logname> <run-set args...>   runs one run-set from the engine, logging to zarr-exp/<logname>.log
set -u
cd ~/blamingo/engine
name=$1; shift
echo "=== $(date -u +%FT%TZ) start: $*; $(df -h / | tail -1)" >> ~/blamingo-runs/zarr-exp/$name.log
uv run blamingo-engine run-set --run ~/blamingo-runs/zarr-developers__zarr-python/v1 "$@" >> ~/blamingo-runs/zarr-exp/$name.log 2>&1
echo "=== $(date -u +%FT%TZ) exit $?; $(df -h / | tail -1)" >> ~/blamingo-runs/zarr-exp/$name.log
