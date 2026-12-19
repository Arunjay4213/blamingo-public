"""The model calls of one command, several at once (issue #214): the cost cap held across them, results handed back in
task order, a call tried again after a rate limit or an overloaded API, and the stop after limit ends in a row.

Claude Code is stood in for by a fake `proc.run` that prints a session; no process starts and no model is called.
"""

import json
import tempfile
import threading
import time
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

from madeupkey import made_up_key_file
from test_limits import STAND_IN_429_ASSISTANT, STAND_IN_429_RESULT, STAND_IN_529_ASSISTANT, STAND_IN_529_RESULT

from blamingo_engine import modelcall, proc
from blamingo_engine.agentbinary import AgentBinary
from blamingo_engine.states import CallEnd, CallsStop, ErrorReason

MODEL = "claude-sonnet-5-5"
BINARY = AgentBinary("2.1.326", Path("/owned/claude"), "0" * 64)
INIT_KEY = {"type": "system", "subtype": "init", "model": MODEL, "apiKeySource": "ANTHROPIC_API_KEY",
            "claude_code_version": "2.1.326"}
INIT_LOGIN = {**INIT_KEY, "apiKeySource": "none"}
REFUSALS = {429: (STAND_IN_429_ASSISTANT, STAND_IN_429_RESULT), 529: (STAND_IN_529_ASSISTANT, STAND_IN_529_RESULT)}


def answer(prompt: str, cost: float) -> dict:
    return {"type": "result", "subtype": "success", "is_error": False, "total_cost_usd": cost,
            "structured_output": {"prompt": prompt},
            "modelUsage": {MODEL: {"costUSD": cost, "provider": "firstParty", "costBasis": "list"}}}


class FakeClaude:
    """Stands in for `proc.run` of a model call. Per prompt: how long it takes, what it costs, and the status it is
    refused with on a given try (None: answered). It records what ran at once."""

    def __init__(self, seconds=lambda prompt: 0.0, cost=0.1, refuse=lambda prompt, try_number: None,
                 init=lambda prompt: INIT_KEY):
        self.seconds, self.cost, self.refuse, self.init = seconds, cost, refuse, init
        self.lock = threading.Lock()
        self.running = self.most = 0
        self.caps_running = self.most_caps = 0.0
        self.started, self.ended, self.caps = [], [], []
        self.tries: Counter = Counter()

    def __call__(self, cmd, cwd, env, timeout, cancel=None):
        prompt, cap = cmd[-1], float(cmd[cmd.index("--max-budget-usd") + 1])
        with self.lock:
            self.running += 1
            self.most = max(self.most, self.running)
            self.caps_running += cap
            self.most_caps = max(self.most_caps, self.caps_running)
            self.started.append(prompt)
            self.caps.append(cap)
            self.tries[prompt] += 1
            try_number = self.tries[prompt]
        finish = proc.Finish.EXITED
        try:
            deadline = time.monotonic() + self.seconds(prompt)
            while time.monotonic() < deadline:
                if cancel is not None and cancel.is_set():
                    finish = proc.Finish.CANCELLED
                    break
                time.sleep(0.005)
            status = self.refuse(prompt, try_number)
            init = self.init(prompt)
            lines = (init, *REFUSALS[status]) if status else (init, answer(prompt, self.cost))
        finally:
            with self.lock:
                self.running -= 1
                self.caps_running -= cap
                self.ended.append(prompt)
        stdout = "" if finish is proc.Finish.CANCELLED else "".join(json.dumps(line) + "\n" for line in lines)
        return proc.Result(finish, 0 if finish is proc.Finish.EXITED else -9, stdout, "", 0.01)


class Calls(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        key = made_up_key_file()
        key.__enter__()
        self.addCleanup(key.__exit__, None, None, None)
        backoff = mock.patch.object(modelcall, "BACKOFF_SECONDS", 0.02, create=True)
        backoff.start()
        self.addCleanup(backoff.stop)

    def run_all(self, fake: FakeClaude, budget: modelcall.Budget, calls: int, items: list[str]):
        handed_back = []

        def work(item: str, budget) -> modelcall.ModelCall:
            return modelcall.call(f"step {item}", MODEL, BINARY, "system", item, {"type": "object"}, budget,
                                  Path(self.temp.name) / "work")

        with mock.patch.object(modelcall.proc, "run", fake):
            modelcall.each(budget, calls, items, work, lambda item, made: handed_back.append((item, made)))
        return handed_back

    def test_calls_run_at_once_and_come_back_in_task_order(self):
        items = [f"task-{n}" for n in range(6)]
        fake = FakeClaude(seconds=lambda prompt: 0.6 - 0.1 * int(prompt[-1]))
        started = time.monotonic()
        handed_back = self.run_all(fake, modelcall.Budget(10.0, 0.25), 6, items)
        self.assertLess(time.monotonic() - started, 1.2)
        self.assertEqual(fake.most, 6)
        self.assertEqual(fake.ended, list(reversed(items)))
        self.assertEqual([item for item, _ in handed_back], items)
        self.assertEqual([made.output["prompt"] for _, made in handed_back], items)

    def test_one_call_at_a_time_decides_as_before(self):
        fake = FakeClaude(cost=0.1)
        budget = modelcall.Budget(0.30, 0.25)
        handed_back = self.run_all(fake, budget, 1, ["a", "b", "c", "d"])
        self.assertEqual(fake.caps, [0.25, 0.20])
        self.assertEqual([made.end for _, made in handed_back], [CallEnd.ANSWERED] * 2 + [CallEnd.FAILED] * 2)
        self.assertEqual({made.record["detail"] for _, made in handed_back[2:]}, {modelcall.NOT_COVERED})
        self.assertEqual(budget.stop, CallsStop.BUDGET)

    def test_the_cap_is_never_passed_by_calls_at_once_and_the_last_tasks_are_left(self):
        items = [f"task-{n}" for n in range(10)]
        fake = FakeClaude(seconds=lambda prompt: 0.05, cost=0.2)
        budget = modelcall.Budget(1.0, 0.25)
        handed_back = self.run_all(fake, budget, 8, items)
        self.assertEqual(fake.most, 4)
        self.assertLessEqual(fake.most_caps, 1.0)
        self.assertLessEqual(budget.spent, 1.0)
        self.assertEqual([item for item, made in handed_back if made.end is CallEnd.ANSWERED], items[:4])
        self.assertEqual([made.record["detail"] for _, made in handed_back[4:]], [modelcall.NOT_COVERED] * 6)
        self.assertEqual(budget.stop, CallsStop.BUDGET)

    def test_a_call_waits_for_room_held_by_others_instead_of_failing(self):
        fake = FakeClaude(seconds=lambda prompt: 0.05, cost=0.05)
        budget = modelcall.Budget(0.5, 0.25)
        handed_back = self.run_all(fake, budget, 4, ["a", "b", "c", "d"])
        self.assertEqual([made.end for _, made in handed_back], [CallEnd.ANSWERED] * 4)
        self.assertEqual(fake.most, 2)
        self.assertLessEqual(fake.most_caps, 0.5)
        self.assertIsNone(budget.stop)

    def test_a_refused_call_is_tried_again_after_a_growing_wait(self):
        statuses = {("b", 1): 429, ("b", 2): 429, ("c", 1): 529}
        fake = FakeClaude(refuse=lambda prompt, n: statuses.get((prompt, n)))
        handed_back = dict(self.run_all(fake, modelcall.Budget(5.0, 0.25), 3, ["a", "b", "c"]))
        self.assertEqual({item: made.end for item, made in handed_back.items()},
                         {"a": CallEnd.ANSWERED, "b": CallEnd.ANSWERED, "c": CallEnd.ANSWERED})
        self.assertEqual(fake.tries, Counter({"a": 1, "b": 3, "c": 2}))
        self.assertNotIn("limit_ends", handed_back["a"].record)
        ends = handed_back["b"].record["limit_ends"]
        self.assertEqual([e["limit"] for e in ends], [ErrorReason.RATE_LIMITED] * 2)
        self.assertGreaterEqual(ends[0]["waited_seconds"], 0.02)
        self.assertGreaterEqual(ends[1]["waited_seconds"], 0.04)
        self.assertEqual([e["limit"] for e in handed_back["c"].record["limit_ends"]], [ErrorReason.OVERLOADED])
        self.assertEqual(handed_back["b"].record["cost"], {"kind": "Measured", "usd": 0.1})

    def test_calls_that_end_on_limits_in_a_row_stop_the_rest(self):
        fake = FakeClaude(refuse=lambda prompt, n: 429)
        budget = modelcall.Budget(5.0, 0.25)
        handed_back = self.run_all(fake, budget, 1, [f"task-{n}" for n in range(6)])
        self.assertEqual(len(fake.started), modelcall.LIMIT_ENDS_IN_A_ROW * modelcall.MAX_TRIES)
        self.assertEqual(budget.stop, CallsStop.RATE_LIMITS)
        limited = handed_back[:modelcall.LIMIT_ENDS_IN_A_ROW]
        self.assertEqual({made.record["limit"] for _, made in limited}, {ErrorReason.RATE_LIMITED})
        self.assertEqual({made.record["detail"] for _, made in handed_back[modelcall.LIMIT_ENDS_IN_A_ROW:]},
                         {modelcall.NOT_STARTED_LIMITS})

    def test_an_answered_call_ends_a_row_of_limit_ends(self):
        refused = {"task-0", "task-1", "task-3", "task-4"}
        fake = FakeClaude(refuse=lambda prompt, n: 529 if prompt in refused else None)
        budget = modelcall.Budget(5.0, 0.25)
        handed_back = self.run_all(fake, budget, 1, [f"task-{n}" for n in range(6)])
        self.assertIsNone(budget.stop)
        self.assertEqual([made.end for _, made in handed_back],
                         [CallEnd.FAILED, CallEnd.FAILED, CallEnd.ANSWERED, CallEnd.FAILED, CallEnd.FAILED, CallEnd.ANSWERED])

    def test_a_session_not_paid_with_the_key_ends_the_command_and_stops_the_calls_still_running(self):
        fake = FakeClaude(seconds=lambda prompt: 5.0 if prompt == "slow" else 0.05,
                          init=lambda prompt: INIT_LOGIN if prompt == "login" else INIT_KEY)
        started = time.monotonic()
        with self.assertRaises(modelcall.AuthNotApiKey):
            self.run_all(fake, modelcall.Budget(5.0, 0.25), 2, ["slow", "login"])
        self.assertLess(time.monotonic() - started, 2.0)
        self.assertEqual(sorted(fake.ended), ["login", "slow"])


if __name__ == "__main__":
    unittest.main()
