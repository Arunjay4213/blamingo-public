"""The replay over made-up cases of the engine's shape, with prepared replies in place of the model and pytest run for
real on tiny trees in a temporary folder. Nothing here is a result.
"""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from blamingo_auditor import cli
from blamingo_auditor.cases import (
    CasesUnreadable, EngineGrade, GradedAttempt, LeftOutCase, LeftOutReason, ReplayCalls, ReplayCase, TicketSource,
    UnknownTask, by_task_ids, read_cases, replay, sample,
)
from blamingo_auditor.model import BudgetSpent, Price, Spend
from blamingo_auditor.pipeline import ModelCalls
from blamingo_auditor.runner import LocalRunner
from blamingo_auditor.standin import HumanText, HumanTextKind
from blamingo_auditor.testwriter import listed_files_call

BASE = "def balance():\n    return 0\n"
GOLD = BASE + "\ndef transfer(amount):\n    if amount < 0:\n        raise ValueError('negative amount')\n    audit = amount\n    return amount\n"
LAZY = BASE + "\ndef transfer(amount):\n    return amount\n"
TICKET = (
    "Transfers are missing.\nAdd transfer(amount) to bank.py, which returns the amount moved.\n"
    "A negative amount is refused with ValueError.\nThe message could be e.g. 'negative amount'.\n"
    "The balance stays as it is."
)
PEOPLES_WORDS = "The wording of the message is free."


def a_test(name: str, sentence: str, check: str, body: str, guard: bool = False) -> str:
    marked = "\n    Guards existing behaviour." if guard else ""
    return f'\n\ndef {name}():\n    """{sentence}\n\n    {check}{marked}\n    """\n    import bank\n\n{body}\n'


SUITE = (
    "import pytest\n"
    + a_test("test_returns_amount", "A transfer returns the amount moved.", "Checks the answer on: R1",
             "    assert bank.transfer(5) == 5")
    + a_test("test_negative", "A negative amount raises ValueError.", "Checks the answer on: R2",
             "    with pytest.raises(ValueError):\n        bank.transfer(-1)")
    + a_test("test_balance", "The balance is unchanged.", "Checks the answer on: R3", "    assert bank.balance() == 0",
             guard=True)
    + a_test("test_message_free", "A negative amount gives some message.", "Checks the answer on: Q1",
             "    with pytest.raises(ValueError) as e:\n        bank.transfer(-1)\n    assert str(e.value)")
)
REPLIES = {
    "prepare": [{"outside_documents": [], "alternatives": [], "files": ["bank.py"]}],
    "requirements": [{"requirements": [
        {"sentence": "Add transfer(amount) to bank.py, which returns the amount moved.", "kind": "Requirement"},
        {"sentence": "A negative amount is refused with ValueError.", "kind": "Requirement"},
        {"sentence": "The message could be e.g. 'negative amount'.", "kind": "Example"},
        {"sentence": "The balance stays as it is.", "kind": "Requirement"},
    ]}],
    "reading": [{"decisions": [{"topic": "zero amount", "choice": "allowed"}]}] * 3,
    "grouping": [{"groups": [{"positions": [{"decisions": ["d1", "d2", "d3"]}]}]}],
    "stand_in": [{"answers": [{"question": "q1", "choice": "q1c2", "quote": PEOPLES_WORDS, "answer": ""}]}],
    "writing": [{"files": [{"path": "tests/test_bank.py", "source": SUITE}]}],
}
CALLS_OF_ONE_CASE = 8


def engine_case(task_id: str, attempts: list[dict], items: list[dict] | None = None) -> dict:
    """A case of the engine's cases.json, with more keys than the replay takes."""
    return {
        "task_id": task_id, "repo": "made/up", "pr_number": 1, "base_commit": "made-up-base",
        "status": {"state": "Validated"}, "split": "Working",
        "ticket": {"kind": "PullRequestWithInterface", "state": "Complete", "text": "The engine's statement, never read."},
        "human_text": {"state": "Fetched", "left_out": {"bot_items": 0, "after_merge": 0}, "items": items if items is not None else [
            {"kind": "Issue", "author": "made-up-reporter", "at": "2026-11-01T10:00:00Z", "text": TICKET, "removed": []},
            {"kind": "PullRequest", "author": "made-up-author", "at": "2026-11-02T10:00:00Z", "text": PEOPLES_WORDS, "removed": []},
        ]},
        "gold_workspace": {"mirror": "/nowhere/mirror.git", "commit": "made-up-head"},
        "image": {"now": {"key": "k", "tag": f"made-up-image:{task_id}"}},
        "attempts": attempts,
    }


def graded(attempt_id: str, grade: str) -> dict:
    return {"id": attempt_id, "label": "made-up-arm", "number": 1, "model": "made-up-model", "diff": "", "grade": grade}


def run(*arguments: object) -> tuple[int, dict]:
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        status = cli.main([str(argument) for argument in arguments])
    return status, json.loads(printed.getvalue())


def keys_of(value: object) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {key for item in value.values() for key in keys_of(item)}
    if isinstance(value, list):
        return {key for item in value for key in keys_of(item)}
    return set()


class ReplayCasesTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.trees = self.root / "trees"
        self.out = self.root / "out"

    def write(self, name: str, text: str) -> Path:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def tree(self, task_id: str, name: str, source: str) -> None:
        self.write(f"trees/{task_id}/{name}/bank.py", source)

    def replay_cases(self, cases: list[dict], replies: dict, *tasks: str) -> tuple[int, dict]:
        self.write("cases.json", json.dumps(cases))
        self.write("replies.json", json.dumps({kind: [json.dumps(reply) for reply in texts] for kind, texts in replies.items()}))
        return run(
            "replay-cases", "--cases", self.root / "cases.json", "--tasks", *tasks, "--trees", self.trees,
            "--out", self.out, "--cap-usd", 1, "--runner", "local", "--replies", self.root / "replies.json",
            "--timeout", 120, "--max-edits", 20,
        )

    def test_a_sealable_suite_runs_on_every_tree_and_the_engines_grade_stands_beside_the_sealed_verdict(self):
        self.tree("t-1", "base", BASE)
        self.tree("t-1", "gold", GOLD)
        self.tree("t-1", "attempts/attempt-1", LAZY)
        self.tree("t-1", "attempts/attempt-2", GOLD)
        attempts = [graded("attempt-1", "Passed"), graded("attempt-2", "Failed")]

        status, report = self.replay_cases([engine_case("t-1", attempts)], REPLIES, "t-1")

        self.assertEqual((status, report["state"]), (0, "Replayed"))
        (case,) = report["cases"]
        self.assertEqual((case["task_id"], case["state"], case["ticket_source"], case["origin"]),
                         ("t-1", "SuiteWritten", "Issue", "RunNow"))
        self.assertEqual(case["suite"]["ending"], "Sealable")
        self.assertEqual(
            [(tree["tree"], tree["attempt"], tree["verdict"]) for tree in case["trees"]],
            [("base", "", "Failed"), ("gold", "", "Passed"), ("attempt", "attempt-1", "Failed"),
             ("attempt", "attempt-2", "Passed")],
        )
        self.assertEqual((case["trees"][2]["engine_grade"], case["trees"][3]["engine_grade"]), ("Passed", "Failed"))
        outcomes = {test["test"].split("::")[1]: test["outcomes"] for test in case["tests"]}
        self.assertEqual(outcomes["test_negative"],
                         {"base": "Failed", "gold": "Passed", "attempt-1": "Failed", "attempt-2": "Passed"})
        self.assertEqual(outcomes["test_balance"],
                         {"base": "Passed", "gold": "Passed", "attempt-1": "Passed", "attempt-2": "Passed"})
        self.assertEqual({test["test"].split("::")[1]: test["basis"] for test in case["tests"]}, {
            "test_returns_amount": "Stated", "test_negative": "Stated", "test_balance": "Stated", "test_message_free": "Answered",
        })
        self.assertEqual(case["edits"]["state"], "Ran")

        totals = report["totals"]
        self.assertEqual(totals["cases"], 1)
        self.assertEqual(totals["by_ending"], {"Sealable": 1})
        self.assertEqual(totals["merged_change"], {"tests": 4, "passed": 4, "not_passed": 0, "not_run": 0})
        self.assertEqual(totals["attempts"], {"total": 2, "table": [
            {"engine_grade": "Failed", "sealed": "Passed", "attempts": 1, "lacking_shape": 0,
             "failed_only_at_the_shape": 0},
            {"engine_grade": "Passed", "sealed": "Failed", "attempts": 1, "lacking_shape": 0,
             "failed_only_at_the_shape": 0},
        ]})
        edits = totals["edits"]
        self.assertGreaterEqual(edits["noticed"], 1)
        self.assertGreaterEqual(edits["unnoticed"], 1)
        self.assertEqual(edits["total"], edits["noticed"] + edits["unnoticed"] + edits["not_run"] + edits["not_valid_python"])
        self.assertEqual(totals["spend"], {"calls": CALLS_OF_ONE_CASE, "usd": 0})
        self.assertFalse({key for key in keys_of(report) if "label" in key or "correct" in key or "right" in key})

        calls = [json.loads(line) for line in (self.out / "t-1" / "calls.jsonl").read_text().splitlines()]
        self.assertEqual(len(calls), CALLS_OF_ONE_CASE)
        self.assertTrue(all(call["prompt"] and "reply" in call for call in calls))
        self.assertFalse([call for call in calls if "The engine's statement, never read." in call["prompt"]])
        (stand_in,) = [call for call in calls if call["call"] == "stand_in"]
        self.assertIn(PEOPLES_WORDS, stand_in["prompt"])
        self.assertNotIn("Transfers are missing.", stand_in["prompt"])
        self.assertEqual(json.loads((self.out / "t-1" / "case.json").read_text())["suite"]["ending"], "Sealable")
        self.assertEqual(json.loads((self.out / "report.json").read_text()), report)

    def test_a_missing_tree_is_named_for_its_case_and_does_not_stop_the_next_case(self):
        self.tree("t-1", "base", BASE)
        self.tree("t-1", "gold", GOLD)
        cases = [engine_case("t-0", [graded("attempt-1", "Failed")]), engine_case("t-1", [graded("attempt-1", "Passed")])]

        status, report = self.replay_cases(cases, REPLIES, "t-0", "t-1")

        self.assertEqual((status, report["state"]), (0, "Replayed"))
        first, second = report["cases"]
        self.assertEqual((first["task_id"], first["state"], first["spend"]["calls"]), ("t-0", "BaseTreeMissing", 0))
        self.assertEqual((second["task_id"], second["state"], second["suite"]["ending"]), ("t-1", "SuiteWritten", "Sealable"))
        self.assertEqual(second["trees"][2]["verdict"], "TreeMissing")
        self.assertEqual(report["totals"]["by_ending"], {"BaseTreeMissing": 1, "Sealable": 1})
        self.assertEqual(report["totals"]["attempts"]["table"], [
            {"engine_grade": "Failed", "sealed": "NoSealedSuite", "attempts": 1, "lacking_shape": 0,
             "failed_only_at_the_shape": 0},
            {"engine_grade": "Passed", "sealed": "TreeMissing", "attempts": 1, "lacking_shape": 0,
             "failed_only_at_the_shape": 0},
        ])

    def test_a_run_started_again_makes_no_call_for_a_case_already_written_and_a_run_stopped_at_the_cap_keeps_its_calls(self):
        self.tree("t-1", "base", BASE)
        self.tree("t-1", "gold", GOLD)
        case = ReplayCase(
            task_id="t-1", repo="made/up", status="Validated", ticket=TICKET, ticket_source=TicketSource.Issue,
            written_by_people=(HumanText(HumanTextKind.PullRequest, "made-up-author", PEOPLES_WORDS),),
            image_tag="made-up-image:t-1", attempts=(),
        )
        made: list[str] = []

        def calls(replies: dict, spend: Spend, stop_at: str = "") -> ReplayCalls:
            left = {kind: [json.dumps(reply) for reply in texts] for kind, texts in replies.items()}

            def call(kind: str):
                def ask(prompt: str) -> str:
                    made.append(kind)
                    if kind == stop_at:
                        raise BudgetSpent(spent_usd=spend.total_usd, cap_usd=spend.total_usd)
                    spend.record(100, 10, Price(usd_per_million_input=4.0, usd_per_million_output=20.0))
                    return left[kind].pop(0)

                return ask

            model = ModelCalls(prepare=call("prepare"), requirements=call("requirements"), reading=call("reading"),
                               grouping=call("grouping"), writing=listed_files_call(call("writing")))
            return ReplayCalls(model=model, stand_in=call("stand_in"), spend=spend)

        def replayed(replies: dict, stop_at: str = "") -> dict:
            report = replay([case], self.trees, self.out, calls(replies, Spend(), stop_at), lambda case: LocalRunner(),
                            timeout_s=120.0, max_edits=20)
            return json.loads(json.dumps(report))

        stopped = replayed(REPLIES, stop_at="requirements")
        self.assertEqual((stopped["state"], stopped["not_run"], stopped["cases"]), ("StoppedAtTheCap", ["t-1"], []))
        self.assertGreater(stopped["stopped_spend"]["usd"], 0)
        self.assertFalse((self.out / "t-1" / "case.json").exists())
        kept = [json.loads(line) for line in (self.out / "t-1" / "calls.jsonl").read_text().splitlines()]
        self.assertEqual([("reply" in call, "error" in call) for call in kept], [(True, False), (False, True)])

        made.clear()
        first = replayed(REPLIES)
        self.assertEqual(first["state"], "Replayed")
        self.assertEqual(len(made), CALLS_OF_ONE_CASE)
        written = (self.out / "t-1" / "case.json").read_bytes()

        made.clear()
        again = replayed({})
        self.assertEqual(made, [])
        self.assertEqual([(entry["task_id"], entry["origin"]) for entry in again["cases"]], [("t-1", "WrittenBefore")])
        self.assertEqual(again["totals"], first["totals"])
        self.assertEqual((self.out / "t-1" / "case.json").read_bytes(), written)


class ReadCasesTest(unittest.TestCase):
    def test_a_case_gives_its_ticket_what_people_wrote_its_image_and_its_graded_attempts_and_names_what_it_cannot_use(self):
        comment = {"kind": "PullRequestComment", "author": "made-up-reviewer", "text": "Please keep the old name.", "removed": []}
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            first, second = root / "first.json", root / "second.json"
            first.write_text(json.dumps([
                engine_case("t-1", [graded("attempt-1", "Passed"), graded("attempt-2", "Failed")]),
                engine_case("t-2", [], [{"kind": "PullRequest", "author": "made-up-author", "text": "Fix the total.", "removed": []}, comment]),
            ]))
            not_fetched = engine_case("t-3", [])
            not_fetched["human_text"] = {"state": "FetchFailed", "detail": "made-up"}
            second.write_text(json.dumps([not_fetched, engine_case("t-4", [], [comment])]))

            read = read_cases([first, second])

            twice = root / "twice.json"
            twice.write_text(json.dumps([engine_case("t-1", [])]))
            with self.assertRaises(CasesUnreadable):
                read_cases([first, twice])

        self.assertEqual([case.task_id for case in read.cases], ["t-1", "t-2"])
        issue, pull_request = read.cases
        self.assertEqual((issue.ticket, issue.ticket_source, issue.repo, issue.status, issue.image_tag),
                         (TICKET, TicketSource.Issue, "made/up", "Validated", "made-up-image:t-1"))
        self.assertEqual(issue.written_by_people, (HumanText(HumanTextKind.PullRequest, "made-up-author", PEOPLES_WORDS),))
        self.assertEqual(issue.attempts, (GradedAttempt("attempt-1", EngineGrade.Passed), GradedAttempt("attempt-2", EngineGrade.Failed)))
        self.assertEqual((pull_request.ticket, pull_request.ticket_source), ("Fix the total.", TicketSource.PullRequestText))
        self.assertEqual(pull_request.written_by_people,
                         (HumanText(HumanTextKind.PullRequestComment, "made-up-reviewer", "Please keep the old name."),))
        self.assertEqual(read.left_out, (LeftOutCase("t-3", LeftOutReason.HumanTextNotFetched),
                                         LeftOutCase("t-4", LeftOutReason.NoTicketText)))

        self.assertEqual([case.task_id for case in by_task_ids(read.cases, ["t-2", "t-1"])], ["t-2", "t-1"])
        with self.assertRaises(UnknownTask):
            by_task_ids(read.cases, ["t-9"])
        self.assertEqual([case.task_id for case in sample(read.cases, 1, seed=7, with_issue=True)], ["t-1"])
        with self.assertRaises(ValueError):
            sample(read.cases, 2, seed=7, with_issue=True)


if __name__ == "__main__":
    unittest.main()
