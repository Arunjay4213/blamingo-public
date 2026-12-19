#!/usr/bin/env bash
# The rerun of the second replay's cases that the fixes of #513, #515 and #517 target, with the auditor on main, written
# under out/ beside this script:
#   run.sh FOUNDRY_FILE sample   the sample's three cases (tasks.json `sample`)
#   run.sh FOUNDRY_FILE rest     the other six, only once the sample's three records are in out/; the sample is read back
#   run.sh cap                   prints what was spent and the cap each phase would get; spends nothing
# Caps: the whole rerun never passes $15.00, the spend of every earlier output folder out-*/ beside this script taken
# off it; the sample spends at most $6.00 and the rest at most $10.00, on top of what out/ already holds, since
# replay-cases counts every call recorded in out/ against the cap it is given.
# The cases, trees, images, runner settings and planted changes are the second replay's, by reference: its
# make_cases.py, preflight.py, settings.json and images.json, its trees under /var/tmp/auditor-replay-2, and the
# engine's three cases files, whose hashes each start records.
# A start refuses while a file of the setup is not committed (auditor/, this folder, the second replay's folder and
# tree_outputs.py, except *.md files and records), and refuses when the setup or a cases file changed since a start
# recorded in out/, so both phases run on one auditor; to run again on a changed auditor, move out/ aside by hand.
# This script never reads the Foundry file; only the auditor's foundry.py does, when replay-cases starts.
set -euo pipefail
shopt -s nullglob

usage="usage: run.sh FOUNDRY_FILE sample|rest, or run.sh cap"
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
repo=$(cd -- "$here/../.." && pwd)
here_in_repo=$(realpath --relative-to="$repo" "$here")
replay="$repo/experiments/auditor-replay-2"
replay_in_repo=experiments/auditor-replay-2
out="$here/out"
trees=/var/tmp/auditor-replay-2
runs="$HOME/blamingo-runs"
cases_files=(
  "$runs/zarr-developers__zarr-python/v1/cases.json"
  "$runs/conan-io__conan/v1/cases.json"
  "$runs/getmoto__moto/v1/cases.json"
)
whole_cap=15.00
sample_cap=6.00
rest_cap=10.00
model=claude-opus-5-5
effort=high
seal_runs=2
max_edits=60
# The auditor's environment is kept outside the repo, apart from the second replay's, whose auditor differs.
export UV_PROJECT_ENVIRONMENT=/var/tmp/auditor-fixes-rerun-env
setup_reads=(auditor "$here_in_repo" "$replay_in_repo" experiments/auditor-replay-30-2026-11/tree_outputs.py)

# Prints, of the paths on stdin, those that are part of the setup.
setup_paths() {
  local path
  while IFS= read -r path; do
    case "$path" in
      *.md | "$here_in_repo"/out/* | "$here_in_repo"/out-*/* | "$here_in_repo"/dry-check/*) ;;
      "$replay_in_repo"/out/* | "$replay_in_repo"/out-*/* | "$replay_in_repo"/dry-check/* | "$replay_in_repo"/reading/*) ;;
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

earlier=("$here"/out-*/*/calls.jsonl)
spent_before=$(spend_of "${earlier[@]}")
in_out=("$out"/*/calls.jsonl)
spent_in_out=$(spend_of "${in_out[@]}")
left=$(jq -n --argjson whole "$whole_cap" --argjson spent "$spent_before" '$whole - $spent')
# The cap given to replay-cases, which counts what out/ holds: what out/ holds plus the phase's own cap, and never
# more than what is left of the whole.
phase_cap() {
  jq -n --argjson left "$left" --argjson in_out "$spent_in_out" --argjson phase "$1" '[$left, $in_out + $phase] | min'
}

if [[ $# -eq 1 && $1 == cap ]]; then
  jq -n --argjson before "$spent_before" --argjson in_out "$spent_in_out" --argjson sample "$(phase_cap "$sample_cap")" \
    --argjson rest "$(phase_cap "$rest_cap")" --argjson whole "$whole_cap" \
    '{whole_cap: $whole, spent_before_out: $before, spent_in_out: $in_out,
      sample_cap_given_to_replay_cases: $sample, rest_cap_given_to_replay_cases: $rest}'
  exit 0
fi
if [[ $# -ne 2 ]]; then
  echo "$usage" >&2
  exit 2
fi
foundry_file=$(realpath -e -- "$1") || { echo "the Foundry file $1 does not exist; $usage" >&2; exit 2; }
phase=$2

mapfile -t sample < <(jq -r '.sample[]' "$here/tasks.json")
mapfile -t rest < <(jq -r '.rest[]' "$here/tasks.json")
case "$phase" in
  sample)
    tasks=("${sample[@]}")
    cap_usd=$(phase_cap "$sample_cap")
    ;;
  rest)
    tasks=("${sample[@]}" "${rest[@]}")
    cap_usd=$(phase_cap "$rest_cap")
    for task in "${sample[@]}"; do
      if [[ ! -f "$out/$task/case.json" ]]; then
        echo "the sample has not run: $out/$task/case.json is missing; run the sample first" >&2
        exit 2
      fi
    done
    ;;
  *)
    echo "$usage" >&2
    exit 2
    ;;
esac
if jq -n --argjson cap "$cap_usd" --argjson in_out "$spent_in_out" -e '$cap <= $in_out' > /dev/null; then
  echo "nothing is left of the \$$whole_cap cap: \$$spent_before was spent in $here/out-* and \$$spent_in_out in $out" >&2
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
cases_sha256=$(sha256sum -- "${cases_files[@]}" | jq -R -s -c --arg runs "$runs/" \
  'split("\n") | map(select(length > 0) | capture("^(?<sha>[0-9a-f]{64})  (?<path>.*)$") | {(.path | ltrimstr($runs)): .sha}) | add')
earlier_starts=("$out"/starts/*/setup.json)
if (( ${#earlier_starts[@]} )); then
  changes=()
  for commit in $(jq -r .commit "${earlier_starts[@]}" | sort -u); do
    if ! git -C "$repo" cat-file -e "$commit^{commit}" 2> /dev/null; then
      echo "a start in $out/starts ran at $commit, which this repo does not have" >&2
      exit 2
    fi
    mapfile -t -O "${#changes[@]}" changes < <(git -C "$repo" diff --name-only "$commit" HEAD -- "${setup_reads[@]}" | setup_paths)
  done
  if jq -e -s --argjson now "$cases_sha256" 'any(.[]; .cases_sha256 != $now)' "${earlier_starts[@]}" > /dev/null; then
    changes+=("the engine's cases files, by their hashes")
  fi
  if (( ${#changes[@]} )); then
    echo "the setup changed since a start in $out/starts, so the two phases would not run on one auditor:" \
      "$(printf '%s\n' "${changes[@]}" | sort -u | head -5 | tr '\n' ' ')- move $out aside by hand to run again" >&2
    exit 2
  fi
fi

staging=$(mktemp -d /var/tmp/auditor-fixes-rerun-start.XXXXXX)
trap 'rm -rf -- "$staging"' EXIT
python3 -I "$replay/make_cases.py" --out "$staging/cases.json" --cases "${cases_files[@]}" > /dev/null
python3 -I "$replay/preflight.py" --tasks "${tasks[@]}" --cases "$staging/cases.json" --trees "$trees" \
  > "$staging/preflight.jsonl" || { cat "$staging/preflight.jsonl"; echo "preflight found faults" >&2; exit 1; }

mkdir -p "$out/starts"
start=$(mktemp -d "$out/starts/$phase-$(date -u +%Y%m%dT%H%M%SZ)-XXXX")
cp -- "$staging/cases.json" "$staging/preflight.jsonl" "$start/"
jq -n --arg phase "$phase" --arg commit "$head" --arg at "$(date -u +%Y-%m-%dT%H:%M:%S.%NZ)" \
  --argjson cap "$cap_usd" --argjson before "$spent_before" --argjson in_out "$spent_in_out" \
  --argjson hashes "$cases_sha256" \
  --arg model "$model" --arg effort "$effort" --argjson seal "$seal_runs" --argjson edits "$max_edits" \
  --args \
  '{phase: $phase, commit: $commit, started_at: $at, cap_usd: $cap, spent_before_out: $before, spent_in_out: $in_out,
    model: $model, effort: $effort, seal_runs: $seal, max_edits: $edits, cases_sha256: $hashes,
    tasks: $ARGS.positional}' \
  "${tasks[@]}" > "$start/setup.json"

replay_status=0
nice -n 10 uv run --project "$repo/auditor" blamingo-auditor replay-cases \
  --cases "$start/cases.json" --tasks "${tasks[@]}" \
  --trees "$trees" --out "$out" --cap-usd "$cap_usd" \
  --runner container --settings "$replay/settings.json" \
  --foundry-file "$foundry_file" --model "$model" --effort "$effort" \
  --seal-runs "$seal_runs" --max-edits "$max_edits" \
  > "$start/report.printed.json" 2> "$start/stderr.txt" || replay_status=$?

# pytest's output per tree, for the reader; it calls no model.
outputs_status=0
nice -n 10 python3 -I "$repo/experiments/auditor-replay-30-2026-11/tree_outputs.py" --out "$out" --trees "$trees" \
  --images "$replay/images.json" --settings "$replay/settings.json" --tasks "${tasks[@]}" \
  > "$start/tree-outputs.txt" 2>&1 || outputs_status=$?

python3 -I "$here/compare.py" --tasks "${tasks[@]}" > "$start/compare.jsonl" || true
jq -c '{state, totals: (.totals | {cases, by_ending, merged_change, spend})}' "$start/report.printed.json" || true
cat "$start/compare.jsonl"
cat "$start/stderr.txt"
echo "records of this start: $start"
echo "replay-cases exit status $replay_status (0 Replayed, 1 StoppedAtTheCap or another state, 2 a wrong argument)"
echo "tree_outputs.py exit status $outputs_status"
if (( replay_status != 0 )); then
  exit "$replay_status"
fi
exit "$outputs_status"
