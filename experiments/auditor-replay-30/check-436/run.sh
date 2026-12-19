#!/usr/bin/env bash
# The measurement of issue #436, written under out/ beside this script:
#   run.sh FOUNDRY_FILE   tox 4048 and five other tasks of the 30, with run.sh's replay-cases arguments, capped at $6.00
# The five are random.Random(20261207).sample(the other 29 ids, sorted, 5).
# This script never reads the Foundry file; only the auditor's foundry.py does, when replay-cases starts.
set -euo pipefail

here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
replay=$(cd -- "$here/.." && pwd)
repo=$(cd -- "$here/../../.." && pwd)
out="$here/out"
trees=/var/tmp/auditor-replay-30
runs="$HOME/blamingo-runs"
cap_usd=6.00
# An environment of this check's own, so the replay's shared one is left as it is.
export UV_PROJECT_ENVIRONMENT=/var/tmp/auditor-436-env

if [[ $# -ne 1 ]]; then
  echo "usage: run.sh FOUNDRY_FILE" >&2
  exit 2
fi
foundry_file=$(realpath -e -- "$1")

mapfile -t tasks < <(python3 -I -c '
import json, random, sys
listed = json.load(open(sys.argv[1]))
others = sorted(task for task in listed["pilot"] + listed["rest"] if task != "tox-dev__tox-4048")
print("tox-dev__tox-4048")
print("\n".join(random.Random(20261207).sample(others, 5)))
' "$replay/tasks.json")

mkdir -p "$out/starts"
start=$(mktemp -d "$out/starts/check-436-$(date -u +%Y%m%dT%H%M%SZ)-XXXX")
python3 -I "$replay/make_cases.py" --out "$start/cases.json" \
  --cases "$runs/getsentry__sentry-python/v3/cases.json" "$runs/tox-dev__tox/v1/cases.json" > /dev/null
python3 -I "$replay/preflight.py" --tasks "${tasks[@]}" --cases "$start/cases.json" --trees "$trees" \
  > "$start/preflight.jsonl" || { cat "$start/preflight.jsonl"; echo "preflight found faults" >&2; exit 1; }
jq -n --arg commit "$(git -C "$repo" rev-parse HEAD)" --arg at "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
  --argjson cap "$cap_usd" --args \
  '{commit: $commit, started_at: $at, cap_usd: $cap, model: "claude-opus-5-5", effort: "high", seal_runs: 2,
    max_edits: 60, seed: 20261207, tasks: $ARGS.positional}' "${tasks[@]}" > "$start/setup.json"

replay_status=0
nice -n 10 uv run --project "$repo/auditor" blamingo-auditor replay-cases \
  --cases "$start/cases.json" --tasks "${tasks[@]}" \
  --trees "$trees" --out "$out" --cap-usd "$cap_usd" \
  --runner container --settings "$replay/settings.json" \
  --foundry-file "$foundry_file" --model claude-opus-5-5 --effort high \
  --seal-runs 2 --max-edits 60 \
  > "$start/report.printed.json" 2> "$start/stderr.txt" || replay_status=$?

outputs_status=0
nice -n 10 python3 -I "$repo/experiments/auditor-replay-30-2026-11/tree_outputs.py" --out "$out" --trees "$trees" \
  --images "$replay/images.json" --settings "$replay/settings.json" --tasks "${tasks[@]}" \
  > "$start/tree-outputs.txt" 2>&1 || outputs_status=$?

jq -c '{state, totals}' "$start/report.printed.json" || true
cat "$start/stderr.txt"
echo "records of this start: $start"
echo "replay-cases exit status $replay_status, tree_outputs.py exit status $outputs_status"
if (( replay_status != 0 )); then
  exit "$replay_status"
fi
exit "$outputs_status"
