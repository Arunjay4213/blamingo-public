#!/bin/bash
# Validate mne-python's sample of 120 (decision 184) with one job, inside a slot of the machine's heavy-job script.
# One job, not two: each base commit has its own image (decision 186), images build one at a time, and the next one
# builds while a task runs, so a second job gains little and would hold up to 5 of this repo's images (4.3 GB each)
# at once, above the 4 allowed; one job holds at most 3. Also: with the load and free disk
# sampled every 5 minutes beside it. A guard stops Validate (Ctrl-C) when / has under 10 GB free, so no new image is
# built then; the same command resumes it, since unfinished tasks stay Candidates.
# Usage: validate.sh <log name>
set -euo pipefail
export PATH=$HOME/.local/bin:$PATH
logs=$HOME/blamingo-runs/mne226
run=$HOME/blamingo-runs/mne-tools__mne-python/v1
heavy=/tmp/claude-1000/-home-ubuntu-blamingo-orch/750d26dd-6446-4fda-8fc9-c2e757381555/scratchpad/heavy
( while true; do echo "$(date -u +%FT%TZ) load $(cut -d' ' -f1-3 /proc/loadavg) free $(df -BG --output=avail / | tail -1 | tr -d ' ')"; sleep 300; done ) >> "$logs/$1.load" &
sampler=$!
( while true; do
    if (( $(df --output=avail / | tail -1 | tr -d ' ') < 10 * 1024 * 1024 )); then
      echo "$(date -u +%FT%TZ) under 10 GB free on /, stopping validate" >> "$logs/$1.load"
      pkill -INT -f "blamingo-engine validate --run $run" || true
      break
    fi
    sleep 20
  done ) &
guard=$!
cd $HOME/blamingo-orch/.claude/worktrees/agent-a8d1be1166f4b1ad2/engine
# The brief's start rule had the 1-minute load under 6; the machine's slot script (03:17 UTC) took its place, so only
# the free disk is waited for: at least 12 GB.
until (( $(df --output=avail / | tail -1 | tr -d ' ') >= 12 * 1024 * 1024 )); do
  sleep 30
done
{ date -u; uptime; df -h / | tail -1; git log --oneline -1; time "$heavy" uv run blamingo-engine validate --run "$run" --sample 120 --seed 20261119 --jobs 1; date -u; uptime; } > "$logs/$1.log" 2>&1 || true
kill "$sampler" "$guard" 2>/dev/null || true
