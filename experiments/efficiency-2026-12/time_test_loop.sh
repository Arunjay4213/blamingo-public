#!/usr/bin/env bash
# For each suite, holding the golden lock: the old command (one process), then right after it the new one (parallel),
# each started only once the 1-minute load is under 4, with its wall time, the load before and after, and its output.
# Usage: time_test_loop.sh <repo checkout> <out folder> [suite ...]
set -euo pipefail
repo=$1
shift
out=$1
shift
suites=("$@")
(( ${#suites[@]} )) || suites=(connector vault-repo probes server auditor)
mkdir -p "$out"

load() { cut -d' ' -f1 /proc/loadavg; }
wait_quiet() {
  until awk '{exit !($1 < 4)}' /proc/loadavg; do sleep 10; done
}

timed() {
  local name=$1 folder=$2
  shift 2
  local began ended status=0
  wait_quiet
  echo "$name load_before=$(load) at=$(date -u +%H:%M:%SZ)" >> "$out/times.txt"
  began=$(date +%s.%N)
  (cd "$repo/$folder" && "$@") > "$out/$name.log" 2>&1 || status=$?
  ended=$(date +%s.%N)
  echo "$name exit=$status seconds=$(echo "$ended - $began" | bc) load_after=$(load)" >> "$out/times.txt"
}

exec {lock}>/var/tmp/golden-check.lock
for suite in "${suites[@]}"; do
  flock "$lock"
  case "$suite" in
    auditor)
      timed auditor-before auditor uv run python -m unittest discover -s tests -t .
      timed auditor-after auditor uv run python "$repo/tools/run_tests.py" tests ;;
    probes)
      timed probes-before auditor uv run python -m unittest discover -s probes -t .
      timed probes-after auditor uv run python "$repo/tools/run_tests.py" probes ;;
    connector)
      timed connector-before connector uv run python -m unittest discover -s tests -t .
      timed connector-after connector uv run python "$repo/tools/run_tests.py" tests ;;
    vault-repo)
      timed vault-repo-before vault-repo python3 -m unittest discover -s tests -t .
      timed vault-repo-after vault-repo python3 "$repo/tools/run_tests.py" tests ;;
    server)
      timed server-before server uv run pytest -q -p no:slowest_first
      timed server-after server uv run pytest -q -n auto --dist worksteal ;;
  esac
  flock -u "$lock"
done
