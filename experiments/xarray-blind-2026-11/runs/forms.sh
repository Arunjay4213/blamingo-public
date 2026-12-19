#!/bin/bash
# Addendum check 1: every common form of the repo's documented lint, format and type commands, run through the agent's
# own shell of a workspace (`workspace --shell ContainerShell`), one container call per form, with its exit code.
# bash forms.sh <workspace tools shell>
set -uo pipefail
shell=$1
forms=(
  "ruff --version"
  "python -m ruff --version"
  "/opt/venv/bin/python -m ruff --version"
  "ruff check --no-fix xarray/core/dataarray.py"
  "ruff format --check xarray/core/dataarray.py"
  "mypy --version"
  "python -m mypy --version"
  "/opt/venv/bin/python -m mypy --version"
  "black --version"
  "python -m black --version"
  "/opt/venv/bin/python -m black --version"
  "pre-commit --version"
  "pre-commit run --all-files"
  "pixi --version"
  "pixi exec pre-commit run --all-files"
  "pixi run -e test-py314-with-typing -- python -m mypy"
  "uv run mypy --version"
)
for form in "${forms[@]}"; do
  out=$("$shell" --line "$form" 2>&1 | tail -n 3 | tr '\n' ' ' | cut -c1-300)
  echo "[$form] -> $out"
done
