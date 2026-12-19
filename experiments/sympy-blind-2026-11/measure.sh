#!/bin/bash
# For one Validated task: builds its sealed `workspace --shell ContainerShell` with the engine, runs tool_forms.sh through
# the agent's own shell, and with `suite` also runs CI's whole test command once in the task's prepared image at 2 CPUs
# and a 24 GB limit, printing its time and the container's peak memory (cgroup memory.peak). Then removes the image
# it built by its exact tag. Run inside a machine slot.
# usage: measure.sh <task id> <workspace dir> [suite]
set -euo pipefail
task=$1
ws=$2
here=$HOME/blamingo-orch/.claude/worktrees/agent-a1e3de129ab9b5076/experiments/sympy-blind-2026-11
engine=$HOME/blamingo-orch/.claude/worktrees/agent-a1e3de129ab9b5076/engine
run=$HOME/blamingo-runs/sympy__sympy/v1
export PATH=$HOME/.local/bin:$PATH
cd "$engine"
echo "== $task, $(date -u +%FT%TZ), load1 $(cut -d' ' -f1 /proc/loadavg)"
out=$(uv run --quiet blamingo-engine workspace --run "$run" --task "$task" --out "$ws" --shell ContainerShell --keep-images)
echo "$out"
shell=$(echo "$out" | sed -n 's/^shell: //p')
image=$(jq -r .image "$ws.tools/spec.json")
echo "image: $image"
bash "$here/tool_forms.sh" "$shell"
if [ "${3:-}" = suite ]; then
  echo "== whole suite: CI's \`pytest -n auto\` with the engine's -q -p no:cacheprovider, $(date -u +%FT%TZ), load1 $(cut -d' ' -f1 /proc/loadavg)"
  start=$(date +%s)
  set +e
  docker run --rm --network none --cpus 2 --memory 24g --memory-swap 24g --pids-limit 4096 \
    --tmpfs /tmp:size=2g,exec --user "$(id -u):$(id -g)" -e HOME=/tmp -e PYTHONPATH="$ws" \
    -v "$ws:$ws" -w "$ws" "$image" \
    sh -c 'timeout 3600 /opt/venv/bin/python -m pytest -n auto -q -p no:cacheprovider 2>&1 | tail -15; echo "tmp used: $(du -sh /tmp | cut -f1)"; echo "memory.peak bytes: $(cat /sys/fs/cgroup/memory.peak)"'
  set -e
  echo "whole suite seconds: $(( $(date +%s) - start )), load1 at end $(cut -d' ' -f1 /proc/loadavg)"
fi
docker rmi "$image" >/dev/null && echo "removed $image"
