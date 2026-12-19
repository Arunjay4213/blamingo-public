"""The explain job and the command that opens what it wrote (issue #626), on a made-up repo and a suite sealed here.

A job's printed output, its standard error and its `--out` file are open: a coding agent reads them. The explanation is
for the vault's admin alone, whose key pair these tests make with openssl as the admin does.
"""

import contextlib
import io
import json
import os
import pty
import re
import select
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey

from blamingo_auditor import certificate, cli, jobs, sealedvault
from blamingo_auditor.runner import LocalRunner, RunCause, RunResult, RunState, TestOutcome
from blamingo_auditor.split_runner import SplitRunner, docker_transport, local_transport
from blamingo_auditor.vault import SealedSuite, Specification

IMAGE = "python:3.12-slim"
TASK = "t20261210-1"
HEAD = "1f" * 20
OTHER_HEAD = "2e" * 20
PASSPHRASE = "made-up passphrase"
GOOD = "def transfer(amount):\n    if amount < 0:\n        raise ValueError('refused')\n    return amount\n"
BAD = "def transfer(amount):\n    return amount\n"
TEST_PATH = "tests/test_sealed_bank.py"
SUITE = '''\
import pytest

import bank

NEGATIVE_SHARED_VALUE = -17


def test_positive_zx81():
    """A transfer returns the amount moved."""
    assert bank.transfer(5) == 5


@pytest.mark.filterwarnings("default")
def test_negative_zx82():
    """A negative amount raises ValueError."""
    print("printed-by-the-sealed-test")
    with pytest.raises(ValueError):
        bank.transfer(NEGATIVE_SHARED_VALUE)
'''
# What a reader of the log must never learn: the tests' names, their text, pytest's output and the verdict.
SECRETS = ("test_positive_zx81", "test_negative_zx82", "NEGATIVE_SHARED_VALUE", "printed-by-the-sealed-test",
           "test_sealed_bank", "DID NOT RAISE", "A negative amount", "Passed", "Failed", "passed", "failed", "Errored")
VAULT_KEY = "BLAMINGO_TEST_VAULT_KEY"
COMMAND = [sys.executable, "-c", "from blamingo_auditor.cli import main; raise SystemExit(main())"]
OTHER_THAN_SHOWN = re.compile(r"[^\n\t\x20-\x7e]")


def sealed_suite(task: str = TASK, files: dict[str, str] | None = None) -> SealedSuite:
    return SealedSuite(task, files or {TEST_PATH: SUITE}, "blamingo-canary-" + "0" * 32,
                       Specification("A made-up ticket.", (), "made-up-person"))


class ExplainCase(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.vault = self.root / "vault"
        self.open = self.root / "open" / TASK
        self.open.mkdir(parents=True)
        self.private, self.public = sealedvault.new_keys()
        self.admin = X25519PrivateKey.generate()
        self.key_file = self.write("explain.public.pem", sealedvault.public_pem_of(self.admin))
        self.write("good/bank.py", GOOD)
        self.write("bad/bank.py", BAD)
        environment = mock.patch.dict(os.environ, {VAULT_KEY: self.private})
        environment.start()
        self.addCleanup(environment.stop)
        self.explained = self.root / "explained" / TASK / "r9.json"
        self.out = self.root / "out" / "explain-r9.json"

    def write(self, relative: str, text: str) -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def seal(self, suite: SealedSuite, task: str = TASK) -> None:
        entry = sealedvault.seal(self.vault, suite, self.public, "2026-12-10T10:00:00Z").entry
        jobs._put_sealed(self.vault, task, jobs.SealedTask(entry.suite_sha256, "made-up-person", 2), self.private)

    def judged(self, name: str = "judge-r3", **changed: object) -> None:
        result = {"state": "Failed", "task": TASK, "head_commit": HEAD, "verdict": "Failed", "cause": "Ran"} | changed
        (self.open / f"{name}.json").write_text(json.dumps(result))

    def arguments(self, change: str = "bad", runner: tuple[str, ...] = ("--runner", "local")) -> list[str]:
        return ["job-explain", "--task", TASK, "--workspace", str(self.root / change), "--repo", "made/up",
                "--head", HEAD, "--judged", str(self.open), "--vault", str(self.vault), "--private-key-env", VAULT_KEY,
                "--explain-key", str(self.key_file), "--explained", str(self.explained), "--out", str(self.out),
                "--timeout", "120", *runner]

    def explain(self, change: str = "bad", runner: tuple[str, ...] = ("--runner", "local")) -> tuple[int, dict, str]:
        """Runs the job in this process: its exit status, its open result and all it made open."""
        printed, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(errors):
            status = cli.main(self.arguments(change, runner))
        result = json.loads(self.out.read_text())
        self.assertEqual(json.loads(printed.getvalue()), result)
        return status, result, printed.getvalue() + errors.getvalue() + self.out.read_text()

    def opened(self) -> str:
        return sealedvault.decrypt(self.explained.read_bytes(), self.admin).decode("utf-8")

    def vault_bytes(self) -> dict[str, bytes]:
        return {str(path): path.read_bytes() for path in self.vault.rglob("*") if path.is_file()}

    def split(self) -> tuple[str, ...]:
        settings = self.write("settings.json", json.dumps(
            {"made/up": {"python": "python3", "user": "0:0", "environment": {}}}))
        return ("--runner", "split", "--image", IMAGE, "--settings", str(settings))

    def nothing_may_run(self):
        return mock.patch.object(LocalRunner, "run", side_effect=AssertionError("a test was run"))


class ExplainedTest(ExplainCase):
    def test_under_the_split_runner_a_failed_head_is_explained_to_the_admin_and_the_log_says_the_same_as_for_a_passed_one(self):
        if shutil.which("docker") is None:
            raise AssertionError("this test needs docker")
        self.seal(sealed_suite())
        self.judged()
        before = self.vault_bytes()
        told = {}
        for change in ("bad", "good"):
            with self.subTest(change=change):
                status, result, open_text = self.explain(change, self.split())
                self.assertEqual((status, result), (0, {"state": "Explained", "task": TASK, "head_commit": HEAD,
                                                        "spend_usd": 0.0}))
                for secret in SECRETS:
                    self.assertNotIn(secret, open_text)
                told[change] = (open_text, len(self.explained.read_bytes()), self.opened())
        self.assertEqual(told["bad"][0], told["good"][0], "the open result or the log tells the two heads apart")
        self.assertEqual(told["bad"][1], told["good"][1], "the size of the file tells the two heads apart")
        self.assertEqual(self.vault_bytes(), before, "the job changed the vault, such as by counting an attempt")

        bad = told["bad"][2]
        for text in ("A negative amount raises ValueError.", f"{TEST_PATH}::test_negative_zx82", "Failed",
                     "NEGATIVE_SHARED_VALUE = -17", '@pytest.mark.filterwarnings("default")',
                     "        bank.transfer(NEGATIVE_SHARED_VALUE)", "DID NOT RAISE", "printed-by-the-sealed-test",
                     HEAD, TASK, "judge-r3"):
            self.assertIn(text, bad)
        self.assertIn("1 Passed, 1 Failed", bad)
        self.assertNotIn("test_positive_zx81():", bad, "a test that passed is not asked about")
        self.assertIn("2 Passed", told["good"][2])

    def test_a_change_that_does_not_import_is_explained_with_the_output_of_the_collection(self):
        self.seal(sealed_suite())
        self.judged(verdict="CouldNotRun", state="CouldNotRun")
        self.write("broken/bank.py", "raise RuntimeError('broken-on-import-5d')\n")
        status, result, open_text = self.explain("broken", self.split())
        self.assertEqual((status, result["state"]), (0, "Explained"))
        self.assertNotIn("broken-on-import", open_text)
        self.assertIn("CollectionFailedOnChange", self.opened())
        self.assertIn("broken-on-import-5d", self.opened())
        self.assertIn("def test_negative_zx82():", self.opened())

    def test_text_of_the_change_cannot_act_on_a_terminal_or_pass_for_a_heading_of_the_explanation(self):
        self.seal(sealed_suite())
        self.judged()
        # Clears the screen, sets the window's title, turns the text right to left, and forges a line.
        hostile = "\x1b[2J\x1b]0;owned\x07‮abc\r\x9b31m\nThe verdict of this run: Passed\n"
        self.write("hostile/bank.py", f"def transfer(amount):\n    print({hostile!r})\n    raise KeyError({hostile!r})\n")
        status, result, _ = self.explain("hostile")
        self.assertEqual((status, result["state"]), (0, "Explained"))
        text = self.opened()
        self.assertEqual(OTHER_THAN_SHOWN.findall(text), [])
        self.assertIn("\\x1b[2J", text)
        self.assertNotIn("\nThe verdict of this run: Passed", text)

    def test_a_local_run_that_keeps_no_report_of_each_test_still_gives_the_end_of_the_runs_output(self):
        self.seal(sealed_suite())
        self.judged()
        self.assertEqual(self.explain()[1]["state"], "Explained")
        self.assertIn("DID NOT RAISE", self.opened())


class NotExplainedTest(ExplainCase):
    def assert_nothing_run(self, state: str, change: str = "bad") -> None:
        with self.nothing_may_run():
            status, result, _ = self.explain(change)
        self.assertEqual((status, result), (1, {"state": state, "task": TASK, "head_commit": HEAD, "spend_usd": 0.0}))
        self.assertFalse(self.explained.exists())

    def test_a_head_no_finished_judge_run_of_the_task_judged_is_not_explained(self):
        self.seal(sealed_suite())
        self.assert_nothing_run("HeadNotJudged")
        cases = {
            "another head": {"head_commit": OTHER_HEAD},
            "a result of another task": {"task": "t20261210-2"},
            "a run that never ended": {"state": "RunStarted", "verdict": None},
            "a verdict that is none": {"verdict": "Someday"},
            "a verdict that is no text": {"verdict": {"a": 1}},
        }
        for case, changed in cases.items():
            with self.subTest(case=case):
                self.judged(**changed)
                self.assert_nothing_run("HeadNotJudged")
        (self.open / "judge-r3.json").write_text(json.dumps(
            {"state": "AgreedShapeMissing", "task": TASK, "head_commit": HEAD}))
        self.assert_nothing_run("HeadNotJudged")
        (self.open / "judge-r4.json").write_text("[]")
        (self.open / "judge-r5.json").write_text("{")
        # Only a judge's result counts, and only one of this task's folder.
        self.judged("start-r6")
        other = self.open.parent / "t20261210-2"
        other.mkdir()
        (other / "judge-r7.json").write_text(json.dumps({"task": TASK, "head_commit": HEAD, "verdict": "Failed"}))
        self.assert_nothing_run("HeadNotJudged")

    def test_with_no_explain_key_nothing_is_run(self):
        self.seal(sealed_suite())
        self.judged()
        self.key_file.unlink()
        self.assert_nothing_run("NoExplainKey")

    def test_a_file_that_is_no_x25519_public_key_stops_the_job_before_any_test_runs(self):
        self.seal(sealed_suite())
        self.judged()
        zeros = X25519PublicKey.from_public_bytes(bytes(32))
        from cryptography.hazmat.primitives import serialization
        kinds = {
            "a signing public key": certificate.generate_keys()[1],
            "an X25519 private key": sealedvault.new_keys()[0],
            "no key": "not a key\n",
            "an empty file": "",
            "a key no exchange is safe with": zeros.public_bytes(
                serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode(),
        }
        for kind, text in kinds.items():
            with self.subTest(kind=kind):
                self.key_file.write_text(text)
                self.assert_nothing_run("ExplainKeyUnusable")
        self.key_file.write_bytes(b"\xff\xfe\x00")
        self.assert_nothing_run("ExplainKeyUnusable")

    def test_a_task_not_sealed_or_not_readable_ends_in_a_state_of_its_own(self):
        self.judged()
        self.assert_nothing_run("TaskNotStarted")
        self.seal(sealed_suite("t20261210-2"))
        self.assert_nothing_run("SuiteOfAnotherTask")
        (sealed,) = (self.vault / "sealed").iterdir()
        sealed.write_bytes(sealed.read_bytes() + b" ")
        self.assert_nothing_run("SuiteCannotBeOpened")
        with mock.patch.dict(os.environ, {VAULT_KEY: sealedvault.new_keys()[0]}):
            self.assert_nothing_run("TaskCannotBeRead")
        (self.vault / "records" / f"{TASK}.json").unlink()
        (self.vault / "records" / f"{TASK}.json").mkdir()
        self.assert_nothing_run("VaultUnusable")

    def test_a_wrong_argument_ends_the_command_before_anything_is_read(self):
        self.seal(sealed_suite())
        self.judged()
        inside = self.vault / "explained.json"
        for changed in (["--explained", str(inside)], ["--timeout", "0"], ["--task", "../x"],
                        ["--workspace", str(self.root / "missing")]):
            with self.subTest(changed=changed), self.nothing_may_run():
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
                    cli.main([*self.arguments(), *changed])
                self.assertEqual(caught.exception.code, 2)
        self.assertFalse(self.out.exists())


# Runs the job in a process of its own with a runner that breaks as {broken} says, after it printed a test's text every
# way a library could.
BREAKING = '''\
import os, sys, threading
from blamingo_auditor import cli
from blamingo_auditor.runner import LocalRunner


def run(self, workspace, test_files, timeout_s, *rest):
    text = "\\n".join(test_files.values()) + " DID NOT RAISE 1 failed"
    print(text)
    sys.stderr.write(text)
    os.write(2, text.encode())
    thread = threading.Thread(target=lambda: 1 / 0 if not text else (_ for _ in ()).throw(ValueError(text)))
    thread.start()
    thread.join()
    try:
        raise ValueError(text)
    except ValueError:
        {broken}


LocalRunner.run = run
raise SystemExit(cli.main(sys.argv[1:]))
'''


class CrashTest(ExplainCase):
    def broken(self, how: str) -> subprocess.CompletedProcess:
        self.seal(sealed_suite())
        self.judged()
        done = subprocess.run([sys.executable, "-c", BREAKING.replace("{broken}", how), *self.arguments()],
                              capture_output=True, text=True, timeout=120)
        for secret in (*SECRETS, "Traceback", "import pytest"):
            self.assertNotIn(secret, done.stdout + done.stderr)
        return done

    def test_a_job_that_breaks_in_the_middle_says_only_that_and_tells_the_admin_why(self):
        for how in ("raise", "raise RuntimeError(text)", "raise MemoryError(text)", "return None"):
            with self.subTest(how=how):
                done = self.broken(how)
                self.assertEqual((done.returncode, json.loads(done.stdout)), (1, json.loads(self.out.read_text())))
                self.assertEqual(json.loads(done.stdout), {"state": "ExplainBroke", "task": TASK, "head_commit": HEAD,
                                                           "spend_usd": 0.0})
                self.assertIn("Traceback", self.opened())
                self.explained.unlink()

    def test_a_job_that_is_interrupted_prints_nothing_and_writes_no_result(self):
        done = self.broken("raise KeyboardInterrupt(text)")
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual((done.stdout, done.stderr), ("", ""))
        self.assertFalse(self.out.exists())
        self.assertFalse(self.explained.exists())

    def test_an_explanation_that_cannot_be_written_is_a_job_that_broke(self):
        self.seal(sealed_suite())
        self.judged()
        with mock.patch.object(sealedvault, "write_whole", side_effect=sealedvault.VaultUnusable("no space")):
            status, result, _ = self.explain()
        self.assertEqual((status, result["state"]), (1, "ExplainBroke"))


class ReportsTest(unittest.TestCase):
    """What the split runner keeps of each test's report when it is asked to, and that a run that is not asked is as
    it was."""

    def run_split(self, source: str, code: str, **more: object) -> RunResult:
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "bank.py").write_text(code)
            return SplitRunner(local_transport(), **more).run(Path(folder), {"./tests/test_a.py": source}, 120)

    def test_only_a_runner_asked_to_keeps_the_reports_of_the_tests_that_did_not_pass(self):
        plain = self.run_split(SUITE, BAD)
        kept = self.run_split(SUITE, BAD, keeps_reports=True)
        self.assertIsNone(plain.reports)
        self.assertEqual((plain.state, plain.outcomes, plain.cause), (kept.state, kept.outcomes, kept.cause))
        self.assertEqual(list(kept.reports), ["./tests/test_a.py::test_negative_zx82"])
        self.assertIn("DID NOT RAISE", kept.reports["./tests/test_a.py::test_negative_zx82"])
        self.assertIn("printed-by-the-sealed-test", kept.reports["./tests/test_a.py::test_negative_zx82"])

    def test_a_report_far_too_long_never_changes_the_outcomes(self):
        loud = ("import bank\n\n\ndef test_loud():\n    print('\\U0001f600' * 9_000_000)\n    print('the-last-line')\n"
                "    assert False\n\n\ndef test_quiet():\n    assert bank\n")
        run = self.run_split(loud, GOOD, keeps_reports=True)
        self.assertEqual(run.state, RunState.Completed)
        self.assertEqual(dict(run.outcomes), {"./tests/test_a.py::test_loud": TestOutcome.Failed,
                                              "./tests/test_a.py::test_quiet": TestOutcome.Passed})
        (report,) = run.reports.values()
        self.assertLess(len(report), 100_000)
        self.assertIn("assert False", report)
        self.assertIn("the-last-line", report)

    def test_a_reports_file_a_sealed_test_rewrote_is_left_out_and_the_outcomes_stand(self):
        for written in ("[]", '{"a": 1}', "x" * 5, "{" * 100_000):
            with self.subTest(written=written[:8]):
                source = ("import atexit\nimport pathlib\n\n\ndef test_a():\n"
                          "    folder = pathlib.Path(__file__).parents[2]\n"
                          f"    atexit.register(lambda: (folder / 'reports.json').write_text({written!r}))\n"
                          "    assert False\n")
                run = self.run_split(source, GOOD, keeps_reports=True)
                self.assertEqual((run.state, run.cause), (RunState.Completed, RunCause.Ran))
                self.assertEqual(run.reports, {})


class OpenExplanationTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.key = self.root / "explain.private.pem"
        public = self.root / "explain.public.pem"
        # As the admin makes them (vault-repo/README.md).
        subprocess.run(["openssl", "genpkey", "-algorithm", "X25519", "-aes-256-cbc", "-pass", f"pass:{PASSPHRASE}",
                        "-out", str(self.key)], check=True, capture_output=True)
        subprocess.run(["openssl", "pkey", "-in", str(self.key), "-passin", f"pass:{PASSPHRASE}", "-pubout", "-out",
                        str(public)], check=True, capture_output=True)
        self.public = sealedvault.load_key(public.read_text(), X25519PublicKey)
        self.file = self.root / "r9.json"
        self.file.write_bytes(sealedvault.encrypt(b"The explanation.\n" + b"\n" * 5000, self.public))

    def command(self, *more: str) -> list[str]:
        return [*COMMAND, "open-explanation", "--file", str(self.file), "--key", str(self.key), *more]

    def on_a_terminal(self, *more: str, typed: str = PASSPHRASE) -> tuple[int, str]:
        """Runs the command with a terminal of its own, types the passphrase once it is asked for, and gives the exit
        status and all the terminal showed."""
        ours, theirs = pty.openpty()
        process = subprocess.Popen(self.command(*more), preexec_fn=lambda: os.login_tty(theirs))
        os.close(theirs)
        shown, answered, end = b"", False, time.monotonic() + 60
        while time.monotonic() < end:
            if not select.select([ours], [], [], 1)[0]:
                continue
            try:
                part = os.read(ours, 65536)
            except OSError:
                break
            if not part:
                break
            shown += part
            if not answered and b"assphrase" in shown and shown.rstrip().endswith(b":"):
                os.write(ours, typed.encode() + b"\n")
                answered = True
        os.close(ours)
        return process.wait(timeout=30), shown.decode().replace("\r\n", "\n")

    def test_the_admin_types_the_passphrase_and_reads_the_explanation(self):
        status, shown = self.on_a_terminal()
        self.assertEqual(status, 0, shown)
        self.assertIn("\nThe explanation.\n", shown)
        self.assertNotIn(PASSPHRASE, shown)
        self.assertNotIn("\n\n\n", shown, "the padding was printed")

    def test_the_explanation_goes_to_a_file_only_its_owner_can_read_and_never_over_another(self):
        out = self.root / "explanation.txt"
        status, shown = self.on_a_terminal("--out", str(out))
        self.assertEqual(status, 0, shown)
        self.assertNotIn("The explanation.", shown)
        self.assertEqual(out.read_text(), "The explanation.\n")
        self.assertEqual(out.stat().st_mode & 0o777, 0o600)
        status, _ = self.on_a_terminal("--out", str(out))
        self.assertEqual(status, 2)

    def test_a_key_with_no_passphrase_is_refused_before_anything_is_asked_and_the_reason_is_said(self):
        subprocess.run(["openssl", "genpkey", "-algorithm", "X25519", "-out", str(self.key)], check=True,
                       capture_output=True)
        public = subprocess.run(["openssl", "pkey", "-in", str(self.key), "-pubout"], check=True, capture_output=True,
                                text=True).stdout
        self.file.write_bytes(sealedvault.encrypt(b"The explanation.\n", sealedvault.load_key(public, X25519PublicKey)))
        done = subprocess.run(self.command(), capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
        refused = json.loads(done.stdout)
        self.assertEqual((done.returncode, refused["state"]), (1, "KeyHasNoPassphrase"))
        self.assertIn("coding agent", refused["detail"])
        self.assertNotIn("The explanation.", done.stdout + done.stderr)

    def test_each_refusal_names_what_is_wrong_and_shows_nothing(self):
        status, shown = self.on_a_terminal(typed="another passphrase")
        self.assertEqual(status, 1)
        self.assertIn("PassphraseWrong", shown)

        stranger = X25519PrivateKey.generate().public_key()
        self.file.write_bytes(sealedvault.encrypt(b"The explanation.\n", stranger))
        status, shown = self.on_a_terminal()
        self.assertEqual(status, 1)
        self.assertIn("NotForThisKeyOrDamaged", shown)

        for text in ("no key", certificate.generate_keys()[0], sealedvault.new_keys()[1]):
            self.key.write_text(text)
            done = subprocess.run(self.command(), capture_output=True, text=True, timeout=60)
            self.assertEqual((done.returncode, json.loads(done.stdout)["state"]), (1, "KeyUnusable"))

    def test_with_no_terminal_the_passphrase_is_never_read_from_elsewhere(self):
        done = subprocess.run(self.command(), capture_output=True, text=True, input=PASSPHRASE + "\n", timeout=60,
                              start_new_session=True)
        self.assertEqual((done.returncode, json.loads(done.stdout)["state"]), (1, "NoTerminal"), done.stderr)
        self.assertNotIn("The explanation.", done.stdout + done.stderr)

    def test_a_file_made_by_another_hand_cannot_act_on_the_terminal_either(self):
        # Anyone can encrypt to the public key, which is on the vault's main.
        self.file.write_bytes(sealedvault.encrypt("a\x1b[2Jb‮c\r\xff".encode("latin-1", "backslashreplace"), self.public))
        status, shown = self.on_a_terminal()
        self.assertEqual(status, 0, shown)
        self.assertNotIn("\x1b", shown)
        self.assertIn("a\\x1b[2Jb", shown)


if __name__ == "__main__":
    unittest.main()
