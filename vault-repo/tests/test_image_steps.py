"""A base with none or only some of a target's lock files still gets an image, and a stop in the image steps writes the
wrapper state ImageNotBuilt (issue #440). The tests that build need docker with python:3.12-slim, uv and the network."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from tests.test_scripts import (
    ANSWERS, AUDITOR, BASE_BANK, FOLDER, TASK, TEMPLATE, TEST_IMAGE, TICKET, git, make_target, make_vault_data,
    open_result, run_script,
)
from tests.test_target_image import make_locked_target, outputs
from tests.test_template import JOBS, READY, script_of, steps, workflow

STATUS_FUNCTIONS = ("always()", "failure()", "cancelled()", "success()")
SOURCE_ONLY_PYPROJECT = '[project]\nname = "lib"\nversion = "0"\nrequires-python = ">=3.11"\ndependencies = ["iniconfig==2.0.0"]\n'
SOURCE_ONLY_LOCK = """\
version = 1
revision = 2
requires-python = ">=3.11"

[[package]]
name = "iniconfig"
version = "2.0.0"
source = { registry = "https://pypi.org/simple" }
sdist = { url = "https://files.pythonhosted.org/packages/d7/4b/cbd8e699e64a6f16ca3a8220661b5f83792b3017d0f79807cb8708d33913/iniconfig-2.0.0.tar.gz", hash = "sha256:2d91e135bf72d31a410b17c16da610a82cb55f6b0477d1a902134b24a455b8b3", size = 4646 }

[[package]]
name = "lib"
version = "0"
source = { virtual = "." }
dependencies = [
    { name = "iniconfig" },
]

[package.metadata]
requires-dist = [{ name = "iniconfig", specifier = "==2.0.0" }]
"""


def target_text(url: str, lock_folders: list[str]) -> str:
    return (
        f'url = "{url}"\nrunner = "split"\nimage = "{TEST_IMAGE}"\npython = "/usr/local/bin/python"\n'
        f'user = "{os.getuid()}:{os.getgid()}"\nlock_folders = {json.dumps(lock_folders)}\n\n[environment]\n'
    )


def make_repo(folder: Path, files: dict[str, str], links: dict[str, str]) -> tuple[str, str]:
    """A git repo of one commit holding `files` and the symbolic links `links`; its URL and the commit."""
    folder.mkdir()
    git(folder, "init", "-q", "-b", "main")
    for name, text in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text)
    for name, pointed in links.items():
        (folder / name).symlink_to(pointed)
    git(folder, "add", "-A")
    git(folder, "commit", "-q", "-m", "base")
    return folder.as_uri(), git(folder, "rev-parse", "HEAD")


def cap_left(vault_main: Path, vault_data: Path, work: Path) -> Decimal:
    shown = subprocess.run(
        ["bash", "-c", 'source "$1"; cap_left', "cap", str(vault_main / "scripts" / "common.sh")],
        env={"PATH": os.environ["PATH"], "VAULT_MAIN": str(vault_main), "VAULT_DATA": str(vault_data),
             "WORK": str(work), "TASK": TASK},
        capture_output=True, text=True)
    assert shown.returncode == 0, shown.stderr
    return Decimal(shown.stdout.strip())


class ImageNotBuiltTest(unittest.TestCase):
    """No network and no real docker: each stop is made with a target the plan refuses or a docker that fails."""

    def setUp(self):
        self.scratch = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.scratch, ignore_errors=True)
        self.vault_main = self.scratch / "main"
        shutil.copytree(TEMPLATE, self.vault_main)
        self.remote, self.vault_data = make_vault_data(self.scratch)
        failing = self.scratch / "failing-bin"
        failing.mkdir()
        (failing / "docker").write_text("#!/usr/bin/env bash\nexit 1\n")
        (failing / "docker").chmod(0o755)
        self.failing_path = f"{failing}:{os.environ['PATH']}"

    def add_target(self, files: dict[str, str], links: dict[str, str], lock_folders: list[str]) -> str:
        url, base = make_repo(self.scratch / "target", files, links)
        (self.vault_main / "targets" / "test__lib.toml").write_text(target_text(url, lock_folders))
        return base

    def run_steps(self, job: str, request: str, variables: dict[str, str], *image_steps: str) -> list:
        work = Path(tempfile.mkdtemp(dir=self.scratch))
        common = {"TASK": TASK, "REQUEST": request, "REPLIES_FIXTURE": "", "PATH": self.failing_path, **variables}
        prepared = run_script(self.vault_main, self.vault_data, self.scratch, ["prepare.sh", job], work=work, **common)
        self.assertEqual(prepared.returncode, 0, prepared.stderr)
        return [run_script(self.vault_main, self.vault_data, self.scratch, ["build_image.sh", step, job], work=work,
                           **common) for step in image_steps]

    def assert_image_not_built(self, job: str, request: str, reason: str, **more: str) -> None:
        result = open_result(self.vault_data, job, request)
        self.assertEqual(result, {"state": "ImageNotBuilt", "task": TASK, "reason": reason, **more})

    def test_a_plan_that_stops_writes_image_not_built_which_commit_pushes_and_cap_left_counts_as_0(self):
        # The base reaches its lock file through a link, which the plan refuses.
        base = self.add_target({"real/uv.lock": "version = 1\n"}, {"lib": "real"}, ["lib"])
        start = {"REPO": "test/lib", "BASE": base, "TICKET": "A made-up ticket.", "SHAPE": ""}
        [plan] = self.run_steps("start", "r1", start, "plan")
        self.assertEqual(plan.returncode, 2, plan.stderr)
        self.assert_image_not_built("start", "r1", "PlanFailed")
        self.assertEqual(cap_left(self.vault_main, self.vault_data, self.scratch), Decimal("3.00"))
        committed = run_script(self.vault_main, self.vault_data, self.scratch, ["commit.sh", "start"],
                               TASK=TASK, REQUEST="r1")
        self.assertEqual(committed.returncode, 0, committed.stderr)
        pushed = git(self.remote, "show", f"vault-data:open/{TASK}/start-r1.json")
        self.assertEqual(json.loads(pushed)["state"], "ImageNotBuilt")

        # A judge's result names its head too; one already written is never written over.
        request = self.vault_data / "open" / TASK / "request.json"
        request.write_text(json.dumps({"repo": "test/lib", "base": base, "requested_by": "made-up-person"}))
        [plan] = self.run_steps("judge", "r2", {"HEAD": base}, "plan")
        self.assertEqual(plan.returncode, 2, plan.stderr)
        self.assert_image_not_built("judge", "r2", "PlanFailed", head_commit=base)
        written = (self.vault_data / "open" / TASK / "judge-r2.json").read_text()
        again = run_script(self.vault_main, self.vault_data, self.scratch, ["build_image.sh", "plan", "judge"],
                           TASK=TASK, REQUEST="r2", HEAD="b" * 40)
        self.assertNotEqual(again.returncode, 0)
        self.assertEqual((self.vault_data / "open" / TASK / "judge-r2.json").read_text(), written)

    def test_a_build_that_stops_writes_image_not_built_with_the_stage_that_stopped_and_no_repo_text(self):
        # A lock file uv cannot read stops the export; with no lock file at all, the failing docker stops the build.
        cases = {
            "ExportFailed": ({"lib/pyproject.toml": "[project]\nname = 'x-marker-91c3'\n", "lib/uv.lock": "x-marker-91c3"},
                             ["lib"]),
            "BuildFailed": ({"bank.py": BASE_BANK}, ["server", "connector", "auditor"]),
        }
        for request, (reason, (files, lock_folders)) in enumerate(cases.items()):
            with self.subTest(reason=reason):
                shutil.rmtree(self.scratch / "target", ignore_errors=True)
                base = self.add_target(files, {}, lock_folders)
                start = {"REPO": "test/lib", "BASE": base, "TICKET": "A made-up ticket.", "SHAPE": ""}
                plan, build = self.run_steps("start", f"b{request}", start, "plan", "build")
                self.assertEqual(plan.returncode, 0, plan.stderr)
                self.assertEqual(build.returncode, 3, build.stderr)
                self.assert_image_not_built("start", f"b{request}", reason)
                self.assertNotIn("marker", (self.vault_data / "open" / TASK / f"start-b{request}.json").read_text())
        self.assertEqual(cap_left(self.vault_main, self.vault_data, self.scratch), Decimal("3.00"))


class WorkflowAfterAFailedImageStepTest(unittest.TestCase):
    def test_a_failed_image_step_skips_every_later_step_but_the_commit_and_each_image_step_knows_the_head(self):
        for job in JOBS:
            with self.subTest(job=job):
                job_steps = steps(workflow(job))
                plan = next(i for i, step in enumerate(job_steps) if script_of(job, "plan") in step.get("run", ""))
                *later, commit = job_steps[plan + 1:]
                self.assertIn("scripts/commit.sh", commit["run"])
                self.assertIn("always()", commit["if"])
                for step in later:
                    self.assertFalse([name for name in STATUS_FUNCTIONS if name in str(step.get("if", ""))], step["name"])
                # Its only condition is prepare's ready, which keeps the implied success(), so a failed step skips it.
                self.assertEqual(next(step for step in later if f"scripts/{job}.sh" in step.get("run", ""))["if"], READY)
                # A judge's ImageNotBuilt names its head, as every judge result does.
                if job == "judge":
                    for step in job_steps:
                        if "build_image.sh" in step.get("run", ""):
                            self.assertEqual(step["env"].get("HEAD"), "${{ inputs.head }}", step["name"])


class StartImageCacheTest(unittest.TestCase):
    def test_a_start_only_looks_the_image_up_and_builds_it_on_a_miss_while_seal_and_judge_load_it(self):
        for job in JOBS:
            with self.subTest(job=job):
                job_steps = steps(workflow(job))
                cache = next(step for step in job_steps if step.get("uses", "").startswith("actions/cache@"))
                build = next(step for step in job_steps if script_of(job, "build") in step.get("run", ""))
                if job == "start":
                    self.assertIs(cache["with"].get("lookup-only"), True)
                    self.assertEqual(build.get("if"), f"{READY} && steps.{cache['id']}.outputs.cache-hit != 'true'")
                else:
                    self.assertNotIn("lookup-only", cache["with"])
                    self.assertEqual(build.get("if"), READY)
        # The reason a start need not load the image: job-start runs no container, so start.sh gives it no image.
        start = (TEMPLATE / "scripts" / "start.sh").read_text()
        for option in ("--image", "--runner"):
            self.assertNotIn(option, start)


class BaseWithoutLockFilesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (shutil.which("docker") and shutil.which("uv")):
            raise AssertionError("These tests need docker and uv")

    def setUp(self):
        self.scratch = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.scratch, ignore_errors=True)

    def test_a_lock_folder_with_no_uv_lock_at_base_is_left_out_and_named_and_the_others_are_built(self):
        url, commits = make_locked_target(self.scratch / "target")
        vault_main = self.scratch / "main"
        shutil.copytree(TEMPLATE, vault_main)
        # Its own target name gives its image its own tag: test_target_image.py builds the same lock file under
        # test__lib and removes that tag, which would race with this test when the two run at once.
        (vault_main / "targets" / "test__partial.toml").write_text(target_text(url, ["absent", "lib"]))
        _, vault_data = make_vault_data(self.scratch)
        work = Path(tempfile.mkdtemp(dir=self.scratch))
        (work / "github-output").touch()
        common = {"TASK": TASK, "REQUEST": "r1", "REPO": "test/partial", "BASE": commits["one"], "TICKET": "A made-up ticket.",
                  "SHAPE": "", "REPLIES_FIXTURE": "", "GITHUB_OUTPUT": str(work / "github-output")}
        done = [run_script(vault_main, vault_data, self.scratch, arguments, work=work, **common)
                for arguments in (["prepare.sh", "start"], ["build_image.sh", "plan", "start"],
                                  ["build_image.sh", "build", "start"])]
        for step in done:
            self.assertEqual(step.returncode, 0, step.stderr)
        self.assertIn("the lock folder absent has no uv.lock at base", done[1].stdout + done[1].stderr)
        self.assertNotIn("the lock folder lib", done[1].stdout + done[1].stderr)
        tag = (work / "image").read_text().strip()
        self.assertEqual(outputs(work / "github-output")["needed"], "true")
        imported = subprocess.run(
            ["docker", "run", "--rm", "--network", "none", tag, "python", "-c",
             "import six, pytest; print(six.__version__, pytest.__version__)"],
            capture_output=True, text=True)
        self.assertEqual((imported.returncode, imported.stdout.strip()), (0, "1.16.0 9.2.0"), imported.stderr)
        self.assertFalse((vault_data / "open" / TASK / "start-r1.json").exists())

    def test_pytest_and_each_of_its_dependencies_are_installed_only_by_a_pinned_hash(self):
        pinned = (TEMPLATE / "scripts" / "pytest-requirements.txt").read_text()
        requirements = [line for line in pinned.replace("\\\n", " ").splitlines() if line and not line.startswith("#")]
        self.assertIn("pytest==9.2.0", [requirement.split()[0] for requirement in requirements])
        for requirement in requirements:
            self.assertRegex(requirement, r"^[a-z0-9-]+==[0-9.]+ .*--hash=sha256:[0-9a-f]{64}", requirement)

        # The bank fixture's base holds no lock file, so pytest is the only thing the build fetches.
        url, commits = make_target(self.scratch / "target")
        vault_main = self.scratch / "main"
        shutil.copytree(TEMPLATE, vault_main)
        (vault_main / "targets" / "test__bank.toml").write_text(target_text(url, ["server"]))
        wheel_hash = "07acdcf88ec174f907dc01af70bf52d49b014bbab03faeeade31c96b18c2e588"
        self.assertIn(wheel_hash, pinned)
        (vault_main / "scripts" / "pytest-requirements.txt").write_text(pinned.replace(wheel_hash, "0" * 64))
        _, vault_data = make_vault_data(self.scratch)
        work = Path(tempfile.mkdtemp(dir=self.scratch))
        common = {"TASK": TASK, "REQUEST": "r1", "REPO": "test/bank", "BASE": commits["base"],
                  "TICKET": "A made-up ticket.", "SHAPE": "", "REPLIES_FIXTURE": ""}
        prepare, plan, build = [run_script(vault_main, vault_data, self.scratch, arguments, work=work, **common)
                                for arguments in (["prepare.sh", "start"], ["build_image.sh", "plan", "start"],
                                                  ["build_image.sh", "build", "start"])]
        self.assertEqual((prepare.returncode, plan.returncode), (0, 0), prepare.stderr + plan.stderr)
        self.assertEqual(build.returncode, 3, build.stderr)
        self.assertEqual(open_result(vault_data, "start", "r1"),
                         {"state": "ImageNotBuilt", "task": TASK, "reason": "BuildFailed"})
        # The same build with the true hash succeeds, so the hash alone stopped it.
        (vault_main / "scripts" / "pytest-requirements.txt").write_text(pinned)
        work = Path(tempfile.mkdtemp(dir=self.scratch))
        done = [run_script(vault_main, vault_data, self.scratch, arguments, work=work, **{**common, "REQUEST": "r2"})
                for arguments in (["prepare.sh", "start"], ["build_image.sh", "plan", "start"],
                                  ["build_image.sh", "build", "start"])]
        self.assertEqual([step.returncode for step in done], [0, 0, 0], done[-1].stderr)
        shown = subprocess.run(["docker", "run", "--rm", "--network", "none", (work / "image").read_text().strip(),
                                "python", "-c", "import pytest; print(pytest.__version__)"], capture_output=True, text=True)
        self.assertEqual(shown.stdout.strip(), "9.2.0", shown.stderr)

    def test_a_locked_package_given_only_as_a_source_archive_is_never_built_and_the_image_is_not_built(self):
        # Review A19: pip builds a package that has no wheel, running its build code as root with the network on. The
        # lock gives iniconfig 2.0.0 by its true source archive alone, as a lock merged unread could.
        url, base = make_repo(self.scratch / "target", {"lib/pyproject.toml": SOURCE_ONLY_PYPROJECT,
                                                        "lib/uv.lock": SOURCE_ONLY_LOCK}, {})
        vault_main = self.scratch / "main"
        shutil.copytree(TEMPLATE, vault_main)
        (vault_main / "targets" / "test__source-only.toml").write_text(target_text(url, ["lib"]))
        _, vault_data = make_vault_data(self.scratch)
        work = Path(tempfile.mkdtemp(dir=self.scratch))
        common = {"TASK": TASK, "REQUEST": "r1", "REPO": "test/source-only", "BASE": base,
                  "TICKET": "A made-up ticket.", "SHAPE": "", "REPLIES_FIXTURE": ""}
        prepare, plan, build = [run_script(vault_main, vault_data, self.scratch, arguments, work=work, **common)
                                for arguments in (["prepare.sh", "start"], ["build_image.sh", "plan", "start"],
                                                  ["build_image.sh", "build", "start"])]
        self.assertEqual((prepare.returncode, plan.returncode), (0, 0), prepare.stderr + plan.stderr)
        tag = (work / "image").read_text().strip()
        self.addCleanup(subprocess.run, ["docker", "image", "rm", "--force", tag], capture_output=True)
        self.assertEqual(build.returncode, 3, build.stderr)
        self.assertEqual(open_result(vault_data, "start", "r1"),
                         {"state": "ImageNotBuilt", "task": TASK, "reason": "BuildFailed"})
        inspected = subprocess.run(["docker", "image", "inspect", tag], capture_output=True, text=True)
        self.assertNotEqual(inspected.returncode, 0, "an image was built from a source archive")

    def test_the_bank_fixture_on_a_base_with_no_lock_files_gets_an_image_of_pytest_and_judges_as_before(self):
        url, commits = make_target(self.scratch / "target")
        vault_main = self.scratch / "main"
        built = subprocess.run(["bash", str(FOLDER / "build.sh"), str(vault_main)], capture_output=True, text=True)
        self.assertEqual(built.returncode, 0, built.stderr)
        # The folders of this repo's own target, none of which the fixture branches blamingo-e2e/* hold.
        (vault_main / "targets" / "test__bank.toml").write_text(target_text(url, ["server", "connector", "auditor"]))
        keys = json.loads(subprocess.run(
            ["uv", "run", "--quiet", "--project", str(AUDITOR), "python", "-c",
             "import json\nfrom blamingo_auditor import certificate, sealedvault\n"
             "print(json.dumps({'vault': sealedvault.new_keys(), 'signing': certificate.generate_keys()}))"],
            capture_output=True, text=True, check=True,
        ).stdout)
        (vault_main / "keys").mkdir(exist_ok=True)
        (vault_main / "keys" / "vault.public.pem").write_text(keys["vault"][1])
        (vault_main / "keys" / "signing.public.pem").write_text(keys["signing"][1])
        vault_data = self.scratch / "data"
        vault_data.mkdir()
        secrets = {"VAULT_PRIVATE_KEY": keys["vault"][0], "SIGNING_KEY": keys["signing"][0]}

        def step(job: str, request: str, **variables: str) -> tuple[int, dict]:
            common = {"TASK": TASK, "REQUEST": request, "REPLIES_FIXTURE": "bank.json", **variables}
            work = Path(tempfile.mkdtemp(dir=self.scratch))
            for arguments in (["prepare.sh", job], ["build_image.sh", "plan", job], ["build_image.sh", "build", job]):
                done = run_script(vault_main, vault_data, self.scratch, arguments, work=work, **common)
                self.assertEqual(done.returncode, 0, done.stderr)
                if arguments[1:2] == ["plan"]:
                    for folder in ("server", "connector", "auditor"):
                        self.assertIn(f"the lock folder {folder} has no uv.lock at base", done.stdout + done.stderr)
            tag = (work / "image").read_text().strip()
            self.assertTrue(tag.startswith("blamingo-target/test__bank:"), tag)
            ran = run_script(vault_main, vault_data, self.scratch, [f"{job}.sh"], work=work, **common, **secrets)
            return ran.returncode, open_result(vault_data, job, request)

        status, started = step("start", "r1", REPO="test/bank", BASE=commits["base"], TICKET=TICKET,
                               REQUESTED_BY="made-up-person", SHAPE="")
        self.assertEqual((status, started["state"], len(started["questions"])), (0, "ReadyForAnswers", 2))
        status, sealed = step("seal", "r2", ANSWERS=json.dumps(ANSWERS))
        self.assertEqual((status, sealed["state"]), (0, "Sealed"))
        judge = {"AGENT": "made-up-agent", "MODEL": "made-up-model"}
        status, bad = step("judge", "r3", HEAD=commits["bad"], **judge)
        self.assertEqual((status, bad["state"]), (0, "Failed"), bad)
        self.assertIn("A negative amount raises ValueError.", bad["failed_behaviours"])
        status, good = step("judge", "r4", HEAD=commits["good"], **judge)
        self.assertEqual((status, good["state"]), (0, "Passed"), good)


if __name__ == "__main__":
    unittest.main()
