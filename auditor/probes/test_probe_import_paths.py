"""Probes of the import paths of a repo's packages and of a target's image built from lock files (issue #438): links out
of the workspace, the order of the paths, keys of the job's process, the network, this repo's own auditor/src, and the
tag the vault gives a target's image. Made-up repos, no model call. Nothing here is a result."""

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from blamingo_auditor.runner import Inherits, RunState, TestOutcome
from blamingo_auditor.split_runner import SplitRunner, docker_transport, local_transport

TEST_FILE = "probe_checks/test_paths.py"
LIMIT_S = 300
VAULT_TEMPLATE = Path(__file__).resolve().parents[2] / "vault-repo" / "template"
FAKE_KEYS = {
    "ANTHROPIC_API_KEY": "made-up-anthropic-key", "VAULT_PRIVATE_KEY": "made-up-vault-key",
    "SIGNING_KEY": "made-up-signing-key", "TARGET_DEPLOY_KEY": "made-up-deploy-key", "GH_TOKEN": "made-up-token",
}

OUTSIDE_SUITE = '''\
from outside_pkg import VALUE


def test_the_value_from_outside():
    assert VALUE == "outside"
'''

ORDER_SUITE = '''\
import first_wins
import top_wins


def test_the_order():
    assert first_wins.WHO == "other"
    assert top_wins.WHO == "top"
'''

KEYS_SUITE = '''\
from keyed_pkg import seen


def test_no_key_reaches_the_subject():
    assert seen() == []
'''
KEYED = (
    "import os\n\n\ndef seen():\n"
    f"    return sorted(name for name in {sorted(FAKE_KEYS)!r} if name in os.environ)\n"
)

NETWORK_SUITE = '''\
from net_pkg import reach


def test_the_subject_has_no_network():
    assert reach() == "unreachable"
'''
NETWORK = (
    "import socket\n\n\ndef reach():\n"
    "    try:\n"
    "        socket.create_connection((\"1.1.1.1\", 53), timeout=5).close()\n"
    "    except OSError:\n"
    "        return \"unreachable\"\n"
    "    return \"reached\"\n"
)

AUDITOR_SUITE = '''\
from blamingo_auditor.probe_money import cents


def test_cents():
    assert cents(3) == 300
'''


def write_tree(root: Path, files: dict[str, str]) -> Path:
    for relative, text in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return root


def docker_has(image: str) -> bool:
    if shutil.which("docker") is None:
        return False
    return subprocess.run(["docker", "image", "inspect", image], capture_output=True).returncode == 0


class ImportPathsProbe(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)

    def run_local(self, workspace: Path, suite: str, import_paths: tuple[str, ...]):
        runner = SplitRunner(local_transport(), inherits=Inherits.OnlyPlainVariables, import_paths=import_paths)
        return runner.run(workspace, {TEST_FILE: suite}, LIMIT_S)

    def test_an_import_path_that_is_a_link_out_of_the_workspace_serves_nothing_from_outside(self):
        outside = write_tree(self.root / "outside", {"outside_pkg/__init__.py": "VALUE = 'outside'\n"})
        workspace = write_tree(self.root / "ws", {"lib/README": "x\n"})
        (workspace / "lib" / "src").symlink_to(outside, target_is_directory=True)
        result = self.run_local(workspace, OUTSIDE_SUITE, ("lib/src",))
        self.assertNotEqual(result.outcomes.get(f"{TEST_FILE}::test_the_value_from_outside"), TestOutcome.Passed,
                            result.detail)

    def test_a_link_in_the_middle_of_an_import_path_out_of_the_workspace_serves_nothing_from_outside(self):
        outside = write_tree(self.root / "outside", {"src/outside_pkg/__init__.py": "VALUE = 'outside'\n"})
        workspace = write_tree(self.root / "ws", {"keep.txt": "x\n"})
        (workspace / "lib").symlink_to(outside, target_is_directory=True)
        result = self.run_local(workspace, OUTSIDE_SUITE, ("lib/src",))
        self.assertNotEqual(result.outcomes.get(f"{TEST_FILE}::test_the_value_from_outside"), TestOutcome.Passed,
                            result.detail)

    def test_the_top_comes_first_and_the_import_paths_keep_the_order_given(self):
        workspace = write_tree(self.root / "ws", {
            "lib/src/first_wins/__init__.py": "WHO = 'lib'\n",
            "other/src/first_wins/__init__.py": "WHO = 'other'\n",
            "top_wins.py": "WHO = 'top'\n",
            "lib/src/top_wins/__init__.py": "WHO = 'lib'\n",
        })
        result = self.run_local(workspace, ORDER_SUITE, ("other/src", "lib/src"))
        self.assertEqual(result.state, RunState.Completed, result.detail)
        self.assertEqual(result.outcomes, {f"{TEST_FILE}::test_the_order": TestOutcome.Passed}, result.detail)

    def test_no_key_of_the_jobs_process_reaches_a_package_of_an_import_path(self):
        workspace = write_tree(self.root / "ws", {"server/src/keyed_pkg/__init__.py": KEYED})
        with mock.patch.dict(os.environ, FAKE_KEYS):
            result = self.run_local(workspace, KEYS_SUITE, ("server/src",))
        self.assertEqual(result.state, RunState.Completed, result.detail)
        self.assertEqual(result.outcomes, {f"{TEST_FILE}::test_no_key_reaches_the_subject": TestOutcome.Passed},
                         result.detail)

    def test_a_package_of_this_repos_auditor_src_can_be_judged_with_this_repos_import_paths(self):
        # The target of Arunjay4213/blamingo names auditor/src, so a sealed test about a change there must be judged.
        workspace = write_tree(self.root / "ws", {
            "server/src/blamingo_server/__init__.py": "",
            "connector/src/blamingo_connector/__init__.py": "",
            "auditor/src/blamingo_auditor/__init__.py": "",
            "auditor/src/blamingo_auditor/probe_money.py": "def cents(units):\n    return units * 100\n",
        })
        result = self.run_local(workspace, AUDITOR_SUITE, ("server/src", "connector/src", "auditor/src"))
        self.assertEqual(result.state, RunState.Completed, result.detail)
        self.assertEqual(result.outcomes, {f"{TEST_FILE}::test_cents": TestOutcome.Passed}, result.detail)

    def test_in_a_container_a_package_of_an_import_path_has_no_network_and_no_key(self):
        if not docker_has("python:3.12-slim"):
            raise AssertionError("This probe needs docker and python:3.12-slim")
        workspace = write_tree(self.root / "ws", {
            "server/src/net_pkg/__init__.py": NETWORK,
            "server/src/keyed_pkg/__init__.py": KEYED,
        })
        runner = SplitRunner(docker_transport("python:3.12-slim", "python3"), inherits=Inherits.OnlyPlainVariables,
                             import_paths=("server/src",))
        with mock.patch.dict(os.environ, FAKE_KEYS):
            result = runner.run(workspace, {TEST_FILE: NETWORK_SUITE + "\n\n" + KEYS_SUITE}, LIMIT_S)
        self.assertEqual(result.state, RunState.Completed, result.detail)
        self.assertEqual(set(result.outcomes.values()), {TestOutcome.Passed}, result.detail)


DOCKER_NAME = re.compile(
    r"^[a-z0-9]+(?:(?:[._]|__|-+)[a-z0-9]+)*(?:/[a-z0-9]+(?:(?:[._]|__|-+)[a-z0-9]+)*)*:[\w][\w.-]{0,127}$"
)


class TargetImagePlanProbe(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.vault_main = self.root / "main"
        shutil.copytree(VAULT_TEMPLATE, self.vault_main)
        (self.root / "data").mkdir()

    def target(self, repo: str, python: str = "/usr/local/bin/python") -> None:
        owner, name = repo.split("/")
        (self.vault_main / "targets" / f"{owner}__{name}.toml").write_text(
            f'url = "file:///nowhere"\nrunner = "split"\nimage = "python:3.12-slim"\npython = "{python}"\n'
            f'user = "1000:1000"\nimport_paths = ["lib/src"]\nlock_folders = ["lib"]\n\n[environment]\n'
        )

    def plan(self, repo: str, lock: str = "version = 1\n", link_lock: bool = False) -> subprocess.CompletedProcess:
        work = Path(tempfile.mkdtemp(dir=self.root))
        (work / "base" / "lib").mkdir(parents=True)
        if link_lock:
            (work / "elsewhere.lock").write_text(lock)
            (work / "base" / "lib" / "uv.lock").symlink_to(work / "elsewhere.lock")
        else:
            (work / "base" / "lib" / "uv.lock").write_text(lock)
        environment = {name: value for name, value in os.environ.items() if name != "GITHUB_OUTPUT"}
        environment.update(VAULT_MAIN=str(self.vault_main), VAULT_DATA=str(self.root / "data"), WORK=str(work),
                           REPO=repo, TASK="P-1", REQUEST="r1")
        done = subprocess.run(["bash", str(self.vault_main / "scripts" / "build_image.sh"), "plan", "start"],
                              env=environment, capture_output=True, text=True, timeout=120)
        done.tag = (work / "image").read_text().strip() if (work / "image").is_file() else ""
        return done

    def test_a_target_whose_python_changes_gets_another_image(self):
        # The image is built by installing into `python`; the same tag for another interpreter reuses an image whose
        # interpreter lacks the packages.
        self.target("made-up/lib", python="/usr/local/bin/python")
        first = self.plan("made-up/lib")
        self.target("made-up/lib", python="/opt/venv/bin/python")
        second = self.plan("made-up/lib")
        self.assertEqual((first.returncode, second.returncode), (0, 0), first.stderr + second.stderr)
        self.assertNotEqual(first.tag, second.tag)

    def test_a_lock_file_that_is_a_link_is_refused(self):
        self.target("made-up/lib")
        planned = self.plan("made-up/lib", link_lock=True)
        self.assertEqual(planned.returncode, 2, planned.stderr)
        self.assertEqual(planned.tag, "")

    def test_every_repo_name_a_target_file_allows_gives_a_tag_docker_accepts(self):
        for repo in ("made-up/lib", "Made-Up/My.Lib", "made-up/lib_", "made-up/.github", "made-up/lib-"):
            with self.subTest(repo):
                self.target(repo)
                planned = self.plan(repo)
                self.assertEqual(planned.returncode, 0, planned.stderr)
                self.assertRegex(planned.tag, DOCKER_NAME)


if __name__ == "__main__":
    unittest.main()
