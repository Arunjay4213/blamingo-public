#!/usr/bin/env bash
# The numbers of results.md, printed from the records in out/ with the auditor's own replay-totals; no model call, and
# nothing in out/ is written. replay-totals counts every attempt of a record, the pilot's planted changes among them,
# so the tables of the stored attempts are its totals over copies of the records without the attempt `planted`, made
# under /var/tmp; the tables by repo and by model are its totals over copies of only those cases, or only those
# attempts. An attempt's model is read from the cases file of the last start, which holds every case of the replay.
#   results_totals.sh                 prints each table as one JSON line, after the line naming it
set -euo pipefail
shopt -s nullglob

here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
repo=$(cd -- "$here/../.." && pwd)
out="$here/out"
export UV_PROJECT_ENVIRONMENT=/var/tmp/auditor-replay-2-env
scratch=$(mktemp -d /var/tmp/auditor-replay-2-totals.XXXXXX)
trap 'rm -rf -- "$scratch"' EXIT
starts=("$out"/starts/*/cases.json)
cases_file=${starts[-1]}

totals() {
  nice -n 10 uv run --quiet --project "$repo/auditor" blamingo-auditor replay-totals --out "$1" 2> /dev/null
}

# copy_cases DIR JQ_FILTER TASK...: each task's record, passed through the filter, as DIR/<task>/case.json.
copy_cases() {
  local folder=$1 filter=$2 task
  shift 2
  for task in "$@"; do
    mkdir -p "$folder/$task"
    jq "$filter" "$out/$task/case.json" > "$folder/$task/case.json"
  done
}

mapfile -t tasks < <(for record in "$out"/*/case.json; do jq -r .task_id "$record"; done)
without_planted='.trees |= map(select(.attempt != "planted"))
  | .tests |= map(if .outcomes then .outcomes |= del(.planted) else . end)'

echo "== every case, the planted changes among the attempts: replay-totals --out out"
totals "$out" | jq -c '{state, cases: (.cases | length), not_written, totals: (.totals | del(.attempts, .attempts_stated_only))}'
totals "$out" | jq -c '.totals.attempts'

copy_cases "$scratch/stored" "$without_planted" "${tasks[@]}"
echo "== the stored attempts, every sealed test"
totals "$scratch/stored" | jq -c '.totals.attempts'
echo "== the stored attempts, the Stated tests only"
totals "$scratch/stored" | jq -c '.totals.attempts_stated_only'

# plan.md's two measures on the stored attempts with a Passed or Failed sealed verdict: A, the attempts the team's
# tests passed that pass the sealed tests; B, the attempts the team's tests failed that fail them, also without those
# that fail only at the agreed shape, which plan.md counts as neither agreement nor disagreement.
measures='def rows($grade): [.[] | select(.engine_grade == $grade and (.sealed == "Passed" or .sealed == "Failed"))];
  def count($rows; $sealed): [$rows[] | select(.sealed == $sealed) | .attempts] | add // 0;
  def shape($rows): [$rows[] | .failed_only_at_the_shape] | add // 0;
  rows("Passed") as $p | rows("Failed") as $f
  | {A_passed_attempts_passing_the_sealed_tests: "\(count($p; "Passed")) of \(count($p; "Passed") + count($p; "Failed"))",
     B_failed_attempts_failing_the_sealed_tests: "\(count($f; "Failed")) of \(count($f; "Failed") + count($f; "Passed"))",
     B_without_those_failing_only_at_the_shape:
       "\(count($f; "Failed") - shape($f)) of \(count($f; "Failed") + count($f; "Passed") - shape($f))"}'
echo "== plan.md's two measures, every sealed test"
totals "$scratch/stored" | jq -c ".totals.attempts.table | $measures"
echo "== plan.md's two measures, the Stated tests only"
totals "$scratch/stored" | jq -c ".totals.attempts_stated_only.table | $measures"

first="$repo/experiments/auditor-replay-30/out"
mapfile -t first_tasks < <(for record in "$first"/*/case.json; do jq -r .task_id "$record"; done)
for task in "${first_tasks[@]}"; do
  mkdir -p "$scratch/first/$task"
  jq "$without_planted" "$first/$task/case.json" > "$scratch/first/$task/case.json"
done
echo "== the first replay (experiments/auditor-replay-30/out), its stored attempts, by the same measures"
totals "$scratch/first" | jq -c '{cases: (.cases | length), by_ending: .totals.by_ending,
  merged_change: .totals.merged_change, attempts: .totals.attempts}'
totals "$scratch/first" | jq -c ".totals.attempts.table | $measures"

echo "== the planted changes alone"
for task in "${tasks[@]}"; do
  jq -c 'select(any(.trees[]; .attempt == "planted")) | {task_id,
    gold: (.trees[] | select(.tree == "gold") | .verdict),
    planted: (.trees[] | select(.attempt == "planted") | {team: .engine_grade, sealed: .verdict})}' \
    "$out/$task/case.json"
done

for name in conan-io/conan getmoto/moto zarr-developers/zarr-python; do
  mapfile -t of_repo < <(for task in "${tasks[@]}"; do
    jq -r --arg repo "$name" 'select(.repo == $repo) | .task_id' "$out/$task/case.json"; done)
  copy_cases "$scratch/repo-${name%%/*}" "$without_planted" "${of_repo[@]}"
  echo "== the stored attempts of $name: every sealed test, then the Stated tests only"
  totals "$scratch/repo-${name%%/*}" | jq -c '{cases: (.cases | length), by_ending: .totals.by_ending,
    merged_change: .totals.merged_change, attempts: .totals.attempts}'
  totals "$scratch/repo-${name%%/*}" | jq -c '.totals.attempts_stated_only'
done

for model in haiku claude-opus-5-5; do
  for task in "${tasks[@]}"; do
    keep=$(jq -c --arg task "$task" --arg model "$model" \
      '[.[] | select(.task_id == $task) | .attempts[] | select(.model == $model) | .id]' "$cases_file")
    if [[ $keep == "[]" ]]; then continue; fi
    mkdir -p "$scratch/model-$model/$task"
    jq --argjson keep "$keep" '.trees |= map(select(.tree != "attempt" or (.attempt as $a | $keep | index($a))))
      | .tests |= map(if .outcomes then .outcomes |= with_entries(select(
          (.key == "base" or .key == "gold") or (.key as $k | $keep | index($k)))) else . end)' \
      "$out/$task/case.json" > "$scratch/model-$model/$task/case.json"
  done
  echo "== the stored attempts by $model: every sealed test, then the Stated tests only"
  totals "$scratch/model-$model" | jq -c '{cases: (.cases | length), attempts: .totals.attempts}'
  totals "$scratch/model-$model" | jq -c '.totals.attempts_stated_only'
done

echo "== each case: ending, cost, the merged change's sealed verdict, and each stored attempt's team grade / sealed verdict"
for task in "${tasks[@]}"; do
  jq -c '{task_id, ending: (.suite.ending // .state), usd: (.spend.usd * 100 | round / 100), calls: .spend.calls,
    gold: (.trees[] | select(.tree == "gold") | .verdict),
    attempts: [.trees[] | select(.tree == "attempt" and .attempt != "planted")
      | "\(.attempt) \(.engine_grade)/\(.verdict)\(if .shape_failures == "FailedOnlyAtTheShape" then " (only at the shape)" else "" end)"]}' \
    "$out/$task/case.json"
done

echo "== the sealable suites, and those the merged change passes whole, in this replay and the first"
for folder in "$out" "$first"; do
  jq -s -c --arg replay "$(realpath --relative-to="$repo" "$folder")" \
    '[.[] | select((.suite.ending // "") | startswith("Sealable"))] | {replay: $replay, sealable: length,
     merged_change_passes_every_sealed_test: [.[] | select(any(.trees[]; .tree == "gold" and .verdict == "Passed"))] | length}' \
    "$folder"/*/case.json
done

echo "== the merged change's sealed tests not passed, by case, basis and role"
for task in "${tasks[@]}"; do
  jq -c 'select(.tests | any(.outcomes.gold? and .outcomes.gold != "Passed")) | {task_id,
    not_passed: [.tests[] | select(.outcomes.gold? and .outcomes.gold != "Passed") | "\(.basis) \(.role) \(.outcomes.gold)"]}' \
    "$out/$task/case.json"
done

echo "== the spend of each start in out/: the cases it ran, by their records"
for setup in "$out"/starts/*/setup.json; do
  ran=$(jq -c '.cases_new + .cases_run_again' "$setup")
  printf '%s\n' "$out"/*/case.json | xargs jq -s -c --argjson ran "$ran" --arg start "$(basename -- "$(dirname -- "$setup")")" \
    '{start: $start, cases: ($ran | length),
      calls: ([.[] | select(.task_id as $t | $ran | index($t)) | .spend.calls] | add),
      usd: ([.[] | select(.task_id as $t | $ran | index($t)) | .spend.usd] | add * 10000 | round / 10000)}'
done

echo "== the spend of every calls.jsonl, in out/ and in each earlier output folder out-*/"
for folder in "$out" "$here"/out-*/; do
  calls=("${folder%/}"/*/calls.jsonl)
  jq -s -c --arg folder "$(basename -- "$folder")" \
    '{folder: $folder, calls: length, usd: ([.[] | .spend[]?.usd] | add * 10000 | round / 10000)}' "${calls[@]}"
done
all_calls=("$out"/*/calls.jsonl "$here"/out-*/*/calls.jsonl)
jq -s -c '{the_replay: {calls: length, usd: ([.[] | .spend[]?.usd] | add * 10000 | round / 10000)}, cap_usd: 50}' \
  "${all_calls[@]}"
