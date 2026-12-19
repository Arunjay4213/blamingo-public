"""Issue #684, review B20: the change a judge plans its deliberate edits over is what the head adds to the target's
default branch, as a pull request's "Files changed" shows it, never commits of teammates that the head took in from
that branch after the task's base. The certificate still names the task's base. uv stands in for the auditor and
records how judge.sh called it, so no docker and no model are needed."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_scripts import (
    BASE_BANK, GOOD_BANK, TASK, TEMPLATE, TEST_REPO, add_test_target, git, make_vault_data, run_script,
)

RECORDER = (
    '#!/usr/bin/env bash\n'
    'printf "%s\\0" "$@" > "$RECORDED"\n'
    'for argument; do [[ "$argument" != --out=* ]] || out=${argument#--out=}; done\n'
    'if [[ -n "${out:-}" ]]; then printf "%s" "{\\"state\\": \\"TaskNotSealed\\"}" > "$out"; exit 1; fi\n'
    'echo NotRecorded\n'
)


def commit(folder: Path, files: dict[str, str], message: str) -> str:
    for name, text in files.items():
        (folder / name).write_text(text)
    git(folder, "add", *files)
    git(folder, "commit", "-q", "-m", message)
    return git(folder, "rev-parse", "HEAD")


def make_moving_target(folder: Path) -> dict[str, str]:
    """A repo whose default branch main moved after the task's base: a teammate's commit that the agent's branch then
    merged, and one more after that merge. Also an orphan branch, as the e2e fixtures `blamingo-e2e/*` are."""
    folder.mkdir()
    git(folder, "init", "-q", "-b", "main")
    commits = {"base": commit(folder, {"bank.py": BASE_BANK}, "base")}
    git(folder, "checkout", "-q", "-b", "agent")
    commits["agent"] = commit(folder, {"bank.py": GOOD_BANK}, "the agent's change")
    git(folder, "checkout", "-q", "main")
    commits["teammate"] = commit(folder, {"teammate.py": "x = 1\n"}, "a teammate's change")
    git(folder, "checkout", "-q", "agent")
    git(folder, "merge", "-q", "--no-edit", "main")
    commits["head"] = git(folder, "rev-parse", "HEAD")
    git(folder, "checkout", "-q", "main")
    commits["tip"] = commit(folder, {"teammate.py": "x = 2\n"}, "main moves on")
    git(folder, "checkout", "-q", "--orphan", "fixture")
    commits["fixture-base"] = commit(folder, {"bank.py": BASE_BANK}, "fixture base")
    commits["fixture-head"] = commit(folder, {"bank.py": GOOD_BANK}, "fixture head")
    git(folder, "checkout", "-q", "main")
    return commits


class ChangeBaseTest(unittest.TestCase):
    def setUp(self):
        self.scratch = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.scratch)
        target = self.scratch / "target"
        self.commits = make_moving_target(target)
        self.vault_main = self.scratch / "main"
        shutil.copytree(TEMPLATE, self.vault_main)
        add_test_target(self.vault_main, target.as_uri())
        _, self.vault_data = make_vault_data(self.scratch)
        self.fake = self.scratch / "bin"
        self.fake.mkdir()
        (self.fake / "uv").write_text(RECORDER)
        (self.fake / "uv").chmod(0o755)

    def judged(self, task: str, base: str, head: str) -> tuple[dict[str, str], Path]:
        """prepare.sh and judge.sh for one judge; the options job-judge got, and the WORK they shared."""
        folder = self.vault_data / "open" / task
        folder.mkdir(parents=True)
        (folder / "request.json").write_text(json.dumps({"repo": TEST_REPO, "base": base, "requested_by": "p"}))
        work = Path(tempfile.mkdtemp(dir=self.scratch))
        variables = {"TASK": task, "HEAD": head, "AGENT": "a", "MODEL": "m", "REPLIES_FIXTURE": "bank.json"}
        prepared = run_script(self.vault_main, self.vault_data, self.scratch, ["prepare.sh", "judge"], work=work,
                              REQUEST="p", **variables)
        self.assertEqual(prepared.returncode, 0, prepared.stderr)
        recorded = self.scratch / f"{task}.arguments"
        done = run_script(self.vault_main, self.vault_data, self.scratch, ["judge.sh"], work=work, REQUEST="j",
                          PATH=f"{self.fake}:{os.environ['PATH']}", RECORDED=str(recorded), **variables)
        self.assertEqual(done.returncode, 0, done.stderr)
        options = {}
        for argument in recorded.read_text().split("\0"):
            name, equals, value = argument.partition("=")
            if equals and name.startswith("--"):
                options[name] = value
        arguments = recorded.read_text().split("\0")
        options["--base-workspace"] = arguments[arguments.index("--base-workspace") + 1]
        return options, work

    def changed_files(self, work: Path) -> list[str]:
        return sorted(line.split(" b/")[-1] for line in (work / "change.patch").read_text().splitlines()
                      if line.startswith("diff --git "))

    def test_commits_the_head_took_in_from_the_default_branch_are_not_judged_as_the_change(self):
        options, work = self.judged(f"{TASK}-merged", self.commits["base"], self.commits["head"])
        self.assertEqual(self.changed_files(work), ["bank.py"])
        base_workspace = Path(options["--base-workspace"])
        self.assertEqual((base_workspace / "teammate.py").read_text(), "x = 1\n")
        self.assertEqual((base_workspace / "bank.py").read_text(), BASE_BANK)
        # The certificate binds the task's base, the commit the sealed tests were written against.
        self.assertEqual((options["--base"], options["--head"]), (self.commits["base"], self.commits["head"]))

    def test_with_no_merge_base_or_a_head_already_on_the_default_branch_the_change_is_from_the_tasks_base(self):
        cases = [
            ("an orphan branch", self.commits["fixture-base"], self.commits["fixture-head"], ["bank.py"]),
            ("a head on the default branch", self.commits["base"], self.commits["tip"], ["teammate.py"]),
        ]
        for number, (case, base, head, changed) in enumerate(cases):
            with self.subTest(case=case):
                options, work = self.judged(f"{TASK}-{number}", base, head)
                self.assertEqual(self.changed_files(work), changed)
                self.assertEqual(Path(options["--base-workspace"], "bank.py").read_text(), BASE_BANK)
                self.assertEqual(options["--base"], base)


if __name__ == "__main__":
    unittest.main()
