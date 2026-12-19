#!/usr/bin/env bash
# The checks that need an image but are not Validate, in one machine slot: a real ContainerShell workspace of task 10501
# and every form of the lint commands in it (forms.sh), then the gate's known answer on two bases. Removes the
# workspace's image by its exact tag at the end.
set -uo pipefail
engine=$HOME/blamingo-orch/.claude/worktrees/agent-aac0a8ede038315ac/engine
exp=$HOME/blamingo-orch/.claude/worktrees/agent-aac0a8ede038315ac/experiments/pennylane-blind-2026-11
run=$HOME/blamingo-runs/PennyLaneAI__pennylane/v1
ws=/var/tmp/pl226-ws10501b
export PATH=$HOME/.local/bin:$PATH
cd "$engine"
echo "probes start $(date -u +%FT%TZ), load $(cut -d' ' -f1-3 /proc/loadavg)"
out=$(uv run blamingo-engine workspace --run "$run" --task PennyLaneAI__pennylane-10501 --out "$ws" --shell ContainerShell --keep-images 2>&1)
echo "$out" | tail -n 5
bash "$exp/forms.sh" "$ws.tools/bash" > "$exp/runs/forms-10501.txt" 2>&1
"$ws.tools/bash" --line 'cat /opt/ci-format/blamingo-resolution.txt' >> "$exp/runs/forms-10501.txt" 2>&1
tag=$(echo "$out" | rg -o 'blamingo-env/pennylaneai__pennylane:[0-9a-f]+' | head -n 1)
uv run python ../experiments/pennylane-blind-2026-11/known_answer.py "$run" 10501 9457 > "$exp/runs/known-answer.txt" 2>&1
tail -n 1 "$exp/runs/known-answer.txt"
[ -n "$tag" ] && docker rmi "$tag" > /dev/null 2>&1 && echo "removed $tag"
echo "probes end $(date -u +%FT%TZ), load $(cut -d' ' -f1-3 /proc/loadavg)"
