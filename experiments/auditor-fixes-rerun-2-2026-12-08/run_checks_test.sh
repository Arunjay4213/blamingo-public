#!/usr/bin/env bash
# A test of run.sh's checks with no spend and no key, a thin copy of ../auditor-fixes-rerun-2026-12-08/run_checks_test.sh
# for one phase: run.sh, the files it reads and the second replay's scripts it calls are copied into a new temporary
# git repository under /var/tmp, `uv` is stood in for by a script that prints a made-up report and calls nothing, and
# tree_outputs.py by one that fails. It checks:
#   - no argument, a phase other than `run`, or a Foundry file that does not exist, exits 2; `run.sh cap` gives $4.00;
#   - a start writes its own records folder with compare.jsonl, prints both exit statuses and exits with
#     tree_outputs.py's status;
#   - a start refuses while a file of the setup is not committed, and once the setup changed since a recorded start;
#   - the cap counts every out-*/ folder, and a start with nothing left is refused.
# Reads the real trees, images and engine cases files through the second replay's preflight.py and make_cases.py.
# Prints PASS or the first check that failed.
set -euo pipefail
shopt -s nullglob

here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
repo=$(cd -- "$here/../.." && pwd)
copy=$(mktemp -d /var/tmp/auditor-fixes-rerun-2-run-test.XXXXXX)
folder="$copy/experiments/auditor-fixes-rerun-2-2026-12-08"
replay="$copy/experiments/auditor-replay-2"
mkdir -p "$folder" "$replay" "$copy/experiments/auditor-replay-30-2026-11" "$copy/bin" "$copy/auditor"
cp "$here/run.sh" "$here/tasks.json" "$here/compare.py" "$folder/"
for file in make_cases.py preflight.py settings.json images.json tasks.json; do
  cp "$repo/experiments/auditor-replay-2/$file" "$replay/"
done
cp -r "$repo/experiments/auditor-replay-2/planted" "$replay/planted"
echo "the auditor" > "$copy/auditor/README.md"
printf '#!/usr/bin/env bash\necho %s\n' "'{\"state\": \"Replayed\", \"totals\": {\"cases\": 2}}'" > "$copy/bin/uv"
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
start 2 "$copy/foundry.env" sample
start 2 /nonexistent/foundry.env run
printed=$("$folder/run.sh" cap)
jq -e '.whole_cap == 4 and .cap_given_to_replay_cases == 4' <<< "$printed" > /dev/null || fail "cap before any spend: $printed"
echo "ok: no argument, another phase and a missing Foundry file exit 2; cap: $(jq -c . <<< "$printed")"

start 3 "$copy/foundry.env" run
grep -q 'replay-cases exit status 0' <<< "$printed" && grep -q 'tree_outputs.py exit status 3' <<< "$printed" \
  || fail "the start printed no statuses: $printed"
setups=("$folder"/out/starts/run-*/setup.json)
[[ ${#setups[@]} -eq 1 ]] || fail "the start left ${#setups[@]} setup.json files"
jq -e '.cap_usd == 4 and (.tasks | length) == 2 and (.cases_sha256 | length) == 3' "${setups[0]}" > /dev/null \
  || fail "the start's setup.json is $(jq -c . "${setups[0]}")"
[[ -s "${setups[0]%/setup.json}/compare.jsonl" ]] || fail "the start wrote no compare.jsonl"
echo "ok: the start kept its records, with a cap of 4 and compare.jsonl"

echo "a new rule" > "$copy/auditor/new_rule.py"
start 2 "$copy/foundry.env" run
grep -q 'not committed' <<< "$printed" || fail "an uncommitted file of the setup: $printed"
echo "ok: an uncommitted file under auditor/ refused"
commit "a change of the auditor"
start 2 "$copy/foundry.env" run
grep -q 'the setup changed since a start' <<< "$printed" || fail "a change of the setup since a start: $printed"
echo "ok: a change of the auditor since a start refused"
rm -- "$copy/auditor/new_rule.py"
commit "the auditor as it was"

mkdir -p "$folder/out/conan-io__conan-20208" "$folder/out-old/x"
call 1 > "$folder/out/conan-io__conan-20208/calls.jsonl"
call 3 > "$folder/out-old/x/calls.jsonl"
commit "records"
printed=$("$folder/run.sh" cap)
jq -e '.spent_before_out == 3 and .spent_in_out == 1 and .cap_given_to_replay_cases == 1' <<< "$printed" > /dev/null \
  || fail "cap after \$3 earlier and \$1 in out/: $printed"
echo "ok: cap after \$3 in out-old/ and \$1 in out/: $(jq -c . <<< "$printed")"
start 2 "$copy/foundry.env" run
grep -q 'nothing is left of the' <<< "$printed" || fail "a start with nothing left: $printed"
echo "ok: a start with nothing left refused: $printed"
echo "PASS ($copy can be removed)"
