"""The merge gate as a second outcome, on made-up attempts. No container, no agent and no model call.

Nothing here is a result.
"""

import dataclasses
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from blamingo_engine import gate, git, hooks
from blamingo_engine.config import expand, load_repo_config
from blamingo_engine.images import Image, ImageScope
from blamingo_engine.prove import judge
from blamingo_engine.report import NO_GATE_RESULT, comparison, render_comparison
from blamingo_engine.sandbox import ContainerRun, TestOutcome
from blamingo_engine.states import GateDrop, GateState, ImageState, JudgedOutcome, RunEnd
from blamingo_engine.store import RunPaths

ZARR = load_repo_config("zarr-developers/zarr-python")
NOTE = "diff --git a/changes/1.bugfix.md b/changes/1.bugfix.md\nnew file mode 100644\n--- /dev/null\n+++ b/changes/1.bugfix.md\n@@ -0,0 +1 @@\n+Fixed.\n"
CODE = "diff --git a/src/x.py b/src/x.py\n--- a/src/x.py\n+++ b/src/x.py\n@@ -1 +1 @@\n-a\n+b\n"


def attempt(label: str, number: int, tests: str, gate_state: GateState | None) -> dict:
    """`tests` is P or F. `gate_state` None is an attempt from before the gate, with no record."""
    made = {"id": f"{label}-{number}", "label": label, "number": number, "model": "synthetic",
            "status": {"state": "Graded", "outcome": "Pass" if tests == "P" else "Fail"},
            "cost": {"kind": "Measured", "usd": 0.02}, "diff": CODE + (NOTE if gate_state is GateState.PASSED else "")}
    if gate_state is not None:
        outcome = "Passed" if gate_state is GateState.PASSED else "Failed"
        made["gate_check"] = {"state": gate_state, "definition_sha256": gate.definition_sha256(ZARR),
                              "checks": [{"name": "release-note", "outcome": outcome}]}
    return made


def task(number: int, attempts: list[dict]) -> dict:
    return {"id": f"repo-{number}", "status": {"state": "Validated"}, "attempts": attempts,
            "prompt": {"title": "Fix it", "body": "It is broken."}, "gold_patch": CODE + NOTE,
            "gate": {"definition_sha256": gate.definition_sha256(ZARR),
                     "checks": [{"name": check.name, "applies": True, "base": {"outcome": "Passed"}} for check in ZARR.gate]}}


class GateAsAnOutcome(unittest.TestCase):
    def tasks(self) -> list[dict]:
        # The arm `none` passes the tests and never the gate; the arm `fix` passes both in every task.
        return [task(n, [attempt("none", 1, "P", GateState.FAILED), attempt("fix", 1, "P", GateState.PASSED)])
                for n in range(6)]

    def test_the_tests_outcome_is_what_it_was(self):
        c = comparison(self.tasks(), ["none", "fix"])
        self.assertEqual(c["outcome"], JudgedOutcome.TESTS)
        self.assertEqual([c["per_arm"][arm]["matched"]["attempts_passed"] for arm in ("none", "fix")], [6, 6])

    def test_a_pass_of_the_tests_that_fails_the_gate_is_no_pass_of_both(self):
        c = comparison(self.tasks(), ["none", "fix"], outcome=JudgedOutcome.TESTS_AND_GATE)
        self.assertEqual([c["per_arm"][arm]["matched"]["attempts_passed"] for arm in ("none", "fix")], [0, 6])
        self.assertEqual(c["against_first_arm"]["fix"]["attempts_passed_gap"], 6)
        self.assertAlmostEqual(c["against_first_arm"]["fix"]["permutation_test_p"], 2 / 2 ** 6)
        self.assertIn("outcome judged: TestsAndGate", render_comparison(c))

    def test_the_gate_outcome_does_not_read_the_tests(self):
        tasks = [task(0, [attempt("none", 1, "F", GateState.PASSED), attempt("fix", 1, "P", GateState.FAILED)])]
        c = comparison(tasks, ["none", "fix"], outcome=JudgedOutcome.GATE)
        self.assertEqual([c["per_arm"][arm]["matched"]["attempts_passed"] for arm in ("none", "fix")], [1, 0])

    def test_an_attempt_with_no_gate_record_is_neither_a_pass_nor_a_fail(self):
        tasks = [task(0, [attempt("none", 1, "P", None), attempt("fix", 1, "P", GateState.PASSED)]),
                 task(1, [attempt("none", 1, "P", GateState.NOT_COMPLETED), attempt("fix", 1, "P", GateState.PASSED)]),
                 task(2, [attempt("none", 1, "P", GateState.FAILED), attempt("fix", 1, "P", GateState.PASSED)])]
        c = comparison(tasks, ["none", "fix"], outcome=JudgedOutcome.TESTS_AND_GATE)
        self.assertEqual((c["cells"], c["matched_cells"]), (3, 1))
        self.assertEqual([u["states"]["none"] for u in c["unmatched_cells"]],
                         [f"{NO_GATE_RESULT}(NotRecorded)", f"{NO_GATE_RESULT}(NotCompleted)"])
        self.assertEqual(c["per_arm"]["none"]["gate_states"], {"Failed": 1, "NotCompleted": 1, "NotRecorded": 1})
        # Judged on the tests, the same attempts are all counted.
        self.assertEqual(comparison(tasks, ["none", "fix"])["matched_cells"], 3)


PRE_COMMIT = """\
repos:
  - repo: https://github.com/astral-sh/ruff-pre-commit
    rev: v0.17.3
    hooks:
      - id: ruff-check
        args: ["--fix", "--show-fixes"]
      - id: ruff-format
  - repo: local
    hooks:
      - id: mypy
        entry: uv run --frozen mypy
        pass_filenames: false
        always_run: true
"""
# tox's ruff hooks at its newest base, with the section only pre-commit.ci reads.
TOX_PRE_COMMIT = """ci:
  autoupdate_schedule: quarterly
repos:
  - repo: https://github.com/astral-sh/ruff-pre-commit
    rev: "c0f278f1254ccc8fb09676bcdb8d847e7db493e5" # frozen: v0.17.4
    hooks:
      - id: ruff-check
        priority: 5
        args: ["--fix", "--unsafe-fixes", "--exit-non-zero-on-fix"]
  - repo: https://github.com/astral-sh/ruff-pre-commit
    rev: "c0f278f1254ccc8fb09676bcdb8d847e7db493e5" # frozen: v0.17.4
    hooks:
      - id: ruff-format
        priority: 7
"""
# The pinned ruff the image installs into the prepared environment, as `signals --lint` runs it.
RUFF = "/opt/venv/bin/ruff"


def unlisted(checkout: Path, command: list[str]) -> list[str]:
    """A command that reads its paths from a file of the checkout, as the command with those paths after it."""
    if command[:4] != ["/usr/local/bin/python3", "-I", "-c", getattr(hooks, "FILE_LIST_RUNNER", None)]:
        return command
    paths = (checkout / command[4]).read_text(encoding="utf-8", errors="surrogateescape").split("\0")
    return [*command[6:], *(p for p in paths if p)]


class HookChecks(unittest.TestCase):
    """zarr-python's ruff check, ruff format and mypy hooks as gate checks, with the container and the image faked."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.checkout = Path(self.tmp.name)
        (self.checkout / "src").mkdir()
        (self.checkout / "src/x.py").write_text("x = 1\n")
        self.paths = RunPaths(Path(self.tmp.name) / "run")
        self.commands: list[tuple[str, list[str]]] = []
        self.argv: list[list[str]] = []
        self.answer = ContainerRun(RunEnd.EXITED, 0, "", "", "", 1.0)
        self.config = PRE_COMMIT
        lint_image = Image("k", "blamingo-lint/zarr:k", ImageState.READY, "", "sha256:1")
        for target, fake in (("gate.run_container", self.run_container),
                             ("gate.hooks.pre_commit_config", lambda mirror, commit: self.config),
                             # No mirror here: pre-commit.ci runs where the config has its section.
                             ("gate.hooks.pre_commit_ci_runs", lambda mirror, commit, text: "\nci:" in f"\n{text}"),
                             ("gate.ensure_lint_image", lambda *args: lint_image)):
            patcher = mock.patch(f"blamingo_engine.{target}", fake)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)

    def run_container(self, cfg, tag, checkout, command, timeout, session) -> ContainerRun:
        self.commands.append((tag, unlisted(checkout, command)))
        self.argv.append(command)
        return self.answer

    def hook(self, name: str, changed: list[str]) -> dict:
        check = next(c for c in ZARR.gate if c.name == name)
        return gate._run_hook(ZARR, self.paths, {"base_commit": "b"}, "blamingo-env/zarr:p", check, self.checkout,
                              changed, ImageScope(keep=True), "engine")

    def test_zarr_gates_on_its_own_ruff_and_mypy_hooks(self):
        self.assertEqual([(c.name, c.hook) for c in ZARR.gate][2:],
                         [("ruff-check", "ruff-check"), ("ruff-format", "ruff-format"), ("mypy", "mypy")])
        for check in ZARR.gate[2:]:
            self.assertEqual((check.command, check.config_paths), ([], [".pre-commit-config.yaml", "pyproject.toml"]))

    def test_each_hook_runs_as_ci_runs_it_in_the_lint_image(self):
        self.hook("ruff-check", ["src/x.py", "changes/1.bugfix.md", "src/gone.py"])
        self.hook("ruff-format", ["src/x.py"])
        self.hook("mypy", ["src/x.py"])
        self.assertEqual(self.commands, [
            ("blamingo-lint/zarr:k", [RUFF, "check", "--force-exclude", "--no-fix", "--show-fixes", "src/x.py"]),
            ("blamingo-lint/zarr:k", [RUFF, "format", "--force-exclude", "--check", "src/x.py"]),
            ("blamingo-lint/zarr:k", ["/opt/lint/bin/python", "-m", "mypy"])])

    def test_every_entry_of_a_hook_runs_on_its_own_files_and_the_worst_exit_decides(self):
        # mne-python's ruff-check hook has an entry for mne/ and one for examples/, each with its own files and args.
        self.config = PRE_COMMIT.replace(
            '      - id: ruff-check\n        args: ["--fix", "--show-fixes"]\n',
            '      - id: ruff-check\n        args: ["--fix"]\n        files: ^mne/\n'
            '      - id: ruff-check\n        args: ["--ignore=D103", "--fix"]\n        files: ^examples/\n')
        for path in ("mne/x.py", "examples/y.py"):
            (self.checkout / path).parent.mkdir(exist_ok=True)
            (self.checkout / path).write_text("x = 1\n")
        answers = [ContainerRun(RunEnd.EXITED, 0, "", "", "", 1.0),
                   ContainerRun(RunEnd.EXITED, 1, "", "examples/y.py:1:1: D103", "", 2.0)]

        def run_container(cfg, tag, checkout, command, timeout, session) -> ContainerRun:
            self.commands.append((tag, unlisted(checkout, command)))
            return answers[len(self.commands) - 1]
        with mock.patch("blamingo_engine.gate.run_container", run_container):
            out = self.hook("ruff-check", ["mne/x.py", "examples/y.py", "src/x.py"])
        check = [RUFF, "check", "--force-exclude", "--no-fix"]
        self.assertEqual(self.commands, [("blamingo-lint/zarr:k", [*check, "mne/x.py"]),
                                         ("blamingo-lint/zarr:k", [*check, "--ignore=D103", "examples/y.py"])])
        self.assertEqual((out["outcome"], out["seconds"]), (TestOutcome.FAILED, 3.0))
        self.assertIn("D103", out["output_tail"])

    def test_a_hook_whose_entries_name_no_changed_file_passes_and_runs_nothing(self):
        self.config = PRE_COMMIT.replace('args: ["--fix", "--show-fixes"]', 'files: ^mne/')
        self.assertEqual(self.hook("ruff-check", ["src/x.py"])["outcome"], TestOutcome.PASSED)
        self.assertEqual(self.commands, [])

    def test_each_entry_and_fix_of_a_whole_tree_gets_its_paths_through_a_file(self):
        # mne-python's base check, 2026-11-19: four fixes and three ruff-check entries over ~1,500 files in one
        # `sh -c` string failed to start (`Argument list too long`): one argument may hold at most 128 KiB.
        self.config = "ci:\n  autofix_prs: true\n" + PRE_COMMIT.replace(
            '      - id: ruff-check\n        args: ["--fix", "--show-fixes"]\n',
            '      - id: ruff-check\n        args: ["--fix"]\n        files: ^mne/\n'
            '      - id: ruff-check\n        args: ["--fix", "--preview"]\n        files: ^mne/\n')
        (self.checkout / "mne").mkdir()
        many = [f"mne/a_long_module_name_for_the_whole_tree_{n:05}.py" for n in range(3000)]
        for path in many:
            (self.checkout / path).write_text("x = 1\n")
        self.hook("ruff-check", many)
        self.assertLess(max(sum(len(arg.encode()) for arg in command) for command in self.argv), 16 * 1024)
        self.assertEqual([command[:4] for _, command in self.commands], [
            [RUFF, "check", "--force-exclude", "--fix"], [RUFF, "check", "--force-exclude", "--fix"],
            [RUFF, "format", "--force-exclude", "mne/a_long_module_name_for_the_whole_tree_00000.py"],
            [RUFF, "check", "--force-exclude", "--no-fix"], [RUFF, "check", "--force-exclude", "--no-fix"]])

    def test_the_bot_fixes_each_entry_on_its_own_files_first(self):
        self.config = "ci:\n  autofix_prs: true\n" + PRE_COMMIT.replace(
            '      - id: ruff-check\n        args: ["--fix", "--show-fixes"]\n',
            '      - id: ruff-check\n        args: ["--fix"]\n        files: ^mne/\n')
        (self.checkout / "mne").mkdir()
        (self.checkout / "mne/x.py").write_text("x = 1\n")
        self.hook("ruff-check", ["mne/x.py", "src/x.py"])
        self.assertEqual([command for _, command in self.commands], [
            [RUFF, "check", "--force-exclude", "--fix", "mne/x.py"],
            [RUFF, "format", "--force-exclude", "mne/x.py", "src/x.py"],
            [RUFF, "check", "--force-exclude", "--no-fix", "mne/x.py"]])

    def test_where_pre_commit_ci_pushes_fixes_the_change_is_judged_after_them(self):
        # Audit of 2026-11-19, part 4, item 2 (tox_bot_fixes.py): hooks.py turned tox's `--fix` into `--no-fix`, so 4 of
        # 14 tox baseline attempts failed a ruff check that pre-commit.ci fixes itself on the pull request.
        self.config = TOX_PRE_COMMIT
        self.hook("ruff-check", ["src/x.py"])
        # The fixes and then the check, on the same checkout, each in a container of its own.
        self.assertEqual([command for _, command in self.commands], [
            [RUFF, "check", "--force-exclude", "--fix", "--unsafe-fixes", "--exit-non-zero-on-fix", "src/x.py"],
            [RUFF, "format", "--force-exclude", "src/x.py"],
            [RUFF, "check", "--force-exclude", "--no-fix", "--unsafe-fixes", "--exit-non-zero-on-fix", "src/x.py"]])
        self.assertTrue(hooks.bot_fixes(TOX_PRE_COMMIT, ci_runs=True))
        # zarr-python turns the bot's fixes off; a repo pre-commit.ci does not run on gets none.
        self.assertFalse(hooks.bot_fixes(PRE_COMMIT.replace("repos:", "ci:\n  autofix_prs: false\nrepos:"), ci_runs=True))
        self.assertFalse(hooks.bot_fixes(PRE_COMMIT, ci_runs=False))

    def test_no_argument_holds_the_file_list_of_a_whole_tree(self):
        # mne-python's base check, 2026-11-19: the fixes and the check over ~1,500 files in one `sh -c` string failed to
        # start (`Argument list too long`); Linux allows 128 KiB per argument and about 2 MB for all of them.
        self.config = TOX_PRE_COMMIT
        many = [f"src/a_long_module_name_for_a_whole_tree_of_files_{n:05}.py" for n in range(6000)]
        for path in many:
            (self.checkout / path).write_text("x = 1\n")
        self.hook("ruff-check", many)
        self.assertGreater(sum(len(p) + 1 for p in many), 2 * 128 * 1024)
        self.assertLess(max(sum(len(arg.encode()) for arg in command) for command in self.argv), 16 * 1024)
        self.assertEqual([command[-6000:] for _, command in self.commands], [sorted(many)] * 3)
        # The runner itself, on the host with a stand-in command: every path once, in batches of at most the limit.
        argv = self.argv[-1]
        printer = [sys.executable, "-c", "import sys; print(len(sys.argv) - 1, sum(len(a) + 1 for a in sys.argv[1:]))"]
        done = subprocess.run([sys.executable, *argv[1:6], *printer], cwd=self.checkout, capture_output=True, text=True)
        batches = [tuple(map(int, line.split())) for line in done.stdout.splitlines()]
        self.assertEqual((done.returncode, sum(n for n, _ in batches)), (0, 6000))
        self.assertTrue(len(batches) > 1 and all(size <= hooks.FILE_LIST_BATCH_BYTES for _, size in batches))
        failing = [sys.executable, "-c", "import sys; sys.exit(2 if any('00007' in a for a in sys.argv) else 1)"]
        self.assertEqual(subprocess.run([sys.executable, *argv[1:6], *failing], cwd=self.checkout).returncode, 2,
                         "the worst exit of the batches")

    def test_a_file_name_that_is_not_utf_8_reaches_the_tool_as_its_bytes(self):
        # The review of 2026-11-19, item I (v7_non_utf8_name.py): a change that adds `pkg/caf\xe9.py` (a Latin-1 name)
        # gave "diff did not apply", because the list of paths was written as UTF-8 and the name has no UTF-8 form.
        name = os.fsdecode(b"src/caf\xe9.py")
        (self.checkout / name).write_text("x = 1\n")
        self.assertEqual(self.hook("ruff-check", [name])["outcome"], TestOutcome.PASSED)
        printer = [sys.executable, "-c", "import os, sys; sys.stdout.buffer.write(b'|'.join(map(os.fsencode, sys.argv[1:])))"]
        done = subprocess.run([sys.executable, *self.argv[-1][1:6], *printer], cwd=self.checkout, capture_output=True)
        self.assertEqual((done.returncode, done.stdout), (0, b"src/caf\xe9.py"))

    def test_mypy_fails_on_an_error_in_any_file_and_runs_on_every_change(self):
        # Its hook has `always_run: true`, so it runs on a change with no Python file too.
        self.answer = ContainerRun(RunEnd.EXITED, 1, "", "src/zarr/_cli/cli.py:3: error: Untyped decorator\n", "", 9.0)
        self.assertEqual(self.hook("mypy", ["changes/1.bugfix.md"])["outcome"], TestOutcome.FAILED)
        self.answer = ContainerRun(RunEnd.EXITED, 0, "", "Success: no issues found\n", "", 9.0)
        self.assertEqual(self.hook("mypy", ["src/x.py"])["outcome"], TestOutcome.PASSED)
        self.assertEqual(len(self.commands), 2)

    def test_a_crash_fails_and_a_time_out_is_infrastructure(self):
        self.answer = ContainerRun(RunEnd.EXITED, 2, "", "error: invalid config", "", 1.0)
        self.assertEqual(self.hook("ruff-check", ["src/x.py"])["outcome"], TestOutcome.FAILED)
        self.answer = ContainerRun(RunEnd.TIMED_OUT, -1, "600s", "", "", 600.0)
        self.assertEqual(self.hook("mypy", ["src/x.py"])["outcome"], TestOutcome.TIMED_OUT)

    def test_no_python_file_passes_and_runs_nothing(self):
        self.assertEqual(self.hook("ruff-format", ["changes/1.bugfix.md"])["outcome"], TestOutcome.PASSED)
        self.assertEqual(self.commands, [])

    def test_a_hook_the_base_config_lacks_cannot_run(self):
        self.config = "repos: []\n"
        with self.assertRaises(gate.HookNotInConfig):
            self.hook("mypy", [])

    def fairness(self, fails: set[tuple[str, str]]) -> dict:
        """The gate record when the checks named with a label (`human` or `base`) fail; ruff-format has no hook."""
        def run_check(cfg, paths, task, tag, check, patches, left_out, label, scope) -> dict:
            if check.name == "ruff-format":
                raise gate.HookNotInConfig("no ruff-format hook")
            failed = (check.name, label) in fails
            return {"outcome": TestOutcome.FAILED if failed else TestOutcome.PASSED,
                    "run": {"kind": "Exited", "code": 1 if failed else 0}, "seconds": 1.0, "output_tail": ""}
        with mock.patch("blamingo_engine.gate._run_check", run_check):
            record = gate.fairness(ZARR, self.paths, {"gold_patch": CODE, "test_patch": ""}, "t", ImageScope(keep=True))
        return {c["name"]: c.get("dropped") for c in record["checks"]}

    def test_fairness_drops_by_name_what_the_human_change_fails(self):
        self.assertEqual(self.fairness({("mypy", "human")}),
                         {"changelog-entries": None, "release-note": None, "ruff-check": None,
                          "ruff-format": GateDrop.HOOK_NOT_IN_CONFIG, "mypy": GateDrop.HUMAN_CHANGE_FAILS})

    def test_fairness_drops_a_hook_the_base_commit_fails_and_keeps_a_command_check(self):
        # CI's main branch is clean, so a hook that fails with no change says nothing of a change. The release note
        # fails at every base commit, which changes nothing.
        dropped = self.fairness({("mypy", "base"), ("release-note", "base")})
        self.assertEqual((dropped["mypy"], dropped["release-note"]), (GateDrop.BASE_FAILS, None))

    def test_a_command_check_over_the_whole_tree_is_dropped_where_the_base_commit_fails_it(self):
        # cloud-custodian's `make lint` runs ruff over c7n, tests and tools, so a failure at the base is not the change's.
        whole_tree = dataclasses.replace(ZARR, gate=[dataclasses.replace(ZARR.gate[0], base_must_pass=True), ZARR.gate[1]])
        def run_check(cfg, paths, task, tag, check, patches, left_out, label, scope) -> dict:
            failed = label == "base"
            return {"outcome": TestOutcome.FAILED if failed else TestOutcome.PASSED,
                    "run": {"kind": "Exited", "code": 1 if failed else 0}, "seconds": 1.0, "output_tail": ""}
        with mock.patch("blamingo_engine.gate._run_check", run_check):
            record = gate.fairness(whole_tree, self.paths, {"gold_patch": CODE, "test_patch": ""}, "t", ImageScope(keep=True))
        self.assertEqual({c["name"]: c.get("dropped") for c in record["checks"]},
                         {"changelog-entries": GateDrop.BASE_FAILS, "release-note": None})

    def test_whether_a_check_must_pass_at_the_base_names_the_gate(self):
        changed = dataclasses.replace(ZARR, gate=[dataclasses.replace(ZARR.gate[0], base_must_pass=True), *ZARR.gate[1:]])
        self.assertNotEqual(gate.definition_sha256(changed), gate.definition_sha256(ZARR))


class TheEnvironmentNamesTheGate(unittest.TestCase):
    """Issue #275, item 1: a gate record made before the environment of its checks changed is stale by its name."""

    def changes_the_name(self, cfg, change) -> bool:
        before = gate.definition_sha256(cfg)
        return gate.definition_sha256(change(cfg)) != before

    def test_every_part_of_the_prepared_image_names_the_gate(self):
        changes = {
            "install_command": lambda c: dataclasses.replace(c, install_command=[*c.install_command, "--no-dev"]),
            "the base image and its Python": lambda c: dataclasses.replace(
                c, base_image="python:3.13-slim@sha256:" + "0" * 64),
            "system_packages": lambda c: dataclasses.replace(c, system_packages=["git"]),
            "install_env": lambda c: dataclasses.replace(c, install_env={"UV_INDEX_URL": "https://example.org/simple"}),
            "dependency_files": lambda c: dataclasses.replace(c, dependency_files=[*c.dependency_files, "setup.cfg"]),
            "the container's variables": lambda c: dataclasses.replace(c, env={**c.env, "PYTHONPATH": "{checkout}"}),
            "the files written into a checkout": lambda c: dataclasses.replace(c, checkout_files={"VERSION": "1"}),
        }
        # zarr-python's checks run in the CI lint image, cloud-custodian's command checks in the prepared image.
        for repo in ("zarr-developers/zarr-python", "cloud-custodian/cloud-custodian"):
            cfg = load_repo_config(repo)
            for name, change in changes.items():
                with self.subTest(repo=repo, part=name):
                    self.assertTrue(self.changes_the_name(cfg, change))

    def test_the_lint_image_names_the_gate_where_a_check_runs_in_it(self):
        sentry = load_repo_config("getsentry/sentry-python")
        self.assertFalse(any(check.hook for check in sentry.gate), "sentry-python's checks are command checks")
        for cfg in (ZARR, sentry):
            with self.subTest(repo=cfg.repo):
                self.assertTrue(self.changes_the_name(cfg, lambda c: dataclasses.replace(
                    c, lint_install_command=[*c.lint_install_command, "--all-extras"])))
                # The engine's own recipe of the layer: a line of the CI environment, and the shim of a gated tool.
                before = gate.definition_sha256(cfg)
                with mock.patch.object(hooks, "LINT_HTTP_TIMEOUT_SECONDS", hooks.LINT_HTTP_TIMEOUT_SECONDS + 1):
                    self.assertNotEqual(gate.definition_sha256(cfg), before)
                with mock.patch.object(hooks, "MYPY_SHIM", {**hooks.MYPY_SHIM, "__init__.py": ""}):
                    self.assertNotEqual(gate.definition_sha256(cfg), before)
        # A hook check runs in the lint image with no CI environment too (tox), with the project's own commands.
        tox = load_repo_config("tox-dev/tox")
        before = gate.definition_sha256(tox)
        script = hooks.console_script
        with mock.patch.object(hooks, "console_script", lambda entry: script(entry) + "# changed\n"):
            self.assertNotEqual(gate.definition_sha256(tox), before)

    def test_the_lint_image_does_not_name_a_gate_that_never_runs_in_it(self):
        custodian = load_repo_config("cloud-custodian/cloud-custodian")
        self.assertFalse(gate.agent_uses_lint_image(custodian))
        before = gate.definition_sha256(custodian)
        with mock.patch.object(hooks, "LINT_HTTP_TIMEOUT_SECONDS", hooks.LINT_HTTP_TIMEOUT_SECONDS + 1):
            self.assertEqual(gate.definition_sha256(custodian), before)

    def test_where_a_check_or_its_rule_is_written_does_not_name_the_gate(self):
        for field in ("source", "rule_file", "rule_section", "signal"):
            with self.subTest(field=field):
                self.assertFalse(self.changes_the_name(ZARR, lambda c: dataclasses.replace(
                    c, gate=[dataclasses.replace(c.gate[0], **{field: "elsewhere"}), *c.gate[1:]])))


class CommandChecks(unittest.TestCase):
    def test_a_command_check_is_given_the_pull_request_number(self):
        # mne-python's CI checks that a changelog fragment's name holds the pull request's number (verify_pr_number).
        check = dataclasses.replace(ZARR.gate[0], command=["{python}", "check.py", "{pr_number}", "{changed_files}"])
        seen: list[list[str]] = []

        def run_container(cfg, tag, checkout, command, timeout, session) -> ContainerRun:
            seen.append(command)
            return ContainerRun(RunEnd.EXITED, 0, "", "", "", 1.0)
        lint = Image("k", "blamingo-lint/zarr:k", ImageState.READY, "", "sha256:1")
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch("blamingo_engine.gate.run_container", run_container), \
                mock.patch("blamingo_engine.gate.lint_image", lambda *args: lint), \
                mock.patch("blamingo_engine.gate.git.materialize"), \
                mock.patch("blamingo_engine.gate.git.apply_patch", return_value=(True, "")), \
                mock.patch("blamingo_engine.gate.git.remove_checkout"):
            gate._run_check(ZARR, RunPaths(Path(tmp)), {"id": "t", "base_commit": "b", "pr": {"number": 14561}}, "tag",
                            check, [CODE], [], "human", ImageScope(keep=True))
        self.assertEqual(seen, [["/opt/venv/bin/python", "check.py", "14561", "src/x.py"]])

    def test_a_command_check_runs_in_the_ci_lint_image_where_the_repo_has_one(self):
        # Issue #226: sentry-python's gate runs its CI's ruff and mypy as command checks; they and the agent must use
        # the one image where every name of those tools is CI's.
        sentry = load_repo_config("getsentry/sentry-python")
        lint = Image("k", "blamingo-lint/sentry:k", ImageState.READY, "", "sha256:1")
        tags: list[str] = []

        def run_container(cfg, tag, checkout, command, timeout, session) -> ContainerRun:
            tags.append(tag)
            return ContainerRun(RunEnd.EXITED, 0, "", "", "", 1.0)
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch("blamingo_engine.gate.run_container", run_container), \
                mock.patch("blamingo_engine.gate.lint_image", lambda *args: lint), \
                mock.patch("blamingo_engine.gate.git.materialize"), \
                mock.patch("blamingo_engine.gate.git.apply_patch", return_value=(True, "")), \
                mock.patch("blamingo_engine.gate.git.remove_checkout"):
            task = {"id": "t", "base_commit": "b", "pr": {"number": 1}}
            for check in sentry.gate:
                gate._run_check(sentry, RunPaths(Path(tmp)), task, "blamingo-env/sentry:p", check, [CODE], [], "human",
                                ImageScope(keep=True))
        self.assertEqual(tags, ["blamingo-lint/sentry:k"] * 4)
        self.assertTrue(gate.agent_uses_lint_image(sentry))


class ImagesOnTop(unittest.TestCase):
    def test_an_image_built_on_another_is_released_with_it_and_first(self):
        removed: list[str] = []
        with mock.patch("blamingo_engine.images._docker", lambda *args: removed.append(args[-1])), \
                mock.patch("blamingo_engine.images.clear_build_cache"), \
                mock.patch("blamingo_engine.images.disk_summary", lambda: ""):
            scope = ImageScope(keep=False, built=["env:p", "lint:k"], children={"env:p": ["lint:k"]})
            scope.release("env:p")
        self.assertEqual(removed, ["lint:k", "env:p"])
        self.assertEqual((scope.built, scope.children), ([], {}))


class GateRecords(unittest.TestCase):
    def test_only_a_repo_with_gate_tables_has_a_gate(self):
        self.assertEqual([check.name for check in ZARR.gate],
                         ["changelog-entries", "release-note", "ruff-check", "ruff-format", "mypy"])
        self.assertEqual(load_repo_config("getmoto/moto").gate, [])
        self.assertFalse(gate.is_current(load_repo_config("getmoto/moto"), task(0, [])))

    def test_a_record_made_with_another_gate_is_not_current(self):
        made = task(0, [])
        self.assertTrue(gate.is_current(ZARR, made))
        made["gate"]["definition_sha256"] = "another"
        self.assertFalse(gate.is_current(ZARR, made))
        self.assertFalse(gate.is_current(ZARR, {"id": "repo-1"}))

    def test_the_summary_counts_the_signal_for_the_human_changes_and_per_label(self):
        tasks = [task(n, [attempt("none", 1, "P", GateState.FAILED), attempt("fix", 1, "P", GateState.PASSED)])
                 for n in range(4)]
        tasks[0]["prompt"]["body"] = "Changes documented as a new file in `changes/`"
        text = gate.summary(ZARR, tasks, "changes/")
        self.assertIn("release-note: the human change passes in 4/4 (100%) tasks", text)
        self.assertIn("human changes that touch a file under changes/: 4/4 (100%)", text)
        none, fix = text.split("label none")[1], text.split("label fix")[1].split("label none")[0]
        self.assertIn("release-note: passed in 0/4 (0%)", none)
        self.assertIn("where the prompt has `changes/`: 0/1 (0%)", none)
        self.assertIn("release-note: passed in 4/4 (100%)", fix)
        self.assertIn("where the prompt does not have `changes/`: 3/3 (100%)", fix)


class GateRecordRemade(unittest.TestCase):
    """Issue #256, item 5, the reviewer's `v03_gate_definition.py`, cases 5 and 5b: a task's gate record with a `NotRun`
    drop is made again by the next `gate`, and attempts graded under the old one kept their results. Two arms under one
    definition were then graded on different checks: Rejected(PassRateLower) one way and Accepted the other."""

    OLD, NEW = "2026-11-18T00:00:00+00:00", "2026-11-19T00:00:00+00:00"

    def remade(self, early_label: str) -> list[dict]:
        definition = gate.definition_sha256(ZARR)
        tasks = []
        for i in range(25):
            fails = i < 12
            attempts = []
            for number in (1, 2, 3):
                for label in ("none", "fix"):
                    made = attempt(label, number, "P", GateState.PASSED)
                    if label == early_label:
                        # Graded while mypy had not run on the human change, so it was dropped for the task.
                        made["gate_check"] = {"definition_sha256": definition, "at": self.OLD, "state": "Passed",
                                              "checks": [{"name": "ruff-check", "outcome": "Passed"}],
                                              "not_applicable": [{"name": "mypy", "dropped": "NotRun"}] if fails else []}
                    else:
                        made["gate_check"] = {"definition_sha256": definition, "at": self.NEW,
                                              "state": "Failed" if fails else "Passed",
                                              "checks": [{"name": "ruff-check", "outcome": "Passed"},
                                                         {"name": "mypy", "outcome": "Failed" if fails else "Passed"}]}
                    attempts.append(made)
            made_task = task(i, attempts)
            made_task["gate"]["at"] = "2026-11-18T12:00:00+00:00"
            tasks.append(made_task)
        return tasks

    def test_attempts_graded_under_a_record_made_again_since_have_no_gate_result(self):
        for early in ("none", "fix"):
            with self.subTest(graded_early=early):
                c = comparison(self.remade(early), ["none", "fix"], 3, outcome=JudgedOutcome.GATE)
                self.assertEqual(c["matched_cells"], 0)
                self.assertEqual(c["per_arm"][early]["gate_states"], {"RecordRemade": 75})
                self.assertEqual(judge(c)["verdict"], "Inconclusive")

    def test_gate_grades_again_every_attempt_of_a_task_whose_record_it_makes_again(self):
        definition = gate.definition_sha256(ZARR)
        old = {"definition_sha256": definition, "at": self.OLD, "image": "old",
               "checks": [{"name": c.name, "applies": c.name != "mypy", **({"dropped": "NotRun"} if c.name == "mypy" else {})}
                          for c in ZARR.gate]}
        graded = {"definition_sha256": definition, "at": "2026-11-18T01:00:00+00:00", "state": "Passed", "checks": []}
        with tempfile.TemporaryDirectory() as directory:
            paths = RunPaths(Path(directory) / "o__r" / "v1")
            paths.tasks.mkdir(parents=True)
            made = {**task(0, [{**attempt(label, 1, "P", None), "gate_check": graded} for label in ("none", "fix", "other")]),
                    "gate": old, "base_commit": "abc"}
            paths.task_file("repo-0").write_text(json.dumps(made))
            paths.run_file.write_text(json.dumps({"repo": "o/r", "run_id": "v1"}))
            regraded = []

            def grade(cfg, paths_, task_, diff, label, tag, variant_paths, scope, session="engine"):
                regraded.append(label)
                return {"definition_sha256": definition, "at": "2026-11-19T01:00:00+00:00", "state": "Passed", "checks": []}

            new = {**old, "at": self.NEW, "checks": [{"name": c.name, "applies": True} for c in ZARR.gate]}
            ready = Image("key", "prepared:abc", ImageState.READY, "")
            with mock.patch("blamingo_engine.gate.fairness", lambda *args: new), \
                    mock.patch("blamingo_engine.gate.grade", grade), \
                    mock.patch("blamingo_engine.gate.image_key_at", lambda *args: "key"), \
                    mock.patch("blamingo_engine.gate.write_dependency_files"), \
                    mock.patch("blamingo_engine.gate.base_date", lambda *args: "2026-01-01"), \
                    mock.patch("blamingo_engine.gate.ensure_image", lambda *args: ready):
                gate.gate_stored(ZARR, paths, ["none"], mock.Mock(), 1)
            # Only `none` was named, and the attempts of the other labels were graded under the old record too.
            self.assertEqual(sorted(regraded), ["fix-1", "none-1", "other-1"])
            stored = json.loads(paths.task_file("repo-0").read_text())
            self.assertEqual({a["gate_check"]["at"] for a in stored["attempts"]}, {"2026-11-19T01:00:00+00:00"})


class RuffBaseCheck(unittest.TestCase):
    """Audit of 2026-11-19, part 4, item 6 (base_never_checked.py): real git, the container faked by a ruff that finds
    an unused import in pkg/dirty.py."""

    def test_the_base_check_of_a_ruff_hook_runs_over_the_tree_so_a_dirty_base_drops_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source"
            (source / "pkg").mkdir(parents=True)
            (source / "pkg/dirty.py").write_text("import os\n")
            (source / "pkg/clean.py").write_text("x = 1\n")
            (source / ".pre-commit-config.yaml").write_text(PRE_COMMIT)
            def run_git(*args: str, cwd: Path = source) -> str:
                return subprocess.run(["git", *git.SEAL_IDENTITY, *args], cwd=cwd, env=git.GIT_ENV, check=True,
                                      capture_output=True, text=True).stdout.strip()
            run_git("init", "--quiet", "--initial-branch", "main")
            run_git("add", "--all")
            run_git("commit", "--quiet", "-m", "base")
            paths = RunPaths(Path(tmp) / "runs" / "repo" / "v1")
            run_git("clone", "--quiet", "--bare", str(source), str(paths.mirror), cwd=Path(tmp))
            gold = ("diff --git a/pkg/clean.py b/pkg/clean.py\n--- a/pkg/clean.py\n+++ b/pkg/clean.py\n"
                    "@@ -1 +1 @@\n-x = 1\n+x = 2\n")
            task = {"id": "repo-1", "base_commit": run_git("rev-parse", "HEAD"), "gold_patch": gold, "test_patch": ""}
            ruff_check = next(c for c in ZARR.gate if c.name == "ruff-check")
            cfg = dataclasses.replace(ZARR, gate=[ruff_check], checkout_files={})
            seen: list[list[str]] = []
            def ruff(cfg_, tag, checkout, command, timeout, session) -> ContainerRun:
                seen.append(unlisted(checkout, command))
                return ContainerRun(RunEnd.EXITED, 1 if "pkg/dirty.py" in seen[-1] else 0, "", "", "", 1.0)
            lint = Image("k", "lint", ImageState.READY, "", "sha256:1")
            with mock.patch("blamingo_engine.gate.run_container", ruff), \
                    mock.patch("blamingo_engine.gate.ensure_lint_image", lambda *args: lint):
                record = gate.fairness(cfg, paths, task, "img", ImageScope(keep=True))
        entry = record["checks"][0]
        self.assertEqual(entry["human"]["files"], ["pkg/clean.py"])
        self.assertEqual(entry["base"]["files"], ["pkg/clean.py", "pkg/dirty.py"])
        self.assertEqual(entry.get("dropped"), GateDrop.BASE_FAILS)
        self.assertEqual(len(seen), 2)


TOX = load_repo_config("tox-dev/tox")
TOWNCRIER = ('[tool.towncrier]\ndirectory = "docs/changelog"\nfilename = "docs/changelog.rst"\n'
             + "".join(f'[[tool.towncrier.type]]\ndirectory = "{t}"\nname = "{t}"\n' for t in ("bugfix", "feature")))
# tox's own hook before 2026-10-26 (#4193), word for word.
CHANGELOGS_RST = """repos:
  - repo: local
    hooks:
      - id: changelogs-rst
        name: changelog filenames
        language: fail
        entry: "changelog files must be named ####.(breaking|deprecation|feature|bugfix|doc|packaging|contrib).rst"
        exclude: ^docs/changelog/(\\d+\\.(breaking|deprecation|feature|bugfix|doc|packaging|contrib).rst|template.jinja2)
        files: ^docs/changelog/
  - repo: meta
    hooks:
      - id: check-hooks-apply
"""


class ToxNews(unittest.TestCase):
    """tox's `news` command check, run with this Python in a made-up checkout."""

    def news(self, pre_commit: str | None, fragment: str) -> bool:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pyproject.toml").write_text(TOWNCRIER)
            (root / "docs/changelog").mkdir(parents=True)
            (root / "docs/changelog" / fragment).write_text("Fixed it.\n")
            if pre_commit is not None:
                (root / ".pre-commit-config.yaml").write_text(pre_commit)
            check = next(c for c in TOX.gate if c.name == "news")
            command = expand(check.command, {"python": sys.executable}, {"changed_files": [f"docs/changelog/{fragment}"]})
            return subprocess.run(command, cwd=root, capture_output=True, text=True).returncode == 0

    def test_a_name_the_bases_changelogs_rst_hook_fails_is_not_a_fragment(self):
        # Audit of 2026-11-19, part 4, item 5 (synthetic_gate.py cases 3 and 4): at the 70 bases with the hook, the
        # check passed `+fix-thing.bugfix.rst` and `anything.bugfix.rst`, which pre-commit.ci fails.
        self.assertTrue(self.news(CHANGELOGS_RST, "123.bugfix.rst"))
        self.assertFalse(self.news(CHANGELOGS_RST, "+fix-thing.bugfix.rst"))
        self.assertFalse(self.news(CHANGELOGS_RST, "anything.bugfix.rst"))

    def test_without_the_hook_a_descriptive_name_is_a_fragment(self):
        # The newer bases' docs/development.rst: "The fragment can use a descriptive name".
        self.assertTrue(self.news("repos: []\n", "fix-windows-quoting.bugfix.rst"))
        self.assertTrue(self.news(None, "+fix-thing.bugfix.rst"))
        self.assertFalse(self.news(None, "fix-thing.unknown.rst"))
        self.assertIn(".pre-commit-config.yaml", next(c for c in TOX.gate if c.name == "news").config_paths,
                      "the base's hook decides, not one the change edits")


if __name__ == "__main__":
    unittest.main()
