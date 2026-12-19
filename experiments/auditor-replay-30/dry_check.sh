#!/usr/bin/env bash
# The dry check of the pilot's setup, with no model call and no key read: `dry_check.sh`.
# replay-cases runs on the pilot's three tasks, each with its planted change as the attempt `planted`, with
# --cap-usd 0 and --replies, the replies being the ones the model gave for the same tasks in the second pilot
# (experiments/auditor-replay-30-2026-11/pilot-2), in the same order. So each suite is written, checked at the seal
# and run in the task's image on its base, gold and attempt trees, as in the paid run, from replies the model gave
# before the planted changes existed.
# It writes dry-check/pilot/ beside this script; a case already written there is read back, not run again.
set -euo pipefail

here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
repo=$(cd -- "$here/../.." && pwd)
recorded="$repo/experiments/auditor-replay-30-2026-11/pilot-2"
folder="$here/dry-check/pilot"
trees=/var/tmp/auditor-replay-30
runs="$HOME/blamingo-runs"
export UV_PROJECT_ENVIRONMENT=/var/tmp/auditor-replay-30-env
mapfile -t tasks < <(jq -r '.pilot[]' "$here/tasks.json")

mkdir -p "$folder"
calls=()
for task in "${tasks[@]}"; do
  calls+=("$recorded/$task/calls.jsonl")
done
# calls.jsonl holds the writer's reply in the map form; --replies takes it as the provider gives it, the list form.
jq -s 'map(if .call == "writing"
           then .reply |= (fromjson | {files: (.files | to_entries | map({path: .key, source: .value}))} | tojson)
           else . end)
       | group_by(.call) | map({(.[0].call): map(.reply)}) | add' "${calls[@]}" > "$folder/replies.json"

python3 -I "$here/make_cases.py" --out "$folder/cases.json" \
  --cases "$runs/getsentry__sentry-python/v3/cases.json" "$runs/tox-dev__tox/v1/cases.json"
python3 -I "$here/preflight.py" --tasks "${tasks[@]}" --cases "$folder/cases.json" --trees "$trees" \
  | tee "$folder/preflight.jsonl"

status=0
nice -n 10 uv run --project "$repo/auditor" blamingo-auditor replay-cases \
  --cases "$folder/cases.json" --tasks "${tasks[@]}" \
  --trees "$trees" --out "$folder/out" --cap-usd 0 \
  --runner container --settings "$here/settings.json" \
  --replies "$folder/replies.json" --seal-runs 2 --max-edits 60 \
  > "$folder/report.printed.json" 2> "$folder/stderr.txt" || status=$?
echo "replay-cases exit status $status"
echo "standard error: $(wc -c < "$folder/stderr.txt") bytes"
jq -c '{state, left_out, by_ending: .totals.by_ending, attempts: .totals.attempts, spend: .totals.spend}' \
  "$folder/report.printed.json"
jq -c '.cases[] | {task_id, state, ending: .suite.ending,
       answers_step: ([.suite.steps[] | select(.step == "Answers") | .state][0] // "NotRun"),
       trees: ([.trees[] | {(if .tree == "attempt" then .attempt else .tree end): .verdict}] | add),
       edits: .edits.state, spend_usd: .spend.usd}' "$folder/report.printed.json"
