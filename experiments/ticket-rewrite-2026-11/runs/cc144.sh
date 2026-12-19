#!/usr/bin/env bash
export PATH=$HOME/.local/bin:$PATH
cd ~/blamingo-exp2/engine
LOG=~/blamingo-runs/exp105/cc144.log
echo "=== start $(date -u +%FT%TZ)" >> $LOG
uv run blamingo-engine run-set --run $HOME/blamingo-runs/cloud-custodian__cloud-custodian/v1 --tasks cloud-custodian__cloud-custodian-10463,cloud-custodian__cloud-custodian-10481,cloud-custodian__cloud-custodian-10487,cloud-custodian__cloud-custodian-10512,cloud-custodian__cloud-custodian-10622,cloud-custodian__cloud-custodian-10636,cloud-custodian__cloud-custodian-10650,cloud-custodian__cloud-custodian-10656,cloud-custodian__cloud-custodian-10668,cloud-custodian__cloud-custodian-10673 --attempts 1 --jobs 2 --max-cost 8.00 --arm as-written=none,ContainerShell --arm rewritten=none,ContainerShell,TicketRewritten --keep-images >> $LOG 2>&1
echo "=== exit $? end $(date -u +%FT%TZ)" >> $LOG
