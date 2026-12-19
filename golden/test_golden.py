"""The guard's own rules: what it makes stable, and what it still reports. `python3 -I -m unittest discover -s golden`."""

import argparse
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import golden  # noqa: E402

TAIL = golden.PYTEST_TAIL


class StableText(unittest.TestCase):
    def test_pytest_seconds_and_wall_clock_are_made_stable(self):
        first = "Exported: myconf/0.2 (2026-12-08 17:53:31 UTC)\n3 failed in 1.19s\n"
        second = "Exported: myconf/0.2 (2026-12-08 17:54:29 UTC)\n3 failed in 12.12s\n"
        self.assertEqual(golden.stable(first), golden.stable(second))
        self.assertIn("3 failed in <seconds>s", golden.stable(first))

    def test_pytest_seconds_inside_printed_json_are_made_stable(self):
        first = json.dumps({"told": "x" + TAIL + "cut\n3 failed, 1 passed in 0.03s\n"})
        second = json.dumps({"told": "x" + TAIL + "cu\n3 failed, 1 passed in 0.123s\n"})
        self.assertEqual(golden.stable(first), golden.stable(second))

    def test_toxs_timings_are_made_stable_and_keep_their_steps(self):
        first = "magic: OK (0.03=setup[0.01]+cmd[0.02] seconds)\ncongratulations :) (0.09 seconds)\n"
        second = "magic: OK (0.12=setup[0.05]+cmd[0.07] seconds)\ncongratulations :) (0.12 seconds)\n"
        self.assertEqual(golden.stable(first), golden.stable(second))
        self.assertIn("(<s>=setup[<s>]+cmd[<s>] seconds)", golden.stable(first))
        self.assertNotEqual(golden.stable("magic: OK (0.03=setup[0.01]+cmd[0.02] seconds)"),
                            golden.stable("magic: FAIL (0.03=setup[0.01]+cmd[0.02] seconds)"))

    def test_other_texts_of_seconds_are_not_made_stable(self):
        for text in ("Stopped after 600.0 seconds.\n", "each stopped after 328 s", "a time limit (60 seconds or less)"):
            self.assertEqual(golden.stable(text), text)

    def test_a_count_of_failed_tests_is_not_made_stable(self):
        self.assertNotEqual(golden.stable("3 failed in 1.19s\n"), golden.stable("2 failed in 1.19s\n"))

    def test_lean_folder_and_nonce_are_made_stable(self):
        first = "/tmp/blamingo-lean-3i5uz7rp/Blamingo.lean:22:2: error\nblamingo-axioms-" + "a" * 32
        second = "/tmp/blamingo-lean-gbfo6ra3/Blamingo.lean:22:2: error\nblamingo-axioms-" + "b" * 32
        self.assertEqual(golden.stable(first), golden.stable(second))

    def test_temporary_folders_of_a_runner_and_of_a_repos_tests_are_made_stable(self):
        self.assertEqual(golden.stable("/tmp/tmpde__e191conans/path and /tmp/tmp.Ab3dE6gH9j"),
                         golden.stable("/tmp/tmpqs7ovs2xconans/path and /tmp/tmp.Zz9yX8wV7u"))

    def test_a_changed_lean_message_is_still_seen(self):
        self.assertNotEqual(golden.stable("/tmp/blamingo-lean-3i5uz7rp/Blamingo.lean:22:2: error"),
                            golden.stable("/tmp/blamingo-lean-3i5uz7rp/Blamingo.lean:23:2: error"))

    def test_the_cut_first_line_of_a_refusals_pytest_output_is_dropped(self):
        first = "told" + TAIL + "uce_subsystem(conanfile)\nE  ConanException\n"
        second = "told" + TAIL + "duce_subsystem(conanfile)\nE  ConanException\n"
        self.assertEqual(golden.stable(first), golden.stable(second))
        self.assertNotEqual(golden.stable(first), golden.stable("told" + TAIL + "x\nE  ValueError\n"))

    def test_a_quote_that_starts_whole_lines_earlier_is_cut_at_its_first_section(self):
        first = "told" + TAIL + "  a\n  b\n____ test_x ____\nE  assert 1 == 2\n"
        second = "told" + TAIL + "  b\n____ test_x ____\nE  assert 1 == 2\n"
        self.assertEqual(golden.stable(first), golden.stable(second))
        self.assertIn("____ test_x ____\nE  assert 1 == 2", golden.stable(first))

    def test_durations_ports_colours_and_random_ids_are_made_stable(self):
        first = ("\x1b[31m5 failed\x1b[0m in 1.99s\n0.22s call     tests/test_a.py::test_a\n"
                 "(7 durations < 0.005s hidden.  Use -vv to show these durations.)\n"
                 "url = 'http://127.0.0.1:36157/data.zarr'\nassert '85ef533cdadf4d5e91ee2c78cdf4c7cb' is None\n")
        second = ("5 failed in 1.61s\n"
                  "(8 durations < 0.005s hidden.  Use -vv to show these durations.)\n"
                  "url = 'http://127.0.0.1:34033/data.zarr'\nassert 'be095c14674d42208e1b15a1c3dce154' is None\n")
        self.assertEqual(golden.stable(first), golden.stable(second))

    def test_a_hash_of_64_hex_digits_is_compared(self):
        self.assertNotEqual(golden.stable("a" * 64), golden.stable("b" * 64))

    def test_random_hex_names_inside_the_pytest_output_only(self):
        first = "a3f9c0d1e2b4c5d6 " + TAIL + "x\nb/mycondc23941d8f3c7/b\n"
        second = "a3f9c0d1e2b4c5d6 " + TAIL + "x\nb/mycon9f1f0337639aa/b\n"
        self.assertEqual(golden.stable(first), golden.stable(second))
        self.assertIn("a3f9c0d1e2b4c5d6", golden.stable(first))


class RandomValues(unittest.TestCase):
    def test_each_distinct_value_gets_its_own_name_everywhere(self):
        text = ('{"suite_sha256": "aaa"}\n$ decide --suite aaa\n{"suite_sha256": "bbb"}\n'
                '{"signature": "c2lnbg=="}')
        self.assertEqual(golden.stable_random_values(text),
                         '{"suite_sha256": "<suite_sha256 #1>"}\n$ decide --suite <suite_sha256 #1>\n'
                         '{"suite_sha256": "<suite_sha256 #2>"}\n{"signature": "<signature #1>"}')

    def test_compact_json_is_read_too(self):
        self.assertEqual(golden.stable_random_values('{"entry_sha256":"abc","previous_sha256":"000"}'),
                         '{"entry_sha256":"<entry_sha256 #1>","previous_sha256":"000"}')

    def test_a_hash_of_a_workspace_is_compared(self):
        text = '{"workspace_sha256": "0697f8c3"}'
        self.assertEqual(golden.stable_random_values(text), text)


class Differences(unittest.TestCase):
    def test_a_changed_fault_name_is_reported_with_its_path(self):
        frozen = {"case": {"suite": {"attempts": [{"faults": [{"kind": "GuardDoesNotPass"}]}]}}}
        now = {"case": {"suite": {"attempts": [{"faults": [{"kind": "GuardPasses"}]}]}}}
        self.assertEqual(golden.json_differences(frozen, now),
                         ['.case.suite.attempts[0].faults[0].kind: "GuardDoesNotPass" -> "GuardPasses"'])

    def test_a_key_only_on_one_side_is_reported(self):
        self.assertEqual(golden.json_differences({"a": 1}, {"a": 1, "b": 2}), [".b: only in this run"])

    def test_the_same_outputs_give_no_difference(self):
        self.assertEqual(golden.json_differences({"a": [1, {"b": "x\ny"}]}, {"a": [1, {"b": "x\ny"}]}), [])

    def test_files_of_keeps_only_the_tasks_given(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ("replay/s/t1.json", "replay/s/t2.json", "lean461.json"):
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).write_text(json.dumps({}))
            self.assertEqual(sorted(golden.files_of(root, ["replay", "lean461"], None)),
                             ["lean461.json", "replay/s/t1.json", "replay/s/t2.json"])
            self.assertEqual(sorted(golden.files_of(root, ["replay"], ["s/t2"])), ["replay/s/t2.json"])


class MissingOutputs(unittest.TestCase):
    """A part that crashed writes no output. That must fail the check whether or not its output is still frozen, and
    --update must not take the missing output as the new frozen state."""

    def compare(self, frozen: dict[str, str], update: bool = False) -> tuple[int, str, Path]:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        expected, out = Path(temp.name) / "expected", Path(temp.name) / "run"
        for name, text in frozen.items():
            (expected / name).parent.mkdir(parents=True, exist_ok=True)
            (expected / name).write_text(text)
        (out / "stable").mkdir(parents=True)
        printed = io.StringIO()
        arguments = argparse.Namespace(out=out, parts=["constants"], tasks=None, update=update)
        with mock.patch.object(golden, "EXPECTED", expected), contextlib.redirect_stderr(printed), \
                contextlib.redirect_stdout(printed):
            status = golden.compare(arguments)
        return status, printed.getvalue(), expected

    def test_a_part_with_no_output_and_a_frozen_one_is_a_difference(self):
        status, printed, _ = self.compare({"constants.json": "{}\n"})
        self.assertEqual(status, 1)
        self.assertIn("golden: 0 of 1 outputs the same", printed)

    def test_a_part_with_no_output_is_a_difference_once_its_frozen_output_is_gone(self):
        status, printed, _ = self.compare({})
        self.assertEqual(status, 1)
        self.assertIn("constants.json: this run gave no such output, and none is frozen", printed)
        self.assertIn("golden: 0 of 1 outputs the same", printed)

    def test_update_keeps_the_frozen_output_of_a_part_that_gave_none(self):
        status, printed, expected = self.compare({"constants.json": "{}\n"}, update=True)
        self.assertEqual(status, 1)
        self.assertEqual((expected / "constants.json").read_text(), "{}\n")
        self.assertNotIn("wrote this run's outputs", printed)


if __name__ == "__main__":
    unittest.main()
