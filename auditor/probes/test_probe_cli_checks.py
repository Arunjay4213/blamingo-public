"""Probes of the checks at the seal, the deliberate edits and the strength of a proof, through the command line only,
as a service would run it: each command is a process of its own, so a traceback is seen as one.

They were written by a reviewer who did not write the code, on tiny made-up repos in temporary folders. pytest and
Lean run for real. No model is called. Nothing here is a result.
"""

import json
import os
import py_compile
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

INSTALL_LEAN = (
    "This probe needs the Lean 4 program and found none at $BLAMINGO_LEAN, as lean on the PATH, or at ~/.elan/bin/lean. "
    "Install it with: curl -sSf https://raw.githubusercontent.com/leanprover/elan/master/elan-init.sh | "
    "sh -s -- -y --default-toolchain leanprover/lean4:v4.36.0"
)
COMMAND = "import sys\nfrom blamingo_auditor.cli import main\nsys.exit(main(sys.argv[1:]))\n"

TICKET = "Add transfer(accounts, source, target, amount) to bank.py. It moves the amount from one account to another."
ANSWERS = {"same account": "do nothing"}

BEFORE = "def balance(accounts, name):\n    return accounts[name]\n"

TRANSFER = """\
def transfer(accounts, source, target, amount):
    if amount < 0:
        raise ValueError("negative")
    accounts[source] -= amount
    accounts[target] += amount
"""

FEE = """\


def fee(amount: int) -> int:
    if amount >= 500:
        return 0
    return 2
"""

SECOND_TEST = '''

def test_a_transfer_to_the_same_account_changes_nothing():
    """A transfer from an account to itself leaves its balance as it was.

    Checks the answer on: same account
    """
    accounts = {"a": 100}
    bank.transfer(accounts, "a", "a", 30)
    assert accounts == {"a": 100}
'''


def first_test(line: str) -> str:
    """A test of the ticket whose first line is `line`, which reaches the name `ledger`: neither `bank.py` before the
    change, the ticket nor an answer has it."""
    return f'''

def test_transfer_keeps_the_total():
    """A transfer leaves the sum of the two balances unchanged.

    Checks the ticket.
    """
    {line}
    accounts = {{"a": 100, "b": 20}}
    bank.transfer(accounts, "a", "b", 30)
    assert accounts["a"] + accounts["b"] == 120
'''


CLEAN_TESTS = "import bank\n" + first_test("assert bank.balance({'a': 1}, 'a') == 1") + SECOND_TEST


def lean_program() -> str:
    for candidate in (os.environ.get("BLAMINGO_LEAN"), shutil.which("lean"), str(Path.home() / ".elan/bin/lean")):
        if candidate and Path(candidate).is_file() and os.access(candidate, os.X_OK):
            return candidate
    raise AssertionError(INSTALL_LEAN)


class CommandLineChecksProbe(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.write("ticket.txt", TICKET)
        self.write("answers.json", json.dumps(ANSWERS))
        self.write("before/bank.py", BEFORE)
        self.write("change.patch", "+++ b/bank.py\n" + "".join(f"+{line}\n" for line in TRANSFER.splitlines()))
        self.vault = self.root / "vault"

    def write(self, name: str, text: str) -> Path:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def command(self, *arguments: object) -> tuple[int, dict]:
        """Run one command as its own process and return its exit status and the one JSON object it printed."""
        finished = subprocess.run(
            [sys.executable, "-c", COMMAND, *(str(argument) for argument in arguments)],
            capture_output=True, text=True, timeout=900,
        )
        self.assertNotIn("Traceback", finished.stderr, f"the command ended with a traceback:\n{finished.stderr[-3000:]}")
        self.assertEqual(finished.stdout.count("\n"), 1, f"not one line of JSON:\n{finished.stdout}\n{finished.stderr}")
        return finished.returncode, json.loads(finished.stdout)

    def seal(self, tests: str, *extra: object) -> tuple[int, dict]:
        return self.command(
            "seal", "--vault", self.vault, "--ticket-id", "T-1", "--ticket", self.root / "ticket.txt",
            "--answers", self.root / "answers.json", "--answered-by", "made-up-person", "--tests", self.root / tests,
            "--at", "2026-11-22T10:00:00Z", *extra,
        )

    def keys(self) -> None:
        finished = subprocess.run(
            [sys.executable, "-c", (
                "import sys\nfrom pathlib import Path\nfrom blamingo_auditor import certificate\n"
                "private, public = certificate.generate_keys()\n"
                "Path(sys.argv[1]).write_text(private)\nPath(sys.argv[2]).write_text(public)\n"
            ), str(self.root / "auditor.key"), str(self.root / "auditor.pub")],
            capture_output=True, text=True,
        )
        self.assertEqual(finished.returncode, 0, finished.stderr)

    def certify(self, suite: str, workspace: str, out: str, *extra: object) -> tuple[int, dict]:
        return self.command(
            "certify", "--vault", self.vault, "--suite", suite, "--workspace", self.root / workspace,
            "--change", self.root / "change.patch", "--agent", "made-up-agent", "--model", "made-up-model",
            "--repo", "made-up/bank", "--base", "made-up-base", "--head", "made-up-head",
            "--key", self.root / "auditor.key", "--at", "2026-11-22T10:05:00Z", "--out", self.root / out, *extra,
        )

    def verify(self, name: str) -> tuple[int, dict]:
        return self.command("verify", "--certificate", self.root / name, "--public-key", self.root / "auditor.pub")

    def assert_nothing_sealed(self) -> None:
        self.assertFalse((self.vault / "log.jsonl").exists(), "the suite was written to the vault")

    def test_seal_with_fewer_than_two_runs_is_not_sealed_and_writes_nothing(self):
        self.write("tests/auditor_tests/test_transfer.py", CLEAN_TESTS)
        for runs in (0, 1, -3):
            with self.subTest(runs=runs):
                status, printed = self.seal("tests", "--base-workspace", self.root / "before", "--runs", runs)
                self.assertEqual((status, printed["state"]), (1, "SuiteNotChecked"), printed)
                self.assertEqual(printed["checks"]["steady"]["state"], "CouldNotBeChecked")
                self.assert_nothing_sealed()

    def test_seal_follows_a_module_of_the_repo_that_a_helper_of_the_suite_binds_to_a_name(self):
        # A helper of the suite binds `b` to the module `bank` with a plain import, and the test reads `b.ledger`.
        self.write("tests/auditor_tests/helper.py", "import bank as b\n")
        self.write(
            "tests/auditor_tests/test_transfer.py",
            "import bank\nfrom auditor_tests.helper import b\n" + first_test("assert b.ledger() == []") + SECOND_TEST,
        )
        status, printed = self.seal("tests", "--base-workspace", self.root / "before", "--runs", 2)
        self.assertEqual((status, printed["checks"]["names"]["state"]), (1, "Faults"), printed)
        self.assertNotEqual(printed["state"], "Sealed")
        self.assert_nothing_sealed()

    def test_seal_does_not_let_a_name_of_the_repo_through_a_resolver_of_dotted_names(self):
        for module, line in (
            ("pkgutil", 'assert pkgutil.resolve_name("bank:ledger")() == []'),
            ("pydoc", 'assert pydoc.locate("bank.ledger")() == []'),
        ):
            with self.subTest(resolver=module):
                tests = f"tests-{module}"
                self.write(f"{tests}/auditor_tests/test_transfer.py", f"import {module}\n\nimport bank\n" + first_test(line) + SECOND_TEST)
                status, printed = self.seal(tests, "--base-workspace", self.root / "before", "--runs", 2)
                self.assertEqual((status, printed["checks"]["names"]["state"]), (1, "Faults"), printed)
                self.assertNotEqual(printed["state"], "Sealed")
                self.assert_nothing_sealed()

    def test_seal_with_the_local_runner_on_a_base_workspace_it_cannot_copy_prints_a_named_state(self):
        self.write("tests/auditor_tests/test_transfer.py", CLEAN_TESTS)
        unreadable = self.write("before/settings.py", "LIMIT = 1\n")
        unreadable.chmod(0)
        self.addCleanup(unreadable.chmod, 0o644)
        self.assertFalse(os.access(unreadable, os.R_OK), "this probe needs a file its user cannot read")
        status, printed = self.seal(
            "tests", "--base-workspace", self.root / "before", "--runs", 2, "--runner", "local"
        )
        self.assertEqual((status, printed["state"]), (1, "SuiteNotChecked"), printed)
        self.assert_nothing_sealed()

    def test_certify_names_the_code_of_a_change_that_lives_in_a_compiled_file(self):
        # The change's code, with a branch no sealed test takes, is in impl.pyc; bank.py only imports it. The same code
        # in impl.py gives an Unnoticed edit, so the certificate must say something about the compiled file.
        self.keys()
        self.write("tests/auditor_tests/test_transfer.py", CLEAN_TESTS)
        status, sealed = self.seal("tests")
        self.assertEqual((status, sealed["state"]), (0, "Sealed"), sealed)
        self.write("changed/bank.py", BEFORE + "from impl import transfer\n")
        source = self.write("source/impl.py", TRANSFER)
        py_compile.compile(str(source), cfile=str(self.root / "changed" / "impl.pyc"), doraise=True)

        status, issued = self.certify(
            sealed["suite_sha256"], "changed", "certificate.json", "--base-workspace", self.root / "before"
        )
        # Changed by decision 215 (#476): a compiled Python file is never run, so a change whose code exists only in
        # impl.pyc fails to import and is not Passed. It accepted the change with a note before.
        self.assertEqual((status, issued["state"], issued["verdict"]), (0, "Issued", "CouldNotRun"), issued)
        self.assertEqual(issued["edits"]["state"], "NotRunVerdictNotPassed")
        written = json.loads((self.root / "certificate.json").read_text())
        self.assertNotEqual(written["verdict"], "Passed", "a Passed certificate exists for code no one can read")

    def test_verify_of_a_file_nested_too_deep_to_read_is_invalid(self):
        self.keys()
        self.write("deep.json", "[" * 100_000 + "]" * 100_000)
        status, checked = self.verify("deep.json")
        self.assertEqual((status, checked), (1, {"state": "Invalid"}))

    def test_a_proof_record_whose_strength_or_level_is_changed_after_signing_no_longer_verifies(self):
        lean = lean_program()
        self.keys()
        self.write("changed/bank.py", BEFORE + FEE)
        self.write("tests/auditor_tests/test_transfer.py", CLEAN_TESTS)
        translation = "def fee (amount : Int) : Int := if amount ≥ 500 then 0 else 2\n"
        predicate = "def holds(arguments, answer):\n    return 'returned' in answer and answer['returned'] <= 2\n"
        self.write("replies.json", json.dumps({
            "translate": [translation],
            "state": ["theorem blamingo_rule (amount : Int) : fee amount = fee amount\n"],
            "prove": ["rfl\n"],
            "predicate": [predicate],
        }))
        status, stored = self.command(
            "prove", "--vault", self.vault, "--workspace", self.root / "changed", "--module", "bank", "--function",
            "fee", "--rule", "The fee is never more than 2.", "--replies", self.root / "replies.json", "--lean", lean,
        )
        self.assertEqual((status, stored["state"], stored["strength"]["state"]), (0, "Stored", "SaysNothing"), stored)
        self.assertNotEqual(stored["level"], "Proved")
        status, sealed = self.seal("tests")
        self.assertEqual((status, sealed["state"]), (0, "Sealed"), sealed)

        status, issued = self.certify(sealed["suite_sha256"], "changed", "certificate.json", "--lean-bin", lean)
        self.assertEqual((status, issued["state"]), (0, "Issued"), issued)
        [proof] = issued["proofs"]
        self.assertEqual((proof["level"], proof["strength"]), (stored["level"], stored["strength"]))
        written = json.loads((self.root / "certificate.json").read_text(encoding="utf-8"))

        def changed(edit) -> dict:
            copy = json.loads(json.dumps(written))
            edit(copy["proofs"][0])
            return copy

        for name, edited in (
            ("proved.json", changed(lambda record: record.update(level="Proved"))),
            ("refused.json", changed(lambda record: record["strength"].update(state="SaysSomething", refused=1))),
            ("counted.json", changed(lambda record: record["strength"].update(counted=3))),
            ("old.json", changed(lambda record: record.pop("strength"))),
        ):
            with self.subTest(edited=name):
                self.write(name, json.dumps(edited))
                status, checked = self.verify(name)
                self.assertEqual((status, checked["state"]), (1, "Invalid"))


if __name__ == "__main__":
    unittest.main()
