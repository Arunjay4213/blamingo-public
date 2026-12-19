#!/bin/bash
# One heavy job, run in a machine slot after the gate: the gate's known answer (grade of four planted diffs on task
# 29789, whose base has bin/test_setup.py), then measure.sh on 29789 (tool forms) and on 31195, the newest Validated
# base (tool forms and the whole suite). Expected outcomes are in README.md, section 5, written before this ran.
set -euo pipefail
here=$HOME/blamingo-orch/.claude/worktrees/agent-a1e3de129ab9b5076/experiments/sympy-blind-2026-11
engine=$HOME/blamingo-orch/.claude/worktrees/agent-a1e3de129ab9b5076/engine
run=$HOME/blamingo-runs/sympy__sympy/v1
scratch=/tmp/claude-1000/-home-ubuntu-blamingo-orch/750d26dd-6446-4fda-8fc9-c2e757381555/scratchpad
export PATH=$HOME/.local/bin:$PATH
cd "$engine"
for d in control general-exception invalid-escape new-package; do
  echo "== known answer: $d, $(date -u +%FT%TZ), load1 $(cut -d' ' -f1 /proc/loadavg)"
  uv run --quiet blamingo-engine grade --run "$run" --task sympy__sympy-29789 --diff "$here/known-answer/$d.diff" 2>&1 | tail -12
done > "$here/runs/known-answer.txt"
bash "$here/measure.sh" sympy__sympy-29789 "$scratch/ws-29789" > "$here/runs/forms-29789.txt" 2>&1
bash "$here/measure.sh" sympy__sympy-31195 "$scratch/ws-31195" suite > "$here/runs/forms-31195.txt" 2>&1
