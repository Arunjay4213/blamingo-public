"""A submodule a sealed test names under the split runner (issue #612): each test's fresh subject imports it when its
package lacks the attribute, as Python's from-import does. Made-up packages; nothing here is a result."""

import tempfile
import unittest
from pathlib import Path

from blamingo_auditor.runner import LocalRunner, RunState, TestOutcome
from blamingo_auditor.split_runner import SplitRunner, local_transport

PATH = "auditor_tests/test_package.py"
LIMIT_S = 300

# `a` imports `b` and `sub.inner`, so after collection they are attributes of their packages in the collection subject,
# and in no test's fresh subject until something imports them there. `lazy` is given by the package's `__getattr__`.
PACKAGE = {
    "pkg/__init__.py": (
        "def __getattr__(name):\n"
        "    if name == 'lazy':\n"
        "        import importlib\n"
        "        return importlib.import_module('pkg._lazy')\n"
        "    raise AttributeError(name)\n"
    ),
    "pkg/a.py": "from pkg import b\nimport pkg.sub.inner\n\n\ndef doubled():\n    return 2 * b.value()\n",
    "pkg/b.py": (
        "class BError(ValueError):\n    pass\n\n\n"
        "def value():\n    return 1\n\n\n"
        "def fail():\n    raise BError('no')\n"
    ),
    "pkg/c.py": "def value():\n    return 3\n\n\ndef name_of(cls):\n    return cls.__name__\n",
    "pkg/_lazy.py": "def value():\n    return 4\n",
    "pkg/sub/__init__.py": "",
    "pkg/sub/inner.py": "def value():\n    return 5\n",
    "pkg/plain.py": "thing = 6\n",
}

TESTS = """\
import pytest

from pkg import a, b, sub, lazy
import pkg.c as c
from pkg.b import value as b_value
import pkg.plain

INNER = sub.inner
B_ERROR = b.BError


def test_the_submodule_used_first():
    assert b.value() == 1


def test_the_submodule_used_after_one_that_imports_it():
    assert a.doubled() == 2
    assert b.value() == 1


def test_a_submodule_imported_with_as():
    assert c.value() == 3


def test_a_name_from_a_submodule():
    assert b_value() == 1


def test_a_lazily_given_submodule():
    assert lazy.value() == 4


def test_a_submodule_of_a_submodule_fetched_by_attribute_at_collection():
    assert INNER.value() == 5


def test_an_exception_class_of_a_submodule_used_first():
    with pytest.raises(B_ERROR):
        b.fail()


def test_an_exception_class_of_a_submodule_sent_to_the_code_first():
    assert c.name_of(B_ERROR) == "BError"


def test_a_submodule_imported_inside_the_test():
    from pkg import c as again
    assert again.value() == 3


def test_a_missing_name_of_a_module_that_is_not_a_package_stays_missing():
    with pytest.raises(AttributeError):
        pkg.plain.missing
"""


class SubmoduleByNameTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.workspace = Path(folder.name) / "workspace"
        for path, text in PACKAGE.items():
            (self.workspace / path).parent.mkdir(parents=True, exist_ok=True)
            (self.workspace / path).write_text(text, encoding="utf-8")

    def test_every_form_passes_under_the_split_runner_as_it_does_in_one_process(self):
        local = LocalRunner().run(self.workspace, {PATH: TESTS}, LIMIT_S)
        split = SplitRunner(local_transport()).run(self.workspace, {PATH: TESTS}, LIMIT_S)
        self.assertEqual(local.state, RunState.Completed, local.detail)
        self.assertEqual(split.state, RunState.Completed, split.detail)
        self.assertEqual(len(local.outcomes), 10, local.detail)
        self.assertEqual(set(local.outcomes.values()), {TestOutcome.Passed}, local.detail)
        self.assertEqual(dict(split.outcomes), dict(local.outcomes), split.detail)


if __name__ == "__main__":
    unittest.main()
