#!/usr/bin/env bash
# One paid stage of #216, step 2, on tox's run v1, as posted on #216 before any attempt.
# usage: stage216.sh baseline|pilot|proof <cap in USD>
# The cap is the stage's share of step 2's $75, plus what earlier stages left; run-set holds it whatever attempts cost.
# Every arm: claude-opus-5-5, effort medium, Foundry, ContainerShell (as #190 and server/ run), --jobs 3 (decision 168's
# default for a repo not measured), the agent config's per-attempt limits ($1.00, 30 turns, tox's 1,320 s).
set -euo pipefail
export PATH=$HOME/.local/bin:$PATH
R=$HOME/blamingo-runs/tox-dev__tox/v1
HERE=$HOME/blamingo-orch/.claude/worktrees/w216-step2
EXP=$HERE/experiments/blind-loop-2026-11
LOG=$HOME/blamingo-runs/blind216/$1.log
mkdir -p $HOME/blamingo-runs/blind216
tasks_of() { grep -v '^#' "$1" | paste -sd, -; }
case "$1" in
  baseline) SET=(--set working --attempts 1); ARMS=(--arm opus-working=none,ContainerShell) ;;
  pilot) SET=(--tasks "$(tasks_of "$EXP/pilot-tasks.txt")" --attempts 1)
         ARMS=(--arm pilot-none=none,ContainerShell --arm pilot-rule=tox-gap-rule,ContainerShell) ;;
  proof) SET=(--tasks "$(tasks_of "$EXP/heldout-tasks.txt")" --attempts 2)
         ARMS=(--arm proof-none=none,ContainerShell --arm proof-rule=tox-gap-rule,ContainerShell) ;;
  *) echo "usage: $0 baseline|pilot|proof <cap>"; exit 1 ;;
esac
cd "$HERE/engine"
echo "=== start $(date -u +%FT%TZ) engine $(git rev-parse --short HEAD); stage $1; cap $2; $(df -h / | tail -1); load $(cut -d' ' -f1-3 /proc/loadavg)" >> "$LOG"
set +e
uv run blamingo-engine run-set --run "$R" "${SET[@]}" --max-cost "$2" --jobs 3 \
  --model claude-opus-5-5 --effort medium "${ARMS[@]}" >> "$LOG" 2>&1
code=$?
set -e
echo "=== exit $code $(date -u +%FT%TZ); $(df -h / | tail -1); load $(cut -d' ' -f1-3 /proc/loadavg)" >> "$LOG"
exit "$code"
