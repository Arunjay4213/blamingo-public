#!/bin/bash
# Mine sympy again. Second mine: after PR #237 (an issue reference inside an HTML comment closes nothing); the first
# mine's run had 163 tasks naming issue #1234 from the pull request template's comment, and no task of it was
# validated. Third mine: so that the seeded sample of decision 183 is drawn from every Candidate, the 7 tasks the
# second run's interrupted full validate had checked under the old images included (orchestrator's deps rule).
set -euo pipefail
rm -rf $HOME/blamingo-runs/sympy__sympy/v1
cd $HOME/blamingo-orch/.claude/worktrees/agent-a1e3de129ab9b5076/engine
export PATH=$HOME/.local/bin:$PATH
echo "start $(date -u +%FT%TZ) load1 $(cut -d' ' -f1 /proc/loadavg)"
start=$(date +%s)
uv run blamingo-engine mine --repo sympy/sympy --since 2026-06-01 --until 2026-11-18 --run-id v1
echo "end $(date -u +%FT%TZ) seconds $(( $(date +%s) - start ))"
