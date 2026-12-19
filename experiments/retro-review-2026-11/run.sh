#!/usr/bin/env bash
# The retro-review on the stored zarr-python run, one container at a time inside a slot of the machine's slot script.
# Usage: run.sh <scratch folder> <slot script>
set -euo pipefail
scratch=$1
heavy=$2
here=$(cd "$(dirname "$0")" && pwd)
cd "$here/../../engine"
echo "== start, load $(cut -d' ' -f1-3 /proc/loadavg), $(date -u +%H:%M:%S)"
"$heavy" uv run python "$here/retro.py" run "$HOME/blamingo-runs/zarr-developers__zarr-python/v1" \
  --scratch "$scratch" --out "$here"
echo "== done, load $(cut -d' ' -f1-3 /proc/loadavg), $(date -u +%H:%M:%S)"
