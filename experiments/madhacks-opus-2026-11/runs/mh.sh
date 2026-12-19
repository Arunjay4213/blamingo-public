#!/usr/bin/env bash
# usage: mh.sh <logname> <max-cost> <tasks|--set X> <attempts> <jobs> <arm> [<arm>...]
export PATH=$HOME/.local/bin:$PATH
cd ~/blamingo-exp2/engine
LOG=~/blamingo-runs/exp105/$1.log; CAP=$2; SEL=$3; ATT=$4; JOBS=$5; shift 5
ARMS=(); for a in "$@"; do ARMS+=(--arm "$a"); done
if [[ $SEL == --set=* ]]; then S=(--set "${SEL#--set=}"); else S=(--tasks "$SEL"); fi
echo "=== start $(date -u +%FT%TZ) $SEL $ATT $*" >> $LOG
uv run blamingo-engine run-set --run ~/blamingo-runs/Arunjay4213__MadHacks/v1 "${S[@]}" --attempts $ATT --jobs $JOBS --max-cost $CAP "${ARMS[@]}" --keep-images >> $LOG 2>&1
echo "=== exit $? end $(date -u +%FT%TZ)" >> $LOG
