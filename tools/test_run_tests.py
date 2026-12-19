"""run_tests.py on scratch suites, run as a suite runs it: `python3 -I -m unittest discover -s tools`."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

RUNNER = Path(__file__).resolve().parent / "run_tests.py"
FAILING_TEST = "import unittest\n\n\nclass Case(unittest.TestCase):\n    def test_fails(self):\n        self.fail('ran')\n"


def run_suite(files: dict[str, str]) -> subprocess.CompletedProcess:
    with tempfile.TemporaryDirectory() as temp:
        suite = Path(temp) / "suite"
        suite.mkdir()
        (suite / "__init__.py").write_text("")
        for name, text in files.items():
            (suite / name).write_text(text)
        return subprocess.run([sys.executable, str(RUNNER), "-j", "2", "suite"], cwd=temp, capture_output=True,
                              text=True, timeout=120, env={"PATH": "/usr/bin:/bin", "XDG_CACHE_HOME": temp})


class RunTests(unittest.TestCase):
    def test_a_suite_that_passes_exits_0(self):
        done = run_suite({"test_one.py": "import unittest\n\n\nclass Case(unittest.TestCase):\n"
                                         "    def test_passes(self):\n        pass\n"})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("Ran 1 tests", done.stderr)
        self.assertTrue(done.stderr.rstrip().endswith("OK"), done.stderr)

    def test_a_folder_with_no_test_is_not_ok(self):
        done = run_suite({})
        self.assertNotEqual(done.returncode, 0, done.stderr)
        self.assertIn("NO TESTS RAN", done.stderr)

    def test_a_test_whose_name_differs_in_the_worker_is_an_error(self):
        done = run_suite({"test_named.py": "import os\nimport unittest\n\n\nclass Case(unittest.TestCase):\n    pass\n\n\n"
                                           "setattr(Case, f'test_in_{os.getpid()}', lambda self: self.fail('ran'))\n"})
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn("its worker did not find it", done.stderr)

    def test_a_module_that_cannot_be_imported_in_the_worker_is_an_error(self):
        done = run_suite({"test_worker_only.py": "import multiprocessing\n\n"
                                                 "if multiprocessing.parent_process() is not None:\n"
                                                 "    raise ImportError('only in a worker')\n\n" + FAILING_TEST})
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn("suite.test_worker_only.Case.test_fails", done.stderr)
        self.assertIn("its worker did not find it", done.stderr)


if __name__ == "__main__":
    unittest.main()
