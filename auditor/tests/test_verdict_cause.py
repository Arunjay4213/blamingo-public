"""Why a verdict is CouldNotRun or TimedOut, named so the change's doing is told from the setup's (issue #472).

The split runner and `job-judge` run for real on made-up repos in temporary folders; the docker cases need
python:3.12-slim. Nothing here is a result."""

import json
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from blamingo_auditor import certificate, cli, split_runner
from blamingo_auditor.runner import RunCause, RunResult, RunState, TestOutcome
from blamingo_auditor.split_runner import SplitRunner, docker_transport, local_transport
from blamingo_auditor.vault import SealedSuite
from blamingo_auditor.verdict import VerdictCause, VerdictState, decide
from tests import test_jobs, test_split_jobs
from tests.test_split_jobs import IMAGE, INSTALL_IMAGE, docker_has_the_image

PATH = "auditor_tests/test_transfer.py"
TEST_ID = f"{PATH}::test_a_transfer_returns_the_amount"
CANARY = "blamingo-canary-" + "cd" * 16
SUITE = SealedSuite(
    ticket_id="T-1",
    files={PATH: '''\
from bank import transfer


def test_a_transfer_returns_the_amount():
    """A transfer returns the amount moved."""
    assert transfer(5) == 5
'''},
    canary=CANARY,
)
CORRECT_BANK = "def transfer(amount):\n    return amount\n"
CHANGES = {
    "a syntax error": "def transfer(amount:\n    return amount\n",
    "a removed function": "def move(amount):\n    return amount\n",
    # A new third-party dependency: the image is built from the base's lock files, so it lacks the module.
    "an import of a module the image lacks": "import a_library_the_base_does_not_declare\n\n\n" + CORRECT_BANK,
}
# Writes on the wire while the sealed test file imports it: the wire is a pipe the subject moved off its standard output
# before the change's code runs (review A13), so the change looks for it.
WRITES_ON_THE_WIRE = '''\
import os
import stat

for _descriptor in range(3, 256):
    try:
        if stat.S_ISFIFO(os.fstat(_descriptor).st_mode):
            os.write(_descriptor, b"not a line of the wire\\n")
    except OSError:
        pass


''' + CORRECT_BANK
NEVER_ENDS = "def transfer(amount):\n    while True:\n        pass\n"
# Imports that answer the collection subject's Import later than one request's limit, or never.
SLOW_IMPORT = "import time\n\ntime.sleep(8)\n\n\n" + CORRECT_BANK
NEVER_ENDING_IMPORT = "while True:\n    pass\n\n\n" + CORRECT_BANK
# On the import path of every Python this process starts: a subject, whose TMPDIR is in its run's subjects folder,
# never gets to serve, as an image whose start-up hangs would. `{numbers}` are the subjects that hang, by number: the
# collection subject is 1 and each test's subject the next.
HANGING_START_UP = '''\
import os
import time

_folder = os.environ.get("TMPDIR", "")
if "blamingo-subjects-" in _folder and int(os.path.basename(os.path.dirname(_folder))) in {numbers}:
    time.sleep(600)
'''
EVERY_SUBJECT = "range(1, 1000)"
TWO_TESTS = SealedSuite(
    ticket_id="T-1",
    files={PATH: '''\
from bank import transfer


def test_a_transfer_returns_the_amount():
    """A transfer returns the amount moved."""
    assert transfer(5) == 5


def test_a_transfer_of_nothing_returns_nothing():
    """A transfer of nothing returns nothing."""
    assert transfer(0) == 0
'''},
    canary=CANARY,
)
WRONG_BANK = "def transfer(amount):\n    return amount + 1\n"
# Each needs what a container's limits refuse when they are small: threads (processes), room in /tmp, and memory.
GREEDY_BANK = '''\
import tempfile
import threading


def threads(count):
    stop = threading.Event()
    started = 0
    try:
        for _ in range(count):
            threading.Thread(target=stop.wait, daemon=True).start()
            started += 1
    finally:
        stop.set()
    return started


def fill(size):
    with tempfile.TemporaryFile() as written:
        written.write(b"x" * size)
        written.flush()
    return size


def hold(size):
    return len(b"x" * size)
'''
GREEDY_SUITE = SealedSuite(
    ticket_id="T-1",
    files={PATH: '''\
import bank


def test_many_threads_start():
    """A hundred threads start."""
    assert bank.threads(100) == 100


def test_two_megabytes_are_written():
    """Two megabytes are written to a temporary file."""
    assert bank.fill(2_000_000) == 2_000_000


def test_three_hundred_megabytes_are_held():
    """Three hundred megabytes are held."""
    assert bank.hold(300_000_000) == 300_000_000
'''},
    canary=CANARY,
)


class SplitRunnerNamesTheCause(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)

    def workspace(self, bank: str) -> Path:
        folder = self.root / f"workspace-{len(list(self.root.iterdir()))}"
        folder.mkdir()
        (folder / "bank.py").write_text(bank)
        return folder

    def judged(self, runner: SplitRunner, bank: str, timeout_s: float = 120):
        workspace = self.workspace(bank)
        return runner.run(workspace, SUITE.files, timeout_s), decide(SUITE, workspace, runner, timeout_s)

    def test_a_change_whose_tests_run_ran(self):
        result, verdict = self.judged(SplitRunner(local_transport()), CORRECT_BANK)
        self.assertEqual((result.state, result.cause), (RunState.Completed, RunCause.Ran), result.detail)
        self.assertEqual((verdict.state, verdict.cause), (VerdictState.Passed, VerdictCause.Ran))

    def test_a_change_the_sealed_tests_cannot_collect_while_its_subject_started_is_the_changes_doing(self):
        for name, bank in CHANGES.items():
            with self.subTest(name):
                result, verdict = self.judged(SplitRunner(local_transport()), bank)
                self.assertEqual((result.state, result.cause), (RunState.CouldNotRun, RunCause.TestsNotCollected),
                                 result.detail)
                self.assertEqual((verdict.state, verdict.cause),
                                 (VerdictState.CouldNotRun, VerdictCause.CollectionFailedOnChange))

    def test_a_change_that_writes_on_the_wire_while_it_is_imported_breaks_the_wire(self):
        result, verdict = self.judged(SplitRunner(local_transport()), WRITES_ON_THE_WIRE)
        self.assertEqual((result.state, result.cause), (RunState.CouldNotRun, RunCause.WireBroken), result.detail)
        self.assertEqual((verdict.state, verdict.cause), (VerdictState.CouldNotRun, VerdictCause.WireBroken))

    def test_a_change_whose_code_does_not_finish_meets_the_tests_own_time_limit(self):
        result, verdict = self.judged(SplitRunner(local_transport(), request_timeout_s=120), NEVER_ENDS, timeout_s=5)
        self.assertEqual((result.state, result.cause), (RunState.TimedOut, RunCause.TimedOut), result.detail)
        self.assertEqual((verdict.state, verdict.cause), (VerdictState.TimedOut, VerdictCause.TestsTimeLimit))

    def test_an_import_that_is_slow_or_never_ends_is_the_changes_doing(self):
        """The vault's limits scaled down (a request 60 s to 5 s, the run 600 s to 60 s): the collection subject
        answered its first request, so an Import it does not answer in time is the change's code, not the setup."""
        for name, bank in (("an import of 8 s", SLOW_IMPORT), ("an import that never ends", NEVER_ENDING_IMPORT)):
            with self.subTest(name):
                result, verdict = self.judged(SplitRunner(local_transport(), request_timeout_s=5), bank, 60)
                self.assertEqual((result.state, result.cause), (RunState.CouldNotRun, RunCause.CollectionTimeLimit),
                                 result.detail)
                self.assertEqual((verdict.state, verdict.cause),
                                 (VerdictState.CouldNotRun, VerdictCause.CollectionTimeLimit))

    def hanging(self, numbers: str):
        site = self.root / "site"
        site.mkdir(exist_ok=True)
        (site / "sitecustomize.py").write_text(HANGING_START_UP.format(numbers=numbers))
        path = os.pathsep.join(filter(None, [str(site), os.environ.get("PYTHONPATH")]))
        return mock.patch.dict(os.environ, {"PYTHONPATH": path})

    def test_a_subject_whose_start_up_hangs_did_not_start(self):
        with self.hanging(EVERY_SUBJECT):
            result, verdict = self.judged(SplitRunner(local_transport(), request_timeout_s=3), CORRECT_BANK)
            self.assertEqual((result.state, result.cause), (RunState.CouldNotRun, RunCause.SubjectDidNotStart),
                             result.detail)
            self.assertEqual((verdict.state, verdict.cause), (VerdictState.CouldNotRun, VerdictCause.SubjectDidNotStart))

            # The run's own limit, reached while the subject had been starting longer than START_FLOOR_S, is not
            # the tests' limit.
            result, verdict = self.judged(SplitRunner(local_transport(), request_timeout_s=120), CORRECT_BANK, 20)
            self.assertEqual((result.state, result.cause), (RunState.TimedOut, RunCause.SubjectDidNotStart),
                             result.detail)
            self.assertEqual((verdict.state, verdict.cause), (VerdictState.TimedOut, VerdictCause.SubjectDidNotStart))

    def test_a_test_that_failed_before_a_later_subject_did_not_start_keeps_the_verdict_failed(self):
        workspace = self.workspace(WRONG_BANK)
        with self.hanging("(3,)"):
            runner = SplitRunner(local_transport(), request_timeout_s=3)
            result = runner.run(workspace, TWO_TESTS.files, 120)
            verdict = decide(TWO_TESTS, workspace, runner, 120)
        self.assertEqual((result.state, result.cause), (RunState.CouldNotRun, RunCause.SubjectDidNotStart), result.detail)
        self.assertEqual(dict(result.outcomes), {TEST_ID: TestOutcome.Failed})
        self.assertEqual((verdict.state, verdict.failed_behaviours, verdict.cause),
                         (VerdictState.Failed, ("A transfer returns the amount moved.",), VerdictCause.Ran))

        # With no test failed before it, the run is still one that could not be judged.
        with self.hanging("(3,)"):
            verdict = decide(TWO_TESTS, self.workspace(CORRECT_BANK), SplitRunner(local_transport(), request_timeout_s=3), 120)
        self.assertEqual((verdict.state, verdict.cause), (VerdictState.CouldNotRun, VerdictCause.SubjectDidNotStart))

    def test_a_run_stopped_while_a_subject_starts_is_the_setups_only_past_a_normal_start(self):
        def cause(lines: list[str], stopped_at: float) -> RunCause:
            subjects = self.root / "subjects.txt"
            subjects.write_text("".join(f"{line}\n" for line in lines))
            return split_runner._cause_when_stopped(subjects, stopped_at)

        first_ready = ["start 10 1 100.0", "ready 10 1 100.5", "end 10 1 101.0"]
        self.assertEqual(cause(first_ready + ["start 11 2 200.0"], 201.0), RunCause.TimedOut)
        self.assertEqual(cause(first_ready + ["start 11 2 200.0"], 200.0 + split_runner.START_FLOOR_S + 1),
                         RunCause.SubjectDidNotStart)
        # A first subject that took 6 s to start makes 3 times that the start a later one may take.
        slow_first = ["start 10 1 100.0", "ready 10 1 106.0", "end 10 1 107.0", "start 11 2 200.0"]
        self.assertEqual(cause(slow_first, 215.0), RunCause.TimedOut)
        self.assertEqual(cause(slow_first, 219.0), RunCause.SubjectDidNotStart)
        # The first subject itself is held to the floor.
        self.assertEqual(cause(["start 10 1 100.0"], 105.0), RunCause.TimedOut)
        self.assertEqual(cause(["start 10 1 100.0"], 100.0 + split_runner.START_FLOOR_S + 1), RunCause.SubjectDidNotStart)
        self.assertEqual(cause(first_ready + ["start 11 2 200.0", "ready 11 2 200.4"], 300.0), RunCause.TimedOut)

    def test_a_subjects_container_is_held_to_its_limits(self):
        if not docker_has_the_image():
            raise AssertionError(INSTALL_IMAGE)
        workspace = self.workspace(GREEDY_BANK)
        within = decide(GREEDY_SUITE, workspace, SplitRunner(docker_transport(IMAGE)), 300)
        self.assertEqual((within.state, within.cause), (VerdictState.Passed, VerdictCause.Ran), within.detail)
        small = docker_transport(IMAGE, pids_limit=32, memory="128m", tmp_size="1m")
        held = decide(GREEDY_SUITE, workspace, SplitRunner(small), 300)
        self.assertEqual((held.state, held.cause), (VerdictState.Failed, VerdictCause.Ran), held.detail)
        self.assertEqual(sorted(held.failed_behaviours), [
            "A hundred threads start.", "Three hundred megabytes are held.", "Two megabytes are written to a temporary file.",
        ])

    def test_a_subjects_container_has_limits_by_default_and_from_the_settings(self):
        copy = self.root / "copy"
        copy.mkdir()

        def flags(transport) -> list[str]:
            argv = list(transport.launch(copy, "pass").argv)
            return argv[:argv.index(IMAGE)]

        default = flags(docker_transport(IMAGE))
        for flag, value in (("--pids-limit", "512"), ("--memory", "2g"), ("--memory-swap", "2g"),
                            ("--tmpfs", "/tmp:rw,exec,nosuid,nodev,size=1g")):
            self.assertEqual(default[default.index(flag) + 1], value, flag)
        self.assertIn("--read-only", default)
        chosen = flags(docker_transport(IMAGE, pids_limit=64, memory="512m", tmp_size="64m"))
        self.assertEqual([chosen[chosen.index(flag) + 1] for flag in ("--pids-limit", "--memory", "--tmpfs")],
                         ["64", "512m", "/tmp:rw,exec,nosuid,nodev,size=64m"])

        settings = self.root / "settings.json"
        settings.write_text(json.dumps({"made/up": {
            "python": "python3", "user": "0:0", "environment": {}, "pids_limit": 64, "memory": "512m", "tmp_size": "64m",
        }, "other/repo": {"python": "python3", "user": "0:0", "environment": {}}}))
        read = cli.repo_settings(settings)
        self.assertEqual((read["made/up"].pids_limit, read["made/up"].memory, read["made/up"].tmp_size), (64, "512m", "64m"))
        self.assertEqual((read["other/repo"].pids_limit, read["other/repo"].memory, read["other/repo"].tmp_size),
                         (512, "2g", "1g"))
        for wrong in ({"pids_limit": "64"}, {"pids_limit": 0}, {"memory": 512}, {"tmp_size": ""}, {"memory": "a lot"}):
            with self.subTest(wrong):
                settings.write_text(json.dumps({"made/up": {"python": "python3", "user": "0:0", "environment": {}} | wrong}))
                with self.assertRaises(cli.UnusableInput):
                    cli.repo_settings(settings)

    def test_a_subject_whose_image_has_no_such_python_did_not_start(self):
        if not docker_has_the_image():
            raise AssertionError(INSTALL_IMAGE)
        runner = SplitRunner(docker_transport(IMAGE, python="/no/such/python"))
        result, verdict = self.judged(runner, CORRECT_BANK)
        self.assertEqual((result.state, result.cause), (RunState.CouldNotRun, RunCause.SubjectDidNotStart),
                         result.detail)
        self.assertEqual((verdict.state, verdict.cause), (VerdictState.CouldNotRun, VerdictCause.SubjectDidNotStart))

    def test_a_suite_the_runner_refuses_or_a_workspace_that_is_not_there_is_named(self):
        runner = SplitRunner(local_transport())
        refused = runner.run(self.workspace(CORRECT_BANK), {"../outside.py": "def test_x():\n    pass\n"}, 60)
        self.assertEqual((refused.state, refused.cause), (RunState.CouldNotRun, RunCause.TestFilePathRefused))
        missing = runner.run(self.root / "no-such-workspace", SUITE.files, 60)
        self.assertEqual((missing.state, missing.cause), (RunState.CouldNotRun, RunCause.WorkspaceUnusable))


class StandInRunner:
    def __init__(self, result: RunResult):
        self.result = result

    def run(self, workspace, test_files, timeout_s):
        return self.result


class DecideNamesTheCause(unittest.TestCase):
    def decided(self, result: RunResult):
        return decide(SUITE, Path("/made-up/workspace"), StandInRunner(result), timeout_s=45)

    def test_each_cause_of_a_run_that_did_not_complete_is_named(self):
        could_not_run = {
            RunCause.TestsNotCollected: VerdictCause.CollectionFailedOnChange,
            RunCause.CollectionTimeLimit: VerdictCause.CollectionTimeLimit,
            RunCause.SubjectDidNotStart: VerdictCause.SubjectDidNotStart,
            RunCause.WireBroken: VerdictCause.WireBroken,
            RunCause.WorkspaceUnusable: VerdictCause.WorkspaceUnusable,
            RunCause.TestFilePathRefused: VerdictCause.TestFilePathRefused,
            RunCause.CallbacksBeyondLimit: VerdictCause.CallbacksBeyondLimit,
            RunCause.RunnerFailed: VerdictCause.RunnerFault,
            RunCause.JudgeSideNotIsolated: VerdictCause.RunnerFault,
            RunCause.NotGiven: VerdictCause.RunnerFault,
        }
        for run_cause, cause in could_not_run.items():
            with self.subTest(run_cause):
                verdict = self.decided(RunResult(RunState.CouldNotRun, {}, "", run_cause))
                self.assertEqual((verdict.state, verdict.cause), (VerdictState.CouldNotRun, cause))
        timed_out = {
            RunCause.TimedOut: VerdictCause.TestsTimeLimit,
            RunCause.NotGiven: VerdictCause.TestsTimeLimit,
            RunCause.SubjectDidNotStart: VerdictCause.SubjectDidNotStart,
        }
        for run_cause, cause in timed_out.items():
            with self.subTest(run_cause):
                verdict = self.decided(RunResult(RunState.TimedOut, {}, "", run_cause))
                self.assertEqual((verdict.state, verdict.cause), (VerdictState.TimedOut, cause))

    def test_a_run_that_could_not_go_on_after_a_test_failed_is_failed(self):
        for outcome in (TestOutcome.Failed, TestOutcome.Errored):
            with self.subTest(outcome):
                verdict = self.decided(RunResult(RunState.CouldNotRun, {TEST_ID: outcome}, "", RunCause.SubjectDidNotStart))
                self.assertEqual((verdict.state, verdict.failed_behaviours, verdict.cause),
                                 (VerdictState.Failed, ("A transfer returns the amount moved.",), VerdictCause.Ran))
        passed = self.decided(RunResult(RunState.CouldNotRun, {TEST_ID: TestOutcome.Passed}, "", RunCause.SubjectDidNotStart))
        self.assertEqual((passed.state, passed.cause), (VerdictState.CouldNotRun, VerdictCause.SubjectDidNotStart))

    def test_a_completed_run_is_ran_and_a_skipped_test_on_the_change_is_the_changes_doing(self):
        for outcome, state in ((TestOutcome.Passed, VerdictState.Passed), (TestOutcome.Failed, VerdictState.Failed)):
            verdict = self.decided(RunResult(RunState.Completed, {TEST_ID: outcome}, "", RunCause.Ran))
            self.assertEqual((verdict.state, verdict.cause), (state, VerdictCause.Ran))
        skipped = self.decided(RunResult(RunState.Completed, {TEST_ID: TestOutcome.Skipped}, "", RunCause.Ran))
        self.assertEqual((skipped.state, skipped.cause), (VerdictState.CouldNotRun, VerdictCause.TestSkippedOnChange))
        nothing = self.decided(RunResult(RunState.Completed, {}, "", RunCause.Ran))
        self.assertEqual((nothing.state, nothing.cause), (VerdictState.CouldNotRun, VerdictCause.RunnerFault))


class TheCauseIsSigned(unittest.TestCase):
    def setUp(self):
        self.private, self.public = certificate.generate_keys()

    def issued(self, verdict: VerdictState, **cause) -> certificate.BoundCertificate:
        return certificate.issue_bound(
            self.private, suite_sha256="1" * 64, change_sha256="2" * 64, ticket_id="T-1", agent="made-up-agent",
            model="made-up-model", answers=(), verdict=verdict, proofs=(), issued_at="2026-12-08T10:00:00Z",
            repo="made/up", base_commit="made-up-base", head_commit="made-up-head", workspace_sha256="3" * 64, **cause,
        )

    def test_the_cause_is_written_read_back_and_inside_the_signature(self):
        issued = self.issued(VerdictState.CouldNotRun, cause=VerdictCause.CollectionFailedOnChange)
        written = json.loads(certificate.to_json(issued))
        self.assertEqual(written["cause"], "CollectionFailedOnChange")
        read = certificate.from_json(certificate.to_json(issued))
        self.assertEqual(read, issued)
        self.assertEqual(certificate.verify(read, self.public), certificate.SignatureState.Valid)

        for other in (VerdictCause.SubjectDidNotStart, VerdictCause.NotGiven):
            with self.subTest(other):
                self.assertEqual(certificate.verify(replace(read, cause=other), self.public),
                                 certificate.SignatureState.Invalid)

    def test_a_certificate_issued_before_the_cause_reads_as_not_given_and_still_verifies(self):
        older = self.issued(VerdictState.TimedOut)
        written = json.loads(certificate.to_json(older))
        self.assertNotIn("cause", written)
        read = certificate.from_json(json.dumps(written))
        self.assertEqual(read.cause, VerdictCause.NotGiven)
        self.assertEqual(certificate.verify(read, self.public), certificate.SignatureState.Valid)
        with self.assertRaises(ValueError):
            certificate.from_json(json.dumps(written | {"cause": "NotGiven"}))
        for unreadable in ("NoSuchCause", 3, None):
            with self.subTest(unreadable), self.assertRaises(ValueError):
                certificate.from_json(json.dumps(written | {"cause": unreadable}))


class JudgeJobNamesTheCause(test_split_jobs.SplitJobs):
    """`job-judge --runner split` with docker, as the vault runs it, on the made-up repo of `test_jobs`."""

    def assert_signed_cause(self, judged: dict, cause: str) -> None:
        self.assertEqual((judged["cause"], judged["certificate"]["cause"]), (cause, cause), judged)
        issued = certificate.from_json(json.dumps(judged["certificate"]))
        public = (self.root / "signing.public.pem").read_text()
        self.assertEqual(certificate.verify(issued, public), certificate.SignatureState.Valid)

    def test_a_change_with_a_syntax_error_is_named_the_changes_doing_in_the_open_result_and_the_certificate(self):
        syntax_error = test_jobs.GOOD.replace("def transfer(amount):", "def transfer(amount:")
        self.write("syntax/bank.py", syntax_error)
        self.write("syntax.patch", test_split_jobs.patch_of(syntax_error))
        # Imported at the top, so the change's module is imported while the file is collected; imported inside each
        # test, as SUITE does, a syntax error is an error of every test, and the verdict is Failed.
        top_import = "import bank\n" + test_jobs.SUITE.replace("    import bank\n", "")
        self.write("top-import.replies.json", test_jobs.replies(writing=[test_jobs.listed(top_import)]))
        self.assertEqual(self.start("T-3")[0], 0)
        sealed = self.split_seal("T-3", "top-import.replies.json")

        status, judged = self.split_judge("T-3", "syntax", *self.split())

        self.assertEqual((status, judged["state"], judged["verdict"]), (1, "CouldNotRun", "CouldNotRun"), judged)
        self.assert_signed_cause(judged, "CollectionFailedOnChange")
        self.assert_nothing_of_the_seal_is_open(sealed["suite_sha256"])

    def test_a_judge_whose_image_cannot_start_the_subject_names_the_setup(self):
        no_python = self.write("no-python.settings.json", json.dumps(
            {"made/up": {"python": "/no/such/python", "user": "0:0", "environment": {}}}
        ))
        self.assertEqual(self.start("T-4")[0], 0)
        self.split_seal("T-4", "seal.replies.json")

        status, judged = self.split_judge(
            "T-4", "good", "--runner", "split", "--image", IMAGE, "--settings", no_python, "--timeout", 300,
        )

        self.assertEqual((status, judged["state"]), (1, "CouldNotRun"), judged)
        self.assert_signed_cause(judged, "SubjectDidNotStart")


# The tests JudgeJobNamesTheCause inherits run in their own files, and are not to run a second time from this one.
for inherited in [name for name in dir(JudgeJobNamesTheCause)
                  if name.startswith("test_") and name not in vars(JudgeJobNamesTheCause)]:
    setattr(JudgeJobNamesTheCause, inherited, None)


if __name__ == "__main__":
    unittest.main()
