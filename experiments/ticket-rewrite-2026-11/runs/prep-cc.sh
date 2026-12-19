#!/usr/bin/env bash
export PATH=$HOME/.local/bin:$PATH
cd ~/blamingo-exp2/engine
R=~/blamingo-runs/cloud-custodian__cloud-custodian/v1
echo "=== recheck $(date -u +%FT%TZ)"; uv run blamingo-engine recheck --run $R --no-outcomes || echo "RECHECK FAILED $?"
echo "=== validate $(date -u +%FT%TZ)"; uv run blamingo-engine validate --run $R --jobs 2 || echo "VALIDATE FAILED $?"
echo "=== split $(date -u +%FT%TZ)"; uv run blamingo-engine split --run $R --seed 20261116 --held-out 0.5 || echo "SPLIT FAILED $?"
echo "=== rewrite $(date -u +%FT%TZ)"; uv run blamingo-engine rewrite --run $R --set heldout --max-cost 5.00 --jobs 3 || echo "REWRITE FAILED $?"
echo "=== done $(date -u +%FT%TZ)"; df -h / | tail -1
