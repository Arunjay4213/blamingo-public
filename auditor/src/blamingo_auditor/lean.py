"""A proof checked by Lean."""

import re
import shutil
import subprocess
from enum import StrEnum
from pathlib import Path

LEFT_OPEN = re.compile(r"\bsorry\b")


class ProofState(StrEnum):
    Proved = "Proved"
    Rejected = "Rejected"
    CheckerMissing = "CheckerMissing"
    TimedOut = "TimedOut"


def check(lean_file: Path, lean_bin: str, timeout_s: float = 120.0) -> ProofState:
    """Run the Lean binary with the file as its one argument and say what it found.

    Proved: Lean exits with 0 and its output does not report `sorry`, the word Lean prints for a proof left open.
    Rejected: any other exit, a report of `sorry`, or a file that does not exist.
    CheckerMissing: `lean_bin` is neither a file that can be run nor a program on the PATH. This is never Proved.
    TimedOut: Lean was stopped after `timeout_s` seconds.
    """
    program = shutil.which(lean_bin)
    if program is None:
        return ProofState.CheckerMissing
    if not lean_file.is_file():
        return ProofState.Rejected
    try:
        finished = subprocess.run(
            [program, str(lean_file)],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout_s,
        )
    except subprocess.TimeoutExpired:
        return ProofState.TimedOut
    except OSError:
        return ProofState.CheckerMissing
    if finished.returncode != 0 or LEFT_OPEN.search(finished.stdout + finished.stderr):
        return ProofState.Rejected
    return ProofState.Proved
