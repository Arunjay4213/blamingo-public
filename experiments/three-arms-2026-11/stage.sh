#!/usr/bin/env bash
# One paid command of #267 (PLAN.md section 9). Each is posted on #267 before it starts.
# usage: stage.sh sentry|tox pilot|main ab|c <round> <cap in USD>
#   ab: arms A and B on claude-sonnet-5-5, interleaved in one run-set; c: arm C on claude-opus-5-5.
#   <round> is run-set's --attempts: round k runs after round k-1 is Graded, so the commands alternate ab, c, ab, c.
# Every arm: effort medium, Foundry, the pinned Claude Code, ContainerShell with the test command not named, Prepared,
# the agent config's $1.00 and 30 turns, the repo's attempt time limit, --jobs 2. Run inside one machine slot:
#   flock /tmp/claude-1000/blamingo-heavy-slots/slot-3.lock bash stage.sh ...
# THREE_RUNS names another runs folder, such as a scratch copy, for the no-cost check: a cap below the agent config's
# $1.00 per attempt starts nothing and ends StoppedByBudget (exit 2), and writes only the copy's run.json and logs.
set -euo pipefail
export PATH=$HOME/.local/bin:$PATH
EXP=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$EXP/../.." && pwd)
RUNS=${THREE_RUNS:-$HOME/blamingo-runs}
case "$1" in
  sentry) R=$RUNS/getsentry__sentry-python/v3; V=sentry-write-tests; TASKS=$EXP/sentry-tasks.txt ;;
  tox) R=$RUNS/tox-dev__tox/v2; V=tox-write-tests; TASKS=$EXP/tox-tasks.txt ;;
  *) echo "usage: $0 sentry|tox pilot|main ab|c <round> <cap>"; exit 1 ;;
esac
case "$2" in
  pilot) LIST=$(grep -v '^#' "$TASKS" | head -n 6 | paste -sd, -); P=three-pilot- ;;
  main) LIST=$(grep -v '^#' "$TASKS" | paste -sd, -); P=three- ;;
  *) echo "usage: $0 sentry|tox pilot|main ab|c <round> <cap>"; exit 1 ;;
esac
LOGS=$RUNS/three267/$1
mkdir -p "$LOGS"
LOG=$LOGS/$2-$3-round$4.log
COMMON=(--run "$R" --tasks "$LIST" --attempts "$4" --max-cost "$5" --effort medium --jobs 2)
cd "$ROOT/engine"
echo "=== start $(date -u +%FT%TZ) engine $(git rev-parse --short HEAD) load $(cut -d' ' -f1-3 /proc/loadavg) free $(df -h / | awk 'NR==2{print $4}')" >> "$LOG"
set +e
case "$3" in
  ab) uv run blamingo-engine run-set "${COMMON[@]}" --model claude-sonnet-5-5 \
        --arm "${P}a=none,ContainerShell" --arm "${P}b=$V,ContainerShell" >> "$LOG" 2>&1 ;;
  c) uv run blamingo-engine run-set "${COMMON[@]}" --model claude-opus-5-5 \
        --arm "${P}c=none,ContainerShell" >> "$LOG" 2>&1 ;;
  *) echo "usage: $0 sentry|tox pilot|main ab|c <round> <cap>"; exit 1 ;;
esac
code=$?
set -e
echo "=== exit $code $(date -u +%FT%TZ) load $(cut -d' ' -f1-3 /proc/loadavg)" >> "$LOG"
exit "$code"
