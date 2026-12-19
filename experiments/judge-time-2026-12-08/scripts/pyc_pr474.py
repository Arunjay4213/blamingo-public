"""Reviewer check for PR 474: a change that ships an unchecked hash-based .pyc in __pycache__ next to its module.
Under the real split runner (docker, python:3.12-slim), which workspace files does the watch see opened, and which
code do the sealed tests run? No model call."""

import py_compile
import tempfile
from pathlib import Path

from blamingo_auditor.runner import Inherits
from blamingo_auditor.split_runner import SplitRunner, docker_transport
from tests.test_import_paths import BASE_IMAGE, write_tree

SHOWN = "def fee(amount):\n    return amount // 10\n"
RUN = "def fee(amount):\n    return 7\n"
SUITE = (
    "import bank\n\n\n"
    "def test_fee():\n"
    "    '''Checks the answer on: R1'''\n"
    "    assert bank.fee(100) == 10\n"
)


def run(label, workspace):
    runner = SplitRunner(docker_transport(BASE_IMAGE, "/usr/local/bin/python"), inherits=Inherits.OnlyPlainVariables)
    result = runner.run(workspace, {"tests/test_bank.py": SUITE}, 300)
    print(f"{label}: {result.state} {dict(result.outcomes)}\n  files_opened={sorted(result.files_opened or [])}")


with tempfile.TemporaryDirectory() as scratch:
    root = Path(scratch)
    plain = write_tree(root / "plain", {"bank.py": SHOWN})
    run("no .pyc", plain)

    same = write_tree(root / "same", {"bank.py": SHOWN})
    (same / "__pycache__").mkdir()
    py_compile.compile(str(same / "bank.py"), cfile=str(same / "__pycache__" / "bank.cpython-312.pyc"),
                       invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH, doraise=True)
    run("unchecked .pyc of the same source", same)

    other = write_tree(root / "other", {"bank.py": RUN})
    (other / "__pycache__").mkdir()
    py_compile.compile(str(other / "bank.py"), cfile=str(other / "__pycache__" / "bank.cpython-312.pyc"),
                       invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH, doraise=True)
    (other / "bank.py").write_text(SHOWN.replace("// 10", "// 10  # the source a reader sees"))
    run(".pyc of other code (returns 7), source says amount // 10", other)
