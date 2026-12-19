"""The image a target's change runs in, built from the base commit's own lock files (issue #438), and this repo's
target. The build tests need docker with python:3.12-slim, uv and the network (to lock and to install); no model call."""

import json
import os
import shutil
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path

from tests.test_scripts import TASK, TEMPLATE, TEST_IMAGE, git, make_vault_data, run_script
from tests.test_template import JOBS, script_of, steps, workflow

TEST_REPO = "test/lib"


def pyproject(six_version: str) -> str:
    return (
        '[project]\nname = "madeup-lib"\nversion = "0"\nrequires-python = ">=3.12"\n'
        f'dependencies = ["six=={six_version}"]\n'
    )


def make_locked_target(folder: Path) -> tuple[str, dict[str, str]]:
    """A git repo whose commits `one` and `two` each hold lib/pyproject.toml and its uv.lock, locked to two versions of
    six, and a package under lib/src; its URL and the commits."""
    folder.mkdir()
    git(folder, "init", "-q", "-b", "main")
    commits = {}
    for name, version in (("one", "1.16.0"), ("two", "1.17.0")):
        lib = folder / "lib"
        (lib / "src" / "madeup_lib").mkdir(parents=True, exist_ok=True)
        (lib / "src" / "madeup_lib" / "__init__.py").write_text("import six\n")
        (lib / "pyproject.toml").write_text(pyproject(version))
        subprocess.run(["uv", "lock", "--quiet", "--project", str(lib)], check=True, capture_output=True)
        git(folder, "add", "lib")
        git(folder, "commit", "-q", "-m", name)
        commits[name] = git(folder, "rev-parse", "HEAD")
    return folder.as_uri(), commits


def target_text(url: str, locked: bool) -> str:
    more = 'import_paths = ["lib/src"]\nlock_folders = ["lib"]\n' if locked else ""
    return (
        f'url = "{url}"\nrunner = "split"\nimage = "{TEST_IMAGE}"\npython = "/usr/local/bin/python"\n'
        f'user = "{os.getuid()}:{os.getgid()}"\n{more}\n[environment]\n'
    )


def outputs(path: Path) -> dict[str, str]:
    return dict(line.split("=", 1) for line in path.read_text().splitlines() if "=" in line)


def logging_docker(folder: Path) -> tuple[Path, Path]:
    """A folder holding a `docker` that logs its arguments, one call per line, and runs the real docker; and the log."""
    real = shutil.which("docker") or "/usr/bin/docker"
    folder.mkdir()
    log = folder / "docker.log"
    (folder / "docker").write_text(f'#!/usr/bin/env bash\nprintf \'%s\\n\' "$*" >> {log}\nexec {real} "$@"\n')
    (folder / "docker").chmod(0o755)
    return folder, log


class TargetImage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (shutil.which("docker") and shutil.which("uv")):
            raise AssertionError("These tests need docker and uv")
        cls.scratch = Path(tempfile.mkdtemp())
        cls.url, cls.commits = make_locked_target(cls.scratch / "target")
        cls.vault_main = cls.scratch / "main"
        shutil.copytree(TEMPLATE, cls.vault_main)
        (cls.vault_main / "targets" / "test__lib.toml").write_text(target_text(cls.url, locked=True))
        _, cls.vault_data = make_vault_data(cls.scratch)
        cls.requests = 0

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.scratch, ignore_errors=True)

    def step(self, arguments: list[str], work: Path, base: str, **variables: str) -> subprocess.CompletedProcess:
        TargetImage.requests += 1
        common = {"TASK": TASK, "REQUEST": f"i{TargetImage.requests}", "REPO": TEST_REPO, "BASE": base,
                  "TICKET": "A made-up ticket.", "REQUESTED_BY": "made-up-person", "SHAPE": "",
                  "GITHUB_OUTPUT": str(work / "github-output"), **variables}
        return run_script(self.vault_main, self.vault_data, self.scratch, arguments, work=work, **common)

    def planned(self, base: str, **variables: str) -> Path:
        """A fresh WORK in which prepare.sh start and build_image.sh plan start ran on `base`."""
        work = Path(tempfile.mkdtemp(dir=self.scratch))
        (work / "github-output").touch()
        prepared = run_script(self.vault_main, self.vault_data, self.scratch, ["prepare.sh", "start"], work=work,
                              TASK=TASK, REQUEST="p1", REPO=TEST_REPO, BASE=base,
                              TICKET="A made-up ticket.", REPLIES_FIXTURE="")
        self.assertEqual(prepared.returncode, 0, prepared.stderr)
        plan = self.step(["build_image.sh", "plan", "start"], work, base, **variables)
        self.assertEqual(plan.returncode, 0, plan.stderr)
        return work

    def test_the_image_holds_the_lock_files_packages_and_pytest_and_the_settings_name_it_and_the_import_paths(self):
        work = self.planned(self.commits["one"])
        built = self.step(["build_image.sh", "build", "start"], work, self.commits["one"])
        self.assertEqual(built.returncode, 0, built.stderr)
        tag = (work / "image").read_text().strip()
        self.assertTrue(tag.startswith("blamingo-target/test__lib:"), tag)
        planned = outputs(work / "github-output")
        self.assertEqual(planned["needed"], "true")
        self.assertTrue(Path(planned["archive"]).is_file(), "the built image was not saved for the cache")
        imported = subprocess.run(
            ["docker", "run", "--rm", "--network", "none", tag, "python", "-c",
             "import six, pytest; print(six.__version__)"],
            capture_output=True, text=True,
        )
        self.assertEqual((imported.returncode, imported.stdout.strip()), (0, "1.16.0"), imported.stderr)
        # The repo's own code is never in the image: only its third-party packages are.
        own = subprocess.run(["docker", "run", "--rm", "--network", "none", tag, "python", "-c", "import madeup_lib"],
                             capture_output=True, text=True)
        self.assertNotEqual(own.returncode, 0, own.stdout)

        described = subprocess.run(
            ["bash", "-c", 'source "$VAULT_MAIN/scripts/common.sh"; set_runner test/lib; '
                           'printf "%s\\n" "$image"; cat "$settings_file"'],
            env={**os.environ, "VAULT_MAIN": str(self.vault_main), "VAULT_DATA": str(self.vault_data), "WORK": str(work)},
            capture_output=True, text=True,
        )
        self.assertEqual(described.returncode, 0, described.stderr)
        image, settings = described.stdout.split("\n", 1)
        self.assertEqual(image, tag)
        self.assertEqual(json.loads(settings)[TEST_REPO]["import_paths"], ["lib/src"])

    def test_the_same_lock_files_reuse_the_image_with_no_second_build_and_other_lock_files_give_another(self):
        first = self.planned(self.commits["one"])
        self.assertEqual(self.step(["build_image.sh", "build", "start"], first, self.commits["one"]).returncode, 0)
        tag = (first / "image").read_text().strip()
        bin_folder, log = logging_docker(self.scratch / "logging-docker")
        path = f"{bin_folder}:{os.environ['PATH']}"

        def built_again_without_a_build(work: Path) -> list[str]:
            log.unlink(missing_ok=True)
            done = self.step(["build_image.sh", "build", "start"], work, self.commits["one"], PATH=path)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual((work / "image").read_text().strip(), tag)
            calls = log.read_text().splitlines() if log.exists() else []
            self.assertFalse([call for call in calls if call.split()[:1] in (["build"], ["buildx"])
                              or call.split()[:2] in (["image", "build"], ["builder", "build"])], calls)
            return calls

        built_again_without_a_build(self.planned(self.commits["one"]))

        # A fresh CI runner: docker lacks the tag and the workflow's cache restored the archive the first run saved.
        subprocess.run(["docker", "image", "rm", tag], capture_output=True, check=True)
        restored = self.planned(self.commits["one"])
        archive = Path(outputs(restored / "github-output")["archive"])
        archive.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(outputs(first / "github-output")["archive"], archive)
        calls = built_again_without_a_build(restored)
        self.assertTrue([call for call in calls if call.split()[:1] == ["load"]
                         or call.split()[:2] == ["image", "load"]], calls)
        self.assertEqual(subprocess.run(["docker", "image", "inspect", tag], capture_output=True).returncode, 0)

        other = self.planned(self.commits["two"])
        self.assertNotEqual((other / "image").read_text(), (first / "image").read_text())

        # A judge's image comes from the base's lock files, never the head's, and its repo from request.json.
        request = self.vault_data / "open" / TASK / "request.json"
        request.parent.mkdir(parents=True, exist_ok=True)
        self.addCleanup(request.unlink, missing_ok=True)
        request.write_text(json.dumps({"repo": TEST_REPO, "base": self.commits["one"], "requested_by": "made-up-person"}))
        judged = Path(tempfile.mkdtemp(dir=self.scratch))
        (judged / "github-output").touch()
        prepared = run_script(self.vault_main, self.vault_data, self.scratch, ["prepare.sh", "judge"], work=judged,
                              TASK=TASK, REQUEST="j1", HEAD=self.commits["two"], REPLIES_FIXTURE="")
        self.assertEqual(prepared.returncode, 0, prepared.stderr)
        plan = self.step(["build_image.sh", "plan", "judge"], judged, self.commits["two"], REPO="not/allowed")
        self.assertEqual(plan.returncode, 0, plan.stderr)
        self.assertEqual((judged / "image").read_text().strip(), tag)


class TargetWithoutLockFolders(unittest.TestCase):
    def test_a_target_without_lock_folders_keeps_its_image_and_never_calls_docker(self):
        scratch = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, scratch, ignore_errors=True)
        vault_main = scratch / "main"
        shutil.copytree(TEMPLATE, vault_main)
        (vault_main / "targets" / "test__lib.toml").write_text(target_text("file:///nowhere", locked=False))
        _, vault_data = make_vault_data(scratch)
        refusing = scratch / "bin"
        refusing.mkdir()
        log = scratch / "docker.log"
        (refusing / "docker").write_text(f'#!/usr/bin/env bash\nprintf \'%s\\n\' "$*" >> {log}\nexit 1\n')
        (refusing / "docker").chmod(0o755)
        work = Path(tempfile.mkdtemp(dir=scratch))
        (work / "github-output").touch()
        for step in ("plan", "build"):
            done = run_script(vault_main, vault_data, scratch, ["build_image.sh", step, "start"], work=work,
                              TASK=TASK, REQUEST="r1", REPO=TEST_REPO, GITHUB_OUTPUT=str(work / "github-output"),
                              PATH=f"{refusing}:{os.environ['PATH']}")
            self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual((work / "image").read_text().strip(), TEST_IMAGE)
        self.assertEqual(outputs(work / "github-output").get("needed"), "false")
        self.assertFalse(log.exists(), log.read_text() if log.exists() else "")


class ThisReposTarget(unittest.TestCase):
    def test_this_repos_target_judges_its_three_python_folders_from_their_own_lock_files(self):
        target = tomllib.loads((TEMPLATE / "targets" / "Arunjay4213__blamingo.toml").read_text())
        self.assertEqual(target["runner"], "split")
        self.assertEqual(target["import_paths"], ["server/src", "connector/src", "auditor/src"])
        self.assertEqual(target["lock_folders"], ["server", "connector", "auditor"])

    def test_each_workflow_plans_and_builds_the_image_between_prepare_and_its_job_in_steps_with_no_secret(self):
        for job in JOBS:
            with self.subTest(job=job):
                job_steps = steps(workflow(job))

                def index(text: str) -> int:
                    found = [i for i, step in enumerate(job_steps) if text in step.get("run", "")]
                    self.assertEqual(len(found), 1, text)
                    return found[0]

                order = [index(text) for text in (script_of(job, "prepare"), script_of(job, "plan"),
                                                  script_of(job, "build"), f"scripts/{job}.sh")]
                self.assertEqual(order, sorted(order))
                for i in range(order[1], order[2] + 1):
                    self.assertNotIn("secrets", str(job_steps[i]), job_steps[i].get("name"))
                # The workflow's cache restores the archive under the plan's key before the build.
                restores = [i for i in range(order[1] + 1, order[2])
                            if job_steps[i].get("uses", "").startswith("actions/cache")
                            and "outputs.key" in str(job_steps[i].get("with", {}).get("key", ""))
                            and "outputs.archive" in str(job_steps[i].get("with", {}).get("path", ""))]
                self.assertTrue(restores, "no cache step restores the image archive between plan and build")


if __name__ == "__main__":
    unittest.main()
