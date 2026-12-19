"""The signals of `signals` on made-up changes, and the table they make. No container, no agent and no model call.

Nothing here is a result.
"""

import dataclasses
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from blamingo_engine import hooks, signals
from blamingo_engine.config import GateCheck, load_repo_config
from blamingo_engine.sandbox import ContainerRun
from blamingo_engine.states import LintOutcome, RunEnd

ZARR = load_repo_config("zarr-developers/zarr-python")


def new_file(path: str, *lines: str) -> str:
    body = "".join(f"+{line}\n" for line in lines)
    return (f"diff --git a/{path} b/{path}\nnew file mode 100644\n--- /dev/null\n+++ b/{path}\n"
            f"@@ -0,0 +1,{len(lines)} @@\n{body}")


def edit(path: str, removed: list[str], added: list[str]) -> str:
    body = "".join(f"-{line}\n" for line in removed) + "".join(f"+{line}\n" for line in added)
    return f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -1,{len(removed)} +1,{len(added)} @@\n{body}"


NOTE = new_file("changes/1.bugfix.md", "Fixed.")
SOURCE = edit("src/zarr/x.py", ["def f(a):"], ["def f(a: int) -> int:", "def g(", "    b: str,", ") -> None:",
                                              "    warnings.warn('old', DeprecationWarning, stacklevel=2)"])
TEST = new_file("tests/test_x.py", "def test_f() -> None:", "    assert f(1) == 1")
UNTYPED = edit("src/zarr/x.py", [], ["def h(self, a, *args):", "    return a"])
EXPORT = edit("src/zarr/__init__.py", ['    "f",'], ['    "f",', '    "g",'])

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
        name: mypy
        language: system
        entry: uv run --frozen mypy
        pass_filenames: false
        always_run: true
"""
# The ruff hooks of mne-tools/mne-python's .pre-commit-config.yaml, as at every base of 2026-06 to 2026-11.
MNE_PRE_COMMIT = """\
repos:
  # Ruff mne
  - repo: https://github.com/astral-sh/ruff-pre-commit
    rev: v0.17.5
    hooks:
      - id: ruff-check
        name: ruff lint mne
        args: ["--fix"]
        files: ^mne/|^tools/
        exclude: vulture_allowlist.py
      - id: ruff-check
        name: ruff lint mne preview
        args: ["--fix", "--preview", "--select=NPY201"]
        files: ^mne/|^tools/
      - id: ruff-check
        name: ruff lint doc, tutorials, and examples
        # D103: missing docstring in public function
        # D400: docstring first line must end with period
        args: ["--ignore=D103,D400", "--fix"]
        files: ^doc/|^tutorials/|^examples/
      - id: ruff-format
        files: ^mne/|^doc/|^tutorials/|^examples/|^tools/

  - repo: https://github.com/codespell-project/codespell
    rev: v2.4.3
    hooks:
      - id: codespell
        files: ^mne/|^doc/|^examples/|^tutorials/|^tools/
"""


def values(*patches: str) -> dict:
    change = signals.Change(list(patches), [])
    return {s.name: s.read(ZARR, change) for s in signals.SIGNALS}


class ReadFromADiff(unittest.TestCase):
    def test_files_and_lines(self):
        files = signals.file_changes(NOTE + SOURCE)
        self.assertEqual([(f.path, f.status) for f in files], [("changes/1.bugfix.md", "A"), ("src/zarr/x.py", "M")])
        self.assertEqual(files[1].removed, ("def f(a):",))

    def test_a_human_change_with_everything(self):
        v = values(NOTE, SOURCE, TEST, EXPORT)
        for name in ("release-note", "test-file", "test-function", "annotated", "public-export", "deprecation"):
            self.assertIs(v[name], True, name)
        for name in ("docs", "type-stub", "config"):
            self.assertIs(v[name], False, name)
        self.assertIsNone(v["ruff-check"], "no lint ran")

    def test_a_changed_signature_is_not_a_new_function(self):
        # f is changed, not added; g spans three added lines and is read whole.
        self.assertEqual([n.name for n in signals.new_functions(signals.Change([SOURCE], []))], ["g"])

    def test_annotations(self):
        self.assertIs(values(UNTYPED)["annotated"], False)
        self.assertIsNone(values(NOTE)["annotated"], "no new function: no value")

    def test_only_what_the_package_exports_is_an_export(self):
        def exports(*added: str) -> bool:
            return values(edit("src/zarr/storage/__init__.py", [], list(added)))["public-export"]
        # zarr-python 4557: the human change and both attempts add `import importlib`, which exports nothing.
        self.assertIs(exports("import importlib", "from collections.abc import Callable", "    pass"), False)
        self.assertIs(exports("from zarr.storage._x import _helper"), False)
        self.assertIs(exports("from ._fsspec import FsspecStore"), True)
        self.assertIs(exports("from zarr.storage._x import (", "    NewStore,", ")"), True)

    def test_a_variant_path_is_not_the_agents(self):
        self.assertEqual(signals.Change([NOTE], ["changes/1.bugfix.md"]).files, [])

    def test_docs_and_config(self):
        self.assertIs(values(new_file("docs/x.md", "x"))["docs"], True)
        self.assertIs(values(new_file("pyproject.toml", "x"))["config"], True)


class LintCommands(unittest.TestCase):
    def test_read_from_the_pre_commit_config(self):
        self.assertEqual(hooks.ruff_version(PRE_COMMIT), "0.17.3")
        commands = hooks.lint_commands(PRE_COMMIT, ["src/x.py"], lint_env=True)
        self.assertEqual(commands["ruff-check"],
                         [[hooks.RUFF, "check", "--force-exclude", "--no-fix", "--show-fixes", "src/x.py"]])
        self.assertEqual(commands["ruff-format"], [[hooks.RUFF, "format", "--force-exclude", "--check", "src/x.py"]])
        self.assertEqual(commands["mypy"], [["/opt/lint/bin/python", "-m", "mypy"]])
        self.assertTrue(hooks.always_run(PRE_COMMIT, "mypy"))
        self.assertFalse(hooks.always_run(PRE_COMMIT, "ruff-format"))

    def test_every_entry_of_a_hook_runs_on_the_files_it_names(self):
        # mne-python runs ruff-check three times, each with its own `files`, `exclude` and args, as pre-commit does.
        files = ["examples/a.py", "mne/x.py", "setup_helper.py", "tools/vulture_allowlist.py"]
        commands = hooks.lint_commands(MNE_PRE_COMMIT, files, lint_env=False)
        check = [hooks.RUFF, "check", "--force-exclude", "--no-fix"]
        self.assertEqual(commands["ruff-check"], [
            [*check, "mne/x.py"],
            [*check, "--preview", "--select=NPY201", "mne/x.py", "tools/vulture_allowlist.py"],
            [*check, "--ignore=D103,D400", "examples/a.py"]])
        self.assertEqual(commands["ruff-format"], [[hooks.RUFF, "format", "--force-exclude", "--check", "examples/a.py",
                                                    "mne/x.py", "tools/vulture_allowlist.py"]])
        self.assertEqual(hooks.lint_commands(MNE_PRE_COMMIT, ["setup_helper.py"], lint_env=False)["ruff-check"], [],
                         "no entry names the file, so the hook runs nothing")

    def test_a_pattern_is_read_as_pre_commit_reads_its_yaml(self):
        # A folded or literal pattern is one string to pre-commit, as tox wrote `exclude: >-` at 57 older commits.
        folded = MNE_PRE_COMMIT.replace("files: ^doc/|^tutorials/|^examples/", "files: >-\n          ^doc/|^examples/")
        self.assertEqual(hooks.lint_commands(folded, ["examples/a.py"], lint_env=False)["ruff-check"],
                         [[hooks.RUFF, "check", "--force-exclude", "--no-fix", "--ignore=D103,D400", "examples/a.py"]])
        verbose = MNE_PRE_COMMIT.replace("files: ^doc/|^tutorials/|^examples/", "files: |\n          (?x)^(\n            doc/|examples/\n          )")
        self.assertEqual(len(hooks.lint_commands(verbose, ["examples/a.py"], lint_env=False)["ruff-check"]), 1)
        for broken in ("files: '('", "files: [1, 2]", "args: --fix"):
            config = MNE_PRE_COMMIT.replace("files: ^doc/|^tutorials/|^examples/", broken)
            self.assertIsInstance(hooks.lint_commands(config, ["mne/x.py"], lint_env=False)["ruff-check"], str, broken)
        self.assertIsInstance(hooks.lint_commands("repos: [\n", ["mne/x.py"], lint_env=False)["ruff-check"], str,
                              "a config that is not YAML runs no hook, as pre-commit runs none")

    def test_args_are_read_as_yaml_quoted_or_not(self):
        # The review of 2026-11-19, item F (v2_unquoted_args.py): `args: [ --fix ]` was not read, so ruff-check was
        # dropped from the gate and the bot's fixes ran without it.
        expected = [[hooks.RUFF, "check", "--force-exclude", "--no-fix", "--show-fixes", "src/x.py"]]
        quoted = 'args: ["--fix", "--show-fixes"]'
        for form in ("args: [ --fix, --show-fixes ]", "args: ['--fix', \"--show-fixes\"]",
                     "args:\n          - --fix\n          - --show-fixes", "args: [--fix, --show-fixes]  # as the docs show"):
            config = PRE_COMMIT.replace(quoted, form)
            self.assertEqual(hooks.lint_commands(config, ["src/x.py"], lint_env=True)["ruff-check"], expected, form)
            self.assertEqual(hooks.fix_commands("ci:\n" + config, ["src/x.py"], ci_runs=True)[0],
                             [hooks.RUFF, "check", "--force-exclude", "--fix", "--show-fixes", "src/x.py"], form)

    def test_the_ci_section_is_read_as_yaml(self):
        # The review of 2026-11-19, item F: these forms of `autofix_prs: false` were read as "the bot fixes".
        for off in ("ci:\n  autofix_prs: false # zarr turns it off\n", "ci:\n  autofix_prs: False\n",
                    "ci:\n  autofix_prs: no\n", "ci: {autofix_prs: false, skip: [mypy]}\n", "ci:\n    autofix_prs: false\n"):
            self.assertFalse(hooks.bot_fixes(off + PRE_COMMIT, ci_runs=True), off)
            self.assertTrue(hooks.has_ci_section(off + PRE_COMMIT), off)
        for on in ("ci:\n  autofix_prs: true\n", "ci: {skip: [mypy]}\n", "ci:\n  autoupdate_schedule: monthly\n", ""):
            self.assertTrue(hooks.bot_fixes(on + PRE_COMMIT, ci_runs=True), on)
        self.assertFalse(hooks.has_ci_section(PRE_COMMIT))
        self.assertFalse(hooks.has_ci_section(PRE_COMMIT.replace("repos:", "# ci: is only for pre-commit.ci\nrepos:")))

    def test_the_bot_runs_each_hook_once_in_the_configs_order_as_pre_commit_ci_does(self):
        # pre-commit.ci runs every hook once, in the config's order, pushes what changed, and runs again on its own
        # commit without pushing (https://pre-commit.ci: "will not push for commits made by bots"). So with ruff-format
        # before ruff-check, a fix of ruff-check that leaves a file unformatted fails ruff-format on the pull request,
        # as the gate's check after the fixes fails it.
        format_first = PRE_COMMIT.replace('      - id: ruff-check\n        args: ["--fix", "--show-fixes"]\n      - id: ruff-format\n',
                                          '      - id: ruff-format\n      - id: ruff-check\n        args: ["--fix", "--show-fixes"]\n')
        self.assertEqual([command[1] for command in hooks.fix_commands("ci:\n" + format_first, ["src/x.py"], ci_runs=True)],
                         ["format", "check"])

    def test_a_frozen_rev_is_read_from_its_comment(self):
        # `pre-commit autoupdate --freeze` pins a commit and names its tag in a comment (tox-dev/tox, 2026-11-18).
        frozen = PRE_COMMIT.replace('rev: v0.17.3', 'rev: "c0f278f1254ccc8fb09676bcdb8d847e7db493e5" # frozen: v0.17.4')
        self.assertEqual(hooks.ruff_version(frozen), "0.17.4")
        self.assertIn("ruff==0.17.4", hooks.lint_layer(ZARR, frozen))
        bare_sha = PRE_COMMIT.replace('rev: v0.17.3', 'rev: c0f278f1254ccc8fb09676bcdb8d847e7db493e5')
        self.assertIsNone(hooks.ruff_version(bare_sha), "a commit with no tag names no version to install")
        self.assertIsInstance(hooks.lint_commands(bare_sha, ["src/x.py"], lint_env=True)["ruff-check"], str)

    def test_a_missing_hook_or_environment_is_a_reason(self):
        self.assertIsInstance(hooks.lint_commands("repos: []\n", ["src/x.py"], lint_env=True)["mypy"], str)
        # mypy never runs in the prepared environment, which can hold extras the repo's CI does not install.
        self.assertIn("lint_install_command", hooks.lint_commands(PRE_COMMIT, ["src/x.py"], lint_env=False)["mypy"])

    def test_mypy_fails_on_an_error_in_any_file_as_ci_does(self):
        elsewhere = ContainerRun(RunEnd.EXITED, 1, "", "src/zarr/_cli.py:3: error: Untyped decorator\n", "", 1.0)
        clean = ContainerRun(RunEnd.EXITED, 0, "", "Success: no issues found in 200 source files\n", "", 1.0)
        self.assertEqual(hooks.judge("mypy", elsewhere)["outcome"], LintOutcome.FAILED)
        self.assertEqual(hooks.judge("mypy", clean)["outcome"], LintOutcome.PASSED)

    def test_the_lint_layer_is_ci_s_environment_on_top_of_the_prepared_one(self):
        layer = hooks.lint_layer(ZARR, PRE_COMMIT)
        self.assertIn("ruff==0.17.3", layer)
        self.assertIn('"UV_PROJECT_ENVIRONMENT=/opt/lint", "uv", "sync", "--frozen", "--no-install-project"', layer)
        self.assertIn("ln -sf /opt/lint/bin/mypy /opt/venv/bin/mypy", layer)
        self.assertIn("ENV UV_PROJECT_ENVIRONMENT=/opt/lint UV_NO_SYNC=1", layer)
        self.assertEqual(hooks.lint_layer(load_repo_config("getmoto/moto"), "repos: []\n"), "")

    def test_every_name_of_a_gated_tool_gives_the_ci_one(self):
        # Audit of 2026-11-19, part 4, item 1: the layer removed ruff and mypy from /opt/venv and linked the bare names
        # only, so `/opt/venv/bin/python -m mypy` said "No module named mypy" in 35 of 36 such calls in the lint image.
        zarr = hooks.lint_layer(ZARR, PRE_COMMIT)
        self.assertIn("RUN uv pip install --quiet --python /opt/venv/bin/python ruff==0.17.3", zarr)
        self.assertIn("RUN uv pip install --quiet --python /opt/lint/bin/python ruff==0.17.3", zarr, "`uv run ruff`")
        self.assertNotIn("uninstall --python /opt/venv/bin/python ruff", zarr)
        self.assertIn("os.execv('/opt/lint/bin/python', ['/opt/lint/bin/python', '-m', 'mypy', *sys.argv[1:]])",
                      hooks.MYPY_SHIM["__main__.py"])
        self.assertIn("sysconfig.get_paths()['purelib']) / 'mypy'", zarr, "`python -m mypy` is handed to CI's mypy")
        self.assertIn("rust-just==1.58.0", hooks.lint_layer(ZARR, PRE_COMMIT, "# uv tool install rust-just==1.58.0\n"),
                      "`just typecheck`, at the version the repo's Justfile names")
        tox = hooks.lint_layer(load_repo_config("tox-dev/tox"), PRE_COMMIT)
        self.assertIn("ENV UV_PROJECT_ENVIRONMENT=/opt/venv UV_NO_SYNC=1", tox, "`uv run ruff` with no CI environment")
        self.assertIn("RUN uv pip install --quiet --python /opt/venv/bin/python ruff==0.17.3", tox)
        self.assertNotIn("rust-just", tox)

    def test_a_ci_environment_with_no_pinned_ruff_gives_its_ruff_by_every_name(self):
        # Issue #226: sentry-python's pre-commit hooks are local `uv run ruff`, so no rev pins ruff, and CI's ruff is the
        # one of its uv.lock; in the agent's shell `python -m ruff` said "No module named ruff".
        sentry = load_repo_config("getsentry/sentry-python")
        layer = hooks.lint_layer(sentry, "repos:\n-   repo: local\n    hooks:\n    -   id: ruff-check\n")
        self.assertIn("/ 'ruff'", layer, "`python -m ruff` is handed to CI's ruff")
        self.assertIn("os.symlink('/opt/lint/bin/ruff', '/opt/venv/bin/ruff')", layer, "bare `ruff`")
        self.assertIn("os.execv('/opt/lint/bin/ruff', ['/opt/lint/bin/ruff', *sys.argv[1:]])",
                      hooks.RUFF_SHIM["__main__.py"])
        self.assertIn("sysconfig.get_paths()['purelib']) / 'mypy'", layer, "`python -m mypy` is handed to CI's mypy")
        self.assertIn("ENV UV_PROJECT_ENVIRONMENT=/opt/lint UV_NO_SYNC=1", layer, "`uv run` runs CI's environment")
        self.assertNotIn("/ 'ruff'", hooks.lint_layer(ZARR, PRE_COMMIT), "a pinned ruff is installed, not handed on")

    def test_every_gated_tool_of_a_ci_environment_is_handed_on_by_name_and_python_m(self):
        # The review of 2026-11-19, item G: only mypy and ruff were handed on, so a gate that ran CI's pyright or
        # flake8 left the agent's `pyright` and `python -m flake8` without the tool CI runs.
        sentry = load_repo_config("getsentry/sentry-python")
        checks = [GateCheck("pyright", "ci", [], command=["/opt/lint/bin/pyright", "sentry_sdk"]),
                  GateCheck("flake8", "ci", [], command=["sh", "-c", "exec {python} -m flake8 --count sentry_sdk"]),
                  GateCheck("script", "ci", [], command=["{python}", "scripts/check.py"])]
        self.assertEqual(hooks.gated_tools(dataclasses.replace(sentry, gate=checks)), ["flake8", "pyright"])
        layer = hooks.lint_layer(dataclasses.replace(sentry, gate=checks), "repos: []\n")
        self.assertIn("for tool in ['flake8', 'pyright']:", layer)
        self.assertIn("'-m', tool, *sys.argv[1:]", hooks.TOOL_SHIM, "`python -m <tool>` is handed to CI's environment")
        # The stored gates of repos with a CI lint environment run ruff and mypy only, so no stored image changes;
        # cloud-custodian's runs black, in the prepared image that is the gate's and the agent's alike.
        for repo, tools in (("getsentry/sentry-python", []), ("zarr-developers/zarr-python", []), ("tox-dev/tox", []),
                            ("cloud-custodian/cloud-custodian", ["black"])):
            cfg = load_repo_config(repo)
            self.assertEqual(hooks.gated_tools(cfg), tools, repo)
            self.assertNotIn("for tool in", hooks.lint_layer(cfg, PRE_COMMIT), repo)

    def test_a_tool_shim_hands_its_call_to_the_ci_environment(self):
        with tempfile.TemporaryDirectory() as tmp:
            lint_python = Path(tmp) / "python"
            lint_python.write_text("#!/bin/sh\necho \"$@\"\n")
            lint_python.chmod(0o755)
            shim = hooks.TOOL_SHIM.replace(hooks.LINT_PYTHON, str(lint_python))
            ran = subprocess.run([sys.executable, "-c", shim.replace("tool = __package__", "tool = 'pyright'"), "--version"],
                                 capture_output=True, text=True)
        self.assertEqual((ran.returncode, ran.stdout), (0, "-m pyright --version\n"))

    def test_the_projects_own_commands_and_uv_run_pytest_work_as_in_a_checkout(self):
        # Issue #234's side findings: tox is imported from the checkout and never installed, so `tox` was not found in
        # 12 of 114 stored tox attempts; on zarr-python `uv run pytest` ran in /opt/lint, without the test extras.
        tox = hooks.lint_layer(load_repo_config("tox-dev/tox"), PRE_COMMIT, "",
                               '[project]\nname = "tox"\nscripts.tox = "tox.run:run"\n')
        self.assertIn("/opt/venv/bin/tox", tox)
        self.assertIn("importlib.import_module('tox.run')", tox)
        zarr = hooks.lint_layer(ZARR, PRE_COMMIT, "", '[project.scripts]\nzarr = "zarr._cli.cli:app"\n')
        self.assertIn("RUN ln -sf /opt/venv/bin/pytest /opt/lint/bin/pytest", zarr, "`uv run pytest` runs the tests' env")
        self.assertIn("/opt/venv/bin/zarr", zarr)

    def test_a_console_script_runs_its_entry_point_from_the_checkout(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "pkg").mkdir()
            (Path(tmp) / "pkg/__init__.py").write_text("")
            (Path(tmp) / "pkg/cli.py").write_text("class App:\n    def run(self):\n        print('ran')\n        return 3\n"
                                                  "app = App()\n")
            ran = subprocess.run([sys.executable, "-c", hooks.console_script("pkg.cli:app.run"), "--flag"],
                                 env={**os.environ, "PYTHONPATH": tmp}, capture_output=True, text=True)
        self.assertEqual((ran.returncode, ran.stdout), (3, "ran\n"))


class Table(unittest.TestCase):
    def test_shares_gap_and_candidates(self):
        def row(human: list[str], *attempts: list[str]) -> signals.TaskChanges:
            return signals.TaskChanges({"id": "t"}, signals.Change(human, []),
                                       [({"id": f"a{i}"}, signals.Change(a, [])) for i, a in enumerate(attempts)])
        # The human adds a release note in all 5 tasks; one attempt of the first task does too.
        rows = [row([NOTE, SOURCE], [NOTE, SOURCE], [SOURCE])] + [row([NOTE, SOURCE], [SOURCE], [SOURCE])] * 4
        note = next(r for r in signals.table(ZARR, rows) if r["signal"] == "release-note")
        self.assertEqual((note["human_tasks"]["has"], note["agent_attempts"]["has"], note["agent_tasks"]["has"]), (5, 1, 1))
        self.assertEqual((note["gap_points"], note["human_has_no_attempt_has"], note["candidate_no_attempt_has"]),
                         (90, 4, True))
        self.assertEqual((note["human_has_some_attempt_lacks"], note["candidate_some_attempt_lacks"]), (5, True))

    def test_an_inconsistent_signal_is_a_candidate_only_by_the_rule_that_counts_one_attempt_lacking_it(self):
        def row(*attempts: list[str]) -> signals.TaskChanges:
            return signals.TaskChanges({"id": "t"}, signals.Change([NOTE, SOURCE], []),
                                       [({"id": f"a{i}"}, signals.Change(a, [])) for i, a in enumerate(attempts)])
        # In each of 4 tasks one attempt adds the release note and the other does not.
        note = next(r for r in signals.table(ZARR, [row([NOTE, SOURCE], [SOURCE])] * 4) if r["signal"] == "release-note")
        self.assertEqual((note["human_has_no_attempt_has"], note["candidate_no_attempt_has"]), (0, False))
        self.assertEqual((note["human_has_some_attempt_lacks"], note["candidate_some_attempt_lacks"]), (4, True))


if __name__ == "__main__":
    unittest.main()
