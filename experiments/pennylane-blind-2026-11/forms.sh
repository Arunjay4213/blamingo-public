#!/usr/bin/env bash
# Each common form of the repo's documented lint, format and module-boundary commands, run through an agent's shell
# (`workspace --shell ContainerShell`), with its exit and the first lines it prints (audit part 4, item 1).
# Usage: forms.sh <shell program>
set -uo pipefail
shell=$1
lines=(
  'black --version'
  'python -m black --version'
  '/opt/venv/bin/python -m black --version'
  'isort --version-number'
  'python -m isort --version-number'
  '/opt/venv/bin/python -m isort --version-number'
  'pylint --version'
  'python -m pylint --version'
  '/opt/venv/bin/python -m pylint --version'
  'tach --version'
  'python -m tach --version'
  '/opt/venv/bin/python -m tach --version'
  'python3 -m pylint --version'
  'uv run pylint --version'
  'make format check=1'
  'make lint'
  'pre-commit --version'
  'pre-commit run --files pennylane/wires.py'
  'ls -ld .venv ../.venv'
  'black --config ./pyproject.toml --check pennylane/wires.py'
  'isort --settings-path ./pyproject.toml --check pennylane/wires.py'
  'pylint -rn -sn --persistent=n --rcfile=.pylintrc pennylane/wires.py'
  'tach check'
  'python -c "import jax, torch; print(jax.__version__, torch.__version__)"'
  'python -m pytest -q -p no:cacheprovider tests/test_wires.py'
)
for line in "${lines[@]}"; do
  out=$("$shell" --line "$line" 2>&1)
  code=$?
  echo "== $line"
  echo "   exit $code: $(printf '%s' "$out" | head -n 4 | tr '\n' '|' | cut -c1-400)"
done
