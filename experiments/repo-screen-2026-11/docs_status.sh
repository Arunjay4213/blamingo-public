#!/usr/bin/env bash
# The docs-build evidence of README section 5.2, written to runs/docs-status.txt.
set -euo pipefail
here=$HOME/blamingo-orch/.claude/worktrees/agent-a7bb679537bcec807/experiments/repo-screen-2026-11
cd "$here"
out="$here/runs/docs-status.txt"
python3 docs_status.py PennyLaneAI/pennylane docs/readthedocs.com:xanaduai-pennylane 6 > "$out"
python3 docs_status.py pydata/xarray docs/readthedocs.org:xray 6 >> "$out"
python3 docs_status.py mne-tools/mne-python 'Check the rendered docs here!' 4 >> "$out"
python3 docs_status.py sympy/sympy 'Click here to see a preview of the documentation.' 4 >> "$out"
wc -l "$out"
