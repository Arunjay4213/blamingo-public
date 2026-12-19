#!/usr/bin/env bash
# The three jobs of a CI run of the vault repo, by hand, on a tiny made-up repo in a temporary folder: prepared replies
# in place of the model, `--runner local`, no container, nothing measured. The commit names are made up.
# The vault's private key and the signing key live only in environment variables; no file here holds them.
# Everything under open/ is what a coding agent would read. It needs `jq`.
set -uo pipefail

AUDITOR=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$(mktemp -d)"
mkdir -p base good bad open

printf 'def balance():\n    return 0\n' > base/bank.py
cat > good/bank.py <<'TEXT'
def balance():
    return 0


def transfer(amount):
    if amount < 0:
        raise ValueError("negative amount")
    return amount
TEXT
# Moves any amount, a negative one too.
cat > bad/bank.py <<'TEXT'
def balance():
    return 0


def transfer(amount):
    return amount
TEXT
diff -u base/bank.py good/bank.py > good.patch
diff -u base/bank.py bad/bank.py > bad.patch

cat > ticket.txt <<'TEXT'
Transfers are missing.
Add transfer(amount) to bank.py, which returns the amount moved.
A negative amount is refused with ValueError.
The message could be e.g. 'negative amount'.
The balance stays as it is.
TEXT

# The suite the prepared writer gives. It reaches the vault only through job-seal, encrypted.
cat > writer_suite.py <<'TEXT'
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
    Guards existing behaviour.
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

python=(uv run --quiet --project "$AUDITOR" python)
"${python[@]}" - <<'PYTHON'
import json
from pathlib import Path

def replies(**kinds):
    return json.dumps({kind: [json.dumps(text) for text in texts] for kind, texts in kinds.items()})

r1 = "Add transfer(amount) to bank.py, which returns the amount moved."
r2 = "A negative amount is refused with ValueError."
example = "The message could be e.g. 'negative amount'."
r3 = "The balance stays as it is."
Path("start.replies.json").write_text(replies(
    prepare=[{"outside_documents": [], "alternatives": [], "files": ["bank.py"]}],
    requirements=[{"requirements": [
        {"sentence": r1, "kind": "Requirement"}, {"sentence": r2, "kind": "Requirement"},
        {"sentence": example, "kind": "Example"}, {"sentence": r3, "kind": "Requirement"},
    ]}],
    reading=[{"decisions": [{"topic": "zero amount", "choice": choice}]} for choice in ("allowed", "refused", "allowed")],
    grouping=[{"groups": [{"positions": [{"decisions": ["d1", "d3"]}, {"decisions": ["d2"]}]}]}],
))
suite = Path("writer_suite.py").read_text()
Path("seal.replies.json").write_text(replies(writing=[{"files": [{"path": "tests/test_bank.py", "source": suite}]}]))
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

auditor() {
  uv run --quiet --project "$AUDITOR" blamingo-auditor "$@"
}

run() {
  echo "\$ blamingo-auditor $*"
  auditor "$@"
  echo "exit status $?"
  echo
}

run job-start --task T-7 --ticket ticket.txt --repo made/up --base-workspace base --vault vault \
  --public-key vault.public.pem --out open/start.json --cap-usd 0 --replies start.replies.json

# The person's answers: the example's form may be any that says the same, and the zero amount is left open.
echo '{"answered_by": "made-up-person", "answers": [{"question": "q1", "choice": "q1c2"}, {"question": "q2", "no_answer": true}]}' \
  > answers.json
echo "\$ cat answers.json"
cat answers.json
echo

run job-seal --task T-7 --answers answers.json --base-workspace base --vault vault --public-key vault.public.pem \
  --private-key-env VAULT_PRIVATE_KEY --at 2026-11-24T10:00:00Z --out open/seal.json --cap-usd 0 \
  --replies seal.replies.json --runner local --timeout 120

for change in bad good; do
  run job-judge --task T-7 --workspace "$change" --base-workspace base --repo made/up --base made-up-base \
    --head "made-up-$change" --change "$change.patch" --agent made-up-agent --model made-up-model --vault vault \
    --private-key-env VAULT_PRIVATE_KEY --signing-key-env SIGNING_KEY --max-attempts 3 --at 2026-11-24T11:00:00Z \
    --out "open/judge-$change.json" --runner local --timeout 120
done

jq .certificate open/judge-good.json > good.certificate.json
run verify --certificate good.certificate.json --public-key signing.public.pem

echo "\$ search the vault folder and the open results for the tests, the canary and the ticket"
"${python[@]}" - <<'PYTHON'
import ast
import json
import os
from pathlib import Path
from blamingo_auditor import sealedvault

suite_sha256 = json.loads(Path("open/seal.json").read_text())["suite_sha256"]
sealed = sealedvault.open(Path("vault"), suite_sha256, os.environ["VAULT_PRIVATE_KEY"])
source = sealed.files["tests/test_bank.py"]
in_docstrings = set()
for node in ast.walk(ast.parse(source)):
    if isinstance(node, ast.Module | ast.FunctionDef | ast.ClassDef) and ast.get_docstring(node) is not None:
        in_docstrings.update(range(node.body[0].lineno, node.body[0].end_lineno + 1))
every_test_line = [line.strip() for line in source.splitlines() if len(line.strip()) >= 8]
code_lines = [line.strip() for number, line in enumerate(source.splitlines(), 1)
              if number not in in_docstrings and len(line.strip()) >= 8]
names = [node.name for node in ast.walk(ast.parse(source)) if isinstance(node, ast.FunctionDef)]
ticket_lines = Path("ticket.txt").read_text().splitlines()

def found(folder, texts):
    files = sorted(path for path in Path(folder).rglob("*") if path.is_file())
    hits = [(path, text) for path in files for text in texts if text.encode() in path.read_bytes()]
    return files, hits

files, hits = found("vault", [*every_test_line, sealed.canary, *ticket_lines])
print(f"vault folder: {len(files)} files ({', '.join(str(path) for path in files)}), searched for "
      f"{len(every_test_line)} lines of the tests, the canary and {len(ticket_lines)} lines of the ticket: "
      f"{len(hits)} found")
files, hits = found("open", [*code_lines, *names, sealed.canary])
print(f"open results: {len(files)} files, searched for {len(code_lines)} lines of the tests outside their docstrings, "
      f"{len(names)} test names and the canary: {len(hits)} found")
for path, text in hits:
    print(f"  {path} holds {text!r}")
PYTHON
