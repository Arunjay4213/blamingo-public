"""`gate`, `fixed-tests`, `own-tests`, `recheck`, `cluster` and `rewrite` stopped by SIGTERM while their worker pools
run, each command run whole, `cli.main` to its exit code (issue #311). No container, agent or model call: Docker is
stood in by fake_docker.py, Claude Code by the stand-in of standin_calls.py in its `hang` mode, and both run 60 s.

The server stops a command with SIGTERM and sends SIGKILL 60 s later. Before the fix the signal reached the main
thread only: the pools ran every job they held, queued ones included, to its end.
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

import synthetic_run
from test_validate_ends import alive, git

from blamingo_engine import states
from blamingo_engine.store import RunPaths, load_tasks, read_json, save_task, write_json

TESTS = Path(__file__).parent
REPO = "marshmallow-code/marshmallow"
STOP_SECONDS = 10

# The engine's own command with the repo config of marshmallow and one made-up gate check, and the fake `docker`
# first on both PATHs: the engine's own, and the one `sandbox` gives `docker run`.
DOCKER_COMMAND = """
import dataclasses, shutil, sys
from blamingo_engine import cli, config, sandbox

fake_bin, *argv = sys.argv[1:]
sandbox.DOCKER_ENV["PATH"] = fake_bin + ":" + sandbox.DOCKER_ENV["PATH"]
for path in (None, sandbox.DOCKER_ENV["PATH"]):
    if shutil.which("docker", path=path) != fake_bin + "/docker":
        sys.exit("the real docker would be used")
made_up = dataclasses.replace(config.load_repo_config("marshmallow-code/marshmallow"), gate=[
    config.GateCheck(name="lint", source="made up", config_paths=[], command=["lint", "{changed_files}"])])
cli.load_repo_config = lambda repo: made_up
sys.argv = ["blamingo-engine", *argv]
cli.main()
"""

# The engine's own command with its copy of Claude Code replaced by the stand-in and a made-up Foundry file, as
# `standin_calls.py run` does. The run is made up and has no repo config, so marshmallow's is used. recheck's statement
# rules read fields a made-up task lacks, so they decide nothing here: what is tested is its pool and its calls. With
# DECIDE_SECONDS set, each task's decision takes that long instead, one task at a time.
MODEL_COMMAND = """
import os, sys, time
from pathlib import Path
from unittest import mock
import madeupkey, standin_calls
from blamingo_engine import agentbinary, cli, config, recheck, states

folder, *argv = sys.argv[1:]
folder = Path(folder)
standin_calls.install(folder, "hang")
made_up = config.load_repo_config("marshmallow-code/marshmallow")
cli.load_repo_config = lambda repo: made_up
recheck.fairness.public_sources = lambda *a: []
seconds = float(os.environ.get("DECIDE_SECONDS", "0"))
rejected = set(filter(None, os.environ.get("REJECT", "").split(",")))

def decide(cfg, paths, task, kind, sources):
    (folder / f"decided-{task['id']}").touch()
    time.sleep(seconds)
    # What the statement rules would have given a made-up task, so its row can be made.
    task.setdefault("statement", {"kind": kind, "state": states.StatementState.COMPLETE, "parts": [], "text": ""})
    task["prompt"].setdefault("removed", [])
    task["pr"].setdefault("body", "")
    task.setdefault("linked_issue", {})
    return [], (states.RejectReason.HIDDEN_NAME, "made up") if task["id"] in rejected else None

recheck.decide = decide
if seconds:
    recheck.DECIDE_JOBS = 1
save_seconds = float(os.environ.get("SAVE_SECONDS", "0"))
if save_seconds:
    save_task = recheck.save_task

    def slow_save(paths, task):
        save_task(paths, task)
        (folder / f"saved-{task['id']}").touch()
        time.sleep(save_seconds)

    recheck.save_task = slow_save
with madeupkey.made_up_foundry_file(), mock.patch.object(agentbinary, "BINARIES_DIR", folder / "claude"), \\
        mock.patch.object(sys, "argv", ["blamingo-engine", *argv]):
    cli.main()
"""


class Command:
    """One engine command running in its own process."""

    def __init__(self, test: unittest.TestCase, args: list[str], env: dict[str, str] | None = None):
        self.process = subprocess.Popen(args, cwd=TESTS, env={**os.environ, **(env or {})},
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        test.addCleanup(self.kill)

    def kill(self) -> None:
        if self.process.poll() is None:
            self.process.kill()
        if not self.process.stdout.closed:
            self.process.communicate()

    def wait_for(self, what, seconds: float = 60) -> None:
        deadline = time.monotonic() + seconds
        while not what():
            if time.monotonic() > deadline or self.process.poll() is not None:
                raise AssertionError(f"not reached; the command printed:\n{self.process.communicate()[0]}")
            time.sleep(0.1)

    def stop(self) -> tuple[int, str, float]:
        """SIGTERM, as the server sends it: the exit code, what the command printed, and the seconds it took to end."""
        sent = time.monotonic()
        self.process.send_signal(signal.SIGTERM)
        try:
            output = self.process.communicate(timeout=STOP_SECONDS + 5)[0]
        except subprocess.TimeoutExpired:
            raise AssertionError(f"the command had not ended {STOP_SECONDS + 5} s after SIGTERM") from None
        return self.process.returncode, output, time.monotonic() - sent


def tasks_of(paths: RunPaths) -> dict[str, dict]:
    return {t["id"]: t for t in load_tasks(paths)}


class DockerRun:
    """A run directory of three Validated tasks at one base commit, each with one Graded attempt whose diff adds a test,
    and a fake `docker` whose containers run 60 s."""

    def __init__(self, root: Path):
        self.state, self.bin = root / "docker-state", root / "bin"
        self.state.mkdir()
        self.bin.mkdir()
        (self.state / "run_mode").write_text("hang")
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
        own_test = ("diff --git a/tests/test_own.py b/tests/test_own.py\nnew file mode 100644\n--- /dev/null\n"
                    "+++ b/tests/test_own.py\n@@ -0,0 +1,2 @@\n+def test_own():\n+    assert True\n")
        for number in (1, 2, 3):
            task = states.new_candidate({"id": f"marshmallow-code__marshmallow-{number}", "repo": REPO,
                                         "base_commit": commit, "pr": {"number": number, "head_sha": commit},
                                         "tests_to_run": ["tests/test_new.py"], "test_patch": "", "gold_patch": "",
                                         "changes": [], "validation": {}})
            states.accept(task)
            task["attempts"] = [{"id": f"baseline-{number}", "label": "baseline", "number": 1, "diff": own_test,
                                 "status": {"state": "Graded", "outcome": "Fail"},
                                 "grade_check": {"outcome": "Failed", "counts": {"failed": 1}}}]
            save_task(self.paths, task)
        write_json(self.paths.run_file, {"repo": REPO, "run_id": "v1", "statement_kind": "PullRequestWithInterface"})

    def calls(self) -> list[list[str]]:
        return [json.loads(line) for line in (self.state / "calls.log").read_text().splitlines()]

    def pids(self) -> list[int]:
        folder = self.state / "containers"
        return [int(f.read_text()) for f in folder.glob("*")] if folder.is_dir() else []


class StoppedWhileContainersRun(unittest.TestCase):
    """Two tasks' first container runs (`--jobs 2`), and the third task waits in the pool."""

    def stopped(self, command: list[str], record: str) -> None:
        with tempfile.TemporaryDirectory() as temp:
            run = DockerRun(Path(temp))
            before = tasks_of(run.paths)
            started = Command(self, [sys.executable, "-c", DOCKER_COMMAND, str(run.bin), *command, "--run",
                                     str(run.paths.run_dir), "--jobs", "2"], {"PATH": f"{run.bin}:{os.environ['PATH']}"})
            started.wait_for(lambda: len(run.pids()) == 2)
            containers = run.pids()
            code, output, seconds = started.stop()
            self.assertLess(seconds, STOP_SECONDS, output)
            self.assertEqual(code, 2, output)
            self.assertEqual([p for p in containers if alive(p)], [], f"a container runs on after the command\n{output}")
            names = [c[c.index("--name") + 1] for c in run.calls() if c[0] == "run" and "--name" in c]
            self.assertEqual(len(names), 2, f"the queued task started a container after the stop\n{output}")
            self.assertEqual(sorted(c[-1] for c in run.calls() if c[0] in ("kill", "rm")), sorted(names * 2))
            self.assertEqual(list((run.state / "images").glob("*")), [], "the image was not removed")
            self.assertEqual(list(run.paths.work.glob("*")), [], "a checkout was left")
            self.assertEqual(tasks_of(run.paths), before, "a killed run was saved as a result")
            self.assertEqual(read_json(run.paths.run_file)[record][-1]["result"], "StoppedByUser", output)

    def test_gate(self):
        self.stopped(["gate", "--label", "baseline"], "gate_commands")

    def test_fixed_tests(self):
        self.stopped(["fixed-tests", "--label", "baseline"], "fixed_tests_commands")

    def test_own_tests(self):
        self.stopped(["own-tests", "--label", "baseline"], "own_tests_commands")


class StoppedWhileOneContainerRuns(unittest.TestCase):
    """Commands that ended with Python's KeyboardInterrupt and recorded no end before (#312's Known issues): the three
    tasks share one base commit, so one container runs."""

    def stopped(self, command: list[str], record: str, prepare=None) -> tuple[DockerRun, str]:
        with tempfile.TemporaryDirectory() as temp:
            run = DockerRun(Path(temp))
            if prepare:
                prepare(run)
            before = tasks_of(run.paths)
            started = Command(self, [sys.executable, "-c", DOCKER_COMMAND, str(run.bin), *command, "--run",
                                     str(run.paths.run_dir)], {"PATH": f"{run.bin}:{os.environ['PATH']}"})
            started.wait_for(lambda: len(run.pids()) == 1)
            containers = run.pids()
            code, output, seconds = started.stop()
            self.assertLess(seconds, STOP_SECONDS, output)
            self.assertEqual(code, 2, output)
            self.assertNotIn("Traceback", output)
            self.assertEqual([p for p in containers if alive(p)], [], f"a container runs on after the command\n{output}")
            self.assertEqual(tasks_of(run.paths), before, "a killed run was saved as a result")
            self.assertEqual(read_json(run.paths.run_file)[record][-1]["result"], "StoppedByUser", output)
            return run, output

    def test_ci_would_pass(self):
        def gate_passed(run: DockerRun) -> None:
            for task in load_tasks(run.paths):
                for attempt in task["attempts"]:
                    attempt["gate_check"] = {"state": "Passed", "checks": []}
                # The summary after the command counts each attempt in the area of its task's source files.
                task["changes"] = [{"path": "src/made_up.py", "kind": "source"}]
                save_task(run.paths, task)

        run, output = self.stopped(["ci-would-pass", "--label", "baseline"], "ci_would_pass_commands", gate_passed)
        self.assertFalse((run.paths.run_dir / "ci-base").exists(), "the killed suite at the base was saved")

    def test_suite(self):
        run, output = self.stopped(["suite", "--sample", "2", "--seed", "1"], "suite_commands")
        self.assertFalse((run.paths.run_dir / "suite.json").exists())

    def test_a_command_with_no_record_of_its_own_exits_2(self):
        # `grade` changes no stored record, so it has no end to record; it still ends as a stop.
        with tempfile.TemporaryDirectory() as temp:
            run = DockerRun(Path(temp))
            started = Command(self, [sys.executable, "-c", DOCKER_COMMAND, str(run.bin), "grade", "--task",
                                     "marshmallow-code__marshmallow-1", "--diff", "gold", "--run", str(run.paths.run_dir)],
                              {"PATH": f"{run.bin}:{os.environ['PATH']}"})
            started.wait_for(lambda: len(run.pids()) == 1)
            code, output, seconds = started.stop()
            self.assertLess(seconds, STOP_SECONDS, output)
            self.assertEqual(code, 2, output)
            self.assertIn("grade: StoppedByUser", output)
            self.assertNotIn("Traceback", output)


class ModelRun:
    """The made-up run of synthetic_run.py: four Validated working-set tasks, each with one failed attempt, and a folder
    for the stand-in for Claude Code."""

    def __init__(self, root: Path):
        self.paths = RunPaths(synthetic_run.build(root))
        self.folder = root / "standin"
        self.folder.mkdir()
        # The made-up held-out task has no prompt, which recheck reads of every task.
        run = read_json(self.paths.run_file)
        for task_id in run["split"]["held_out"]:
            self.paths.task_file(task_id).unlink()
        run["split"]["held_out"] = []
        write_json(self.paths.run_file, run)
        self.task_ids = run["split"]["working"]

    def events(self, kind: str) -> list[dict]:
        log = self.folder / "calls.log"
        return [e for e in map(json.loads, log.read_text().splitlines()) if e["event"] == kind] if log.exists() else []


class StoppedWhileModelCallsRun(unittest.TestCase):
    """Two calls run (`--calls 2`), and the other two tasks wait for room."""

    def stopped(self, command: list[str], check) -> None:
        with tempfile.TemporaryDirectory() as temp:
            run = ModelRun(Path(temp))
            before, run_before = tasks_of(run.paths), read_json(run.paths.run_file)
            started = Command(self, [sys.executable, "-c", MODEL_COMMAND, str(run.folder), *command, "--calls", "2",
                                     "--run", str(run.paths.run_dir)])
            started.wait_for(lambda: len(run.events("start")) == 2)
            calls = [e["pid"] for e in run.events("start")]
            code, output, seconds = started.stop()
            self.assertLess(seconds, STOP_SECONDS, output)
            self.assertEqual(code, 2, output)
            self.assertEqual([p for p in calls if alive(p)], [], f"a Claude Code process runs on after the command\n{output}")
            self.assertEqual(len(run.events("start")), 2, f"a call started after the stop\n{output}")
            self.assertEqual(run.events("end"), [], "a call ran to its end")
            for task_id in run.task_ids:
                for step in ("cluster", "rewrite"):
                    self.assertFalse(run.paths.agent_workspace(f"{step}-{task_id}").exists(), "a checkout was left")
            self.assertEqual(tasks_of(run.paths), before, "a killed call was saved as a result")
            check(run, read_json(run.paths.run_file), run_before, output)

    def test_cluster(self):
        def check(run: ModelRun, run_json: dict, run_before: dict, output: str) -> None:
            record = read_json(run.paths.run_dir / "cluster.json")
            self.assertEqual(record["status"]["state"], "StoppedByUser", output)
            self.assertEqual(record["commands"][-1]["result"], "StoppedByUser")
            self.assertEqual({e["status"]["state"] for e in record["tasks"].values()}, {"Pending"},
                             "a killed call was recorded as a failed classing")
            self.assertEqual(record["calls"], [])
            self.assertFalse((run.paths.run_dir / "causes.json").exists())

        self.stopped(["cluster", "--max-cost", "1"], check)

    def test_rewrite(self):
        def check(run: ModelRun, run_json: dict, run_before: dict, output: str) -> None:
            self.assertEqual(run_json["rewrite_commands"][-1]["result"], "StoppedByUser", output)

        self.stopped(["rewrite", "--set", "working", "--max-cost", "2"], check)

    def test_recheck_judge(self):
        def check(run: ModelRun, run_json: dict, run_before: dict, output: str) -> None:
            self.assertEqual(run_json["rechecks"][-1]["result"], "StoppedByUser", output)
            self.assertEqual(run_json["split"], run_before["split"])
            self.assertNotIn("statement_kind", run_json, "a stopped recheck changed the run's statement kind")

        self.stopped(["recheck", "--judge", "--max-cost", "1"], check)

    def test_fix(self):
        with tempfile.TemporaryDirectory() as temp:
            run = ModelRun(Path(temp))
            write_json(run.paths.run_dir / "cluster.json", {
                "repo": "synthetic/registry", "run_id": "v1", "status": {"state": "Completed"}, "min_tasks_per_cause": 2,
                "tasks": {}, "behaviours": [],
                "causes": [{"id": "C1", "state": "Counted", "fact": "made up", "locations": [], "claims": [],
                            "tasks": run.task_ids[:2]}]})
            started = Command(self, [sys.executable, "-c", MODEL_COMMAND, str(run.folder), "fix", "--max-cost", "1",
                                     "--run", str(run.paths.run_dir)])
            started.wait_for(lambda: len(run.events("start")) == 1)
            calls = [e["pid"] for e in run.events("start")]
            code, output, seconds = started.stop()
            self.assertLess(seconds, STOP_SECONDS, output)
            self.assertEqual(code, 2, output)
            self.assertEqual([p for p in calls if alive(p)], [], f"a Claude Code process runs on after the command\n{output}")
            notes = read_json(run.paths.run_dir / "fix-notes.json")
            self.assertEqual((notes["status"]["state"], notes["status"]["reason"]), ("Stopped", "StoppedByUser"), output)
            # The killed call reported no cost, so it counts at the most a call may cost, which the server adds up.
            self.assertEqual(notes["cost_usd"], 0.25)
            self.assertFalse((run.paths.run_dir / "fix.patch").exists())


class StoppedWhileRecheckDecides(unittest.TestCase):
    """recheck's own pool, which runs no program: one task's checks run, and three wait in the pool."""

    def test_the_tasks_in_the_pool_are_not_decided(self):
        with tempfile.TemporaryDirectory() as temp:
            run = ModelRun(Path(temp))
            before, run_before = tasks_of(run.paths), read_json(run.paths.run_file)
            started = Command(self, [sys.executable, "-c", MODEL_COMMAND, str(run.folder), "recheck", "--run",
                                     str(run.paths.run_dir)], {"DECIDE_SECONDS": "2"})
            started.wait_for(lambda: list(run.folder.glob("decided-*")))
            code, output, seconds = started.stop()
            self.assertLess(seconds, 4, output)
            self.assertEqual(code, 2, output)
            self.assertEqual(len(list(run.folder.glob("decided-*"))), 1, f"a queued task was decided after the stop\n{output}")
            self.assertEqual(tasks_of(run.paths), before)
            run_json = read_json(run.paths.run_file)
            self.assertEqual(run_json["rechecks"][-1]["result"], "StoppedByUser", output)
            self.assertEqual(run_json["split"], run_before["split"])


class StoppedWhileRecheckWrites(unittest.TestCase):
    """recheck's last step, which writes each task's new state and then the split: SIGTERM after the first task file,
    with two of the four tasks rejected. Before the fix the step broke off there, and the split still held them."""

    def test_the_states_and_the_split_are_written_whole(self):
        with tempfile.TemporaryDirectory() as temp:
            run = ModelRun(Path(temp))
            rejected = run.task_ids[1::2]
            started = Command(self, [sys.executable, "-c", MODEL_COMMAND, str(run.folder), "recheck", "--no-outcomes",
                                     "--run", str(run.paths.run_dir)],
                              {"REJECT": ",".join(rejected), "SAVE_SECONDS": "0.5"})
            started.wait_for(lambda: list(run.folder.glob("saved-*")))
            code, output, seconds = started.stop()
            self.assertLess(seconds, STOP_SECONDS, output)
            self.assertEqual(len(list(run.folder.glob("saved-*"))), len(run.task_ids), output)
            tasks = tasks_of(run.paths)
            self.assertEqual(sorted(t for t in run.task_ids if tasks[t]["status"]["state"] == "Rejected"), sorted(rejected))
            run_json = read_json(run.paths.run_file)
            self.assertEqual(run_json["split"]["working"], [t for t in run.task_ids if t not in rejected], output)
            self.assertEqual(run_json["rechecks"][-1]["result"], "Completed")
            self.assertEqual(sorted(run_json["rechecks"][-1]["Rejected"]), sorted(rejected))
            # The work was all written before the command could stop, so it ends as it would have.
            self.assertEqual(code, 0, output)


if __name__ == "__main__":
    unittest.main()
