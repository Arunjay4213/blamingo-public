#!/usr/bin/env bash
export PATH=$HOME/.local/bin:$PATH
cd ~/blamingo-exp2/engine
R=~/blamingo-runs/zarr-developers__zarr-python/v1
echo "=== recheck $(date -u +%FT%TZ)"; uv run blamingo-engine recheck --run $R --no-outcomes || echo "RECHECK FAILED $?"
echo "=== validate $(date -u +%FT%TZ)"; uv run blamingo-engine validate --run $R --jobs 1 || echo "VALIDATE FAILED $?"
echo "=== split $(date -u +%FT%TZ)"; uv run blamingo-engine split --run $R --seed 20261116 --held-out 0.4 || echo "SPLIT FAILED $?"
echo "=== done $(date -u +%FT%TZ)"; df -h / | tail -1
