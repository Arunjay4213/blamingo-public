#!/usr/bin/env bash
# The replay of issue #342, written under out/ beside this script:
#   run.sh FOUNDRY_FILE pilot   the pilot's three tasks, each with its planted change as one more attempt
#   run.sh FOUNDRY_FILE rest    all 30, only after the pilot's conditions hold; the records already in out/ are read
#                               back when the setup is unchanged since every start recorded there, and otherwise out/
#                               is moved to out-moved-<time>/ and all 30 run again, the pilot's three among them
#   run.sh cap                  prints what was spent before out/ and the cap each phase would get; spends nothing
# The whole replay never passes $45.00: the spend of every earlier output folder out-*/ beside this script is taken off
# the cap, and replay-cases itself counts every call already recorded in out/.
# The setup is what the run reads from the repo: auditor/, this folder and the 2026-11 folder's tree_outputs.py, except
# *.md files and the run's own records (out/ and out-*/ beside this script), and the engine's two cases files by hash.
# A start refuses while a file of the setup is not committed, so the commit a start records is the setup it ran.
# A change of setup is a file of the setup changed between a start's commit and HEAD, or a cases file's hash changed.
# The trees and images under /var/tmp and in Docker are not checked.
# This script never reads the Foundry file; only the auditor's foundry.py does, when replay-cases starts.
set -euo pipefail
shopt -s nullglob globstar

usage="usage: run.sh FOUNDRY_FILE pilot|rest, or run.sh cap"
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
repo=$(cd -- "$here/../.." && pwd)
here_in_repo=$(realpath --relative-to="$repo" "$here")
out="$here/out"
trees=/var/tmp/auditor-replay-30
runs="$HOME/blamingo-runs"
cases_sentry="$runs/getsentry__sentry-python/v3/cases.json"
cases_tox="$runs/tox-dev__tox/v1/cases.json"
whole_cap=45.00
pilot_cap=6.00
# The auditor's environment is kept outside the repo, since auditor/.venv is not ignored by git.
export UV_PROJECT_ENVIRONMENT=/var/tmp/auditor-replay-30-env
setup_reads=(auditor "$here_in_repo" experiments/auditor-replay-30-2026-11/tree_outputs.py)

# Prints, of the paths on stdin, those that are part of the setup.
setup_paths() {
  local path
  while IFS= read -r path; do
    case "$path" in
      *.md | "$here_in_repo"/out/* | "$here_in_repo"/out-*/*) ;;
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

earlier=("$here"/out-*/**/calls.jsonl)
spent_before=$(spend_of "${earlier[@]}")
left=$(jq -n --argjson whole "$whole_cap" --argjson spent "$spent_before" '$whole - $spent')
pilot_left=$(jq -n --argjson left "$left" --argjson pilot "$pilot_cap" '[$left, $pilot] | min')

if [[ $# -eq 1 && $1 == cap ]]; then
  jq -n --argjson spent "$spent_before" --argjson files "${#earlier[@]}" --argjson pilot "$pilot_left" \
    --argjson rest "$left" '{spent_before_out: $spent, earlier_calls_files: $files, pilot_cap: $pilot, rest_cap: $rest}'
  exit 0
fi
if [[ $# -ne 2 ]]; then
  echo "$usage" >&2
  exit 2
fi
foundry_file=$(realpath -e -- "$1") || { echo "the Foundry file $1 does not exist; $usage" >&2; exit 2; }
phase=$2

mapfile -t pilot < <(jq -r '.pilot[]' "$here/tasks.json")
mapfile -t rest < <(jq -r '.rest[]' "$here/tasks.json")
case "$phase" in
  pilot)
    tasks=("${pilot[@]}")
    cap_usd=$pilot_left
    ;;
  rest)
    # All 30: the pilot's three are read back (WrittenBefore), and replay-cases counts what they spent.
    tasks=("${pilot[@]}" "${rest[@]}")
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
sha_sentry=$(sha256sum "$cases_sentry" | cut -d' ' -f1)
sha_tox=$(sha256sum "$cases_tox" | cut -d' ' -f1)
setup_since_out=NotChecked
moved_out_to=""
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
  mapfile -t start_commits < <(jq -r .commit "$out"/starts/*/setup.json | sort -u)
  setup_changes=()
  for commit in "${start_commits[@]}"; do
    if ! git -C "$repo" cat-file -e "$commit^{commit}" 2> /dev/null; then
      echo "a start in $out/starts ran at $commit, which this repo does not have, so whether the setup changed" \
        "since cannot be told" >&2
      exit 2
    fi
    mapfile -t -O "${#setup_changes[@]}" setup_changes < <(
      git -C "$repo" diff --name-only "$commit" HEAD -- "${setup_reads[@]}" | setup_paths)
  done
  if jq -e -s --arg sentry "$sha_sentry" --arg tox "$sha_tox" \
      'any(.[]; .cases_sha256.sentry_python_v3 != $sentry or .cases_sha256.tox_v1 != $tox)' \
      "$out"/starts/*/setup.json > /dev/null; then
    setup_changes+=("the engine's cases files, by their hashes")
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
    # mktemp makes a new empty folder, which the rename of out/ then takes the place of.
    moved_out_to=$(mktemp -d "$here/out-moved-$(date -u +%Y%m%dT%H%M%SZ)-XXXX")
    mv -T -- "$out" "$moved_out_to"
    earlier=("$here"/out-*/**/calls.jsonl)
    spent_before=$(spend_of "${earlier[@]}")
    left=$(jq -n --argjson whole "$whole_cap" --argjson spent "$spent_before" '$whole - $spent')
    cap_usd=$left
    echo "setup Changed since the starts in out/ (at ${start_commits[*]}): changes of the setup:" \
      "${#setup_changes[@]}, among them ${setup_changes[*]:0:5}; out/ moved to $moved_out_to;" \
      "all 30 run, the pilot's three again"
  else
    setup_since_out=Unchanged
    echo "setup Unchanged since the starts in out/ (at ${start_commits[*]}; nothing the run reads changed since):" \
      "the records in out/ are read back, the pilot's three among them"
  fi
fi

mkdir -p "$out/starts"
start=$(mktemp -d "$out/starts/$phase-$(date -u +%Y%m%dT%H%M%SZ)-XXXX")
python3 -I "$here/make_cases.py" --out "$start/cases.json" --cases "$cases_sentry" "$cases_tox" > /dev/null
python3 -I "$here/preflight.py" --tasks "${tasks[@]}" --cases "$start/cases.json" --trees "$trees" \
  > "$start/preflight.jsonl" || { cat "$start/preflight.jsonl"; echo "preflight found faults" >&2; exit 1; }

jq -n --arg phase "$phase" --arg commit "$head" --arg at "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
  --argjson cap "$cap_usd" --argjson spent "$spent_before" \
  --arg setup "$setup_since_out" --arg moved "$moved_out_to" \
  --arg sentry "$sha_sentry" --arg tox "$sha_tox" \
  --args \
  '{phase: $phase, commit: $commit, started_at: $at, cap_usd: $cap, spent_before_out: $spent,
    setup_since_out: $setup, moved_out_to: $moved,
    model: "claude-opus-5-5", effort: "high", seal_runs: 2, max_edits: 60,
    cases_sha256: {sentry_python_v3: $sentry, tox_v1: $tox}, tasks: $ARGS.positional}' \
  "${tasks[@]}" > "$start/setup.json"

replay_status=0
nice -n 10 uv run --project "$repo/auditor" blamingo-auditor replay-cases \
  --cases "$start/cases.json" --tasks "${tasks[@]}" \
  --trees "$trees" --out "$out" --cap-usd "$cap_usd" \
  --runner container --settings "$here/settings.json" \
  --foundry-file "$foundry_file" --model claude-opus-5-5 --effort high \
  --seal-runs 2 --max-edits 60 \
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
