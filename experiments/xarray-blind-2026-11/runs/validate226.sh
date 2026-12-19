#!/bin/bash
# Validate the seeded sample of 120 of xarray's Candidates (seed 20261119, the orchestrator's sample rule) with --jobs 2 inside one of the machine's two heavy slots (the orchestrator's rule of
# 2026-11-19 03:17 UTC, which replaced the brief's wait for a load under 6 and allows --jobs 2 in a slot; the first
# task took 291 s at --jobs 1), once / has at least 12 GB free, with load and free space logged every 5 minutes.
# bash validate226.sh   (run in tmux session xarray226-validate)
set -euo pipefail
export PATH=$HOME/.local/bin:$PATH
run=$HOME/blamingo-runs/pydata__xarray/v1
logs=$HOME/blamingo-runs/xarray226
engine=$HOME/blamingo-orch/.claude/worktrees/agent-a537fe2ee2580960f/engine
heavy=/tmp/claude-1000/-home-ubuntu-blamingo-orch/750d26dd-6446-4fda-8fc9-c2e757381555/scratchpad/heavy
until [ "$(df -B1G --output=avail / | tail -1)" -ge 12 ]; do
  echo "waiting $(date -u +%FT%TZ) for disk: free $(df -h --output=avail / | tail -1)"
  sleep 30
done
(while true; do
   echo "$(date -u +%FT%TZ) load $(cut -d' ' -f1-3 /proc/loadavg) free $(df -h --output=avail / | tail -1)"
   sleep 300
 done) >> "$logs/validate-load.log" &
sampler=$!
echo "validate queued for a slot $(date -u +%FT%TZ): load $(cut -d' ' -f1-3 /proc/loadavg); free $(df -h --output=avail / | tail -1)"
cd "$engine"
"$heavy" bash -c 'echo "validate start $(date -u +%FT%TZ): load $(cut -d" " -f1-3 /proc/loadavg)"; s=$(date +%s);
  uv run blamingo-engine validate --run "$0" --sample 120 --seed 20261119 --jobs "${JOBS:-2}" --retry-image-builds || echo "validate exit $?";
  echo "validate end $(date -u +%FT%TZ), $(( $(date +%s) - s )) s: load $(cut -d" " -f1-3 /proc/loadavg)"' "$run"
kill "$sampler"
