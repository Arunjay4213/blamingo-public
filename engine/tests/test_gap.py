"""`gap` on made-up tasks: the rows, the rules a gap counts by, the best case, and the sentences. No container, no agent
and no model call.

Nothing here is a result.
"""

import dataclasses
import unittest

from blamingo_engine import gap, gate, hooks, signals
from blamingo_engine.config import load_repo_config
from blamingo_engine.signals import Change, TaskChanges
from blamingo_engine.states import GapVerdict, GateDrop, GateState

ZARR = load_repo_config("zarr-developers/zarr-python")
CUSTODIAN = load_repo_config("cloud-custodian/cloud-custodian")
TOX = load_repo_config("tox-dev/tox")

# The shape of tox's docs/development.rst at the newest base of its stored run: a title with an overline, sections with
# an overline, subsections underlined, and the news rule in the subsection "Changelog entries".
DEVELOPMENT_RST = """\
#############
 Development
#############

************
 Key points
************

- User-facing changes need a fragment in ``docs/changelog``.

Automated testing
=================

All pull requests are tested.

Changelog entries
=================

Put one reStructuredText fragment in ``docs/changelog`` for each user-facing change.

.. code-block:: rst

    Preserve single and double quotes in Windows command arguments.

Becoming a maintainer
=====================

Start by helping out.

**************
 Release flow
**************

Tags.
"""

PRE_COMMIT = """\
repos:
  - repo: https://github.com/astral-sh/ruff-pre-commit
    rev: v0.17.3
    hooks:
      - id: ruff-check
        args: ["--fix", "--show-fixes"]
      - id: ruff-format
  - repo: local
    hooks:
      - id: mypy
        name: mypy
        language: system
        entry: uv run --frozen mypy
        pass_filenames: false
        always_run: true
"""


def new_file(path: str, *lines: str) -> str:
    body = "".join(f"+{line}\n" for line in lines)
    return (f"diff --git a/{path} b/{path}\nnew file mode 100644\n--- /dev/null\n+++ b/{path}\n"
            f"@@ -0,0 +1,{len(lines)} @@\n{body}")


SOURCE = new_file("src/zarr/x.py", "x = 1")
TEST = new_file("tests/test_x.py", "def test_x():", "    assert True")


def gate_check(failing: list[str], applied: bool = True) -> dict:
    """An attempt's gate result on zarr-python's gate, with the checks named in `failing` failed."""
    if not applied:
        return {"definition_sha256": gate.definition_sha256(ZARR), "state": GateState.FAILED, "checks": [],
                "detail": "diff did not apply"}
    checks = [{"name": c.name, "outcome": "Failed" if c.name in failing else "Passed"} for c in ZARR.gate]
    return {"definition_sha256": gate.definition_sha256(ZARR), "checks": checks,
            "state": GateState.FAILED if failing else GateState.PASSED}


# An attempt whose mypy check ended as infrastructure: Graded on its tests, with no gate result.
INFRA = {"definition_sha256": gate.definition_sha256(ZARR), "state": GateState.NOT_COMPLETED,
         "checks": [{"name": c.name, "outcome": "DockerError" if c.name == "mypy" else "Passed"} for c in ZARR.gate]}


def row(number: int, attempts: list[dict], dropped: dict[str, GateDrop] | None = None,
        human: list[str] | None = None, attempt_patches: list[list[str]] | None = None) -> TaskChanges:
    dropped = dropped or {}
    record = {"definition_sha256": gate.definition_sha256(ZARR),
              "checks": [{"name": c.name, "applies": c.name not in dropped,
                          **({"dropped": dropped[c.name]} if c.name in dropped else {})} for c in ZARR.gate]}
    task = {"id": f"zarr-{number}", "gate": record}
    patches = attempt_patches or [[SOURCE, TEST]] * len(attempts)
    return TaskChanges(task, Change(human or [SOURCE, TEST], []),
                       [({"id": f"a{number}-{i}", "gate_check": a}, Change(p, [])) for i, (a, p) in
                        enumerate(zip(attempts, patches))])


def by_name(rows: list[dict]) -> dict:
    return {r["name"]: r for r in rows}


class GateRows(unittest.TestCase):
    def test_counts_shares_and_tasks(self):
        rows = [row(1, [gate_check(["mypy"]), gate_check(["mypy"]), gate_check([])]),
                row(2, [gate_check(["mypy", "ruff-format"]), gate_check(["mypy", "ruff-format"]), gate_check([])]),
                row(3, [gate_check([])] * 3, dropped={"release-note": GateDrop.HUMAN_CHANGE_FAILS}),
                row(4, [gate_check([]), gate_check(["ruff-format"]), gate_check(["ruff-format"])],
                    dropped={"mypy": GateDrop.BASE_FAILS})]
        r = by_name(gap.gate_rows(ZARR, rows))
        self.assertEqual(r["mypy"]["human"], {"has": 3, "of": 3}, "BaseFails gives no value")
        self.assertEqual(r["mypy"]["attempts"], {"has": 5, "of": 9}, "the check is not run where it is dropped")
        self.assertEqual(r["mypy"]["tasks"], ["zarr-1", "zarr-2"])
        self.assertIs(r["mypy"]["verdict"], GapVerdict.COUNTS)
        self.assertEqual(r["release-note"]["human"], {"has": 3, "of": 4}, "HumanChangeFails is a human fail")
        self.assertIs(r["ruff-format"]["verdict"], GapVerdict.COUNTS)
        self.assertIs(r["ruff-check"]["verdict"], GapVerdict.TOO_FEW_TASKS)

    def test_one_task_is_too_few_and_a_human_share_below_the_line_is_low(self):
        rows = [row(1, [gate_check(["mypy"]), gate_check(["ruff-check"])]),
                row(2, [gate_check([]), gate_check(["ruff-check"])], dropped={"ruff-check": GateDrop.HUMAN_CHANGE_FAILS})]
        r = by_name(gap.gate_rows(ZARR, rows))
        self.assertIs(r["mypy"]["verdict"], GapVerdict.TOO_FEW_TASKS)
        self.assertEqual(r["ruff-check"]["human"], {"has": 1, "of": 2})
        self.assertIs(r["ruff-check"]["verdict"], GapVerdict.HUMAN_SHARE_LOW)

    def test_a_record_of_another_gate_has_no_value(self):
        stale = row(1, [gate_check(["mypy"]), gate_check([])])
        stale.task["gate"]["definition_sha256"] = "0000000000000000"
        self.assertIs(by_name(gap.gate_rows(ZARR, [stale]))["mypy"]["verdict"], GapVerdict.NO_VALUE)

    def test_a_task_counts_only_when_its_misses_repeat(self):
        miss, ok = gate_check(["mypy"]), gate_check([])
        rows = [row(1, [miss, ok, ok]),
                row(2, [miss, miss, ok]),
                row(3, [miss, ok]),
                row(4, [miss]),
                row(5, [miss, INFRA]),
                row(6, [miss, miss]),
                row(7, [miss, miss, ok, ok]),
                row(8, [miss, miss, ok, ok, ok, ok, ok])]
        r = by_name(gap.gate_rows(ZARR, rows))["mypy"]
        self.assertEqual(r["tasks"], ["zarr-2", "zarr-7"], "2 misses in at least half of at least 3 attempts")
        self.assertEqual(r["task_misses"], {"zarr-1": [1, 3], "zarr-2": [2, 3], "zarr-3": [1, 2], "zarr-4": [1, 1],
                                            "zarr-5": [1, 1], "zarr-6": [2, 2], "zarr-7": [2, 4], "zarr-8": [2, 7]},
                         "an attempt with no gate result is in no count")
        self.assertIs(r["verdict"], GapVerdict.COUNTS)

    def test_a_baseline_of_fewer_than_3_rounds_with_a_gate_result_is_refused(self):
        """Issue #232, items 3 and 4: the audit's script 06, cases A, D, E, F and H, each gave a table and no refusal."""
        miss, ok = gate_check(["mypy"]), gate_check([])
        stale = {**ok, "definition_sha256": "an-older-gate"}
        short = {
            "two rounds, one miss of two on 6 tasks": [row(i, [miss, ok]) for i in range(6)]
                                                      + [row(10 + i, [ok, ok]) for i in range(14)],
            "one round": [row(i, [miss]) for i in range(6)] + [row(10 + i, [ok]) for i in range(14)],
            "the second attempt has no gate result": [row(i, [miss, INFRA]) for i in range(12)]
                                                     + [row(20 + i, [ok, INFRA]) for i in range(8)],
            "the second attempt was graded by an older gate": [row(i, [miss, stale]) for i in range(12)]
                                                              + [row(20 + i, [ok, stale]) for i in range(8)],
            "half the tasks with one attempt": [row(i, [miss]) for i in range(10)] + [row(20 + i, [ok, ok, ok])
                                                                                       for i in range(10)],
        }
        for case, rows in short.items():
            with self.subTest(case), self.assertRaisesRegex(
                    gap.GapRefused, "tasks have fewer than 3 attempts of opus-working with a result of the current gate"
                                    ".*the baseline needs at least 3 rounds"):
                gap.too_few_attempts(ZARR, rows, "opus-working")
        mostly_three = [row(n, [ok, ok, ok]) for n in range(3)] + [row(9, [miss, INFRA, ok])]
        self.assertEqual(gap.too_few_attempts(ZARR, mostly_three, "opus-working"), ["zarr-9"])

    def test_an_attempt_whose_diff_did_not_apply_counts_toward_too_few(self):
        """Issue #256, item 7, the reviewer's `v06_gap_edges.py`, case M: a diff that did not apply has a gate result,
        Failed, and no value of any check. Miss, miss and such an attempt on 6 tasks gave no repeat, and no task was
        named as having too few attempts; on 10 of 20 tasks it gave no refusal."""
        miss, ok, no_apply = gate_check(["mypy"]), gate_check([]), gate_check([], applied=False)
        some = [row(i, [miss, miss, no_apply]) for i in range(6)] + [row(10 + i, [ok, ok, ok]) for i in range(14)]
        self.assertEqual(gap.too_few_attempts(ZARR, some, "opus-working"), [f"zarr-{i}" for i in range(6)])
        self.assertEqual(by_name(gap.gate_rows(ZARR, some))["mypy"]["task_misses"]["zarr-0"], [2, 2])
        half = [row(i, [miss, miss, no_apply]) for i in range(10)] + [row(10 + i, [ok, ok, ok]) for i in range(10)]
        with self.assertRaisesRegex(gap.GapRefused, "10 of 20 tasks have fewer than 3 attempts"):
            gap.too_few_attempts(ZARR, half, "opus-working")

    def test_misses_of_three_rounds(self):
        """Issue #232: the audit's script 06, cases B, C and G, on 3 rounds."""
        miss, ok = gate_check(["mypy"]), gate_check([])
        clean = [row(10 + i, [ok, ok, ok]) for i in range(14)]
        cases = {"one miss of three": ([row(i, [miss, ok, ok]) for i in range(6)], []),
                 "two misses of three": ([row(i, [miss, miss, ok]) for i in range(6)], [f"zarr-{i}" for i in range(6)]),
                 "miss, no gate result, pass": ([row(i, [miss, INFRA, ok]) for i in range(6)], [])}
        for case, (missed, counted) in cases.items():
            with self.subTest(case):
                rows = missed + clean
                self.assertEqual(gap.too_few_attempts(ZARR, rows, "opus-working"),
                                 [r.task["id"] for r in missed] if case.startswith("miss,") else [])
                self.assertEqual(by_name(gap.gate_rows(ZARR, rows))["mypy"]["tasks"], counted)


class SignalRows(unittest.TestCase):
    def test_a_test_file_gap_is_covered_by_a_test_function_gap(self):
        without = [[SOURCE], [SOURCE], [SOURCE, TEST]]
        rows = [row(n, [gate_check([])] * 3, attempt_patches=without) for n in range(3)]
        r = by_name(gap.signal_rows(ZARR, rows))
        self.assertIs(r["test-function"]["verdict"], GapVerdict.COUNTS)
        self.assertIs(r["test-file"]["verdict"], GapVerdict.COVERED)
        self.assertEqual(r["test-file"]["covered_by"], "test-function")
        self.assertNotIn("release-note", r, "a signal named like a gate check is judged as the check")
        self.assertFalse(set(signals.LINTS) & set(r))

    def test_a_signal_counts_only_when_its_lack_repeats(self):
        rows = [row(n, [gate_check([]), gate_check([]), gate_check([])], attempt_patches=[[SOURCE], [SOURCE, TEST],
                                                                                         [SOURCE, TEST]])
                for n in range(3)]
        self.assertIs(by_name(gap.signal_rows(ZARR, rows))["test-function"]["verdict"], GapVerdict.TOO_FEW_TASKS)

    def test_the_fragment_is_asked_for_once_on_tox(self):
        fragment = new_file("docs/changelog/fix-x.bugfix.rst", "Fix x.")
        rows = [row(n, [gate_check([]), gate_check([])], human=[SOURCE, TEST, fragment],
                    attempt_patches=[[SOURCE, TEST], [SOURCE, TEST]]) for n in range(3)]
        r = by_name(gap.signal_rows(TOX, rows))
        self.assertNotIn("release-note", r, "tox's news check enforces the release note")
        self.assertEqual(r["docs"]["human"], {"has": 0, "of": 3}, "a fragment in the release-note folder is not docs")
        self.assertIs(signals.SIGNALS[[s.name for s in signals.SIGNALS].index("docs")].read(
            TOX, Change([new_file("docs/config.rst", "x")], [])), True)


class BestCase(unittest.TestCase):
    def test_four_tasks_with_one_miss_each_cannot_be_accepted(self):
        rows = [row(n, [gate_check(["ruff-check"]), gate_check([])]) for n in range(4)]
        rows += [row(n, [gate_check([]), gate_check([])]) for n in range(4, 37)]
        best = gap.best_case(ZARR, rows, {"ruff-check": {f"zarr-{n}" for n in range(4)}})
        self.assertEqual((best["passed"], best["best_case_passed"], best["attempts"]), (70, 74, 74))
        self.assertAlmostEqual(best["p"], 0.125)
        self.assertFalse(best["accepted"])

    def test_only_misses_of_counted_checks_are_fixed(self):
        rows = [row(n, [gate_check(["mypy"]), gate_check(["mypy", "ruff-check"])]) for n in range(6)]
        rows.append(row(9, [gate_check([], applied=False), gate_check(["changelog-entries"])]))
        best = gap.best_case(ZARR, rows, {"mypy": {f"zarr-{n}" for n in range(6)}})
        self.assertEqual((best["passed"], best["best_case_passed"]), (0, 6))
        self.assertTrue(best["accepted"])

    def test_a_miss_is_fixed_only_on_a_task_where_it_counts(self):
        rows = [row(1, [gate_check(["mypy"]), gate_check([]), gate_check([])]),
                row(2, [gate_check(["mypy"]), gate_check(["mypy"]), gate_check([])])]
        best = gap.best_case(ZARR, rows, {"mypy": {"zarr-2"}})
        self.assertEqual((best["passed"], best["best_case_passed"]), (3, 5), "zarr-1's one miss in 3 stays a fail")


class Sentences(unittest.TestCase):
    def check(self, cfg, name):
        return next(c for c in cfg.gate if c.name == name)

    def test_hook_commands_as_the_gate_runs_them(self):
        self.assertEqual(hooks.stated_entries(PRE_COMMIT, "ruff-check"),
                         [("ruff check --force-exclude --no-fix --show-fixes", "", "")])
        self.assertEqual(hooks.stated_entries(PRE_COMMIT, "ruff-format"), [("ruff format --force-exclude --check", "", "")])
        self.assertEqual(hooks.stated_entries(PRE_COMMIT, "mypy"), [("uv run --frozen mypy", "", "")])
        self.assertIsNone(hooks.stated_entries("repos: []\n", "mypy"))
        text, _ = gap.gate_sentence(ZARR, self.check(ZARR, "ruff-check"), PRE_COMMIT, lambda p: None)
        self.assertEqual(text, "Run `ruff check --force-exclude --no-fix --show-fixes` on the `.py`, `.pyi` and "
                               "`.ipynb` files you changed, as the `ruff-check` hook of `.pre-commit-config.yaml` does, "
                               "and fix what it reports until it passes.")
        text, quote = gap.gate_sentence(ZARR, self.check(ZARR, "mypy"), PRE_COMMIT, lambda p: None)
        self.assertIn("`uv run --frozen mypy`", text)
        self.assertIn("whatever you changed", text, "mypy has always_run")
        self.assertEqual(quote, [])

    def test_a_hook_with_several_entries_names_each_with_its_files(self):
        several = PRE_COMMIT.replace(
            '      - id: ruff-check\n        args: ["--fix", "--show-fixes"]\n',
            '      - id: ruff-check\n        args: ["--fix"]\n        files: ^mne/\n        exclude: allowlist.py\n'
            '      - id: ruff-check\n        args: ["--ignore=D103", "--fix"]\n        files: ^examples/\n')
        text, _ = gap.gate_sentence(ZARR, self.check(ZARR, "ruff-check"), several, lambda p: None)
        self.assertEqual(text, "Run `ruff check --force-exclude --no-fix` on the `.py`, `.pyi` and `.ipynb` files you "
                               "changed whose path matches `^mne/` and not `allowlist.py`, and "
                               "`ruff check --force-exclude --no-fix --ignore=D103` on those whose path matches "
                               "`^examples/`, as the `ruff-check` hook of `.pre-commit-config.yaml` does, and fix what "
                               "it reports until it passes.")

    def test_a_rule_file_is_quoted(self):
        text, quote = gap.gate_sentence(ZARR, self.check(ZARR, "release-note"), PRE_COMMIT,
                                        lambda p: "Rule\n\nA note per change.\n" if p == "changes/README.md" else None)
        self.assertIn("`changes/README.md`", text)
        self.assertEqual(quote, ["  > Rule", "  >", "  > A note per change."])
        with self.assertRaises(gap.GapRefused):
            gap.gate_sentence(ZARR, self.check(ZARR, "release-note"), PRE_COMMIT, lambda p: None)

    def test_a_command_check_names_its_command(self):
        text, _ = gap.gate_sentence(CUSTODIAN, self.check(CUSTODIAN, "ruff"), "", lambda p: None)
        self.assertEqual(text, "Run `python -m ruff check --no-cache c7n tests tools` at the repository root and fix "
                               "what it reports until it exits 0.")

    def test_tox_news_quotes_the_repos_own_section_not_the_script(self):
        news = self.check(TOX, "news")
        text, quote = gap.gate_sentence(TOX, news, PRE_COMMIT,
                                        lambda p: DEVELOPMENT_RST if p == "docs/development.rst" else None)
        self.assertEqual(text, 'Follow the section "Changelog entries" of `docs/development.rst` for every change, as '
                               "the `news` check requires; it says:")
        self.assertEqual(quote, ["  > Put one reStructuredText fragment in ``docs/changelog`` for each user-facing "
                                 "change.", "  >", "  > .. code-block:: rst", "  >",
                                 "  >     Preserve single and double quotes in Windows command arguments."])
        self.assertFalse(any("tomllib" in line for line in [text, *quote]))
        with self.assertRaisesRegex(gap.GapRefused, "no heading"):
            gap.gate_sentence(TOX, news, PRE_COMMIT, lambda p: DEVELOPMENT_RST.replace("Changelog entries", "Notes"))

    def test_a_section_ends_at_the_next_heading_of_its_level_or_above(self):
        md = "# Guide\n\n## Release notes\n\nAdd one.\n\n```sh\n# not a heading\n```\n\n### Types\n\nfeature\n\n## Other\n\nx\n"
        self.assertEqual(gap.section_text(md, "Release notes"), "Add one.\n\n```sh\n# not a heading\n```\n\n### Types\n\nfeature")
        self.assertEqual(gap.section_text(DEVELOPMENT_RST, "Key points"),
                         "- User-facing changes need a fragment in ``docs/changelog``.\n\nAutomated testing\n"
                         "=================\n\nAll pull requests are tested.\n\nChangelog entries\n=================\n\n"
                         "Put one reStructuredText fragment in ``docs/changelog`` for each user-facing change.\n\n"
                         ".. code-block:: rst\n\n    Preserve single and double quotes in Windows command arguments.\n\n"
                         "Becoming a maintainer\n=====================\n\nStart by helping out.")

    def test_a_program_with_no_rule_text_is_refused_not_quoted(self):
        news = dataclasses.replace(self.check(TOX, "news"), rule_file="", rule_section="")
        with self.assertRaisesRegex(gap.GapRefused, "news: its command is a program of [0-9]+ lines"):
            gap.gate_sentence(TOX, news, PRE_COMMIT, lambda p: None)

    def test_the_file(self):
        gate_lines = [{"text": "Run `a`.", "quote": ["  > q"]}, {"text": "Run `b`.", "quote": []}]
        text = gap.file_text("AGENTS.md", "", gate_lines, [{"text": "Add a test.", "quote": []}])
        self.assertEqual(text, f"# AGENTS.md\n\n{gap.GATE_HEADING}\n\n{gap.GATE_INTRO}\n\n- Run `a`.\n\n  > q\n\n"
                               f"- Run `b`.\n\n{gap.SIGNAL_INTRO}\n\n- Add a test.\n")
        self.assertTrue(gap.file_text("AGENTS.md", "# Ours\n", gate_lines, []).startswith("# Ours\n\n## Before"))

    def test_the_rule_file_is_not_part_of_the_gate(self):
        self.assertEqual(self.check(ZARR, "release-note").rule_file, "changes/README.md")
        self.assertEqual(self.check(TOX, "news").signal, "release-note")
        for cfg in (ZARR, TOX):
            without = dataclasses.replace(cfg, gate=[dataclasses.replace(c, rule_file="", rule_section="", signal="")
                                                     for c in cfg.gate])
            self.assertEqual(gate.definition_sha256(without), gate.definition_sha256(cfg))


if __name__ == "__main__":
    unittest.main()
