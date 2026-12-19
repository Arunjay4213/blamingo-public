#!/usr/bin/env bash
# lint_forms.sh <runs folder> <task id> <workspace folder>: builds the sealed ContainerShell workspace of a task with
# the engine, runs every common form of the repo's lint and type commands through the agent's own shell, then removes
# the images it built. Run from engine/ on a Linux VM, on a copy of a stored run (BLAMINGO_RUNS), never on the run itself.
set -euo pipefail
runs="$1"
task="$2"
ws="$3"
repo="${task%-*}"
run="$runs/$repo/v1"
out=$(BLAMINGO_RUNS="$runs" uv run --quiet blamingo-engine workspace --run "$run" --task "$task" --out "$ws" \
  --shell ContainerShell --keep-images)
echo "$out"
shell=$(echo "$out" | sed -n 's/^shell: //p')
image=$(jq -r .image "$ws.tools/spec.json" 2>/dev/null || true)
forms=(
  "ruff --version"
  "python -m ruff --version"
  "/opt/venv/bin/python -m ruff --version"
  "uv run ruff --version"
  "ruff check src | tail -n 1"
  "mypy --version"
  "python -m mypy --version"
  "/opt/venv/bin/python -m mypy --version"
  "uv run mypy --version"
  "uv run --frozen mypy --version"
  "uv run python -m mypy --version"
  "just --version"
  "just typecheck 2>&1 | tail -n 1"
  "uv run --frozen mypy 2>&1 | tail -n 1"
  "/opt/venv/bin/python -m mypy 2>&1 | tail -n 1"
  "python -m mypy 2>&1 | tail -n 1"
  "tox -e fix 2>&1 | tail -n 3"
  "python -m tox -e fix 2>&1 | tail -n 3"
)
for line in "${forms[@]}"; do
  echo "\$ $line"
  "$shell" --line "$line" 2>&1 | sed 's/^/  /' || true
done
echo "images used: $image"
