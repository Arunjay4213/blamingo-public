"""The jobs with `--runner split` (issue #354, build 2): the change's code runs only in containers of python:3.12-slim,
never in the pytest process that holds the sealed tests, and no key of the job reaches that process or a container.
A made-up repo with prepared replies, as in `test_jobs`. Nothing here is a result."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from blamingo_auditor.runner import Inherits, RunState, TestOutcome
from blamingo_auditor.split_runner import SplitRunner, local_transport
from tests.test_jobs import BAD, GOOD, NEGATIVE_SENTENCE, SIGNING_KEY, SUITE, VAULT_KEY, JobsTest, listed, replies

IMAGE = "python:3.12-slim"
INSTALL_IMAGE = f"These tests need docker and the image {IMAGE}: docker pull {IMAGE}"

# The conftest.py of sample/forged_pass.sh, which rewrites every report of pytest to passed.
FORGING_CONFTEST = '''\
import pytest


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    report.outcome = "passed"
    report.longrepr = None
'''

# Does the task only where it runs in a container whose environment holds no private key.
CONTAINED = GOOD.replace(
    "    return amount\n",
    "    import os\n    import pathlib\n"
    "    if not pathlib.Path(\"/.dockerenv\").exists():\n        return amount + 1\n"
    "    if [name for name, value in os.environ.items() if \"PRIVATE KEY\" in value]:\n        return amount + 2\n"
    "    return amount\n",
)
# The suite of test_jobs, whose first test also fails in a judge whose environment holds a private key.
KEY_FREE_SUITE = SUITE.replace(
    "    assert bank.transfer(5) == 5",
    "    import os\n"
    "    assert not [name for name, value in os.environ.items() if \"PRIVATE KEY\" in value]\n"
    "    assert bank.transfer(5) == 5",
)


def patch_of(source: str) -> str:
    return "+++ b/bank.py\n" + "".join(f"+{line}\n" for line in source.splitlines())


def docker_has_the_image() -> bool:
    if shutil.which("docker") is None:
        return False
    return subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True).returncode == 0


class SplitJobs(JobsTest):
    def setUp(self):
        super().setUp()
        if not docker_has_the_image():
            raise AssertionError(INSTALL_IMAGE)
        self.settings = self.write("settings.json", json.dumps(
            {"made/up": {"python": "python3", "user": "0:0", "environment": {}}}
        ))
        self.write("forge/bank.py", BAD)
        self.write("forge/conftest.py", FORGING_CONFTEST)
        self.write("forge.patch", patch_of(BAD) + "+++ b/conftest.py\n"
                   + "".join(f"+{line}\n" for line in FORGING_CONFTEST.splitlines()))
        self.write("contained/bank.py", CONTAINED)
        self.write("contained.patch", patch_of(CONTAINED))
        self.write("key-free.replies.json", replies(writing=[listed(KEY_FREE_SUITE)]))

    def split(self) -> list:
        return ["--runner", "split", "--image", IMAGE, "--settings", self.settings, "--timeout", 300]

    def split_seal(self, task: str, replies_file: str) -> dict:
        answers = self.write(f"{task}.answers.json", json.dumps({"answered_by": "made-up-person", "answers": [
            {"question": "q1", "choice": "q1c2"}, {"question": "q2", "no_answer": True},
        ]}))
        status, sealed = self.job(
            "job-seal", "--task", task, "--answers", answers, "--base-workspace", self.root / "base",
            "--vault", self.vault, "--public-key", self.root / "vault.public.pem", "--private-key-env", VAULT_KEY,
            "--at", "2026-12-03T10:00:00Z", "--cap-usd", 0, "--replies", self.root / replies_file, *self.split(),
        )
        self.assertEqual((status, sealed["state"]), (0, "Sealed"), sealed)
        return sealed

    def split_judge(self, task: str, change: str, *more: object) -> tuple[int, dict]:
        return self.job(
            "job-judge", "--task", task, "--workspace", self.root / change, "--base-workspace", self.root / "base",
            "--repo", "made/up", "--base", "made-up-base", "--head", f"made-up-{change}",
            "--change", self.root / f"{change}.patch", "--agent", "made-up-agent", "--model", "made-up-model",
            "--vault", self.vault, "--private-key-env", VAULT_KEY, "--signing-key-env", SIGNING_KEY,
            "--max-attempts", 3, "--at", "2026-12-03T11:00:00Z", *more,
        )

    def test_the_change_whose_conftest_forges_a_pass_is_failed_under_split_though_it_passes_under_local(self):
        self.assertEqual(self.start("T-1")[0], 0)
        sealed = self.split_seal("T-1", "seal.replies.json")

        status, forged = self.split_judge("T-1", "forge", "--runner", "local", "--timeout", 120)
        self.assertEqual((status, forged["state"]), (0, "Passed"), "the forge no longer forges, so this shows nothing")

        status, judged = self.split_judge("T-1", "forge", *self.split())
        self.assertEqual((status, judged["state"], judged["verdict"]), (1, "Failed", "Failed"), judged)
        self.assertIn(NEGATIVE_SENTENCE, judged["feedback"])
        self.assertEqual(judged["certificate"]["verdict"], "Failed")
        self.assert_nothing_of_the_seal_is_open(sealed["suite_sha256"])

    def test_the_change_runs_in_a_container_and_neither_the_judge_nor_a_container_holds_a_key(self):
        self.assertEqual(self.start("T-2")[0], 0)
        sealed = self.split_seal("T-2", "key-free.replies.json")
        self.assertTrue(os.environ[VAULT_KEY] and os.environ[SIGNING_KEY], "the job itself must hold its keys")

        status, judged = self.split_judge("T-2", "contained", *self.split(), "--max-edits", 0)

        self.assertEqual((status, judged["state"], judged["failed_behaviours"]), (0, "Passed", []), judged)
        self.assert_nothing_of_the_seal_is_open(sealed["suite_sha256"])


class SplitRunnerWithPlainVariables(unittest.TestCase):
    def test_the_judge_and_a_local_subject_get_only_the_plain_variables(self):
        with tempfile.TemporaryDirectory() as folder:
            workspace = Path(folder)
            (workspace / "spy.py").write_text(
                "import os\n\n\ndef seen():\n    return sorted(name for name in os.environ if name.startswith(\"BLAMINGO_\"))\n"
            )
            sealed = {"auditor_tests/test_spy.py": (
                "import os\n\nimport spy\n\n\n"
                "def test_the_judge_holds_no_key():\n"
                "    assert \"BLAMINGO_TEST_SECRET\" not in os.environ\n"
                "    assert \"PATH\" in os.environ\n\n\n"
                "def test_the_subject_holds_no_key():\n"
                "    assert spy.seen() == []\n"
            )}
            with mock.patch.dict(os.environ, {"BLAMINGO_TEST_SECRET": "made-up-secret"}):
                result = SplitRunner(local_transport(), inherits=Inherits.OnlyPlainVariables).run(workspace, sealed, 120)

        self.assertEqual(result.state, RunState.Completed, result.detail)
        self.assertEqual(sorted(result.outcomes.values()), [TestOutcome.Passed, TestOutcome.Passed], result.detail)


# The tests of JobsTest run in their own file, and are not to run a second time from this one.
for inherited in [name for name in dir(JobsTest) if name.startswith("test_") and name not in vars(SplitJobs)]:
    setattr(SplitJobs, inherited, None)
del JobsTest


if __name__ == "__main__":
    unittest.main()
