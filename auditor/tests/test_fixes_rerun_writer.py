"""Three faults the fixes rerun's reading found in what the writer is given (issues #521, #522 and #524,
`experiments/auditor-fixes-rerun-2026-12-08/reading-sample.md`). The texts of conan 20208 and zarr-python 4316 are
copied from that run's records; the tickets, base workspaces and suites are made up, and nothing here is a result.
"""

import json
import tempfile
import unittest
from pathlib import Path

from blamingo_auditor.cases import ReplayCalls, ReplayCase, TicketSource, replay
from blamingo_auditor.model import Spend
from blamingo_auditor.pipeline import ModelCalls, OverruledAssumption, code_names, overruled_assumptions, write_suite
from blamingo_auditor.questions import Question
from blamingo_auditor.runner import LocalRunner
from blamingo_auditor.standin import Answer, HumanText, HumanTextKind, Said
from blamingo_auditor.testwriter import (
    ANSWER_WINS_RULE, REQUIREMENT_RULES, Basis, WriterAnswer, limit_rule, limited_answers, listed_files_call,
    requirements_writing_prompt,
)
from blamingo_auditor.ticketread import requirements_prompt


def agreed(topic: str, choice: str) -> Question:
    return Question(topic, (choice,), {choice: ("reader-1", "reader-2", "reader-3")}, ())


R1_20208 = (
    "`conan lock upgrade-config --update-config-requires 'whatever/*' conanfile.py` fails on parsing the conanfile.py"
)
CHANGELOG_20208 = (
    "Changelog: Fix: Make `conan lock upgrade-config`'s `path` argument point to a `conanconfig.yml` file, not a "
    "`conanfile.py`."
)
RECIPE_PATH = agreed(
    "Path argument pointing to a recipe file (conanfile.py or conanfile.txt)",
    "Do not parse the recipe as YAML. Look for conanconfig.yml in the same folder as the recipe file.",
)
BOTH_RECIPES = agreed(
    "Folder containing both conanfile.py and conanfile.txt",
    "Keep the existing 'Ambiguous command' error from recipe path resolution.",
)
MISSING_CONFIG = agreed(
    "conanconfig.yml missing next to the given path",
    'Fail with a clear error, such as "conanconfig.yml not found at <abs path>".',
)
YAML_FILE = agreed(
    "Path argument pointing directly to a .yml/.yaml file", "Treat that file as the conanconfig file and load it.",
)
TOOL_REQUIRES = agreed(
    "Only --tool-requires given, without --requires or path", "Fail with a clear error instead of crashing.",
)
ASSUMPTIONS_20208 = (RECIPE_PATH, BOTH_RECIPES, MISSING_CONFIG, YAML_FILE, TOOL_REQUIRES)


class CodeNamesTest(unittest.TestCase):
    def test_a_file_a_dotted_name_an_identifier_a_path_and_an_option_are_names(self):
        self.assertEqual(
            code_names("Call `np.array` with fill_value=None on path/to/conanfile.py, then --update-config-requires."),
            {"np.array", "fill_value", "path/to/conanfile.py", "--update-config-requires"},
        )

    def test_words_abbreviations_versions_and_hyphenated_words_are_not(self):
        self.assertEqual(code_names("The upgrade-config command, e.g. on conan 2.30.0, i.e. today, etc."), set())

    def test_names_are_compared_in_lower_case_and_without_a_sentence_s_full_stop(self):
        self.assertEqual(code_names("Read Conanfile.PY."), {"conanfile.py"})


class AnAnswerOverrulesAnAssumptionTest(unittest.TestCase):
    """Issue #521, conan 20208: the people changed R1, and an assumption on its case still bound the writer."""

    def test_an_assumption_whose_topic_names_what_the_settled_point_and_the_peoples_words_both_name_is_overruled(self):
        found = overruled_assumptions(ASSUMPTIONS_20208, [(R1_20208, CHANGELOG_20208)])

        self.assertEqual(found, (
            OverruledAssumption(RECIPE_PATH, R1_20208, "conanfile.py"),
            OverruledAssumption(BOTH_RECIPES, R1_20208, "conanfile.py"),
        ))

    def test_a_name_held_by_only_two_of_the_three_texts_overrules_nothing(self):
        self.assertEqual(overruled_assumptions(ASSUMPTIONS_20208, [(R1_20208, "Path handling was reworked.")]), ())
        self.assertEqual(overruled_assumptions(ASSUMPTIONS_20208, [("The command crashes.", CHANGELOG_20208)]), ())
        self.assertEqual(overruled_assumptions([MISSING_CONFIG], [(R1_20208, CHANGELOG_20208)]), ())

    def test_only_the_assumptions_topic_counts_not_the_readers_choice(self):
        in_the_choice_only = agreed("Conanfile required in the given folder", "Do not require a conanfile.py.")
        self.assertEqual(overruled_assumptions([in_the_choice_only], [(R1_20208, CHANGELOG_20208)]), ())


ANSWERED = (
    WriterAnswer("R1", "Add transfer(amount) to bank.py.", Basis.Stated),
    WriterAnswer("Q1", 'Negative amounts The people of the change settled it. In their words: "Refunds."', Basis.Answered),
)


class AnAnswerWinsInThePromptTest(unittest.TestCase):
    def test_with_a_settled_answer_the_writer_is_told_an_answer_wins_after_the_assumptions(self):
        prompt = requirements_writing_prompt("Add transfers.", ANSWERED, "notes", assumptions=(MISSING_CONFIG,))

        self.assertIn(ANSWER_WINS_RULE, prompt)
        self.assertLess(prompt.index("conanconfig.yml missing next to the given path"), prompt.index(ANSWER_WINS_RULE))
        self.assertIn("the answer wins", ANSWER_WINS_RULE)

    def test_with_only_the_tickets_sentences_or_no_assumption_the_prompt_is_as_before(self):
        stated = ANSWERED[:1]
        for answers, assumptions in ((stated, (MISSING_CONFIG,)), (ANSWERED, ())):
            with self.subTest(answers=len(answers), assumptions=len(assumptions)):
                prompt = requirements_writing_prompt("Add transfers.", answers, "notes", assumptions=assumptions)
                self.assertNotIn(ANSWER_WINS_RULE, prompt)


TICKET_20208 = f"[bug] conan lock upgrade-config path argument parsing fail\n\n- {R1_20208}\n"
BASE_LOCK = "def upgrade_config(path):\n    raise ValueError('mapping values are not allowed here')\n"
SUITE_20208 = (
    'def test_conanfile_path_is_refused():\n    """A conanfile path is refused.\n\n    Checks the answer on: Q1\n'
    '    """\n    import lock\n    assert lock.upgrade_config("conanfile.py") == "refused"\n\n\n'
    'def test_module_loads():\n    """The module loads.\n\n    Checks the answer on: Q1\n'
    '    Guards existing behaviour.\n    """\n    import lock\n    assert lock.upgrade_config\n'
)


def reading(*questions: Question) -> dict:
    return {"decisions": [{"topic": question.topic, "choice": question.choices[0]} for question in questions]}


class TheReplayDropsAnOverruledAssumptionTest(unittest.TestCase):
    def test_the_writer_never_sees_an_overruled_assumption_and_the_record_names_it(self):
        replies = {
            "prepare": [{"outside_documents": [], "alternatives": [], "files": ["lock.py"]}],
            "requirements": [{"requirements": [{"sentence": R1_20208, "kind": "Requirement"}]}],
            "reading": [reading(RECIPE_PATH, MISSING_CONFIG)] * 3,
            "grouping": [{"groups": [
                {"positions": [{"decisions": ["d1", "d3", "d5"]}]}, {"positions": [{"decisions": ["d2", "d4", "d6"]}]},
            ]}],
            "writing": [{"files": [{"path": "tests/test_lock.py", "source": SUITE_20208}]}] * 2,
        }

        def call(kind: str):
            return lambda prompt: json.dumps(replies[kind].pop(0))

        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            for tree in ("base", "gold"):
                (root / "trees" / "t-1" / tree).mkdir(parents=True)
                (root / "trees" / "t-1" / tree / "lock.py").write_text(BASE_LOCK)
            case = ReplayCase(
                task_id="t-1", repo="made/up", status="Validated", ticket=TICKET_20208,
                ticket_source=TicketSource.Issue,
                written_by_people=(HumanText(HumanTextKind.PullRequest, "made-up-author", CHANGELOG_20208),),
                image_tag="made-up-image:t-1", attempts=(),
            )
            calls = ReplayCalls(
                model=ModelCalls(prepare=call("prepare"), requirements=call("requirements"), reading=call("reading"),
                                 grouping=call("grouping"), writing=listed_files_call(call("writing"))),
                stand_in=lambda prompt: json.dumps({"answers": []}), spend=Spend(),
                requirement_review=lambda prompt: json.dumps({"requirements": [
                    {"requirement": "r1", "fate": "Changed", "quote": CHANGELOG_20208},
                ]}),
            )
            replay([case], root / "trees", root / "out", calls, lambda case: LocalRunner(), timeout_s=120.0,
                   max_edits=20)

            record = json.loads((root / "out" / "t-1" / "case.json").read_text())
            logged = [json.loads(line) for line in (root / "out" / "t-1" / "calls.jsonl").read_text().splitlines()]

        writer = [entry["prompt"] for entry in logged if entry["call"] == "writing"][0]
        self.assertNotIn(RECIPE_PATH.topic, writer)
        self.assertIn(f"  - {MISSING_CONFIG.topic}: ", writer)
        self.assertIn(ANSWER_WINS_RULE, writer)
        self.assertEqual([item["topic"] for item in record["suite"]["assumptions"]],
                         [RECIPE_PATH.topic, MISSING_CONFIG.topic])
        self.assertEqual(record["suite"]["overruled_assumptions"], [{
            "topic": RECIPE_PATH.topic, "choices": list(RECIPE_PATH.choices), "point": R1_20208,
            "name": "conanfile.py",
        }])


class ASettledQuestionOverrulesNoAssumptionTest(unittest.TestCase):
    """Zarr-python 4288 of the fixes rerun, rebuilt at $0: the settled question "Explicit fill_value=None" shares
    `fill_value` with six assumptions about other cases, such as the default when data is a zarr Array, which the
    grouping had already put apart from it; dropping them would undo #507 on its own case."""

    def test_an_assumption_sharing_a_name_with_a_settled_question_still_reaches_the_writer(self):
        explicit_none = "Explicit fill_value=None"
        default = agreed("Default fill_value when data is a zarr Array", "Keep the source's fill_value.")
        replies = {
            "prepare": [{"outside_documents": [], "alternatives": [], "files": ["arrays.py"]}],
            "requirements": [{"requirements": [{"sentence": "Copy the fill_value of the source.", "kind": "Requirement"}]}],
            "reading": [
                {"decisions": [{"topic": explicit_none, "choice": "Keep the source's."},
                               {"topic": default.topic, "choice": default.choices[0]}]},
                *[{"decisions": [{"topic": explicit_none, "choice": "Use the dtype's default."},
                                 {"topic": default.topic, "choice": default.choices[0]}]}] * 2,
            ],
            "grouping": [{"groups": [
                {"positions": [{"decisions": ["d1"]}, {"decisions": ["d3", "d5"]}]},
                {"positions": [{"decisions": ["d2", "d4", "d6"]}]},
            ]}],
            "writing": [{"files": [{"path": "tests/test_arrays.py", "source": SUITE_20208}]}] * 2,
        }
        prompts: list[str] = []

        def call(kind: str):
            def ask(prompt: str) -> str:
                if kind == "writing":
                    prompts.append(prompt)
                return json.dumps(replies[kind].pop(0))

            return ask

        calls = ModelCalls(prepare=call("prepare"), requirements=call("requirements"), reading=call("reading"),
                           grouping=call("grouping"), writing=listed_files_call(call("writing")))
        quote = "An explicit `fill_value=None` now means the dtype's default, consistent with `create_array`."

        def stand_in(questions) -> list[Answer]:
            return [Answer(Said.AChoice, question.choices[1], quote, (HumanTextKind.PullRequest,))
                    for question in questions]

        with tempfile.TemporaryDirectory() as scratch:
            base = Path(scratch)
            (base / "arrays.py").write_text("def copy(fill_value=None):\n    return 0\n")
            result = write_suite("Copy the fill_value of the source.\n", "made/up", base, calls, stand_in,
                                 LocalRunner(), timeout_s=120.0)

        self.assertEqual(result.overruled_assumptions, ())
        self.assertIn(f"  - {default.topic}: ", prompts[0])
        self.assertIn(ANSWER_WINS_RULE, prompts[0])


class EveryFailingCallTest(unittest.TestCase):
    """Issue #522, conan 20208: the ticket shows two failing calls and only one got a requirement and a test."""

    def test_the_requirement_step_lists_each_failing_call_even_when_two_fail_the_same_way(self):
        prompt = requirements_prompt("Indexing fails\n```\nx[0, 1] = 2\n# ValueError: shape mismatch\n```")
        self.assertIn(
            "Two calls or inputs that differ are two failures, also when they fail the same way or one of them is a "
            "step to reproduce it: list one sentence or line for each.", prompt,
        )

    def test_the_writer_is_told_to_make_each_failing_call_not_only_the_one_an_answer_quotes(self):
        self.assertIn(
            "Where the ticket shows calls or commands that go wrong today, each of them is made as the ticket writes "
            "it by at least one test of new behaviour", REQUIREMENT_RULES,
        )
        self.assertIn("also when two of them fail the same way and an answer quotes only one", REQUIREMENT_RULES)


Q1_4316 = WriterAnswer(
    "Q1",
    "Value shape for selections with integer axes The people of the change settled it. In their words: \"The helper "
    "now ravels only when `value.shape` is `sel_shape` minus zero or more unit axes (`_drops_only_unit_axes`).\"",
    Basis.Answered,
)
R1_4316 = WriterAnswer(
    "R1", 'a.oindex[np.array([3, 1, 2]), 1, np.array([0, 2])] = np.arange(6, dtype="int32").reshape(3, 2)', Basis.Stated,
)


class BothSidesOfALimitTest(unittest.TestCase):
    """Issue #524, zarr-python 4316: the answer limits a reshape with "only when", and no test had a refused value."""

    def test_an_answer_or_a_sentence_that_limits_a_behaviour_is_found(self):
        limits = {
            "only when": Q1_4316,
            "unless": WriterAnswer("R2", "A transfer is refused unless the account is open.", Basis.Stated),
            "except": WriterAnswer("R3", "Every key is listed, except those that start with a dot.", Basis.Stated),
            "Only if": WriterAnswer("R4", "Only if strict is set does it raise.", Basis.Stated),
        }
        for why, answer in limits.items():
            with self.subTest(why):
                self.assertEqual(limited_answers([R1_4316, answer]), (answer.name,))

    def test_a_limit_word_in_code_in_a_readers_topic_or_inside_another_word_is_not_a_limit(self):
        not_limits = (
            WriterAnswer("R2", "Wrap it in `try: f() except ValueError: pass` as today.", Basis.Stated),
            WriterAnswer("Q2", 'Raise only when strict? The people of the change settled it. In their words: "It '
                               'raises."', Basis.Answered),
            WriterAnswer("R3", "The exception names the key.", Basis.Stated),
        )
        self.assertEqual(limited_answers([R1_4316, *not_limits]), ())

    def test_the_writer_is_told_to_test_the_excluded_side_of_each_limiting_answer(self):
        prompt = requirements_writing_prompt("Indexing fails.", [R1_4316, Q1_4316], "notes")

        self.assertIn(limit_rule(("Q1",)), prompt)
        for part in ("Q1.", "the nearest cases it excludes", "is a guard", "beyond its limit must not pass"):
            self.assertIn(part, limit_rule(("Q1",)))

    def test_with_no_limit_the_prompt_is_as_before(self):
        prompt = requirements_writing_prompt("Indexing fails.", [R1_4316], "notes")
        self.assertNotIn("cases it excludes", prompt)
        self.assertNotIn("nearest excluded case", prompt)


class NearestExcludedCaseTest(unittest.TestCase):
    """Issue #531, zarr-python 4316 of the second fixes rerun: told to test an excluded case "as near to the included one
    as the answer allows", the writer tested `(2, 3)` and then `(6,)` for a `(3, 1, 2)` selection, which every tree
    refuses, as guards; `(3, 2, 1)`, a unit axis moved, is what three attempts the team failed accept."""

    rule = limit_rule(("Q1",))

    def test_nearest_means_only_what_the_limit_is_about_changed_and_the_rest_kept(self):
        self.assertIn(
            "A nearest excluded case is the included case with only what the limit is about changed and everything "
            "else kept as it is there", self.rule,
        )
        self.assertIn("for a limit on a shape, unit axes added, moved or removed", self.rule)
        self.assertIn("for a limit on a condition, that one condition flipped", self.rule)

    def test_more_than_one_nearest_case_is_asked_for(self):
        self.assertIn("Test more than one such case.", self.rule)

    def test_a_guard_on_the_excluded_side_counts_only_on_a_nearest_case(self):
        self.assertIn(
            "that test is a guard, and it counts as the test of the excluded side only if it uses one of these nearest "
            "cases", self.rule,
        )
        self.assertIn("is not enough", self.rule)
        self.assertNotIn("as near to the included one as the answer allows", self.rule)


if __name__ == "__main__":
    unittest.main()
