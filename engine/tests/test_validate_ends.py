"""The `validate` command run whole, `cli.main` to its exit code, on a made-up repo of two tasks, with Docker stood in
by fake_docker.py. No container, image, agent or model. Audit part 3, items 5 and 6 (issue #240).

Only Docker and the statement's checks are stood in: the loop, the checks, the image build and its record, the
container's start, `docker kill` and `docker rm`, the image scope and the `run.json` entry are the engine's own.
"""

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from blamingo_engine import states
from blamingo_engine.store import RunPaths, load_tasks, read_json, save_task, write_json

TESTS = Path(__file__).parent
REPO = "marshmallow-code/marshmallow"
TASK_IDS = ["marshmallow-code__marshmallow-1", "marshmallow-code__marshmallow-2"]

VALIDATE = """
import shutil, sys
from blamingo_engine import cli, sandbox, validate

run_dir, fake_bin = sys.argv[1], sys.argv[2]
sandbox.DOCKER_ENV["PATH"] = fake_bin + ":" + sandbox.DOCKER_ENV["PATH"]
for path in (None, sandbox.DOCKER_ENV["PATH"]):
    if shutil.which("docker", path=path) != fake_bin + "/docker":
        sys.exit("the real docker would be used")
validate.statement.settle = lambda *a: None
validate.statement.too_long = lambda *a: None
validate.fairness.public_sources = lambda *a: []
validate.hostprograms.versions = lambda: {}
validate.free_disk_gb = lambda: 100.0
sys.argv = ["blamingo-engine", "validate", "--run", run_dir, "--jobs", "2"]
cli.main()
"""


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def git(*args: str, cwd: Path) -> str:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, check=True,
                          capture_output=True, text=True).stdout.strip()


class Validate:
    """A run directory of two Candidates at one base commit, a fake `docker` on the PATH, and the command running."""

    def __init__(self, test: unittest.TestCase, root: Path, build_mode: str = "", run_mode: str = ""):
        self.state, self.bin = root / "docker-state", root / "bin"
        self.state.mkdir()
        self.bin.mkdir()
        for name, value in (("build_mode", build_mode), ("run_mode", run_mode)):
            if value:
                (self.state / name).write_text(value)
        docker = self.bin / "docker"
        docker.write_text(f'#!/bin/sh\nexec {sys.executable} -I {TESTS / "fake_docker.py"} {self.state} "$@"\n')
        docker.chmod(0o755)
        source = root / "source"
        source.mkdir()
        (source / "pyproject.toml").write_text("[project]\nname = 'made-up'\n")
        git("init", "--quiet", "--initial-branch", "main", cwd=source)
        git("add", "pyproject.toml", cwd=source)
        git("commit", "--quiet", "-m", "base", cwd=source)
        commit = git("rev-parse", "HEAD", cwd=source)
        self.paths = RunPaths(root / "runs" / "marshmallow-code__marshmallow" / "v1")
        self.paths.tasks.mkdir(parents=True)
        git("clone", "--quiet", "--bare", str(source), str(self.paths.mirror), cwd=root)
        for task_id in TASK_IDS:
            save_task(self.paths, states.new_candidate({"id": task_id, "base_commit": commit, "tests_to_run": ["tests/test_new.py"],
                                                        "test_patch": "", "gold_patch": ""}))
        write_json(self.paths.run_file, {"repo": REPO, "run_id": "v1", "statement_kind": "PullRequestWithInterface"})
        # The fake first on both PATHs: the engine's own, and the one `sandbox` gives `docker run`.
        self.command = subprocess.Popen([sys.executable, "-c", VALIDATE, str(self.paths.run_dir), str(self.bin)],
                                        env={**os.environ, "PATH": f"{self.bin}:{os.environ['PATH']}"},
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        test.addCleanup(self.kill_all)

    def kill_all(self) -> None:
        if self.command.poll() is None:
            self.command.kill()
        self.command.communicate()
        for pid in self.pids():
            if alive(pid):
                os.kill(pid, signal.SIGKILL)

    def pids(self) -> list[int]:
        files = [*(self.state / "containers").glob("*"), self.state / "build.pid"]
        return [int(f.read_text()) for f in files if f.exists()]

    def wait_for(self, what, seconds: float = 60) -> None:
        deadline = time.monotonic() + seconds
        while not what():
            if time.monotonic() > deadline or self.command.poll() is not None:
                raise AssertionError(f"not reached; the command printed:\n{self.command.communicate()[0]}")
            time.sleep(0.1)

    def end(self, seconds: float) -> tuple[int, str]:
        try:
            output = self.command.communicate(timeout=seconds)[0]
        except subprocess.TimeoutExpired:
            raise AssertionError(f"the command had not ended {seconds} s later") from None
        return self.command.returncode, output

    def calls(self) -> list[list[str]]:
        return [json.loads(line) for line in (self.state / "calls.log").read_text().splitlines()]

    def built_tags(self) -> list[str]:
        return [c[c.index("--tag") + 1] for c in self.calls() if c[0] == "build"]

    def images_left(self) -> list[str]:
        return sorted(p.name for p in (self.state / "images").glob("*"))

    def task_states(self) -> list[tuple[str, str | None]]:
        return [(t["status"]["state"], t["status"].get("reason")) for t in load_tasks(self.paths)]

    def last_end(self) -> dict:
        return read_json(self.paths.run_file).get("validations", [{}])[-1]


class StoppedWhileChecksRun(unittest.TestCase):
    """Both tasks' first check is a container that would run 60 s. The server sends SIGTERM and waits 60 s before a
    SIGKILL; a tmux kill-session sends SIGHUP, and under `uv run` it comes twice."""

    def stopped_by(self, signum: signal.Signals, times: int = 1) -> None:
        with tempfile.TemporaryDirectory() as temp:
            run = Validate(self, Path(temp), run_mode="hang")
            run.wait_for(lambda: len(list((run.state / "containers").glob("*"))) == 2)
            containers = run.pids()
            sent = time.monotonic()
            for _ in range(times):
                run.command.send_signal(signum)
            code, output = run.end(15)
            self.assertLess(time.monotonic() - sent, 10, output)
            self.assertEqual(code, 2, output)
            self.assertEqual([p for p in containers if alive(p)], [], "a container runs on after the command")
            names = [c[c.index("--name") + 1] for c in run.calls() if c[0] == "run" and "--name" in c]
            self.assertEqual(sorted(c[-1] for c in run.calls() if c[0] in ("kill", "rm")), sorted(names * 2))
            tag = run.built_tags()[0]
            self.assertIn(["rmi", "--force", tag], run.calls(), "the image was not removed by its tag")
            self.assertEqual(run.images_left(), [])
            self.assertEqual(run.task_states(), [("Candidate", None)] * 2)
            self.assertEqual((run.last_end()["result"], run.last_end()["checked"]), ("StoppedByUser", 0))

    def test_sigterm_as_the_server_sends_it(self):
        self.stopped_by(signal.SIGTERM)

    def test_sighup_as_tmux_kill_session_sends_it(self):
        self.stopped_by(signal.SIGHUP)

    def test_two_hangups_as_the_terminal_and_uv_run_send_them(self):
        self.stopped_by(signal.SIGHUP, times=2)


class StoppedWhileAnImageBuilds(unittest.TestCase):
    def test_the_build_is_killed_and_not_recorded_as_failed(self):
        with tempfile.TemporaryDirectory() as temp:
            run = Validate(self, Path(temp), build_mode="hang")
            run.wait_for(lambda: (run.state / "build.pid").exists())
            build = run.pids()[0]
            sent = time.monotonic()
            run.command.send_signal(signal.SIGTERM)
            code, output = run.end(15)
            self.assertLess(time.monotonic() - sent, 10, output)
            self.assertEqual(code, 2, output)
            self.assertFalse(alive(build), "the image build runs on after the command")
            self.assertEqual(list(run.paths.images.glob("*.json")), [], "the killed build left an image record")
            self.assertEqual(run.task_states(), [("Candidate", None)] * 2)
            self.assertEqual(run.last_end()["result"], "StoppedByUser")


class Ends(unittest.TestCase):
    def test_a_run_whose_every_image_failed_to_build_ends_no_image_built_with_exit_3(self):
        with tempfile.TemporaryDirectory() as temp:
            run = Validate(self, Path(temp), build_mode="fail")
            code, output = run.end(60)
            self.assertEqual(code, 3, output)
            self.assertEqual(run.task_states(), [("Rejected", "ImageBuildFailed")] * 2)
            self.assertEqual({k: run.last_end()[k] for k in ("result", "checked", "image_build_failed")},
                             {"result": "NoImageBuilt", "checked": 2, "image_build_failed": 2})

    def test_a_run_whose_checks_end_is_completed_with_exit_0(self):
        with tempfile.TemporaryDirectory() as temp:
            run = Validate(self, Path(temp))
            code, output = run.end(60)
            self.assertEqual(code, 0, output)
            self.assertEqual(run.task_states(), [("Rejected", "NotRed")] * 2)
            self.assertEqual((run.last_end()["result"], run.last_end()["checked"]), ("Completed", 2))
            [tag] = run.built_tags()
            self.assertTrue(tag.startswith("blamingo-env/marshmallow-code__marshmallow:"), tag)
            self.assertIn(["rmi", "--force", tag], run.calls())
            self.assertEqual(run.images_left(), [])


if __name__ == "__main__":
    unittest.main()
