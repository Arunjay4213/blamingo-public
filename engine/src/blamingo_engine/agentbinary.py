"""The Claude Code program the engine starts: its own copy of one pinned version, in a folder no updater manages."""

import hashlib
import os
import shutil
import subprocess
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from .config import CLAUDE_CODE_VERSION

# Outside `~/.local/share/claude`, where Claude Code's updater adds and deletes versions, and never on `PATH`.
BINARIES_DIR = Path.home() / ".local" / "share" / "blamingo" / "claude"
# Stops Claude Code's own updater, which otherwise downloads a newer version and points `~/.local/bin/claude` at it
# from inside any running session. Named in the 2.1.326 binary; set for every process the engine starts from its copy.
UPDATER_OFF = {"DISABLE_AUTOUPDATER": "1"}
INSTALL_COMMAND = "uv run blamingo-engine agent install --from <path of a Claude Code {version} binary>"


@dataclass(frozen=True)
class AgentBinary:
    version: str
    path: Path
    sha256: str

    def record(self) -> dict:
        return {"path": str(self.path), "sha256": self.sha256}


class Installed(StrEnum):
    COPIED = "Copied"
    ALREADY_INSTALLED = "AlreadyInstalled"


class AgentBinaryMissing(Exception):
    """The engine has no copy of the pinned version. The message says what to run."""


class AgentBinaryChanged(Exception):
    """The engine's copy is not the file that was installed."""


class InstallRefused(Exception):
    pass


def binary_path(version: str) -> Path:
    return BINARIES_DIR / version / "claude"


def _sha256_record(version: str) -> Path:
    return BINARIES_DIR / version / "claude.sha256"


def file_sha256(path: Path) -> str:
    with open(path, "rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def version_of(program: Path) -> str:
    """What `<program> --version` prints, `2.1.326 (Claude Code)`, cut to the number."""
    printed = subprocess.run([str(program), "--version"], check=True, capture_output=True, text=True, timeout=60,
                             env={"HOME": os.environ.get("HOME", "/"), **UPDATER_OFF}).stdout
    return printed.split()[0] if printed.split() else ""


def owned(version: str = CLAUDE_CODE_VERSION) -> AgentBinary:
    """The engine's copy of `version`, checked against the sha256 recorded when it was installed."""
    path, record = binary_path(version), _sha256_record(version)
    if not path.is_file() or not record.is_file():
        raise AgentBinaryMissing(
            f"the engine has no copy of Claude Code {version} at {path}. It starts only its own copy, never `claude` "
            f"from PATH. Install it once on this machine, from the engine folder: "
            f"{INSTALL_COMMAND.format(version=version)}")
    installed, now = record.read_text().strip(), file_sha256(path)
    if now != installed:
        raise AgentBinaryChanged(
            f"{path} has sha256 {now}, and {installed} was recorded when it was installed. Remove the folder "
            f"{path.parent} and install it again: {INSTALL_COMMAND.format(version=version)}")
    return AgentBinary(version, path, now)


def unchanged(binary: AgentBinary) -> bool:
    return binary.path.is_file() and file_sha256(binary.path) == binary.sha256


def install(source: Path, version: str = CLAUDE_CODE_VERSION) -> tuple[Installed, AgentBinary]:
    """Copy `source` to the engine's folder as `version`. Refuses a program that reports another version."""
    if not source.is_file():
        raise InstallRefused(f"{source} is not a file")
    found = version_of(source)
    if found != version:
        raise InstallRefused(f"{source} reports version {found or '(nothing)'}, and the engine pins {version} "
                             "(CLAUDE_CODE_VERSION in config.py)")
    path, record = binary_path(version), _sha256_record(version)
    if path.exists() or record.exists():
        have = owned(version)
        if have.sha256 != file_sha256(source):
            raise InstallRefused(f"{path} is already installed and is not the same file as {source}; remove the folder "
                                 f"{path.parent} first if {source} is the one to use")
        return Installed.ALREADY_INSTALLED, have
    path.parent.mkdir(parents=True, exist_ok=True)
    # Under another name until it is whole, so a copy that was cut short is never taken for the binary.
    partial = path.with_name("claude.partial")
    shutil.copyfile(source, partial)
    partial.chmod(0o555)
    sha256 = file_sha256(partial)
    record.write_text(sha256 + "\n")
    partial.rename(path)
    return Installed.COPIED, AgentBinary(version, path, sha256)
