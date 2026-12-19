"""The replay judges every stored attempt by the sealed tests, whatever its shape, and records whether it has the
merged change's agreed shape in a field of its own (#403). Made-up repos in temporary folders and prepared replies in
place of the model; nothing here is a result."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from blamingo_auditor import cases, cli
from blamingo_auditor.runner import TestOutcome
from blamingo_auditor.shape import DifferenceKind, ShapeChange, ShapeDifference, ShapeEntry, ShapeKind
from blamingo_auditor.verdict import Verdict, VerdictState
from tests import test_cases as made_up_replay


class ShapeColumnInTheReplay(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)

    def write(self, relative: str, text: str) -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def replay(self, trees: dict[str, str], attempts: list[dict]) -> dict:
        for name, source in trees.items():
            self.write(f"trees/t-1/{name}/bank.py", source)
        self.write("cases.json", json.dumps([made_up_replay.engine_case("t-1", attempts)]))
        self.write("replies.json", json.dumps({kind: [json.dumps(reply) for reply in texts]
                                               for kind, texts in made_up_replay.REPLIES.items()}))
        status, report = made_up_replay.run(
            "replay-cases", "--cases", self.root / "cases.json", "--tasks", "t-1", "--trees", self.root / "trees",
            "--out", self.root / "out", "--cap-usd", 1, "--runner", "local", "--replies", self.root / "replies.json",
            "--timeout", 120, "--max-edits", 20,
        )
        self.assertEqual((status, report["state"]), (0, "Replayed"))
        return report

    def test_the_sealed_tests_judge_every_tree_and_whether_it_has_the_agreed_shape_is_its_own_field(self):
        # The merged change adds `audit_of`, which no sealed test calls: an attempt without it is still judged by the
        # tests, and only its shape field says it lacks the agreed shape.
        gold = made_up_replay.GOLD + "\n\ndef audit_of(amount):\n    return amount\n"
        report = self.replay({
            "base": made_up_replay.BASE, "gold": gold, "attempts/has-it": gold,
            "attempts/lacks-a-name": made_up_replay.GOLD, "attempts/lacks-and-lazy": made_up_replay.LAZY,
            "attempts/other-signature": gold.replace("def transfer(amount):", "def transfer(amount, fee):"),
        }, [made_up_replay.graded("has-it", "Passed"), made_up_replay.graded("lacks-a-name", "Failed"),
            made_up_replay.graded("lacks-and-lazy", "Failed"), made_up_replay.graded("other-signature", "Failed")])

        (case,) = report["cases"]
        self.assertEqual(case["shape"], {
            "proposed": [{"name": "bank.audit_of", "kind": "function", "signature": "(amount)", "change": "New"},
                         {"name": "bank.transfer", "kind": "function", "signature": "(amount)", "change": "New"}],
            "state": "Offered", "faults": [], "agreed": "Agreed",
        })
        self.assertEqual([(tree["attempt"] or tree["tree"], tree["verdict"], tree["shape"]) for tree in case["trees"]], [
            ("base", "Failed", "NotChecked"), ("gold", "Passed", "Has"), ("has-it", "Passed", "Has"),
            ("lacks-a-name", "Passed", "Lacks"), ("lacks-and-lazy", "Failed", "Lacks"),
            ("other-signature", "Failed", "Lacks"),
        ])
        self.assertEqual({tree["attempt"]: [(item["name"], item["difference"]) for item in tree["shape_missing"]]
                          for tree in case["trees"] if tree["shape"] == "Lacks"}, {
            "lacks-a-name": [("bank.audit_of", "Missing")], "lacks-and-lazy": [("bank.audit_of", "Missing")],
            "other-signature": [("bank.transfer", "SignatureDiffers")],
        })
        self.assertTrue(all(item["detail"] for tree in case["trees"] for item in tree.get("shape_missing", [])))
        self.assertEqual([tree for tree in case["trees"] if "shape_missing" in tree and tree["shape"] != "Lacks"], [])
        outcomes = {test["test"].split("::")[1]: test["outcomes"] for test in case["tests"]}
        self.assertEqual(outcomes["test_negative"], {
            "base": "Failed", "gold": "Passed", "has-it": "Passed", "lacks-a-name": "Passed",
            "lacks-and-lazy": "Failed", "other-signature": "Failed",
        })
        # `other-signature` fails only with `transfer() missing 1 required positional argument: 'fee'`.
        self.assertEqual(report["totals"]["attempts"], {"total": 4, "table": [
            {"engine_grade": "Failed", "sealed": "Failed", "attempts": 2, "lacking_shape": 2,
             "failed_only_at_the_shape": 1},
            {"engine_grade": "Failed", "sealed": "Passed", "attempts": 1, "lacking_shape": 1,
             "failed_only_at_the_shape": 0},
            {"engine_grade": "Passed", "sealed": "Passed", "attempts": 1, "lacking_shape": 0,
             "failed_only_at_the_shape": 0},
        ]})

    def test_an_attempt_that_fails_only_where_a_test_calls_a_missing_name_is_counted_apart(self):
        # #403 review: an attempt without `transfer` fails every test that calls it with an AttributeError naming it;
        # that is the missing name, not a judgement of behaviour, so it is not agreement with the team's Failed.
        gold = made_up_replay.GOLD + "\n\ndef audit_of(amount):\n    return amount\n"
        report = self.replay({
            "base": made_up_replay.BASE, "gold": gold, "attempts/no-transfer": made_up_replay.BASE + "\n\ndef audit_of(amount):\n    return amount\n",
            "attempts/lacks-and-lazy": made_up_replay.LAZY, "attempts/lacks-a-name": made_up_replay.GOLD,
            "attempts/has-it": gold,
        }, [made_up_replay.graded("no-transfer", "Failed"), made_up_replay.graded("lacks-and-lazy", "Failed"),
            made_up_replay.graded("lacks-a-name", "Failed"), made_up_replay.graded("has-it", "Passed")])

        (case,) = report["cases"]
        self.assertEqual([(tree["attempt"] or tree["tree"], tree["verdict"], tree["shape"], tree.get("shape_failures"))
                          for tree in case["trees"]], [
            ("base", "Failed", "NotChecked", None), ("gold", "Passed", "Has", None),
            ("no-transfer", "Failed", "Lacks", "FailedOnlyAtTheShape"),
            ("lacks-and-lazy", "Failed", "Lacks", "FailedElsewhere"),
            ("lacks-a-name", "Passed", "Lacks", "NoSealedFailure"),
            ("has-it", "Passed", "Has", None),
        ])
        self.assertEqual(report["totals"]["attempts"]["table"], [
            {"engine_grade": "Failed", "sealed": "Failed", "attempts": 2, "lacking_shape": 2,
             "failed_only_at_the_shape": 1},
            {"engine_grade": "Failed", "sealed": "Passed", "attempts": 1, "lacking_shape": 1,
             "failed_only_at_the_shape": 0},
            {"engine_grade": "Passed", "sealed": "Passed", "attempts": 1, "lacking_shape": 0,
             "failed_only_at_the_shape": 0},
        ])

    def test_with_no_agreed_shape_no_tree_is_checked_for_one(self):
        # The base code already has `transfer(amount)`, so the merged change adds or changes no outside name.
        report = self.replay({
            "base": made_up_replay.BASE + "\ndef transfer(amount):\n    return 0\n", "gold": made_up_replay.GOLD,
            "attempts/attempt-1": made_up_replay.LAZY,
        }, [made_up_replay.graded("attempt-1", "Failed")])

        (case,) = report["cases"]
        self.assertEqual((case["shape"]["state"], case["shape"]["agreed"]), ("NothingProposed", "NotProposed"))
        self.assertEqual([(tree["attempt"] or tree["tree"], tree["verdict"], tree["shape"]) for tree in case["trees"]], [
            ("base", "Failed", "NotChecked"), ("gold", "Passed", "NotChecked"), ("attempt-1", "Failed", "NotChecked"),
        ])
        self.assertEqual(report["totals"]["attempts"]["table"],
                         [{"engine_grade": "Failed", "sealed": "Failed", "attempts": 1, "lacking_shape": 0,
                           "failed_only_at_the_shape": 0}])

    def test_a_record_that_gave_a_tree_no_test_for_its_shape_is_not_read_back(self):
        # The fourth pilot's records (`experiments/auditor-replay-30/out`) hold AgreedShapeMissing as a verdict.
        trees = {"base": made_up_replay.BASE, "gold": made_up_replay.GOLD, "attempts/attempt-1": made_up_replay.LAZY}
        self.replay(trees, [made_up_replay.graded("attempt-1", "Failed")])
        written = self.root / "out" / "t-1" / "case.json"
        record = json.loads(written.read_text())
        record["trees"][2]["verdict"] = "AgreedShapeMissing"
        written.write_text(json.dumps(record))

        printed = io.StringIO()
        with contextlib.redirect_stderr(printed), self.assertRaises(SystemExit) as stopped:
            cli.main([str(argument) for argument in (
                "replay-cases", "--cases", self.root / "cases.json", "--tasks", "t-1", "--trees", self.root / "trees",
                "--out", self.root / "out", "--cap-usd", 1, "--runner", "local", "--replies", self.root / "replies.json",
            )])
        self.assertEqual(stopped.exception.code, 2)
        self.assertIn("no TreeVerdict", printed.getvalue())


FUNCTION = ShapeEntry("pkg.util.transfer", ShapeKind.Function, "(amount)", ShapeChange.New)
METHOD = ShapeEntry("pkg.util.Account.close", ShapeKind.Method, "(self)", ShapeChange.New)
CLASS = ShapeEntry("pkg.util.Ledger", ShapeKind.Class, "(name)", ShapeChange.New)
STRIP = ShapeEntry("pkg.text.strip", ShapeKind.Function, "(text)", ShapeChange.New)


def failed_with(*raised: str) -> Verdict:
    """A Failed verdict whose tests `test_0`, `test_1`... each end in pytest's output with one of `raised`."""
    tracebacks = "".join(f"______ test_{at} ______\n\n    def test_{at}():\n>       call()\nE       {line}\n\n"
                         for at, line in enumerate(raised))
    return Verdict(VerdictState.Failed, (), {f"tests/test_x.py::test_{at}": TestOutcome.Failed for at in range(len(raised))},
                   "=== FAILURES ===\n" + tracebacks + "=== short test summary info ===\n")


def missing(entry: ShapeEntry, kind: DifferenceKind = DifferenceKind.Missing) -> ShapeDifference:
    return ShapeDifference(entry.name, kind, "made up")


class FailuresAtTheShape(unittest.TestCase):
    """#403 second review: a failure counts as at the shape only when its error names the whole agreed name."""

    def judged(self, verdict: Verdict, *differences: ShapeDifference) -> str:
        return cases._shape_failures(verdict, differences, (FUNCTION, METHOD, CLASS, STRIP))

    def test_an_import_or_attribute_error_counts_only_for_the_missing_name_in_its_own_module(self):
        at_the_shape = {
            "ImportError: cannot import name 'transfer' from 'pkg.util' (/work/src/pkg/util.py)": missing(FUNCTION),
            "AttributeError: module 'pkg.util' has no attribute 'transfer'": missing(FUNCTION),
            "AttributeError: type object 'Account' has no attribute 'close'": missing(METHOD),
            "ImportError: cannot import name 'Ledger' from 'pkg.util' (unknown location)": missing(CLASS),
            "AttributeError: 'Account' object has no attribute 'close'": missing(METHOD),
            "ModuleNotFoundError: No module named 'pkg.util'": missing(FUNCTION),
            "ModuleNotFoundError: No module named 'pkg.util'; 'pkg' is not a package": missing(CLASS),
        }
        for line, difference in at_the_shape.items():
            with self.subTest(line=line):
                self.assertEqual(self.judged(failed_with(line), difference), "FailedOnlyAtTheShape")
        elsewhere = {
            "AttributeError: 'NoneType' object has no attribute 'strip'": missing(STRIP),
            "AttributeError: 'NoneType' object has no attribute 'close'": missing(METHOD),
            "AttributeError: 'Ledger' object has no attribute 'close'": missing(METHOD),
            "AttributeError: 'MyAccount' object has no attribute 'close'": missing(METHOD),
            "AttributeError: 'Account' object has no attribute 'transfer'": missing(FUNCTION),
            "ModuleNotFoundError: No module named 'pkg'": missing(FUNCTION),
            "ModuleNotFoundError: No module named 'pkg.util.extra'": missing(FUNCTION),
            "ModuleNotFoundError: No module named 'pkg.text'": missing(FUNCTION),
            "ImportError: cannot import name 'transfer' from 'pkg.other'": missing(FUNCTION),
            "AttributeError: module 'pkg.text' has no attribute 'transfer'": missing(FUNCTION),
            "NameError: name 'transfer' is not defined": missing(FUNCTION),
            "ImportError: cannot import name 'transfer_all' from 'pkg.util'": missing(FUNCTION),
            "ValueError: 'transfer' is refused": missing(FUNCTION),
        }
        for line, difference in elsewhere.items():
            with self.subTest(line=line):
                self.assertEqual(self.judged(failed_with(line), difference), "FailedElsewhere")

    def test_a_type_error_at_a_name_whose_signature_differs_counts_as_at_the_shape(self):
        at_the_shape = {
            "TypeError: transfer() takes 1 positional argument but 2 were given": FUNCTION,
            "TypeError: transfer() got an unexpected keyword argument 'fee'": FUNCTION,
            "TypeError: transfer() missing 1 required positional argument: 'fee'": FUNCTION,
            "TypeError: Account.close() takes 1 positional argument but 2 were given": METHOD,
            "TypeError: Ledger.__init__() missing 1 required positional argument: 'name'": CLASS,
        }
        for line, entry in at_the_shape.items():
            with self.subTest(line=line):
                self.assertEqual(self.judged(failed_with(line), missing(entry, DifferenceKind.SignatureDiffers)),
                                 "FailedOnlyAtTheShape")
        elsewhere = {
            "TypeError: transfer() takes 1 positional argument but 2 were given": missing(FUNCTION),
            "TypeError: other() takes 1 positional argument but 2 were given":
                missing(FUNCTION, DifferenceKind.SignatureDiffers),
            "TypeError: unsupported operand type(s) for +: 'int' and 'str'":
                missing(FUNCTION, DifferenceKind.SignatureDiffers),
        }
        for line, difference in elsewhere.items():
            with self.subTest(line=line):
                self.assertEqual(self.judged(failed_with(line), difference), "FailedElsewhere")

    def test_every_failed_test_must_be_at_the_shape_and_shown(self):
        at_the_shape = "AttributeError: module 'pkg.util' has no attribute 'transfer'"
        self.assertEqual(self.judged(failed_with(at_the_shape, "assert 0 == 5"), missing(FUNCTION)), "FailedElsewhere")
        hidden = failed_with(at_the_shape)
        hidden.outcomes["tests/test_x.py::test_9"] = TestOutcome.Errored
        self.assertEqual(self.judged(hidden, missing(FUNCTION)), "NotTold")
        self.assertEqual(self.judged(Verdict(VerdictState.Passed, (), {}), missing(FUNCTION)), "NoSealedFailure")


if __name__ == "__main__":
    unittest.main()
