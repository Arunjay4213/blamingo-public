"""Decision 213: the vault's cap is per task, and the vault's scripts add up each job's `spend_usd`, so every open result
of `job-start`, `job-seal` and `job-judge` holds what that job's model calls cost, refusals and model failures
included. Prepared replies, or a stand-in for Foundry's endpoint that answers with made-up token counts; no call
leaves the machine and nothing is spent. Nothing here is a result."""

import json
import os
import unittest
from unittest import mock

import anthropic
import httpx2

from blamingo_auditor import foundry, jobs
from tests import test_proofs_in_judge
from tests.test_judge_after_the_count import REWRITES_THE_COPY, judge_in_a_temporary_folder_of_its_own
from tests.test_jobs import SUITE, VAULT_KEY, listed, replies

# What the installed SDK raises when Foundry refuses the connection, and when the connection drops while a reply
# streams: the second is the transport's own error, not an `anthropic.APIError`.
REFUSED_CONNECTION = anthropic.APIConnectionError(request=httpx2.Request("POST", "https://made-up.invalid"))
STREAM_DROPPED = httpx2.RemoteProtocolError("peer closed connection without sending complete message body")
INPUT_TOKENS, OUTPUT_TOKENS = 1_000, 100
ONE_CALL_USD = (INPUT_TOKENS * foundry.OPUS_5_5.usd_per_million_input
                + OUTPUT_TOKENS * foundry.OPUS_5_5.usd_per_million_output) / 1_000_000


class StandInEndpoint:
    """Foundry's endpoint as `foundry.foundry_post` gives it: every call is answered by `answer` with the same token
    counts, and counted. `answer` gets the request and gives the reply's text, or raises."""

    def __init__(self, answer):
        self.answer = answer
        self.calls = 0

    def post(self, request: dict) -> dict:
        self.calls += 1
        text = self.answer(request)
        return {"usage": {"input_tokens": INPUT_TOKENS, "output_tokens": OUTPUT_TOKENS},
                "content": [{"type": "text", "text": text}], "stop_reason": "end_turn"}


def schema_of(request: dict) -> dict | None:
    return request.get("output_config", {}).get("format", {}).get("schema")


class JobSpend(test_proofs_in_judge.ProofsInTheJobs):
    def setUp(self):
        super().setUp()
        self.made_up_foundry = self.write(
            "made-up-foundry.env", "ANTHROPIC_FOUNDRY_RESOURCE=made-up-resource\nANTHROPIC_FOUNDRY_API_KEY=made-up-key\n"
        )
        os.chmod(self.made_up_foundry, 0o600)
        judge_in_a_temporary_folder_of_its_own(self)

    def endpoint(self, answer) -> StandInEndpoint:
        endpoint = StandInEndpoint(answer)
        patched = mock.patch.object(foundry, "foundry_post", lambda settings, effort: endpoint.post)
        patched.start()
        self.addCleanup(patched.stop)
        return endpoint

    def assert_spend(self, result: dict, endpoint: StandInEndpoint) -> None:
        self.assertGreater(endpoint.calls, 0)
        self.assertAlmostEqual(result["spend_usd"], endpoint.calls * ONE_CALL_USD, places=9)

    def test_every_job_with_prepared_replies_records_a_spend_of_0(self):
        status, started = self.start("T-1")
        self.assertEqual((status, started["state"], started["spend_usd"]), (0, "ReadyForAnswers", 0))
        status, sealed = self.seal("T-1", [{"question": "q1", "choice": "q1c2"}, {"question": "q2", "no_answer": True}],
                                   replies_file="rules.replies.json")
        self.assertEqual((status, sealed["state"], sealed["spend_usd"]), (0, "Sealed", 0))

        status, judged = self.judged_with("T-1", "good", "--replies", self.root / "proofs.replies.json")

        self.assertEqual((status, judged["state"], judged["spend_usd"], judged["proofs_spend_usd"]), (0, "Passed", 0, 0))

    def test_a_refused_seal_records_a_spend_of_0(self):
        self.assertEqual(self.start("T-2")[0], 0)

        status, sealed = self.seal("T-2", [{"question": "q1", "choice": "q1c2"}, {"question": "q2", "no_answer": True}],
                                   replies_file="refused.replies.json")

        self.assertEqual((status, sealed["state"], sealed["spend_usd"]), (1, "Refused", 0))

    def test_job_start_records_the_spend_of_a_reply_it_could_not_use(self):
        endpoint = self.endpoint(lambda request: "not JSON")

        status, started = self.job(
            "job-start", "--task", "T-3", "--ticket", self.root / "ticket.txt", "--repo", "made/up",
            "--base-workspace", self.root / "base", "--vault", self.vault, "--public-key", self.root / "vault.public.pem",
            "--cap-usd", 5, "--foundry-file", self.made_up_foundry,
        )

        self.assertEqual((status, started["state"]), (1, "StepFailed"), started)
        self.assert_spend(started, endpoint)

    def test_job_seal_records_the_spend_of_a_writer_whose_replies_it_could_not_use(self):
        self.assertEqual(self.start("T-4")[0], 0)
        endpoint = self.endpoint(lambda request: "not JSON")
        answers = self.write("T-4.answers.json", json.dumps({"answered_by": "made-up-person", "answers": [
            {"question": "q1", "choice": "q1c2"}, {"question": "q2", "no_answer": True}]}))

        status, sealed = self.job(
            "job-seal", "--task", "T-4", "--answers", answers, "--base-workspace", self.root / "base",
            "--vault", self.vault, "--public-key", self.root / "vault.public.pem", "--private-key-env",
            VAULT_KEY, "--at", "2026-12-03T10:00:00Z", "--cap-usd", 5,
            "--foundry-file", self.made_up_foundry, "--runner", "local", "--timeout", 120,
        )

        self.assertEqual(status, 1, sealed)
        self.assertNotEqual(sealed["state"], "Sealed")
        self.assert_spend(sealed, endpoint)

    def test_a_rules_call_that_could_not_be_made_still_seals_and_records_the_writer_spend(self):
        for task, failure in (("T-5", REFUSED_CONNECTION), ("T-10", STREAM_DROPPED)):
            with self.subTest(failure=type(failure).__name__):
                self.assertEqual(self.start(task)[0], 0)

                def answer(request: dict) -> str:
                    if schema_of(request) == jobs.RULES_SCHEMA:
                        raise failure
                    return listed(SUITE)

                endpoint = self.endpoint(answer)
                answers = self.write(f"{task}.answers.json", json.dumps({"answered_by": "made-up-person", "answers": [
                    {"question": "q1", "choice": "q1c2"}, {"question": "q2", "no_answer": True}]}))

                status, sealed = self.job(
                    "job-seal", "--task", task, "--answers", answers, "--base-workspace", self.root / "base",
                    "--vault", self.vault, "--public-key", self.root / "vault.public.pem", "--private-key-env",
                    VAULT_KEY, "--at", "2026-12-03T10:00:00Z", "--cap-usd", 5,
                    "--foundry-file", self.made_up_foundry, "--runner", "local", "--timeout", 120,
                )

                self.assertEqual((status, sealed["state"], sealed["rules_state"], sealed["rules_to_prove"]),
                                 (0, "Sealed", "ModelFailed", []), sealed)
                # The rules call raised before an answer, so only the writer's calls cost anything.
                endpoint.calls -= 1
                self.assert_spend(sealed, endpoint)

    def test_a_stream_dropped_during_the_proofs_ends_them_model_failed_with_the_spend_before_it(self):
        self.sealed_with("T-11", "rules.replies.json")
        answered = []

        def answer(request: dict) -> str:
            if answered:
                raise STREAM_DROPPED
            answered.append(request)
            return "not Lean"

        endpoint = self.endpoint(answer)

        status, judged = self.judged_with("T-11", "good", "--cap-usd", 5, "--foundry-file", self.made_up_foundry)

        self.assertEqual((status, judged["state"], judged["proofs_state"], judged["attempts_used"]),
                         (0, "Passed", "ModelFailed", 1), judged)
        self.assertEqual(judged["certificate"]["verdict"], "Passed")
        endpoint.calls -= 1
        self.assert_spend(judged, endpoint)
        self.assertEqual(judged["spend_usd"], judged["proofs_spend_usd"])

    def test_prepared_rules_that_run_out_still_seal(self):
        self.assertEqual(self.start("T-6")[0], 0)
        self.write("no-rules.replies.json", replies(writing=[listed(SUITE)], rules=[]))

        status, sealed = self.seal("T-6", [{"question": "q1", "choice": "q1c2"}, {"question": "q2", "no_answer": True}],
                                   replies_file="no-rules.replies.json")

        self.assertEqual((status, sealed["state"], sealed["rules_state"], sealed["spend_usd"]),
                         (0, "Sealed", "ModelFailed", 0), sealed)

    def test_job_judge_records_the_whole_spend_of_its_proofs(self):
        self.sealed_with("T-7", "rules.replies.json")
        endpoint = self.endpoint(lambda request: "not Lean and not Python")

        status, judged = self.judged_with("T-7", "good", "--cap-usd", 5, "--foundry-file", self.made_up_foundry)

        self.assertEqual((status, judged["state"], judged["proofs_state"]), (0, "Passed", "Tried"), judged)
        self.assert_spend(judged, endpoint)
        self.assertEqual(judged["spend_usd"], judged["proofs_spend_usd"])

    def test_a_change_that_rewrites_its_copy_cannot_hide_the_spend_of_the_proofs(self):
        self.write("rewrites/bank.py", REWRITES_THE_COPY)
        self.write("rewrites.patch", test_proofs_in_judge.patch_of(REWRITES_THE_COPY))
        self.sealed_with("T-9", "rules.replies.json")
        endpoint = self.endpoint(lambda request: "not Lean and not Python")

        status, judged = self.judged_with("T-9", "rewrites", "--cap-usd", 5, "--foundry-file", self.made_up_foundry)

        self.assertEqual((status, judged["state"]), (1, "WorkspaceChangedDuringRun"), judged)
        self.assert_spend(judged, endpoint)

    def test_a_judge_that_runs_nothing_records_a_spend_of_0(self):
        status, judged = self.judged_with("T-8", "good", "--replies", self.root / "no-call.replies.json")

        self.assertEqual((status, judged), (1, {"state": "TaskNotStarted", "task": "T-8", "head_commit": "made-up-good", "spend_usd": 0}))


# The tests of ProofsInTheJobs run in their own file, and are not to run a second time from this one.
for inherited in [name for name in dir(JobSpend) if name.startswith("test_") and name not in vars(JobSpend)]:
    setattr(JobSpend, inherited, None)


if __name__ == "__main__":
    unittest.main()
