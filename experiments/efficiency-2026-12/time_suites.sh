#!/usr/bin/env bash
# Times each of our own test suites once, one after another, with the wall time,
# CPU time and peak memory of /usr/bin/time -v and the slowest tests.
# Usage: time_suites.sh <repo checkout> <output folder>
set -euo pipefail

repo="$1"
out="$2"
mkdir -p "$out"

machine() {
  echo "host=$(hostname) cores=$(nproc) mem_gb=$(free -g | awk '/Mem:/{print $2}')"
  echo "load=$(cut -d' ' -f1-3 /proc/loadavg) at=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
}

run_suite() {
  local name="$1" dir="$2"
  shift 2
  {
    echo "suite=$name dir=$dir"
    echo "commit=$(git -C "$repo" rev-parse HEAD)"
    machine
    echo "command=$*"
  } > "$out/$name.meta"
  (cd "$repo/$dir" && /usr/bin/time -v -o "$out/$name.time" "$@") > "$out/$name.log" 2>&1 || echo "exit=$?" >> "$out/$name.meta"
  machine | sed 's/^/after_/' >> "$out/$name.meta"
}

for dir in auditor server connector; do
  (cd "$repo/$dir" && /usr/bin/time -v -o "$out/sync-$dir.time" uv sync --frozen) > "$out/sync-$dir.log" 2>&1
done

run_suite auditor-tests auditor uv run python -m unittest discover -s tests -t . --durations 30
run_suite auditor-probes auditor uv run python -m unittest discover -s probes -t . --durations 30
run_suite connector-tests connector uv run python -m unittest discover -s tests -t . --durations 20
run_suite vault-repo-tests vault-repo python3 -m unittest discover -s tests -t . --durations 20
run_suite server-tests server uv run pytest -q --durations=30
