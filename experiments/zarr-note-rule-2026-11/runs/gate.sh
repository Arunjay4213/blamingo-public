#!/usr/bin/env bash
export PATH=$HOME/.local/bin:$PATH
cd ~/blamingo-exp2/engine
echo "=== gate $(date -u +%FT%TZ)"
uv run blamingo-engine gate --run ~/blamingo-runs/zarr-developers__zarr-python/v1 --jobs 4 --touched-under changes/
echo "=== gate exit $? $(date -u +%FT%TZ)"; df -h / | tail -1
