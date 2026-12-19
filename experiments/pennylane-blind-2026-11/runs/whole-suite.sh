#!/usr/bin/env bash
# One whole-suite run, `pytest -n auto tests` as a developer runs it, in the prepared image of task 10501 on its sealed
# workspace, at 2 CPUs, the config's PYTEST_ADDOPTS and the given memory limit, through the heavy-job slot script.
# Prints time, peak memory and the summary.
# Usage: whole-suite.sh <memory, such as 24g> [pytest -n value, default auto]
set -euo pipefail
memory=$1 workers=${2:-auto}
dir=$HOME/blamingo-orch/.claude/worktrees/agent-aac0a8ede038315ac/experiments/pennylane-blind-2026-11
heavy=/tmp/claude-1000/-home-ubuntu-blamingo-orch/750d26dd-6446-4fda-8fc9-c2e757381555/scratchpad/heavy
"$heavy" bash "$dir/probe_run.sh" /unused x blamingo-env/pennylaneai__pennylane:a736ba211e2f6e60 /var/tmp/pl226-ws10501 "$memory" \
  python -m pytest -n "$workers" -q -p no:cacheprovider tests
