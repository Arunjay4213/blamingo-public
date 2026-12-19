"""How an agent session's end is classed when a limit of the login ended it, and what run-set does next.

RECORDED lines are from real sessions of Claude Code 2.1.296, cut down to the fields the engine reads.
CONSTRUCTED lines are made up from the field descriptions inside that version's own message schema, because no stored
session ended on a limit. They show what the classifier does with such a line, not that Claude Code prints it.
"""

import contextlib
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from madeupkey import made_up_foundry_file, made_up_key_file

from blamingo_engine import agent, proc
from blamingo_engine.agent import AttemptSpec, Limits, limit_end, reported_models
from blamingo_engine.agentbinary import AgentBinary
from blamingo_engine.config import ModelNotAllowed, allowed_model, load_agent_config, load_repo_config
from blamingo_engine.grade import GradeResult
from blamingo_engine.images import Image
from blamingo_engine.prove import judge
from blamingo_engine.report import comparison, effort
from blamingo_engine.runset import LIMIT_ENDS_IN_A_ROW, check_label_settings, limit_stop
from blamingo_engine.states import (Effort, ErrorReason, ImageState, Outcome, SetResult, ShellAccess, TestCommandInPrompt,
                                    VerdictReason)
from blamingo_engine.store import RunPaths
from blamingo_engine.variants import load_variant

RECORDED_INIT_OPUS = {"type": "system", "subtype": "init", "model": "claude-opus-5-5"}
RECORDED_SUCCESS_OPUS = {
    "type": "result", "subtype": "success", "is_error": False, "api_error_status": None, "num_turns": 1,
    "total_cost_usd": 0.011827, "terminal_reason": "completed", "modelUsage": {"claude-opus-5-5": {"costUSD": 0.011827}},
}
RECORDED_MAX_TURNS_HAIKU = {
    "type": "result", "subtype": "error_max_turns", "is_error": True, "num_turns": 31, "total_cost_usd": 0.04613691,
    "terminal_reason": "max_turns", "modelUsage": {"claude-haiku-5-5": {"costUSD": 0.04613691}}, "errors": [],
}

# What Claude Code 2.1.326, started with an API key, printed on a Linux VM on 2026-11-17 when a stand-in API on localhost
# answered every request with status 429 (`rate_limit_error`) or 529 (`overloaded_error`): the last assistant line and
# the result line, cut down to the fields the engine reads. It gave up on the 429 after 10 retries and 175 seconds, and
# on the 529 after 2 retries and 3 seconds. The status came from a stand-in, so these show what Claude Code does with
# such a status, not what the real API sends.
STAND_IN_429_ASSISTANT = {"type": "assistant", "api_error_status": 429, "error": "rate_limit", "is_api_error_message": True}
STAND_IN_429_RESULT = {
    "type": "result", "subtype": "success", "is_error": True, "api_error_status": 429, "num_turns": 1, "total_cost_usd": 0,
    "result": "API Error: Request rejected (429) · stand-in: made-up refusal",
}
STAND_IN_529_ASSISTANT = {"type": "assistant", "api_error_status": 529, "error": "server_error", "is_api_error_message": True}
STAND_IN_529_RESULT = {
    "type": "result", "subtype": "success", "is_error": True, "api_error_status": 529, "num_turns": 1, "total_cost_usd": 0,
    "result": "API Error: Repeated 529 Overloaded errors. The API is at capacity",
}
# The same on Foundry, printed on a Linux VM on 2026-11-18 by `experiments/jobs-foundry-2026-11/foundry_limits.py`: Claude
# Code 2.1.326 with the Foundry variables of a made-up key and `ANTHROPIC_FOUNDRY_BASE_URL` at a stand-in that answered
# every request with a 429 in Azure's error shape (`{"error": {"code": "RateLimitReached", ...}}`), or a 529 in
# Anthropic's. It gave up on a 429 after 10 retries and 177 to 189 seconds, and on the 529 after 2 retries and 3 to 6
# seconds (two runs each). A 503 in Azure's shape ended the same way with status 503 and `server_error`, which names no
# limit. Every session's first line was the one below, which the engine's check of a Foundry session lets by.
STAND_IN_FOUNDRY_INIT = {"type": "system", "subtype": "init", "model": "claude-opus-5-5", "claude_code_version": "2.1.326",
                         "apiKeySource": "none", "fast_mode_disabled_reason": "not_first_party"}
STAND_IN_FOUNDRY_429_ASSISTANT = STAND_IN_429_ASSISTANT
STAND_IN_FOUNDRY_429_RESULT = {
    "type": "result", "subtype": "success", "is_error": True, "api_error_status": 429, "num_turns": 1, "total_cost_usd": 0,
    "result": "API Error: Request rejected (429) · Your requests to claude-opus-5-5 for claude-opus-5-5 in GlobalStandard "
              "have exceeded the token rate limit for your current AIServices S0 pricing tier. Please retry after 1 second.",
}
STAND_IN_FOUNDRY_529_ASSISTANT = STAND_IN_529_ASSISTANT
STAND_IN_FOUNDRY_529_RESULT = {
    "type": "result", "subtype": "success", "is_error": True, "api_error_status": 529, "num_turns": 1, "total_cost_usd": 0,
    "result": "API Error: Repeated 529 Overloaded errors. The API is at capacity",
}
STAND_IN_FOUNDRY_503_ASSISTANT = {"type": "assistant", "api_error_status": 503, "error": "server_error",
                                  "is_api_error_message": True}
STAND_IN_FOUNDRY_503_RESULT = {
    "type": "result", "subtype": "success", "is_error": True, "api_error_status": 503, "num_turns": 1, "total_cost_usd": 0,
    "result": "API Error: 503 stand-in: the service is busy. This is a server-side issue, usually temporary",
}

# The retry lines Claude Code 2.1.326 printed on a Linux VM on 2026-11-19 with the Foundry variables of a made-up key, against
# the stand-in of `foundry_limits.py` that refused every request with a 429 or a 529, when the engine killed the session
# at a time limit of 20 s and 3 s, while Claude Code was still retrying: the first line, then only these, no assistant
# line and no result line. Cut down to the fields `api_retry` has; `session_id` and `uuid` left out. The 503 line has
# the status and `error` that `foundry-limits.json` of the same stand-in recorded for its 10 retries of a 503.
STAND_IN_429_RETRY = {"type": "system", "subtype": "api_retry", "attempt": 1, "max_retries": 10, "retry_delay_ms": 1068,
                      "error_status": 429, "error": "rate_limit"}
STAND_IN_529_RETRY = {"type": "system", "subtype": "api_retry", "attempt": 1, "max_retries": 10, "retry_delay_ms": 1109,
                      "error_status": 529, "error": "overloaded"}
STAND_IN_503_RETRY = {"type": "system", "subtype": "api_retry", "attempt": 1, "max_retries": 10, "retry_delay_ms": 1000,
                      "error_status": 503, "error": "server_error"}

CONSTRUCTED_USAGE_LIMIT = {
    "type": "result", "subtype": "success", "is_error": True, "api_error_status": 429, "api_error": "usage_limit_reached",
    "result": "constructed: the account's usage limit text", "num_turns": 1, "total_cost_usd": 0, "modelUsage": {},
}
CONSTRUCTED_RATE_LIMITED = {
    "type": "result", "subtype": "success", "is_error": True, "api_error_status": 429,
    "result": "constructed: a 429 that is not the account's usage limit", "num_turns": 3, "total_cost_usd": 0.01,
}
CONSTRUCTED_OVERLOADED = {
    "type": "result", "subtype": "success", "is_error": True, "api_error_status": 529,
    "result": "constructed: repeated 529 errors", "num_turns": 3, "total_cost_usd": 0.01,
}
CONSTRUCTED_OTHER_API_ERROR = {
    "type": "result", "subtype": "success", "is_error": True, "api_error_status": 400,
    "result": "constructed: a request the API refused", "num_turns": 1, "total_cost_usd": 0,
}
CONSTRUCTED_ASSISTANT_USAGE_LIMIT = {
    "type": "assistant", "is_api_error_message": True, "error": "rate_limit", "api_error_status": 429,
    "api_error": "usage_limit_reached", "message": {"model": "<synthetic>"},
}
CONSTRUCTED_ASSISTANT_OVERLOADED = {"type": "assistant", "is_api_error_message": True, "error": "overloaded"}
CONSTRUCTED_RESULT_WITHOUT_STATUS = {"type": "result", "subtype": "success", "is_error": True, "result": "constructed"}
CONSTRUCTED_ASSISTANT_ANSWER = {"type": "assistant", "message": {"model": "claude-opus-5-5"}}
CONSTRUCTED_TOOL_RESULT = {"type": "user", "message": {"content": [{"type": "tool_result", "content": "ok"}]}}


def stream(*events: dict) -> str:
    return "".join(json.dumps(e) + "\n" for e in events)


class LimitEnd(unittest.TestCase):
    def test_recorded_ends_name_no_limit(self):
        self.assertIsNone(limit_end(stream(RECORDED_INIT_OPUS, RECORDED_SUCCESS_OPUS)))
        self.assertIsNone(limit_end(stream(RECORDED_MAX_TURNS_HAIKU)))

    def test_constructed_result_lines(self):
        for line, reason in ((CONSTRUCTED_USAGE_LIMIT, ErrorReason.USAGE_LIMIT),
                             (CONSTRUCTED_RATE_LIMITED, ErrorReason.RATE_LIMITED),
                             (CONSTRUCTED_OVERLOADED, ErrorReason.OVERLOADED),
                             (CONSTRUCTED_OTHER_API_ERROR, None)):
            self.assertEqual(limit_end(stream(RECORDED_INIT_OPUS, line)), reason, line["result"])

    def test_session_killed_before_its_result_line_is_read_from_its_last_assistant_line(self):
        self.assertEqual(limit_end(stream(RECORDED_INIT_OPUS, CONSTRUCTED_ASSISTANT_USAGE_LIMIT)), ErrorReason.USAGE_LIMIT)
        self.assertEqual(limit_end(stream(CONSTRUCTED_ASSISTANT_OVERLOADED)), ErrorReason.OVERLOADED)
        self.assertIsNone(limit_end(stream(CONSTRUCTED_ASSISTANT_OVERLOADED, CONSTRUCTED_ASSISTANT_ANSWER)))

    def test_error_result_without_a_status_is_read_from_the_assistant_line(self):
        got = limit_end(stream(CONSTRUCTED_ASSISTANT_OVERLOADED, CONSTRUCTED_RESULT_WITHOUT_STATUS))
        self.assertEqual(got, ErrorReason.OVERLOADED)

    def test_error_the_agent_got_past_is_not_an_end(self):
        self.assertIsNone(limit_end(stream(CONSTRUCTED_ASSISTANT_OVERLOADED, CONSTRUCTED_ASSISTANT_ANSWER,
                                           RECORDED_SUCCESS_OPUS)))

    def test_no_output_names_no_limit(self):
        self.assertIsNone(limit_end("not json\n"))

    def test_lines_claude_code_printed_for_a_refusal_of_a_stand_in_api(self):
        self.assertEqual(limit_end(stream(STAND_IN_429_ASSISTANT, STAND_IN_429_RESULT)), ErrorReason.RATE_LIMITED)
        self.assertEqual(limit_end(stream(STAND_IN_429_ASSISTANT)), ErrorReason.RATE_LIMITED)
        self.assertEqual(limit_end(stream(STAND_IN_529_ASSISTANT, STAND_IN_529_RESULT)), ErrorReason.OVERLOADED)
        self.assertEqual(limit_end(stream(STAND_IN_529_ASSISTANT)), ErrorReason.OVERLOADED)

    def test_lines_claude_code_printed_on_foundry_for_a_refusal_of_a_stand_in(self):
        self.assertEqual(limit_end(stream(STAND_IN_FOUNDRY_429_ASSISTANT, STAND_IN_FOUNDRY_429_RESULT)),
                         ErrorReason.RATE_LIMITED)
        self.assertEqual(limit_end(stream(STAND_IN_FOUNDRY_529_ASSISTANT, STAND_IN_FOUNDRY_529_RESULT)),
                         ErrorReason.OVERLOADED)
        self.assertIsNone(limit_end(stream(STAND_IN_FOUNDRY_503_ASSISTANT, STAND_IN_FOUNDRY_503_RESULT)))


class ReportedModel(unittest.TestCase):
    def test_recorded_session_reports_the_model_asked_for(self):
        self.assertEqual(reported_models(stream(RECORDED_INIT_OPUS, RECORDED_SUCCESS_OPUS)), ["claude-opus-5-5"])

    def test_a_second_billed_model_is_reported(self):
        self.assertEqual(reported_models(stream(RECORDED_INIT_OPUS, RECORDED_MAX_TURNS_HAIKU)),
                         ["claude-haiku-5-5", "claude-opus-5-5"])

    def test_only_the_allowed_ids_are_taken(self):
        self.assertEqual(allowed_model("claude-opus-5-5"), "claude-opus-5-5")
        self.assertEqual(allowed_model("claude-sonnet-5-5"), "claude-sonnet-5-5")
        for refused in ("claude-haiku-5-5", "haiku", "opus", "sonnet"):
            with self.assertRaises(ModelNotAllowed) as error:
                allowed_model(refused)
            self.assertIn("claude-opus-5-5, claude-sonnet-5-5", str(error.exception))


def run_stood_in_attempt(session: proc.Result, diff_outcome: Outcome, key_file=made_up_key_file,
                         repo: str = "zarr-developers/zarr-python") -> dict:
    """One attempt through the whole of `run_attempt`, with `session` as what Claude Code printed. Everything around the
    agent is stood in: no container, no image, no workspace and no Claude Code run. Grade, if reached, gives
    `diff_outcome`."""
    cfg, agent_cfg = load_repo_config(repo), load_agent_config("claude-code")
    binary = AgentBinary("2.1.326", Path("/owned/claude"), "0" * 64)
    spec = AttemptSpec("pilot", 1, "claude-opus-5-5", Effort.MEDIUM, binary, Limits(80, 2.0, 60), load_variant("none"),
                       ShellAccess.CONTAINER_SHELL, TestCommandInPrompt.NAMED)
    graded = GradeResult(diff_outcome, "hidden tests pass" if diff_outcome is Outcome.PASS else "hidden tests Failed",
                         {"run": {"kind": "Exited", "code": 0}}, None)
    stand_ins = {"build_sealed": [], "base_date": "2026-06-01T00:00:00Z",
                 "ensure_image": Image("key", "made-up:tag", ImageState.READY, "", "sha256:0"),
                 "write_shell": Path("/made-up/bash"), "prompt_for": "the task", "agent_command": ["claude"],
                 "run_claude_code": (session, 0), "loaded_instructions": [], "variant_files_not_loaded": [],
                 "unchanged": True, "grade_diff": graded, "remove_workspace": None, "_keep_files": None}
    with tempfile.TemporaryDirectory() as temp, contextlib.ExitStack() as stack:
        paths = RunPaths(Path(temp) / repo.replace("/", "__") / "v1")
        paths.tasks.mkdir(parents=True)
        for name, value in stand_ins.items():
            stack.enter_context(mock.patch.object(agent, name, return_value=value))
        for name in ("remove_nested_git", "environment_folders", "ignored_paths"):
            stack.enter_context(mock.patch.object(agent.git, name, return_value=[]))
        stack.enter_context(mock.patch.object(agent.git, "working_diff", return_value="diff --git a/x b/x\n"))
        # An agent on a repo whose gate runs a pre-commit hook works in the CI lint image on top of the prepared one.
        stack.enter_context(mock.patch.object(agent.gate, "lint_image", return_value=Image(
            "lint", "made-up-lint:tag", ImageState.READY, "", "sha256:1")))
        stack.enter_context(mock.patch.object(agent.sandbox, "kill_session", return_value=[]))
        stack.enter_context(key_file())
        task = {"id": f"{repo.replace('/', '__')}-1", "base_commit": "0" * 40, "attempts": [],
                "status": {"state": "Validated"},
                "statement": {"kind": "PullRequestWithInterface", "text": "the task"}}
        return agent.run_attempt(cfg, agent_cfg, paths, task, spec, mock.Mock(), threading.Event())


class TimeLimit(unittest.TestCase):
    def run_killed_attempt(self, diff_outcome: Outcome) -> dict:
        # A session that worked and was killed before its result line, as most killed sessions are.
        killed = proc.Result(proc.Finish.TIMED_OUT, -9, stream(
            {**RECORDED_INIT_OPUS, "claude_code_version": "2.1.326", "apiKeySource": "ANTHROPIC_API_KEY"},
            CONSTRUCTED_ASSISTANT_ANSWER), "", 60.0)
        return run_stood_in_attempt(killed, diff_outcome)

    def test_an_attempt_killed_at_its_time_limit_is_graded_on_its_diff_as_it_stood(self):
        failed = self.run_killed_attempt(Outcome.FAIL)
        self.assertEqual(failed["status"]["state"], "Graded", failed["status"])
        self.assertEqual(failed["image"], "made-up-lint:tag")
        self.assertEqual((failed["status"]["outcome"], failed["finish"], failed["cost"]["kind"]), ("Fail", "TimedOut", "Unknown"))
        self.assertTrue(failed["status"]["detail"].startswith("killed at the time limit of 60s"))
        self.assertEqual(self.run_killed_attempt(Outcome.PASS)["status"]["outcome"], "Pass")
        self.assertEqual(effort([failed])["ended_at_time_limit"], 1)


class AgentImage(unittest.TestCase):
    """The image a `Prepared` agent's shell runs in: the CI lint image wherever the gate judges the attempt with a tool
    of that image, so the agent can run what it is judged by (issue #223: tox has ruff hooks and no CI type env)."""

    def image_of(self, repo: str) -> str:
        done = proc.Result(proc.Finish.EXITED, 0, stream(
            {**RECORDED_INIT_OPUS, "claude_code_version": "2.1.326", "apiKeySource": "ANTHROPIC_API_KEY"},
            CONSTRUCTED_ASSISTANT_ANSWER), "", 60.0)
        return run_stood_in_attempt(done, Outcome.PASS, repo=repo)["image"]

    def test_a_gate_with_a_hook_check_gives_the_lint_image(self):
        self.assertEqual(self.image_of("zarr-developers/zarr-python"), "made-up-lint:tag")
        self.assertEqual(self.image_of("tox-dev/tox"), "made-up-lint:tag")

    def test_a_repo_with_no_hook_check_and_no_lint_environment_keeps_the_prepared_image(self):
        self.assertEqual(self.image_of("cloud-custodian/cloud-custodian"), "made-up:tag")


class FoundryLimitEnd(unittest.TestCase):
    """A Foundry session that ended on a refusal, through the whole of `run_attempt`, with a diff Grade would fail: the
    attempt is Errored by the limit and never graded, and the engine's check of how the session was paid lets it by."""

    def run_refused_attempt(self, *lines: dict) -> dict:
        refused = proc.Result(proc.Finish.EXITED, 1, stream(STAND_IN_FOUNDRY_INIT, *lines), "", 189.0)
        return run_stood_in_attempt(refused, Outcome.FAIL, made_up_foundry_file)

    def test_a_429_is_rate_limited_and_a_529_overloaded(self):
        for lines, reason in (((STAND_IN_FOUNDRY_429_ASSISTANT, STAND_IN_FOUNDRY_429_RESULT), "RateLimited"),
                              ((STAND_IN_FOUNDRY_529_ASSISTANT, STAND_IN_FOUNDRY_529_RESULT), "Overloaded")):
            ended = self.run_refused_attempt(*lines)
            self.assertEqual((ended["status"]["state"], ended["status"]["reason"]), ("Errored", reason), ended["status"])
            self.assertNotIn("outcome", ended["status"])

    def test_a_503_is_errored_and_not_graded_either(self):
        ended = self.run_refused_attempt(STAND_IN_FOUNDRY_503_ASSISTANT, STAND_IN_FOUNDRY_503_RESULT)
        self.assertEqual((ended["status"]["state"], ended["status"]["reason"]), ("Errored", "AgentReportedError"))


class KilledWhileRetrying(unittest.TestCase):
    """A session the engine killed at its time limit while Claude Code was still retrying a refused request: the
    provider took the end of its time, so the attempt is Errored and never graded, as one that gave up is (audit #233 a)."""

    def run_killed_attempt(self, *lines: dict) -> dict:
        killed = proc.Result(proc.Finish.TIMED_OUT, -9, stream(STAND_IN_FOUNDRY_INIT, CONSTRUCTED_ASSISTANT_ANSWER, *lines),
                             "", 60.0)
        return run_stood_in_attempt(killed, Outcome.FAIL, made_up_foundry_file)

    def test_a_kill_during_retries_of_a_429_or_a_529_is_the_limit(self):
        for retry, reason in ((STAND_IN_429_RETRY, "RateLimited"), (STAND_IN_529_RETRY, "Overloaded")):
            self.assertEqual(limit_end(stream(STAND_IN_FOUNDRY_INIT, retry)), reason)
            ended = self.run_killed_attempt(*[{**retry, "attempt": n} for n in range(1, 7)])
            self.assertEqual((ended["status"]["state"], ended["status"]["reason"]), ("Errored", reason), ended["status"])
            self.assertNotIn("outcome", ended["status"])

    def test_a_kill_during_retries_of_another_refusal_is_errored_too(self):
        ended = self.run_killed_attempt(STAND_IN_503_RETRY)
        self.assertEqual((ended["status"]["state"], ended["status"]["reason"]), ("Errored", "AgentReportedError"))
        self.assertIn("retried a refused request", ended["status"]["detail"])

    def test_a_retry_the_session_got_past_is_no_end(self):
        self.assertIsNone(limit_end(stream(STAND_IN_FOUNDRY_INIT, STAND_IN_429_RETRY, CONSTRUCTED_ASSISTANT_ANSWER)))
        ended = self.run_killed_attempt(CONSTRUCTED_ASSISTANT_ANSWER)
        self.assertEqual((ended["status"]["state"], ended["status"]["outcome"]), ("Graded", "Fail"),
                         "a kill with no refused request is the agent's time limit")

    def test_a_kill_after_retries_the_session_got_past_is_the_limit_too(self):
        """Issue #256, item 8, the reviewer's `v_killed_in_retry.py`, cases 4 and 5: six 429 retries, then the request
        got through and the session went on until the time limit killed it. The provider took part of its time, so its
        diff is no measure of the agent. Before the fix it was Graded(Fail)."""
        retries = [{**STAND_IN_429_RETRY, "attempt": n} for n in range(1, 7)]
        for count, lines in ((6, (*retries, CONSTRUCTED_ASSISTANT_ANSWER)),
                             (12, (*retries, CONSTRUCTED_ASSISTANT_ANSWER, *retries, CONSTRUCTED_ASSISTANT_ANSWER,
                                   CONSTRUCTED_TOOL_RESULT))):
            ended = self.run_killed_attempt(*lines)
            self.assertEqual((ended["status"]["state"], ended["status"]["reason"]), ("Errored", "RateLimited"), ended["status"])
            self.assertIn(f"after Claude Code retried a refused request {count} times", ended["status"]["detail"])
        ended = self.run_killed_attempt(STAND_IN_503_RETRY, CONSTRUCTED_ASSISTANT_ANSWER)
        self.assertEqual((ended["status"]["state"], ended["status"]["reason"]), ("Errored", "AgentReportedError"))

    def test_a_429_after_an_earlier_result_line_is_the_limit(self):
        """Issue #256, item 8, case 6: a turn ended with a success line, a background command woke the session, and
        its next request was refused until the kill. The earlier success line is not the session's end. Before the fix
        it was AgentReportedError, which run-set's rate-limit stop does not count."""
        served = {**RECORDED_SUCCESS_OPUS, "modelUsage": {"claude-opus-5-5": {"costUSD": 0.011827, "provider": "foundry"}}}
        lines = (served, *[{**STAND_IN_429_RETRY, "attempt": n} for n in range(1, 7)])
        self.assertEqual(limit_end(stream(STAND_IN_FOUNDRY_INIT, CONSTRUCTED_ASSISTANT_ANSWER, *lines)), "RateLimited")
        ended = self.run_killed_attempt(*lines)
        self.assertEqual((ended["status"]["state"], ended["status"]["reason"]), ("Errored", "RateLimited"), ended["status"])


def finished(*ends: str) -> list[dict]:
    """Finished attempts by their end: `Pass`, or an Errored reason."""
    return [{"status": {"state": "Graded", "outcome": "Pass"} if end == "Pass" else {"state": "Errored", "reason": end}}
            for end in ends]


class LimitStop(unittest.TestCase):
    def test_usage_limit_stops_at_once(self):
        self.assertEqual(limit_stop(finished("Pass", "UsageLimit")), SetResult.STOPPED_BY_USAGE_LIMIT)

    def test_rate_limit_and_overload_ends_stop_only_in_a_row(self):
        self.assertEqual(LIMIT_ENDS_IN_A_ROW, 3)
        self.assertIsNone(limit_stop(finished("RateLimited", "Overloaded")))
        self.assertIsNone(limit_stop(finished("RateLimited", "Overloaded", "Pass", "RateLimited")))
        self.assertIsNone(limit_stop(finished("RateLimited", "AgentTimeout", "Overloaded")))
        self.assertEqual(limit_stop(finished("Pass", "RateLimited", "Overloaded", "RateLimited")),
                         SetResult.STOPPED_BY_RATE_LIMITS)

    def test_other_ends_do_not_stop(self):
        self.assertIsNone(limit_stop(finished("Pass", "AgentTimeout", "AgentReportedError", "Interrupted")))


def attempt(label: str, number: int, outcome: str, **settings) -> dict:
    return {"id": f"{label}-{number}", "label": label, "number": number, "model": "claude-opus-5-5", **settings,
            "status": {"state": "Graded", "outcome": outcome}, "cost": {"kind": "Measured", "usd": 0.02}}


class EffortIsASetting(unittest.TestCase):
    SETTINGS = {"agent": "claude-code", "model": "claude-opus-5-5", "effort": "medium"}

    def test_label_refuses_an_attempt_without_a_recorded_effort(self):
        old = {"id": "t-1", "attempts": [{"label": "baseline", "agent": "claude-code", "model": "claude-opus-5-5"}]}
        with self.assertRaises(SystemExit) as refused:
            check_label_settings([old], "baseline", self.SETTINGS)
        self.assertIn("'effort': ('NotRecorded', 'medium')", str(refused.exception))

    def test_label_takes_the_same_effort_and_refuses_another(self):
        task = {"id": "t-1", "attempts": [{"label": "pilot", "agent": "claude-code", "model": "claude-opus-5-5", "effort": "medium"}]}
        check_label_settings([task], "pilot", self.SETTINGS)
        with self.assertRaises(SystemExit):
            check_label_settings([task], "pilot", {**self.SETTINGS, "effort": "high"})

    def test_prove_does_not_judge_arms_of_different_effort(self):
        for fix_settings, holds in (({"effort": "medium"}, True), ({"effort": "high"}, False), ({}, False)):
            tasks = [{"id": f"made-up-{i}", "attempts": [attempt("base", n, "Fail", effort="medium") for n in (1, 2)]
                      + [attempt("fix", n, "Pass", **fix_settings) for n in (1, 2)]} for i in range(24)]
            verdict = judge(comparison(tasks, ["base", "fix"]))
            self.assertEqual(verdict["reason"] != VerdictReason.SETTINGS_DIFFER, holds, fix_settings)


if __name__ == "__main__":
    unittest.main()
