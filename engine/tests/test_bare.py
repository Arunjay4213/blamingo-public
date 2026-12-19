"""The parts of the Bare environment that need no container: what stays out of the diff, the arm settings, the measures.

The repository is made up. Nothing here is a result.
"""

import argparse
import dataclasses
import subprocess
import tempfile
import unittest
from pathlib import Path

from blamingo_engine import agent, agentcall, cli, git, images, sandbox, wheels_by_index
from blamingo_engine.config import load_repo_config
from blamingo_engine.states import Environment, ShellAccess, StopCheck, TestCommandInPrompt

FILES = {
    "pkg/__init__.py": "",
    "pkg/core.py": "VALUE = 1\n",
    # A folder with a tool's name that the commit tracks is source.
    ".tox/kept.py": "TRACKED = True\n",
    ".gitignore": "out/\n*.log\n",
}


def call(output: str, code: int = 0, seconds: float = 1.0) -> dict:
    return {"line": "x", "end": {"kind": "Exited", "code": code}, "seconds": seconds, "output_tail": output}


class DiffLeavesOutSetupFolders(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        repo = Path(self.tmp.name) / "repo"
        for name, content in FILES.items():
            (repo / name).parent.mkdir(parents=True, exist_ok=True)
            (repo / name).write_text(content)
        for args in (["init", "--quiet"], ["add", "--all", "--force"],
                     [*git.SEAL_IDENTITY, "commit", "--quiet", "-m", "Base"]):
            subprocess.run(["git", *args], cwd=repo, env=git.GIT_ENV, check=True)
        commit = git.git("--git-dir", repo / ".git", "rev-parse", "HEAD").strip()
        self.work = Path(self.tmp.name) / "work"
        git.materialize(repo / ".git", commit, self.work, {})

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, path: str, content: str = "x = 1\n") -> None:
        (self.work / path).parent.mkdir(parents=True, exist_ok=True)
        (self.work / path).write_text(content)

    def diff(self) -> tuple[list[str], str]:
        left_out = git.environment_folders(self.work)
        return left_out, git.working_diff(self.work, left_out)

    def test_setup_folders_are_left_out_and_listed(self):
        self.write("myenv/pyvenv.cfg", "home = /usr/local/bin\n")
        self.write("myenv/lib/python3.12/site-packages/dep/__init__.py")
        self.write("pkg.egg-info/PKG-INFO", "Name: pkg\n")
        self.write("sub/.mypy_cache/3.12/cache.json", "{}\n")
        left_out, diff = self.diff()
        self.assertEqual(left_out, ["myenv", "pkg.egg-info", "sub/.mypy_cache"])
        self.assertEqual(diff, "")

    def test_new_source_files_are_kept(self):
        self.write("myenv/pyvenv.cfg", "home = /usr/local/bin\n")
        self.write("pkg/new_module.py")
        # Beside a setup folder, in a folder named like a build output, and in a tracked folder with a tool's name.
        self.write("build/generated.py")
        self.write("venv_helpers/activate.py")
        self.write(".tox/added.py")
        self.write("pkg/core.py", "VALUE = 2\n")
        left_out, diff = self.diff()
        self.assertEqual(left_out, ["myenv"])
        for path in ("pkg/new_module.py", "build/generated.py", "venv_helpers/activate.py", ".tox/added.py", "pkg/core.py"):
            self.assertIn(f"diff --git a/{path} b/{path}", diff)
        self.assertNotIn("myenv", diff)

    def test_a_setup_folder_the_repo_ignores_does_not_stop_the_diff(self):
        # zarr-python ignores `.venv`, and `uv run --frozen mypy` in its pre-commit hook makes one (issue #190): git
        # refused an exclude that names an ignored path, and the attempt was Errored(EngineError) with no diff.
        (self.work / ".gitignore").write_text("out/\n*.log\n.venv/\n")
        subprocess.run(["git", "--git-dir", git.git_dir(self.work), "--work-tree", self.work, *git.SEAL_IDENTITY,
                        "commit", "--quiet", "-am", "ignore .venv"], cwd=self.work, env=git.GIT_ENV, check=True)
        self.write(".venv/pyvenv.cfg", "home = /usr/local/bin\n")
        self.write(".venv/lib/python3.12/site-packages/dep/__init__.py")
        self.write("myenv/pyvenv.cfg", "home = /usr/local/bin\n")
        self.write("pkg/core.py", "VALUE = 2\n")
        left_out, diff = self.diff()
        self.assertEqual(left_out, [".venv", "myenv"])
        self.assertIn("diff --git a/pkg/core.py b/pkg/core.py", diff)
        self.assertNotIn(".venv", diff)
        self.assertNotIn("myenv", diff)

    def test_ignored_paths_are_listed(self):
        self.write("out/result.py")
        self.write("pkg/debug.log", "line\n")
        self.write("pkg/new_module.py")
        _, diff = self.diff()
        self.write("pkg/__pycache__/core.cpython-312.pyc")
        self.assertEqual(git.ignored_paths(self.work, []), {"count": 2, "paths": ["out/", "pkg/debug.log"]})
        self.assertIn("pkg/new_module.py", diff)
        self.assertNotIn("result.py", diff)


class ArmSettings(unittest.TestCase):
    def test_bare_alone_means_the_shell_and_no_named_test_command(self):
        self.assertEqual(cli._arm("bare=none,Bare"), (
            "bare", "none", ShellAccess.CONTAINER_SHELL, TestCommandInPrompt.NOT_NAMED, Environment.BARE, None,
            StopCheck.NONE))

    def test_default_is_unchanged(self):
        self.assertEqual(cli._arm("old"), (
            "old", "none", ShellAccess.TEST_COMMAND_ONLY, TestCommandInPrompt.NAMED, Environment.PREPARED, None,
            StopCheck.NONE))
        self.assertEqual(cli._arm("shell=none,ContainerShell")[2:], (
            ShellAccess.CONTAINER_SHELL, TestCommandInPrompt.NOT_NAMED, Environment.PREPARED, None, StopCheck.NONE))
        self.assertEqual(cli._arm("rewritten=none,ContainerShell,TicketRewritten")[5], "TicketRewritten")
        self.assertEqual(cli._arm("checked=none,ContainerShell,RepoChecks")[6], StopCheck.REPO_CHECKS)

    def test_combinations_that_cannot_run_are_refused_by_name(self):
        for text, words in (("a=none,Bare,TestCommandOnly", "Bare with TestCommandOnly"),
                            ("a=none,Bare,ContainerShell,Named", "Bare with Named"),
                            ("a=none,Bare,Prepared", "two values of one setting"),
                            ("a=none,NotNamed", "with TestCommandOnly")):
            with self.assertRaises(argparse.ArgumentTypeError) as raised:
                cli._arm(text)
            self.assertIn(words, str(raised.exception))


class OfflineSource(unittest.TestCase):
    """The wheels of a Bare image come from the indexes the prepared image's installer used, by the same settings."""

    # The form `uv pip compile --emit-index-annotation` writes, as read on 2026-11-17 for these pins.
    LOCATED = ("numpy==2.3.4\n    # from https://pypi.org/simple\n"
               "torch==2.15.0+cpu\n    # from https://download.pytorch.org/whl/cpu\n"
               "local-tool @ file:///deps/tool\n"
               "pytest==8.4.2\n    # from https://pypi.org/simple\n")

    def test_each_pin_is_fetched_from_the_index_the_resolver_named_and_from_no_other(self):
        self.assertEqual(wheels_by_index.by_index(self.LOCATED), {
            "https://pypi.org/simple": ["numpy==2.3.4", "pytest==8.4.2"],
            "https://download.pytorch.org/whl/cpu": ["torch==2.15.0+cpu"],
            "": ["local-tool @ file:///deps/tool"]})
        command = wheels_by_index.wheel_command("https://download.pytorch.org/whl/cpu", ["torch==2.15.0+cpu"], "/w")
        self.assertEqual(command[-3:], ["--index-url", "https://download.pytorch.org/whl/cpu", "torch==2.15.0+cpu"])
        self.assertNotIn("--extra-index-url", command)
        self.assertNotIn("--index-url", wheels_by_index.wheel_command("", ["local-tool @ file:///deps/tool"], "/w"))

    def test_the_installers_settings_are_set_before_the_install_and_reach_the_first_stage_only(self):
        cfg = load_repo_config("Arunjay4213/MadHacks")
        self.assertEqual(cfg.install_env, {"UV_TORCH_BACKEND": "cpu"})
        self.assertNotIn("--torch-backend", " ".join(cfg.install_command))
        prepared = images.dockerfile(cfg, "2026-06-01T00:00:00Z")
        self.assertLess(prepared.index('ENV UV_TORCH_BACKEND="cpu"\n'), prepared.index("uv pip install"))
        first_stage, agent_stage = images.bare_dockerfile(cfg, "prepared:tag").split(f"\nFROM {cfg.base_image}\n")
        self.assertTrue(first_stage.startswith("FROM prepared:tag AS source\n"))
        self.assertIn("--emit-index-annotation", first_stage)
        self.assertIn(Path(wheels_by_index.__file__).read_text(), first_stage)
        self.assertNotIn("UV_TORCH_BACKEND", agent_stage)

    def test_a_config_with_no_installer_setting_builds_the_prepared_image_it_built_before(self):
        cfg = load_repo_config("Arunjay4213/MadHacks")
        without = images.dockerfile(dataclasses.replace(cfg, install_env={}), "2026-06-01T00:00:00Z")
        self.assertEqual(without, images.dockerfile(cfg, "2026-06-01T00:00:00Z").replace('ENV UV_TORCH_BACKEND="cpu"\n', ""))
        for repo in ("getmoto/moto", "cloud-custodian/cloud-custodian", "conan-io/conan", "zarr-developers/zarr-python",
                     "marshmallow-code/marshmallow"):
            self.assertEqual(load_repo_config(repo).install_env, {}, repo)


class Sessions(unittest.TestCase):
    def test_the_same_task_and_attempt_in_two_runs_get_different_container_labels(self):
        self.assertNotEqual(agent.new_session("repo-1", "attempt-1"), agent.new_session("repo-1", "attempt-1"))


class SetupEffort(unittest.TestCase):
    def test_counts_what_came_before_the_first_test_run(self):
        calls = [
            call("ModuleNotFoundError: No module named 'boto3'", code=1, seconds=0.5),
            call("ImportError: Error importing plugin \"pytest_recording\": No module named 'pytest_recording'", seconds=20.0),
            call("no tests ran in 0.01s", code=5, seconds=1.0),
            call("3 passed, 1 failed in 2.10s", code=1, seconds=3.0),
            call("4 passed in 2.00s"),
        ]
        self.assertEqual(agentcall.setup_effort(calls), {
            "first_test_run_call": 4, "calls_before_first_test_run": 3, "calls_not_exit_0_before_first_test_run": 2,
            "seconds_in_calls_before_first_test_run": 21.5, "calls_with_missing_module": 2,
        })

    def test_a_coloured_summary_is_a_test_run(self):
        # moto sets `--color=yes`; this is the summary of a real call in the first smoke test, which was not seen.
        coloured = "\x1b[32m\x1b[32m\x1b[1m116 passed\x1b[0m\x1b[32m in 4.43s\x1b[0m\x1b[0m\n"
        self.assertEqual(sandbox.pytest_counts(coloured), {"passed": 116})
        self.assertEqual(agentcall.setup_effort([call(coloured)])["first_test_run_call"], 1)

    def test_no_test_run(self):
        self.assertEqual(agentcall.setup_effort([call("error", code=1)])["first_test_run_call"], None)


if __name__ == "__main__":
    unittest.main()
