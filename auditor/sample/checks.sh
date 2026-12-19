#!/usr/bin/env bash
# What a pass means, by hand on a tiny sample repo in a temporary folder, with the real Lean: no model call, no
# container, nothing measured. The tests, the Lean texts and the predicate below were written by hand and stand in for
# a model's replies, so nothing here says what a model writes, translates or proves.
# It needs `jq` and Lean 4.36.0.
set -uo pipefail

AUDITOR=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$(mktemp -d)"
mkdir -p first/auditor_tests sealed/auditor_tests before changed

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
  auditor "$@"
  echo "exit status $?"
  echo
}

show() {
  local file
  for file in "$@"; do
    echo "\$ cat $file"
    cat "$file"
    echo
  done
}

cat > ticket.txt <<'TEXT'
Add transfer(accounts, source, target, amount) to bank.py. It moves the amount from one account to another.
TEXT
echo '{"same account": "do nothing"}' > answers.json

cat > before/bank.py <<'TEXT'
def balance(accounts, name):
    return accounts[name]


def fee(amount: int) -> int:
    """A transfer costs 2, and is free from an amount of 500."""
    if amount >= 500:
        return 0
    return 2
TEXT
# The branch for a negative amount is taken by no sealed test.
cp before/bank.py changed/bank.py
cat >> changed/bank.py <<'TEXT'


def transfer(accounts, source, target, amount):
    if amount < 0:
        raise ValueError("negative")
    accounts[source] -= amount
    accounts[target] += amount
TEXT
# The labels keep the files' times out of the patch, so it is the same on every run.
diff -u --label a/bank.py --label b/bank.py before/bank.py changed/bank.py > change.patch

# The second test never calls transfer, so it passes on the code as it is before the change.
cat > first/auditor_tests/test_transfer.py <<'TEXT'
import bank


def test_transfer_keeps_the_total():
    """A transfer leaves the sum of the two balances unchanged.

    Checks the ticket.
    """
    accounts = {"a": 100, "b": 20}
    bank.transfer(accounts, "a", "b", 30)
    assert accounts["a"] + accounts["b"] == 120


def test_a_transfer_to_the_same_account_changes_nothing():
    """A transfer from an account to itself leaves its balance as it was.

    Checks the answer on: same account
    """
    accounts = {"a": 100}
    assert accounts == {"a": 100}
TEXT
sed 's/^    assert accounts == {"a": 100}$/    bank.transfer(accounts, "a", "a", 30)\n&/' \
  first/auditor_tests/test_transfer.py > sealed/auditor_tests/test_transfer.py

echo "== 1. A suite with a test that passes already is not sealed, and is sealed once the test is corrected =="
echo
show before/bank.py first/auditor_tests/test_transfer.py
run seal --vault vault --ticket-id T-1 --ticket ticket.txt --answers answers.json --answered-by made-up-person \
  --tests first --base-workspace before --at 2026-11-22T10:00:00Z
echo "\$ ls vault"
ls vault 2>&1
echo
echo "\$ diff first/auditor_tests/test_transfer.py sealed/auditor_tests/test_transfer.py"
diff first/auditor_tests/test_transfer.py sealed/auditor_tests/test_transfer.py
echo
run seal --vault vault --ticket-id T-1 --ticket ticket.txt --answers answers.json --answered-by made-up-person \
  --tests sealed --base-workspace before --at 2026-11-22T10:00:00Z
SUITE=$(jq -r .suite_sha256 vault/log.jsonl)

echo "== 2. A change passes with a branch no sealed test takes, and its certificate lists the edit no test noticed =="
echo
show change.patch
uv run --quiet --project "$AUDITOR" python -c '
from pathlib import Path
from blamingo_auditor import certificate
private_pem, public_pem = certificate.generate_keys()
Path("auditor.key").write_text(private_pem)
Path("auditor.pub").write_text(public_pem)
'
run certify --vault vault --suite "$SUITE" --workspace changed --change change.patch --agent made-up-agent \
  --model made-up-model --repo made-up/bank --base made-up-base --head made-up-head --base-workspace before \
  --key auditor.key --at 2026-11-22T10:05:00Z --out certificate.json
echo "\$ jq .edits certificate.json"
jq .edits certificate.json
echo
run verify --certificate certificate.json --public-key auditor.pub

echo "== 3. A proof that says something of its function is Proved, and one that says nothing is not =="
echo
RULE="The fee is never more than 2."
cat > translation.lean <<'TEXT'
def fee (amount : Int) : Int := if amount ≥ 500 then 0 else 2
TEXT
cat > statement.lean <<'TEXT'
theorem blamingo_rule (amount : Int) : fee amount ≤ 2
TEXT
cat > proof.lean <<'TEXT'
by
  unfold fee
  split <;> omega
TEXT
# Holds for any function named fee, so it says nothing of this one.
cat > reflexive.statement.lean <<'TEXT'
theorem blamingo_rule (amount : Int) : fee amount = fee amount
TEXT
cat > reflexive.proof.lean <<'TEXT'
rfl
TEXT
cat > predicate.py <<'TEXT'
def holds(arguments, answer):
    return "returned" in answer and answer["returned"] <= 2
TEXT
jq -n --rawfile translate translation.lean --rawfile state statement.lean --rawfile prove proof.lean \
  '{translate: [$translate], state: [$state], prove: [$prove]}' > replies.json
jq -n --rawfile translate translation.lean --rawfile state reflexive.statement.lean \
  --rawfile prove reflexive.proof.lean --rawfile predicate predicate.py \
  '{translate: [$translate], state: [$state], prove: [$prove], predicate: [$predicate]}' > replies.reflexive.json

show translation.lean statement.lean proof.lean
run prove --vault vault --workspace changed --module bank --function fee --rule "$RULE" --replies replies.json
run proof-status --vault vault --workspace changed
show reflexive.statement.lean reflexive.proof.lean predicate.py
run prove --vault vault.reflexive --workspace changed --module bank --function fee --rule "$RULE" \
  --replies replies.reflexive.json
run proof-status --vault vault.reflexive --workspace changed
run certify --vault vault --suite "$SUITE" --workspace changed --change change.patch --agent made-up-agent \
  --model made-up-model --repo made-up/bank --base made-up-base --head made-up-head --base-workspace before \
  --key auditor.key --at 2026-11-22T10:10:00Z --out proved.certificate.json
run verify --certificate proved.certificate.json --public-key auditor.pub
