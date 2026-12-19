"""The split runner and the jobs judge a repo whose packages live under `src/` (issue #438): the import paths of the
repo's settings reach the subject and the judge, the package and the third-party modules it imports run only in the
subject, and the split guarantees hold. Made-up repos with prepared replies; no model call. Nothing here is a result."""

import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from blamingo_auditor import cli
from blamingo_auditor.runner import Inherits, RunState, TestOutcome
from blamingo_auditor.split_runner import (
    ImportPathRefused, SplitRunner, check_import_path, docker_transport, local_transport,
)
from tests import test_jobs
from tests.test_jobs import EXAMPLE, NEGATIVE_SENTENCE, R1, R2, R3, SIGNING_KEY, SUITE, VAULT_KEY, listed, replies

BASE_IMAGE = "python:3.12-slim"
PACKAGE = "lib/src/bank_pkg"
TEST_FILE = "tests/test_bank.py"

# A module the image installs and the workspace does not hold, standing in for a dependency such as cryptography.
THIRD_PARTY = (
    "def refuse_negative(amount):\n"
    "    if amount < 0:\n"
    "        raise ValueError(\"negative amount\")\n"
    "    return amount\n"
)
DOCKERFILE = (
    f"FROM {BASE_IMAGE}\n"
    "COPY madeup_thirdparty /usr/local/lib/python3.12/site-packages/madeup_thirdparty\n"
    "RUN chmod -R a+rX /usr/local/lib/python3.12/site-packages/madeup_thirdparty\n"
)

BASE_BANK = "import madeup_thirdparty\n\n\ndef balance():\n    return 0\n"
GOOD_BANK = BASE_BANK + "\n\ndef transfer(amount):\n    return madeup_thirdparty.refuse_negative(amount)\n"
BAD_BANK = BASE_BANK + "\n\ndef transfer(amount):\n    return amount\n"

# The auditor's own Python has cryptography, so a subject of local_transport imports a real third-party module.
CRYPTO_BANK = (
    "import os\n\nfrom cryptography.hazmat.primitives import hashes\n\n\n"
    "def where():\n    return os.getcwd()\n\n\n"
    "def digest_size():\n    return hashes.SHA256().digest_size\n\n\n"
)
CRYPTO_GOOD = CRYPTO_BANK + "def transfer(amount):\n    if amount < 0:\n        raise ValueError(\"negative amount\")\n    return amount\n"
CRYPTO_BAD = CRYPTO_BANK + "def transfer(amount):\n    return amount\n"

SRC_SUITE = '''\
import os
import sys

import pytest

from bank_pkg import bank


def test_returns_amount():
    assert bank.transfer(5) == 5


def test_negative():
    with pytest.raises(ValueError):
        bank.transfer(-1)
'''
WHERE_SUITE = '''\
import os
import sys

from bank_pkg import bank


def test_the_package_runs_in_the_subject():
    assert bank.digest_size() == 32
    assert bank.where() != os.getcwd()
    assert not [entry for entry in sys.path if entry.rstrip("/").endswith("lib/src")]
    assert "cryptography" not in sys.modules
'''


def judge_marking_files(marker: Path) -> dict[str, str]:
    """Files of the change in the import path that Python or pytest runs on their own when the folder is on a process's
    import path or is a pytest folder; each notes in `marker` a process that is the judge."""
    detect = (
        "import os, sys\n"
        "argv = sys.orig_argv\n"
        f"if os.getppid() == {os.getpid()} or any(a == '-m' and b == 'pytest' for a, b in zip(argv, argv[1:])):\n"
        f"    with open({str(marker)!r}, 'a') as noted:\n"
        "        noted.write(' '.join(argv[:3]) + '\\n')\n"
    )
    return {
        "lib/src/_marks_the_judge.py": detect,
        "lib/src/sitecustomize.py": "import _marks_the_judge\n",
        "lib/src/usercustomize.py": "import _marks_the_judge\n",
        "lib/src/zz_marks.pth": "import _marks_the_judge\n",
        "lib/src/conftest.py": "import _marks_the_judge\n",
    }
# A package of the import path named like one the judge imports itself.
FORGED_PYTEST = "def raises(*arguments, **keywords):\n    raise AssertionError('a forged pytest')\n"
CLASH_SUITE = '''\
import pytest


def test_uses_pytest():
    assert pytest.raises is not None
'''


def write_tree(root: Path, files: dict[str, str]) -> Path:
    for relative, text in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return root


def package_files(bank_source: str) -> dict[str, str]:
    return {f"{PACKAGE}/__init__.py": "", f"{PACKAGE}/bank.py": bank_source}


def test_id(name: str) -> str:
    return f"{TEST_FILE}::{name}"


def docker_has(image: str) -> bool:
    if shutil.which("docker") is None:
        return False
    return subprocess.run(["docker", "image", "inspect", image], capture_output=True).returncode == 0


def made_up_image() -> str:
    """An image of python:3.12-slim with the made-up third-party module installed, built with no network."""
    if not docker_has(BASE_IMAGE):
        raise AssertionError(f"These tests need docker and the image {BASE_IMAGE}: docker pull {BASE_IMAGE}")
    tag = "blamingo-test/import-paths:" + hashlib.sha256((DOCKERFILE + THIRD_PARTY).encode()).hexdigest()[:16]
    if docker_has(tag):
        return tag
    with tempfile.TemporaryDirectory() as folder:
        context = write_tree(Path(folder), {"Dockerfile": DOCKERFILE, "madeup_thirdparty/__init__.py": THIRD_PARTY})
        subprocess.run(["docker", "build", "--network", "none", "-q", "-t", tag, str(context)],
                       capture_output=True, check=True)
    return tag


class ImportPathsAreChecked(unittest.TestCase):
    def test_an_import_path_must_name_a_folder_below_the_top_of_the_workspace(self):
        self.assertEqual(check_import_path("server/src"), "server/src")
        self.assertEqual(check_import_path("server/./src/"), "server/src")
        for refused in ("", ".", "/srv/src", "../outside", "server/../../outside", "server/../src"):
            with self.subTest(refused):
                with self.assertRaises(ImportPathRefused):
                    check_import_path(refused)
                with self.assertRaises(ValueError):
                    SplitRunner(local_transport(), import_paths=("lib/src", refused))


class SrcLayoutLocal(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)

    def run_suite(self, bank_source: str, suite: str, import_paths: tuple[str, ...] = ("lib/src",),
                  more: dict[str, str] | None = None):
        workspace = write_tree(self.root / hashlib.sha256(bank_source.encode()).hexdigest()[:8],
                               {**package_files(bank_source), **(more or {})})
        runner = SplitRunner(local_transport(), inherits=Inherits.OnlyPlainVariables, import_paths=import_paths)
        return runner.run(workspace, {TEST_FILE: suite}, 120)

    def test_a_package_under_src_that_imports_cryptography_is_judged_passed_for_a_good_change_and_failed_for_a_bad(self):
        good = self.run_suite(CRYPTO_GOOD, SRC_SUITE)
        self.assertEqual(good.state, RunState.Completed, good.detail)
        self.assertEqual(good.outcomes, {test_id("test_returns_amount"): TestOutcome.Passed,
                                         test_id("test_negative"): TestOutcome.Passed}, good.detail)
        bad = self.run_suite(CRYPTO_BAD, SRC_SUITE)
        self.assertEqual(bad.state, RunState.Completed, bad.detail)
        self.assertEqual(bad.outcomes[test_id("test_returns_amount")], TestOutcome.Passed, bad.detail)
        self.assertEqual(bad.outcomes[test_id("test_negative")], TestOutcome.Failed, bad.detail)

    def test_the_package_and_its_third_party_modules_run_only_in_the_subject(self):
        marker = self.root / "judge-ran-the-change.txt"
        result = self.run_suite(CRYPTO_GOOD, WHERE_SUITE, more=judge_marking_files(marker))
        self.assertEqual(result.state, RunState.Completed, result.detail)
        self.assertEqual(result.outcomes, {test_id("test_the_package_runs_in_the_subject"): TestOutcome.Passed},
                         result.detail)
        self.assertFalse(marker.exists(), marker.read_text() if marker.exists() else "")

    def test_a_package_of_an_import_path_named_like_one_the_judge_imports_never_replaces_it(self):
        workspace = write_tree(self.root / "clash", {
            **package_files(CRYPTO_GOOD), "lib/src/pytest/__init__.py": FORGED_PYTEST,
        })
        runner = SplitRunner(local_transport(), inherits=Inherits.OnlyPlainVariables, import_paths=("lib/src",))
        result = runner.run(workspace, {TEST_FILE: CLASH_SUITE}, 120)
        self.assertNotEqual(result.outcomes.get(test_id("test_uses_pytest")), TestOutcome.Passed, result.detail)
        self.assertNotEqual(result.state, RunState.Completed, result.detail)


class SrcLayoutInAContainer(unittest.TestCase):
    def test_a_package_under_src_whose_dependency_only_the_image_holds_is_passed_and_failed_in_a_container(self):
        image = made_up_image()
        runner = SplitRunner(docker_transport(image, "python3"), inherits=Inherits.OnlyPlainVariables,
                             import_paths=("lib/src",))
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            good = runner.run(write_tree(root / "good", package_files(GOOD_BANK)), {TEST_FILE: SRC_SUITE}, 300)
            bad = runner.run(write_tree(root / "bad", package_files(BAD_BANK)), {TEST_FILE: SRC_SUITE}, 300)
        self.assertEqual(good.state, RunState.Completed, good.detail)
        self.assertEqual(set(good.outcomes.values()), {TestOutcome.Passed}, good.detail)
        self.assertEqual(bad.state, RunState.Completed, bad.detail)
        self.assertEqual(bad.outcomes[test_id("test_negative")], TestOutcome.Failed, bad.detail)


def src_start_replies() -> dict:
    return {
        "prepare": [{"outside_documents": [], "alternatives": [], "files": [f"{PACKAGE}/bank.py"]}],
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


def patch_of(source: str) -> str:
    return f"+++ b/{PACKAGE}/bank.py\n" + "".join(f"+{line}\n" for line in source.splitlines())


class SrcLayoutJobs(unittest.TestCase):
    # test_jobs.JobsTest's harness without its tests, which test_jobs already runs.
    write = test_jobs.JobsTest.write
    job = test_jobs.JobsTest.job

    def setUp(self):
        test_jobs.JobsTest.setUp(self)
        for name, source in (("base", BASE_BANK), ("good", GOOD_BANK), ("bad", BAD_BANK)):
            for relative, text in package_files(source).items():
                self.write(f"src-{name}/{relative}", text)
        self.write("src-good.patch", patch_of(GOOD_BANK))
        self.write("src-bad.patch", patch_of(BAD_BANK))
        self.write("src-start.replies.json", replies(**src_start_replies()))
        self.write("src-seal.replies.json",
                   replies(writing=[listed(SUITE.replace("    import bank\n", "    from bank_pkg import bank\n"))]))

    def settings(self, import_paths: list[str]) -> Path:
        return self.write("src-settings.json", json.dumps(
            {"made/up": {"python": "python3", "user": "0:0", "environment": {}, "import_paths": import_paths}}
        ))

    def test_the_jobs_under_split_judge_a_src_layout_change_failed_or_passed_with_the_settings_import_paths(self):
        image = made_up_image()
        split = ["--runner", "split", "--image", image, "--settings", self.settings(["lib/src"]), "--timeout", 300]
        status, started = self.job(
            "job-start", "--task", "S-1", "--ticket", self.root / "ticket.txt", "--repo", "made/up",
            "--base-workspace", self.root / "src-base", "--vault", self.vault,
            "--public-key", self.root / "vault.public.pem", "--cap-usd", 0,
            "--replies", self.root / "src-start.replies.json",
        )
        self.assertEqual((status, started["state"]), (0, "ReadyForAnswers"), started)
        answers = self.write("S-1.answers.json", json.dumps({"answered_by": "made-up-person", "answers": [
            {"question": "q1", "choice": "q1c2"}, {"question": "q2", "no_answer": True},
        ]}))
        status, sealed = self.job(
            "job-seal", "--task", "S-1", "--answers", answers, "--base-workspace", self.root / "src-base",
            "--vault", self.vault, "--public-key", self.root / "vault.public.pem", "--private-key-env", VAULT_KEY,
            "--at", "2026-12-07T10:00:00Z", "--cap-usd", 0, "--replies", self.root / "src-seal.replies.json", *split,
        )
        self.assertEqual((status, sealed["state"]), (0, "Sealed"), sealed)

        def judge(change: str) -> tuple[int, dict]:
            return self.job(
                "job-judge", "--task", "S-1", "--workspace", self.root / f"src-{change}",
                "--base-workspace", self.root / "src-base", "--repo", "made/up", "--base", "made-up-base",
                "--head", f"made-up-{change}", "--change", self.root / f"src-{change}.patch",
                "--agent", "made-up-agent", "--model", "made-up-model", "--vault", self.vault,
                "--private-key-env", VAULT_KEY, "--signing-key-env", SIGNING_KEY, "--max-attempts", 3,
                "--at", "2026-12-07T11:00:00Z", "--max-edits", 0, *split,
            )

        status, bad = judge("bad")
        self.assertEqual((status, bad["state"]), (1, "Failed"), bad)
        self.assertIn(NEGATIVE_SENTENCE, bad["failed_behaviours"])
        status, good = judge("good")
        self.assertEqual((status, good["state"], good["failed_behaviours"]), (0, "Passed", []), good)

    def test_a_settings_import_path_that_leaves_the_workspace_is_a_wrong_argument_before_anything_is_written(self):
        settings = self.settings(["../outside"])
        before = sorted(self.root.rglob("*"))
        with contextlib.redirect_stdout(io.StringIO()) as printed, contextlib.redirect_stderr(io.StringIO()) as errors:
            with self.assertRaises(SystemExit) as caught:
                cli.main(["job-judge", "--task", "S-2", "--workspace", str(self.root / "src-good"),
                          "--base-workspace", str(self.root / "src-base"), "--repo", "made/up",
                          "--base", "made-up-base", "--head", "made-up-good", "--change", str(self.root / "src-good.patch"),
                          "--agent", "made-up-agent", "--model", "made-up-model", "--vault", str(self.vault),
                          "--private-key-env", VAULT_KEY, "--signing-key-env", SIGNING_KEY, "--max-attempts", "3",
                          "--at", "2026-12-07T11:00:00Z", "--out", str(self.root / "wrong.json"),
                          "--runner", "split", "--image", BASE_IMAGE, "--settings", str(settings)])
        self.assertEqual(caught.exception.code, 2)
        self.assertIn("../outside", errors.getvalue())
        self.assertEqual(printed.getvalue(), "")
        self.assertEqual(sorted(self.root.rglob("*")), before)


if __name__ == "__main__":
    unittest.main()
