#!/usr/bin/env bash
# A test of run.sh's checks with no spend and no key: run.sh and the files it reads are copied into a new temporary
# git repository under /var/tmp, `uv` is stood in for by a script that prints a made-up report and calls nothing, and
# tree_outputs.py by one that fails. It checks:
#   - a pilot start writes its own records folder, prints the summary and both exit statuses, and exits non-zero when
#     tree_outputs.py fails; a second start keeps the first one's records;
#   - rest refuses when the repo is at another commit than the pilot's last start;
#   - the cap printed by `run.sh cap` is $45.00 less the spend of every calls.jsonl under out-*/, made-up records here,
#     and both phases refuse to start once nothing is left.
# Reads the real trees, images and engine cases files through preflight.py and make_cases.py, as run.sh does.
# Prints PASS or the first check that failed.
set -euo pipefail
shopt -s nullglob

here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
copy=$(mktemp -d /var/tmp/auditor-replay-30-run-test.XXXXXX)
folder="$copy/experiments/auditor-replay-30"
mkdir -p "$folder" "$copy/experiments/auditor-replay-30-2026-11" "$copy/bin"
cp "$here/run.sh" "$here/tasks.json" "$here/make_cases.py" "$here/preflight.py" "$here/images.json" \
  "$here/settings.json" "$folder/"
cp -r "$here/planted" "$folder/planted"
printf '#!/usr/bin/env bash\necho %s\n' "'{\"state\": \"Replayed\", \"totals\": {\"cases\": 3}}'" > "$copy/bin/uv"
chmod +x "$copy/bin/uv"
printf 'import sys\nprint("made to fail")\nsys.exit(3)\n' > "$copy/experiments/auditor-replay-30-2026-11/tree_outputs.py"
: > "$copy/foundry.env"
git -C "$copy" init --quiet
git -C "$copy" add -A
git -C "$copy" -c user.name=test -c user.email=test@localhost commit --quiet -m one
export PATH="$copy/bin:$PATH"

fail() {
  echo "FAIL: $1"
  exit 1
}

for start in 1 2; do
  status=0
  printed=$("$folder/run.sh" "$copy/foundry.env" pilot 2>&1) || status=$?
  [[ $status -eq 3 ]] || fail "pilot start $start exited $status, not 3 (tree_outputs.py's): $printed"
  grep -q '"state":"Replayed"' <<< "$printed" || fail "pilot start $start printed no summary: $printed"
  grep -q 'replay-cases exit status 0' <<< "$printed" || fail "no replay-cases status: $printed"
  grep -q 'tree_outputs.py exit status 3' <<< "$printed" || fail "no tree_outputs.py status: $printed"
done
setups=("$folder"/out/starts/pilot-*/setup.json)
[[ ${#setups[@]} -eq 2 ]] || fail "two pilot starts left ${#setups[@]} setup.json files"
jq -e '.cap_usd == 6 and .spent_before_out == 0 and (.tasks | length) == 3' "${setups[0]}" > /dev/null \
  || fail "the pilot's setup.json is $(jq -c . "${setups[0]}")"
echo "ok: two pilot starts kept two records folders; exit 3 with the summary and both statuses"

status=0
refused=$("$folder/run.sh" "$copy/foundry.env" rest 2>&1) || status=$?
[[ $status -eq 2 ]] && grep -q 'the pilot has not run' <<< "$refused" || fail "rest before the pilot: exit $status, $refused"
echo "ok: rest before the pilot's records refused: $refused"

for task in $(jq -r '.pilot[]' "$folder/tasks.json"); do
  mkdir -p "$folder/out/$task"
  echo '{}' > "$folder/out/$task/case.json"
done
commit() {
  git -C "$copy" add -A
  git -C "$copy" -c user.name=test -c user.email=test@localhost commit --quiet --allow-empty -m "$1"
}
# rest_start EXPECTED_STATE: a rest start that must say EXPECTED_STATE and record it in its setup.json.
rest_start() {
  local printed status=0
  printed=$("$folder/run.sh" "$copy/foundry.env" rest 2>&1) || status=$?
  [[ $status -eq 3 ]] || fail "rest exited $status, not 3: $printed"
  grep -q "^setup $1 since the starts in out/" <<< "$printed" || fail "rest did not say setup $1: $printed"
  local setups=("$folder"/out/starts/rest-*/setup.json)
  jq -e --arg state "$1" '.setup_since_out == $state and (.tasks | length) == 30' "${setups[-1]}" > /dev/null \
    || fail "the rest start's setup.json is $(jq -c . "${setups[-1]}")"
  echo "ok: $(grep '^setup ' <<< "$printed")"
}
rest_start Unchanged
[[ -f "$folder/out/tox-dev__tox-4377/case.json" ]] || fail "rest with the setup unchanged moved the pilot's records"

mkdir -p "$copy/docs" "$copy/site" "$copy/engine" "$folder/out/tox-dev__tox-4345"
echo "a reading" > "$folder/pilot-reading.md"
echo "a decision" > "$copy/docs/DECISIONS.md"
echo "a page" > "$copy/site/index.js"
echo "an engine change" > "$copy/engine/grade.py"
echo '{"a": "record"}' > "$folder/out/tox-dev__tox-4345/case.json"
mkdir -p "$folder/out-pilot-old"
echo "an earlier record" > "$folder/out-pilot-old/notes.txt"
commit "markdown files, the run's records, and code the run does not read"
rest_start Unchanged
moved=("$folder"/out-moved-*)
(( ! ${#moved[@]} )) || fail "rest after a change outside what the run reads moved out/: ${moved[*]}"

# refused_dirty WHAT: rest must refuse, writing nothing, while a file the run reads is not committed.
refused_dirty() {
  local printed status=0 starts_before starts_after
  starts_before=$(ls "$folder/out/starts" | wc -l)
  printed=$("$folder/run.sh" "$copy/foundry.env" rest 2>&1) || status=$?
  starts_after=$(ls "$folder/out/starts" | wc -l)
  [[ $status -eq 2 && $starts_before -eq $starts_after ]] && grep -q 'not committed' <<< "$printed" \
    || fail "rest with $1 not committed: exit $status, $printed"
  echo "ok: rest with $1 refused: $printed"
}
mkdir -p "$copy/auditor"
echo "a new rule" > "$copy/auditor/new_rule.py"
refused_dirty "an untracked file under auditor/"
commit "a change of the setup"
echo "# a change" >> "$copy/experiments/auditor-replay-30-2026-11/tree_outputs.py"
refused_dirty "a change of tree_outputs.py"
git -C "$copy" checkout --quiet -- experiments/auditor-replay-30-2026-11/tree_outputs.py

call() {
  printf '{"call": "writing", "prompt": "", "reply": "", "spend": [{"input_tokens": 1, "output_tokens": 1, "usd": %s}]}\n' "$1"
}
call 2 > "$folder/out/tox-dev__tox-4345/calls.jsonl"
rest_start Changed
moved=("$folder"/out-moved-*)
[[ ${#moved[@]} -eq 1 && -f "${moved[0]}/tox-dev__tox-4377/case.json" && ! -e "$folder/out/tox-dev__tox-4377" ]] \
  || fail "rest after a change of the setup did not move out/ aside: ${moved[*]}"
setups=("$folder"/out/starts/rest-*/setup.json)
[[ ${#setups[@]} -eq 1 ]] || fail "the moved out/ left ${#setups[@]} rest starts in the new out/"
jq -e --arg moved "${moved[0]}" '.moved_out_to == $moved and .spent_before_out == 2 and .cap_usd == 43' \
  "${setups[0]}" > /dev/null || fail "the rest start after the move has $(jq -c . "${setups[0]}")"
rest_start Unchanged
rm -- "${moved[0]}/tox-dev__tox-4345/calls.jsonl"

setups=("$folder"/out/starts/rest-*/setup.json)
jq '.cases_sha256.tox_v1 = "not-the-hash-of-today"' "${setups[-1]}" > "$copy/setup.json"
mv -- "$copy/setup.json" "${setups[-1]}"
rest_start Changed
moved=("$folder"/out-moved-*)
[[ ${#moved[@]} -eq 2 ]] || fail "rest after a change of an engine cases file did not move out/ aside: ${moved[*]}"

expect() {
  local printed
  printed=$("$folder/run.sh" cap)
  jq -e "$1" <<< "$printed" > /dev/null || fail "expected $1, got $(jq -c . <<< "$printed")"
  echo "ok: $(jq -c . <<< "$printed")"
}
expect '.spent_before_out == 0 and .pilot_cap == 6 and .rest_cap == 45'
mkdir -p "$folder/out-pilot-3/tox-dev__tox-4345" "$folder/out-old/getsentry__sentry-python-6692"
{ call 10.5; call 0.25; } > "$folder/out-pilot-3/tox-dev__tox-4345/calls.jsonl"
{ echo '{"call": "reading", "prompt": "", "error": "x", "spend": []}'; call 3; } \
  > "$folder/out-old/getsentry__sentry-python-6692/calls.jsonl"
expect '.spent_before_out == 13.75 and .pilot_cap == 6 and .rest_cap == 31.25'
call 30 > "$folder/out-old/calls.jsonl"
expect '.spent_before_out == 43.75 and .pilot_cap == 1.25 and .rest_cap == 1.25'
call 1.25 > "$folder/out-old/not-a-calls-file.jsonl"
mkdir -p "$folder/out-pilot-4/tox-dev__tox-4377"
call 1.25 > "$folder/out-pilot-4/tox-dev__tox-4377/calls.jsonl"
expect '.spent_before_out == 45 and .pilot_cap == 0 and .rest_cap == 0'
for phase in pilot rest; do
  status=0
  refused=$("$folder/run.sh" "$copy/foundry.env" "$phase" 2>&1) || status=$?
  [[ $status -eq 2 ]] && grep -q 'nothing is left of the' <<< "$refused" \
    || fail "run.sh $phase with nothing left: exit $status, $refused"
  echo "ok: run.sh $phase refused: $refused"
done
echo "PASS ($copy can be removed)"
