"""The three jobs through the command line, as a CI job of the vault repo would run them, on a tiny made-up repo in a
temporary folder with prepared replies in place of the model and `--runner local`. Nothing here is a result.

Everything a job prints, writes to its `--out` file or writes to standard error is open: a coding agent reads it.
"""

import ast
import base64
import binascii
import contextlib
import io
import json
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from blamingo_auditor import certificate, cli, sealedvault
from blamingo_auditor.questions import ANY_FORM_THAT_SAYS_THE_SAME, ONLY_AN_EXAMPLE, Decision
from blamingo_auditor.vault import Specification, tree_sha256

BASE = "def balance():\n    return 0\n"
GOOD = (
    "def balance():\n    return 0\n\n\n"
    "def transfer(amount):\n    if amount < 0:\n        raise ValueError(\"negative amount\")\n    return amount\n"
)
# Moves any amount, a negative one too.
BAD = "def balance():\n    return 0\n\n\ndef transfer(amount):\n    return amount\n"
TICKET = (
    "Transfers are missing.\nAdd transfer(amount) to bank.py, which returns the amount moved.\n"
    "A negative amount is refused with ValueError.\nThe message could be e.g. 'negative amount'.\n"
    "The balance stays as it is."
)
R1 = "Add transfer(amount) to bank.py, which returns the amount moved."
R2 = "A negative amount is refused with ValueError."
EXAMPLE = "The message could be e.g. 'negative amount'."
R3 = "The balance stays as it is."
START_REPLIES = {
    "prepare": [{"outside_documents": [], "alternatives": [], "files": ["bank.py"]}],
    "requirements": [{"requirements": [
        {"sentence": R1, "kind": "Requirement"},
        {"sentence": R2, "kind": "Requirement"},
        {"sentence": EXAMPLE, "kind": "Example"},
        {"sentence": R3, "kind": "Requirement"},
    ]}],
    "reading": [
        {"decisions": [{"topic": "zero amount", "choice": "allowed"}]},
        {"decisions": [{"topic": "zero amount", "choice": "refused"}]},
        {"decisions": [{"topic": "zero amount", "choice": "allowed"}]},
    ],
    "grouping": [{"groups": [{"positions": [{"decisions": ["d1", "d3"]}, {"decisions": ["d2"]}]}]}],
}
NEGATIVE_SENTENCE = "A negative amount raises ValueError."


def a_test(name: str, sentence: str, check: str, body: str, guard: bool = False) -> str:
    marked = "\n    Guards existing behaviour." if guard else ""
    return f'\n\ndef {name}():\n    """{sentence}\n\n    {check}{marked}\n    """\n    import bank\n\n{body}\n'


SUITE = (
    "import pytest\n"
    + a_test("test_returns_amount", "A transfer returns the amount moved.", "Checks the answer on: R1",
             "    assert bank.transfer(5) == 5")
    + a_test("test_negative", NEGATIVE_SENTENCE, "Checks the answer on: R2",
             "    with pytest.raises(ValueError):\n        bank.transfer(-1)")
    + a_test("test_balance", "The balance is unchanged.", "Checks the answer on: R3", "    assert bank.balance() == 0",
             guard=True)
    + a_test("test_message_free", "A negative amount gives some message.", "Checks the answer on: Q1",
             "    with pytest.raises(ValueError) as e:\n        bank.transfer(-1)\n    assert str(e.value)")
)
# Every test passes on the code before the change, so the checks at the seal refuse it each time.
PASSES_ALREADY = (
    a_test("test_balance_first", "The balance is zero at first.", "Checks the answer on: R1", "    assert bank.balance() == 0")
    + a_test("test_balance_second", "The balance is zero again.", "Checks the answer on: R2", "    assert bank.balance() == 0")
    + a_test("test_balance_kept", "The balance is kept.", "Checks the answer on: R3", "    assert bank.balance() == 0",
             guard=True)
)
VAULT_KEY = "BLAMINGO_TEST_VAULT_KEY"
SIGNING_KEY = "BLAMINGO_TEST_SIGNING_KEY"
WRONG_KEY = "BLAMINGO_TEST_WRONG_KEY"
BASE64_RUN = re.compile(rb"[A-Za-z0-9+/=_-]{16,}")


def listed(source: str) -> str:
    return json.dumps({"files": [{"path": "tests/test_bank.py", "source": source}]})


def replies(**kinds: list) -> str:
    return json.dumps({kind: [text if isinstance(text, str) else json.dumps(text) for text in texts]
                       for kind, texts in kinds.items()})


def strings_of(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [text for key, item in value.items() for text in (key, *strings_of(item))]
    if isinstance(value, list):
        return [text for item in value for text in strings_of(item)]
    return []


def code_lines(source: str) -> list[str]:
    """The lines of a test file outside its docstrings, stripped, of at least 8 characters."""
    in_docstrings = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Module | ast.FunctionDef | ast.ClassDef) and ast.get_docstring(node) is not None:
            in_docstrings.update(range(node.body[0].lineno, node.body[0].end_lineno + 1))
    return [line.strip() for number, line in enumerate(source.splitlines(), start=1)
            if number not in in_docstrings and len(line.strip()) >= 8]


def decoded_runs(content: bytes) -> list[bytes]:
    """Every run of base64 in the content, read back, so a plain text written in base64 is found as well."""
    decoded = []
    for run in BASE64_RUN.findall(content):
        try:
            decoded.append(base64.b64decode(run, altchars=b"-_" if b"-" in run or b"_" in run else None))
        except binascii.Error:
            continue
    return decoded


def function_names(source: str) -> list[str]:
    return [node.name for node in ast.walk(ast.parse(source)) if isinstance(node, ast.FunctionDef)]


class JobsTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.vault = self.root / "vault"
        self.write("base/bank.py", BASE)
        self.write("good/bank.py", GOOD)
        self.write("bad/bank.py", BAD)
        self.write("good.patch", "+++ b/bank.py\n" + "".join(f"+{line}\n" for line in GOOD.splitlines()))
        self.write("bad.patch", "+++ b/bank.py\n" + "".join(f"+{line}\n" for line in BAD.splitlines()))
        self.write("ticket.txt", TICKET)
        self.write("start.replies.json", replies(**START_REPLIES))
        self.write("seal.replies.json", replies(writing=[listed(SUITE)]))
        self.write("refused.replies.json", replies(writing=[listed(PASSES_ALREADY)] * 2))
        self.private, public = sealedvault.new_keys()
        self.wrong_private, _ = sealedvault.new_keys()
        self.signing, signing_public = certificate.generate_keys()
        self.write("vault.public.pem", public)
        self.write("signing.public.pem", signing_public)
        environment = mock.patch.dict(os.environ, {VAULT_KEY: self.private, SIGNING_KEY: self.signing,
                                                   WRONG_KEY: self.wrong_private})
        environment.start()
        self.addCleanup(environment.stop)
        self.open_texts: list[str] = []
        self.runs = 0

    def write(self, relative: str, text: str) -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        self.__dict__.setdefault("inputs", {})[path] = path.read_bytes()
        return path

    def job(self, name: str, *arguments: object) -> tuple[int, dict]:
        """Run one job, keep all it made open, and give its exit status and what it printed."""
        self.runs += 1
        out = self.root / "open" / f"{self.runs}-{name}.json"
        printed, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(errors):
            status = cli.main([name, *(str(argument) for argument in arguments), "--out", str(out)])
        self.open_texts += [printed.getvalue(), errors.getvalue()]
        result = json.loads(printed.getvalue())
        self.open_texts += strings_of(result)
        self.assertTrue(out.is_file(), f"{name} wrote no result file")
        written = out.read_text()
        self.open_texts += [written, *strings_of(json.loads(written))]
        self.assertEqual(json.loads(written), result)
        return status, result

    def start(self, task: str) -> tuple[int, dict]:
        return self.job(
            "job-start", "--task", task, "--ticket", self.root / "ticket.txt", "--repo", "made/up",
            "--base-workspace", self.root / "base", "--vault", self.vault, "--public-key", self.root / "vault.public.pem",
            "--cap-usd", 0, "--replies", self.root / "start.replies.json",
        )

    def seal(self, task: str, answers: list, replies_file: str = "seal.replies.json",
             key: str = VAULT_KEY) -> tuple[int, dict]:
        answers_file = self.write(f"{task}.answers.json", json.dumps({"answered_by": "made-up-person", "answers": answers}))
        return self.job(
            "job-seal", "--task", task, "--answers", answers_file, "--base-workspace", self.root / "base",
            "--vault", self.vault, "--public-key", self.root / "vault.public.pem", "--private-key-env", key,
            "--at", "2026-11-24T10:00:00Z", "--cap-usd", 0, "--replies", self.root / replies_file,
            "--runner", "local", "--timeout", 120,
        )

    def judge(self, task: str, change: str, max_attempts: int = 3, key: str = VAULT_KEY,
              vault: str = "vault") -> tuple[int, dict]:
        return self.job(
            "job-judge", "--task", task, "--workspace", self.root / change, "--base-workspace", self.root / "base",
            "--repo", "made/up", "--base", "made-up-base", "--head", f"made-up-{change}",
            "--change", self.root / f"{change}.patch", "--agent", "made-up-agent", "--model", "made-up-model",
            "--vault", self.root / vault, "--private-key-env", key, "--signing-key-env", SIGNING_KEY,
            "--max-attempts", max_attempts, "--at", "2026-11-24T11:00:00Z", "--runner", "local", "--timeout", 120,
        )

    def started_and_sealed(self, task: str) -> dict:
        self.assertEqual(self.start(task)[0], 0)
        status, sealed = self.seal(task, [{"question": "q1", "choice": "q1c2"}, {"question": "q2", "no_answer": True}])
        self.assertEqual((status, sealed["state"]), (0, "Sealed"), sealed)
        return sealed

    def assert_nothing_of_the_seal_is_open(self, suite_sha256: str) -> None:
        sealed = sealedvault.open(self.vault, suite_sha256, self.private)
        never_open = [sealed.canary, self.private, self.wrong_private, self.signing]
        for source in sealed.files.values():
            never_open += code_lines(source) + function_names(source)
        self.assertGreater(len(never_open), 10)
        for text in self.open_texts:
            for secret in never_open:
                self.assertNotIn(secret, text)

        never_in_the_vault = [sealed.canary, *TICKET.splitlines()]
        for source in sealed.files.values():
            never_in_the_vault += [line.strip() for line in source.splitlines() if len(line.strip()) >= 8]
        files = [path for path in self.vault.rglob("*") if path.is_file()]
        self.assertGreaterEqual(len(files), 3)
        for path in files:
            content = path.read_bytes()
            for secret in never_in_the_vault:
                for haystack in (content, *decoded_runs(content)):
                    self.assertNotIn(secret.encode(), haystack, f"{path.relative_to(self.vault)} holds {secret!r}")

        # Outside the vault folder no job leaves a test, the canary or a key behind: not in the workspaces, which are
        # never run in place, and not beside the result files. The prepared replies hold the suite by design, and a
        # change the test wrote may share a line such as `import os` with the suite, so a file the test wrote is
        # skipped only while its bytes are still the ones written; anything a job made or changed is searched.
        inputs = self.__dict__.get("inputs", {})
        for path in self.root.rglob("*"):
            if not path.is_file() or self.vault in path.parents or path.name.endswith(".replies.json"):
                continue
            content = path.read_bytes()
            if inputs.get(path) == content:
                continue
            for secret in never_open:
                self.assertNotIn(secret.encode(), content, f"{path.relative_to(self.root)} holds {secret!r}")

    def test_the_sample_start_answers_seal_a_change_that_misses_a_behaviour_and_one_that_does_the_task(self):
        status, started = self.start("T-7")
        self.assertEqual((status, started["state"], started["task"]), (0, "ReadyForAnswers", "T-7"))
        self.assertEqual([(question["id"], question["kind"]) for question in started["questions"]],
                         [("q1", "Example"), ("q2", "ReadingsDiffer")])
        self.assertEqual([choice["id"] for choice in started["questions"][1]["choices"]], ["q2c1", "q2c2"])
        self.assertEqual([requirement["sentence"] for requirement in started["requirements"]], [R1, R2, EXAMPLE, R3])

        status, sealed = self.seal("T-7", [{"question": "q1", "choice": "q1c2"}, {"question": "q2", "no_answer": True}])
        self.assertEqual((status, sealed["state"], sealed["answered_by"]), (0, "Sealed", "made-up-person"))
        self.assertEqual([behaviour["name"] for behaviour in sealed["behaviours"]], ["R1", "R2", "R3", "Q1"])
        self.assertEqual(sealed["behaviours"][0]["text"], R1)
        self.assertEqual([question["id"] for question in sealed["unanswered"]], ["q2"])
        self.assertEqual(sealedvault.check(self.vault), sealedvault.ChainCheck(sealedvault.ChainState.Intact, 1))
        opened = sealedvault.open(self.vault, sealed["suite_sha256"], self.private)
        self.assertEqual(opened.ticket_id, "T-7")
        self.assertEqual(opened.specification, Specification(
            TICKET, (Decision(f"{ONLY_AN_EXAMPLE} {EXAMPLE}", ANY_FORM_THAT_SAYS_THE_SAME),), "made-up-person",
        ))

        status, failed = self.judge("T-7", "bad")
        self.assertEqual((status, failed["state"]), (1, "Failed"))
        self.assertIn(NEGATIVE_SENTENCE, failed["feedback"])
        self.assertEqual((failed["attempts_used"], failed["attempts_left"]), (1, 2))

        status, passed = self.judge("T-7", "good")
        self.assertEqual((status, passed["state"], passed["feedback"]), (0, "Passed", ""))
        self.assertEqual((passed["attempts_used"], passed["attempts_left"]), (2, 1))
        issued = passed["certificate"]
        self.assertEqual((issued["verdict"], issued["repo"], issued["head_commit"], issued["suite_sha256"]),
                         ("Passed", "made/up", "made-up-good", sealed["suite_sha256"]))
        self.assertEqual(issued["workspace_sha256"], tree_sha256(self.root / "good"))
        self.assertEqual(issued["answers"], [{"topic": f"{ONLY_AN_EXAMPLE} {EXAMPLE}", "choice": ANY_FORM_THAT_SAYS_THE_SAME}])
        certificate_file = self.write("good.certificate.json", json.dumps(issued))
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            status = cli.main(["verify", "--certificate", str(certificate_file),
                               "--public-key", str(self.root / "signing.public.pem")])
        verified = json.loads(printed.getvalue())
        self.assertEqual((status, verified["state"], verified["verdict"]), (0, "Valid", "Passed"))

        self.assert_nothing_of_the_seal_is_open(sealed["suite_sha256"])

    def test_a_task_with_no_attempt_left_is_not_run_and_the_count_is_kept_in_the_vault(self):
        self.started_and_sealed("T-7")
        shutil.copytree(self.vault, self.root / "vault-before-any-attempt")
        status, failed = self.judge("T-7", "bad", max_attempts=1)
        self.assertEqual((status, failed["state"], failed["attempts_left"]), (1, "Failed", 0))

        status, refused = self.judge("T-7", "good", max_attempts=1)
        self.assertEqual((status, refused["state"]), (1, "NoAttemptLeft"))
        self.assertEqual((refused["attempts_used"], refused["attempts_left"]), (1, 0))
        self.assertNotIn("certificate", refused)
        self.assertNotIn("verdict", refused)

        # The vault as it was before the first attempt still has its one attempt: the count is the vault's own.
        status, passed = self.judge("T-7", "good", max_attempts=1, vault="vault-before-any-attempt")
        self.assertEqual((status, passed["state"], passed["attempts_used"], passed["attempts_left"]), (0, "Passed", 1, 0))

    def test_a_job_run_with_the_wrong_private_key_reads_nothing_counts_nothing_and_shows_no_key(self):
        sealed = self.started_and_sealed("T-7")
        status, refused = self.judge("T-7", "good", key=WRONG_KEY)
        self.assertEqual((status, refused["state"]), (1, "TaskCannotBeRead"))
        self.assertNotIn("certificate", refused)

        self.assertEqual(self.start("T-8")[1]["state"], "ReadyForAnswers")
        status, refused = self.seal("T-8", [{"question": "q1", "no_answer": True}, {"question": "q2", "no_answer": True}],
                                    key=WRONG_KEY)
        self.assertEqual((status, refused["state"]), (1, "TaskCannotBeRead"))

        status, passed = self.judge("T-7", "good")
        self.assertEqual((status, passed["state"], passed["attempts_used"]), (0, "Passed", 1))
        self.assert_nothing_of_the_seal_is_open(sealed["suite_sha256"])

    def test_a_refused_suite_is_told_only_by_the_kinds_of_its_faults_and_seals_nothing(self):
        self.assertEqual(self.start("T-9")[1]["state"], "ReadyForAnswers")
        status, refused = self.seal(
            "T-9", [{"question": "q1", "no_answer": True}, {"question": "q2", "no_answer": True}], "refused.replies.json",
        )
        self.assertEqual((status, refused["state"]), (1, "Refused"))
        self.assertIn("PassesBeforeChange", refused["fault_kinds"])
        for text in self.open_texts:
            for secret in (*code_lines(PASSES_ALREADY), *function_names(PASSES_ALREADY), "passed in", "tests/test_bank.py"):
                self.assertNotIn(secret, text)
        self.assertEqual(sealedvault.check(self.vault), sealedvault.ChainCheck(sealedvault.ChainState.Intact, 0))

        status, judged = self.judge("T-9", "good")
        self.assertEqual((status, judged["state"]), (1, "TaskNotSealed"))

    def test_a_task_id_that_could_leave_the_vault_folder_is_a_wrong_argument(self):
        before = sorted(self.root.rglob("*"))
        for task in ("../escape", "/tmp/escape", "a/b", ".."):
            with self.subTest(task):
                with contextlib.redirect_stdout(io.StringIO()) as printed, contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as caught:
                        cli.main(["job-start", "--task", task, "--ticket", str(self.root / "ticket.txt"),
                                  "--repo", "made/up", "--base-workspace", str(self.root / "base"),
                                  "--vault", str(self.vault), "--public-key", str(self.root / "vault.public.pem"),
                                  "--out", str(self.root / "escape.json"), "--cap-usd", "0",
                                  "--replies", str(self.root / "start.replies.json")])
                self.assertEqual(caught.exception.code, 2)
                self.assertEqual(printed.getvalue(), "")
        self.assertEqual(sorted(self.root.rglob("*")), before)
        self.assertFalse((self.root.parent / "escape").exists())


if __name__ == "__main__":
    unittest.main()
