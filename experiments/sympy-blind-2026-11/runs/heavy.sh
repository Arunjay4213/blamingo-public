#!/bin/bash
# Runs one engine command on the sympy run through the orchestrator's slot script, and writes the load and the time
# beside it. usage: heavy.sh <log file> <engine subcommand> [args...]   (`--run` is added)
set -euo pipefail
log=$1
shift
engine=$HOME/blamingo-orch/.claude/worktrees/agent-a1e3de129ab9b5076/engine
run=$HOME/blamingo-runs/sympy__sympy/v1
heavy=/tmp/claude-1000/-home-ubuntu-blamingo-orch/750d26dd-6446-4fda-8fc9-c2e757381555/scratchpad/heavy
export PATH=$HOME/.local/bin:$PATH
echo "queued for a slot: $(date -u +%FT%TZ) load1 $(cut -d' ' -f1 /proc/loadavg)" >> "$log"
cd "$engine"
set +e
"$heavy" bash -c 'echo "start: $(date -u +%FT%TZ) load1 $(cut -d" " -f1 /proc/loadavg)" >> "$1"; s=$(date +%s); uv run blamingo-engine "$3" --run "$2" "${@:4}" >> "$1" 2>&1; c=$?; echo "end: $(date -u +%FT%TZ) load1 $(cut -d" " -f1 /proc/loadavg) exit $c seconds $(( $(date +%s) - s ))" >> "$1"; exit $c' _ "$log" "$run" "$@" 2>> "$log"
