"""What the engine records about a session's cost, turns and tokens, and how a result file and a report count them.

RECORDED result lines are from stored sessions of Claude Code 2.1.296, cut down to the fields the engine reads.
CONSTRUCTED lines are made up, to show a case no stored session has.
"""

import json
import unittest

from blamingo_engine import proc
from blamingo_engine.agent import cost_at_list_prices, read_claude_results, session_cost
from blamingo_engine.report import effort, measured_cost
from blamingo_engine.result import task_outcome
from blamingo_engine.runset import Admission, Budget
from blamingo_engine.states import TaskOutcome

# zarr-python 4377 attempt-4: a background test run woke the session after its first result line.
RECORDED_TWO_PARTS = [
    {"type": "result", "subtype": "success", "is_error": False, "num_turns": 42, "duration_ms": 601000, "total_cost_usd": 0.38289,
     "usage": {"input_tokens": 110, "cache_read_input_tokens": 2901000, "output_tokens": 76688,
               "cache_creation": {"ephemeral_1h_input_tokens": 152000}, "service_tier": "standard", "iterations": [{"output_tokens": 9}]},
     "modelUsage": {"claude-haiku-5-5": {"outputTokens": 76688}}, "permission_denials": []},
    {"type": "result", "subtype": "success", "is_error": False, "num_turns": 2, "duration_ms": 9000, "total_cost_usd": 0.40407,
     "usage": {"input_tokens": 4, "cache_read_input_tokens": 153000, "output_tokens": 1237,
               "cache_creation": {"ephemeral_1h_input_tokens": 900}, "service_tier": "standard", "iterations": [{"output_tokens": 7}]},
     "modelUsage": {"claude-haiku-5-5": {"outputTokens": 77925}}, "permission_denials": []},
]
# cloud-custodian 11015 attempt-2: three parts, and the denied calls are all in the first.
RECORDED_DENIALS = [
    {"type": "result", "subtype": "success", "is_error": False, "num_turns": 26, "total_cost_usd": 0.03035, "usage": {"output_tokens": 20144},
     "permission_denials": [{"tool_name": "Read"}, {"tool_name": "Glob"}, {"tool_name": "Grep"}]},
    {"type": "result", "subtype": "success", "is_error": False, "num_turns": 5, "total_cost_usd": 0.03542, "usage": {"output_tokens": 1239},
     "permission_denials": []},
    {"type": "result", "subtype": "success", "is_error": False, "num_turns": 2, "total_cost_usd": 0.03746, "usage": {"output_tokens": 940},
     "permission_denials": []},
]
CONSTRUCTED_ERROR_THEN_SUCCESS = [
    {"type": "result", "subtype": "error_during_execution", "is_error": True, "num_turns": 3, "total_cost_usd": 0.01, "usage": {}},
    {"type": "result", "subtype": "success", "is_error": False, "num_turns": 2, "total_cost_usd": 0.02, "usage": {}},
]


class ResultLines(unittest.TestCase):
    def test_turns_tokens_and_time_are_added_over_the_parts_and_cost_is_the_last_lines(self):
        measures = read_claude_results(RECORDED_TWO_PARTS)
        self.assertEqual((measures["turns"], measures["agent_reported_ms"], measures["cost_usd"], measures["result_lines"]),
                         (44, 610000, 0.40407, 2))
        self.assertEqual(measures["usage"], {
            "input_tokens": 114, "cache_read_input_tokens": 3054000, "output_tokens": 77925,
            "cache_creation": {"ephemeral_1h_input_tokens": 152900}, "service_tier": "standard"})
        # The added output tokens are the count the last line bills for the whole session.
        self.assertEqual(measures["usage"]["output_tokens"], RECORDED_TWO_PARTS[-1]["modelUsage"]["claude-haiku-5-5"]["outputTokens"])

    def test_denied_calls_of_every_part_are_kept(self):
        measures = read_claude_results(RECORDED_DENIALS)
        self.assertEqual((len(measures["permission_denials"]), measures["turns"], measures["cost_usd"]), (3, 33, 0.03746))

    def test_one_line_reads_as_before(self):
        measures = read_claude_results(RECORDED_TWO_PARTS[:1])
        self.assertEqual((measures["turns"], measures["usage"]["output_tokens"], measures["subtype"], measures["result_lines"]),
                         (42, 76688, "success", 1))

    def test_an_error_in_any_part_is_the_sessions(self):
        measures = read_claude_results(CONSTRUCTED_ERROR_THEN_SUCCESS)
        self.assertEqual((measures["is_error"], measures["subtype"], measures["turns"]), (True, "error_during_execution", 5))

    def test_no_result_line_is_an_error(self):
        for lines in ([], [{"type": "result"}], [RECORDED_TWO_PARTS[0], {"type": "result"}]):
            with self.assertRaises(ValueError):
                read_claude_results(lines)


def assistant(message_id: str, model: str, usage: dict) -> dict:
    return {"type": "assistant", "message": {"id": message_id, "model": model, "usage": usage}}


class SessionCost(unittest.TestCase):
    """A result line counts the session up to itself. Only a session that exited on its last line has a known cost."""

    def ended(self, finish: proc.Finish, *events: dict) -> dict:
        return session_cost(proc.Result(finish, 0, "".join(json.dumps(e) + "\n" for e in events), "", 1.0),
                            [e for e in events if e.get("type") == "result"][-1]["total_cost_usd"])

    def test_a_session_that_exited_on_its_last_result_line_is_measured(self):
        self.assertEqual(self.ended(proc.Finish.EXITED, *RECORDED_TWO_PARTS), {"kind": "Measured", "usd": 0.40407})

    def test_a_session_woken_after_its_result_line_and_killed_is_unknown_and_keeps_the_figure_as_a_lower_bound(self):
        # As the zarr-python AgentTimeout attempts: a rest at $0.38, a background command wakes it, it works on, the
        # time limit kills it. Before, it was stored as Measured $0.38 and the budget counted that.
        woken = [RECORDED_TWO_PARTS[0], {"type": "assistant", "message": {"content": []}}]
        cost = self.ended(proc.Finish.TIMED_OUT, *woken)
        self.assertEqual(cost, {"kind": "Unknown", "at_least_usd": 0.38289})
        budget = Budget(3.0, 1.0)
        budget.charge({"cost": cost})
        self.assertEqual(budget.committed, 1.0)
        self.assertEqual(self.ended(proc.Finish.EXITED, *woken)["kind"], "Unknown")
        self.assertEqual(self.ended(proc.Finish.CANCELLED, *RECORDED_TWO_PARTS)["kind"], "Unknown")


class ListPrices(unittest.TestCase):
    def test_the_prompt_side_is_priced_per_request_and_the_output_side_from_the_result_line(self):
        # CONSTRUCTED: two requests on claude-opus-5-5. The first is printed twice, once per content block.
        first = {"input_tokens": 1000, "output_tokens": 3, "cache_read_input_tokens": 0,
                 "cache_creation": {"ephemeral_5m_input_tokens": 0, "ephemeral_1h_input_tokens": 20000}}
        second = {"input_tokens": 10, "output_tokens": 1, "cache_read_input_tokens": 21000,
                  "cache_creation": {"ephemeral_5m_input_tokens": 4000, "ephemeral_1h_input_tokens": 0}}
        stream = "\n".join(json.dumps(e) for e in [
            assistant("msg_1", "claude-opus-5-5", first), assistant("msg_1", "claude-opus-5-5", first),
            assistant("msg_2", "claude-opus-5-5", second),
            {"type": "result", "total_cost_usd": 0.2284, "modelUsage": {"claude-opus-5-5": {"outputTokens": 2000}}}])
        # (1000 * 4 + 20000 * 8) + (10 * 4 + 4000 * 5 + 21000 * 0.20) + 2000 * 20, per million.
        self.assertEqual(cost_at_list_prices(stream), 0.22824)

    def test_a_model_without_a_price_here_gives_no_figure(self):
        stream = json.dumps({"type": "result", "total_cost_usd": 0.01, "modelUsage": {"claude-haiku-5-5": {"outputTokens": 5}}})
        self.assertIsNone(cost_at_list_prices(stream))
        self.assertIsNone(cost_at_list_prices(""))


def attempt(kind: str, usd: float | None = None, state: str = "Graded", outcome: str | None = "Pass", label: str = "baseline",
            number: int = 1, reason: str | None = None) -> dict:
    status = {"state": state, **({"outcome": outcome} if state == "Graded" else {"reason": reason})}
    return {"label": label, "number": number, "status": status, "cost": {"kind": kind, **({"usd": usd} if usd is not None else {})}}


class Counting(unittest.TestCase):
    def test_an_attempt_that_never_started_is_not_one_that_cost_nothing(self):
        attempts = [attempt("Measured", 0.02), attempt("Measured", 0.02),
                    attempt("NotStarted", state="Errored", reason="VariantDidNotApply"),
                    attempt("NotStarted", state="Errored", reason="VariantDidNotApply"),
                    attempt("Unknown", state="Errored", reason="AgentTimeout")]
        self.assertEqual([measured_cost(a) for a in attempts], [0.02, 0.02, None, None, None])
        block = effort(attempts)
        self.assertEqual((block["cost_usd_mean"], block["attempts_without_measured_cost"]), (0.02, 3))

    def test_a_task_whose_attempts_all_errored_ran_and_was_never_graded(self):
        errored = {"id": "t-1", "attempts": [attempt("Unknown", state="Errored", reason="AgentTimeout"),
                                             attempt("Unknown", state="Errored", reason="Interrupted", number=2)]}
        self.assertIs(task_outcome(errored, "baseline"), TaskOutcome.NEVER_GRADED)
        self.assertIs(task_outcome({"id": "t-2", "attempts": []}, "baseline"), TaskOutcome.NOT_RUN)
        self.assertIs(task_outcome(errored, "another-label"), TaskOutcome.NOT_RUN)
        mixed = {"id": "t-3", "attempts": [attempt("Measured", 0.1), attempt("Measured", 0.1, outcome="Fail", number=2)]}
        self.assertIs(task_outcome(mixed, "baseline"), TaskOutcome.FAIL)
        # The value written into a result file for a task that did not run is the one RunData has.
        self.assertEqual(TaskOutcome.NOT_RUN, "Pending")


class Cap(unittest.TestCase):
    def test_an_attempt_starts_only_if_every_running_one_and_it_may_cost_their_limit(self):
        budget = Budget(2.50, 1.00)
        self.assertIs(budget.admit(0), Admission.START)
        self.assertIs(budget.admit(1), Admission.START)
        self.assertIs(budget.admit(2), Admission.WAIT)
        # The run of 2026-11-16 that passed its cap of $2.50: $1.8983 measured, the largest attempt so far $0.5029,
        # and the next attempt cost $0.7365. Its limit of $1.00 does not fit, so it does not start.
        budget.measured = 1.8983
        self.assertIs(budget.admit(0), Admission.STOP)
        self.assertIs(budget.admit(1), Admission.WAIT)

    def test_an_attempt_of_unknown_cost_counts_at_its_limit(self):
        budget = Budget(2.00, 0.50)
        budget.charge({"cost": {"kind": "Unknown"}})
        budget.charge({"cost": {"kind": "Measured", "usd": 0.30}})
        budget.charge({"cost": {"kind": "NotStarted"}})
        self.assertEqual(budget.committed, 0.80)
        self.assertIs(budget.admit(1), Admission.START)
        self.assertIs(budget.admit(2), Admission.WAIT)


if __name__ == "__main__":
    unittest.main()
