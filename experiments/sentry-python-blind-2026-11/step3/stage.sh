#!/usr/bin/env bash
# One stage of #226 step 3 on sentry-python's run v3, each planned on #226 before it starts.
# usage: stage.sh cost|baseline|grade|gap|pilot|proof <cap in USD, for the paid stages>
# Every agent arm: claude-sonnet-5-5, effort medium, Foundry (decision 172), ContainerShell with the test command not
# named (as #190, #216 and server/ run), Prepared, the agent config's limits ($1.00, 30 turns) and the repo's 2,340 s,
# --jobs 2 inside the machine slot. Run by runner.sh, which holds slot 3 for the whole loop.
set -euo pipefail
export PATH=$HOME/.local/bin:$PATH
R=$HOME/blamingo-runs/getsentry__sentry-python/v3
HERE=$HOME/blamingo-orch/.claude/worktrees/agent-a63f6f22c537c4ea5
EXP=$HERE/experiments/sentry-python-blind-2026-11/step3
LOGS=$HOME/blamingo-runs/sentry226/step3
mkdir -p "$LOGS" "$EXP/runs"
LOG=$LOGS/$1.log
tasks_of() { grep -v '^#' "$1" | paste -sd, -; }
stamp() { echo "=== $1 $(date -u +%FT%TZ) load $(cut -d' ' -f1-3 /proc/loadavg) free $(df -h / | awk 'NR==2{print $4}')"; }
AGENT=(--model claude-sonnet-5-5 --effort medium --jobs 2)
cd "$HERE/engine"

# Runs one engine command with the load sampled every 5 minutes, and stops it (SIGINT, which run-set and prove resume
# from) when / has under 6 GB free.
engine() {
  ( while true; do stamp sample; sleep 300; done ) >> "$LOG" &
  local sampler=$!
  uv run blamingo-engine "$@" >> "$LOG" 2>&1 &
  local pid=$!
  while kill -0 "$pid" 2>/dev/null; do
    if (( $(df --output=avail / | tail -1 | tr -d ' ') < 6 * 1024 * 1024 )); then
      stamp "under 6 GB free, stopping" >> "$LOG"
      kill -INT "$pid"
    fi
    sleep 20
  done
  set +e
  wait "$pid"
  local code=$?
  set -e
  kill "$sampler"
  return "$code"
}

stamp "start engine $(git rev-parse --short HEAD); stage $1; cap ${2:--}" >> "$LOG"
set +e
case "$1" in
  cost)
    engine run-set --run "$R" --tasks "$(tasks_of "$EXP/cost-tasks.txt")" --attempts 1 --max-cost "$2" "${AGENT[@]}" \
      --arm sonnet-working=none,ContainerShell ;;
  baseline)
    engine run-set --run "$R" --tasks "$(tasks_of "$EXP/working-tasks.txt")" --attempts 3 --max-cost "$2" "${AGENT[@]}" \
      --arm sonnet-working=none,ContainerShell ;;
  grade)
    engine gate --run "$R" --label sonnet-working --jobs 2 \
      && uv run blamingo-engine gate --run "$R" --show > "$EXP/runs/baseline-gate-show.txt" 2>&1 \
      && uv run blamingo-engine signals --run "$R" --label sonnet-working --json "$EXP/runs/baseline-signals.json" \
           > "$EXP/runs/baseline-signals.txt" 2>&1 \
      && uv run blamingo-engine report --run "$R" > "$EXP/runs/baseline-report.txt" 2>&1 ;;
  gap)
    uv run blamingo-engine gap --run "$R" --label sonnet-working --variant sentry-gap-rule --json "$EXP/gap.json" \
      > "$EXP/runs/gap.txt" 2>&1 ;;
  pilot)
    engine run-set --run "$R" --tasks "$(tasks_of "$EXP/pilot-tasks.txt")" --attempts 2 --max-cost "$2" "${AGENT[@]}" \
      --arm pilot-none=none,ContainerShell --arm pilot-fix=sentry-gap-rule,ContainerShell ;;
  proof)
    engine prove --run "$R" --outcome Gate --fix-variant sentry-gap-rule --shell ContainerShell --max-cost "$2" \
      "${AGENT[@]}" ;;
  *) echo "usage: $0 cost|baseline|grade|gap|pilot|proof <cap>"; exit 1 ;;
esac
code=$?
set -e
stamp "exit $code" >> "$LOG"
exit "$code"
