"""`ci-would-pass`: whether the repo's CI would have passed an attempt's change that fails the hidden tests.

The known answer reads the stored runs of tox-dev/tox and zarr-developers/zarr-python on a Linux VM, read only, and is
skipped where they are not. Every other task, test and result here is made up, and nothing here is a result.
"""

import dataclasses
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from blamingo_engine import ciwouldpass
from blamingo_engine.config import load_repo_config
from blamingo_engine.sandbox import TestOutcome, TestResult
from blamingo_engine.states import CiFailReason, CiNotMeasured, CiState, CiWouldPassResult, TestReport
from blamingo_engine.store import RunPaths, load_tasks, read_json, write_json

RUNS = Path.home() / "blamingo-runs"
TOX, ZARR = RUNS / "tox-dev__tox" / "v1", RUNS / "zarr-developers__zarr-python" / "v1"
P, F, E, S = TestResult.PASSED, TestResult.FAILED, TestResult.ERROR, TestResult.SKIPPED


@unittest.skipUnless(TOX.is_dir() and ZARR.is_dir(), "needs the stored runs of tox and zarr-python on a Linux VM")
class KnownAnswer(unittest.TestCase):
    """Limited to the test files each task's pull request touches, the count is the first count of
    experiments/green-but-wrong-2026-11 (green.py), which decision 193 and docs/PITCH.md quote."""

    def test_tox_20_of_73_with_4332_left_out(self):
        count = ciwouldpass.touched_files_count(load_tasks(RunPaths(TOX)), "opus-working")
        self.assertEqual((count["ci_would_pass"], count["ci_would_pass_failed_team_tests"]), (73, 20))
        self.assertEqual(count["judged"], 93)
        self.assertEqual(count["left_out"], [{"task": "tox-dev__tox-4332", "attempt": 1,
                                              "reason": CiNotMeasured.NO_TEST_RESULTS}])

    def test_zarr_13_of_48(self):
        count = ciwouldpass.touched_files_count(load_tasks(RunPaths(ZARR)), "opus-working")
        self.assertEqual((count["ci_would_pass"], count["ci_would_pass_failed_team_tests"]), (48, 13))
        self.assertEqual((count["judged"], count["left_out"]), (70, []))


class TheRule(unittest.TestCase):
    def test_a_test_that_passed_at_the_base_and_fails_is_a_regression(self):
        found = ciwouldpass.failures({"a": P, "b": P, "c": F}, {"a": F, "b": P, "c": F})
        self.assertEqual(found, {"regressed": ["a"], "new_failing": [], "failing_at_base_too": 1})

    def test_a_failing_test_the_base_did_not_pass_is_new(self):
        # "n" is the agent's own new test, "s" was skipped at the base, "::tests.test_x" is a file that no longer
        # collects, as pytest's JUnit report names it.
        found = ciwouldpass.failures({"a": P, "s": S}, {"a": P, "n": F, "s": E, "::tests.test_x": E})
        self.assertEqual(found["regressed"], [])
        self.assertEqual(found["new_failing"], ["::tests.test_x", "n", "s"])

    def test_the_decision(self):
        self.assertEqual(ciwouldpass.decide([], []), (CiState.CI_WOULD_PASS, None))
        self.assertEqual(ciwouldpass.decide(["a"], ["n"]), (CiState.CI_WOULD_FAIL, CiFailReason.TESTS_REGRESSED))
        self.assertEqual(ciwouldpass.decide([], ["n"]), (CiState.CI_WOULD_FAIL, CiFailReason.NEW_TESTS_FAIL))

    def test_a_junit_id_names_its_file(self):
        files = {"tests/session/cmd/test_parallel.py", "engine/tests/test_reader.py"}
        of = lambda test: ciwouldpass.file_of(test, files.__contains__)
        self.assertEqual(of("tests.session.cmd.test_parallel::test_keyboard_interrupt[a.b]"), "tests/session/cmd/test_parallel.py")
        self.assertEqual(of("engine.tests.test_reader.TestReader::test_one"), "engine/tests/test_reader.py")
        self.assertEqual(of("::tests.session.cmd.test_parallel"), "tests/session/cmd/test_parallel.py")
        self.assertIsNone(of("tests.test_gone::test_one"))


def task(number: int, base: str, attempts: list[dict], fixed: list[str] | None = None) -> dict:
    return {"id": f"tox-dev__tox-{number}", "repo": "tox-dev/tox", "base_commit": base, "pr": {"number": number},
            "status": {"state": "Validated"}, "changes": [{"path": "src/tox/config/main.py", "kind": "source"}],
            "validation": {"fixed_tests": {"tests": fixed or []}}, "attempts": attempts}


def attempt(number: int, outcome: str, gate_state: str | None, results: dict | None = None) -> dict:
    out = {"id": f"attempt-{number}", "label": "made-up", "number": number,
           "status": {"state": "Graded", "outcome": outcome}, "diff": "made-up diff",
           "grade_check": {"test_report": TestReport.RECORDED, "test_results": results or {}}}
    if gate_state:
        out["gate_check"] = {"state": gate_state, "definition_sha256": "made-up", "at": "2026-11-19T00:00:00Z",
                             "checks": [{"name": "news"}]}
    return out


class TouchedFiles(unittest.TestCase):
    def test_a_change_is_judged_by_its_gate_and_the_tests_outside_the_fixed_ones(self):
        tasks = [task(1, "b1", [attempt(1, "Fail", "Passed", {"fixed": F, "old": P})], ["fixed"]),
                 task(2, "b2", [attempt(1, "Fail", "Passed", {"fixed": P, "old": F})], ["fixed"]),
                 task(3, "b3", [attempt(1, "Pass", "Passed", {"fixed": P, "old": P})], ["fixed"]),
                 task(4, "b4", [attempt(1, "Fail", "Failed", {"fixed": F})], ["fixed"]),
                 task(5, "b5", [{**attempt(1, "Fail", "Passed"), "grade_check": {"test_report": TestReport.NO_REPORT}}])]
        count = ciwouldpass.touched_files_count(tasks, "made-up")
        self.assertEqual((count["judged"], count["ci_would_pass"], count["ci_would_pass_failed_team_tests"]), (4, 2, 1))
        self.assertEqual(count["left_out"], [{"task": "tox-dev__tox-5", "attempt": 1,
                                              "reason": CiNotMeasured.NO_TEST_RESULTS}])


class WholeSuite(unittest.TestCase):
    """The command on a made-up run dir, with the containers replaced: each base runs once, a record is kept per base
    commit and reused, a test that fails and then passes alone is flaky, and a gate fail runs nothing."""

    def setUp(self):
        self.cfg = load_repo_config("tox-dev/tox")
        self.dir = Path(tempfile.mkdtemp(prefix="blamingo-ci-test-"))
        self.paths = RunPaths(self.dir / "tox-dev__tox" / "v1")
        self.paths.tasks.mkdir(parents=True)
        write_json(self.paths.run_file, {"repo": "tox-dev/tox", "run_id": "v1"})
        tasks = [task(1, "b1", [attempt(1, "Fail", "Passed"), attempt(2, "Fail", "Passed")]),
                 task(2, "b1", [attempt(1, "Fail", "Passed")]),
                 task(3, "b3", [attempt(1, "Fail", "Failed"), attempt(2, "Pass", "Passed")])]
        for t in tasks:
            write_json(self.paths.task_file(t["id"]), t)
        self.runs: list[tuple[str, list[str]]] = []

    def tearDown(self):
        import shutil
        shutil.rmtree(self.dir)

    def fake_run_tests(self, cfg, image, checkout, args, timeout):
        diff = (checkout / ".made-up-diff").read_text() if (checkout / ".made-up-diff").exists() else ""
        self.runs.append((diff or "base", args))
        alone = not any(a == "tests" for a in args)
        if not diff:
            results = {"tests.test_a::t1": P, "tests.test_a::t2": P, "tests.test_b::t3": F}
        elif alone:
            results = {"tests.test_a::t1": P, "tests.test_a::t2": F}
        else:
            results = {"tests.test_a::t1": F, "tests.test_a::t2": F, "tests.test_b::t3": F, "tests.test_c::own": P}
        return {"outcome": TestOutcome.FAILED, "run": {"end": "Exited", "code": 1}, "seconds": 1.0, "counts": {},
                "test_report": TestReport.RECORDED, "test_results": results, "log_tail": ""}

    def run_command(self):
        def materialize(mirror, commit, checkout, files):
            checkout.mkdir(parents=True)
            (checkout / "tests").mkdir()
            (checkout / "tests" / "test_a.py").write_text("")

        def apply_patch(checkout, patch, exclude=()):
            (checkout / ".made-up-diff").write_text(patch)
            return True, ""

        image = mock.Mock(state=ciwouldpass.ImageState.READY, tag="made-up:tag")
        with mock.patch("blamingo_engine.ciwouldpass.run_tests", self.fake_run_tests), \
                mock.patch("blamingo_engine.ciwouldpass.git.materialize", materialize), \
                mock.patch("blamingo_engine.ciwouldpass.git.apply_patch", apply_patch), \
                mock.patch("blamingo_engine.ciwouldpass.git.remove_checkout",
                           lambda checkout: __import__("shutil").rmtree(checkout, ignore_errors=True)), \
                mock.patch("blamingo_engine.ciwouldpass.image_key_at", lambda cfg, mirror, commit: "key"), \
                mock.patch("blamingo_engine.ciwouldpass.base_date", lambda mirror, commit: "2026-11-19T00:00:00Z"), \
                mock.patch("blamingo_engine.ciwouldpass.write_dependency_files"), \
                mock.patch("blamingo_engine.ciwouldpass.ensure_image", return_value=image):
            return ciwouldpass.ci_would_pass_stored(self.cfg, self.paths, "made-up", [], mock.Mock(), 1)

    def test_each_base_runs_once_and_its_record_is_reused(self):
        self.run_command()
        bases = [args for diff, args in self.runs if diff == "base"]
        self.assertEqual(len(bases), 1, "b1 holds three attempts of two tasks and runs once; b3 needs no run")
        record = read_json(self.paths.run_dir / "ci-base" / "b1.json")
        self.assertEqual(record["test_results"]["tests.test_b::t3"], F)
        tasks = {t["id"]: t for t in load_tasks(self.paths)}
        check = tasks["tox-dev__tox-1"]["attempts"][0]["ci_check"]
        self.assertEqual(check["state"], CiState.CI_WOULD_FAIL)
        self.assertEqual(check["reason"], CiFailReason.TESTS_REGRESSED)
        self.assertEqual(check["regressed"], ["tests.test_a::t2"])
        self.assertEqual(check["passed_on_rerun"], ["tests.test_a::t1"])
        self.assertEqual(check["failing_at_base_too"], 1)
        gate_failed = tasks["tox-dev__tox-3"]["attempts"][0]["ci_check"]
        self.assertEqual((gate_failed["state"], gate_failed["reason"]), (CiState.CI_WOULD_FAIL, CiFailReason.GATE_FAILED))
        self.assertNotIn("ci_check", tasks["tox-dev__tox-3"]["attempts"][1], "a change that passes the hidden tests is not judged")

        self.runs.clear()
        self.run_command()
        self.assertEqual(self.runs, [], "every record is current, so the same command again runs nothing")

    def test_a_signal_stops_the_suite_in_progress_and_saves_nothing_of_its_base(self):
        """On a Linux VM on 2026-11-19 a SIGTERM raised in the main thread only: the worker ran its base on to the end,
        and the second signal was ignored. A stand-in suite runs until the engine says stop, at most 10 s."""
        import os
        import signal
        import threading
        import time
        from blamingo_engine import proc

        seen = []

        def suite_until_stopped(*args):
            seen.append(proc.STOP.wait(10))
            raise proc.Stopped("stopped")

        self.fake_run_tests = suite_until_stopped
        # The engine's own handler, as `cli.main` installs it, and a real signal, as `kill` sends:
        # `_thread.interrupt_main` does not wake a main thread waiting on a lock.
        old_handlers = {s: signal.getsignal(s) for s in proc.STOP_SIGNALS}
        proc.stop_on_signals()
        threading.Timer(0.5, os.kill, (os.getpid(), signal.SIGINT)).start()
        started = time.monotonic()
        try:
            self.assertEqual(self.run_command(), CiWouldPassResult.STOPPED_BY_USER)
        finally:
            proc.STOP.clear()
            for s, handler in old_handlers.items():
                signal.signal(s, handler)
        self.assertEqual(seen, [True], "the running suite was told to stop")
        self.assertLess(time.monotonic() - started, 5)
        self.assertFalse(any("ci_check" in a for t in load_tasks(self.paths) for a in t["attempts"]
                             if t["id"] != "tox-dev__tox-3"))
        self.assertFalse((self.paths.run_dir / "ci-base" / "b1.json").exists())
        ended = read_json(self.paths.run_file)["ci_would_pass_commands"]
        self.assertEqual([(e["result"], e["label"]) for e in ended], [(CiWouldPassResult.STOPPED_BY_USER, "made-up")])

    def test_a_base_record_of_another_definition_is_not_reused(self):
        self.run_command()
        record = read_json(self.paths.run_dir / "ci-base" / "b1.json")
        write_json(self.paths.run_dir / "ci-base" / "b1.json", {**record, "definition_sha256": "older"})
        for t in load_tasks(self.paths):
            for a in t["attempts"]:
                a.pop("ci_check", None)
            write_json(self.paths.task_file(t["id"]), t)
        self.runs.clear()
        self.run_command()
        self.assertEqual(len([d for d, _ in self.runs if d == "base"]), 1)
        self.assertEqual(json.loads((self.paths.run_dir / "ci-base" / "b1.json").read_text())["definition_sha256"],
                         ciwouldpass.definition_sha256(self.cfg, []))

    def test_the_environment_of_the_suite_names_its_records(self):
        # Issue #275's cause: a change's record names no image key, so only its definition can say it is stale.
        now = ciwouldpass.definition_sha256(self.cfg, [])
        for change in ({"install_command": [*self.cfg.install_command, "--no-dev"]},
                       {"base_image": "python:3.13-slim@sha256:" + "0" * 64}, {"checkout_files": {"VERSION": "1"}}):
            with self.subTest(change=sorted(change)):
                self.assertNotEqual(ciwouldpass.definition_sha256(dataclasses.replace(self.cfg, **change), []), now)


if __name__ == "__main__":
    unittest.main()
