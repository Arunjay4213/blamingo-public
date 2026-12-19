#!/usr/bin/env bash
# The paid commands of one stage of #267 (PLAN.md section 9), alternating by round: A and B's round k, then C's round k.
# Each command holds machine slot 3 while it runs. A stop that is not Completed ends the sequence; running the same
# go.sh again resumes, because run-set skips Graded cells.
# usage: go.sh sentry|tox pilot|main <cap per round for A and B> <cap per round for C>
set -euo pipefail
EXP=$(cd "$(dirname "$0")" && pwd)
SLOT=/tmp/claude-1000/blamingo-heavy-slots/slot-3.lock
case "$2" in
  pilot) ROUNDS=2 ;;
  main) ROUNDS=3 ;;
  *) echo "usage: $0 sentry|tox pilot|main <cap ab> <cap c>"; exit 1 ;;
esac
for round in $(seq 1 "$ROUNDS"); do
  flock "$SLOT" bash "$EXP/stage.sh" "$1" "$2" ab "$round" "$3"
  flock "$SLOT" bash "$EXP/stage.sh" "$1" "$2" c "$round" "$4"
done
