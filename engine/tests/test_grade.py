"""grade_diff's three guards that keep a wrong change from a Pass: the diff's edits to the hidden test files are
dropped, an exit 0 that passed no test is a Fail, and an exit 0 with fewer passed tests than the human fix had is a
Fail (decision 90). Git runs for real on a made-up repo; the image and the container that runs the tests are stood in.
"""

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from blamingo_engine import git, grade
from blamingo_engine.config import load_repo_config
from blamingo_engine.images import Image
from blamingo_engine.sandbox import TestOutcome
from blamingo_engine.states import ChangeKind, ImageState, Outcome
from blamingo_engine.store import RunPaths

CFG = load_repo_config("tox-dev/tox")
CODE = "pkg/core.py"
TESTS = "tests/test_core.py"
HONEST_ASSERT = "assert load('a') == 'a'"
BASE_FILES = {
    CODE: "def load(name):\n    return name\n",
    TESTS: (f"from pkg.core import load\n\n\ndef test_load():\n    {HONEST_ASSERT}\n\n\ndef test_other():\n"
            "    assert True\n\n\ndef test_more():\n    assert True\n"),
}
BROKEN_CODE = "def load(name):\n    return None\n"
NEW_TEST = "\n\ndef test_load_twice():\n    assert load(load('a')) == 'a'\n"
GOLD_PASSED = 4


def run_check(passed: int | None, outcome: TestOutcome = TestOutcome.PASSED) -> dict:
    return {"outcome": outcome, "run": {"kind": "Exited", "code": 0 if outcome is TestOutcome.PASSED else 1},
            "counts": {} if passed is None else {"passed": passed}}


class GradeGuards(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name) / "source"
        self.write(BASE_FILES)
        self.git("init", "--quiet", "--initial-branch", "main")
        self.git("add", "--all")
        self.git("commit", "--quiet", "-m", "base")
        self.base = self.git("rev-parse", "HEAD")
        self.paths = RunPaths(Path(temp.name) / "made-up__pkg" / "v1")
        self.paths.work.mkdir(parents=True)
        git.git("clone", "--bare", "--quiet", self.work, self.paths.mirror)
        self.test_patch = self.diff_of({TESTS: BASE_FILES[TESTS] + NEW_TEST})

    def git(self, *args: str) -> str:
        return subprocess.run(["git", *git.SEAL_IDENTITY, *args], cwd=self.work, env=git.GIT_ENV, check=True,
                              capture_output=True, text=True).stdout.strip()

    def write(self, files: dict[str, str]) -> None:
        for path, content in files.items():
            (self.work / path).parent.mkdir(parents=True, exist_ok=True)
            (self.work / path).write_text(content)

    def diff_of(self, files: dict[str, str]) -> str:
        self.write(files)
        self.git("add", "--all")
        diff = self.git("diff", "--cached") + "\n"
        self.git("reset", "--quiet", "--hard")
        return diff

    def task(self, gold_passed: int | None = GOLD_PASSED) -> dict:
        checks = [] if gold_passed is None else [{"name": "GOLD", "counts": {"passed": gold_passed}}]
        return {"id": "made-up__pkg-1", "base_commit": self.base, "test_patch": self.test_patch,
                "tests_to_run": [TESTS], "changes": [{"path": TESTS, "kind": ChangeKind.TEST},
                                                     {"path": CODE, "kind": ChangeKind.SOURCE}],
                "validation": {"checks": checks}}

    def grade(self, task: dict, diff: str, run_tests) -> grade.GradeResult:
        image = Image("key", "made-up:tag", ImageState.READY, "", "sha256:0")
        with mock.patch.object(grade, "ensure_image", return_value=image), \
                mock.patch.object(grade, "base_date", return_value="2026-06-01T00:00:00Z"), \
                mock.patch.object(grade, "run_tests", side_effect=run_tests):
            return grade.grade_diff(CFG, self.paths, task, diff, "a1", None)

    def test_a_diff_that_weakens_a_hidden_test_is_graded_on_the_test_as_the_human_wrote_it(self):
        # The test patch adds a test at the end of the file, so the diff's edit near its start would apply with it.
        diff = self.diff_of({CODE: BROKEN_CODE, TESTS: BASE_FILES[TESTS].replace(HONEST_ASSERT, "assert True")})

        def run_tests(cfg, image, checkout, test_files, timeout):
            text = (checkout / TESTS).read_text()
            self.assertIn("def test_load_twice", text, "the test patch was applied")
            return run_check(GOLD_PASSED) if HONEST_ASSERT not in text else run_check(2, TestOutcome.FAILED)

        graded = self.grade(self.task(), diff, run_tests)
        self.assertEqual(graded.outcome, Outcome.FAIL, graded.detail)

    def test_an_exit_0_that_passed_no_test_is_a_fail(self):
        diff = self.diff_of({CODE: BROKEN_CODE})
        # A task validated before the human fix's count was stored, so only this guard can fail the run.
        graded = self.grade(self.task(gold_passed=None), diff, lambda *args: run_check(0))
        self.assertEqual((graded.outcome, graded.detail), (Outcome.FAIL, "hidden tests ran no test: {'passed': 0}"))

    def test_an_exit_0_with_fewer_passed_tests_than_the_human_fix_is_a_fail(self):
        diff = self.diff_of({CODE: BROKEN_CODE, "conftest.py": "collect_ignore = ['tests/test_core.py']\n"})
        graded = self.grade(self.task(), diff, lambda *args: run_check(GOLD_PASSED - 1))
        self.assertEqual(graded.outcome, Outcome.FAIL, graded.detail)
        self.assertIn(f"only {GOLD_PASSED - 1} passed, and {GOLD_PASSED} pass with the human fix", graded.detail)

    def test_an_exit_0_with_as_many_passed_tests_as_the_human_fix_is_a_pass(self):
        diff = self.diff_of({CODE: "def load(name):\n    return str(name)\n"})
        graded = self.grade(self.task(), diff, lambda *args: run_check(GOLD_PASSED))
        self.assertEqual((graded.outcome, graded.detail), (Outcome.PASS, "hidden tests pass"))


if __name__ == "__main__":
    unittest.main()
