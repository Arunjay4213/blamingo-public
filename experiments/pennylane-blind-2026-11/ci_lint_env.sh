#!/usr/bin/env bash
# Rebuild, on the host, CI's Formatting check environment as CI resolved it on a given day (`uv pip install --group dev`
# with only the packages released by then), on a checkout of a task's base with its human change, and run the base's
# black-pylint lines on the changed files, to compare with the gate's result in the uv.lock environment.
# Usage: ci_lint_env.sh <run dir> <task id> <ISO time of CI's run> <scratch dir> [Python version, default 3.12]
set -euo pipefail
run=$1 task=$2 when=$3 scratch=$4 python=${5:-3.12}
mirror=$(dirname "$run")/mirror.git
mkdir -p "$scratch"
checkout="$scratch/checkout" venv="$scratch/venv-$python"
python3 -I - "$run/tasks/$task.json" "$scratch" <<'EOF'
import json, pathlib, sys
t = json.loads(pathlib.Path(sys.argv[1]).read_text())
out = pathlib.Path(sys.argv[2])
(out / "base").write_text(t["base_commit"])
(out / "human.patch").write_text(t["gold_patch"] + t["test_patch"])
EOF
if [ ! -d "$checkout" ]; then
  mkdir -p "$checkout"
  git --git-dir "$mirror" archive "$(cat "$scratch/base")" | tar -x -C "$checkout"
  git -C "$checkout" init -q
  git -C "$checkout" apply "$scratch/human.patch"
fi
if [ ! -d "$venv" ]; then
  uv venv -q --python "$python" "$venv"
  (cd "$checkout" && uv pip install -q --python "$venv/bin/python" --exclude-newer "$when" --group dev)
fi
uv pip list --python "$venv/bin/python" 2>/dev/null | rg -i '^(pylint|astroid|black|isort|numpy) '
cd "$checkout"
files=$(rg -o --no-filename '^\+\+\+ b/(.*\.py)$' -r '$1' "$scratch/human.patch" | sort -u | while read -r f; do [ -f "$f" ] && echo "$f"; done || true)
echo "changed: $files"
PATH="$venv/bin:$PATH" "$venv/bin/python" -m pylint --rcfile .pylintrc $(echo "$files" | tr ' ' '\n' | rg '^pennylane/' || true) || echo "pylint source exit $?"
PATH="$venv/bin:$PATH" "$venv/bin/python" -m pylint --rcfile tests/.pylintrc $(echo "$files" | tr ' ' '\n' | rg '^tests/' || true) || echo "pylint tests exit $?"
