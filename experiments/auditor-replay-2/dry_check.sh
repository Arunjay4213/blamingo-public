#!/usr/bin/env bash
# The dry check of the second replay, with no model call and no key read: `dry_check.sh`.
#   1. make_cases.py writes the cases file of the 30, the pilot's planted changes among the attempts.
#   2. preflight.py --imports checks each case, its trees, its image and its repo's settings, and imports the repo's
#      package from the gold tree in the task's image with those settings.
#   3. replay-cases runs on all 30 with --cap-usd 0 and an empty replies file, so every model call fails at once
#      (RepliesUsedUp) and no suite is written: it shows that the replay reads every case, its base tree and its
#      runner settings, and ends Replayed with nothing spent. No recorded replies exist for these tasks, so unlike the
#      first replay's dry check no sealed test runs here; the images run in step 2.
#   4. run.sh plan rest 8 says what the rest's first batch would read back from the real out/ and run; it needs the
#      setup committed, as a real start does.
# It writes dry-check/ beside this script, after moving an earlier dry-check/out/ aside under /var/tmp, since
# replay-cases reads back a case already written there.
set -euo pipefail

here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
repo=$(cd -- "$here/../.." && pwd)
folder="$here/dry-check"
trees=/var/tmp/auditor-replay-2
runs="$HOME/blamingo-runs"
export UV_PROJECT_ENVIRONMENT=/var/tmp/auditor-replay-2-env
mapfile -t tasks < <(jq -r '.pilot[], .rest[]' "$here/tasks.json")

mkdir -p "$folder"
if [[ -e "$folder/out" ]]; then
  mv -T -- "$folder/out" "$(mktemp -d /var/tmp/auditor-replay-2-dry-check-out.XXXXXX)"
fi
echo '{}' > "$folder/replies.json"
python3 -I "$here/make_cases.py" --out "$folder/cases.json" \
  --cases "$runs/zarr-developers__zarr-python/v1/cases.json" "$runs/conan-io__conan/v1/cases.json" \
  "$runs/getmoto__moto/v1/cases.json"
preflight_status=0
python3 -I "$here/preflight.py" --tasks "${tasks[@]}" --cases "$folder/cases.json" --trees "$trees" --imports \
  > "$folder/preflight.jsonl" || preflight_status=$?
echo "preflight.py exit status $preflight_status"
tail -1 "$folder/preflight.jsonl"
jq -c 'select(.task) | {task, attempts: (.attempts | length), imports, faults: (.faults | length)}' "$folder/preflight.jsonl"

status=0
nice -n 10 uv run --project "$repo/auditor" blamingo-auditor replay-cases \
  --cases "$folder/cases.json" --tasks "${tasks[@]}" \
  --trees "$trees" --out "$folder/out" --cap-usd 0 \
  --runner container --settings "$here/settings.json" \
  --replies "$folder/replies.json" --seal-runs 2 --max-edits 60 \
  > "$folder/report.printed.json" 2> "$folder/stderr.txt" || status=$?
echo "replay-cases exit status $status"
echo "standard error: $(wc -c < "$folder/stderr.txt") bytes"
jq -c '{state, left_out, cases: .totals.cases, by_ending: .totals.by_ending, attempts: .totals.attempts.total,
        spend: .totals.spend}' "$folder/report.printed.json"
jq -c '.cases | group_by(.state) | map({state: .[0].state, cases: length,
        trees: ([.[].trees[].verdict] | group_by(.) | map({(.[0]): length}) | add)})' "$folder/report.printed.json"
# What the rest's first batch would read back from the real out/ and run, with no call and no write.
plan_status=0
"$here/run.sh" plan rest 8 > "$folder/plan-rest-8.json" || plan_status=$?
echo "run.sh plan rest 8 exit status $plan_status"
jq -c '{state, setup_since_out, cases_read_back, cases_run_again, cases_new, cap_usd}' "$folder/plan-rest-8.json"
