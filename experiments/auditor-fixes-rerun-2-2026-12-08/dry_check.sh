#!/usr/bin/env bash
# The dry check of the second fixes rerun, with no model call and no key read: `dry_check.sh`. A thin copy of
# ../auditor-fixes-rerun-2026-12-08/dry_check.sh for this folder's two cases.
#   1. The second replay's make_cases.py writes the cases file, its attempts and planted changes as the replay had them.
#   2. Its preflight.py --imports checks each of the two cases, its trees, its image and its repo's settings, and
#      imports the repo's package from the gold tree in the task's image.
#   3. replay-cases, with the auditor on this branch, runs the two with --cap-usd 0 and an empty replies file, so every
#      model call fails at once and no suite is written: it shows that the cases, trees and settings are found and
#      the command ends Replayed with nothing spent.
#   4. compare.py prints each case's two earlier results and signals, which this rerun's will stand beside.
# It writes dry-check/ beside this script, after moving an earlier dry-check/out/ aside under /var/tmp.
set -euo pipefail

here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
repo=$(cd -- "$here/../.." && pwd)
replay="$repo/experiments/auditor-replay-2"
folder="$here/dry-check"
trees=/var/tmp/auditor-replay-2
runs="$HOME/blamingo-runs"
export UV_PROJECT_ENVIRONMENT=/var/tmp/auditor-fixes-rerun-2-env
mapfile -t tasks < <(jq -r '.tasks[]' "$here/tasks.json")

mkdir -p "$folder"
if [[ -e "$folder/out" ]]; then
  mv -T -- "$folder/out" "$(mktemp -d /var/tmp/auditor-fixes-rerun-2-dry-check-out.XXXXXX)"
fi
echo '{}' > "$folder/replies.json"
python3 -I "$replay/make_cases.py" --out "$folder/cases.json" \
  --cases "$runs/zarr-developers__zarr-python/v1/cases.json" "$runs/conan-io__conan/v1/cases.json" \
  "$runs/getmoto__moto/v1/cases.json"
preflight_status=0
python3 -I "$replay/preflight.py" --tasks "${tasks[@]}" --cases "$folder/cases.json" --trees "$trees" --imports \
  > "$folder/preflight.jsonl" || preflight_status=$?
echo "preflight.py exit status $preflight_status"
tail -1 "$folder/preflight.jsonl"
jq -c 'select(.task) | {task, attempts: (.attempts | length), imports, faults: (.faults | length)}' "$folder/preflight.jsonl"

status=0
nice -n 10 uv run --project "$repo/auditor" blamingo-auditor replay-cases \
  --cases "$folder/cases.json" --tasks "${tasks[@]}" \
  --trees "$trees" --out "$folder/out" --cap-usd 0 \
  --runner container --settings "$replay/settings.json" \
  --replies "$folder/replies.json" --seal-runs 2 --max-edits 60 \
  > "$folder/report.printed.json" 2> "$folder/stderr.txt" || status=$?
echo "replay-cases exit status $status"
jq -c '{state, left_out, cases: .totals.cases, by_ending: .totals.by_ending, attempts: .totals.attempts.total,
        spend: .totals.spend}' "$folder/report.printed.json"
echo "compare.py, before any rerun:"
python3 -I "$here/compare.py" | jq -c '{task, second_replay, first_fixes_rerun, this_rerun: .this_rerun.state}'
