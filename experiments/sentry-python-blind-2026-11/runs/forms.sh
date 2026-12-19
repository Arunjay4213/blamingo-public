#!/bin/bash
# Addendum check 1: the repo's documented lint, format and type commands in every common form, in the agent's
# ContainerShell, each with its exit code and the version it runs. Usage: forms.sh <shell program>
set -uo pipefail
S="$1"
run() {
  echo "=== $1"
  "$S" --line "$1" 2>&1 | grep -v '^warning: `VIRTUAL_ENV' | tail -n 3
}
run 'ruff --version'
run 'python -m ruff --version'
run '/opt/venv/bin/python -m ruff --version'
run 'uv run ruff --version'
run 'mypy --version'
run 'python -m mypy --version'
run '/opt/venv/bin/python -m mypy --version'
run 'uv run mypy --version'
run 'uv run --group typing mypy --version'
run 'black --version'
run 'python -m black --version'
run 'typos --version'
run 'uv run typos --version'
run 'pre-commit --version'
run 'uv run pre-commit run --all-files ruff-check'
run 'tox --version'
run 'uv run tox --version'
run 'uv run tox -e py3.14-common -- tests/test_basics.py -k test_auto_enabling'
run 'TESTPATH=tests/test_basics.py uv run tox -e py3.14-common'
run 'make --version'
run 'uv run ruff check tests sentry_sdk; echo exit=$?'
run 'uv run ruff format --check tests sentry_sdk; echo exit=$?'
run 'uv run python scripts/find_raise_from_none.py; echo exit=$?'
run 'python scripts/find_raise_from_none.py; echo exit=$?'
run 'uv run python -m pytest --version'
run 'uv run pytest --version'
run 'python -m pytest --version'
