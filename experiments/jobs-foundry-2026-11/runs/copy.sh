#!/usr/bin/env bash
# The scratch copy of issue #212: run.json, the task files and the mirror of the stored zarr-python run v1. The stored
# run is only read.
set -euo pipefail
SRC=$HOME/blamingo-runs/zarr-developers__zarr-python
DST=$HOME/blamingo-runs/jobs-foundry/zarr-developers__zarr-python
test ! -e "$DST"
mkdir -p "$DST/v1"
cp -a "$SRC/mirror.git" "$DST/mirror.git"
cp -a "$SRC/v1/run.json" "$DST/v1/run.json"
cp -a "$SRC/v1/tasks" "$DST/v1/tasks"
echo "copied: $(ls "$DST/v1/tasks" | wc -l) task files, run.json sha256 $(sha256sum "$DST/v1/run.json" | cut -c1-16)"
