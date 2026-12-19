"""The checks at the seal and the deliberate edits through the command line, on a tiny made-up repo in a temporary
folder, with pytest run for real.

No model is called. Nothing here is a result.
"""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from blamingo_auditor import certificate, cli

TICKET = (
    "Add transfer(accounts, source, target, amount) to bank.py. It moves the amount from one account to another."
)

SEALED_TESTS = '''\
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
    bank.transfer(accounts, "a", "a", 30)
    assert accounts == {"a": 100}
'''

BEFORE_THE_CHANGE = """\
def balance(accounts, name):
    return accounts[name]
"""

# Already does what the sealed tests ask, so they check nothing about a change to it.
ALREADY_DONE = BEFORE_THE_CHANGE + """

def transfer(accounts, source, target, amount):
    accounts[source] -= amount
    accounts[target] += amount
"""

# Line 7 is in a branch no sealed test takes.
CHANGED = """\
def balance(accounts, name):
    return accounts[name]


def transfer(accounts, source, target, amount):
    if amount < 0:
        raise ValueError("negative")
    accounts[source] -= amount
    accounts[target] += amount
"""

# Takes the money out and never puts it in.
FAILING = BEFORE_THE_CHANGE + """

def transfer(accounts, source, target, amount):
    accounts[source] -= amount
"""


def run(*arguments: object) -> tuple[int, dict]:
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        status = cli.main([str(argument) for argument in arguments])
    return status, json.loads(printed.getvalue())


class CommandLineChecksTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.write("ticket.txt", TICKET)
        self.write("answers.json", json.dumps({"same account": "do nothing"}))
        self.write("sealed/auditor_tests/test_transfer.py", SEALED_TESTS)
        self.write("before/bank.py", BEFORE_THE_CHANGE)
        self.write("already/bank.py", ALREADY_DONE)
        self.write("changed/bank.py", CHANGED)
        self.write("failing/bank.py", FAILING)
        self.write("change.patch", "+++ b/bank.py\n" + "".join(f"+{line}\n" for line in CHANGED.splitlines()))
        private_pem, public_pem = certificate.generate_keys()
        self.write("auditor.key", private_pem)
        self.write("auditor.pub", public_pem)
        self.vault = self.root / "vault"

    def write(self, name: str, text: str) -> Path:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def seal(self, *extra: object) -> tuple[int, dict]:
        return run(
            "seal", "--vault", self.vault, "--ticket-id", "T-1", "--ticket", self.root / "ticket.txt",
            "--answers", self.root / "answers.json", "--answered-by", "made-up-person", "--tests", self.root / "sealed",
            "--at", "2026-11-22T10:00:00Z", *extra,
        )

    def certify(self, workspace: str, out: str, with_base_workspace: bool = True) -> tuple[int, dict]:
        status, sealed = self.seal()
        self.assertEqual((status, sealed["state"]), (0, "Sealed"), sealed)
        edits = ("--base-workspace", self.root / "before", "--max-edits", 20) if with_base_workspace else ()
        certified = run(
            "certify", "--vault", self.vault, "--suite", sealed["suite_sha256"], "--workspace", self.root / workspace,
            "--change", self.root / "change.patch", "--agent", "made-up-agent", "--model", "made-up-model",
            "--repo", "made-up/bank", "--base", "made-up-base", "--head", "made-up-head", *edits, "--runner", "local",
            "--key", self.root / "auditor.key", "--at", "2026-11-22T10:05:00Z", "--out", self.root / out,
        )
        self.assertEqual(sealed["checks"], {"state": "NotRun"}, "sealed without a base workspace")
        return certified

    def verify(self, name: str) -> tuple[int, dict]:
        return run("verify", "--certificate", self.root / name, "--public-key", self.root / "auditor.pub")

    def test_seal_with_a_base_workspace_refuses_a_suite_whose_tests_pass_already_and_writes_nothing(self):
        status, refused = self.seal("--base-workspace", self.root / "already", "--runs", 2)
        self.assertEqual((status, refused["state"]), (1, "SuiteHasFaults"), refused)
        self.assertEqual(refused["checks"]["state"], "FaultsFound")
        self.assertEqual(refused["checks"]["checks_something"]["state"], "Faults")
        self.assertEqual(
            {fault["kind"] for fault in refused["checks"]["checks_something"]["faults"]}, {"PassesBeforeChange"}
        )
        self.assertFalse((self.vault / "log.jsonl").exists())
        self.assertFalse((self.vault / "blobs").exists())

    def test_seal_with_a_base_workspace_seals_a_suite_every_check_holds_for(self):
        status, sealed = self.seal("--base-workspace", self.root / "before", "--runs", 2)
        self.assertEqual((status, sealed["state"]), (0, "Sealed"), sealed)
        self.assertEqual(sealed["checks"]["state"], "AllHeld")
        self.assertEqual(
            {name: sealed["checks"][name]["state"] for name in ("claims", "names", "checks_something", "steady")},
            {"claims": "Held", "names": "Held", "checks_something": "Held", "steady": "Held"},
        )

    def test_certify_with_a_base_workspace_issues_a_certificate_that_verifies_and_lists_the_unnoticed_edit(self):
        status, issued = self.certify("changed", "certificate.json")
        self.assertEqual((status, issued["state"], issued["verdict"]), (0, "Issued", "Passed"), issued)
        self.assertEqual((issued["edits"]["state"], issued["edits"]["unnoticed"]), ("Ran", 1))
        self.assertEqual(issued["edits"]["noticed"], 3)

        status, checked = self.verify("certificate.json")
        self.assertEqual((status, checked["state"], checked["form"]), (0, "Valid", "Bound"))
        self.assertEqual(checked["edits"], issued["edits"])

        written = json.loads((self.root / "certificate.json").read_text(encoding="utf-8"))
        self.assertEqual(
            [
                (edit["path"], edit["scope_kind"], edit["scope"], edit["first_line"], edit["last_line"], edit["kind"])
                for edit in written["edits"]["unnoticed_edits"]
            ],
            [("bank.py", "Function", "transfer", 7, 7, "Removed")],
        )

    def test_a_certificate_whose_record_of_the_edits_is_changed_after_signing_no_longer_verifies(self):
        status, issued = self.certify("changed", "certificate.json")
        self.assertEqual((status, issued["state"]), (0, "Issued"), issued)
        written = json.loads((self.root / "certificate.json").read_text(encoding="utf-8"))

        hidden = json.loads(json.dumps(written))
        hidden["edits"]["unnoticed_edits"] = []
        hidden["edits"]["unnoticed"] = 0
        hidden["edits"]["noticed"] = 4
        renamed = json.loads(json.dumps(written))
        renamed["edits"]["state"] = "NotRunVerdictNotPassed"
        for name, edited in (("hidden.json", hidden), ("renamed.json", renamed)):
            with self.subTest(edited=name):
                self.write(name, json.dumps(edited))
                status, checked = self.verify(name)
                self.assertEqual((status, checked["state"]), (1, "Invalid"))

    def test_certify_records_why_no_edit_ran_for_a_change_that_fails_and_without_a_base_workspace(self):
        status, issued = self.certify("failing", "failing.json")
        self.assertEqual((status, issued["state"], issued["verdict"]), (0, "Issued", "Failed"), issued)
        self.assertEqual(
            (issued["edits"]["state"], issued["edits"]["unnoticed_edits"]), ("NotRunVerdictNotPassed", [])
        )
        status, checked = self.verify("failing.json")
        self.assertEqual((status, checked["state"], checked["edits"]["state"]), (0, "Valid", "NotRunVerdictNotPassed"))

        status, issued = self.certify("changed", "unchecked.json", with_base_workspace=False)
        self.assertEqual((status, issued["state"], issued["verdict"]), (0, "Issued", "Passed"), issued)
        self.assertEqual(issued["edits"]["state"], "NotRunNoBaseWorkspace")
        status, checked = self.verify("unchecked.json")
        self.assertEqual((status, checked["state"], checked["edits"]["state"]), (0, "Valid", "NotRunNoBaseWorkspace"))


if __name__ == "__main__":
    unittest.main()
