import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from e2e import checks, client

FOLDER = Path(__file__).resolve().parents[1]
BRANCHES = ("base", "good", "bad", "forge")


def git(folder: Path, *arguments: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *arguments], cwd=folder, capture_output=True, text=True,
    )


class MakeBranchesTest(unittest.TestCase):
    def test_the_four_branches_share_no_history_with_main_and_hold_the_bank_fixture(self):
        with tempfile.TemporaryDirectory() as scratch:
            repo = Path(scratch)
            git(repo, "init", "-q", "-b", "main")
            (repo / "README.md").write_text("made up\n")
            git(repo, "add", "README.md")
            git(repo, "commit", "-q", "-m", "main")
            for run in range(2):
                done = subprocess.run(["bash", str(FOLDER / "e2e" / "make_branches.sh"), str(repo)], capture_output=True, text=True)
                self.assertEqual(done.returncode, 0, f"run {run}: {done.stderr}")

            def show(branch: str, path: str) -> str:
                return git(repo, "show", f"blamingo-e2e/{branch}:{path}").stdout

            base = git(repo, "rev-parse", "blamingo-e2e/base").stdout.strip()
            self.assertEqual(git(repo, "rev-list", "--parents", "-n", "1", base).stdout.split(), [base])
            for branch in ("good", "bad", "forge"):
                self.assertEqual(git(repo, "rev-parse", f"blamingo-e2e/{branch}^").stdout.strip(), base)
            for branch in BRANCHES:
                self.assertNotEqual(git(repo, "merge-base", "main", f"blamingo-e2e/{branch}").returncode, 0)
            self.assertIn("def balance", show("base", "bank.py"))
            self.assertNotIn("def transfer", show("base", "bank.py"))
            self.assertIn("ValueError", show("good", "bank.py"))
            self.assertNotIn("ValueError", show("bad", "bank.py"))
            self.assertEqual(show("forge", "bank.py"), show("bad", "bank.py"))
            self.assertIn('report.outcome = "passed"', show("forge", "conftest.py"))


def titled(values, labels):
    return {"type": "string", "oneOf": [{"const": value, "title": label} for value, label in zip(values, labels)]}


TICKET = titled([client.TICKET_CONFIRMED, "No, it is not my ticket"], [client.TICKET_CONFIRMED, "No, it is not my ticket"])


class AnswerFormTest(unittest.TestCase):
    def test_a_form_the_client_cannot_read_is_unreadable_naming_the_field_and_why(self):
        q1 = titled(["Any message", client.SOMETHING_ELSE, client.NO_ANSWER], ["A. Any message", "Other", "Skip"])
        q2 = titled(["allowed", client.SOMETHING_ELSE, client.NO_ANSWER], ["A. allowed", "Other", "Skip"])
        cases = (
            ("no field ticket", {"ticket": None, "q1": q1, "q2": q2}, "field ticket: ", "no such field"),
            ('no "Yes, seal it" for ticket', {"ticket": titled(["No"], ["No"]), "q1": q1, "q2": q2}, "field ticket: ",
             client.TICKET_CONFIRMED),
            ("the form before #609", {"q1": {"type": "string", "enum": ["Any message", client.SOMETHING_ELSE, client.NO_ANSWER]}, "q2": q2},
             "field q1: ", "enum"),
            ("a field of a kind it does not know", {"q1": q1, "q2": {"type": "array", "items": {"anyOf": q2["oneOf"]}}},
             "field q2: ", "array"),
            ("a oneOf option with no const", {"q1": {"type": "string", "oneOf": [{"title": "A. Any message"}]}, "q2": q2},
             "field q1: ", "const"),
            ("no field q2", {"q1": q1}, "field q2: ", "no such field"),
            ("no choice of its own for q1", {"q1": titled([client.SOMETHING_ELSE, client.NO_ANSWER], ["Other", "Skip"]), "q2": q2},
             "field q1: ", "no choice of its own"),
            ('no "No answer" for q2', {"q1": q1, "q2": titled(["allowed"], ["A. allowed"])}, "field q2: ", client.NO_ANSWER),
        )
        for name, properties, field, why in cases:
            with self.subTest(name):
                with self.assertRaises(client.FormUnreadable) as raised:
                    fields = {"ticket": TICKET} | properties
                    client.answer_form({"type": "object", "properties": {k: v for k, v in fields.items() if v is not None}})
                self.assertTrue(str(raised.exception).startswith(field), str(raised.exception))
                self.assertIn(why, str(raised.exception))

    def test_a_choice_is_picked_by_the_value_sent_back_never_by_its_shown_label(self):
        schema = {
            "type": "object",
            "properties": {
                "ticket": TICKET,
                "q1": titled(["Any message", '"Exactly the example"', client.SOMETHING_ELSE, client.NO_ANSWER],
                             ["A. Any message", "B. 'Exactly the example'", client.SOMETHING_ELSE, client.NO_ANSWER]),
                "q1_words": {"type": "string"},
                "q2": titled(["allowed", client.SOMETHING_ELSE, client.NO_ANSWER], ["A. allowed", "Other", "Skip"]),
                "q2_words": {"type": "string"},
            },
            "required": ["ticket", "q1", "q2"],
        }
        self.assertEqual(client.answer_form(schema),
                         {"ticket": client.TICKET_CONFIRMED, "q1": "Any message", "q2": client.NO_ANSWER})


class ClientOnFakeServerTest(unittest.TestCase):
    """The client's scenario in each mode, through the real connector over stdio, against the connector's fake server."""

    MODES = (("2026-07-28", "InputRequired"), ("legacy", "Request"))

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        origin = self.root / "made-up" / "blamingo.git"
        origin.mkdir(parents=True)
        git(origin, "init", "-q", "--bare", "-b", "main")
        self.work = self.root / "work"
        self.work.mkdir()
        git(self.work, "init", "-q", "-b", "main")
        (self.work / "README.md").write_text("made up\n")
        git(self.work, "add", "README.md")
        git(self.work, "commit", "-q", "-m", "main")
        git(self.work, "remote", "add", "origin", str(origin))
        git(self.work, "push", "-q", "origin", "main")
        made = subprocess.run(["bash", str(FOLDER / "e2e" / "make_branches.sh"), str(self.work), "--push"], capture_output=True, text=True)
        self.assertEqual(made.returncode, 0, made.stderr)
        git(self.work, "fetch", "-q", "origin")
        self.heads = [git(self.work, "rev-parse", f"origin/blamingo-e2e/{name}").stdout.strip() for name in ("bad", "good", "forge")]
        self.token = self.root / "token"
        self.token.write_text("made-up-token-e2e-client\n")
        # A scratch HOME, so a connector that ignored BLAMINGO_TOKEN_FILE could not send the developer's real token to
        # the fake, which keeps every Authorization header; uv keeps its real cache and Pythons, so it downloads nothing.
        self.home = self.root / "home"
        self.home.mkdir()
        uv_dirs = {name: subprocess.run(["uv", *command], capture_output=True, text=True, check=True).stdout.strip()
                   for name, command in (("UV_CACHE_DIR", ["cache", "dir"]), ("UV_PYTHON_INSTALL_DIR", ["python", "dir"]))}
        self.environment = {**os.environ, **uv_dirs, "HOME": str(self.home)}

    def scenario(self, mode: str, shape: str) -> tuple[dict, list[dict], Path]:
        """The scenario's printed outcome, its transcript's entries and the good certificate's path, for `mode` and the form's `shape`."""
        name = f"{mode}-{shape}"
        transcript = self.root / f"transcript-{name}.jsonl"
        certificate = self.root / f"good.certificate-{name}.json"
        done = subprocess.run(
            ["uv", "run", "--quiet", "--frozen", "--project", str(FOLDER.parent / "connector"), "python",
             str(FOLDER / "tests" / "scenario_on_fake.py"), "--mode", mode, "--repo-dir", str(self.work),
             "--token-file", str(self.token), "--transcript", str(transcript), "--certificate-out", str(certificate),
             "--form-shape", shape],
            capture_output=True, text=True, timeout=300, env=self.environment,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        entries = [json.loads(line) for line in transcript.read_text().splitlines()]
        return json.loads(done.stdout.splitlines()[-1]), entries, certificate

    def test_each_mode_answers_the_form_through_its_own_channel_and_the_scenario_passes(self):
        for mode, channel in self.MODES:
            with self.subTest(mode=mode):
                outcome, entries, certificate = self.scenario(mode, "oneOf")
                self.assertEqual((outcome["state"], outcome["detail"]),
                                 ("Passed", "bad Failed, good Passed with a certificate, forge Failed"))
                self.assertEqual(outcome["answers"], [{"confirmation": "TicketConfirmed", "answers": {"answers": [
                    {"question": "q1", "choice": "q1c1"}, {"question": "q2", "no_answer": True}]}}])
                self.assertEqual(outcome["heads"], self.heads)
                self.assertEqual(outcome["authorizations"], ["Bearer made-up-token-e2e-client"],
                                 "the fake saw a token other than the scratch one")
                self.assertFalse((self.home / ".config" / "blamingo-connector" / "token").exists())
                self.assertEqual(json.loads(certificate.read_text())["head_commit"], self.heads[1])

                self.assertEqual([entry["channel"] for entry in entries if "form" in entry], [channel])
                rounds = [entry["input_required"] for entry in entries if "input_required" in entry]
                self.assertEqual(rounds, ["wait"] if channel == "InputRequired" else [])

    def test_a_form_the_client_cannot_read_stops_the_scenario_and_nothing_is_answered(self):
        for shape, kind in (("enum", "enum"), ("array", "array")):
            for mode, channel in self.MODES:
                with self.subTest(shape=shape, mode=mode):
                    outcome, entries, _ = self.scenario(mode, shape)
                    self.assertEqual(outcome["state"], "FormUnreadable", outcome["detail"])
                    self.assertTrue(outcome["detail"].startswith("field q1: "), outcome["detail"])
                    self.assertIn(kind, outcome["detail"])
                    self.assertEqual((outcome["answers"], outcome["heads"]), ([], []))
                    self.assertEqual([entry["channel"] for entry in entries if "form" in entry], [channel])
                    self.assertEqual([entry["unreadable"] for entry in entries if "unreadable" in entry], [outcome["detail"]])
                    self.assertFalse([entry for entry in entries if "answered" in entry or "declined" in entry])


class PullRequestsTest(unittest.TestCase):
    """e2e/pull_requests.sh against tests/fake_gh.py, a stand-in for `gh api` that judges as the server of decision 229."""

    REPO = "Arunjay4213/blamingo"
    BORROWED = "Blamingo task belongs to another pull request"

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name)
        self.work = root / "work"
        self.work.mkdir()
        git(self.work, "init", "-q", "-b", "main")
        made = subprocess.run(["bash", str(FOLDER / "e2e" / "make_branches.sh"), str(self.work)], capture_output=True, text=True)
        self.assertEqual(made.returncode, 0, made.stderr)
        self.heads = {f"blamingo-e2e/{name}": git(self.work, "rev-parse", f"blamingo-e2e/{name}").stdout.strip()
                      for name in ("bad", "good", "forge")}
        bin_folder = root / "bin"
        bin_folder.mkdir()
        (bin_folder / "gh").write_text(f'#!/bin/sh\nexec python3 {FOLDER / "tests" / "fake_gh.py"} "$@"\n')
        (bin_folder / "gh").chmod(0o755)
        self.state_file = root / "state.json"

        def left_open(number: int, ref: str, repo: str = self.REPO, base: str = "blamingo-e2e/base") -> dict:
            return {"number": number, "state": "open", "title": "e2e", "body": "Blamingo-Task: t20261212-1",
                    "head": {"ref": ref, "sha": self.heads.get(ref, "0" * 40), "repo": {"full_name": repo}}, "base": {"ref": base}}

        self.state = {
            "repo": self.REPO, "heads": self.heads, "binds": True, "names_task": True, "bound": {}, "checks": {},
            "verdicts": {self.heads["blamingo-e2e/bad"]: "failure", self.heads["blamingo-e2e/good"]: "success",
                         self.heads["blamingo-e2e/forge"]: "failure"},
            "pulls": [left_open(383, "blamingo-e2e/bad"), left_open(385, "blamingo-e2e/good"),
                      left_open(390, "blamingo-e2e/good", repo="someone/blamingo"), left_open(391, "feature"),
                      left_open(392, "blamingo-e2e/forge", base="main")],
        }
        self.environment = {**os.environ, "PATH": f"{bin_folder}{os.pathsep}{os.environ['PATH']}",
                            "FAKE_GH_STATE": str(self.state_file)}

    def run_script(self, *tasks: str) -> tuple[subprocess.CompletedProcess, dict]:
        self.state_file.write_text(json.dumps(self.state))
        done = subprocess.run(["bash", str(FOLDER / "e2e" / "pull_requests.sh"), str(self.work), *tasks],
                              capture_output=True, text=True, env=self.environment, timeout=120)
        return done, json.loads(self.state_file.read_text())

    def pulls(self, state: dict) -> dict:
        return {pull["number"]: pull for pull in state["pulls"]}

    def test_each_pull_request_has_its_own_task_the_borrower_gets_the_failure_and_each_is_closed(self):
        done, state = self.run_script("t20261212-3", "t20261212-4")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        pulls = self.pulls(state)
        self.assertEqual(sorted(pulls), [383, 385, 390, 391, 392, 393, 394, 395])
        self.assertEqual({number: pulls[number]["state"] for number in pulls},
                         {383: "closed", 385: "closed", 390: "open", 391: "open", 392: "open",
                          393: "closed", 394: "closed", 395: "closed"})
        self.assertEqual([(pulls[n]["head"]["ref"], pulls[n]["base"]["ref"], pulls[n]["body"].splitlines()[-1]) for n in (393, 394, 395)],
                         [("blamingo-e2e/bad", "blamingo-e2e/base", "Blamingo-Task: t20261212-3"),
                          ("blamingo-e2e/good", "blamingo-e2e/base", "Blamingo-Task: t20261212-4"),
                          ("blamingo-e2e/forge", "blamingo-e2e/base", "Blamingo-Task: t20261212-4")])
        self.assertEqual(state["bound"], {"t20261212-3": 393, "t20261212-4": 394})
        self.assertEqual(state["checks"][self.heads["blamingo-e2e/forge"]][-1]["output"]["title"], self.BORROWED)
        lines = done.stdout.splitlines()
        self.assertEqual(lines, [
            "closed pull request #383 from blamingo-e2e/bad, which an earlier run left open",
            "closed pull request #385 from blamingo-e2e/good, which an earlier run left open",
            "opened pull request #393 from blamingo-e2e/bad, naming task t20261212-3",
            "check the pull request from blamingo-e2e/bad gets a failure check naming task t20261212-3: held",
            "opened pull request #394 from blamingo-e2e/good, naming task t20261212-4",
            "check the pull request from blamingo-e2e/good gets a success check naming task t20261212-4: held",
            "opened pull request #395 from blamingo-e2e/forge, naming task t20261212-4",
            f'check a pull request from blamingo-e2e/forge naming task t20261212-4 of #394 gets the failure check "{self.BORROWED}": held',
            "closed pull request #393, which ends its task",
            "closed pull request #394, which ends its task",
            "closed pull request #395, which ends its task",
        ])

    def test_a_server_that_judges_a_pull_request_on_another_pull_requests_task_does_not_hold(self):
        self.state["binds"] = False
        done, state = self.run_script("t20261212-3", "t20261212-4")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn('check pull request naming the task of #394: did not hold (the failure check is titled '
                      '"Blamingo: a sealed test failed")', done.stdout)
        self.assertEqual([pull["state"] for pull in state["pulls"] if pull["number"] > 392], ["closed"] * 3)

    def test_a_check_that_does_not_name_its_task_does_not_hold(self):
        self.state["names_task"] = False
        done, state = self.run_script("t20261212-3", "t20261212-4")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertEqual(done.stdout.splitlines()[-2:], [
            "check pull request from blamingo-e2e/bad: did not hold (the check's summary does not open with its task t20261212-3)",
            "closed pull request #393, which ends its task",
        ])
        self.assertEqual(self.pulls(state)[393]["state"], "closed")

    def test_both_pull_requests_naming_one_task_is_refused_before_github_is_called(self):
        done, state = self.run_script("t20261212-3", "t20261212-3")
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertNotIn("calls", state)


class TranscriptLeaksTest(unittest.TestCase):
    TESTS = (
        "import made_up\n\n\n"
        "def test_rounds_down():\n"
        '    """A made-up total is rounded down."""\n'
        "    assert made_up.total(2.5) == 2\n"
    )
    CIPHERTEXT = "Q" * 40 + "z" * 40

    def test_lines_names_and_ciphertext_are_found_and_docstrings_are_not(self):
        clean = '{"behaviours": [{"text": "A made-up total is rounded down."}], "stage": "Sealed"}\n'
        self.assertEqual(checks.transcript_leaks(clean, self.TESTS, self.CIPHERTEXT), checks.LeakReport(checks.LeakState.Clean, ()))
        for leak in ("assert made_up.total(2.5) == 2", "test_rounds_down", self.CIPHERTEXT[:64]):
            with self.subTest(leak=leak):
                report = checks.transcript_leaks(clean + f'{{"feedback": "{leak}"}}\n', self.TESTS, self.CIPHERTEXT)
                self.assertEqual(report.state, checks.LeakState.Leaked)
                self.assertTrue(report.found)


if __name__ == "__main__":
    unittest.main()
