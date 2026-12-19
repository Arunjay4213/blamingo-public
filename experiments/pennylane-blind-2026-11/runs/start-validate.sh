#!/usr/bin/env bash
# PennyLane's Validate, run through the machine's heavy-job slot script (orchestrator's rule of 2026-11-19 03:17 UTC: at
# most two heavy jobs on a Linux VM at once, `--jobs 2` at most inside a slot), with the load and free space logged every
# 5 minutes while it runs.
# Usage: bash start-validate.sh [validate options such as --again IDS --why TEXT]   (run inside tmux pl226-validate)
set -euo pipefail
engine=$HOME/blamingo-orch/.claude/worktrees/agent-aac0a8ede038315ac/engine
run=$HOME/blamingo-runs/PennyLaneAI__pennylane/v1
logs=$HOME/blamingo-runs/pl226
heavy=/tmp/claude-1000/-home-ubuntu-blamingo-orch/750d26dd-6446-4fda-8fc9-c2e757381555/scratchpad/heavy
export PATH=$HOME/.local/bin:$PATH
free_gb() { df --output=avail -BG / | tail -n 1 | tr -dc '0-9'; }
(
  while true; do
    echo "$(date -u +%FT%TZ) load $(cut -d' ' -f1-3 /proc/loadavg), free $(free_gb) GB" >> "$logs/validate-load.log"
    sleep 300
  done
) &
sampler=$!
cd "$engine"
start=$(date +%s)
"$heavy" uv run blamingo-engine validate --run "$run" --jobs 2 "$@" 2>&1 | tee -a "$logs/validate.log"
echo "validate took $(( $(date +%s) - start )) s, waiting for a slot included" | tee -a "$logs/validate.log"
kill "$sampler"
echo "$(date -u +%FT%TZ) end: load $(cut -d' ' -f1-3 /proc/loadavg), free $(free_gb) GB" | tee -a "$logs/validate-load.log"
