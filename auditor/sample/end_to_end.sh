#!/usr/bin/env bash
# The command line by hand on a tiny sample repo in a temporary folder: no model call, no container, nothing measured.
# The commit names are made up: the sample repo is two folders, not a git repo.
# The output is the one pasted in ../README.md, section Verify. It needs `jq` and Lean 4.36.0.
set -uo pipefail

AUDITOR=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$(mktemp -d)"
mkdir -p sealed/auditor_tests good bad

cat > ticket.txt <<'TEXT'
Add transfer(accounts, source, target, amount) to bank.py. It moves the amount from one account to another. An overdraft raises ValueError.
TEXT
echo '{"same account": "do nothing"}' > answers.json

cat > sealed/auditor_tests/test_transfer.py <<'TEXT'
import pytest

import bank


def test_transfer_keeps_the_total():
    """A transfer leaves the sum of the two balances unchanged."""
    accounts = {"a": 100, "b": 20}
    bank.transfer(accounts, "a", "b", 30)
    assert accounts["a"] + accounts["b"] == 120


def test_overdraft_is_refused():
    """A transfer of more than the balance is refused and moves nothing."""
    accounts = {"a": 10, "b": 0}
    with pytest.raises(ValueError):
        bank.transfer(accounts, "a", "b", 30)
    assert accounts == {"a": 10, "b": 0}
TEXT

cat > good/bank.py <<'TEXT'
def transfer(accounts, source, target, amount):
    if accounts[source] < amount:
        raise ValueError("Insufficient funds")
    accounts[source] -= amount
    accounts[target] += amount
TEXT
# Takes the money out and never puts it in.
cat > bad/bank.py <<'TEXT'
def transfer(accounts, source, target, amount):
    if accounts[source] < amount:
        raise ValueError("Insufficient funds")
    accounts[source] -= amount
TEXT
diff -u /dev/null good/bank.py > good.patch
diff -u /dev/null bad/bank.py > bad.patch
cp "$AUDITOR/lean/TransferConserves.lean" .

auditor() {
  uv run --quiet --project "$AUDITOR" blamingo-auditor "$@"
}

run() {
  echo "\$ blamingo-auditor $*"
  auditor "$@"
  echo "exit status $?"
  echo
}

uv run --quiet --project "$AUDITOR" python -c '
from pathlib import Path
from blamingo_auditor import certificate
private_pem, public_pem = certificate.generate_keys()
Path("auditor.key").write_text(private_pem)
Path("auditor.pub").write_text(public_pem)
'

run seal --vault vault --ticket-id T-1 --ticket ticket.txt --answers answers.json --answered-by made-up-person \
  --tests sealed --at 2026-11-21T10:00:00Z
SUITE=$(jq -r .suite_sha256 vault/log.jsonl)

run decide --vault vault --suite "$SUITE" --workspace good
run decide --vault vault --suite "$SUITE" --workspace bad
echo "\$ blamingo-auditor decide --vault vault --suite $SUITE --workspace bad | jq -r .feedback"
auditor decide --vault vault --suite "$SUITE" --workspace bad | jq -r .feedback
echo

run certify --vault vault --suite "$SUITE" --workspace good --change good.patch --agent made-up-agent \
  --model made-up-model --repo made-up/bank --base made-up-base --head made-up-good \
  --proof TransferConserves.lean --key auditor.key --at 2026-11-21T10:05:00Z --out good.certificate.json
run certify --vault vault --suite "$SUITE" --workspace bad --change bad.patch --agent made-up-agent \
  --model made-up-model --repo made-up/bank --base made-up-base --head made-up-bad \
  --key auditor.key --at 2026-11-21T10:06:00Z --out bad.certificate.json
echo "\$ jq . good.certificate.json"
jq . good.certificate.json
echo

run verify --certificate good.certificate.json --public-key auditor.pub
run verify --certificate bad.certificate.json --public-key auditor.pub
jq -c '.verdict = "Passed"' bad.certificate.json > forged.certificate.json
echo "(forged.certificate.json is bad.certificate.json with its verdict edited to Passed)"
run verify --certificate forged.certificate.json --public-key auditor.pub

jq -n --arg suite "$SUITE" --rawfile ticket ticket.txt '[{
  task_id: "T-1", ticket: $ticket, answers: {"same account": "do nothing"}, suite_sha256: $suite,
  gold_workspace: "good", changes: [{workspace: "bad", label: "MaintainerWouldReject"}]
}]' > cases.json
run replay --vault vault --cases cases.json

run check-vault --vault vault
echo "\$ cat vault/log.jsonl"
cat vault/log.jsonl
echo
sed -i 's/== 120/== 90/' "vault/blobs/$SUITE.json"
echo "(in the blob vault/blobs/$SUITE.json, == 120 is edited to == 90)"
run check-vault --vault vault
run decide --vault vault --suite "$SUITE" --workspace bad
echo "\$ ls bad good"
ls bad good
