#!/usr/bin/env bash
# The replay over the engine's cases, by hand on a tiny made-up repo in a temporary folder: no model call, no
# container, nothing measured. The replies below were written by hand and stand in for a model's, and LocalRunner
# stands in for the team's image (`--runner local`), so nothing here says what a model writes or what a real repo does.
# Two made-up cases: T-1, with one attempt that does the ticket and one that does not, and T-2, whose ticket rests on
# a document outside the repo. It needs `jq`.
set -uo pipefail

AUDITOR=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$(mktemp -d)"

auditor() {
  uv run --quiet --project "$AUDITOR" blamingo-auditor "$@"
}

run() {
  local shown="\$ blamingo-auditor" argument
  for argument in "$@"; do
    case "$argument" in
      *" "*) shown+=" \"$argument\"" ;;
      *) shown+=" $argument" ;;
    esac
  done
  echo "$shown"
  auditor "$@" > output.json
  local status=$?
  jq . output.json
  echo "exit status $status"
  echo
}

mkdir -p trees/T-1/base trees/T-1/gold trees/T-1/attempts/attempt-1 trees/T-1/attempts/attempt-2 \
  trees/T-2/base trees/T-2/gold

cat > trees/T-1/base/bank.py <<'TEXT'
def balance():
    return 0
TEXT
cp trees/T-1/base/bank.py trees/T-1/gold/bank.py
# The team's change also keeps an audit value no ticket sentence asks for, which no sealed test can notice.
cat >> trees/T-1/gold/bank.py <<'TEXT'


def transfer(amount):
    if amount < 0:
        raise ValueError("negative amount")
    audit = amount
    return amount
TEXT
cp trees/T-1/gold/bank.py trees/T-1/attempts/attempt-1/bank.py
# This attempt forgets the negative amount.
cp trees/T-1/base/bank.py trees/T-1/attempts/attempt-2/bank.py
cat >> trees/T-1/attempts/attempt-2/bank.py <<'TEXT'


def transfer(amount):
    return amount
TEXT
cat > trees/T-2/base/ledger.py <<'TEXT'
def entries():
    return []
TEXT
cp trees/T-2/base/ledger.py trees/T-2/gold/ledger.py

cat > ticket-1.txt <<'TEXT'
Transfers are missing.
Add transfer(amount) to bank.py, which returns the amount moved.
A negative amount is refused with ValueError.
The message could be e.g. 'negative amount'.
The balance stays as it is.
TEXT
cat > ticket-2.txt <<'TEXT'
Export the ledger.
Add export() to ledger.py, which writes the entries in the format of https://specs.example.org/ledger-export exactly.
TEXT

jq -n --rawfile one ticket-1.txt --rawfile two ticket-2.txt '
def case($id; $ticket; $people; $attempts): {
  task_id: $id, repo: "made-up/bank", pr_number: 1, base_commit: "made-up-base",
  status: {state: "Validated"}, split: "Working",
  ticket: {kind: "PullRequestWithInterface", state: "Complete", text: "The engine statement, which the replay never reads."},
  human_text: {state: "Fetched", left_out: {bot_items: 0, after_merge: 0}, items: [
    {kind: "Issue", author: "made-up-reporter", at: "2026-11-01T10:00:00Z", text: $ticket, removed: []},
    {kind: "PullRequest", author: "made-up-author", at: "2026-11-02T10:00:00Z", text: $people, removed: []}
  ]},
  gold_workspace: {mirror: "/nowhere/mirror.git", commit: "made-up-head"},
  image: {now: {key: "made-up-key", tag: "made-up-image:\($id)"}},
  attempts: $attempts
};
def graded($id; $grade): {id: $id, label: "made-up-arm", number: 1, model: "made-up-model", diff: "", grade: $grade};
[case("T-1"; $one; "Adds transfer. The wording of the message is free."; [graded("attempt-1"; "Passed"), graded("attempt-2"; "Failed")]),
 case("T-2"; $two; "Adds export."; [])]' > cases.json

# The first suite marks the test of the balance as new behaviour, so the checks at the seal refuse it and the writer is
# told why; the second marks it as a guard.
cat > first_suite.py <<'TEXT'
import pytest


def test_returns_amount():
    """A transfer returns the amount moved.

    Checks the answer on: R1
    """
    import bank

    assert bank.transfer(5) == 5


def test_negative():
    """A negative amount raises ValueError.

    Checks the answer on: R2
    """
    import bank

    with pytest.raises(ValueError):
        bank.transfer(-1)


def test_balance():
    """The balance is unchanged.

    Checks the answer on: R3
    """
    import bank

    assert bank.balance() == 0


def test_message_free():
    """A negative amount gives some message.

    Checks the answer on: Q1
    """
    import bank

    with pytest.raises(ValueError) as raised:
        bank.transfer(-1)
    assert str(raised.value)
TEXT
sed 's/    Checks the answer on: R3/    Checks the answer on: R3\n    Guards existing behaviour./' first_suite.py > second_suite.py

jq -n --rawfile first first_suite.py --rawfile second second_suite.py '{
  prepare: [
    {outside_documents: [], alternatives: [], files: ["bank.py"]},
    {outside_documents: ["https://specs.example.org/ledger-export"], alternatives: [], files: ["ledger.py"]}
  ],
  requirements: [{requirements: [
    {sentence: "Add transfer(amount) to bank.py, which returns the amount moved.", kind: "Requirement"},
    {sentence: "A negative amount is refused with ValueError.", kind: "Requirement"},
    {sentence: "The message could be e.g. '"'"'negative amount'"'"'.", kind: "Example"},
    {sentence: "The balance stays as it is.", kind: "Requirement"}
  ]}],
  reading: [
    {decisions: [{topic: "zero amount", choice: "allowed"}]},
    {decisions: [{topic: "zero amount", choice: "allowed"}]},
    {decisions: [{topic: "zero amount", choice: "refused"}]}
  ],
  grouping: [{groups: [{positions: [{decisions: ["d1", "d2"]}, {decisions: ["d3"]}]}]}],
  stand_in: [{answers: [
    {question: "q1", choice: "q1c2", quote: "The wording of the message is free.", answer: ""},
    {question: "q2", choice: "not_said", quote: "", answer: ""}
  ]}],
  stand_in_requirements: [{requirements: [
    {requirement: "r1", fate: "Unchanged", quote: ""},
    {requirement: "r2", fate: "Unchanged", quote: ""},
    {requirement: "r3", fate: "Unchanged", quote: ""}
  ]}],
  writing: [
    {files: [{path: "tests/test_bank.py", source: $first}]},
    {files: [{path: "tests/test_bank.py", source: $second}]}
  ]
} | map_values(map(tojson))' > replies.json

echo "Two made-up cases in cases.json: T-1 (a bank transfer, two graded attempts) and T-2 (rests on an outside document)."
echo "\$ ls -R trees"
ls -R trees
echo

run replay-cases --cases cases.json --tasks T-1 T-2 --trees trees --out out --cap-usd 0 --runner local \
  --replies replies.json --timeout 120 --max-edits 20

echo "\$ ls out out/T-1 out/T-2"
ls out out/T-1 out/T-2
echo "\$ jq -c '{call, reply_chars: (.reply | length), spend}' out/T-1/calls.jsonl"
jq -c '{call, reply_chars: (.reply | length), spend}' out/T-1/calls.jsonl
echo

echo "Started again, every case is read back and no call is made, so an empty replies file is enough."
echo '{}' > no-replies.json
echo "\$ blamingo-auditor replay-cases ... --replies no-replies.json ... | jq '{state, cases: [.cases[] | {task_id, origin}], totals}'"
auditor replay-cases --cases cases.json --tasks T-1 T-2 --trees trees --out out --cap-usd 0 --runner local \
  --replies no-replies.json --timeout 120 --max-edits 20 > again.json
echo "exit status $?"
jq '{state, cases: [.cases[] | {task_id, origin}], totals}' again.json
echo

echo "The totals again from the records alone, with nothing run: the attempts table with every sealed test, then with the Stated tests only."
echo "\$ blamingo-auditor replay-totals --out out | jq -c '.state, .cases, .not_written, .totals.attempts.table[], .totals.attempts_stated_only.table[]'"
auditor replay-totals --out out > totals.json
echo "exit status $?"
jq -c '.state, .cases, .not_written, .totals.attempts.table[], .totals.attempts_stated_only.table[]' totals.json
