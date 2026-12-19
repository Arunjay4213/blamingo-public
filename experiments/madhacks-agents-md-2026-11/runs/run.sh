#!/usr/bin/env bash
# usage: run.sh pilot | main | sections
# Run on a Linux VM in tmux (ag180-pilot, ag180-main); the log goes to ~/blamingo-runs/ag180/<phase>.log.
set -euo pipefail
export PATH=$HOME/.local/bin:$PATH
ENGINE=$HOME/blamingo-orch/.claude/worktrees/agent-af49264bed92d159e/engine
R=$HOME/blamingo-runs/Arunjay4213__MadHacks/v1
T=Arunjay4213__MadHacks
case "$1" in
  pilot)
    TASKS=$(printf "$T-%s," 16 26 47 70 72 80 87 88 89 90); TASKS=${TASKS%,}
    ARGS=(--tasks "$TASKS" --attempts 2 --max-cost 27.00
          --arm ke-none=none,ContainerShell --arm ke-whole-suite=madhacks-whole-suite-rule,ContainerShell) ;;
  main)
    TASKS=$(printf "$T-%s," 157 147 269 130 261 194 156 254 238 232 189 143 289 275 280 212 226 288 286 262 222 183 210 233); TASKS=${TASKS%,}
    ARGS=(--tasks "$TASKS" --attempts 1 --max-cost 33.00
          --arm as-is=none,ContainerShell --arm no-agent-files=madhacks-no-agent-files,ContainerShell) ;;
  sections)
    TASKS=$(printf "$T-%s," 157 147 269 130 261 194 156 254 238 232 189 143 289 275 280 212 226 288 286 262 222 183 210 233); TASKS=${TASKS%,}
    ARGS=(--tasks "$TASKS" --attempts 1 --max-cost "${CAP:-22.70}"
          --arm as-is-2=none,ContainerShell --arm without-board=madhacks-without-board,ContainerShell) ;;
  *) echo "usage: run.sh pilot|main|sections"; exit 2 ;;
esac
cd "$ENGINE"
echo "=== start $(date -u +%FT%TZ) engine $(git -C "$ENGINE" rev-parse HEAD) $1"
uv run blamingo-engine run-set --run "$R" "${ARGS[@]}" --jobs 2 --model claude-opus-5-5 --effort medium
echo "=== end $(date -u +%FT%TZ) exit 0"
