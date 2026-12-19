"""Issue #370: once `job-judge` has counted the attempt, it ends with an open result and a signed certificate, never
with a wrong-input exit and nothing written. Prepared replies in place of the model, the real Lean, `--runner local`.
Nothing here is a result."""

import contextlib
import io
import json
import os
import secrets
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from blamingo_auditor import cli, jobs
from blamingo_auditor.vault import tree_listing
from tests import test_jobs, test_proofs_in_judge
from tests.test_jobs import SIGNING_KEY, VAULT_KEY
from tests.test_proofs_in_judge import TRANSFER_TRANSLATION, TYPED_GOOD, patch_of

SYSTEM_TEMP_FOLDER = tempfile.gettempdir()


def acting_on_its_own_copy(action: str) -> str:
    """A change that does the task and, under --runner local, runs `action` (indented lines that use `path`) on the
    file of every judge's private copy of its workspace in the temporary folder. A test that judges it calls
    `judge_in_a_temporary_folder_of_its_own` first, so that folder holds only the copy of its own judge.

    No check in the change's code could keep it to its own copy instead: the deliberate edits run the change's code
    with each added condition negated, so a check of a mark in the copy would, negated, act on every other judge's copy
    on the machine (issue #516)."""
    return TYPED_GOOD.replace(
        "    import os\n",
        "    import os\n    import glob\n    import tempfile\n"
        "    for path in glob.glob(tempfile.gettempdir() + '/blamingo-judged-*/workspace/bank.py'):\n" + action,
    )


def judge_in_a_temporary_folder_of_its_own(test: test_jobs.JobsTest) -> None:
    """Make the temporary folder of the test's process, and of every process it starts, a folder of the test's own,
    so the judge's private copies are made there and a change acting on its copy finds no other test's."""
    folder = test.root / "temporary"
    folder.mkdir()
    for patched in (mock.patch.object(tempfile, "tempdir", str(folder)),
                    mock.patch.dict(os.environ, {"TMPDIR": str(folder)})):
        patched.start()
        test.addCleanup(patched.stop)


# Makes the copy's file unreadable.
HIDES_THE_COPY = acting_on_its_own_copy("        os.chmod(path, 0)\n")
# Makes the copy's folder unreadable.
HIDES_THE_FOLDER = acting_on_its_own_copy("        os.chmod(os.path.dirname(path), 0)\n")
# Adds a line to the copy's file, which is read only, so it stays Python and the proofs still read the function and call
# the model.
REWRITES_THE_COPY = acting_on_its_own_copy(
    "        os.chmod(path, 0o600)\n"
    "        with open(path, 'a') as rewritten:\n            rewritten.write('\\n# rewritten\\n')\n"
)


class JudgeAfterTheCount(test_proofs_in_judge.ProofsInTheJobs):
    def setUp(self):
        super().setUp()
        judge_in_a_temporary_folder_of_its_own(self)

    def assert_model_failed_and_the_verdict_stands(self, status: int, judged: dict) -> None:
        self.assertEqual((status, judged["state"], judged["verdict"]), (0, "Passed", "Passed"), judged)
        self.assertEqual((judged["proofs_state"], judged["proofs"], judged["proofs_spend_usd"]), ("ModelFailed", [], 0))
        self.assertEqual((judged["attempts_used"], judged["attempts_left"]), (1, 2))
        self.assertEqual((judged["certificate"]["verdict"], judged["certificate"]["proofs"]), ("Passed", []))
        certificate_file = self.write("judged.certificate.json", json.dumps(judged["certificate"]))
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            verified = cli.main(["verify", "--certificate", str(certificate_file),
                                 "--public-key", str(self.root / "signing.public.pem")])
        self.assertEqual((verified, json.loads(printed.getvalue())["state"]), (0, "Valid"))

    def test_proof_replies_that_run_out_end_as_model_failed_with_the_verdict_standing(self):
        self.sealed_with("T-1", "rules.replies.json")
        self.write("too-few.replies.json", json.dumps({"translate": [TRANSFER_TRANSLATION]}))

        status, judged = self.judged_with("T-1", "good", "--replies", self.root / "too-few.replies.json")

        self.assert_model_failed_and_the_verdict_stands(status, judged)

    def test_no_proof_reply_at_all_ends_as_model_failed_with_the_verdict_standing(self):
        self.sealed_with("T-2", "rules.replies.json")

        status, judged = self.judged_with("T-2", "good", "--replies", self.root / "no-call.replies.json")

        self.assert_model_failed_and_the_verdict_stands(status, judged)

    def test_an_open_result_that_cannot_be_written_is_a_wrong_input_before_the_attempt_is_counted(self):
        self.sealed_with("T-3", "rules.replies.json")
        not_a_folder = self.write("not-a-folder", "")

        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()), \
                self.assertRaises(SystemExit) as stopped:
            cli.main([str(argument) for argument in (
                "job-judge", "--task", "T-3", "--workspace", self.root / "good",
                "--base-workspace", self.root / "base", "--repo", "made/up", "--base", "made-up-base",
                "--head", "made-up-good", "--change", self.root / "good.patch", "--agent", "made-up-agent",
                "--model", "made-up-model", "--vault", self.vault, "--private-key-env", VAULT_KEY,
                "--signing-key-env", SIGNING_KEY, "--max-attempts", 3, "--at", "2026-12-03T11:00:00Z",
                "--runner", "local", "--timeout", 300, "--replies", self.root / "proofs.replies.json",
                "--out", not_a_folder / "judge.json",
            )])
        self.assertEqual(stopped.exception.code, 2)

        status, judged = self.judged_with("T-3", "good", "--replies", self.root / "proofs.replies.json")
        self.assertEqual((status, judged["state"], judged["attempts_used"]), (0, "Passed", 1), judged)

    def test_a_copy_the_change_made_unreadable_is_a_workspace_changed_during_the_run(self):
        self.write("hides/bank.py", HIDES_THE_COPY)
        self.write("hides.patch", patch_of(HIDES_THE_COPY))
        self.sealed_with("T-4", "rules.replies.json")

        status, judged = self.judged_with("T-4", "hides", "--replies", self.root / "proofs.replies.json")

        self.assertEqual((status, judged), (1, {"state": "WorkspaceChangedDuringRun", "task": "T-4",
                                                "head_commit": "made-up-hides", "attempts_used": 1,
                                                "attempts_left": 2, "spend_usd": 0}))


    def test_every_ending_of_the_judge_names_the_head_commit_it_was_given(self):
        status, not_started = self.judged_with("T-5", "good", "--replies", self.root / "proofs.replies.json")
        self.sealed_with("T-5", "rules.replies.json")
        endings = [self.judged_with("T-5", change, "--replies", self.root / "proofs.replies.json")[1]
                   for change in ("bad", "good", "good", "good")]

        self.assertEqual(
            [(judged["state"], judged["head_commit"]) for judged in [not_started, *endings]],
            [("TaskNotStarted", "made-up-good"), ("Failed", "made-up-bad"), ("Passed", "made-up-good"),
             ("Passed", "made-up-good"), ("NoAttemptLeft", "made-up-good")],
        )
        self.assertEqual(endings[1]["certificate"]["head_commit"], endings[1]["head_commit"])


    def test_a_copy_folder_the_change_made_unreadable_is_a_workspace_changed_during_the_run(self):
        self.write("hidesdir/bank.py", HIDES_THE_FOLDER)
        self.write("hidesdir.patch", patch_of(HIDES_THE_FOLDER))
        self.sealed_with("T-6", "rules.replies.json")

        status, judged = self.judged_with("T-6", "hidesdir", "--replies", self.root / "proofs.replies.json")

        self.assertEqual((status, judged), (1, {"state": "WorkspaceChangedDuringRun", "task": "T-6",
                                                "head_commit": "made-up-hidesdir", "attempts_used": 1,
                                                "attempts_left": 2, "spend_usd": 0}))

    def test_a_change_acting_on_its_own_copy_leaves_alone_the_copy_of_a_judge_of_another_test(self):
        # Issue #516: where a judge of a test running at the same time, in another process, has its copy. The change
        # writes a word of this test only, since a change of a branch without the fix, run beside, may write there too.
        other = tempfile.TemporaryDirectory(prefix="blamingo-judged-", dir=SYSTEM_TEMP_FOLDER)
        self.addCleanup(other.cleanup)
        others_file = Path(other.name) / "workspace" / "bank.py"
        others_file.parent.mkdir()
        others_file.write_text(TYPED_GOOD)
        word = f"rewritten-by-{secrets.token_hex(16)}"
        rewrites = acting_on_its_own_copy(
            f"        os.chmod(path, 0o600)\n        with open(path, 'a') as rewritten:\n"
            f"            rewritten.write('\\n# {word}\\n')\n"
        )
        self.write("rewrites/bank.py", rewrites)
        self.write("rewrites.patch", patch_of(rewrites))
        self.sealed_with("T-7", "rules.replies.json")

        status, judged = self.judged_with("T-7", "rewrites", "--replies", self.root / "proofs.replies.json")

        self.assertEqual((status, judged["state"]), (1, "WorkspaceChangedDuringRun"), judged)
        self.assertNotIn(word, others_file.read_text())


    # Issue #648: the job's log says how a private copy differed, so a judge that ends so can be explained, and names
    # no path, since the log is not for the sealed tests or what a change did.
    def how_the_copies_differed(self) -> list[str]:
        lines = [line for text in self.open_texts for line in text.splitlines() if "after the run" in line]
        self.assertNotIn("bank", "".join(lines))
        return lines

    def test_the_log_says_a_file_of_the_copy_changed(self):
        self.write("rewrites/bank.py", REWRITES_THE_COPY)
        self.write("rewrites.patch", patch_of(REWRITES_THE_COPY))
        self.sealed_with("T-8", "rules.replies.json")

        status, judged = self.judged_with("T-8", "rewrites", "--replies", self.root / "proofs.replies.json")

        self.assertEqual((status, judged["state"]), (1, "WorkspaceChangedDuringRun"), judged)
        self.assertEqual(self.how_the_copies_differed(),
                         ["judge: the copy of the change differs after the run: a file was changed"])

    def test_the_log_says_the_copy_could_not_be_read_and_the_error(self):
        self.write("hides/bank.py", HIDES_THE_COPY)
        self.write("hides.patch", patch_of(HIDES_THE_COPY))
        self.sealed_with("T-9", "rules.replies.json")

        status, judged = self.judged_with("T-9", "hides", "--replies", self.root / "proofs.replies.json")

        self.assertEqual((status, judged["state"]), (1, "WorkspaceChangedDuringRun"), judged)
        self.assertEqual(self.how_the_copies_differed(),
                         ["judge: the copy of the change differs after the run: it could not be read (EACCES, errno 13)"])

    def test_a_good_change_logs_no_difference(self):
        self.sealed_with("T-10", "rules.replies.json")

        status, judged = self.judged_with("T-10", "good", "--replies", self.root / "proofs.replies.json")

        self.assertEqual((status, judged["state"]), (0, "Passed"), judged)
        self.assertEqual(self.how_the_copies_differed(), [])


class HowACopyDiffers(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.copy = Path(scratch.name) / "copy"
        (self.copy / "pkg").mkdir(parents=True)
        (self.copy / "pkg" / "kept.py").write_text("1\n")
        (self.copy / "gone.py").write_text("2\n")
        (self.copy / "link").symlink_to("pkg/kept.py")
        self.before = tree_listing(self.copy)

    def test_a_copy_left_as_it_was_does_not_differ(self):
        self.assertEqual(jobs.how_copy_differs(self.copy, self.before), [])

    def test_each_kind_of_difference_is_told_once_and_names_no_path(self):
        (self.copy / "new1.py").write_text("3\n")
        (self.copy / "new2.py").write_text("3\n")
        (self.copy / "gone.py").unlink()
        (self.copy / "pkg" / "kept.py").write_text("4\n")

        self.assertEqual(jobs.how_copy_differs(self.copy, self.before),
                         ["a file was added", "a file was removed", "a file was changed"])

    def test_a_link_made_to_point_elsewhere_or_made_a_file_is_changed(self):
        for made in (lambda: (self.copy / "link").symlink_to("gone.py"), lambda: (self.copy / "link").write_text("5\n")):
            (self.copy / "link").unlink()
            made()
            self.assertEqual(jobs.how_copy_differs(self.copy, self.before), ["a file was changed"])

    def test_a_copy_that_is_gone_differs(self):
        shutil.rmtree(self.copy)

        self.assertEqual(jobs.how_copy_differs(self.copy, self.before),
                         ["it could not be read (NotADirectoryError, errno None)"])


# The tests of ProofsInTheJobs run in their own file, and are not to run a second time from this one.
for inherited in [name for name in dir(JudgeAfterTheCount) if name.startswith("test_")
                  and name not in vars(JudgeAfterTheCount)]:
    setattr(JudgeAfterTheCount, inherited, None)


if __name__ == "__main__":
    unittest.main()
