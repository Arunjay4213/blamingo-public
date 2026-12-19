#!/usr/bin/env bash
# usage: start.sh <tmux session> <script> [args]: starts <script> in tmux <session> with #190's disk guard beside it, which
# sends Ctrl-C (the command stops and resumes when repeated) when / has under 6 GB free. Refuses while another
# `blamingo-engine run-set` runs, so the machine holds one experiment.
set -euo pipefail
GUARD=$HOME/blamingo-orch/.claude/worktrees/agent-ae6ddc22e59b249e1/experiments/zarr-lint-rule-2026-11/runs/diskguard.sh
session=$1
shift
if pgrep -f 'blamingo-engine run-set' > /dev/null; then echo "another run-set runs; not starting"; exit 1; fi
tmux new-session -d -s "$session" "bash $*"
# "=name:" is an exact match for both has-session and send-keys; a bare name also matches by prefix once the session
# is gone (checked on this machine).
tmux new-session -d -s "stop192-guard-${session#stop192-}" \
  "bash $GUARD =$session: > $HOME/blamingo-runs/stop192/diskguard-$session.log 2>&1"
echo "$(date -u +%FT%TZ) started $session and its disk guard; $(df -h / | tail -1)"
