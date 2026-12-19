"""tox's Rejected(EnvFailed) tasks by cause: the failing check and its failed tests, and whether every failed test is one
the config's PYTEST_ADDOPTS now deselects (added after Validate). Reads task files only.

usage: python3 -I envfailed.py <run dir>
"""
import json
import re
import sys
from collections import Counter
from pathlib import Path

DESELECTED = ("tests/test_call_modes.py::test_call_as_module", "tests/test_call_modes.py::test_call_as_exe",
              "tests/execute/local_subprocess/test_local_subprocess.py::test_command_keyboard_interrupt",
              "tests/session/cmd/test_parallel.py::test_keyboard_interrupt",
              "tests/session/cmd/test_sequential.py::test_interrupt_post_commands_runs_after_sigint",
              "tests/session/cmd/test_sequential.py::test_interrupt_post_commands_not_run_by_default",
              "tests/session/cmd/test_sequential.py::test_second_interrupt_stops_post_commands",
              "tests/docs/test_manpage.py")

run = Path(sys.argv[1])
kinds: Counter = Counter()
for f in sorted((run / "tasks").glob("*.json")):
    task = json.loads(f.read_text())
    if task["status"].get("reason") != "EnvFailed":
        continue
    check = next(c for c in task["validation"]["checks"] if c.get("outcome") != "Passed")
    detail = task["status"].get("detail", "")
    failed = sorted(set(re.findall(r"^(?:FAILED|ERROR) (\S+?)(?:\[\S*)?(?: - .*)?$", check.get("log_tail", ""), re.M)))
    if detail.startswith("NeedsNetwork"):
        kind = "NeedsNetwork"
    elif check.get("run", {}).get("kind") == "OutOfMemory":
        kind = "OutOfMemory"
    elif failed and all(t.startswith(DESELECTED) for t in failed):
        kind = "only tests now deselected"
    else:
        kind = "other failed tests"
    kinds[kind] += 1
    print(f"{task['id']} | {check['name']} {check.get('outcome')} | {kind} | {' '.join(failed)[:300]}")
print(dict(kinds))
