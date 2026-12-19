"""The agreed shape of a change (decision 206 B4, decision 214, issue #352 section 7): the proposal checked against the
base code, the question to the person, the writer held to the shape, and the judge's check before any test runs.
Made-up repos in temporary folders and prepared replies in place of the model; nothing here is a result."""

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from blamingo_auditor import certificate, cli, sealedvault
from blamingo_auditor.questions import QuestionKind
from blamingo_auditor.shape import (
    AGREE, NO_ANSWER, DifferenceKind, NoNeighbour, ProposalNotTheForm, ShapeChange, ShapeEntry, ShapeFaultKind,
    ShapeKind, check_change, check_proposal, nearest_neighbour, parse_proposal, proposal_from_change, shape_question,
)
from blamingo_auditor.testwriter import Basis, WriterAnswer, requirements_writing_prompt
from tests import test_cases as made_up_replay
from tests import test_jobs as made_up_jobs

BANK = '''\
class Account:
    def withdraw(self, amount):
        return amount


def deposit_amount(account, amount):
    return amount


def balance(account):
    return 0
'''
VAULT_KEY = "BLAMINGO_TEST_SHAPE_VAULT_KEY"
SIGNING_KEY = "BLAMINGO_TEST_SHAPE_SIGNING_KEY"


def entry(name: str, signature: str, change: ShapeChange = ShapeChange.New, kind: ShapeKind = ShapeKind.Function) -> ShapeEntry:
    return ShapeEntry(name, kind, signature, change)


def as_json(*entries: ShapeEntry) -> str:
    return json.dumps([{"name": item.name, "kind": item.kind.value, "signature": item.signature,
                        "change": item.change.value} for item in entries])


class Folder(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)

    def write(self, relative: str, text: str) -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path


class ProposalAgainstTheBaseCode(Folder):
    def setUp(self):
        super().setUp()
        self.write("base/bank.py", BANK)
        self.base = self.root / "base"

    def test_each_fault_of_a_proposal_is_named_by_its_kind_and_name_and_a_sound_entry_has_none(self):
        proposal = parse_proposal(as_json(
            entry("bank.close_account", "(account)", ShapeChange.Changed),
            entry("bank.balance", "(account)"),
            entry("bank.transfer", "(amount"),
            entry("bank.MoveMoney", "(amount)"),
            entry("bank.ledger_entry", "(self, text)", kind=ShapeKind.Class),
            entry("bank.transfer_all", "(source, target, amount: int) -> int"),
            entry("bank.Account.withdraw", "(self, amount, note=None)", ShapeChange.Changed, ShapeKind.Method),
            entry("bank.transfer_all", "(source, target)"),
            entry("bank.Account", "()", kind=ShapeKind.Class),
        ))
        faults = check_proposal(proposal, self.base, ["bank.py"])
        self.assertEqual(sorted((fault.kind, fault.name) for fault in faults), sorted([
            (ShapeFaultKind.ChangedNotAtBase, "bank.close_account"),
            (ShapeFaultKind.NewAlreadyAtBase, "bank.balance"),
            (ShapeFaultKind.SignatureDoesNotParse, "bank.transfer"),
            (ShapeFaultKind.NotTheNamingHabit, "bank.MoveMoney"),
            (ShapeFaultKind.NotTheNamingHabit, "bank.ledger_entry"),
            (ShapeFaultKind.NameGivenTwice, "bank.transfer_all"),
            (ShapeFaultKind.NewAlreadyAtBase, "bank.Account"),
        ]))
        self.assertTrue(all(fault.detail for fault in faults))

        self.assertEqual(check_proposal((), self.base, ["bank.py"]), ())
        too_many = [entry(f"bank.move_{number}", "(amount)") for number in range(21)]
        self.assertIn(ShapeFaultKind.TooManyEntries, {fault.kind for fault in check_proposal(too_many, self.base, ["bank.py"])})
        too_long = [entry("bank.move", "(" + ", ".join(f"a{number}" for number in range(80)) + ")")]
        self.assertIn(ShapeFaultKind.SignatureTooLong, {fault.kind for fault in check_proposal(too_long, self.base, ["bank.py"])})

        for text in ("not json", json.dumps({"name": "bank.move"}),
                     json.dumps([{"name": "bank.move", "kind": "func", "signature": "()", "change": "New"}]),
                     json.dumps([{"name": "bank.move", "kind": "function", "signature": "()", "change": "New", "more": 1}]),
                     as_json(entry("../vault/bank.move", "()")), as_json(entry("bank.mové", "()")),
                     as_json(entry("bank." + "m" * 200, "()")), as_json(entry("move", "()")),
                     as_json(entry("bank.withdraw", "(self)", kind=ShapeKind.Method))):
            with self.subTest(text=text), self.assertRaises(ProposalNotTheForm):
                parse_proposal(text)

    def test_the_question_lists_each_entry_beside_its_nearest_neighbour_in_the_same_module(self):
        deposit_all = entry("bank.deposit_all", "(account, amounts: list[int]) -> int")
        self.assertEqual(nearest_neighbour(deposit_all, self.base), "bank.deposit_amount")
        self.assertEqual(nearest_neighbour(entry("ledger.write_line", "(text)"), self.base), NoNeighbour.ModuleNotAtBase)

        question = shape_question([deposit_all], self.base)
        self.assertEqual(question.kind, QuestionKind.Shape)
        self.assertEqual(question.question.choices, (AGREE, NO_ANSWER))
        for shown in ("bank.deposit_all", "(account, amounts: list[int]) -> int", "bank.deposit_amount"):
            self.assertIn(shown, question.question.topic)


class TheJudgesCheck(Folder):
    AGREED = (
        entry("bank.transfer", "(amount: int, fee: int = 0) -> int"),
        entry("bank.Account.close", "(self) -> None", kind=ShapeKind.Method),
        entry("bank.Ledger", "(self, name: str)", kind=ShapeKind.Class),
    )

    def test_a_change_meets_the_agreed_shape_by_names_kinds_defaults_present_and_annotations_as_written(self):
        self.write("met/bank.py", (
            "class Account:\n    def close(self) -> None:\n        pass\n\n\n"
            "class Ledger:\n    def __init__(self, name: str):\n        self.name = name\n\n\n"
            "@audited\ndef transfer(amount: int, fee: int = 5) -> int:\n    return amount - fee\n"
        ))
        self.assertEqual(check_change(self.AGREED, self.root / "met"), ())

        def differences(tree: str) -> list[tuple[str, DifferenceKind]]:
            found = check_change(self.AGREED, self.root / tree)
            self.assertTrue(all(difference.detail for difference in found))
            return [(difference.name, difference.kind) for difference in found]

        self.write("missed/bank.py", (
            "def transfer(amount: int, fee: int = 0) -> int:\n    return amount - fee\n\n\n"
            "class Account:\n    def close(this) -> None:\n        pass\n\n\n"
            "def Ledger(name: str):\n    return name\n\n\n"
            "def transfer(amount: int, *fee: int) -> int:\n    return amount\n"
        ))
        self.assertEqual(differences("missed"), [
            ("bank.transfer", DifferenceKind.SignatureDiffers), ("bank.Account.close", DifferenceKind.SignatureDiffers),
            ("bank.Ledger", DifferenceKind.KindDiffers),
        ])

        self.write("bare/bank.py", "class Account:\n    def close(self):\n        pass\n")
        self.assertEqual(differences("bare"), [
            ("bank.transfer", DifferenceKind.Missing), ("bank.Account.close", DifferenceKind.SignatureDiffers),
            ("bank.Ledger", DifferenceKind.Missing),
        ])

    def test_the_proposal_read_from_a_merged_change_names_a_changed_signature_and_a_new_name_only(self):
        base_view = (
            "from pathlib import Path\n\n\n"
            "def create_session_view(package: Path, temp_path: Path, trust_root: Path | None = None) -> Path:\n"
            "    return package\n\n\n"
            "def _helper(path):\n    return path\n\n\n"
            "def unchanged(path: Path) -> Path:\n    return path\n"
        )
        gold_view = (
            "from pathlib import Path\n\n\n"
            "def create_session_view(package: Path, temp_path: Path, trust_root: Path, work_dir: Path) -> Path:\n"
            "    return package\n\n\n"
            "def _helper(path, mode):\n    return path\n\n\n"
            "def unchanged(path: Path) -> Path:\n    return path.resolve()\n\n\n"
            "def repair_staging(path: Path) -> None:\n    return None\n"
        )
        for tree, view in (("base", base_view), ("gold", gold_view)):
            self.write(f"{tree}/src/tox/__init__.py", "")
            self.write(f"{tree}/src/tox/util/__init__.py", "")
            self.write(f"{tree}/src/tox/util/file_view.py", view)
        self.write("gold/tests/test_file_view.py", "def test_view():\n    assert True\n")

        proposal = proposal_from_change(self.root / "base", self.root / "gold")
        self.assertEqual([(item.name, item.kind, item.change) for item in proposal], [
            ("tox.util.file_view.create_session_view", ShapeKind.Function, ShapeChange.Changed),
            ("tox.util.file_view.repair_staging", ShapeKind.Function, ShapeChange.New),
        ])
        self.assertIn("work_dir: Path", proposal[0].signature)
        self.assertEqual(check_proposal(proposal, self.root / "base", ["src/tox/util/file_view.py"]), ())

    def test_the_writer_is_told_to_call_each_agreed_name_with_its_agreed_signature(self):
        answers = [WriterAnswer("R1", "A transfer returns the amount moved.", Basis.Stated)]
        plain = requirements_writing_prompt("Add transfers.", answers, "notes")
        held = requirements_writing_prompt("Add transfers.", answers, "notes", agreed_shape=self.AGREED)
        for item in self.AGREED:
            line = f"{item.kind.value} {item.name}{item.signature}"
            self.assertIn(line, held)
            self.assertNotIn(line, plain)
        self.assertTrue(held.startswith(plain[:200]))


class ShapeThroughTheJobs(Folder):
    """The three jobs through the command line, as the vault's CI runs them, with `--runner local`."""

    def setUp(self):
        super().setUp()
        self.write("base/bank.py", made_up_jobs.BASE)
        self.write("good/bank.py", made_up_jobs.GOOD)
        self.write("good.patch", "+++ b/bank.py\n")
        self.write("wide/bank.py", made_up_jobs.GOOD.replace("def transfer(amount):", "def transfer(amount, fee):"))
        self.write("wide.patch", "+++ b/bank.py\n")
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

    def job(self, name: str, *arguments: object) -> tuple[int, dict]:
        self.runs += 1
        out = self.root / "open" / f"{self.runs}-{name}.json"
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(io.StringIO()):
            status = cli.main([name, *(str(argument) for argument in arguments), "--out", str(out)])
        return status, json.loads(printed.getvalue())

    def start(self, task: str, proposal: str) -> dict:
        shape_file = self.write(f"{task}.shape.json", proposal)
        status, started = self.job(
            "job-start", "--task", task, "--ticket", self.root / "ticket.txt", "--repo", "made/up",
            "--base-workspace", self.root / "base", "--vault", self.root / "vault",
            "--public-key", self.root / "vault.public.pem", "--cap-usd", 0,
            "--replies", self.root / "start.replies.json", "--shape", shape_file,
        )
        self.assertEqual((status, started["state"]), (0, "ReadyForAnswers"), started)
        return started

    def seal(self, task: str, *answers: dict) -> dict:
        answers_file = self.write(f"{task}.answers.json", json.dumps({"answered_by": "made-up-person", "answers": [
            {"question": "q1", "choice": "q1c2"}, {"question": "q2", "no_answer": True}, *answers,
        ]}))
        status, sealed = self.job(
            "job-seal", "--task", task, "--answers", answers_file, "--base-workspace", self.root / "base",
            "--vault", self.root / "vault", "--public-key", self.root / "vault.public.pem", "--private-key-env", VAULT_KEY,
            "--at", "2026-12-03T10:00:00Z", "--cap-usd", 0, "--replies", self.root / "seal.replies.json",
            "--runner", "local", "--timeout", 120,
        )
        self.assertEqual((status, sealed["state"]), (0, "Sealed"), sealed)
        self.assertEqual([behaviour["name"] for behaviour in sealed["behaviours"]], ["R1", "R2", "R3", "Q1"])
        self.assertEqual([question["id"] for question in sealed["unanswered"]], ["q2"])
        return sealed

    def judge(self, task: str, change: str) -> tuple[int, dict]:
        return self.job(
            "job-judge", "--task", task, "--workspace", self.root / change, "--base-workspace", self.root / "base",
            "--repo", "made/up", "--base", "made-up-base", "--head", f"made-up-{change}",
            "--change", self.root / f"{change}.patch", "--agent", "made-up-agent", "--model", "made-up-model",
            "--vault", self.root / "vault", "--private-key-env", VAULT_KEY, "--signing-key-env", SIGNING_KEY,
            "--max-attempts", 3, "--at", "2026-12-03T11:00:00Z", "--runner", "local", "--timeout", 120,
        )

    def test_a_sound_proposal_is_one_more_question_and_a_faulty_one_is_named_and_not_offered(self):
        offered = self.start("T-1", as_json(entry("bank.transfer", "(amount)")))
        self.assertEqual([question["kind"] for question in offered["questions"]], ["Example", "ReadingsDiffer", "Shape"])
        shape = offered["questions"][2]
        self.assertEqual((shape["id"], [choice["text"] for choice in shape["choices"]]), ("q3", [AGREE, NO_ANSWER]))
        self.assertIn("bank.transfer", shape["topic"])
        self.assertEqual((offered["shape_state"], offered["shape_faults"]), ("Offered", []))

        faulty = self.start("T-2", as_json(entry("bank.transfer", "(amount)", ShapeChange.Changed)))
        self.assertEqual(faulty["shape_state"], "HasFaults")
        self.assertEqual([(fault["fault"], fault["name"]) for fault in faulty["shape_faults"]],
                         [("ChangedNotAtBase", "bank.transfer")])
        self.assertNotIn("Shape", [question["kind"] for question in faulty["questions"]])

        not_the_form = self.start("T-3", as_json(entry("../vault/bank.transfer", "(amount)")))
        self.assertEqual([fault["fault"] for fault in not_the_form["shape_faults"]], ["NotTheForm"])

        declined = self.seal("T-1", {"question": "q3", "choice": "q3c2"})
        self.assertEqual((declined["shape_state"], declined["agreed_shape"], declined["shape_faults"]),
                         ("NotAgreed", [], []))
        self.assertEqual(sealedvault.open(self.root / "vault", declined["suite_sha256"], self.private).agreed_shape, ())
        shown_again = self.seal("T-2")
        self.assertEqual((shown_again["shape_state"], shown_again["shape_faults"]),
                         ("NotProposed", faulty["shape_faults"]))

    def test_an_agreed_shape_is_sealed_and_a_change_without_it_is_told_so_before_any_test_runs_or_attempt_counts(self):
        agreed = entry("bank.transfer", "(amount)")
        self.start("T-4", as_json(agreed))
        sealed = self.seal("T-4", {"question": "q3", "choice": "q3c1"})
        self.assertEqual((sealed["shape_state"], sealed["agreed_shape"], sealed["shape_faults"]),
                         ("Agreed", json.loads(as_json(agreed)), []))
        self.assertEqual(sealedvault.open(self.root / "vault", sealed["suite_sha256"], self.private).agreed_shape, (agreed,))

        status, missing = self.judge("T-4", "wide")
        self.assertEqual((status, missing["state"]), (1, "AgreedShapeMissing"))
        self.assertEqual([(item["name"], item["difference"]) for item in missing["shape_missing"]],
                         [("bank.transfer", "SignatureDiffers")])
        self.assertTrue(missing["shape_missing"][0]["detail"])
        self.assertEqual((missing["attempts_used"], missing["attempts_left"]), (0, 3))
        for withheld in ("certificate", "verdict", "feedback", "failed_behaviours", "skipped_behaviours"):
            self.assertNotIn(withheld, missing)

        status, passed = self.judge("T-4", "good")
        self.assertEqual((status, passed["state"], passed["attempts_used"], passed["skipped_behaviours"]),
                         (0, "Passed", 1, []))


class ShapeInTheReplay(Folder):
    def test_the_replay_reads_the_proposal_from_the_merged_change_agrees_to_it_and_holds_every_tree_to_it(self):
        for name, source in (("base", made_up_replay.BASE), ("gold", made_up_replay.GOLD),
                             ("attempts/attempt-1", made_up_replay.GOLD),
                             ("attempts/attempt-2", made_up_replay.GOLD.replace("def transfer(amount):",
                                                                               "def transfer(amount, fee):"))):
            self.write(f"trees/t-1/{name}/bank.py", source)
        attempts = [made_up_replay.graded("attempt-1", "Passed"), made_up_replay.graded("attempt-2", "Passed")]
        self.write("cases.json", json.dumps([made_up_replay.engine_case("t-1", attempts)]))
        self.write("replies.json", json.dumps({kind: [json.dumps(reply) for reply in texts]
                                               for kind, texts in made_up_replay.REPLIES.items()}))
        status, report = made_up_replay.run(
            "replay-cases", "--cases", self.root / "cases.json", "--tasks", "t-1", "--trees", self.root / "trees",
            "--out", self.root / "out", "--cap-usd", 1, "--runner", "local", "--replies", self.root / "replies.json",
            "--timeout", 120, "--max-edits", 20,
        )
        self.assertEqual((status, report["state"]), (0, "Replayed"))
        (case,) = report["cases"]
        self.assertEqual(case["shape"], {
            "proposed": [{"name": "bank.transfer", "kind": "function", "signature": "(amount)", "change": "New"}],
            "state": "Offered", "faults": [], "agreed": "Agreed",
        })
        self.assertEqual([(tree["tree"], tree["attempt"], tree["verdict"]) for tree in case["trees"]], [
            ("base", "", "Failed"), ("gold", "", "Passed"), ("attempt", "attempt-1", "Passed"),
            ("attempt", "attempt-2", "Failed"),
        ])
        calls = [json.loads(line) for line in (self.root / "out" / "t-1" / "calls.jsonl").read_text().splitlines()]
        self.assertEqual(len(calls), made_up_replay.CALLS_OF_ONE_CASE)
        (writing,) = [call for call in calls if call["call"] == "writing"]
        self.assertIn("function bank.transfer(amount)", writing["prompt"])


if __name__ == "__main__":
    unittest.main()
