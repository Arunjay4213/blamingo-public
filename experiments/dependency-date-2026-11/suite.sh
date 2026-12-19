#!/usr/bin/env bash
# tox's whole suite at the 10 seeded bases of item 4 of #234, with images of the new rule, on a scratch copy of the
# stored run; run from engine/ inside a machine slot.
set -euo pipefail
copy=/var/tmp/a245-runs
mkdir -p "$copy/tox-dev__tox/v1"
cp -r "$HOME/blamingo-runs/tox-dev__tox/v1/tasks" "$HOME/blamingo-runs/tox-dev__tox/v1/run.json" "$copy/tox-dev__tox/v1/"
cp -r "$HOME/blamingo-runs/tox-dev__tox/mirror.git" "$copy/tox-dev__tox/"
echo "load at start: $(cut -d' ' -f1-3 /proc/loadavg) at $(date -u +%H:%M:%S)"
BLAMINGO_RUNS=$copy uv run blamingo-engine suite --run "$copy/tox-dev__tox/v1" --pytest-args "-n 2"
cp "$copy/tox-dev__tox/v1/suite.json" ../experiments/dependency-date-2026-11/suite-tox.json
echo "load at end: $(cut -d' ' -f1-3 /proc/loadavg) at $(date -u +%H:%M:%S)"
rm -rf /var/tmp/a245-runs
