#!/bin/bash
# In a heavy slot: a real `workspace --shell ContainerShell` of one task, then every form of the lint commands
# (forms.sh) and the gate's two hook commands as the gate states them, through the agent's own shell; then the images
# this built are removed by exact tag and the workspace is removed.
# bash agent_tools.sh <task id> <out log>
set -euo pipefail
export PATH=$HOME/.local/bin:$PATH
task=$1 log=$2
here=$HOME/blamingo-orch/.claude/worktrees/agent-a537fe2ee2580960f
ws=/var/tmp/xarray226-tools-$task
cd "$here/engine"
{
  echo "start $(date -u +%FT%TZ); load $(cut -d' ' -f1-3 /proc/loadavg)"
  uv run blamingo-engine workspace --run $HOME/blamingo-runs/pydata__xarray/v1 --task "$task" --out "$ws" \
    --shell ContainerShell --keep-images
  bash "$here/experiments/xarray-blind-2026-11/runs/forms.sh" "$ws.tools/bash"
  files=$(cd "$ws" && git ls-files 'xarray/core/*.py' 2>/dev/null | head -3 | tr '\n' ' ' || true)
  [ -n "$files" ] || files="xarray/core/dataarray.py xarray/core/dataset.py"
  for line in "ruff check --force-exclude --no-fix --show-fixes $files" "ruff format --force-exclude --check $files" \
              "python -m ruff --version" "uv run ruff --version"; do
    echo "[$line] -> $("$ws.tools/bash" --line "$line" 2>&1 | tail -n 3 | tr '\n' ' ' | cut -c1-300)"
  done
  echo "end $(date -u +%FT%TZ); load $(cut -d' ' -f1-3 /proc/loadavg)"
} > "$log" 2>&1
tags=$(rg -o --no-filename 'blamingo-(env|lint)/pydata__xarray:[0-9a-f]+' "$log" | sort -u)
for tag in $tags; do docker rmi "$tag" >> "$log" 2>&1 || true; done
for p in "$ws" "$ws.tools" "$ws.calls.jsonl"; do
  if [ -e "$p" ]; then chmod -R u+w -- "$p"; rm -rf -- "$p"; fi
done
echo "removed images: $tags" >> "$log"
