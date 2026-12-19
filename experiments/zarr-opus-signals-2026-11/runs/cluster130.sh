#!/usr/bin/env bash
export PATH=$HOME/.local/bin:$PATH
cd ~/blamingo-exp2/engine
uv run blamingo-engine cluster --run ~/blamingo-runs/zarr-developers__zarr-python/v1 --label opus-working --model claude-opus-5-5 --max-cost 4.00 --jobs 3 > ~/blamingo-runs/exp105/cluster130.log 2>&1
echo "=== exit $? $(date -u +%FT%TZ)" >> ~/blamingo-runs/exp105/cluster130.log
