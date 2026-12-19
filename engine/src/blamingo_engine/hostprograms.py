"""The versions of the host's programs that an engine command starts by name, read once per command for `run.json`.

They are recorded and not pinned: an upgrade of the host changes how containers run and how a diff is taken, not what
the agent under test is, and a record is enough to see afterwards that two commands ran on two versions.
"""

import platform
import shutil
import subprocess
import sys
from enum import StrEnum

VERSION_COMMANDS = {
    "docker": ["docker", "version", "--format", "docker client {{.Client.Version}}, server {{.Server.Version}}"],
    "git": ["git", "--version"],
    "uv": ["uv", "--version"],
    "gh": ["gh", "--version"],
}
TIMEOUT_SECONDS = 30


class Found(StrEnum):
    VERSION_READ = "VersionRead"
    NOT_ON_PATH = "NotOnPath"
    NO_VERSION = "NoVersion"


def _program(command: list[str]) -> dict:
    path = shutil.which(command[0])
    if path is None:
        return {"found": Found.NOT_ON_PATH}
    try:
        done = subprocess.run(command, check=False, capture_output=True, text=True, errors="replace",
                              timeout=TIMEOUT_SECONDS)
    except (OSError, subprocess.TimeoutExpired) as e:
        return {"found": Found.NO_VERSION, "path": path, "detail": f"{type(e).__name__}: {e}"[:300]}
    first_line = (done.stdout.strip().splitlines() or [""])[0]
    if done.returncode != 0 or not first_line:
        return {"found": Found.NO_VERSION, "path": path, "detail": f"exit {done.returncode}: {done.stderr.strip()[:300]}"}
    return {"found": Found.VERSION_READ, "path": path, "version": first_line}


def versions() -> dict:
    """Each program's path and the first line it prints for its version, the engine's own Python, and the machine."""
    return {
        **{name: _program(command) for name, command in VERSION_COMMANDS.items()},
        "python": {"found": Found.VERSION_READ, "path": sys.executable, "version": f"Python {platform.python_version()}"},
        "machine": {"architecture": platform.machine(), "kernel": platform.release()},
    }


def summary(recorded: dict) -> str:
    """One line: each program's version line, which names the program, or its name and why there is no version."""
    return "; ".join(recorded[name].get("version") or f"{name} {recorded[name]['found']}" for name in (*VERSION_COMMANDS, "python"))
