"""Round 2 of the product test (issue #606, `experiments/round2-2026-12-09`): a shape the person declines, with or
without a reason, is kept in the sealed record and told to the coding agent; a choice the person picked is never called
their own words; and each behaviour reads as whole sentences. A made-up repo shaped like round 2's start: a shape
question declined with a reason and a picked choice. Prepared replies in place of the model; nothing here is a result.
"""

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from blamingo_auditor import certificate, cli, sealedvault
from blamingo_auditor.shape import ShapeChange, ShapeEntry, ShapeKind
from blamingo_auditor.testwriter import (
    Basis, ChangedRequirement, SettledInTheirWords, SettledOtherwise, SettledQuestion, WriterAnswer, limited_answers,
    writer_answers,
)
from tests import test_jobs as made_up_jobs

VAULT_KEY = "BLAMINGO_TEST_ROUND_TWO_VAULT_KEY"
SIGNING_KEY = "BLAMINGO_TEST_ROUND_TWO_SIGNING_KEY"
PROPOSED = ShapeEntry("bank.transfer", ShapeKind.Function, "(amount: int) -> Receipt", ShapeChange.New)
REASON = "Not as proposed: a transfer returns the amount moved as an int, not a Receipt."
EXAMPLE_TOPIC = "The ticket gives this only as an example: The message could be e.g. 'negative amount'."
PICKED = "Any form that says the same is acceptable."


def picked(topic: str, choice: str) -> SettledQuestion:
    """A choice a person picked, as `personanswers.parse` and `pipeline.write_from` give it: the choice is its quote."""
    return SettledQuestion(topic, choice, choice)


class BehaviourTextsTest(unittest.TestCase):
    """Round 2's own topics and answers, word for word."""

    def texts(self, *settled) -> list[str]:
        return [answer.text for answer in writer_answers([], settled)]

    def test_a_picked_choice_says_the_people_chose_it_and_is_never_called_their_words(self):
        choice = ("Say that task <id> has ended, so it judges no more changes and the check keeps its last verdict. "
                  "Tell the person to start a new task with the editor's connector and link the pull request to it.")
        (text,) = self.texts(picked("Message when the task has ended", choice))
        self.assertEqual(text, f"Message when the task has ended. The people of the change chose this answer from the "
                               f"choices on offer: {choice}")
        self.assertNotIn("In their words", text)

    def test_the_topic_ends_its_own_sentence_before_the_answer(self):
        words = ("Post one comment on the pull request saying the Re-run was ignored and why. Leave the check named "
                 "Blamingo and its conclusion exactly as they are.")
        self.assertEqual(self.texts(
            SettledOtherwise("How an ignored Re-run is shown", words),
            SettledInTheirWords("Raise only when strict?", "Yes."),
            SettledQuestion("zero amount", "allowed", "Zero moves nothing."),
            ChangedRequirement("A \\; separates the marker", "A ; keeps its rule."),
            picked("Message when the task is Judging the same head", "Say that it is judged now"),
        ), [
            f'How an ignored Re-run is shown. The people of the change settled it as none of the choices on offer. In '
            f'their words: "{words}"',
            'Raise only when strict? The people of the change settled it. In their words: "Yes."',
            'zero amount. The people of the change settled it: allowed. In their words: "Zero moves nothing."',
            'A \\; separates the marker. The people of the change settled this otherwise. In their words: "A ; keeps '
            'its rule."',
            "Message when the task is Judging the same head. The people of the change chose this answer from the "
            "choices on offer: Say that it is judged now.",
        ])

    def test_a_topic_that_already_ends_a_sentence_gets_no_second_stop(self):
        (text,) = self.texts(picked(EXAMPLE_TOPIC, PICKED))
        self.assertEqual(text, f"{EXAMPLE_TOPIC} The people of the change chose this answer from the choices on offer: "
                               f"{PICKED}")

    def test_a_topic_that_ends_with_a_colon_ends_with_a_full_stop_instead(self):
        # The second replay's moto 10064 and conan 20208 topics end so; "Either:. The people" read worse than before.
        self.assertEqual(self.texts(
            SettledOtherwise("The ticket offers a choice: Don't mutate the source dict. Either:", "Copy it."),
            ChangedRequirement("`conan lock upgrade-config path/to/conanfile.py` crashes with: ", "Use conanconfig.yml."),
        ), [
            "The ticket offers a choice: Don't mutate the source dict. Either. The people of the change settled it as "
            'none of the choices on offer. In their words: "Copy it."',
            "`conan lock upgrade-config path/to/conanfile.py` crashes with. The people of the change settled this "
            'otherwise. In their words: "Use conanconfig.yml."',
        ])

    def test_a_picked_choice_that_limits_a_behaviour_is_still_named_to_the_writer(self):
        answers = writer_answers([], [
            picked("When the value is reshaped", "Reshape only when the shape fits"),
            picked("Only when strict, is it refused?", "Always"),
        ])
        self.assertEqual(limited_answers(answers), ("Q1",))
        stated = WriterAnswer("R1", "Raise unless the value is empty.", Basis.Stated)
        self.assertEqual(limited_answers([stated]), ("R1",))


class DeclinedShapeThroughTheJobs(unittest.TestCase):
    """The three jobs through the command line with `--runner local`: q1 is an Example the person settles by picking a
    choice, q2 is left with no answer, and q3 is the Shape question of the coding agent's proposal."""

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.write("base/bank.py", made_up_jobs.BASE)
        self.write("good/bank.py", made_up_jobs.GOOD)
        self.write("good.patch", "+++ b/bank.py\n")
        self.write("ticket.txt", made_up_jobs.TICKET)
        self.write("start.replies.json", made_up_jobs.replies(**made_up_jobs.START_REPLIES))
        self.write("seal.replies.json", made_up_jobs.replies(writing=[made_up_jobs.listed(made_up_jobs.SUITE)]))
        self.private, public = sealedvault.new_keys()
        signing, _ = certificate.generate_keys()
        self.write("vault.public.pem", public)
        environment = mock.patch.dict(os.environ, {VAULT_KEY: self.private, SIGNING_KEY: signing})
        environment.start()
        self.addCleanup(environment.stop)
        self.runs = 0

    def write(self, relative: str, text: str) -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def job(self, name: str, *arguments: object) -> tuple[int, dict]:
        self.runs += 1
        out = self.root / "open" / f"{self.runs}-{name}.json"
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(io.StringIO()):
            status = cli.main([name, *(str(argument) for argument in arguments), "--out", str(out)])
        return status, json.loads(printed.getvalue())

    def started_and_sealed(self, task: str, shape_answer: dict) -> dict:
        proposal = json.dumps([PROPOSED.to_json()])
        status, started = self.job(
            "job-start", "--task", task, "--ticket", self.root / "ticket.txt", "--repo", "made/up",
            "--base-workspace", self.root / "base", "--vault", self.root / "vault",
            "--public-key", self.root / "vault.public.pem", "--cap-usd", 0,
            "--replies", self.root / "start.replies.json", "--shape", self.write(f"{task}.shape.json", proposal),
        )
        self.assertEqual((status, started["state"], started["shape_state"]), (0, "ReadyForAnswers", "Offered"), started)
        self.assertEqual([question["kind"] for question in started["questions"]], ["Example", "ReadingsDiffer", "Shape"])
        answers = self.write(f"{task}.answers.json", json.dumps({"answered_by": "made-up-person", "answers": [
            {"question": "q1", "choice": "q1c2"}, {"question": "q2", "no_answer": True}, {"question": "q3", **shape_answer},
        ]}))
        status, sealed = self.job(
            "job-seal", "--task", task, "--answers", answers, "--base-workspace", self.root / "base",
            "--vault", self.root / "vault", "--public-key", self.root / "vault.public.pem", "--private-key-env", VAULT_KEY,
            "--at", "2026-12-09T16:34:18Z", "--cap-usd", 0, "--replies", self.root / "seal.replies.json",
            "--runner", "local", "--timeout", 120,
        )
        self.assertEqual((status, sealed["state"]), (0, "Sealed"), sealed)
        self.assertEqual([behaviour["name"] for behaviour in sealed["behaviours"]], ["R1", "R2", "R3", "Q1"])
        self.assertEqual([question["id"] for question in sealed["unanswered"]], ["q2"])
        return sealed

    def judge(self, task: str) -> tuple[int, dict]:
        return self.job(
            "job-judge", "--task", task, "--workspace", self.root / "good", "--base-workspace", self.root / "base",
            "--repo", "made/up", "--base", "made-up-base", "--head", "made-up-good",
            "--change", self.root / "good.patch", "--agent", "made-up-agent", "--model", "made-up-model",
            "--vault", self.root / "vault", "--private-key-env", VAULT_KEY, "--signing-key-env", SIGNING_KEY,
            "--max-attempts", 3, "--at", "2026-12-09T16:48:14Z", "--runner", "local", "--timeout", 120,
        )

    def opened(self, sealed: dict):
        return sealedvault.open(self.root / "vault", sealed["suite_sha256"], self.private)

    def test_a_shape_declined_with_a_reason_is_sealed_with_the_reason_and_the_agent_is_told_why(self):
        sealed = self.started_and_sealed("t-declined", {"words": REASON})

        self.assertEqual((sealed["shape_state"], sealed["agreed_shape"], sealed["shape_reason"]), ("NotAgreed", [], REASON))
        self.assertIn("did not agree to the shape you proposed", sealed["shape_detail"])
        self.assertIn(f'"{REASON}"', sealed["shape_detail"])
        self.assertIn("checks no shape", sealed["shape_detail"])
        suite = self.opened(sealed)
        self.assertEqual((suite.agreed_shape, suite.shape_not_agreed, suite.shape_reason), ((), (PROPOSED,), REASON))
        (q1,) = [behaviour for behaviour in sealed["behaviours"] if behaviour["name"] == "Q1"]
        self.assertEqual(q1["text"], f"{EXAMPLE_TOPIC} The people of the change chose this answer from the choices on "
                                     f"offer: {PICKED}")
        self.assertFalse(any(REASON in behaviour["text"] for behaviour in sealed["behaviours"]))

        # The change does not give the declined `-> Receipt`, and no agreed shape holds it to that.
        status, judged = self.judge("t-declined")
        self.assertEqual((status, judged["state"], judged["attempts_used"]), (0, "Passed", 1), judged)
        self.assertNotIn("shape_missing", judged)

    def test_a_shape_declined_without_a_reason_is_sealed_and_told_with_no_reason(self):
        sealed = self.started_and_sealed("t-no-answer", {"choice": "q3c2"})

        self.assertEqual((sealed["shape_state"], sealed["agreed_shape"], sealed["shape_reason"]), ("NotAgreed", [], ""))
        self.assertIn("did not agree to the shape you proposed", sealed["shape_detail"])
        self.assertIn("gave no reason", sealed["shape_detail"])
        suite = self.opened(sealed)
        self.assertEqual((suite.agreed_shape, suite.shape_not_agreed, suite.shape_reason), ((), (PROPOSED,), ""))

        status, judged = self.judge("t-no-answer")
        self.assertEqual((status, judged["state"]), (0, "Passed"), judged)

    def test_an_agreed_shape_keeps_no_reason_and_the_agent_is_told_the_judge_checks_it(self):
        sealed = self.started_and_sealed("t-agreed", {"choice": "q3c1"})

        self.assertEqual((sealed["shape_state"], sealed["shape_reason"]), ("Agreed", ""))
        self.assertIn("agreed to the shape you proposed", sealed["shape_detail"])
        suite = self.opened(sealed)
        self.assertEqual((suite.agreed_shape, suite.shape_not_agreed, suite.shape_reason), ((PROPOSED,), (), ""))

        status, judged = self.judge("t-agreed")
        self.assertEqual((status, judged["state"]), (1, "AgreedShapeMissing"), judged)


if __name__ == "__main__":
    unittest.main()
