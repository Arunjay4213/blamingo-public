#!/usr/bin/env bash
export PATH=$HOME/.local/bin:$PATH
cd ~/blamingo-exp2/engine
uv run blamingo-engine signals --run ~/blamingo-runs/zarr-developers__zarr-python/v1 --label opus-working --lint --jobs 1 --json ~/blamingo-runs/exp105/signals-lint.json > ~/blamingo-runs/exp105/signals-lint.log 2>&1
echo "=== exit $? $(date -u +%FT%TZ)" >> ~/blamingo-runs/exp105/signals-lint.log
