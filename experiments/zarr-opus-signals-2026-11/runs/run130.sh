#!/usr/bin/env bash
export PATH=$HOME/.local/bin:$PATH
cd ~/blamingo-exp2/engine
LOG=~/blamingo-runs/exp105/opus-working.log
echo "=== start $(date -u +%FT%TZ)" >> $LOG
uv run blamingo-engine run-set --run ~/blamingo-runs/zarr-developers__zarr-python/v1 --set working --attempts 2 --jobs 2 --max-cost 22.00 --arm opus-working=none,ContainerShell --keep-images >> $LOG 2>&1
echo "=== exit $? end $(date -u +%FT%TZ)" >> $LOG
