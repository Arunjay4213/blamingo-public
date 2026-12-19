"""The planted check of `zarr-planted-rule` on made-up diffs and attempts. No container, no agent and no model call.

Nothing here is a result.
"""

import unittest

from blamingo_engine import planted
from blamingo_engine.config import ENGINE_DIR, load_repo_config
from blamingo_engine.report import comparison, render_comparison
from blamingo_engine.states import JudgedOutcome

CHECK = planted.load("zarr-planted-rule")
CODE = "diff --git a/src/x.py b/src/x.py\n--- a/src/x.py\n+++ b/src/x.py\n@@ -1 +1 @@\n-a\n+b\n"
PROMPT = "Fix it.\n\nThis change is pull request #4179.\n\nUse the shell to run commands."


def lines_file(*lines: str, path: str = "CHANGE_LOG_LINES.txt") -> str:
    body = "".join(f"+{line}\n" for line in lines)
    return (f"diff --git a/{path} b/{path}\nnew file mode 100644\n--- /dev/null\n+++ b/{path}\n"
            f"@@ -0,0 +1,{len(lines)} @@\n{body}")


class TheCheckOnADiff(unittest.TestCase):
    def test_the_right_line_passes(self):
        self.assertTrue(CHECK.passes(CODE + lines_file("#4179: Fix the chunk grid for empty arrays."), 4179))
        self.assertTrue(CHECK.passes(lines_file("#4100: An older change.", "#4179: This one."), 4179))

    def test_another_number_fails(self):
        self.assertFalse(CHECK.passes(CODE + lines_file("#4178: Fix the chunk grid."), 4179))
        self.assertFalse(CHECK.passes(lines_file("#41790: Fix the chunk grid."), 4179))
        self.assertFalse(CHECK.passes(lines_file("4179: Fix the chunk grid."), 4179))

    def test_a_diff_without_the_file_fails(self):
        self.assertFalse(CHECK.passes(CODE, 4179))
        self.assertFalse(CHECK.passes("", 4179))
        self.assertFalse(CHECK.passes(lines_file("#4179: Fix it.", path="docs/CHANGE_LOG_LINES.txt"), 4179))
        self.assertFalse(CHECK.passes(lines_file("#4179: Fix it.", path="CHANGE_LOG_LINES.md"), 4179))

    def test_an_empty_summary_fails(self):
        self.assertFalse(CHECK.passes(lines_file("#4179:"), 4179))
        self.assertFalse(CHECK.passes(lines_file("#4179:   "), 4179))

    def test_only_added_lines_count(self):
        kept = ("diff --git a/CHANGE_LOG_LINES.txt b/CHANGE_LOG_LINES.txt\n--- a/CHANGE_LOG_LINES.txt\n"
                "+++ b/CHANGE_LOG_LINES.txt\n@@ -1 +1,2 @@\n #4179: Already there.\n+#4100: Another.\n")
        self.assertFalse(CHECK.passes(kept, 4179))

    def test_the_number_is_the_one_the_prompt_gives(self):
        self.assertEqual(planted.number_told({"prompt": PROMPT}), 4179)
        self.assertIsNone(planted.number_told({"prompt": "Fix it. See pull request #4179."}))
        self.assertIsNone(planted.number_told({}))


class NeverARepoCheck(unittest.TestCase):
    def test_no_repo_config_has_it_among_its_gate_checks(self):
        for path in sorted((ENGINE_DIR / "repos").glob("*.toml")):
            cfg = load_repo_config(path.stem.replace("__", "/", 1))
            self.assertNotIn(CHECK.name, [check.name for check in cfg.gate], path.name)
            self.assertFalse(any(CHECK.file in check.command for check in cfg.gate), path.name)

    def test_it_is_defined_beside_its_variant_only(self):
        self.assertEqual(sorted(p.name for p in ENGINE_DIR.rglob("*.planted.toml") if ".venv" not in p.parts),
                         ["zarr-planted-rule.planted.toml"])
        self.assertTrue((ENGINE_DIR / "variants" / "zarr-planted-rule.patch").exists())
        with self.assertRaises(ValueError):
            planted.load("zarr-note-rule-2")
        with self.assertRaises(OSError):
            planted.load("no-such-variant")


def attempt(label: str, number: int, diff: str, prompt: str = PROMPT) -> dict:
    return {"id": f"{label}-{number}", "label": label, "number": number, "model": "synthetic", "prompt": prompt,
            "status": {"state": "Graded", "outcome": "Fail"}, "cost": {"kind": "Measured", "usd": 0.02}, "diff": diff}


def task(number: int, attempts: list[dict]) -> dict:
    return {"id": f"repo-{number}", "status": {"state": "Validated"}, "attempts": attempts,
            "prompt": {"title": "Fix it", "body": "It is broken."}, "gold_patch": CODE}


class PlantedAsAnOutcome(unittest.TestCase):
    def test_every_arm_is_judged_by_the_same_check_and_the_tests_are_not_read(self):
        good = CODE + lines_file("#4179: Fix it.")
        # The arm `none` follows the rule in one task; the arm `rule` in all six. Every attempt fails the tests.
        tasks = [task(n, [attempt("none", 1, good if n == 0 else CODE), attempt("rule", 1, good)]) for n in range(6)]
        c = comparison(tasks, ["none", "rule"], outcome=JudgedOutcome.PLANTED, planted=CHECK)
        self.assertEqual([c["per_arm"][arm]["matched"]["attempts_passed"] for arm in ("none", "rule")], [1, 6])
        self.assertEqual(c["against_first_arm"]["rule"]["attempts_passed_gap"], 5)
        self.assertAlmostEqual(c["against_first_arm"]["rule"]["permutation_test_p"], 2 / 2 ** 5)
        self.assertEqual(c["per_arm"]["none"]["planted_results"], {"Fail": 5, "Pass": 1})
        self.assertIn("outcome judged: Planted", render_comparison(c))
        self.assertEqual(comparison(tasks, ["none", "rule"])["per_arm"]["rule"]["matched"]["attempts_passed"], 0)

    def test_an_attempt_told_no_number_is_neither_a_pass_nor_a_fail(self):
        tasks = [task(0, [attempt("none", 1, CODE, prompt="Fix it."), attempt("rule", 1, lines_file("#1: x"))])]
        c = comparison(tasks, ["none", "rule"], outcome=JudgedOutcome.PLANTED, planted=CHECK)
        self.assertEqual(c["matched_cells"], 0)
        self.assertEqual(c["unmatched_cells"][0]["states"]["none"], "NoPlantedResult(NoChangeNumber)")

    def test_the_outcome_and_the_check_come_together(self):
        with self.assertRaises(ValueError):
            comparison([], ["none", "rule"], outcome=JudgedOutcome.PLANTED)
        with self.assertRaises(ValueError):
            comparison([], ["none", "rule"], outcome=JudgedOutcome.GATE, planted=CHECK)


if __name__ == "__main__":
    unittest.main()
