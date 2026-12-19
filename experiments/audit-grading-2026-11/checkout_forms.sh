#!/usr/bin/env bash
# checkout_forms.sh <runs folder> <task id> <workspace folder> <line>...: builds the sealed ContainerShell workspace
# of a task with the engine, on a copy of a stored run, and runs each line through the agent's own shell. Run it from
# engine/ through the machine's slot script; it removes nothing it did not make.
set -euo pipefail
runs="$1"
task="$2"
ws="$3"
shift 3
repo="${task%-*}"
out=$(BLAMINGO_RUNS="$runs" uv run --quiet blamingo-engine workspace --run "$runs/$repo/v1" --task "$task" --out "$ws" \
  --shell ContainerShell --keep-images)
echo "$out" | grep -E "^(workspace|sealed|image|shell)"
shell=$(echo "$out" | sed -n 's/^shell: //p')
for line in "$@"; do
  echo "\$ $line"
  "$shell" --line "$line" 2>&1 | sed 's/^/  /' || true
done
