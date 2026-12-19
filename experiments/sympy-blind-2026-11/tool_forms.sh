#!/bin/bash
# Runs sympy's documented lint, type and code-quality commands, in every common form, through the shell of a
# `workspace --shell ContainerShell` (the agent's own shell), and prints each line's exit and the end of its output.
# usage: tool_forms.sh <shell program printed by workspace>
set -uo pipefail
shell=$1
lines=(
  "python --version"
  "command -v python ruff mypy flake8 slotscheck sphinx-lint pytest"
  "ruff --version"
  "python -m ruff --version"
  "/opt/venv/bin/python -m ruff --version"
  "ruff check sympy"
  "python -m ruff check sympy"
  "flake8 --version"
  "python -m flake8 --version"
  "mypy --version"
  "python -m mypy --version"
  "/opt/venv/bin/python -m mypy --version"
  "slotscheck --version"
  "python -m slotscheck --version"
  "sphinx-lint --version"
  "python bin/test quality"
  "bin/test quality"
  "/opt/venv/bin/python bin/test quality"
  "python -We:invalid -We::SyntaxWarning -m compileall -f -q sympy/"
  "test ! -f bin/test_setup.py || python bin/test_setup.py"
  "test ! -f bin/slotscheck || python bin/slotscheck"
  "mypy sympy"
  "uv --version"
  "make --version"
  "tox --version"
  "nox --version"
  "pre-commit --version"
)
for line in "${lines[@]}"; do
  start=$(date +%s)
  out=$("$shell" --line "$line" 2>&1); code=$?
  echo "=== [$code, $(( $(date +%s) - start )) s] $line"
  echo "$out" | tail -4
done
