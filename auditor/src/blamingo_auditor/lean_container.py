"""Lean in a container, for text a model wrote after reading the change's code (issue #636).

Lean can run code while it checks a file, and `prove.FORBIDDEN_IN_LEAN` only reads the text. In a job the processes
above the auditor hold the vault's keys in their environments, which any process of the same user can read, so there
each Lean process runs in a container of its own: no network, its own processes only, no capability and no way to gain
a privilege, nothing it can write, and of the host's files only its input and the Lean toolchain, both read only.

The container is of an image named by digest, `job-judge --lean-image`, which the vault names, and never of the job's
`--image`: that image is built from the base's lock files, which a change merged unread may have chosen, and Lean runs
on the image's C library (review A19). Lean itself is the host's: its folder is mounted, so the version and the answers
are those of the host's `lean`. Both mounts keep their host paths, since Lean's messages name the file, and a message
reaches the model's next prompt.
"""

import os
import re
import secrets
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

PIDS_LIMIT = 512
MEMORY = "8g"
# Given to a run on top of its time limit, since the container's start counts in it: about 0.2 s on a Linux VM. A proof
# that fits in the limit on the host fits in it here.
START_ALLOWANCE_S = 5.0
COMMAND_TIMEOUT_S = 120.0
# Not root's, so that Lean never runs as root where the auditor does.
NOBODY = 65534
# The exit statuses with which `docker run` says that it, or the program in the container, could not be started.
NOT_STARTED = (125, 126, 127)
# A tag can be moved to other files; a digest names one image's content.
BY_DIGEST = re.compile(r"[a-z0-9][a-z0-9._/:-]*@sha256:[0-9a-f]{64}")
PULL_TIMEOUT_S = 600.0
# Given to every Lean process, on the host and in a container. Lean prints a backtrace at each panic, which takes
# about a tenth of a second, so a translation altered to call `String.toNat!` on each of 200 inputs ran for 26
# seconds, and past its time limit on a loaded machine (issue #693).
LEAN_VARIABLES = {"LEAN_BACKTRACE": "0"}


def is_by_digest(image: str) -> bool:
    return BY_DIGEST.fullmatch(image) is not None


class LeanNotIsolated(Exception):
    """Lean could not be run in a container, so it was not run at all. The message holds nothing Lean printed on a
    model's text."""


@dataclass(frozen=True)
class ContainedLean:
    """The Lean program `program` of the folder `toolchain`, run on a model's text only in containers of `image`."""

    program: str
    toolchain: str
    image: str

    def __str__(self) -> str:
        return self.program

    def run(
        self, arguments: Sequence[str], timeout_s: float, environment: Mapping[str, str], file: Path | None = None,
        given: str = "",
    ) -> subprocess.CompletedProcess:
        """`lean <arguments>` in a container that sees `file`, with `given` on standard input; `environment` is the
        docker client's, and none of it reaches the container.

        Raises LeanNotIsolated when the container cannot be started, and subprocess.TimeoutExpired when Lean was
        stopped `timeout_s` and START_ALLOWANCE_S after the start. No container is left either way.
        """
        name = f"blamingo-lean-{secrets.token_hex(16)}"
        ended = False
        try:
            finished = subprocess.run(
                self._command(name, arguments, file), env=environment, input=given, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=timeout_s + START_ALLOWANCE_S,
            )
            ended = finished.returncode not in NOT_STARTED
        except OSError as error:
            raise LeanNotIsolated(f"docker could not be run: {error}") from None
        finally:
            if not ended:
                _remove(name, environment)
        if not ended:
            # Not what it printed: Lean may have chosen this status itself, after printing the change's code.
            raise LeanNotIsolated(f"docker run of {self.image} ended with {finished.returncode}")
        return finished

    def _command(self, name: str, arguments: Sequence[str], file: Path | None) -> list[str]:
        seen = [self.toolchain, *([] if file is None else [str(file)])]
        return [
            "docker", "run", "--rm", "-i", "--init", "--pull", "never", "--log-driver", "none", "--name", name,
            # No IPC is what leaves out /dev/shm, which Docker makes writable.
            "--network", "none", "--ipc", "none", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--user", f"{os.getuid() or NOBODY}:{os.getgid() or NOBODY}",
            "--pids-limit", str(PIDS_LIMIT), "--memory", MEMORY, "--memory-swap", MEMORY, "--read-only",
            *(f"--mount=type=bind,source={path},target={path},readonly" for path in seen),
            *([] if file is None else ["--workdir", str(file.parent)]),
            *(f"--env={name}={value}" for name, value in LEAN_VARIABLES.items()),
            "--entrypoint", str(Path(self.toolchain, "bin", "lean")), self.image, *arguments,
        ]


def contained_lean(program: str, version: str, image: str, environment: Mapping[str, str]) -> ContainedLean:
    """The Lean `program`, which prints `version` as the first line of `lean --version` on the host, to be run in
    containers of `image`, an image named by digest, which is pulled first when docker does not have it. Raises
    LeanNotIsolated unless it prints the same line in one, as when there is no docker, the image is not named by
    digest or cannot be pulled, or Lean cannot run on the image's C library."""
    if not is_by_digest(image):
        raise LeanNotIsolated(f"the image for Lean {image!r} is not named by digest")
    _pulled(image, environment)
    try:
        # A folder that names no toolchain, since elan's `lean` reads `lean-toolchain` of the folder it starts in.
        prefix = subprocess.run(
            [program, "--print-prefix"], cwd="/", env=environment, stdin=subprocess.DEVNULL, capture_output=True,
            text=True, errors="replace", timeout=COMMAND_TIMEOUT_S,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise LeanNotIsolated(f"{program} --print-prefix could not be run: {error}") from None
    toolchain = prefix.stdout.strip()
    if prefix.returncode != 0 or not Path(toolchain, "bin", "lean").is_file():
        raise LeanNotIsolated(f"{program} --print-prefix names no folder of a Lean toolchain")
    lean = ContainedLean(program, toolchain, image)
    try:
        finished = lean.run(["--version"], COMMAND_TIMEOUT_S, environment)
    except subprocess.TimeoutExpired:
        raise LeanNotIsolated(f"lean --version did not end in a container of {image}") from None
    if finished.returncode != 0 or finished.stdout.partition("\n")[0].strip() != version:
        raise LeanNotIsolated(f"lean --version in a container of {image} does not print {version!r}")
    return lean


def _pulled(image: str, environment: Mapping[str, str]) -> None:
    def docker(*arguments: str, timeout_s: float) -> bool:
        try:
            return subprocess.run(["docker", *arguments], env=environment, stdin=subprocess.DEVNULL,
                                  capture_output=True, timeout=timeout_s, check=False).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False

    if not docker("image", "inspect", image, timeout_s=COMMAND_TIMEOUT_S) and \
            not docker("pull", "--quiet", image, timeout_s=PULL_TIMEOUT_S):
        raise LeanNotIsolated(f"docker has no image {image} and could not pull it")


def _remove(name: str, environment: Mapping[str, str]) -> None:
    # Ending the docker client does not stop its container. Of a container that never started there is nothing to
    # remove, which is the end wanted, so the exit status says nothing.
    try:
        subprocess.run(["docker", "rm", "--force", "--volumes", name], env=environment, stdin=subprocess.DEVNULL,
                       capture_output=True, timeout=COMMAND_TIMEOUT_S, check=False)
    except (OSError, subprocess.TimeoutExpired):
        pass
