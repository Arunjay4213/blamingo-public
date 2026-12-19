#!/usr/bin/env bash
# Runs a script of planted/ (a screen or an effect script, never a test) in a task's image on some of its trees, as
# reading-pilot-2.md ran its scripts: no network, user 1000:1000, the tree mounted read only at /work.
#   run_on_trees.sh TASK SCRIPT TREE [TREE ...]     TREE is base, gold or attempts/<id>
set -euo pipefail

here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
task=$1
script=$(realpath -e -- "$2")
shift 2
image=$(jq -r --arg task "$task" '.[$task]' "$here/../images.json")
python_path=$(jq -r --arg repo "$(jq -r --arg task "$task" '.[$task]' "$here/../images.json" \
  | sed -E 's#^blamingo-env/([^_]+)__([^:]+):.*#\1/\2#')" '.[$repo].environment.PYTHONPATH' "$here/../settings.json")
for tree in "$@"; do
  echo "== $tree"
  docker run --rm --network none --user 1000:1000 -e "PYTHONPATH=$python_path" -e HOME=/tmp \
    --mount "type=bind,source=/var/tmp/auditor-replay-2/$task/$tree,target=/work,readonly" \
    --mount "type=bind,source=$script,target=/check/script.py,readonly" \
    --workdir /tmp "$image" /opt/venv/bin/python /check/script.py 2>&1
done
