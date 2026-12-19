#!/usr/bin/env bash
# usage: run.sh <logname> <max-cost> <tasks> <attempts> <jobs>
export PATH=$HOME/.local/bin:$PATH
cd ~/blamingo-exp2/engine
LOG=~/blamingo-runs/exp105/$1.log
echo "=== start $(date -u +%FT%TZ) tasks=$3 attempts=$4 jobs=$5" >> $LOG
uv run blamingo-engine run-set --run ~/blamingo-runs/zarr-developers__zarr-python/v1 --tasks "$3" --attempts $4 --jobs $5 --max-cost $2 --arm planted-none=none,ContainerShell --arm planted-rule=zarr-planted-rule,ContainerShell --keep-images >> $LOG 2>&1
echo "=== exit $? end $(date -u +%FT%TZ)" >> $LOG
