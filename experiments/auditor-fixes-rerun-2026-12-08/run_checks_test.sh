#!/usr/bin/env bash
# A test of run.sh's checks with no spend and no key: run.sh, the files it reads and the second replay's scripts it
# calls are copied into a new temporary git repository under /var/tmp, `uv` is stood in for by a script that prints a
# made-up report and calls nothing, and tree_outputs.py by one that fails. It checks:
#   - no argument, or a Foundry file that does not exist, exits 2; `run.sh cap` gives the sample $6.00 and the rest
#     $10.00 of the $15.00;
#   - rest refuses before the sample's records exist;
#   - a sample start writes its own records folder, prints both exit statuses and exits with tree_outputs.py's status;
#   - a start refuses while a file of the setup is not committed;
#   - rest runs the nine, with a cap of what out/ holds plus $10.00;
#   - a start refuses once the setup changed since a start recorded in out/;
#   - the whole cap counts every out-*/ folder, and a start with nothing left is refused.
# Reads the real trees, images and engine cases files through the second replay's preflight.py and make_cases.py.
# Prints PASS or the first check that failed.
set -euo pipefail
shopt -s nullglob

here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
repo=$(cd -- "$here/../.." && pwd)
copy=$(mktemp -d /var/tmp/auditor-fixes-rerun-run-test.XXXXXX)
folder="$copy/experiments/auditor-fixes-rerun-2026-12-08"
replay="$copy/experiments/auditor-replay-2"
mkdir -p "$folder" "$replay" "$copy/experiments/auditor-replay-30-2026-11" "$copy/bin" "$copy/auditor"
cp "$here/run.sh" "$here/tasks.json" "$here/compare.py" "$folder/"
for file in make_cases.py preflight.py settings.json images.json tasks.json; do
  cp "$repo/experiments/auditor-replay-2/$file" "$replay/"
done
cp -r "$repo/experiments/auditor-replay-2/planted" "$replay/planted"
echo "the auditor" > "$copy/auditor/README.md"
printf '#!/usr/bin/env bash\necho %s\n' "'{\"state\": \"Replayed\", \"totals\": {\"cases\": 3}}'" > "$copy/bin/uv"
chmod +x "$copy/bin/uv"
printf 'import sys\nprint("made to fail")\nsys.exit(3)\n' > "$copy/experiments/auditor-replay-30-2026-11/tree_outputs.py"
: > "$copy/foundry.env"
git -C "$copy" init --quiet
commit() {
  git -C "$copy" add -A
  git -C "$copy" -c user.name=test -c user.email=test@localhost commit --quiet --allow-empty -m "$1"
}
commit one
export PATH="$copy/bin:$PATH"
mapfile -t sample < <(jq -r '.sample[]' "$here/tasks.json")

fail() {
  echo "FAIL: $1"
  exit 1
}
# start EXPECTED_STATUS ARGS...: runs run.sh and checks its exit status; the output is in $printed.
start() {
  local expected=$1 status=0
  shift
  printed=$("$folder/run.sh" "$@" 2>&1) || status=$?
  [[ $status -eq $expected ]] || fail "run.sh $* exited $status, not $expected: $printed"
}
call() {
  printf '{"call": "writing", "prompt": "", "reply": "", "spend": [{"input_tokens": 1, "output_tokens": 1, "usd": %s}]}\n' "$1"
}

start 2
start 2 /nonexistent/foundry.env sample
printed=$("$folder/run.sh" cap)
jq -e '.whole_cap == 15 and .sample_cap_given_to_replay_cases == 6 and .rest_cap_given_to_replay_cases == 10' \
  <<< "$printed" > /dev/null || fail "cap before any spend: $printed"
echo "ok: no argument and a missing Foundry file exit 2; cap: $(jq -c . <<< "$printed")"

start 2 "$copy/foundry.env" rest
grep -q 'the sample has not run' <<< "$printed" || fail "rest before the sample: $printed"
echo "ok: rest before the sample refused"

start 3 "$copy/foundry.env" sample
grep -q 'replay-cases exit status 0' <<< "$printed" && grep -q 'tree_outputs.py exit status 3' <<< "$printed" \
  || fail "the sample's start printed no statuses: $printed"
setups=("$folder"/out/starts/sample-*/setup.json)
[[ ${#setups[@]} -eq 1 ]] || fail "the sample left ${#setups[@]} setup.json files"
jq -e '.cap_usd == 6 and (.tasks | length) == 3 and (.cases_sha256 | length) == 3' "${setups[0]}" > /dev/null \
  || fail "the sample's setup.json is $(jq -c . "${setups[0]}")"
[[ -s "${setups[0]%/setup.json}/compare.jsonl" ]] || fail "the sample's start wrote no compare.jsonl"
echo "ok: the sample's start kept its records, with a cap of 6 and compare.jsonl"

echo "a new rule" > "$copy/auditor/new_rule.py"
start 2 "$copy/foundry.env" sample
grep -q 'not committed' <<< "$printed" || fail "an uncommitted file of the setup: $printed"
echo "ok: an uncommitted file under auditor/ refused"
rm -- "$copy/auditor/new_rule.py"

for task in "${sample[@]}"; do
  mkdir -p "$folder/out/$task"
  echo '{}' > "$folder/out/$task/case.json"
done
call 2 > "$folder/out/${sample[0]}/calls.jsonl"
echo "a reading" > "$folder/sample-reading.md"
commit "the sample's records and a reading"
start 3 "$copy/foundry.env" rest
setups=("$folder"/out/starts/rest-*/setup.json)
jq -e '.cap_usd == 12 and .spent_in_out == 2 and (.tasks | length) == 9' "${setups[0]}" > /dev/null \
  || fail "the rest's setup.json is $(jq -c . "${setups[0]}")"
echo "ok: rest ran the nine with a cap of out/'s \$2 plus \$10"

echo "a change of the auditor" > "$copy/auditor/rule.py"
commit "a change of the auditor"
start 2 "$copy/foundry.env" rest
grep -q 'the setup changed since a start' <<< "$printed" || fail "a change of the setup since a start: $printed"
echo "ok: a change of the auditor since a start refused: $(head -c 160 <<< "$printed")"
rm -- "$copy/auditor/rule.py"
commit "the auditor as it was"

mkdir -p "$folder/out-old/x"
call 13 > "$folder/out-old/x/calls.jsonl"
printed=$("$folder/run.sh" cap)
jq -e '.spent_before_out == 13 and .sample_cap_given_to_replay_cases == 2 and .rest_cap_given_to_replay_cases == 2' \
  <<< "$printed" > /dev/null || fail "cap after \$13 earlier and \$2 in out/: $printed"
echo "ok: cap after \$13 in out-old/ and \$2 in out/: $(jq -c . <<< "$printed")"
commit "an earlier folder"
start 2 "$copy/foundry.env" rest
grep -q 'nothing is left of the' <<< "$printed" || fail "rest with nothing left: $printed"
echo "ok: rest with nothing left refused: $printed"
echo "PASS ($copy can be removed)"
