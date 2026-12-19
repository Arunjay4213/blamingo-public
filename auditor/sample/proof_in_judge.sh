#!/usr/bin/env bash
# The three jobs on a made-up repo whose ticket holds an exact rule about a simple function of the base code, with
# `--runner split`: job-seal records the rule to prove, and job-judge proves it after a Passed verdict with Claude on
# Foundry and the real Lean. job-start and job-seal take prepared replies, the rules call among them, so the only model
# calls are those of the proofs, and their spend is the whole spend.
# Usage: proof_in_judge.sh [--cap-usd N] [--foundry-file FILE]; the cap is 1 by default and 5 at most, and the key file
# is read only by the auditor. Prints each job's open result and the measured spend of the proofs (`proofs_spend_usd`).
# It needs docker with the image python:3.12-slim, `jq` and Lean 4.36.0.
set -euo pipefail

CAP=1
FOUNDRY="$HOME/.config/blamingo/foundry.env"
while (($#)); do
  case "$1" in
    --cap-usd) CAP=$2; shift 2 ;;
    --foundry-file) FOUNDRY=$2; shift 2 ;;
    *) echo "usage: $0 [--cap-usd N] [--foundry-file FILE]" >&2; exit 2 ;;
  esac
done
if ! awk -v cap="$CAP" 'BEGIN { exit !(cap >= 0 && cap <= 5) }'; then
  echo "--cap-usd must be from 0 to 5" >&2
  exit 2
fi
FOUNDRY=$(realpath "$FOUNDRY")
IMAGE=python:3.12-slim

AUDITOR=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$(mktemp -d)"
mkdir -p base good open

cat > base/shipping.py <<'TEXT'
def currency() -> str:
    return "EUR"


def fee(total: int) -> int:
    """The shipping fee of an order of this total."""
    raise NotImplementedError("fee")
TEXT
cat > good/shipping.py <<'TEXT'
def currency() -> str:
    return "EUR"


def fee(total: int) -> int:
    """The shipping fee of an order of this total."""
    if total < 0:
        raise ValueError("negative total")
    if total >= 100:
        return 0
    return 5
TEXT
diff -u base/shipping.py good/shipping.py > good.patch || true

cat > ticket.txt <<'TEXT'
Shipping fees are not written yet.
fee(total) in shipping.py returns 5 for a total below 100.
From a total of 100, fee(total) returns 0.
A negative total is refused with ValueError.
Fees stay in euros.
TEXT

# The suite the prepared writer gives. It reaches the vault only through job-seal, encrypted.
cat > writer_suite.py <<'TEXT'
import pytest


def test_small_order():
    """A small order pays 5.

    Checks the answer on: R1
    """
    import shipping

    assert shipping.fee(30) == 5


def test_large_order():
    """A large order pays nothing.

    Checks the answer on: R2
    """
    import shipping

    assert shipping.fee(250) == 0


def test_negative_total():
    """A negative total raises ValueError.

    Checks the answer on: R3
    """
    import shipping

    with pytest.raises(ValueError):
        shipping.fee(-3)


def test_currency():
    """Fees are in euros.

    Checks the answer on: R4
    Guards existing behaviour.
    """
    import shipping

    assert shipping.currency() == "EUR"
TEXT

python=(uv run --quiet --project "$AUDITOR" python)
"${python[@]}" - <<'PYTHON'
import json
from pathlib import Path

def replies(**kinds):
    return json.dumps({kind: [json.dumps(text) for text in texts] for kind, texts in kinds.items()})

r1 = "fee(total) in shipping.py returns 5 for a total below 100."
r2 = "From a total of 100, fee(total) returns 0."
r3 = "A negative total is refused with ValueError."
r4 = "Fees stay in euros."
Path("start.replies.json").write_text(replies(
    prepare=[{"outside_documents": [], "alternatives": [], "files": ["shipping.py"]}],
    requirements=[{"requirements": [{"sentence": sentence, "kind": "Requirement"} for sentence in (r1, r2, r3, r4)]}],
    reading=[{"decisions": [{"topic": "zero total", "choice": choice}]} for choice in ("fee 5", "refused", "fee 5")],
    grouping=[{"groups": [{"positions": [{"decisions": ["d1", "d3"]}, {"decisions": ["d2"]}]}]}],
))
suite = Path("writer_suite.py").read_text()
Path("seal.replies.json").write_text(replies(
    writing=[{"files": [{"path": "tests/test_shipping.py", "source": suite}]}],
    rules=[{"rules": [{"behaviour": "R2", "function": "shipping.fee"}]}],
))
Path("settings.json").write_text(json.dumps({"made/up": {"python": "python3", "user": "0:0", "environment": {}}}))
PYTHON

eval "$("${python[@]}" -c '
import shlex
from pathlib import Path
from blamingo_auditor import certificate, sealedvault
vault_private, vault_public = sealedvault.new_keys()
signing_private, signing_public = certificate.generate_keys()
Path("vault.public.pem").write_text(vault_public)
Path("signing.public.pem").write_text(signing_public)
print(f"export VAULT_PRIVATE_KEY={shlex.quote(vault_private)} SIGNING_KEY={shlex.quote(signing_private)}")
')"

run() {
  echo "\$ blamingo-auditor $*"
  local status=0
  uv run --quiet --project "$AUDITOR" blamingo-auditor "$@" || status=$?
  echo "exit status $status"
  echo
}

run job-start --task T-1 --ticket ticket.txt --repo made/up --base-workspace base --vault vault \
  --public-key vault.public.pem --out open/start.json --cap-usd 0 --replies start.replies.json

echo '{"answered_by": "made-up-person", "answers": [{"question": "q1", "no_answer": true}]}' > answers.json
echo "\$ cat answers.json"
cat answers.json
echo

run job-seal --task T-1 --answers answers.json --base-workspace base --vault vault --public-key vault.public.pem \
  --private-key-env VAULT_PRIVATE_KEY --at 2026-12-03T10:00:00Z --out open/seal.json --cap-usd 0 \
  --replies seal.replies.json --runner split --image "$IMAGE" --settings settings.json --timeout 300

run job-judge --task T-1 --workspace good --base-workspace base --repo made/up --base made-up-base \
  --head made-up-good --change good.patch --agent made-up-agent --model made-up-model --vault vault \
  --private-key-env VAULT_PRIVATE_KEY --signing-key-env SIGNING_KEY --max-attempts 3 --at 2026-12-03T11:00:00Z \
  --out open/judge.json --runner split --image "$IMAGE" --settings settings.json --timeout 300 --max-edits 0 \
  --cap-usd "$CAP" --foundry-file "$FOUNDRY"

jq .certificate open/judge.json > good.certificate.json
run verify --certificate good.certificate.json --public-key signing.public.pem

echo "\$ the proofs of the judge"
jq -c '{proofs_state, proofs_spend_usd, proofs, certificate_proofs: .certificate.proofs}' open/judge.json
