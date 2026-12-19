"""The attempts table a second time with the Stated tests only (#342, #409): each attempt's sealed verdict recomputed
from its tests' outcomes on its tree, leaving out the tests whose basis is Answered, since an Answered test rests on the
pull request's own description of the finished change. Also `replay-totals`, which prints the totals of an out folder
from its records without running anything. Made-up records and repos; nothing here is a result."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from blamingo_auditor import cases, cli
from tests import test_cases as made_up_replay

QUIET = made_up_replay.BASE + (
    "\ndef transfer(amount):\n    if amount < 0:\n        raise ValueError()\n    return amount\n"
)


def a_test(number: int, basis: str, **outcomes: str) -> dict:
    return {"test": f"tests/test_x.py::test_{number}", "behaviour": "", "answer": "", "basis": basis,
            "role": "NewBehaviour", "outcomes": {"base": "Failed", "gold": "Passed", **outcomes}}


def an_attempt(name: str, grade: str, verdict: str, **shape: str) -> dict:
    return {"tree": "attempt", "attempt": name, "verdict": verdict, "engine_grade": grade,
            "shape": shape.pop("shape", "NotChecked"), **shape}


def a_record(task_id: str, tests: list[dict], attempts: list[dict], state: str = "SuiteWritten",
             ending: str = "Sealable") -> dict:
    trees = [{"tree": "base", "attempt": "", "verdict": "Failed", "shape": "NotChecked"},
             {"tree": "gold", "attempt": "", "verdict": "Passed", "shape": "NotChecked"}]
    return {
        "task_id": task_id, "repo": "made/up", "ticket_source": "Issue", "state": state,
        "suite": {"ending": ending} if state == "SuiteWritten" else {}, "tests": tests, "trees": trees + attempts,
        "edits": {"state": "NoSealedSuite"}, "spend": {"calls": 0, "usd": 0},
    }


def outcomes_of(names: dict[str, tuple[str, str, str]], position: int) -> dict[str, str]:
    return {name: told[position] for name, told in names.items()}


# Each attempt's outcomes on the tests S1 (Stated), S2 (Stated) and A1 (Answered) of the case t-1.
TOLD = {
    "only-the-answered-fails": ("Passed", "Passed", "Failed"),
    "a-stated-fails": ("Failed", "Passed", "Passed"),
    "a-stated-errs": ("Errored", "Passed", "Passed"),
    "a-stated-skipped": ("Skipped", "Passed", "Failed"),
    "not-run": ("NotRun", "NotRun", "NotRun"),
    "timed-out": ("NotRun", "NotRun", "NotRun"),
    "missing": ("NotRun", "NotRun", "NotRun"),
    "at-the-shape": ("Failed", "Passed", "Failed"),
    "at-the-shape-answered-only": ("Passed", "Passed", "Failed"),
}
RECORDS = [
    a_record("t-1", [a_test(1, "Stated", **outcomes_of(TOLD, 0)), a_test(2, "Stated", **outcomes_of(TOLD, 1)),
                     a_test(3, "Answered", **outcomes_of(TOLD, 2))], [
        an_attempt("only-the-answered-fails", "Passed", "Failed"),
        an_attempt("a-stated-fails", "Passed", "Failed"),
        an_attempt("a-stated-errs", "Failed", "Failed"),
        an_attempt("a-stated-skipped", "Failed", "Failed"),
        an_attempt("not-run", "Failed", "CouldNotRun"),
        an_attempt("timed-out", "Failed", "TimedOut"),
        an_attempt("missing", "Passed", "TreeMissing"),
        an_attempt("at-the-shape", "Failed", "Failed", shape="Lacks", shape_failures="FailedOnlyAtTheShape"),
        an_attempt("at-the-shape-answered-only", "Failed", "Failed", shape="Lacks",
                   shape_failures="FailedOnlyAtTheShape"),
    ]),
    a_record("t-2", [a_test(1, "Answered", only="Failed")], [an_attempt("only", "Passed", "Failed")]),
    a_record("t-3", [{**a_test(1, "Stated"), "outcomes": {}}], [an_attempt("refused", "Passed", "NoSealedSuite")],
             ending="Refused"),
    a_record("t-4", [], [an_attempt("no-base", "Passed", "NoSealedSuite")], state="BaseTreeMissing"),
]


def row(grade: str, sealed: str, attempts: int, lacking: int = 0, only_at_the_shape: int = 0) -> dict:
    return {"engine_grade": grade, "sealed": sealed, "attempts": attempts, "lacking_shape": lacking,
            "failed_only_at_the_shape": only_at_the_shape}


class StatedOnlyTable(unittest.TestCase):
    def test_each_attempt_is_judged_again_by_its_stated_tests_alone(self):
        totals = cases.totals(RECORDS, {"calls": 0, "usd": 0})

        self.assertEqual(totals["attempts_stated_only"], {"total": 12, "table": [
            row("Failed", "CouldNotRun", 2),
            row("Failed", "Failed", 2, lacking=1, only_at_the_shape=1),
            row("Failed", "Passed", 1, lacking=1),
            row("Failed", "TimedOut", 1),
            row("Passed", "Failed", 1),
            row("Passed", "NoSealedSuite", 2),
            row("Passed", "NoStatedTest", 1),
            row("Passed", "Passed", 1),
            row("Passed", "TreeMissing", 1),
        ]})
        self.assertEqual(totals["attempts_stated_only"]["total"], totals["attempts"]["total"])
        self.assertEqual(totals["attempts"]["table"], [
            row("Failed", "CouldNotRun", 1),
            row("Failed", "Failed", 4, lacking=2, only_at_the_shape=2),
            row("Failed", "TimedOut", 1),
            row("Passed", "Failed", 3),
            row("Passed", "NoSealedSuite", 2),
            row("Passed", "TreeMissing", 1),
        ])


class ReplayTotals(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.out = self.root / "out"

    def write(self, relative: str, text: str) -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def replay(self) -> dict:
        for name, source in {"base": made_up_replay.BASE, "gold": made_up_replay.GOLD, "attempts/quiet": QUIET,
                             "attempts/lazy": made_up_replay.LAZY}.items():
            self.write(f"trees/t-1/{name}/bank.py", source)
        attempts = [made_up_replay.graded("quiet", "Passed"), made_up_replay.graded("lazy", "Failed")]
        self.write("cases.json", json.dumps([made_up_replay.engine_case("t-1", attempts)]))
        self.write("replies.json", json.dumps({kind: [json.dumps(reply) for reply in texts]
                                               for kind, texts in made_up_replay.REPLIES.items()}))
        status, report = made_up_replay.run(
            "replay-cases", "--cases", self.root / "cases.json", "--tasks", "t-1", "--trees", self.root / "trees",
            "--out", self.out, "--cap-usd", 1, "--runner", "local", "--replies", self.root / "replies.json",
            "--timeout", 120, "--max-edits", 20,
        )
        self.assertEqual((status, report["state"]), (0, "Replayed"))
        return report

    def files_under(self, folder: Path) -> dict[str, bytes]:
        return {str(path.relative_to(folder)): path.read_bytes() for path in sorted(folder.rglob("*")) if path.is_file()}

    def totals_of(self, out: Path) -> tuple[int, dict]:
        return made_up_replay.run("replay-totals", "--out", out)

    def refused(self, out: Path) -> str:
        errors = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()) as printed, contextlib.redirect_stderr(errors), \
                self.assertRaises(SystemExit) as exited:
            cli.main(["replay-totals", "--out", str(out)])
        self.assertEqual((exited.exception.code, printed.getvalue()), (2, ""))
        return errors.getvalue()

    def test_an_attempt_that_fails_only_an_answered_test_passes_the_stated_tests_in_the_report(self):
        report = self.replay()

        (case,) = report["cases"]
        self.assertEqual([(tree["attempt"], tree["verdict"]) for tree in case["trees"][2:]],
                         [("quiet", "Failed"), ("lazy", "Failed")])
        self.assertEqual(report["totals"]["attempts"]["table"], [row("Failed", "Failed", 1), row("Passed", "Failed", 1)])
        self.assertEqual(report["totals"]["attempts_stated_only"],
                         {"total": 2, "table": [row("Failed", "Failed", 1), row("Passed", "Passed", 1)]})

    def test_replay_totals_prints_the_reports_totals_from_the_records_and_writes_nothing(self):
        report = self.replay()
        self.write("out/starts/run-1/started.json", "{}")
        self.write("out/t-9/calls.jsonl", json.dumps({"call": "prepare", "prompt": "p", "reply": "r", "spend": [
            {"input_tokens": 1, "output_tokens": 1, "usd": 0.5}]}) + "\n")
        before = self.files_under(self.out)

        status, printed = self.totals_of(self.out)

        self.assertEqual(status, 0)
        self.assertEqual(printed["state"], "Totalled")
        self.assertEqual((printed["cases"], printed["not_written"]), (["t-1"], ["t-9"]))
        self.assertEqual({key: value for key, value in printed["totals"].items() if key != "spend"},
                         {key: value for key, value in report["totals"].items() if key != "spend"})
        self.assertEqual(printed["totals"]["spend"],
                         {"calls": report["totals"]["spend"]["calls"] + 1, "usd": report["totals"]["spend"]["usd"] + 0.5})
        self.assertEqual(self.files_under(self.out), before)

    def test_an_out_folder_with_no_record_has_empty_totals(self):
        self.out.mkdir()

        status, printed = self.totals_of(self.out)

        self.assertEqual((status, printed["state"], printed["cases"]), (0, "Totalled", []))
        self.assertEqual(printed["totals"]["attempts_stated_only"], {"total": 0, "table": []})

    def test_an_out_folder_that_cannot_be_read_back_is_a_wrong_argument(self):
        self.assertIn("is not a folder", self.refused(self.root / "nowhere"))

        self.replay()
        written = self.out / "t-1" / "case.json"
        record = json.loads(written.read_text(encoding="utf-8"))
        for fault, text in {
            "not JSON": '{"task_id": "t-1", "state": "SuiteWr',
            "another task's record": json.dumps({**record, "task_id": "t-2"}),
            "a test with no basis": json.dumps({**record, "tests": [
                {key: value for key, value in test.items() if key != "basis"} for test in record["tests"]]}),
            "a test with no outcome on an attempt": json.dumps({**record, "tests": [
                {**test, "outcomes": {name: told for name, told in test["outcomes"].items() if name != "quiet"}}
                for test in record["tests"]]}),
        }.items():
            with self.subTest(fault=fault):
                written.write_text(text, encoding="utf-8")
                self.assertIn(str(written), self.refused(self.out))


if __name__ == "__main__":
    unittest.main()
