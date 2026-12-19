#!/usr/bin/env bash
# A rule proved about one function of a tiny sample repo in a temporary folder, with the real Lean: no model call, no
# container, nothing measured. The Lean texts and the predicate below were written by hand and stand in for a model's
# replies, so nothing here says what a model can translate or prove.
# The output is the one pasted in ../README.md, section Verify. It needs `jq`, `git` and Lean 4.36.0.
set -uo pipefail

AUDITOR=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$(mktemp -d)"
mkdir -p repo sealed/auditor_tests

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

# The commits get fixed dates and a fixed author, so their ids are the same on every run.
commit() {
  GIT_AUTHOR_NAME=sample GIT_AUTHOR_EMAIL=sample@example.invalid GIT_AUTHOR_DATE="$1" \
  GIT_COMMITTER_NAME=sample GIT_COMMITTER_EMAIL=sample@example.invalid GIT_COMMITTER_DATE="$1" \
    git -C repo -c commit.gpgsign=false commit --quiet --allow-empty --message "$2"
}

git init --quiet --initial-branch main repo
commit 2026-11-21T09:00:00Z "An empty shop"
BASE=$(git -C repo rev-parse HEAD)

cat > repo/pricing.py <<'TEXT'
def shipping(total: int) -> int:
    """Shipping costs 5, and is free from a total of 100."""
    if total >= 100:
        return 0
    return 5
TEXT
git -C repo add pricing.py
commit 2026-11-21T09:30:00Z "Shipping"
HEAD=$(git -C repo rev-parse HEAD)
git -C repo diff "$BASE" "$HEAD" > change.patch

RULE="Shipping never costs more than 5."

cat > translation.lean <<'TEXT'
def shipping (total : Int) : Int := if total ≥ 100 then 0 else 5
TEXT
# Free above 100 where the code says from 100: the rule holds for it too, so only the comparison tells it apart.
cat > off_by_one.lean <<'TEXT'
def shipping (total : Int) : Int := if total > 100 then 0 else 5
TEXT
cat > statement.lean <<'TEXT'
theorem blamingo_rule (total : Int) : shipping total ≤ 5
TEXT
cat > proof.lean <<'TEXT'
by
  unfold shipping
  split <;> omega
TEXT
cat > predicate.py <<'TEXT'
def holds(arguments, answer):
    return "returned" in answer and answer["returned"] <= 5
TEXT
jq -n --rawfile translate translation.lean --rawfile state statement.lean --rawfile prove proof.lean \
  '{translate: [$translate], state: [$state], prove: [$prove]}' > replies.json
jq -n --rawfile translate off_by_one.lean --rawfile state statement.lean --rawfile prove proof.lean \
  --rawfile predicate predicate.py \
  '{translate: [$translate], state: [$state], prove: [$prove], predicate: [$predicate]}' > replies.off_by_one.json

echo "== 1. A rule is proved about a function, and the proof holds for the code as it is =="
echo
show repo/pricing.py translation.lean statement.lean proof.lean
run prove --vault vault --workspace repo --module pricing --function shipping --rule "$RULE" --replies replies.json
run proof-status --vault vault --workspace repo

echo "== 2. A translation that differs from the function at one input never reaches Proved =="
echo
show off_by_one.lean predicate.py
run prove --vault vault.off_by_one --workspace repo --module pricing --function shipping --rule "$RULE" \
  --replies replies.off_by_one.json
run proof-status --vault vault.off_by_one --workspace repo

echo "== 3. The certificate names the code and records the level the rule reached =="
echo
cat > ticket.txt <<'TEXT'
Add shipping(total) to pricing.py. Shipping costs 5, and large orders ship free.
TEXT
echo '{"large order": "a total of 100 or more"}' > answers.json
cat > sealed/auditor_tests/test_shipping.py <<'TEXT'
import pricing


def test_a_small_order_pays_for_shipping():
    """An order with a total below 100 pays 5 for shipping."""
    assert pricing.shipping(99) == 5


def test_a_large_order_ships_free():
    """An order with a total of 100 or more ships free."""
    assert pricing.shipping(100) == 0
TEXT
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
run certify --vault vault --suite "$SUITE" --workspace repo --change change.patch --agent made-up-agent \
  --model made-up-model --repo made-up/shop --base "$BASE" --head "$HEAD" --key auditor.key \
  --at 2026-11-21T10:05:00Z --out certificate.json
echo "\$ jq 'del(.signature)' certificate.json"
jq 'del(.signature)' certificate.json
echo

echo "== 4. The function changes after its proof, and the proof needs updating =="
echo
sed -i 's/total >= 100/total >= 150/' repo/pricing.py
git -C repo add pricing.py
commit 2026-11-21T11:00:00Z "Free shipping from 150"
LATER=$(git -C repo rev-parse HEAD)
git -C repo diff "$HEAD" "$LATER" > later.patch
show later.patch
run proof-status --vault vault --workspace repo
run certify --vault vault --suite "$SUITE" --workspace repo --change later.patch --agent made-up-agent \
  --model made-up-model --repo made-up/shop --base "$HEAD" --head "$LATER" --key auditor.key \
  --at 2026-11-21T11:05:00Z --out later.certificate.json
echo "\$ jq '{verdict, proofs, head_commit, workspace_sha256}' later.certificate.json"
jq '{verdict, proofs, head_commit, workspace_sha256}' later.certificate.json
