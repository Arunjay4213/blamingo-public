#!/bin/bash
# Runs inside python:3.14-slim, with the network for the install only: each pull request's first failed Code Quality
# commit at /fp/<pr>, read only, copied to /tmp/w. Runs every step of CI's Code Quality job there and prints each exit.
# ruff, flake8 and slotscheck are not gate checks; they run with the newest versions before 2026-11-18, which need not
# be what CI ran then. usage (from first_push_checks.md): docker run ... python:3.14-slim bash /first_push_checks.sh
set -uo pipefail
pip install -q --root-user-action=ignore uv >/dev/null 2>&1
uv pip install --quiet --system --exclude-newer 2026-11-18T00:00:00Z mpmath pytest pytest-xdist pytest-timeout \
  pytest-split pytest-doctestplus pytest-run-parallel hypothesis ruff flake8 flake8-comprehensions slotscheck setuptools
ruff --version
for d in /fp/*; do
  pr=$(basename "$d")
  rm -rf /tmp/w && cp -a "$d" /tmp/w && cd /tmp/w
  # The stand-in of engine/repos/sympy__sympy.toml checkout_files, for the commits whose release.py reads it.
  printf 'from __future__ import annotations\n\n__version__ = "1.15.0.dev0"\n__commit_id__: str | None = None\n' > sympy/_version.py
  export PYTHONPATH=/tmp/w
  line="$pr"
  for c in "python bin/test quality" "python -We:invalid -We::SyntaxWarning -m compileall -f -q sympy/" \
           "test ! -f bin/test_setup.py || python bin/test_setup.py" "ruff check sympy" \
           "test ! -f .flake8 || flake8 sympy" "test ! -f bin/slotscheck || python bin/slotscheck"; do
    out=$(bash -c "$c" 2>&1); rc=$?
    line="$line | $c: $rc"
    [ $rc -ne 0 ] && echo "--- $pr $c" && echo "$out" | tail -8
  done
  echo "RESULT $line"
  cd /
done
