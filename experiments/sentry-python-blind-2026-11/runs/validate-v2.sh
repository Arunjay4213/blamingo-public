#!/bin/bash
# In one machine slot: validate sentry-python v2's seeded sample (all 50 Candidates, fewer than 120), split, the gate's
# record and known answer, the whole suite at 10 seeded bases (decision 181), and the ContainerShell proof.
set -uo pipefail
export PATH=$HOME/.local/bin:$PATH
R=$HOME/blamingo-runs/getsentry__sentry-python/v2
OUT=$HOME/blamingo-orch/.claude/worktrees/agent-a55f2db1fe840f420/experiments/sentry-python-blind-2026-11/runs
samples=$HOME/blamingo-runs/sentry226/validate-v2-load.txt
stamp() { echo "$1 $(date -u +%FT%TZ) load $(cut -d' ' -f1-3 /proc/loadavg) free $(df -h / | awk 'NR==2{print $4}')"; }
( while true; do stamp sample; sleep 300; done ) >> "$samples" &
sampler=$!
trap 'kill $sampler' EXIT
cd $HOME/blamingo-orch/.claude/worktrees/agent-a55f2db1fe840f420/engine
{ stamp start; /usr/bin/time -f "%e s" uv run blamingo-engine validate --run "$R" --sample 120 --seed 20261119 --jobs 2; stamp end; } >> $HOME/blamingo-runs/sentry226/validate-v2.log 2>&1
uv run blamingo-engine split --run "$R" --seed 20261118 --held-out 0.5 > "$OUT/split.txt" 2>&1
uv run blamingo-engine gate --run "$R" --show > "$OUT/gate-show.txt" 2>&1
{ stamp start; uv run python ../experiments/sentry-python-blind-2026-11/known_answer.py "$R" 8215; stamp end; } > "$OUT/known-answer.txt" 2>&1
{ stamp start; /usr/bin/time -f "%e s" uv run blamingo-engine suite --run "$R"; stamp end; } > "$OUT/suite-10-bases.txt" 2>&1
{
  stamp start
  uv run blamingo-engine workspace --run "$R" --task getsentry__sentry-python-8215 --out /var/tmp/sentry226-ws8215 --shell ContainerShell --keep-images
  S=/var/tmp/sentry226-ws8215.tools/bash
  for line in '/opt/ci/bin/ruff check tests sentry_sdk' '/opt/ci/bin/ruff format --check tests sentry_sdk' \
              'python scripts/find_raise_from_none.py; echo exit=$?' '/opt/ci/bin/mypy sentry_sdk' \
              'ruff --version; mypy --version' 'python -m pytest -q -p no:cacheprovider tests/test_basics.py 2>&1 | tail -2'; do
    echo "=== $line"
    "$S" --line "$line" 2>&1 | tail -n 4
  done
  bash "$OUT/forms.sh" "$S"
  stamp end
} > "$OUT/workspace-shell.txt" 2>&1
tag=$(grep -o 'blamingo-env/getsentry__sentry-python:[0-9a-f]*' "$OUT/workspace-shell.txt" | head -1)
bash "$OUT/suite.sh" "$tag" /var/tmp/sentry226-ws8215 "$OUT/suite.txt" 4g 2048
python3 -I "$OUT/../suite_folders.py" /var/tmp/sentry226-ws8215/.suite-output.txt > "$OUT/suite-folders.txt"
gzip -c /var/tmp/sentry226-ws8215/.suite-output.txt > "$OUT/suite-output.txt.gz"
docker rmi "$tag" >> $HOME/blamingo-runs/sentry226/validate-v2.log 2>&1
