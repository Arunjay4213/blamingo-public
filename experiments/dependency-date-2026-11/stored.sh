#!/usr/bin/env bash
# Stored tox results in images of the new rule, on a scratch copy of tox v1; run from engine/.
# Usage: stored.sh prep | validate | grades | verdicts | clean. Run validate and grades inside a machine slot.
set -euo pipefail
copy=/var/tmp/a245s-runs
run=$copy/tox-dev__tox/v1
here=../experiments/dependency-date-2026-11
rejected=(3990 4095 4109 4126 4349 4401 4419 4292 4277)
graded=(tox-dev__tox-4120 tox-dev__tox-4162 tox-dev__tox-4291 tox-dev__tox-4326 tox-dev__tox-4328 tox-dev__tox-4390)
case "$1" in
  prep)
    test ! -e "$copy"
    mkdir -p "$copy/tox-dev__tox"
    cp -r "$HOME/blamingo-runs/tox-dev__tox/v1" "$run"
    cp -r "$HOME/blamingo-runs/tox-dev__tox/mirror.git" "$copy/tox-dev__tox/"
    python3 -I "$here/stored_reset.py" "$run" "${rejected[@]}" ;;
  validate)
    echo "load at start: $(cut -d' ' -f1-3 /proc/loadavg) at $(date -u +%H:%M:%S)"
    BLAMINGO_RUNS=$copy uv run blamingo-engine validate --run "$run" --jobs 1
    echo "load at end: $(cut -d' ' -f1-3 /proc/loadavg) at $(date -u +%H:%M:%S)" ;;
  grades)
    echo "load at start: $(cut -d' ' -f1-3 /proc/loadavg) at $(date -u +%H:%M:%S)"
    BLAMINGO_RUNS=$copy uv run python "$here/stored_grades.py" "$run" "${@:2}" "${graded[@]}"
    echo "load at end: $(cut -d' ' -f1-3 /proc/loadavg) at $(date -u +%H:%M:%S)" ;;
  verdicts)
    python3 -I "$here/stored_verdicts.py" "$run" "$HOME/blamingo-runs/tox-dev__tox/v1" "${rejected[@]}" ;;
  clean)
    rm -rf /var/tmp/a245s-runs ;;
esac
