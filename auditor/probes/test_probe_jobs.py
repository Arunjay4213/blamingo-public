"""Probes of the three jobs by a reviewer who did not write them, through the commands only, as the CI job of a vault
repo runs them and as a coding agent that reads their open results sees them. A tiny made-up repo and prepared
replies stand in for a real task and the model; pytest runs for real with `--runner local`. Nothing here is a result.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from blamingo_auditor import certificate, sealedvault
from blamingo_auditor.vault import SealedSuite, Specification, canonical_json

R1 = "Add transfer(amount) to bank.py, which returns the amount moved."
R2 = "A negative amount is refused with ValueError."
EXAMPLE = "The message could be e.g. 'negative amount'."
R3 = "The balance stays as it is."
TICKET = f"Transfers are missing.\n{R1}\n{R2}\n{EXAMPLE}\n{R3}\n"
BASE = "def balance():\n    return 0\n"
GOOD = BASE + '\n\ndef transfer(amount):\n    if amount < 0:\n        raise ValueError("negative amount")\n    return amount\n'
BAD = BASE + "\n\ndef transfer(amount):\n    return amount\n"
BEHAVIOURS = (
    "A transfer returns the amount moved.", "A negative amount raises ValueError.", "The balance is unchanged.",
    "A negative amount gives some message.",
)
SUITE = f'''import pytest


def test_returns_amount():
    """{BEHAVIOURS[0]}

    Checks the answer on: R1
    """
    import bank

    assert bank.transfer(5) == 5


def test_negative():
    """{BEHAVIOURS[1]}

    Checks the answer on: R2
    """
    import bank

    with pytest.raises(ValueError):
        bank.transfer(-1)


def test_balance():
    """{BEHAVIOURS[2]}

    Checks the answer on: R3
    Guards existing behaviour.
    """
    import bank

    assert bank.balance() == 0


def test_message_free():
    """{BEHAVIOURS[3]}

    Checks the answer on: Q1
    """
    import bank

    with pytest.raises(ValueError) as raised:
        bank.transfer(-1)
    assert str(raised.value)
'''
# Passes on the code before the change, so the checks at the seal refuse it.
REFUSED_SUITE = '''def test_balance_alone():
    """The balance is zero.

    Checks the answer on: R1
    """
    import bank

    assert bank.balance() == 0
'''
ZERO_TEST = '''

def test_zero_amount():
    """A zero amount is moved like any other.

    Checks the answer on: Q2
    """
    import bank

    assert bank.transfer(0) == 0
'''
WORDS = "Zero is moved like any other amount, said the treasurer on the phone."
CHOICE_ANSWERS = {"answered_by": "made-up-person",
                  "answers": [{"question": "q1", "choice": "q1c2"}, {"question": "q2", "no_answer": True}]}
WORDS_ANSWERS = {"answered_by": "made-up-person",
                 "answers": [{"question": "q1", "choice": "q1c2"}, {"question": "q2", "words": WORDS}]}
# What the change's code prints, so pytest's output can be found wherever it went.
PRINTED = "MADE-UP-OUTPUT-OF-THE-CHANGE-4417"
VERDICTS = {"Passed", "Failed", "CouldNotRun", "TimedOut", "FeedbackWithheld"}
TEST_NAMES = ("test_returns_amount", "test_negative", "test_balance", "test_message_free", "test_balance_alone")
CODE_LINES = ("assert bank.transfer(5) == 5", "with pytest.raises(ValueError):", "bank.transfer(-1)",
              "assert bank.balance() == 0", "with pytest.raises(ValueError) as raised:", "assert str(raised.value)")


def replies(**kinds) -> str:
    return json.dumps({kind: [json.dumps(text) for text in texts] for kind, texts in kinds.items()})


START_REPLIES = replies(
    prepare=[{"outside_documents": [], "alternatives": [], "files": ["bank.py"]}],
    requirements=[{"requirements": [
        {"sentence": R1, "kind": "Requirement"}, {"sentence": R2, "kind": "Requirement"},
        {"sentence": EXAMPLE, "kind": "Example"}, {"sentence": R3, "kind": "Requirement"},
    ]}],
    reading=[{"decisions": [{"topic": "zero amount", "choice": choice}]} for choice in ("allowed", "refused", "allowed")],
    grouping=[{"groups": [{"positions": [{"decisions": ["d1", "d3"]}, {"decisions": ["d2"]}]}]}],
)


def writing_replies(suite: str) -> str:
    return replies(writing=[{"files": [{"path": "tests/test_bank.py", "source": suite}]}] * 2)


class Repo:
    """A made-up repo, its vault folder, its keys in environment variables, and the three commands as a CI run of the
    vault repo calls them, each in a process of its own."""

    def __init__(self, test: unittest.TestCase):
        scratch = tempfile.TemporaryDirectory()
        test.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        for name, text in (("base", BASE), ("good", GOOD), ("bad", BAD)):
            (self.root / name).mkdir()
            (self.root / name / "bank.py").write_text(text)
        (self.root / "ticket.txt").write_text(TICKET)
        (self.root / "start.replies.json").write_text(START_REPLIES)
        (self.root / "seal.replies.json").write_text(writing_replies(SUITE))
        (self.root / "refused.replies.json").write_text(writing_replies(REFUSED_SUITE))
        (self.root / "words.replies.json").write_text(writing_replies(SUITE + ZERO_TEST))
        (self.root / "answers.json").write_text(json.dumps(CHOICE_ANSWERS))
        (self.root / "words.json").write_text(json.dumps(WORDS_ANSWERS))
        (self.root / "change.patch").write_text("a made-up change\n")
        self.private_key, self.public_key = sealedvault.new_keys()
        self.signing_key, _ = certificate.generate_keys()
        (self.root / "vault.public.pem").write_text(self.public_key)
        self.env = {**os.environ, "VAULT_PRIVATE_KEY": self.private_key, "SIGNING_KEY": self.signing_key}
        self.vault = self.root / "vault"
        self.open = self.root / "open"
        self.printed: list[str] = []
        self.inputs = {path for path in self.root.rglob("*") if path.is_file()}

    def workspace(self, name: str, source: str, **more: str) -> str:
        (self.root / name).mkdir()
        (self.root / name / "bank.py").write_text(source)
        for path, text in more.items():
            (self.root / name / path).write_text(text)
        self.inputs.update(path for path in (self.root / name).rglob("*") if path.is_file())
        return name

    def command(self, *args: str) -> list[str]:
        code = "import sys; from blamingo_auditor.cli import main; sys.exit(main())"
        return [sys.executable, "-c", code, *args]

    def run(self, args: list[str]) -> subprocess.CompletedProcess:
        done = subprocess.run(args, cwd=self.root, env=self.env, capture_output=True, text=True, timeout=600)
        self.printed.append(done.stdout + done.stderr)
        return done

    def start_args(self, task="T-7", vault="vault", out="start.json") -> list[str]:
        return self.command("job-start", "--task", task, "--ticket", "ticket.txt", "--repo", "made/up",
                            "--base-workspace", "base", "--vault", vault, "--public-key", "vault.public.pem", "--out",
                            f"open/{out}", "--cap-usd", "0", "--replies", "start.replies.json")

    def seal_args(self, task="T-7", vault="vault", out="seal.json", answers="answers.json",
                  writing="seal.replies.json") -> list[str]:
        return self.command("job-seal", "--task", task, "--answers", answers, "--base-workspace", "base", "--vault",
                            vault, "--public-key", "vault.public.pem", "--private-key-env", "VAULT_PRIVATE_KEY", "--at",
                            "2026-11-24T10:00:00Z", "--out", f"open/{out}", "--cap-usd", "0", "--replies", writing,
                            "--runner", "local", "--timeout", "120")

    def judge_args(self, workspace: str, task="T-7", vault="vault", out=None, max_attempts=3, timeout="120") -> list[str]:
        return self.command("job-judge", "--task", task, "--workspace", workspace, "--base-workspace", "base",
                            "--repo", "made/up", "--base", "made-up-base", "--head", "made-up-head", "--change",
                            "change.patch", "--agent", "made-up-agent", "--model", "made-up-model", "--vault", vault,
                            "--private-key-env", "VAULT_PRIVATE_KEY", "--signing-key-env", "SIGNING_KEY",
                            "--max-attempts", str(max_attempts), "--at", "2026-11-24T11:00:00Z", "--out",
                            f"open/{out or 'judge-' + workspace + '.json'}", "--runner", "local", "--timeout", timeout)

    def state(self, args: list[str]) -> dict:
        """The open result a command printed; the probe fails when it printed none, as on a traceback."""
        done = self.run(args)
        try:
            return json.loads(done.stdout)
        except ValueError:
            raise AssertionError(f"no open result, exit status {done.returncode}: {done.stderr[-1500:]}") from None

    def sealed(self, task="T-7", answers="answers.json", writing="seal.replies.json") -> dict:
        started = self.state(self.start_args(task, out=f"start-{task}.json"))
        assert started["state"] == "ReadyForAnswers", started
        sealed = self.state(self.seal_args(task, out=f"seal-{task}.json", answers=answers, writing=writing))
        assert sealed["state"] == "Sealed", sealed
        return sealed

    def canary(self, suite_sha256: str) -> str:
        return sealedvault.open(self.vault, suite_sha256, self.private_key).canary


class JobsProbe(unittest.TestCase):
    def test_a_suite_and_a_record_put_with_the_public_key_alone_do_not_pass_a_change_that_misses_a_behaviour(self):
        """job-judge must decide with the task's sealed tests. Sealing needs only the public key, and a record is put
        with it too, so whoever holds the public key can seal a suite of their own for the task id and put a record
        that names it. The judge then passes the change that does not refuse a negative amount."""
        repo = Repo(self)
        repo.sealed()
        self.assertEqual(repo.state(repo.judge_args("bad"))["state"], "Failed")

        weak = SealedSuite("T-7", {"tests/test_bank.py": 'def test_ok():\n    """Anything."""\n    assert True\n'},
                           "made-up-canary", Specification(TICKET, (), "made-up-person"))
        outcome = sealedvault.seal(repo.vault, weak, repo.public_key, "2026-11-24T10:30:00Z")
        record = {"stage": "Sealed", "suite_sha256": outcome.entry.suite_sha256, "answered_by": "made-up-person",
                  "attempts_used": 0}
        sealedvault.put(repo.vault, "T-7", canonical_json(record), repo.public_key)

        judged = repo.state(repo.judge_args("bad", out="judge-bad-again.json"))
        self.assertNotEqual(judged["state"], "Passed", "a change that misses a behaviour got a signed pass")

    def test_deleting_the_record_and_running_start_and_seal_again_does_not_give_fresh_attempts(self):
        """The log still names the task's sealed suite after its record is deleted, yet the task starts again, a
        second suite is sealed for the same task id, and the attempts begin again at 0."""
        repo = Repo(self)
        repo.sealed()
        self.assertEqual(repo.state(repo.judge_args("bad", max_attempts=1))["state"], "Failed")
        self.assertEqual(repo.state(repo.judge_args("bad", out="judge-bad-2.json", max_attempts=1))["state"],
                         "NoAttemptLeft")

        (repo.vault / "records" / "T-7.json").unlink()
        repo.state(repo.start_args(out="start-again.json"))
        repo.state(repo.seal_args(out="seal-again.json"))
        judged = repo.state(repo.judge_args("good", out="judge-good-after.json", max_attempts=1))
        self.assertNotIn(judged["state"], VERDICTS, "a task that had used its one attempt was judged again")

    def test_judges_started_at_once_on_the_last_attempt_run_once_and_each_prints_a_named_state(self):
        """Two CI runs of the vault repo can start together. Each takes the record before either puts it back, so
        both may run, or one stops with a traceback when both write the same unfinished file."""
        repo = Repo(self)
        repo.sealed()
        slow = repo.workspace("slow", BAD)
        for number in range(4000):
            (repo.root / slow / f"data{number}.txt").write_text("x" * 100)
        processes = [
            subprocess.Popen(repo.judge_args(slow, out=f"race{n}.json", max_attempts=1), cwd=repo.root, env=repo.env,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            for n in range(3)
        ]
        states = []
        for process in processes:
            stdout, stderr = process.communicate(timeout=600)
            try:
                states.append(json.loads(stdout)["state"])
            except ValueError:
                states.append(f"no open result: {stderr.strip().splitlines()[-1] if stderr.strip() else ''}")
        self.assertEqual(sum(state in VERDICTS for state in states), 1, states)
        self.assertEqual(sorted(states)[1:], ["NoAttemptLeft", "NoAttemptLeft"], states)

    def test_a_vault_that_is_a_file_is_a_wrong_argument_of_job_start_not_a_traceback(self):
        """cli.py: a folder given that is not one is a wrong argument. job-start reads the ticket, makes its calls, and
        then stops with NotADirectoryError when it puts the record."""
        repo = Repo(self)
        (repo.root / "vault-file").write_text("not a folder\n")
        done = repo.run(repo.start_args(vault="vault-file"))
        self.assertNotIn("Traceback", done.stderr)
        self.assertEqual(done.returncode, 2, done.stderr[-400:])

    def test_a_vault_whose_log_cannot_be_read_ends_judge_and_seal_in_a_named_state(self):
        """A damaged vault folder, here a log that is a folder, ends each job in a named state such as
        SuiteCannotBeOpened or VaultLogBroken, or as a wrong argument; today job-judge and job-seal stop with
        IsADirectoryError."""
        repo = Repo(self)
        repo.sealed()
        repo.state(repo.start_args("T-8", out="start-T-8.json"))
        log = repo.vault / "log.jsonl"
        log.unlink()
        log.mkdir()
        for args in (repo.judge_args("good"), repo.seal_args("T-8", out="seal-T-8.json")):
            done = repo.run(args)
            self.assertNotIn("Traceback", done.stderr, args[3])

    def test_a_record_of_another_task_copied_over_this_one_is_not_judged_or_counted(self):
        repo = Repo(self)
        repo.sealed("T-7")
        repo.sealed("T-8")
        records = repo.vault / "records"
        shutil.copyfile(records / "T-8.json", records / "T-7.json")
        judged = repo.state(repo.judge_args("good"))
        self.assertEqual(judged["state"], "SuiteOfAnotherTask")
        self.assertNotIn("certificate", judged)

    def test_no_ending_of_a_job_shows_a_test_name_a_line_of_code_of_a_test_the_canary_or_pytests_output(self):
        """Every way a job can end that this repo can reach: a refused suite, a sealed one, a failed verdict whose
        change prints, a run that could not run, a timed-out one, a pass, a wrong key and an altered vault. What the
        commands print, every open result, and every file left outside the vault folder are searched."""
        repo = Repo(self)
        repo.state(repo.start_args("T-9", out="start-T-9.json"))
        refused = repo.state(repo.seal_args("T-9", out="seal-T-9.json", writing="refused.replies.json"))
        self.assertEqual(refused["state"], "Refused")
        sealed = repo.sealed()
        canary = repo.canary(sealed["suite_sha256"])
        printing = repo.workspace("printing", f"print({PRINTED!r})\n" + BAD)
        not_running = repo.workspace("not-running", GOOD, **{"conftest.py": "def broken(:\n"})
        sleeping = repo.workspace("sleeping", "import time\ntime.sleep(60)\n" + GOOD)
        ends = {
            repo.state(repo.judge_args(printing, max_attempts=10))["state"],
            repo.state(repo.judge_args(not_running, max_attempts=10))["state"],
            repo.state(repo.judge_args(sleeping, max_attempts=10, timeout="5"))["state"],
            repo.state(repo.judge_args("good", max_attempts=10))["state"],
        }
        self.assertEqual(ends, {"Failed", "CouldNotRun", "TimedOut", "Passed"})
        other_private, _ = sealedvault.new_keys()
        repo.env = {**repo.env, "VAULT_PRIVATE_KEY": other_private}
        self.assertEqual(repo.state(repo.judge_args("good", out="wrong-key.json"))["state"], "TaskCannotBeRead")
        repo.env = {**repo.env, "VAULT_PRIVATE_KEY": repo.private_key}
        sealed_file = repo.vault / "sealed" / f"{sealed['suite_sha256']}.json"
        sealed_file.write_bytes(sealed_file.read_bytes() + b" ")
        self.assertEqual(repo.state(repo.judge_args("good", out="altered.json", max_attempts=10))["state"],
                         "SuiteCannotBeOpened")

        searched = [*TEST_NAMES, *CODE_LINES, canary, PRINTED, "tests/test_bank.py"]
        left_outside = [
            path for path in repo.root.rglob("*")
            if path.is_file() and repo.vault not in path.parents and path not in repo.inputs
        ]
        self.assertGreaterEqual(len(left_outside), 9)
        found = [(f"printed by command {number}", text) for number, printed in enumerate(repo.printed)
                 for text in searched if text in printed]
        found += [(str(path.relative_to(repo.root)), text) for path in left_outside for text in searched
                  if text in path.read_text(errors="replace")]
        self.assertEqual(found, [])

    def test_the_vault_folder_holds_no_plain_line_of_a_test_the_canary_the_ticket_or_a_persons_words(self):
        repo = Repo(self)
        sealed = repo.sealed(answers="words.json", writing="words.replies.json")
        self.assertEqual(sealed["unanswered"], [])
        repo.state(repo.start_args("T-8", out="start-T-8.json"))
        self.assertEqual(repo.state(repo.judge_args("bad"))["state"], "Failed")
        canary = repo.canary(sealed["suite_sha256"])
        searched = [line.strip() for line in (SUITE + ZERO_TEST).splitlines() if len(line.strip()) >= 8]
        searched += [canary, WORDS, "zero amount", *(line for line in TICKET.splitlines() if line)]
        files = [path for path in repo.vault.rglob("*") if path.is_file()]
        self.assertGreaterEqual(len(files), 3)
        found = [(path.name, text) for path in files for text in searched if text.encode() in path.read_bytes()]
        self.assertEqual(found, [])

    def test_a_task_id_that_could_leave_the_vault_folder_is_refused_by_each_job_before_anything_is_written(self):
        repo = Repo(self)
        for task in ("../escape", "..", ".hidden", "a/b", "/tmp/x", "T-7\n", "", "T 7"):
            for args in (repo.start_args(task), repo.seal_args(task), repo.judge_args("good", task=task)):
                done = repo.run(args)
                self.assertEqual(done.returncode, 2, (task, args[3], done.stdout, done.stderr[-300:]))
                self.assertNotIn("Traceback", done.stderr)
        self.assertFalse(repo.vault.exists())
        self.assertFalse((repo.root / "escape").exists())
        self.assertFalse(repo.open.exists())

    def test_answers_nobody_gave_seal_nothing(self):
        """A reply that leaves a question out, one with an empty `answered_by`, and one that answers no question at
        all while the writer still tests the example's answer: none of them seals a suite."""
        repo = Repo(self)
        repo.state(repo.start_args())
        replies = {
            "left-out.json": {"answered_by": "made-up-person", "answers": [{"question": "q1", "choice": "q1c2"}]},
            "nobody.json": {"answered_by": "  ", "answers": [{"question": "q1", "choice": "q1c2"},
                                                             {"question": "q2", "no_answer": True}]},
            "none-answered.json": {"answered_by": "made-up-person", "answers": [
                {"question": "q1", "no_answer": True}, {"question": "q2", "no_answer": True}]},
        }
        for name, reply in replies.items():
            (repo.root / name).write_text(json.dumps(reply))
            done = repo.state(repo.seal_args(answers=name, out=name))
            self.assertNotEqual(done["state"], "Sealed", name)
        self.assertFalse((repo.vault / "log.jsonl").exists() and (repo.vault / "log.jsonl").read_text().strip())


if __name__ == "__main__":
    unittest.main()
