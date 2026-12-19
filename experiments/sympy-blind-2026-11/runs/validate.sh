#!/bin/bash
# Validate sympy at --jobs 2, the most the slot rule allows, through the orchestrator's slot script (at most two heavy jobs on a Linux VM at once, rule of
# 2026-11-19 03:17 UTC), once / has at least 12 GB free. Writes the load and free space at the start, every 5 minutes
# and at the end. usage: validate.sh <log file> [extra validate args]
set -euo pipefail
log=$1
shift
engine=$HOME/blamingo-orch/.claude/worktrees/agent-a1e3de129ab9b5076/engine
run=$HOME/blamingo-runs/sympy__sympy/v1
heavy=/tmp/claude-1000/-home-ubuntu-blamingo-orch/750d26dd-6446-4fda-8fc9-c2e757381555/scratchpad/heavy
export PATH=$HOME/.local/bin:$PATH
sample() { echo "$(date -u +%FT%TZ) load1 $(cut -d' ' -f1 /proc/loadavg) free_root_gb $(df -BG --output=avail / | tail -1 | tr -dc 0-9)"; }
until [ "$(df -BG --output=avail / | tail -1 | tr -dc 0-9)" -ge 12 ]; do
  echo "waiting for disk: $(sample)" >> "$log"; sleep 30
done
echo "queued for a slot: $(sample)" >> "$log"
( while true; do echo "sample: $(sample)" >> "$log.samples"; sleep 300; done ) &
sampler=$!
trap 'kill $sampler' EXIT
cd "$engine"
set +e
"$heavy" bash -c 'echo "start: $(date -u +%FT%TZ) load1 $(cut -d" " -f1 /proc/loadavg)" >> "$1"; s=$(date +%s); uv run blamingo-engine validate --run "$2" --jobs 2 "${@:3}" >> "$1" 2>&1; c=$?; echo "validate exit $c seconds $(( $(date +%s) - s ))" >> "$1"; exit $c' _ "$log" "$run" "$@" 2>> "$log"
code=$?
set -e
echo "end: $(sample) exit $code" >> "$log"
