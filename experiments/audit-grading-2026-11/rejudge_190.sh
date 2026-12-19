#!/usr/bin/env bash
# rejudge_190.sh <runs copy>: #190's proof judged by `prove --no-run`, as run and with --set-aside ToolToldMissing, on a
# scratch copy of the stored runs (task files and run.json). Run from engine/. Starts no agent and calls no model.
set -euo pipefail
export PATH="$HOME/.local/bin:$PATH"
export BLAMINGO_RUNS="$1"
run="$1/zarr-developers__zarr-python/v1"
here="$(cd "$(dirname "$0")" && pwd)"
judge=(uv run blamingo-engine prove --run "$run" --no-run --baseline lint-none --fix lint-rule --attempts 2 --outcome Gate
       --leave-out "$here/../zarr-lint-rule-2026-11/heldout-left-out.txt")
"${judge[@]}"
echo "exit $?"
echo
"${judge[@]}" --set-aside ToolToldMissing
echo "exit $?"
cp "$run/prove-unplanned.json" "$here/rejudge-190-prove.json"
if [ -e "$run/prove.json" ]; then echo "prove.json written"; else echo "prove.json not written"; fi
