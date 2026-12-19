"""run-set's loop with the attempt stood in (standin_runset.py): what happens after an exception in the loop, with a
closed output pipe, and with a task named twice; and report.json over the attempts it made. No container, agent or
model. Issue #233, items c, f, g and i.
"""

import itertools
import os
import signal
import tempfile
import threading
import time
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

from standin_runset import arms, make_run, run
from test_limits import CONSTRUCTED_ASSISTANT_ANSWER, RECORDED_INIT_OPUS, run_stood_in_attempt, stream

from blamingo_engine import agent, cases, fixedtests, gate, images, owntests, proc, prove, report, result, runset, states
from blamingo_engine.config import load_repo_config
from blamingo_engine.store import load_tasks, read_json, save_task, write_json

LONG = 6.0


class ExceptionInTheLoop(unittest.TestCase):
    """One attempt raises what a full disk raises from run_attempt's last save, while three others run. A SIGINT then
    comes. The running attempts must stop on it, and run.json must hold the command's entry with its spend."""

    def test_a_signal_still_stops_the_running_attempts_and_the_spend_is_recorded(self):
        def behave(task_id, label, number):
            if task_id.endswith("-1"):
                return {"seconds": 0.3, "raise": OSError(28, "No space left on device")}
            return {"seconds": LONG}

        with tempfile.TemporaryDirectory() as temp:
            paths, ids = make_run(Path(temp), 4)
            timer = threading.Timer(1.0, os.kill, (os.getpid(), signal.SIGINT))
            timer.start()
            self.addCleanup(timer.cancel)
            started = time.monotonic()
            with self.assertRaises(OSError):
                run(paths, ids, arms("a-none"), behave)
            self.assertLess(time.monotonic() - started, LONG - 2, "the running attempts were not stopped by the signal")
            ended = [(a["status"]["state"], a["status"].get("reason")) for t in load_tasks(paths)[1:]
                     for a in t["attempts"]]
            self.assertEqual(ended, [("Errored", "Interrupted")] * 3)
            entries = read_json(paths.run_file).get("run_sets", [])
            self.assertEqual(len(entries), 1, "run.json has no entry for the command")
            self.assertEqual((entries[0]["result"], entries[0]["unknown_cost_attempts"]),
                             (states.SetResult.STOPPED_BY_ENGINE_ERROR, 1))
            self.assertIn("No space left on device", entries[0]["engine_error"])
            self.assertEqual(entries[0]["spent_usd"], 0.3)
            self.assertEqual(len(entries[0]["attempts_finished"]), 4)

    def test_an_attempt_that_raises_what_is_no_exception_is_counted_and_the_others_still_stop(self):
        """Issue #256, item 9, the reviewer's `v_runset.py`, case c2: two attempts end with SystemExit, which the loop
        caught but the count of a finished attempt and the drain did not. The second ended the drain early, so the
        pool waited for the other attempts with no signal heard, and neither was counted at its limit."""
        def behave(task_id, label, number):
            if task_id.endswith(("-1", "-2")):
                return {"seconds": 0.3 * int(task_id[-1]), "raise": SystemExit(f"made-up exit {task_id[-1]}")}
            return {"seconds": LONG}

        with tempfile.TemporaryDirectory() as temp:
            paths, ids = make_run(Path(temp), 4)
            timer = threading.Timer(1.0, os.kill, (os.getpid(), signal.SIGINT))
            timer.start()
            self.addCleanup(timer.cancel)
            started = time.monotonic()
            with self.assertRaises(SystemExit):
                run(paths, ids, arms("a-none"), behave)
            self.assertLess(time.monotonic() - started, LONG - 2, "the running attempts were not stopped by the signal")
            entry = read_json(paths.run_file)["run_sets"][0]
            self.assertEqual((entry["unknown_cost_attempts"], len(entry["attempts_finished"])), (2, 4))

    def test_a_closed_output_pipe_does_not_stop_the_command(self):
        def closed(*args, **kwargs):
            raise BrokenPipeError(32, "Broken pipe")

        with tempfile.TemporaryDirectory() as temp:
            paths, ids = make_run(Path(temp), 3)
            result, started = run(paths, ids, arms("a-none"), lambda *a: {"seconds": 0.01}, printer=closed)
            self.assertEqual((result, len(started)), (states.SetResult.COMPLETED, 3))
            self.assertIn("Completed", paths.run_set_log.read_text())


class TaskNamedTwice(unittest.TestCase):
    def test_a_task_named_twice_is_refused_before_any_attempt(self):
        with tempfile.TemporaryDirectory() as temp:
            paths, ids = make_run(Path(temp), 2)
            with self.assertRaises(SystemExit) as refused:
                run(paths, [ids[0], ids[0], ids[1]], arms("a-none"), lambda *a: {"seconds": 0.01})
            self.assertIn(f"tasks named more than once: {ids[0]}", str(refused.exception))
            self.assertEqual([t.get("attempts", []) for t in load_tasks(paths)], [[], []])

    def test_a_task_named_by_another_spelling_is_refused_with_a_message(self):
        """Issue #256, item 9, `v_runset.py`, case g2: `--tasks a,./a` gave a KeyError traceback."""
        with tempfile.TemporaryDirectory() as temp:
            paths, ids = make_run(Path(temp), 2)
            with self.assertRaises(SystemExit) as refused:
                run(paths, [ids[0], f"./{ids[0]}", ids[1]], arms("a-none"), lambda *a: {"seconds": 0.01})
            self.assertIn(f"not a task of this run: ./{ids[0]}", str(refused.exception))


class ReportHasNoPooledFigure(unittest.TestCase):
    """report.json gave a pass rate, failed tasks and a cost over every label, rejected tasks included (#233 f)."""

    def test_every_pass_rate_and_cost_is_per_label(self):
        def behave(task_id, label, number):
            passed = label == "b-fix" or task_id.endswith(("-1", "-2"))
            return {"seconds": 0.005, "outcome": states.Outcome.PASS if passed else states.Outcome.FAIL}

        with tempfile.TemporaryDirectory() as temp:
            paths, ids = make_run(Path(temp), 10)
            write_json(paths.run_file, {**read_json(paths.run_file), "mine": {"merged_prs": 10}})
            run(paths, ids, arms("a-none", "b-fix"), behave)
            for task_id in ids[8:]:
                task = read_json(paths.task_file(task_id))
                states.reject_validated(task, states.RejectReason.HIDDEN_NAME, "stand-in")
                save_task(paths, task)
            made = report.report(paths)
            self.assertEqual(read_json(paths.run_dir / "report.json"), made)
            pooled = {"pass_rate", "failed_tasks", "cost_usd_total", "cost_usd_per_attempt", "site"} & set(made)
            self.assertEqual(pooled, set(), "report.json has figures over every label")
            self.assertEqual({label: (s["attempts_passed"], s["graded_attempts"]) for label, s in made["labels"].items()},
                             {"a-none": (2, 8), "b-fix": (8, 8)})
            self.assertEqual(made["attempts_on_rejected_tasks"], 4)


class CopyOfALiveRun(unittest.TestCase):
    """run-set first marks the unfinished attempts of a run directory and removes their containers. On a copy of a run
    whose command still runs, those containers are the original command's (#233 i)."""

    def unfinished(self, paths, run_dir: str | None) -> dict:
        task = read_json(paths.task_file("o__r-1"))
        attempt = states.queue_attempt(task, {"label": "a", "number": 1, "cost": {"kind": "NotStarted"},
                                              **({"run_dir": run_dir} if run_dir else {})})
        attempt["session"] = "o__r-1-attempt-1-0123abcd"
        states.start_attempt(attempt)
        return task

    def removed(self, paths, task: dict) -> list:
        with mock.patch.object(agent.sandbox, "kill_session", return_value=[]) as kill:
            self.assertEqual(agent.interrupt_unfinished(paths, task), ["attempt-1"])
        self.assertEqual(task["attempts"][0]["status"]["reason"], "Interrupted")
        return [c.args[0] for c in kill.call_args_list]

    def test_only_the_directory_an_attempt_was_started_from_removes_its_containers(self):
        with tempfile.TemporaryDirectory() as temp:
            original, _ = make_run(Path(temp), 1)
            copy, _ = make_run(Path(temp) / "copy", 1)
            started_in_original = str(original.run_dir.resolve())
            self.assertEqual(self.removed(copy, self.unfinished(copy, started_in_original)), [])
            self.assertEqual(self.removed(original, self.unfinished(original, started_in_original)),
                             ["o__r-1-attempt-1-0123abcd"])
            # An attempt from before the run directory was recorded may be another command's as well.
            unrecorded, _ = make_run(Path(temp) / "unrecorded", 1)
            left = self.unfinished(unrecorded, None)
            self.assertEqual(self.removed(unrecorded, left), [])
            self.assertIn("its containers were left", left["attempts"][0]["status"]["detail"])

    def test_an_attempt_records_the_directory_it_was_started_from(self):
        done = proc.Result(proc.Finish.EXITED, 0, stream(
            {**RECORDED_INIT_OPUS, "claude_code_version": "2.1.326", "apiKeySource": "ANTHROPIC_API_KEY"},
            CONSTRUCTED_ASSISTANT_ANSWER), "", 60.0)
        attempt = run_stood_in_attempt(done, states.Outcome.PASS)
        self.assertTrue(attempt["run_dir"].endswith("/zarr-developers__zarr-python/v1"), attempt.get("run_dir"))


def ticking_clock():
    """`states.now` one second later at each call, so the steps of a test are ordered by time as on a real run, where
    validating a task takes minutes."""
    seconds = itertools.count()
    lock = threading.Lock()

    def now() -> str:
        with lock:
            return (datetime(2026, 12, 1, tzinfo=UTC) + timedelta(seconds=next(seconds))).isoformat(timespec="seconds")
    return now


class GradeOutdated(unittest.TestCase):
    """Review B3: a task graded, then sent back to Candidate by `revalidate` (recheck moved a file between its patches)
    or `validate_again` (its environment changed), then accepted again. Its old grades were made against hidden tests
    or an environment it no longer has. They counted in report and result, and run-set never ran their cells again."""

    def test_a_grade_made_before_the_task_was_validated_again_counts_nowhere_and_run_set_runs_its_cell_again(self):
        for step in (states.revalidate, states.validate_again):
            with self.subTest(step=step.__name__), tempfile.TemporaryDirectory() as temp, \
                    mock.patch.object(states, "now", ticking_clock()):
                paths, ids = make_run(Path(temp), 1)
                fail = lambda task_id, label, number: {"outcome": states.Outcome.FAIL}  # noqa: E731
                run(paths, ids, arms("a"), fail)
                task = read_json(paths.task_file(ids[0]))
                step(task, "test.env moved to the test patch")
                states.accept(task)
                save_task(paths, task)

                summary = report.label_summary(paths, [task], "a")
                self.assertEqual((summary["graded_attempts"], summary["failed_attempts"]), (0, []))
                self.assertEqual(result.task_outcome(task, "a"), states.TaskOutcome.NOT_RUN)
                self.assertEqual([p.replaces for p in runset.plan({task["id"]: task}, ids, arms("a"), 1)], ["attempt-1"])
                (outdated,) = report.counted_attempts(task, "a")
                self.assertEqual((outdated["status"]["state"], outdated["status"]["reason"]),
                                 (states.GRADE_OUTDATED, step.__name__))
                self.assertNotIn("outcome", outdated["status"])
                self.assertEqual(cases.graded(task), [])
                self.assertEqual(task["attempts"][0]["status"]["state"], states.RunState.GRADED, "the stored record changed")

                passed = lambda task_id, label, number: {"outcome": states.Outcome.PASS}  # noqa: E731
                _, started = run(paths, ids, arms("a"), passed)
                self.assertEqual(started, [(ids[0], "a", 1)])
                task = read_json(paths.task_file(ids[0]))
                (counted,) = report.counted_attempts(task, "a")
                self.assertEqual((counted["id"], counted["replaces"], counted["status"]["outcome"]),
                                 ("attempt-2", "attempt-1", states.Outcome.PASS))
                summary = report.label_summary(paths, [task], "a")
                self.assertEqual((summary["attempts_passed"], summary["graded_attempts"]), (1, 1))
                self.assertEqual(result.task_outcome(task, "a"), states.TaskOutcome.PASS)
                self.assertEqual([a["id"] for a in cases.graded(task)], ["attempt-2"])
                _, started = run(paths, ids, arms("a"), passed)
                self.assertEqual(started, [], "a grade made after the task was validated again is current")

    def test_every_command_that_counts_graded_attempts_counts_the_same_ones(self):
        """Issue #696: `gate --show` counted every stored Graded attempt, so on cloud-custodian it printed 69/73 where
        `compare --outcome Gate` printed 68/71, and compare's own `merge gate, every Graded attempt` line, `own-tests
        --show`, `fixed-tests --show`, `images base` and `prove --set-aside` counted the outdated grade too. Here an
        outdated Fail and the Pass that ran its cell again both stay Graded in the task file, with a gate result each,
        and every command must count the Pass alone."""
        cfg = load_repo_config("cloud-custodian/cloud-custodian")
        told_missing = [{"line": "ruff check .", "output_tail": "No module named ruff", "seconds": 0.1,
                         "end": {"kind": "Exited", "code": 1}}]
        with tempfile.TemporaryDirectory() as temp, mock.patch.object(states, "now", ticking_clock()):
            paths, ids = make_run(Path(temp), 1)

            def graded_with_a_gate_result(outcome):
                run(paths, ids, arms("a"), lambda task_id, label, number: {"outcome": outcome})
                task = read_json(paths.task_file(ids[0]))
                attempt = task["attempts"][-1]
                attempt["gate_check"] = {"state": states.GateState.PASSED, "definition_sha256": gate.definition_sha256(cfg),
                                         "at": states.now(), "checks": [{"name": c.name, "outcome": "Passed"} for c in cfg.gate]}
                attempt["shell_calls"] = told_missing
                return task

            task = graded_with_a_gate_result(states.Outcome.FAIL)
            states.revalidate(task, "test.env moved to the test patch")
            states.accept(task)
            task["gate"] = {"checks": [{"name": "ruff-check", "applies": True}]}
            save_task(paths, task)
            task = graded_with_a_gate_result(states.Outcome.PASS)
            self.assertEqual([a["status"]["state"] for a in task["attempts"]], [states.RunState.GRADED] * 2)
            tasks = [task]

            shown = gate.summary(cfg, tasks, None)
            self.assertIn("label a: 1 Graded attempts, 1 with a gate record", shown)
            self.assertIn("gate (every check that applies): 1/1 (100%)", shown)
            self.assertEqual(report.comparison(tasks, ["a"])["per_arm"]["a"]["gate_states"], {states.GateState.PASSED: 1})
            self.assertIn("label a: 1 Graded attempts", owntests.summary(tasks, ["a"]))
            self.assertIn("label a: 0 of 1 Graded attempts have per-test results", fixedtests.summary(tasks, ["a"]))
            self.assertEqual(images.bases_of(tasks)["graded_attempts"], {"a": {states.NOT_RECORDED: 1}})
            _, aside = prove.set_aside_attempts(tasks, ["a"], states.SetAside.TOOL_TOLD_MISSING)
            self.assertEqual([a["attempt"] for a in aside], ["attempt-2"])


if __name__ == "__main__":
    unittest.main()
