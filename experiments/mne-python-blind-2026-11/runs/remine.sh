#!/bin/bash
# Mine mne-python again on the engine with #237 (an issue reference inside an HTML comment closes nothing), so task
# 14370 gets the issue it closes. The run had only Candidates: no task was validated and no agent ran.
set -euo pipefail
export PATH=$HOME/.local/bin:$PATH
run=$HOME/blamingo-runs/mne-tools__mne-python/v1
log=$HOME/blamingo-runs/mne226/mine2.log
test -d "$run/tasks"
rm -rf "$run"
cd $HOME/blamingo-orch/.claude/worktrees/agent-a8d1be1166f4b1ad2/engine
{ date -u; uptime; git log --oneline -1; time uv run blamingo-engine mine --repo mne-tools/mne-python --since 2026-06-01 --until 2026-11-18 --run-id v1; date -u; } > "$log" 2>&1
