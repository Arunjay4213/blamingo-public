#!/usr/bin/env bash
# The second replay, issue #458, written under out/ beside this script:
#   run.sh FOUNDRY_FILE pilot     the pilot's three tasks, each with its planted change as one more attempt
#   run.sh FOUNDRY_FILE rest [N]  only after the pilot's conditions hold: the pilot's three and the rest's tasks, the
#                                 first rest_count of tasks.json's rest_order (the seeded order); with N, only the first N
#                                 of those that have no record in out/ yet run, with those that have one read back
#   run.sh plan pilot|rest [N]    says what that start would read back, run again and run new, and its cap; it moves
#                                 nothing, writes nothing and calls no model
#   run.sh cap                    prints what was spent before out/ and the cap each phase would get; spends nothing
# The whole replay never passes $50.00: the spend of every earlier output folder out-*/ beside this script is taken off
# the cap, and replay-cases itself counts every call already recorded in out/.
# A start refuses while a file of the setup is not committed, so the commit a start records is the setup it ran. The
# setup is what the run reads from the repo: auditor/, this folder and the 2026-11 folder's tree_outputs.py, except
# *.md files, the run's own records (out/ and out-*/ beside this script) and the dry check's (dry-check/), which the
# run never reads, and the engine's three cases files.
# What a start reads back from out/ is decided in two steps, against every start recorded in out/starts:
#   - What every case reads alike: auditor/, tree_outputs.py, settings.json, the cases files by hash and the replay's
#     arguments. A change of any of them moves out/ to out-moved-<time>/ and the phase runs from an empty out/.
#   - Otherwise, case by case: a case's records are read back when its own inputs, its case object as make_cases.py
#     writes it (attempts, planted change, image) and its trees (case_inputs.py), are those of the last start that ran
#     it; a case whose inputs changed is moved to out-moved-<time>/<task>/ and runs again, and a case with no records
#     runs. A start recorded before case_inputs.py existed gives its case object from its own cases.json, and its
#     trees are taken as unchanged, since it did not record them.
# Every spend moved aside still counts against the cap. The images in Docker are not checked.
# This script never reads the Foundry file; only the auditor's foundry.py does, when replay-cases starts.
set -euo pipefail
shopt -s nullglob globstar

usage="usage: run.sh FOUNDRY_FILE pilot | rest [N], run.sh plan pilot | rest [N], or run.sh cap"
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
repo=$(cd -- "$here/../.." && pwd)
here_in_repo=$(realpath --relative-to="$repo" "$here")
out="$here/out"
trees=/var/tmp/auditor-replay-2
runs="$HOME/blamingo-runs"
cases_files=(
  "$runs/zarr-developers__zarr-python/v1/cases.json"
  "$runs/conan-io__conan/v1/cases.json"
  "$runs/getmoto__moto/v1/cases.json"
)
whole_cap=50.00
pilot_cap=6.00
model=claude-opus-5-5
effort=high
seal_runs=2
max_edits=60
# The auditor's environment is kept outside the repo, since auditor/.venv is not ignored by git.
export UV_PROJECT_ENVIRONMENT=/var/tmp/auditor-replay-2-env
setup_reads=(auditor "$here_in_repo" experiments/auditor-replay-30-2026-11/tree_outputs.py)
shared_reads=(auditor experiments/auditor-replay-30-2026-11/tree_outputs.py "$here_in_repo/settings.json")

# Prints, of the paths on stdin, those that are part of the setup.
setup_paths() {
  local path
  while IFS= read -r path; do
    case "$path" in
      *.md | "$here_in_repo"/out/* | "$here_in_repo"/out-*/* | "$here_in_repo"/dry-check/*) ;;
      *) echo "$path" ;;
    esac
  done
}

spend_of() {
  if (( $# )); then
    jq -s '[.[] | .spend[]?.usd] | add // 0' "$@"
  else
    echo 0
  fi
}

# Sets spent_before, left and pilot_left from the earlier output folders out-*/.
count_earlier() {
  earlier=("$here"/out-*/**/calls.jsonl)
  spent_before=$(spend_of "${earlier[@]}")
  left=$(jq -n --argjson whole "$whole_cap" --argjson spent "$spent_before" '$whole - $spent')
  pilot_left=$(jq -n --argjson left "$left" --argjson pilot "$pilot_cap" '[$left, $pilot] | min')
}
count_earlier

as_json() { if (( $# )); then printf '%s\n' "$@" | jq -R . | jq -s -c .; else echo '[]'; fi; }

# For `run.sh plan`: prints what the start would do, given what would be left of the cap, and exits.
plan_and_exit() {
  local left_then=$1 cap_then
  cap_then=$left_then
  if [[ $phase == pilot ]]; then
    cap_then=$(jq -n --argjson left "$left_then" --argjson pilot "$pilot_cap" '[$left, $pilot] | min')
  fi
  jq -n --arg phase "$phase" --arg setup "$setup_since_out" --argjson cap "$cap_then" \
    --argjson read_back "$(as_json "${read_back[@]}")" --argjson run_again "$(as_json "${run_again[@]}")" \
    --argjson new "$(as_json "${new[@]}")" --argjson tasks "$(as_json "${tasks[@]}")" \
    '{state: "Planned", phase: $phase, setup_since_out: $setup, cases_read_back: $read_back,
      cases_run_again: $run_again, cases_new: $new, cap_usd: $cap, tasks: $tasks}'
  exit 0
}

if [[ $# -eq 1 && $1 == cap ]]; then
  jq -n --argjson spent "$spent_before" --argjson files "${#earlier[@]}" --argjson pilot "$pilot_left" \
    --argjson rest "$left" '{spent_before_out: $spent, earlier_calls_files: $files, pilot_cap: $pilot, rest_cap: $rest}'
  exit 0
fi
if [[ $# -lt 2 || $# -gt 3 ]]; then
  echo "$usage" >&2
  exit 2
fi
planning=false
if [[ $1 == plan ]]; then
  planning=true
else
  foundry_file=$(realpath -e -- "$1") || { echo "the Foundry file $1 does not exist; $usage" >&2; exit 2; }
fi
phase=$2
batch=${3:-}
if [[ -n $batch && ! ( $phase == rest && $batch =~ ^[1-9][0-9]*$ ) ]]; then
  echo "N is a whole number above 0, and only rest takes it; $usage" >&2
  exit 2
fi

mapfile -t pilot < <(jq -r '.pilot[]' "$here/tasks.json")
mapfile -t rest < <(jq -r '.rest_order[:.rest_count][]' "$here/tasks.json")
case "$phase" in
  pilot)
    tasks=("${pilot[@]}")
    cap_usd=$pilot_left
    ;;
  rest)
    # The rest's tasks with a record in out/ are read back; with N, only the first N without one run this start.
    tasks=("${pilot[@]}")
    waiting=0
    for task in "${rest[@]}"; do
      if [[ -f "$out/$task/case.json" ]]; then
        tasks+=("$task")
      elif [[ -z $batch ]] || (( waiting < batch )); then
        tasks+=("$task")
        waiting=$((waiting + 1))
      fi
    done
    cap_usd=$left
    ;;
  *)
    echo "$usage" >&2
    exit 2
    ;;
esac

if jq -n --argjson cap "$cap_usd" -e '$cap <= 0' > /dev/null; then
  echo "nothing is left of the \$$whole_cap cap: \$$spent_before was spent in $here/out-*" >&2
  exit 2
fi

head=$(git -C "$repo" rev-parse HEAD)
mapfile -t not_committed < <({
  git -C "$repo" diff --name-only HEAD -- "${setup_reads[@]}"
  git -C "$repo" ls-files --others --exclude-standard -- "${setup_reads[@]}"
} | setup_paths | sort -u)
if (( ${#not_committed[@]} )); then
  echo "files of the setup are not committed, so the commit a start records would not be the setup it ran;" \
    "commit them first: ${not_committed[*]}" >&2
  exit 2
fi
# The cases files' sha256 by their path under ~/blamingo-runs, such as "conan-io__conan/v1/cases.json".
cases_sha256=$(sha256sum -- "${cases_files[@]}" | jq -R -s -c --arg runs "$runs/" \
  'split("\n") | map(select(length > 0) | capture("^(?<sha>[0-9a-f]{64})  (?<path>.*)$") | {(.path | ltrimstr($runs)): .sha}) | add')
if [[ $phase == rest ]]; then
  # Once a rest start is recorded in out/, the pilot's records may have been moved to an out-*/ folder.
  rest_setups=("$out"/starts/rest-*/setup.json)
  if (( ! ${#rest_setups[@]} )); then
    for task in "${pilot[@]}"; do
      if [[ ! -f "$out/$task/case.json" ]]; then
        echo "the pilot has not run: $out/$task/case.json is missing; run the pilot first" >&2
        exit 2
      fi
    done
    pilot_setups=("$out"/starts/pilot-*/setup.json)
    if (( ! ${#pilot_setups[@]} )); then
      echo "no record of the pilot's start in $out/starts; the pilot must run through this script" >&2
      exit 2
    fi
  fi
fi

# The cases file, the preflight and each case's own inputs, made before anything in out/ is moved.
staging=$(mktemp -d /var/tmp/auditor-replay-2-start.XXXXXX)
trap 'rm -rf -- "$staging"' EXIT
python3 -I "$here/make_cases.py" --out "$staging/cases.json" --cases "${cases_files[@]}" > /dev/null
python3 -I "$here/preflight.py" --tasks "${tasks[@]}" --cases "$staging/cases.json" --trees "$trees" \
  > "$staging/preflight.jsonl" || { cat "$staging/preflight.jsonl"; echo "preflight found faults" >&2; exit 1; }
case_inputs=$(python3 -I "$here/case_inputs.py" --cases "$staging/cases.json" --trees "$trees" --tasks "${tasks[@]}")

setup_since_out=NotChecked
moved_out_to=""
read_back=()
run_again=()
new=()
earlier_starts=("$out"/starts/*/setup.json)
if (( ${#earlier_starts[@]} )); then
  mapfile -t start_commits < <(jq -r .commit "${earlier_starts[@]}" | sort -u)
  setup_changes=()
  for commit in "${start_commits[@]}"; do
    if ! git -C "$repo" cat-file -e "$commit^{commit}" 2> /dev/null; then
      echo "a start in $out/starts ran at $commit, which this repo does not have, so whether the setup changed" \
        "since cannot be told" >&2
      exit 2
    fi
    mapfile -t -O "${#setup_changes[@]}" setup_changes < <(
      git -C "$repo" diff --name-only "$commit" HEAD -- "${shared_reads[@]}" | setup_paths)
  done
  if jq -e -s --argjson now "$cases_sha256" 'any(.[]; .cases_sha256 != $now)' "${earlier_starts[@]}" > /dev/null; then
    setup_changes+=("the engine's cases files, by their hashes")
  fi
  if jq -e -s --arg model "$model" --arg effort "$effort" --argjson seal "$seal_runs" --argjson edits "$max_edits" \
      'any(.[]; .model != $model or .effort != $effort or .seal_runs != $seal or .max_edits != $edits)' \
      "${earlier_starts[@]}" > /dev/null; then
    setup_changes+=("the replay's arguments")
  fi
  if (( ${#setup_changes[@]} )); then
    setup_since_out=Changed
    mapfile -t setup_changes < <(printf '%s\n' "${setup_changes[@]}" | sort -u)
    in_out=("$out"/**/calls.jsonl)
    left_after_move=$(jq -n --argjson left "$left" --argjson out_spend "$(spend_of "${in_out[@]}")" '$left - $out_spend')
    if jq -n --argjson cap "$left_after_move" -e '$cap <= 0' > /dev/null; then
      echo "nothing is left of the \$$whole_cap cap once the spend in $out counts as earlier" >&2
      exit 2
    fi
    if $planning; then
      new=("${tasks[@]}")
      plan_and_exit "$left_after_move"
    fi
    # mktemp makes a new empty folder, which the rename of out/ then takes the place of.
    moved_out_to=$(mktemp -d "$here/out-moved-$(date -u +%Y%m%dT%H%M%SZ)-XXXX")
    mv -T -- "$out" "$moved_out_to"
    new=("${tasks[@]}")
    echo "setup Changed since the starts in out/ (at ${start_commits[*]}): changes of what every case reads:" \
      "${#setup_changes[@]}, among them ${setup_changes[*]:0:5}; out/ moved to $moved_out_to;" \
      "the $phase runs again from an empty out/"
  else
    setup_since_out=Unchanged
    for task in "${tasks[@]}"; do
      if [[ ! -e "$out/$task" ]]; then
        new+=("$task")
        continue
      fi
      last_start=""
      while IFS=$'\t' read -r _ folder; do
        last_start=$folder
      done < <(for setup in "${earlier_starts[@]}"; do
        jq -r --arg task "$task" --arg folder "$(dirname -- "$setup")" \
          'select(.tasks | index($task)) | [.started_at, $folder] | @tsv' "$setup"
      done | sort)
      recorded=null
      if [[ -n $last_start ]]; then
        recorded=$(jq -c --arg task "$task" '.case_inputs[$task] // null' "$last_start/setup.json")
        if [[ $recorded == null && -f "$last_start/cases.json" ]]; then
          recorded=$(python3 -I "$here/case_inputs.py" --case-only --cases "$last_start/cases.json" --tasks "$task" \
            | jq -c --arg task "$task" '.[$task] // null')
        fi
      fi
      if jq -n -e --argjson was "$recorded" --argjson now "$(jq -c --arg task "$task" '.[$task]' <<< "$case_inputs")" \
          '$was != null and $was.case == $now.case and ($was.trees == null or $was.trees == $now.trees)' > /dev/null; then
        read_back+=("$task")
      else
        run_again+=("$task")
      fi
    done
    if $planning; then
      in_moved=()
      for task in "${run_again[@]}"; do
        in_moved+=("$out/$task"/**/calls.jsonl)
      done
      plan_and_exit "$(jq -n --argjson left "$left" --argjson moved "$(spend_of "${in_moved[@]}")" '$left - $moved')"
    fi
    if (( ${#run_again[@]} )); then
      in_moved=()
      for task in "${run_again[@]}"; do
        in_moved+=("$out/$task"/**/calls.jsonl)
      done
      left_after_move=$(jq -n --argjson left "$left" --argjson moved "$(spend_of "${in_moved[@]}")" '$left - $moved')
      if jq -n --argjson cap "$left_after_move" -e '$cap <= 0' > /dev/null; then
        echo "nothing is left of the \$$whole_cap cap once the spend of ${run_again[*]} counts as earlier" >&2
        exit 2
      fi
      moved_out_to=$(mktemp -d "$here/out-moved-$(date -u +%Y%m%dT%H%M%SZ)-XXXX")
      for task in "${run_again[@]}"; do
        mv -T -- "$out/$task" "$moved_out_to/$task"
      done
    fi
    echo "setup Unchanged since the starts in out/ (at ${start_commits[*]}; nothing every case reads changed since):" \
      "read back ${#read_back[@]} (${read_back[*]:-none}); run again ${#run_again[@]}, whose own inputs changed" \
      "(${run_again[*]:-none}${moved_out_to:+, moved to $moved_out_to}); new ${#new[@]}"
  fi
  if [[ -n $moved_out_to ]]; then
    count_earlier
    if [[ $phase == rest ]]; then cap_usd=$left; else cap_usd=$pilot_left; fi
  fi
else
  new=("${tasks[@]}")
  if $planning; then
    plan_and_exit "$left"
  fi
fi

mkdir -p "$out/starts"
start=$(mktemp -d "$out/starts/$phase-$(date -u +%Y%m%dT%H%M%SZ)-XXXX")
cp -- "$staging/cases.json" "$staging/preflight.jsonl" "$start/"

jq -n --arg phase "$phase" --arg commit "$head" --arg at "$(date -u +%Y-%m-%dT%H:%M:%S.%NZ)" \
  --argjson cap "$cap_usd" --argjson spent "$spent_before" \
  --arg setup "$setup_since_out" --arg moved "$moved_out_to" \
  --argjson hashes "$cases_sha256" --argjson inputs "$case_inputs" \
  --argjson read_back "$(as_json "${read_back[@]}")" --argjson run_again "$(as_json "${run_again[@]}")" \
  --argjson new "$(as_json "${new[@]}")" \
  --arg model "$model" --arg effort "$effort" --argjson seal "$seal_runs" --argjson edits "$max_edits" \
  --args \
  '{phase: $phase, commit: $commit, started_at: $at, cap_usd: $cap, spent_before_out: $spent,
    setup_since_out: $setup, moved_out_to: $moved,
    cases_read_back: $read_back, cases_run_again: $run_again, cases_new: $new,
    model: $model, effort: $effort, seal_runs: $seal, max_edits: $edits,
    cases_sha256: $hashes, case_inputs: $inputs, tasks: $ARGS.positional}' \
  "${tasks[@]}" > "$start/setup.json"

replay_status=0
nice -n 10 uv run --project "$repo/auditor" blamingo-auditor replay-cases \
  --cases "$start/cases.json" --tasks "${tasks[@]}" \
  --trees "$trees" --out "$out" --cap-usd "$cap_usd" \
  --runner container --settings "$here/settings.json" \
  --foundry-file "$foundry_file" --model "$model" --effort "$effort" \
  --seal-runs "$seal_runs" --max-edits "$max_edits" \
  > "$start/report.printed.json" 2> "$start/stderr.txt" || replay_status=$?

# pytest's output per tree, for the independent reader; it calls no model.
outputs_status=0
nice -n 10 python3 -I "$repo/experiments/auditor-replay-30-2026-11/tree_outputs.py" --out "$out" --trees "$trees" \
  --images "$here/images.json" --settings "$here/settings.json" --tasks "${tasks[@]}" \
  > "$start/tree-outputs.txt" 2>&1 || outputs_status=$?

jq -c '{state, totals}' "$start/report.printed.json" || true
cat "$start/stderr.txt"
echo "records of this start: $start"
echo "replay-cases exit status $replay_status (0 Replayed, 1 StoppedAtTheCap or another state, 2 a wrong argument)"
echo "tree_outputs.py exit status $outputs_status"
if (( replay_status != 0 )); then
  exit "$replay_status"
fi
exit "$outputs_status"
