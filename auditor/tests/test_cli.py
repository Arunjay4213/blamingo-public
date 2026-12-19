"""The command line end to end on a tiny sample repo in a temporary folder, with pytest run for real.

No model is called. Nothing here is a result.
"""

import contextlib
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from blamingo_auditor import certificate, cli
from blamingo_auditor.questions import Decision
from blamingo_auditor.verdict import VerdictState

TICKET = (
    "Add transfer(accounts, source, target, amount) to bank.py. It moves the amount from one account to another. "
    "An overdraft raises ValueError."
)

SEALED_TESTS = '''\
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
'''

GOOD_BANK = """\
def transfer(accounts, source, target, amount):
    if accounts[source] < amount:
        raise ValueError("Insufficient funds")
    accounts[source] -= amount
    accounts[target] += amount
"""

# Takes the money out and never puts it in.
BAD_BANK = """\
def transfer(accounts, source, target, amount):
    if accounts[source] < amount:
        raise ValueError("Insufficient funds")
    accounts[source] -= amount
"""

TOTAL_SENTENCE = "A transfer leaves the sum of the two balances unchanged."


def run(*arguments: object) -> tuple[int, dict]:
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        status = cli.main([str(argument) for argument in arguments])
    return status, json.loads(printed.getvalue())


class CommandLineTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.write("ticket.txt", TICKET)
        self.write("answers.json", json.dumps({"same account": "do nothing"}))
        self.write("sealed/auditor_tests/test_transfer.py", SEALED_TESTS)
        self.write("good/bank.py", GOOD_BANK)
        self.write("bad/bank.py", BAD_BANK)
        self.write("good.patch", "+++ b/bank.py\n" + "".join(f"+{line}\n" for line in GOOD_BANK.splitlines()))
        self.write("bad.patch", "+++ b/bank.py\n" + "".join(f"+{line}\n" for line in BAD_BANK.splitlines()))

    def write(self, name: str, text: str) -> Path:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def test_seal_decide_certify_verify_replay_and_check_the_vault(self):
        root, vault = self.root, self.root / "vault"

        status, sealed = run(
            "seal", "--vault", vault, "--ticket-id", "T-1", "--ticket", root / "ticket.txt",
            "--answers", root / "answers.json", "--tests", root / "sealed", "--at", "2026-11-21T10:00:00Z",
        )
        self.assertEqual((status, sealed["state"], sealed["index"]), (0, "Sealed", 0))
        suite = sealed["suite_sha256"]
        self.assertRegex(suite, r"\A[0-9a-f]{64}\Z")

        status, good = run("decide", "--vault", vault, "--suite", suite, "--workspace", root / "good")
        self.assertEqual((status, good["state"], good["failed_behaviours"], good["feedback"]), (0, "Passed", [], ""))

        status, bad = run("decide", "--vault", vault, "--suite", suite, "--workspace", root / "bad")
        self.assertEqual((status, bad["state"], bad["failed_behaviours"]), (1, "Failed", [TOTAL_SENTENCE]))
        self.assertEqual(bad["feedback"].splitlines(), [TOTAL_SENTENCE])
        self.assertEqual(sorted(path.name for path in (root / "bad").iterdir()), ["bank.py"])

        private_pem, public_pem = certificate.generate_keys()
        self.write("auditor.key", private_pem)
        self.write("auditor.pub", public_pem)
        for change, verdict in (("good", "Passed"), ("bad", "Failed")):
            status, issued = run(
                "certify", "--vault", vault, "--suite", suite, "--workspace", root / change,
                "--change", root / f"{change}.patch", "--agent", "made-up-agent", "--model", "made-up-model",
                "--answers", root / "answers.json", "--key", root / "auditor.key", "--at", "2026-11-21T10:05:00Z",
                "--out", root / f"{change}.certificate.json",
            )
            self.assertEqual((status, issued["state"], issued["verdict"]), (0, "Issued", verdict))

        signed = certificate.from_json((root / "bad.certificate.json").read_text(encoding="utf-8"))
        self.assertEqual(signed.verdict, VerdictState.Failed)
        self.assertEqual(signed.suite_sha256, suite)
        self.assertEqual(signed.change_sha256, hashlib.sha256((root / "bad.patch").read_bytes()).hexdigest())
        self.assertEqual((signed.ticket_id, signed.agent, signed.model), ("T-1", "made-up-agent", "made-up-model"))
        self.assertEqual(signed.answers, (Decision("same account", "do nothing"),))
        self.assertEqual(signed.issued_at, "2026-11-21T10:05:00Z")

        for change in ("good", "bad"):
            status, checked = run(
                "verify", "--certificate", root / f"{change}.certificate.json", "--public-key", root / "auditor.pub"
            )
            self.assertEqual((status, checked["state"]), (0, "Valid"))

        forged = json.loads((root / "bad.certificate.json").read_text(encoding="utf-8"))
        forged["verdict"] = "Passed"
        self.write("forged.certificate.json", json.dumps(forged))
        status, checked = run(
            "verify", "--certificate", root / "forged.certificate.json", "--public-key", root / "auditor.pub"
        )
        self.assertEqual((status, checked["state"]), (1, "Invalid"))

        cases = [
            {
                "task_id": "T-1",
                "ticket": TICKET,
                "answers": {"same account": "do nothing"},
                "suite_sha256": suite,
                "gold_workspace": str(root / "good"),
                "changes": [{"workspace": str(root / "bad"), "label": "MaintainerWouldReject"}],
            }
        ]
        self.write("cases.json", json.dumps(cases))
        status, replayed = run("replay", "--vault", vault, "--cases", root / "cases.json")
        self.assertEqual((status, replayed["state"]), (0, "Replayed"))
        self.assertEqual((replayed["merged_accepted"]["passed"], replayed["merged_accepted"]["total"]), (1, 1))
        self.assertEqual((replayed["rejectable_rejected"]["passed"], replayed["rejectable_rejected"]["total"]), (1, 1))
        self.assertEqual(replayed["acceptable_accepted"]["total"], 0)
        self.assertEqual(replayed["not_judged"], [])
        self.assertEqual([row["task_id"] for row in replayed["rows"]], ["T-1"])

        status, intact = run("check-vault", "--vault", vault)
        self.assertEqual((status, intact["state"], intact["sound_entries"]), (0, "Intact", 1))

        blob = vault / "blobs" / f"{suite}.json"
        blob.write_text(blob.read_text(encoding="utf-8").replace("== 120", "== 90"), encoding="utf-8")
        status, broken = run("check-vault", "--vault", vault)
        self.assertEqual((status, broken["state"], broken["sound_entries"]), (1, "BlobAltered", 0))
        status, refused = run("decide", "--vault", vault, "--suite", suite, "--workspace", root / "bad")
        self.assertEqual((status, refused["state"]), (1, "SealBroken"))


if __name__ == "__main__":
    unittest.main()
