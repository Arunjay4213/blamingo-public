#!/usr/bin/env bash
# A test of run.sh's checks with no spend and no key: run.sh and the files it reads are copied into a new temporary
# git repository under /var/tmp, `uv` is stood in for by a script that prints a made-up report and calls nothing, and
# tree_outputs.py by one that fails. It checks:
#   - a pilot start writes its own records folder, prints the summary and both exit statuses, and exits non-zero when
#     tree_outputs.py fails; a second start keeps the first one's records;
#   - rest refuses before the pilot's records exist;
#   - rest reads the records back when nothing the run reads changed, refuses while a file of the setup is not
#     committed, and moves out/ aside and runs its 25 (the pilot's three and the rest's 22) after a change of what
#     every case reads (auditor/, tree_outputs.py, a cases file's hash);
#   - the change of 2026-12-08, case by case: with pilot 2's records in out/ (conan 20208, conan 20472, moto 10070, a
#     start that recorded no case_inputs), the pilot of conan 20208, 20385 and 20472 reads back the two conan cases
#     and runs only conan 20385; rest then runs again moto 10070, whose planted change was taken out, and reads back
#     the pilot's three; a change to auditor/ after that runs all 25 again;
#   - the rest in batches: after a change of run.sh alone, `plan rest 8` reads back the pilot's three, writes
#     nothing, and names the first 8 of rest_order as new; `rest 8` runs those 8; `rest 14` then reads back the
#     pilot's three and those 8 and runs the other 14 of the 22; N is refused on the pilot and when it is not a number;
#   - the cap printed by `run.sh cap` is $50.00 less the spend of every calls.jsonl under out-*/, made-up records here,
#     and both phases refuse to start once nothing is left.
# Reads the real trees, images and engine cases files through preflight.py and make_cases.py, as run.sh does.
# Prints PASS or the first check that failed.
set -euo pipefail
shopt -s nullglob

here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
copy=$(mktemp -d /var/tmp/auditor-replay-2-run-test.XXXXXX)
folder="$copy/experiments/auditor-replay-2"
mkdir -p "$folder" "$copy/experiments/auditor-replay-30-2026-11" "$copy/bin"
cp "$here/run.sh" "$here/tasks.json" "$here/make_cases.py" "$here/preflight.py" "$here/case_inputs.py" \
  "$here/images.json" "$here/settings.json" "$folder/"
cp -r "$here/planted" "$folder/planted"
printf '#!/usr/bin/env bash\necho %s\n' "'{\"state\": \"Replayed\", \"totals\": {\"cases\": 3}}'" > "$copy/bin/uv"
chmod +x "$copy/bin/uv"
printf 'import sys\nprint("made to fail")\nsys.exit(3)\n' > "$copy/experiments/auditor-replay-30-2026-11/tree_outputs.py"
: > "$copy/foundry.env"
git -C "$copy" init --quiet
git -C "$copy" add -A
git -C "$copy" -c user.name=test -c user.email=test@localhost commit --quiet -m one
export PATH="$copy/bin:$PATH"
mapfile -t pilot < <(jq -r '.pilot[]' "$here/tasks.json")
first=${pilot[0]}
last=${pilot[2]}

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
jq -e '.cap_usd == 6 and .spent_before_out == 0 and (.tasks | length) == 3 and (.cases_sha256 | length) == 3' \
  "${setups[0]}" > /dev/null || fail "the pilot's setup.json is $(jq -c . "${setups[0]}")"
echo "ok: two pilot starts kept two records folders; exit 3 with the summary and both statuses"

status=0
refused=$("$folder/run.sh" "$copy/foundry.env" rest 2>&1) || status=$?
[[ $status -eq 2 ]] && grep -q 'the pilot has not run' <<< "$refused" || fail "rest before the pilot: exit $status, $refused"
echo "ok: rest before the pilot's records refused: $refused"

for task in "${pilot[@]}"; do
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
  jq -e --arg state "$1" '.setup_since_out == $state and (.tasks | length) == 25' "${setups[-1]}" > /dev/null \
    || fail "the rest start's setup.json is $(jq -c . "${setups[-1]}")"
  echo "ok: $(grep '^setup ' <<< "$printed")"
}
rest_start Unchanged
[[ -f "$folder/out/$last/case.json" ]] || fail "rest with the setup unchanged moved the pilot's records"

mkdir -p "$copy/docs" "$copy/site" "$copy/engine" "$folder/out/$first"
echo "a reading" > "$folder/pilot-reading.md"
echo "a decision" > "$copy/docs/DECISIONS.md"
echo "a page" > "$copy/site/index.js"
echo "an engine change" > "$copy/engine/grade.py"
echo '{"a": "record"}' > "$folder/out/$first/case.json"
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
call 2 > "$folder/out/$first/calls.jsonl"
rest_start Changed
moved=("$folder"/out-moved-*)
[[ ${#moved[@]} -eq 1 && -f "${moved[0]}/$last/case.json" && ! -e "$folder/out/$last" ]] \
  || fail "rest after a change of the setup did not move out/ aside: ${moved[*]}"
setups=("$folder"/out/starts/rest-*/setup.json)
[[ ${#setups[@]} -eq 1 ]] || fail "the moved out/ left ${#setups[@]} rest starts in the new out/"
jq -e --arg moved "${moved[0]}" '.moved_out_to == $moved and .spent_before_out == 2 and .cap_usd == 48' \
  "${setups[0]}" > /dev/null || fail "the rest start after the move has $(jq -c . "${setups[0]}")"
rest_start Unchanged
rm -- "${moved[0]}/$first/calls.jsonl"

setups=("$folder"/out/starts/rest-*/setup.json)
jq '.cases_sha256["conan-io__conan/v1/cases.json"] = "not-the-hash-of-today"' "${setups[-1]}" > "$copy/setup.json"
mv -- "$copy/setup.json" "${setups[-1]}"
rest_start Changed
moved=("$folder"/out-moved-*)
[[ ${#moved[@]} -eq 2 ]] || fail "rest after a change of an engine cases file did not move out/ aside: ${moved[*]}"

# The change of 2026-12-08. Pilot 2 ran conan 20208, conan 20472 and moto 10070 with its planted change, and its
# start recorded no case_inputs; then moto 10070 left the known-effect check for conan 20385.
mv -T -- "$folder/out" "$folder/out-before-pilot-3"
old_pilot=(conan-io__conan-20208 conan-io__conan-20472 getmoto__moto-10070)
jq --args '.rest = ([.pilot[], .rest[]] - $ARGS.positional | sort) | .pilot = $ARGS.positional' "${old_pilot[@]}" \
  < "$here/tasks.json" > "$folder/tasks.json"
commit "pilot 2's tasks"
status=0
printed=$("$folder/run.sh" "$copy/foundry.env" pilot 2>&1) || status=$?
[[ $status -eq 3 ]] || fail "pilot 2's start exited $status: $printed"
setups=("$folder"/out/starts/pilot-*/setup.json)
jq 'del(.case_inputs, .cases_read_back, .cases_run_again, .cases_new)' "${setups[0]}" > "$copy/setup.json"
mv -- "$copy/setup.json" "${setups[0]}"
for task in "${old_pilot[@]}"; do
  mkdir -p "$folder/out/$task"
  echo '{}' > "$folder/out/$task/case.json"
done
cp -- "$here/tasks.json" "$folder/tasks.json"
commit "pilot 3's tasks"
status=0
printed=$("$folder/run.sh" "$copy/foundry.env" pilot 2>&1) || status=$?
[[ $status -eq 3 ]] || fail "pilot 3's start exited $status: $printed"
setups=("$folder"/out/starts/pilot-*/setup.json)
jq -e '.setup_since_out == "Unchanged"
       and .cases_read_back == ["conan-io__conan-20208", "conan-io__conan-20472"]
       and .cases_new == ["conan-io__conan-20385"] and .cases_run_again == []' "${setups[-1]}" > /dev/null \
  || fail "pilot 3's start: $(jq -c '{setup_since_out, cases_read_back, cases_new, cases_run_again}' "${setups[-1]}"), $printed"
[[ -f "$folder/out/conan-io__conan-20208/case.json" && -f "$folder/out/getmoto__moto-10070/case.json" ]] \
  || fail "pilot 3's start moved a record it should have left"
echo "ok: $(grep '^setup ' <<< "$printed")"
mkdir -p "$folder/out/conan-io__conan-20385"
echo '{}' > "$folder/out/conan-io__conan-20385/case.json"
status=0
printed=$("$folder/run.sh" "$copy/foundry.env" rest 2>&1) || status=$?
[[ $status -eq 3 ]] || fail "rest after pilot 3 exited $status: $printed"
setups=("$folder"/out/starts/rest-*/setup.json)
jq -e '.setup_since_out == "Unchanged" and .cases_run_again == ["getmoto__moto-10070"]
       and .cases_read_back == ["conan-io__conan-20208", "conan-io__conan-20385", "conan-io__conan-20472"]
       and (.cases_new | length) == 21' "${setups[-1]}" > /dev/null \
  || fail "rest after pilot 3: $(jq -c '{setup_since_out, cases_read_back, cases_run_again}' "${setups[-1]}"), $printed"
moved_case=$(jq -r .moved_out_to "${setups[-1]}")
[[ -f "$moved_case/getmoto__moto-10070/case.json" && ! -e "$folder/out/getmoto__moto-10070" ]] \
  || fail "rest after pilot 3 did not move moto 10070's records to $moved_case"
echo "ok: $(grep '^setup ' <<< "$printed")"
echo "another rule" > "$copy/auditor/another_rule.py"
commit "a change of the auditor"
rest_start Changed
setups=("$folder"/out/starts/rest-*/setup.json)
jq -e '(.cases_new | length) == 25 and .cases_read_back == []' "${setups[-1]}" > /dev/null \
  || fail "rest after a change of the auditor did not run all 25: $(jq -c '{cases_new, cases_read_back}' "${setups[-1]}")"

# The rest in batches (option B of 2026-12-08), from the pilot's three records alone, after a change of run.sh only.
mv -T -- "$folder/out" "$folder/out-before-batches"
status=0
printed=$("$folder/run.sh" "$copy/foundry.env" pilot 2>&1) || status=$?
[[ $status -eq 3 ]] || fail "the pilot before the batches exited $status: $printed"
for task in "${pilot[@]}"; do
  mkdir -p "$folder/out/$task"
  echo '{}' > "$folder/out/$task/case.json"
done
echo "# a change of the driver alone" >> "$folder/run.sh"
commit "a change of run.sh"
mapfile -t rest_run < <(jq -r '.rest_order[:.rest_count][]' "$here/tasks.json")
starts_before=$(ls "$folder/out/starts" | wc -l)
planned=$("$folder/run.sh" plan rest 8)
[[ $(ls "$folder/out/starts" | wc -l) -eq $starts_before ]] || fail "run.sh plan wrote a start"
jq -e --argjson pilot "$(jq -c .pilot "$here/tasks.json")" --argjson first "$(jq -c '.rest_order[:8]' "$here/tasks.json")" \
  '.state == "Planned" and .setup_since_out == "Unchanged" and .cases_read_back == $pilot and .cases_new == $first
   and .cases_run_again == []' <<< "$planned" > /dev/null || fail "plan rest 8 after a change of run.sh: $planned"
echo "ok: plan rest 8 after a change of run.sh alone: $(jq -c '{state, setup_since_out, cases_read_back, new: (.cases_new | length), cap_usd}' <<< "$planned")"
batch_start() {
  local printed status=0
  printed=$("$folder/run.sh" "$copy/foundry.env" rest "$1" 2>&1) || status=$?
  [[ $status -eq 3 ]] || fail "rest $1 exited $status: $printed"
  echo "ok: rest $1: $(grep '^setup ' <<< "$printed")"
}
batch_start 8
setups=("$folder"/out/starts/rest-*/setup.json)
jq -e --argjson pilot "$(jq -c .pilot "$here/tasks.json")" --argjson first "$(jq -c '.rest_order[:8]' "$here/tasks.json")" \
  '.cases_read_back == $pilot and .cases_new == $first and (.tasks | length) == 11' "${setups[-1]}" > /dev/null \
  || fail "rest 8: $(jq -c '{cases_read_back, cases_new, cases_run_again}' "${setups[-1]}")"
for task in "${rest_run[@]:0:8}"; do
  mkdir -p "$folder/out/$task"
  echo '{}' > "$folder/out/$task/case.json"
done
batch_start 14
setups=("$folder"/out/starts/rest-*/setup.json)
jq -e --argjson done "$(jq -c '.pilot + .rest_order[:8]' "$here/tasks.json")" \
  --argjson next "$(jq -c '.rest_order[8:22]' "$here/tasks.json")" \
  '.cases_read_back == $done and .cases_new == $next and .cases_run_again == [] and (.tasks | length) == 25' \
  "${setups[-1]}" > /dev/null || fail "rest 14: $(jq -c '{cases_read_back, cases_new, cases_run_again}' "${setups[-1]}")"
for refused in "pilot 3" "rest 0" "rest eight"; do
  status=0
  printed=$("$folder/run.sh" "$copy/foundry.env" $refused 2>&1) || status=$?
  [[ $status -eq 2 ]] || fail "run.sh $refused exited $status: $printed"
done
echo "ok: run.sh pilot 3, rest 0 and rest eight refused with exit 2"

expect() {
  local printed
  printed=$("$folder/run.sh" cap)
  jq -e "$1" <<< "$printed" > /dev/null || fail "expected $1, got $(jq -c . <<< "$printed")"
  echo "ok: $(jq -c . <<< "$printed")"
}
expect '.spent_before_out == 0 and .pilot_cap == 6 and .rest_cap == 50'
mkdir -p "$folder/out-pilot-3/$first" "$folder/out-old/$last"
{ call 10.5; call 0.25; } > "$folder/out-pilot-3/$first/calls.jsonl"
{ echo '{"call": "reading", "prompt": "", "error": "x", "spend": []}'; call 3; } > "$folder/out-old/$last/calls.jsonl"
expect '.spent_before_out == 13.75 and .pilot_cap == 6 and .rest_cap == 36.25'
call 35 > "$folder/out-old/calls.jsonl"
expect '.spent_before_out == 48.75 and .pilot_cap == 1.25 and .rest_cap == 1.25'
call 1.25 > "$folder/out-old/not-a-calls-file.jsonl"
mkdir -p "$folder/out-pilot-4/$last"
call 1.25 > "$folder/out-pilot-4/$last/calls.jsonl"
expect '.spent_before_out == 50 and .pilot_cap == 0 and .rest_cap == 0'
for phase in pilot rest; do
  status=0
  refused=$("$folder/run.sh" "$copy/foundry.env" "$phase" 2>&1) || status=$?
  [[ $status -eq 2 ]] && grep -q 'nothing is left of the' <<< "$refused" \
    || fail "run.sh $phase with nothing left: exit $status, $refused"
  echo "ok: run.sh $phase refused: $refused"
done
echo "PASS ($copy can be removed)"
