#!/bin/bash
# sentry-python run v3 (mined already) under decision 188's images: validate its seeded sample (all 50 Candidates) at
# --jobs 2, split, the gate's record and its known answer. Run under the orchestrator's slot-3 lock.
set -uo pipefail
export PATH=$HOME/.local/bin:$PATH
R=$HOME/blamingo-runs/getsentry__sentry-python/v3
OUT=$HOME/blamingo-orch/.claude/worktrees/agent-a55f2db1fe840f420/experiments/sentry-python-blind-2026-11/runs
LOG=$HOME/blamingo-runs/sentry226/validate-v3.log
samples=$HOME/blamingo-runs/sentry226/validate-v3-load.txt
stamp() { echo "$1 $(date -u +%FT%TZ) load $(cut -d' ' -f1-3 /proc/loadavg) free $(df -h / | awk 'NR==2{print $4}')"; }
( while true; do stamp sample; sleep 300; done ) >> "$samples" &
sampler=$!
trap 'kill $sampler' EXIT
cd $HOME/blamingo-orch/.claude/worktrees/agent-a55f2db1fe840f420/engine
{ stamp start; echo "engine $(git rev-parse --short HEAD)"; /usr/bin/time -f "%e s" uv run blamingo-engine validate --run "$R" --sample 120 --seed 20261119 --jobs 2; stamp end; } >> "$LOG" 2>&1
uv run blamingo-engine split --run "$R" --seed 20261118 --held-out 0.5 > "$OUT/split.txt" 2>&1
uv run blamingo-engine gate --run "$R" --show > "$OUT/gate-show.txt" 2>&1
{ stamp start; uv run python ../experiments/sentry-python-blind-2026-11/known_answer.py "$R" 8215; stamp end; } > "$OUT/known-answer.txt" 2>&1
stamp done >> "$LOG"
