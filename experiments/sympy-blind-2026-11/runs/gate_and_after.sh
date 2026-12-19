#!/bin/bash
# In one machine slot: `gate --jobs 2` on the sympy run (the gate record of every Validated task), then after_gate.sh.
# Writes the load and the time of each beside it in runs/gate.log.
set -uo pipefail
here=$HOME/blamingo-orch/.claude/worktrees/agent-a1e3de129ab9b5076/experiments/sympy-blind-2026-11
log=$here/runs/gate.log
export PATH=$HOME/.local/bin:$PATH
cd $HOME/blamingo-orch/.claude/worktrees/agent-a1e3de129ab9b5076/engine
echo "start: $(date -u +%FT%TZ) load1 $(cut -d' ' -f1 /proc/loadavg)" >> "$log"
s=$(date +%s)
uv run blamingo-engine gate --run $HOME/blamingo-runs/sympy__sympy/v1 --jobs 2 >> "$log" 2>&1
echo "end: $(date -u +%FT%TZ) load1 $(cut -d' ' -f1 /proc/loadavg) exit $? seconds $(( $(date +%s) - s ))" >> "$log"
s=$(date +%s)
bash "$here/after_gate.sh" >> "$here/runs/after-gate.log" 2>&1
echo "after_gate: $(date -u +%FT%TZ) load1 $(cut -d' ' -f1 /proc/loadavg) exit $? seconds $(( $(date +%s) - s ))" >> "$log"
