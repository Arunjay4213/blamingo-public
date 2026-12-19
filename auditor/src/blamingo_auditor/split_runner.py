"""The split runner: the change's code never runs in the process that holds the sealed tests or reports their outcomes.

Each sealed test runs in two processes.
The judge is pytest, run as `python -m pytest` of the auditor's own Python in a fresh temporary folder that holds only
the sealed test files, at their paths, and a conftest.py the runner writes, which loads `proxy`.
The workspace is never on the judge's import path, and no conftest.py, pytest plugin, pytest.ini, setup.cfg, tox.ini,
pyproject.toml or sitecustomize of the workspace is ever loaded by the judge, which never imports, evaluates or unpickles
anything that comes from the change.
The subject runs `subject.py` in its own process, started through a `Transport`, with a copy of the workspace as its
working folder.
Every test gets a fresh subject and a fresh copy, so a change's code cannot carry state, in memory or in files, from one
test to the next, and a subject that dies costs one test.

The judge's conftest registers a `Judge`, which has the subjects started and ended and writes how each test ended to a
file outside the judge's folder; the runner reads that file, never the judge's report of pytest.
A subject in a container is started by the runner's process, not the judge's: the judge asks the runner's
`SubjectKeeper` for it over a channel of three requests, and holds no group that opens the Docker socket, since a
sealed test runs in the judge and the Docker daemon is the same as root on the host (issue #578).
A subject of `local_transport` is the judge's own child.
The judge reads the sealed files into memory before any subject starts and imports them only from there, through a
`SealedFinder`, so nothing a subject writes into the judge's folder is ever run by the judge.
On Linux the judge adopts every process a subject leaves behind, as a child subreaper, and kills them all when the
subject ends, so no process the change started outlives its test.
"""

import ast
import builtins
import ctypes
import dataclasses
import errno
import functools
import grp
import hashlib
import importlib
import importlib.abc
import importlib.machinery
import importlib.util
import json
import linecache
import math
import os
import posixpath
import pwd
import shutil
import select
import signal
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from importlib.machinery import EXTENSION_SUFFIXES, ModuleSpec
from pathlib import Path, PurePosixPath
from types import ModuleType
from typing import BinaryIO, Protocol

import pytest

# pytest's own assertion rewriting, the step its import hook applies to a test file's source; the judge applies it to
# the sealed sources it holds in memory, so the hook never reads a test file from disk.
from _pytest.assertion.rewrite import rewrite_asserts

# Relative imports, because the judge loads this package under JUDGE_PACKAGE (see CONFTEST).
from . import judge_namespaces, judge_parent, proxy, subject
from .runner import (
    DETAIL_CHARS, OUTCOME_SEVERITY, Inherits, RunCause, RunResult, RunState, StopAt, TestOutcome, _inside_relative,
    copy_without_compiled, hide_environment, plain_environment, stop_flags,
)

SUBJECT_SOURCE = Path(subject.__file__).read_text(encoding="utf-8")
JUDGE_NAMESPACES_SOURCE = Path(judge_namespaces.__file__).read_text(encoding="utf-8")
JUDGE_PARENT_SOURCE = Path(judge_parent.__file__).read_text(encoding="utf-8")
# --pid with --kill-child (which forks): judge_namespaces is the first process of a new PID namespace, so every
# process of the run ends with it, and none outside the run is seen.
NAMESPACES_COMMAND = ("sudo", "-n", "unshare", "--mount", "--net", "--ipc", "--pid", "--kill-child", "--")
DEFAULT_DOCKER_SOCKET = "/var/run/docker.sock"
# Groups whose members can become root, or read or write what root owns: the judge under docker_transport keeps no
# supplementary group, and is not started when its own group is one of these. `adm` only reads logs, so it is not one.
ROOT_GROUP_NAMES = ("root", "docker", "lxd", "disk", "sudo", "wheel", "admin")
MAX_CHANNEL_LINE_BYTES = 4096
# The folders a run's judge gets a folder of its own for, under JudgeSide.OwnNamespaces, where this machine has them:
# every folder any user may write in on a Linux VM (`find / -type d -perm -0002`), so a sealed test cannot meet another
# run's at a fixed path there. /tmp comes last, since the run's own folders lie in the run's folder under it, which
# must still be the host's when they are bound.
COVERED_FOLDERS = (
    "/var/tmp", "/var/crash", "/var/metrics", "/dev/shm", "/dev/mqueue", "/run/lock", "/run/screen", "/run/xrdp/sockdir",
    "/tmp",
)
# The folders a run's judge sees empty and read only, besides the user's home, with only the paths it needs bound
# back (issue #583): /run holds the sockets of the host's daemons, the system D-Bus among them, none of which the
# judge uses; the folders of COVERED_FOLDERS inside it are still the run's own.
HIDDEN_FOLDERS = ("/run",)
# The judge's process loads this package under JUDGE_PACKAGE and never under its installed name, so a workspace whose
# package has the auditor's own name, as this repo's auditor/src does, is judged like any other package.
JUDGE_PACKAGE = "_blamingo_judge"
AUDITOR_PACKAGE = __package__
# The limits of a subject's container when the repo's settings name none: processes and threads, memory (swap
# included), and the size of its /tmp, the only place it may write, so a change cannot use up the host's processes,
# memory or disk and so make a later container fail to start.
DEFAULT_PIDS_LIMIT = 512
DEFAULT_MEMORY = "2g"
DEFAULT_TMP_SIZE = "1g"


@dataclass(frozen=True)
class SubjectLaunch:
    """How to start one subject: the program and its arguments, and the folder the process starts in."""

    argv: tuple[str, ...]
    cwd: Path


class Transport(Protocol):
    """How to start a subject on a copy of the workspace.

    A transport is a frozen dataclass whose fields are plain data, so the runner can hand it to the judge, which starts
    each test's subject through it.
    """

    def launch(self, copy: Path, subject_source: str, import_paths: tuple[str, ...] = ()) -> SubjectLaunch:
        """Return how to start a subject whose working folder is `copy` and whose program is `subject_source`, given
        `import_paths`, checked import paths relative to `copy`, as the program's arguments after the source.

        The source is passed as an argument, so the subject's standard input and output stay free for the wire.
        """
        raise NotImplementedError

    def stop_commands(self, launch: SubjectLaunch) -> tuple[tuple[str, ...], ...]:
        """Return the commands that end what `launch` started outside the subject's own process, to run in order after
        that process is killed: each subject's end, a request's time-out, and the end of the run, a run's time-out
        among them. Killing the process of `docker run` does not stop its container, so for a container it is the
        command that stops it; for a subject that is only its process there is none."""
        raise NotImplementedError


@dataclass(frozen=True)
class LocalTransport:
    """Starts the subject with the auditor's own Python, as the same user, on this machine.

    It keeps the change's code out of the judge's process and nothing more: it does not stop the subject from reading
    or writing any file this user can, the judge's temporary folder and the vault among them, from acting on this
    user's other processes, the judge among them, or from using the network.
    The judge closes the attacks through its own folder (it runs only the sealed sources it read before any subject
    started), but a change written to attack the auditor can still reach the judge another way, for example by writing
    a module of the auditor's Python that the judge imports later. It is for sample repos and the auditor's own tests.
    """

    def launch(self, copy: Path, subject_source: str, import_paths: tuple[str, ...] = ()) -> SubjectLaunch:
        """`(sys.executable, "-c", subject_source, *import_paths)`, started in `copy`."""
        return SubjectLaunch((sys.executable, "-c", subject_source, *import_paths), copy)

    def stop_commands(self, launch: SubjectLaunch) -> tuple[tuple[str, ...], ...]:
        """None: killing the subject's process group ends everything it started."""
        return ()


@dataclass(frozen=True)
class DockerTransport:
    """Starts the subject in a Docker container of `image`, with the Python at `python` in the image and the variables
    of `environment`, which are a repo's settings and hold no secret of the host, held to at most `pids_limit`
    processes and threads, `memory` of memory with swap, and `tmp_size` of writing in /tmp, the only place it may
    write; each is in docker's form, such as `2g`."""

    image: str
    python: str
    environment: tuple[tuple[str, str], ...]
    pids_limit: int = DEFAULT_PIDS_LIMIT
    memory: str = DEFAULT_MEMORY
    tmp_size: str = DEFAULT_TMP_SIZE

    def launch(self, copy: Path, subject_source: str, import_paths: tuple[str, ...] = ()) -> SubjectLaunch:
        """`docker run --rm -i --init --network none --cap-drop ALL --security-opt no-new-privileges --user <uid>:<gid>
        --pids-limit <pids_limit> --memory <memory> --memory-swap <memory> --read-only --tmpfs
        /tmp:rw,exec,nosuid,nodev,size=<tmp_size> --env <name>=<value>...
        --mount=type=bind,source=<copy>,target=/workspace,readonly --workdir /workspace <image>
        <python> -c <subject_source> <import_paths>...`, with `<copy>` absolute and its links resolved.
        The limits keep a change from using up the host's processes, memory or disk, which would make a later
        container fail to start and read as the setup's fault.

        Nothing else of the host is mounted, no device or capability is added, and no host namespace is shared.
        No variable of the host's environment is passed into the container, only those of `environment`.
        `--user` is the user and group of the process that launches, which own the copy: with every capability
        dropped, root in the container could not read a copy that only its owner may read.
        `--init` makes an init process the container's first, so the subject is stopped by a signal like any other.
        `--name <name>` names the container, with a name made from `<copy>`, so each subject's container has its own.
        """
        return SubjectLaunch((
            "docker", "run", "--rm", "-i", "--init",
            "--name", _container_name(copy),
            "--network", "none",
            "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges",
            "--user", f"{os.getuid()}:{os.getgid()}",
            "--pids-limit", str(self.pids_limit),
            "--memory", self.memory, "--memory-swap", self.memory,
            # exec: as for `runner.container_command`, a test may build and run a program under /tmp.
            "--read-only", "--tmpfs", f"/tmp:rw,exec,nosuid,nodev,size={self.tmp_size}",
            *(part for name, value in self.environment for part in ("--env", f"{name}={value}")),
            f"--mount=type=bind,source={copy.resolve()},target=/workspace,readonly",
            "--workdir", "/workspace",
            self.image, self.python, "-c", subject_source, *import_paths,
        ), copy)

    def stop_commands(self, launch: SubjectLaunch) -> tuple[tuple[str, ...], ...]:
        """One command, `docker kill <name>` of the container `launch` names, which ends it if it still runs."""
        return (("docker", "kill", _container_name(launch.cwd)),)


class ImportPathRefused(ValueError):
    """An import path does not name a folder below the workspace's top: it is empty, `.`, absolute, or has a `..`
    part. The message names the path."""


# The plan names a transport by class name, since the judge's classes are not the runner's (JUDGE_PACKAGE).
TRANSPORTS = {cls.__name__: cls for cls in (LocalTransport, DockerTransport)}


def check_import_path(path: str) -> str:
    """Return `path`, an import path of a repo's settings such as `server/src`, as a relative POSIX path with no `.`
    part and no trailing slash, so `server/./src/` gives `server/src`.

    Raise ImportPathRefused when it is empty, `.`, absolute, or has a `..` part anywhere, even one that would stay
    inside the workspace, so an import path can only ever name a folder below the workspace's top.
    The workspace is not read: whether the folder exists is decided at each run.
    """
    given = PurePosixPath(path)
    parts = [part for part in given.parts if part != "."]
    if not path or given.is_absolute() or not parts or ".." in parts:
        raise ImportPathRefused(f"The import path {path!r} does not name a folder below the workspace's top.")
    return "/".join(parts)


def _import_paths_in(workspace: Path, import_paths: tuple[str, ...]) -> tuple[str, ...]:
    """The import paths that are folders of `workspace` once links are resolved; the others add nothing."""
    top = workspace.resolve()
    found = []
    for path in import_paths:
        folder = (top / path).resolve()
        if folder != top and folder.is_relative_to(top) and folder.is_dir():
            found.append(path)
    return tuple(found)


def _container_name(copy: Path) -> str:
    return "blamingo-subject-" + hashlib.sha256(str(copy.resolve()).encode("utf-8")).hexdigest()[:32]


def local_transport() -> LocalTransport:
    """The transport for sample repos: the subject runs on this machine as the same user.

    It does not stop the subject from reading or writing files of the same user, so a change's code can still read the
    sealed tests from the judge's temporary folder or from the vault if it looks for them, and a change written to
    attack the auditor can still write files the judge later runs. Only `docker_transport` keeps the subject from the
    host's files.
    """
    return LocalTransport()


def docker_transport(
    image: str, python: str = "python3", environment: tuple[tuple[str, str], ...] = (),
    pids_limit: int = DEFAULT_PIDS_LIMIT, memory: str = DEFAULT_MEMORY, tmp_size: str = DEFAULT_TMP_SIZE,
) -> DockerTransport:
    """The transport for repos that are not trusted: the subject runs in a container of `image` with no network, no
    capability, no variable of the host, the workspace copy mounted read only as its working folder, nothing else
    of the host mounted, and its processes, memory and writing in /tmp held to the limits given. `python`,
    `environment` and the limits are those of the repo's settings, `python` and `environment` as
    `runner.ContainerRunner` takes them."""
    return DockerTransport(image, python, environment, pids_limit, memory, tmp_size)


CONFTEST = """\
import importlib.util
import sys
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    {package!r}, {package_init!r}, submodule_search_locations=[{package_folder!r}],
)
sys.modules[{package!r}] = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sys.modules[{package!r}])

from {package}.proxy import subject
from {package}.split_runner import Judge


def pytest_configure(config):
    config.pluginmanager.register(Judge(Path({plan!r}), config), "blamingo-judge")
"""

# Each line of the subjects file is the event, the subject's pid, its number and the judge's `time.monotonic()`. A start
# line is written before a subject's process may do anything, a ready line once it answered its first request, and an
# end line after its process group is killed and its transport's stop commands have run, so a subject without an end
# line may still be running when the judge itself is stopped, and one without a ready line was still starting.
# `time.monotonic()` is Linux's CLOCK_MONOTONIC, one clock for every process of the machine, so the runner compares
# the judge's times with its own.
SUBJECT_STARTED = "start"
SUBJECT_READY = "ready"
SUBJECT_ENDED = "end"
# A run stopped at its limit while a subject was starting is the setup's doing only when that subject had been starting
# longer than START_FACTOR times the run's first subject took to start, and never less than START_FLOOR_S; a container
# starts in about a second. Within that, the start only happened to hold the moment the limit fell.
START_FLOOR_S = 10.0
START_FACTOR = 3.0
# The first request to every subject releases a handle no object has. Its answer shows the subject serves the wire,
# and it runs none of the change's code: the subject imports only the standard library before it serves, with the
# working folder held back from its import path.
NO_HANDLE = 0
STOP_COMMAND_TIMEOUT_S = 30.0
# The most the runner reads of a file of the judge's folder. A sealed test can write there after the judge has (an
# atexit handler runs after pytest's last hook), so each such file is read with this limit and its whole shape is
# checked (issue #588); what the judge writes for thousands of tests is well under it.
MAX_JUDGE_FILE_BYTES = 16 * 1024 * 1024
# A pid or a subject's number in the subjects file: plain ASCII digits, few enough that int() always takes them.
MAX_NUMBER_DIGITS = 10
# The most characters kept of one test's report, and of all the reports of a run, so that their file, in JSON of at
# most 12 bytes per character, stays under MAX_JUDGE_FILE_BYTES.
REPORT_CHARS = 40_000
REPORTS_CHARS = 1_000_000


IN_OPEN = 0x00000020
IN_Q_OVERFLOW = 0x00004000
IN_ONLYDIR = 0x01000000
IN_DONT_FOLLOW = 0x02000000
IN_ISDIR = 0x40000000
INOTIFY_EVENT = struct.Struct("iIII")


class OpenedFiles:
    """Which files of a folder any process opened while it was watched, told by Linux's inotify on this machine.

    Issue #467: the files a subject's copy opened are those the sealed run reached, and an edit of a file no subject
    opened cannot change any outcome. The watch is made by the judge on the host: a subject in a container opens the
    files of its bind-mounted copy, and the host's inotify sees it. Every folder of the copy is watched before the
    subject starts. The copy holds no `.pyc` (`runner.copy_without_compiled`), so a module is run from, and opened
    as, its source.
    `files` is None whenever the answer is not whole: inotify is missing, a folder could not be watched, or the
    queue of events overflowed. The constructor raises OSError when the watch cannot be made."""

    def __init__(self, folder: Path) -> None:
        if sys.platform != "linux":
            raise OSError("inotify is Linux's")
        self._libc = ctypes.CDLL(None, use_errno=True)
        self._fd = self._libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
        if self._fd < 0:
            raise OSError(ctypes.get_errno(), "inotify_init1 failed")
        self._folders: dict[int, str] = {}
        try:
            for here, folders, _ in os.walk(folder):
                folders[:] = [name for name in folders if not os.path.islink(os.path.join(here, name))]
                watch = self._libc.inotify_add_watch(self._fd, os.fsencode(here), IN_OPEN | IN_ONLYDIR | IN_DONT_FOLLOW)
                if watch < 0:
                    raise OSError(ctypes.get_errno(), f"the folder {here} cannot be watched")
                self._folders[watch] = os.path.relpath(here, folder)
        except BaseException:
            os.close(self._fd)
            raise

    def files(self) -> frozenset[str] | None:
        """The files opened since the watch began, relative to the folder with `/` between parts, then the watch ends."""
        data = b""
        try:
            while True:
                data += os.read(self._fd, 1 << 16)
        except BlockingIOError:
            pass
        finally:
            os.close(self._fd)
        opened, offset = set(), 0
        while offset < len(data):
            watch, mask, _, length = INOTIFY_EVENT.unpack_from(data, offset)
            name = data[offset + INOTIFY_EVENT.size:offset + INOTIFY_EVENT.size + length].rstrip(b"\0")
            offset += INOTIFY_EVENT.size + length
            if mask & IN_Q_OVERFLOW:
                return None
            if mask & IN_OPEN and not mask & IN_ISDIR and watch in self._folders:
                opened.add(posixpath.normpath(posixpath.join(self._folders[watch], os.fsdecode(name))))
        return frozenset(opened)


def _stop_judge(started: subprocess.Popen, side: "JudgeSide") -> None:
    """Stop the judge, so it can neither start nor adopt more, kill everything below it, then kill it.

    Under JudgeSide.SharedHost `started` is the judge's parent, judge_parent, a child subreaper, so everything the run
    started is below it.
    Under JudgeSide.OwnNamespaces `started` is sudo, which runs as root and only waits for its one child. Neither it
    nor unshare can be signalled while root, so this waits until the judge runs as the runner's user, or sudo has
    ended; the judge is the first process of its PID namespace, so every process of the run ends with it.
    """
    judge = started.pid
    if side is JudgeSide.OwnNamespaces:
        dropped = _judge_under_sudo(started)
        if dropped is None:
            started.wait()
            return
        judge = dropped
    try:
        os.kill(judge, signal.SIGSTOP)
    except (ProcessLookupError, PermissionError):
        pass
    judge_parent.kill_descendants(judge)
    for kill in (lambda: os.kill(judge, signal.SIGKILL), lambda: os.killpg(started.pid, signal.SIGKILL)):
        try:
            kill()
        except (ProcessLookupError, PermissionError):
            pass
    started.wait()


def _judge_under_sudo(started: subprocess.Popen) -> int | None:
    """The pid of the first process below sudo that runs as this process's user, judge_namespaces once it dropped
    root, or None once sudo has ended. Under `unshare --fork` it is unshare's child, which is root only until it
    starts the judge, well under a second."""
    while started.poll() is None:
        table = judge_parent.process_table()
        for pid in judge_parent.live_descendants(started.pid):
            parent = table.get(pid, (None, ""))[0]
            # sudo's real uid is this user's, so the parent is told by its effective uid.
            if _uid(pid, REAL) == os.getuid() and parent is not None and _uid(parent, EFFECTIVE) != os.getuid():
                return pid
        time.sleep(judge_parent.KILL_ROUND_PAUSE_S)
    return None


REAL, EFFECTIVE = 1, 2


def _uid(pid: int, which: int) -> int | None:
    """The real (REAL) or effective (EFFECTIVE) uid of `pid`, from the Uid line of its status."""
    try:
        with open(f"/proc/{pid}/status", encoding="utf-8") as status:
            return next(int(line.split()[which]) for line in status if line.startswith("Uid:"))
    except (OSError, StopIteration):
        return None


class NamespacesNotMade(Exception):
    """The judge of a run under JudgeSide.OwnNamespaces never started; the message is the end of what was printed."""


class JudgeSide(StrEnum):
    """Where a run's judge, and so a sealed test's own code, runs.

    OwnNamespaces: in a mount, a network, an IPC and a PID namespace of the run's own, made with `sudo unshare`
    (judge_namespaces), so each folder of COVERED_FOLDERS, /tmp, /var/tmp and /dev/shm among them, is a folder of the
    run's own, the loopback interface is the run's own, no other network is reached, System V objects and POSIX
    message queues are the run's own, and only the run's processes are seen, each of which ends with the run; two runs
    at once cannot meet at a fixed path there, at a port, at a key or through a process (issues #570 and #578). The
    user's home and /run are not seen, and every other mount is read only, so a sealed test can change no file a later
    process of the user runs (issue #583).
    SharedHost: as any process of this user on this machine, where two runs at once can meet at a fixed path or a
    port; such runs go one at a time. Only under `local_transport`: under `docker_transport` such a run is refused,
    RunCause.JudgeSideNotIsolated, since there a sealed test could read the keys of a job's other processes.
    Under either the judge's HOME is a new empty folder of the run's, and its TMPDIR is the run's own /tmp, or under
    SharedHost a new empty folder of the run's.
    """

    OwnNamespaces = "OwnNamespaces"
    SharedHost = "SharedHost"


class SubjectStarter(StrEnum):
    """Who starts a run's subjects.

    Runner: the runner's own process, through a SubjectKeeper that the judge asks over a channel; the subjects of
    `docker_transport`, so that only the runner, never the judge where the sealed tests run, uses the Docker daemon
    (issue #578).
    Judge: the judge, as its own children, so it adopts and kills every process one leaves behind; the subjects of
    `local_transport`, which run the change's code as this user on this machine anyway.
    """

    Runner = "Runner"
    Judge = "Judge"


@functools.cache
def available_judge_side() -> JudgeSide:
    """OwnNamespaces when this machine can give a judge its own namespaces: Linux and sudo without a password;
    SharedHost otherwise."""
    if sys.platform != "linux":
        return JudgeSide.SharedHost
    return JudgeSide.OwnNamespaces if _succeeds([*NAMESPACES_COMMAND, "true"]) else JudgeSide.SharedHost


def _succeeds(command: list[str]) -> bool:
    try:
        probe = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return probe.returncode == 0


def _docker_socket_groups() -> set[int]:
    """The groups whose members may open the Docker daemon's socket: the socket's own group when it may write there,
    and the group named docker."""
    groups = set()
    host = os.environ.get("DOCKER_HOST", "")
    path = DEFAULT_DOCKER_SOCKET if not host else host.removeprefix("unix://") if host.startswith("unix://") else None
    if path is not None:
        try:
            status = os.stat(path)
        except OSError:
            pass
        else:
            if status.st_mode & stat.S_IWGRP:
                groups.add(status.st_gid)
    try:
        groups.add(grp.getgrnam("docker").gr_gid)
    except KeyError:
        pass
    return groups


def _groups_that_grant_root() -> set[int]:
    """The groups of ROOT_GROUP_NAMES this machine has, group 0, and those that open the Docker socket."""
    groups = {0} | _docker_socket_groups()
    for name in ROOT_GROUP_NAMES:
        try:
            groups.add(grp.getgrnam(name).gr_gid)
        except KeyError:
            pass
    return groups


class Cover(StrEnum):
    """What a run's judge under JudgeSide.OwnNamespaces sees at a folder in place of the host's.

    Own: a new empty folder of the run's that it may write, for a folder any user may write in (COVERED_FOLDERS).
    Hidden: a new empty folder it may not write, for a folder whose files it must neither read nor change (HIDDEN_FOLDERS
    and the user's home), such as a script or a key a later process of the user reads (issue #583).
    """

    Own = "Own"
    Hidden = "Hidden"


def _inside(path: str, folder: str) -> bool:
    return path == folder or path.startswith(folder.rstrip("/") + "/")


def _covers() -> list[tuple[str, Cover]]:
    """The folders the judge sees in place of the host's that this machine has, each with its links resolved, since a
    bind is made at the folder a link names and the paths needed are compared with it resolved; in the order they are
    bound: a folder before the folders inside it, and /tmp last."""
    # The user's runtime folder is one of the run's own: its systemd and D-Bus sockets could start a process outside
    # the run's PID namespace, as a unit of the user's systemd.
    own = [*COVERED_FOLDERS, f"/run/user/{os.getuid()}"]
    hidden = [*HIDDEN_FOLDERS, pwd.getpwuid(os.getuid()).pw_dir, str(Path.home())]
    covers = {}
    for named, cover in [*((folder, Cover.Own) for folder in own), *((folder, Cover.Hidden) for folder in hidden)]:
        if os.path.isdir(named):
            covers.setdefault(os.path.realpath(named), cover)
    owns = [folder for folder, cover in covers.items() if cover is Cover.Own]
    # A home inside a folder of the run's own is the run's own already; a home of / would hide everything.
    kept = [(folder, cover) for folder, cover in covers.items()
            if folder != "/" and (cover is Cover.Own or not any(_inside(folder, other) for other in owns))]
    return sorted(kept, key=lambda item: (item[0] == "/tmp", item[0].count("/"), item[0]))


def _folders_of_links(path: str) -> set[str]:
    """The folder of each symbolic link met on the way from `path` to the file it names, such as the link of uv's
    Python of a minor version that a venv's python names, so binding them back lets `path` be followed."""
    folders, current = set(), os.path.abspath(path)
    for _ in range(40):
        parts = current.split("/")
        for end in range(2, len(parts) + 1):
            prefix = "/".join(parts[:end])
            if os.path.islink(prefix):
                folder = os.path.dirname(prefix)
                folders.add(folder)
                current = os.path.normpath(os.path.join(folder, os.readlink(prefix), *parts[end:]))
                break
        else:
            return folders
    return folders


def _namespace_binds(scratch: Path, writable: set[str], read_only: set[str]) -> tuple[list[tuple[str, str, bool]], list[str]]:
    """The binds that give each folder of `_covers` a folder of the run's own, under `scratch`, with each path of
    `writable` and `read_only` bound back at its own path, as (source, target, recursive) in the order they are made;
    and the mounts, by path, that stay writable once every mount is made read only: each Own cover and each path of
    `writable`. A path of `writable` outside every cover is bound at itself, so it is a mount of its own. The targets
    are made here, as the runner's user, so the run's folders can be removed afterwards."""
    covers = _covers()
    own_of = {folder: scratch / "own" / folder.strip("/").replace("/", "-") for folder, _ in covers}
    for folder, own in own_of.items():
        own.mkdir(parents=True)
        # A cover inside this one is bound after it, at a folder that must then exist inside this one's.
        for inner in own_of:
            if inner != folder and _inside(inner, folder):
                (own / os.path.relpath(inner, folder)).mkdir(parents=True, exist_ok=True)
    backs = []
    # Sorted, so a path is bound back before the paths inside it.
    for path in sorted(writable | read_only):
        holding = [folder for folder in own_of if _inside(path, folder)]
        if not holding:
            if path in writable:
                backs.append((path, path, False))
            continue
        folder = max(holding, key=len)
        target = os.path.normpath(own_of[folder] / os.path.relpath(path, folder))
        Path(target).mkdir(parents=True, exist_ok=True)
        backs.append((path, target, False))
    binds_of_covers = [(str(own_of[folder]), folder, True) for folder, _ in covers]
    stay_writable = [folder for folder, cover in covers if cover is Cover.Own] + sorted(writable)
    return backs + binds_of_covers, stay_writable


def _workspace_names(workspace: Path, import_paths: tuple[str, ...], sealed: list[PurePosixPath]) -> frozenset[str]:
    """The names a sealed test can import from the workspace's top and its import paths, less the names of the judge's
    own files."""
    names = set()
    for folder in (workspace, *(workspace / path for path in import_paths)):
        names |= _top_level_names(folder)
    judge_names = {"conftest"} | {path.parts[0] for path in sealed} | {path.stem for path in sealed}
    return frozenset(names - judge_names)


def _top_level_names(folder: Path) -> set[str]:
    names = set()
    for entry in folder.iterdir():
        if entry.is_dir():
            name = entry.name
        elif entry.suffix == ".py":
            name = entry.stem
        elif any(entry.name.endswith(suffix) for suffix in EXTENSION_SUFFIXES):
            name = entry.name.partition(".")[0]
        else:
            continue
        if name.isidentifier():
            names.add(name)
    return names


def _transport_plan(transport: Transport) -> dict:
    cls = type(transport)
    if TRANSPORTS.get(cls.__name__) is not cls:
        raise TypeError(f"{cls.__qualname__} is not a transport the judge knows.")
    return {"name": cls.__name__, "fields": dataclasses.asdict(transport)}


def _subject_folder(subjects_root: Path, number: int) -> Path:
    return subjects_root / str(number)


def _subject_launch(
    transport: Transport, subjects_root: Path, number: int, import_paths: tuple[str, ...] = (),
) -> SubjectLaunch:
    return transport.launch(_subject_folder(subjects_root, number) / "workspace", SUBJECT_SOURCE, import_paths)


def _run_stop_commands(commands: tuple[tuple[str, ...], ...]) -> None:
    for command in commands:
        # `docker kill` of a container that `--rm` has already removed fails, which is the end wanted, so the exit
        # status says nothing.
        try:
            subprocess.run(
                command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=STOP_COMMAND_TIMEOUT_S, check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            pass


@dataclass(frozen=True)
class LaunchedSubject:
    """A subject's process, started on its own copy; `watch` is None when the copy could not be watched."""

    number: int
    process: subprocess.Popen
    launch: SubjectLaunch
    watch: "OpenedFiles | None"


def _launch_subject(
    workspace: Path, subjects_root: Path, number: int, transport: Transport, import_paths: tuple[str, ...],
    environment: Mapping[str, str], stderr: int | None,
) -> LaunchedSubject:
    """Make subject `number`'s copy of the workspace and its own temporary folder, watch the copy, and start the
    subject on it through `transport`, in a process group of its own, with `environment` and its TMPDIR, its standard
    input and output pipes for the wire, and its standard error to `stderr` (None: this process's).
    Raises SubjectNotStarted when it cannot."""
    folder = _subject_folder(subjects_root, number)
    copy, temporary = folder / "workspace", folder / "tmp"
    try:
        copy_without_compiled(workspace, copy)
    except OSError as error:
        raise SubjectNotStarted(RunCause.WorkspaceUnusable, f"could not be started: its copy failed: {error}") from error
    try:
        temporary.mkdir()
    except OSError as error:
        raise SubjectNotStarted(RunCause.RunnerFailed, f"could not be started: {error}") from error
    try:
        watch = OpenedFiles(copy)
    except OSError:
        watch = None
    launch = _subject_launch(transport, subjects_root, number, import_paths)
    try:
        process = subprocess.Popen(
            list(launch.argv), cwd=launch.cwd, env={**environment, "TMPDIR": str(temporary), "PYTHONDONTWRITEBYTECODE": "1"},
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=stderr, bufsize=0, start_new_session=True,
        )
    except OSError as error:
        if watch is not None:
            watch.files()
        raise SubjectNotStarted(RunCause.SubjectDidNotStart, f"could not be started: {error}") from error
    return LaunchedSubject(number, process, launch, watch)


def _finish_subject(
    subject: LaunchedSubject, transport: Transport, subjects_root: Path, subjects_file: Path,
) -> frozenset[str] | None:
    """After the subject's process has been killed: run the transport's stop commands, end the watch, write the end
    line and remove the subject's folder. Returns the files of the copy that were opened, or None when not known."""
    _run_stop_commands(transport.stop_commands(subject.launch))
    opened = subject.watch.files() if subject.watch is not None else None
    _note(subjects_file, SUBJECT_ENDED, subject.process.pid, subject.number)
    shutil.rmtree(_subject_folder(subjects_root, subject.number), ignore_errors=True)
    return opened


def _open_own_file(path: Path, flags: int) -> int:
    """A descriptor of the regular file at `path`, never through a link and never waiting on a FIFO. The judge's folder
    is written by sealed tests, and the runner sees the user's home, so a link planted there must not make the runner
    read or write a file of the home (issue #583)."""
    descriptor = os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, 0o600)
    if not stat.S_ISREG(os.fstat(descriptor).st_mode):
        os.close(descriptor)
        raise OSError(errno.EINVAL, "not a regular file", str(path))
    return descriptor


class JudgeFileRefused(Exception):
    """A file of the judge's folder that the runner does not take; the message says why, for a person."""


def _judge_file(path: Path) -> bytes:
    """The bytes of a file of the judge's folder, read through `_open_own_file` and never more than
    MAX_JUDGE_FILE_BYTES of them. Raises OSError when it cannot be read and JudgeFileRefused when it is larger."""
    with open(_open_own_file(path, os.O_RDONLY), "rb") as file:
        data = file.read(MAX_JUDGE_FILE_BYTES + 1)
    if len(data) > MAX_JUDGE_FILE_BYTES:
        raise JudgeFileRefused(f"it is larger than {MAX_JUDGE_FILE_BYTES} bytes")
    return data


def _note(subjects_file: Path, event: str, pid: int, number: int) -> None:
    """Append an event to the subjects file; a subjects file that is no longer a regular file, as a sealed test can
    make it, gets no more lines."""
    try:
        descriptor = _open_own_file(subjects_file, os.O_WRONLY | os.O_APPEND | os.O_CREAT)
    except OSError:
        return
    with open(descriptor, "a", encoding="utf-8") as subjects:
        subjects.write(f"{event} {pid} {number} {time.monotonic()!r}\n")


class ChannelKind(StrEnum):
    """The messages of the channel between a judge and the runner's SubjectKeeper, one JSON object per line.

    The judge asks: Start (no other field), Wait (`number`, `timeout_s`) and Stop (`number`).
    The runner answers: Started (`number`, `pid`, and the subject's standard input and output as two file descriptors
    passed with the line), NotStarted (`cause`, a RunCause, and `text`), Exited (`exit_code`), Running, Stopped, and
    Refused (`reason`), after which it closes the channel.
    """

    Start = "Start"
    Wait = "Wait"
    Stop = "Stop"
    Started = "Started"
    NotStarted = "NotStarted"
    Exited = "Exited"
    Running = "Running"
    Stopped = "Stopped"
    Refused = "Refused"


# The fields of each request besides `kind`, with the one type each must have.
CHANNEL_REQUESTS = {
    ChannelKind.Start: {},
    ChannelKind.Wait: {"number": (int,), "timeout_s": (int, float)},
    ChannelKind.Stop: {"number": (int,)},
}
# The longest a Wait may hold the runner: the time a subject whose wire was closed has to exit.
MAX_WAIT_S = proxy.END_GRACE_S


class ChannelRefused(Exception):
    """A request the SubjectKeeper does not serve; the message is the reason."""


class SubjectKeeper:
    """The runner's side of the channel through which one run's judge has its subjects started (SubjectStarter.Runner).

    It serves `channel`, its end of a pair of connected Unix sockets whose other end only the judge holds, as its file
    descriptor judge_namespaces.KEEPER_FD: there is no path to connect to, so no other process can be served. It
    serves in a thread of its own, from its construction until `stop_serving`. What the judge may ask, and so what a sealed test, which runs in the judge, may ask:
    Start a subject, when none is running: the keeper makes the next number's copy of `workspace`, watches it, and
    starts the subject through `transport` exactly as `transport.launch` says, with `import_paths` and `environment`,
    and hands the judge the subject's standard input and output; the judge names no path, image, command or option.
    Wait up to MAX_WAIT_S for the running subject to exit, and Stop it: its process group is killed, the transport's
    stop commands run, and its folder is removed.
    Anything else is Refused, and the channel is closed: a line that is not JSON, longer than MAX_CHANNEL_LINE_BYTES,
    of another kind or with another field or type, a Start while a subject runs, a Wait or Stop of a number that is not
    the running subject's, and a Wait longer than MAX_WAIT_S.
    The subjects file gets the start and end lines of each subject, as the judge writes them for its own.
    """

    def __init__(
        self, channel: socket.socket, workspace: Path, subjects_root: Path, subjects_file: Path, transport: Transport,
        import_paths: tuple[str, ...], environment: Mapping[str, str], stderr: int,
    ) -> None:
        """`stderr` is a file descriptor for the subjects' standard error, which the keeper duplicates. The keeper
        owns `channel` and closes it."""
        self._channel = channel
        self._workspace = workspace
        self._subjects_root = subjects_root
        self._subjects_file = subjects_file
        self._transport = transport
        self._import_paths = import_paths
        self._environment = dict(environment)
        self._stderr = os.dup(stderr)
        self._started = 0
        self._running: LaunchedSubject | None = None
        self._opened: set[str] | None = set()
        self._closed = False
        self._wake, self._woken = os.pipe()
        self._thread = threading.Thread(target=self._serve, name="blamingo-subject-keeper", daemon=True)
        self._thread.start()

    def stop_serving(self) -> None:
        """Stop answering and return once the keeper's thread has ended. A subject still running stays so."""
        if self._thread.is_alive():
            os.write(self._woken, b"x")
            self._thread.join()

    def close(self) -> None:
        """Stop serving, stop the subject still running, if any, and release what the keeper holds. Once is enough."""
        if self._closed:
            return
        self._closed = True
        self.stop_serving()
        if self._running is not None:
            self._stop()
        for descriptor in (self._wake, self._woken, self._stderr):
            os.close(descriptor)
        self._channel.close()

    def files_opened(self) -> frozenset[str] | None:
        """The files of the workspace that the subjects opened, or None when not known whole, as `_result` reads the
        judge's: a run whose tests ran and that opened no file at all means the watch saw nothing."""
        return frozenset(self._opened) if self._opened else None

    def _serve(self) -> None:
        channel = self._channel
        pending = b""
        while True:
            if len(pending) > MAX_CHANNEL_LINE_BYTES or not self._readable(channel):
                return
            try:
                chunk = channel.recv(MAX_CHANNEL_LINE_BYTES)
            except OSError:
                return
            if not chunk:
                return
            pending += chunk
            while b"\n" in pending:
                line, _, pending = pending.partition(b"\n")
                try:
                    answer, descriptors = self._answer(line)
                except ChannelRefused as refused:
                    self._send(channel, {"kind": ChannelKind.Refused, "reason": str(refused)}, [])
                    try:
                        channel.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                    return
                sent = self._send(channel, answer, descriptors)
                if answer["kind"] is ChannelKind.Started:
                    # The judge holds the only other ends now, so the subject sees the end of its input when the
                    # judge closes it, and the judge sees the end of its output when the subject exits.
                    self._running.process.stdin.close()
                    self._running.process.stdout.close()
                if not sent:
                    return

    def _readable(self, source: socket.socket) -> bool:
        """Whether `source` can be read before stop_serving is called."""
        ready, _, _ = select.select([source, self._wake], [], [])
        return self._wake not in ready

    @staticmethod
    def _send(channel: socket.socket, answer: dict, descriptors: list[int]) -> bool:
        line = json.dumps(answer).encode("utf-8") + b"\n"
        try:
            if descriptors:
                socket.send_fds(channel, [line], descriptors)
            else:
                channel.sendall(line)
        except OSError:
            return False
        return True

    def _answer(self, line: bytes) -> tuple[dict, list[int]]:
        request = self._request(line)
        kind = ChannelKind(request["kind"])
        if kind is ChannelKind.Start:
            if self._running is not None:
                raise ChannelRefused("a subject is running")
            return self._start()
        if self._running is None or request["number"] != self._running.number:
            raise ChannelRefused(f"{request['number']} is not the running subject")
        if kind is ChannelKind.Wait:
            if not 0 <= request["timeout_s"] <= MAX_WAIT_S:
                raise ChannelRefused(f"a wait is from 0 to {MAX_WAIT_S} seconds")
            try:
                return {"kind": ChannelKind.Exited, "exit_code": self._running.process.wait(request["timeout_s"])}, []
            except subprocess.TimeoutExpired:
                return {"kind": ChannelKind.Running}, []
        self._stop()
        return {"kind": ChannelKind.Stopped}, []

    @staticmethod
    def _request(line: bytes) -> dict:
        if len(line) > MAX_CHANNEL_LINE_BYTES:
            raise ChannelRefused("the line is too long")
        try:
            request = json.loads(line)
        except (ValueError, RecursionError):
            raise ChannelRefused("the line is not JSON") from None
        if type(request) is not dict or type(request.get("kind")) is not str or request["kind"] not in CHANNEL_REQUESTS:
            raise ChannelRefused("no such request")
        fields = CHANNEL_REQUESTS[ChannelKind(request["kind"])]
        if set(request) != {"kind", *fields} or any(type(request[name]) not in types for name, types in fields.items()):
            raise ChannelRefused(f"a {request['kind']} has the fields {sorted(fields)}")
        return request

    def _start(self) -> tuple[dict, list[int]]:
        self._started += 1
        try:
            subject = _launch_subject(
                self._workspace, self._subjects_root, self._started, self._transport, self._import_paths,
                self._environment, self._stderr,
            )
        except SubjectNotStarted as failed:
            return {"kind": ChannelKind.NotStarted, "cause": failed.cause, "text": failed.text}, []
        if subject.watch is None:
            self._opened = None
        self._running = subject
        _note(self._subjects_file, SUBJECT_STARTED, subject.process.pid, subject.number)
        return (
            {"kind": ChannelKind.Started, "number": subject.number, "pid": subject.process.pid},
            [subject.process.stdin.fileno(), subject.process.stdout.fileno()],
        )

    def _stop(self) -> None:
        subject, self._running = self._running, None
        subject.process.stdin.close()
        subject.process.stdout.close()
        proxy.GroupLeader(subject.process).kill()
        opened = _finish_subject(subject, self._transport, self._subjects_root, self._subjects_file)
        self._opened = None if opened is None or self._opened is None else self._opened | opened


def _plain_number(field: str) -> bool:
    return field.isascii() and field.isdigit() and len(field) <= MAX_NUMBER_DIGITS


def _subject_events(subjects_file: Path) -> dict[int, dict[str, float]]:
    """Each subject of the subjects file by its number, as the time of each event written for it. A sealed test can
    write the file, so a file that cannot be read or is larger than MAX_JUDGE_FILE_BYTES gives none, and a line that
    is not an event, a pid and a number of plain digits, and a finite time, is left out. The pids are never used: the
    runner signals only processes it started itself (issue #588)."""
    try:
        lines = _judge_file(subjects_file).decode("utf-8", errors="replace").splitlines()
    except (OSError, JudgeFileRefused):
        return {}
    subjects: dict[int, dict[str, float]] = {}
    for line in lines:
        fields = line.split()
        if len(fields) != 4 or not (_plain_number(fields[1]) and _plain_number(fields[2])):
            continue
        try:
            at = float(fields[3])
        except ValueError:
            continue
        if not math.isfinite(at):
            continue
        event, number = fields[0], int(fields[2])
        if event == SUBJECT_STARTED:
            subjects[number] = {event: at}
        elif number in subjects:
            subjects[number][event] = at
    return subjects


def _cause_when_stopped(subjects_file: Path, stopped_at: float) -> RunCause:
    """The cause of a run stopped at its limit at `stopped_at`: SubjectDidNotStart when a subject that had neither
    answered its first request nor ended had been starting longer than a start takes (START_FLOOR_S, START_FACTOR),
    else TimedOut."""
    subjects = _subject_events(subjects_file)
    if not subjects:
        return RunCause.TimedOut
    first = subjects[min(subjects)]
    allowed = START_FLOOR_S
    if SUBJECT_READY in first:
        allowed = max(START_FLOOR_S, START_FACTOR * (first[SUBJECT_READY] - first[SUBJECT_STARTED]))
    starting = [events[SUBJECT_STARTED] for events in subjects.values() if events.keys() == {SUBJECT_STARTED}]
    if any(stopped_at - started > allowed for started in starting):
        return RunCause.SubjectDidNotStart
    return RunCause.TimedOut


class SplitRunner:
    """Runs sealed tests with the judge and the subject in separate processes. It follows `runner.Runner`."""

    def __init__(
        self, transport: Transport, request_timeout_s: float = proxy.DEFAULT_REQUEST_TIMEOUT_S,
        inherits: Inherits = Inherits.WholeEnvironment, import_paths: tuple[str, ...] = (),
        judge_side: JudgeSide | None = None, *, keeps_reports: bool = False,
    ) -> None:
        """Name the transport every subject of a run is started through, the time limit of every single request to
        a subject, what of this process's environment the judge gets, the import paths of the repo's packages, and
        where the judge runs (`JudgeSide`). None gives what this machine can give, `available_judge_side()`, when the
        subjects start through `docker_transport`, and SharedHost through any other transport: a subject of
        `local_transport` runs the change's code on this machine beside the judge, so namespaces of the judge's own
        would not keep two runs apart, and such a run may use any file of this machine, as before.

        The subjects of `docker_transport` are started by this process (SubjectStarter.Runner, SubjectKeeper), and
        their judge holds no supplementary group, so no sealed test can use the Docker daemon (issue #578); it starts
        through sudo in namespaces of its own, and a run whose judge would share the host is refused (`run`).

        With `Inherits.OnlyPlainVariables` the judge's process gets only the variables of `runner.PLAIN_VARIABLES` that
        are set, and `PYTHONDONTWRITEBYTECODE`, so no key or token of a job reaches it; a subject started through
        `local_transport` is the judge's child and gets no more than the judge. A subject started through
        `docker_transport` gets no variable of the host whatever `inherits` says. A job gives OnlyPlainVariables.

        `import_paths` are folders of the workspace, relative to its top, that hold the repo's packages, such as
        `server/src` for a `src/` layout; each is checked with `check_import_path`, and ImportPathRefused is raised
        here for one that is refused.
        A subject imports from the copy's top first and then from each import path of the copy, in the order given.
        The judge counts every top-level module and package name in those folders as a name of the workspace, read
        from the file names as it reads the top's, so a sealed test's `import blamingo_server.github` is a proxy for
        the subject's module and the package's code, with the third-party modules it imports, runs only in the subject.
        The judge's own import path never holds the workspace, a copy of it or an import path, whatever the transport.
        A name of an import path that the judge also imports, the standard library's and the judge's own packages
        among them, is refused as such a name at the top is (`proxy.SubjectFinder.refuse_clash`).
        An import path that is not a folder of the workspace, or that lies outside the workspace once its links are
        resolved, adds nothing.
        No file of an import path is run by the judge or by this process, whatever its name: a sitecustomize.py, a
        usercustomize.py, a .pth file or a conftest.py there runs, if at all, only in a subject.
        Every other guarantee of the split runner holds unchanged.

        With `keeps_reports` the judge also writes down pytest's report of each test that did not pass, and the
        results hold them (`RunResult.reports`); nothing else of a run changes.
        """
        self._keeps_reports = keeps_reports
        self._import_paths = tuple(check_import_path(path) for path in import_paths)
        self._transport = transport
        self._request_timeout_s = request_timeout_s
        self._inherits = inherits
        if judge_side is None:
            judge_side = available_judge_side() if isinstance(transport, DockerTransport) else JudgeSide.SharedHost
        self.judge_side = judge_side
        self._starter = SubjectStarter.Judge if isinstance(transport, LocalTransport) else SubjectStarter.Runner
        # Runs whose judge shares the host go one at a time.
        self._shared_host_runs = threading.Lock()

    def run(
        self, workspace: Path, test_files: Mapping[str, str], timeout_s: float, stop_at: StopAt = StopAt.LastTest,
    ) -> RunResult:
        """Run the test files against the workspace, one fresh subject per test, and say how each test ended.

        The result has the shape of `LocalRunner.run`: the same RunState and TestOutcome, and test ids keyed exactly
        as LocalRunner keys them, with the path as given in `test_files`.
        Nothing is written into `workspace` or beside it, and every temporary folder and process is removed afterwards.

        A test whose body fails is Failed.
        A test whose fixture or set-up fails is Errored; one pytest reports as skipped is Skipped.
        A test is Errored when its subject sends a line that is not valid for the request pending (not JSON, too
        large, too deep, a wrong shape, an unknown kind), exits, or closes its standard output; that subject is ended
        and the next test gets a new one. Such a test is never Passed, even when the sealed test catches the error.
        Completed: every test file was collected, at least one test ran, and every test the judge collected has an
        outcome; with `StopAt.FirstFailure` the judge's pytest gets `-x`, and the tests after the first that is Failed
        or Errored have none.
        CouldNotRun: as for LocalRunner, and also when a subject cannot be started; `detail` says why, and `cause`
        names it: SubjectDidNotStart for a subject whose program did not start or that did not answer its first
        request, the release of NO_HANDLE, which runs none of the change's code; CollectionTimeLimit for a collection
        subject that answered it and then did not answer a request within `request_timeout_s`, which only the change's
        code can take; WireBroken for a collection subject that answered it and then broke the wire otherwise;
        TestsNotCollected for a test file not collected, or no test collected, with the collection subject started
        and its wire whole; WorkspaceUnusable and TestFilePathRefused as for LocalRunner; RunnerFailed for a judge that
        wrote no results, has no outcome for a test it collected, or ended in a way that is not pytest's.
        A run that could not go on because a test's subject did not start keeps the outcomes of the tests that ran
        before, each in a subject that started, so a test that already failed still fails the change.
        A test is Errored also when a single request to its subject is not answered within the runner's
        `request_timeout_s`; that subject is ended, with the transport's `stop_commands`, and the next test gets a new
        one.
        TimedOut: the whole run was stopped after `timeout_s` seconds, judge and subjects together, and the
        `stop_commands` of every subject not yet ended are run. Its cause is SubjectDidNotStart when a subject had
        been starting, without answering its first request, longer than a start takes (`_cause_when_stopped`), and
        TimedOut otherwise.
        Under `docker_transport` a run whose judge would share the host is CouldNotRun with the cause
        JudgeSideNotIsolated and runs nothing: the runner's side is SharedHost, or its namespaces could not be made for
        this run; it never falls back to the shared host. A judge under OwnNamespaces whose own group grants root
        (`_groups_that_grant_root`) is CouldNotRun with the cause RunnerFailed.
        `detail` is text for a person, such as the end of the judge's output. It may quote the sealed tests, so it is
        never shown to a coding agent.
        """
        given_of_path: dict[str, str] = {}
        for given in test_files:
            relative = _inside_relative(given)
            if relative is None:
                return RunResult(RunState.CouldNotRun, {}, f"The test file path {given!r} is absolute or leaves the workspace.",
                                 RunCause.TestFilePathRefused)
            if relative == PurePosixPath("conftest.py"):
                return RunResult(RunState.CouldNotRun, {}, "A sealed test file may not be the judge's own conftest.py.",
                                 RunCause.TestFilePathRefused)
            given_of_path[relative.as_posix()] = given
        if not workspace.is_dir():
            return RunResult(RunState.CouldNotRun, {}, f"The workspace {workspace} is not a folder.", RunCause.WorkspaceUnusable)
        try:
            transport_plan = _transport_plan(self._transport)
        except TypeError:
            return RunResult(RunState.CouldNotRun, {}, "The transport is not one of TRANSPORTS, so the judge cannot use it.",
                             RunCause.RunnerFailed)

        hide_environment()
        if self.judge_side is JudgeSide.OwnNamespaces:
            if os.getgid() in _groups_that_grant_root():
                return RunResult(RunState.CouldNotRun, {},
                                 "The judge's own group grants root, such as one that opens the Docker socket, and no step "
                                 "drops it.", RunCause.RunnerFailed)
            try:
                return self._judged(workspace, test_files, given_of_path, transport_plan, timeout_s, stop_at,
                                    JudgeSide.OwnNamespaces)
            except NamespacesNotMade as failed:
                return RunResult(RunState.CouldNotRun, {},
                                 f"The judge's namespaces could not be made, and it never shares the host.\n{failed}",
                                 RunCause.JudgeSideNotIsolated)
        if self._starter is SubjectStarter.Runner:
            return RunResult(RunState.CouldNotRun, {},
                             "This machine cannot give the judge namespaces of its own (sudo without a password and "
                             "unshare), and under docker_transport it never shares the host.",
                             RunCause.JudgeSideNotIsolated)
        with self._shared_host_runs:
            return self._judged(workspace, test_files, given_of_path, transport_plan, timeout_s, stop_at,
                                JudgeSide.SharedHost)

    def _judged(
        self, workspace: Path, test_files: Mapping[str, str], given_of_path: Mapping[str, str], transport_plan: dict,
        timeout_s: float, stop_at: StopAt, side: "JudgeSide",
    ) -> RunResult:
        """One run of the judge on `side`, as `run` says. Raises NamespacesNotMade when under OwnNamespaces the judge
        never started: sudo, unshare or judge_namespaces ended before it wrote judge_namespaces.STARTED_LINE."""
        own_namespaces = side is JudgeSide.OwnNamespaces
        with (
            tempfile.TemporaryDirectory(prefix="blamingo-judge-", ignore_cleanup_errors=True) as judge_scratch,
            tempfile.TemporaryDirectory(prefix="blamingo-subjects-", ignore_cleanup_errors=True) as subjects_root,
        ):
            scratch = Path(judge_scratch)
            folder = scratch / "judge"
            for given, source in test_files.items():
                target = folder / _inside_relative(given)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(source, encoding="utf-8")
            plan_file, results_file, subjects_file = scratch / "plan.json", scratch / "results.json", scratch / "subjects.txt"
            reports_file = scratch / "reports.json"
            import_paths = _import_paths_in(workspace, self._import_paths)
            sealed = [PurePosixPath(path) for path in given_of_path]
            plan_file.write_text(json.dumps({
                "folder": os.path.realpath(folder),
                "sealed": sorted(given_of_path),
                "workspace": str(workspace.resolve()),
                "workspace_names": sorted(_workspace_names(workspace, import_paths, sealed)),
                "import_paths": list(import_paths),
                "auditor_package": AUDITOR_PACKAGE,
                "subjects_started_by": self._starter,
                "keeper": judge_namespaces.KEEPER_FD if self._starter is SubjectStarter.Runner else None,
                "transport": transport_plan,
                "subjects_root": subjects_root,
                "results": str(results_file),
                "reports": str(reports_file) if self._keeps_reports else None,
                "subjects": str(subjects_file),
                "request_timeout_s": self._request_timeout_s,
            }), encoding="utf-8")
            package_folder = Path(__file__).resolve().parent
            (folder / "conftest.py").write_text(CONFTEST.format(
                plan=str(plan_file), package=JUDGE_PACKAGE, package_init=str(package_folder / "__init__.py"),
                package_folder=str(package_folder),
            ), encoding="utf-8")
            ini = scratch / "pytest.ini"
            ini.write_text("[pytest]\n", encoding="utf-8")

            output = scratch / "output.txt"
            command = [
                sys.executable, "-m", "pytest", *given_of_path, "-c", str(ini), f"--rootdir={folder}",
                f"--confcutdir={folder}", "-p", "no:cacheprovider", "--color=no", "--code-highlight=no", "-q",
                *stop_flags(stop_at),
            ]
            inherited = os.environ if self._inherits is Inherits.WholeEnvironment else plain_environment()
            home = scratch / "home"
            home.mkdir()
            environment = {
                **proxy.without_pytest_variables(inherited), "PYTHONDONTWRITEBYTECODE": "1", "HOME": str(home),
                # The docker client that starts the subjects reads its settings where it read them before HOME was
                # the run's own.
                "DOCKER_CONFIG": os.environ.get("DOCKER_CONFIG") or str(Path.home() / ".docker"),
            }
            helper_plan = None
            judge_command = command
            if own_namespaces:
                environment["TMPDIR"] = "/tmp"
                # Every other mount is read only for the judge, so a sealed test cannot change a file a later process
                # of the user runs, nor the workspace a later run's subjects are copied from (issue #583).
                writable = {str(scratch)} | ({subjects_root} if self._starter is SubjectStarter.Judge else set())
                read_only = {str(workspace), str(package_folder), sys.prefix, sys.base_prefix,
                             *_folders_of_links(sys.executable)}
                binds, stay_writable = _namespace_binds(
                    scratch, {os.path.realpath(path) for path in writable}, {os.path.realpath(path) for path in read_only},
                )
                helper_plan = json.dumps({
                    "loopback": True, "own_proc": True, "binds": binds, "read_only": True, "writable": stay_writable,
                    "keeper": self._starter is SubjectStarter.Runner,
                    "cwd": str(folder), "argv": command, "environment": environment,
                }).encode("utf-8") + b"\n"
                # -S: no site, so no .pth file of the environment runs as root.
                judge_command = [*NAMESPACES_COMMAND, sys.executable, "-I", "-S", "-c", JUDGE_NAMESPACES_SOURCE]
            else:
                (scratch / "tmp").mkdir()
                environment["TMPDIR"] = str(scratch / "tmp")
                judge_command = [sys.executable, "-I", "-S", "-c", JUDGE_PARENT_SOURCE, *command]
            keeper = None
            # The plan, then the keeper's channel, on the helper's standard input: never a file another process could
            # change, and no path another process could connect to.
            runner_end, judge_end = socket.socketpair() if own_namespaces else (None, None)
            # The output is read back through this same descriptor, never by its path, which a sealed test may make a
            # link to a file of the user's home.
            with output.open("w+b") as sink:
                try:
                    # A session of its own, so a timeout can kill the judge with whatever it started in its group.
                    process = subprocess.Popen(
                        judge_command, cwd=folder, env=environment,
                        stdin=judge_end if judge_end is not None else subprocess.DEVNULL, stdout=sink,
                        stderr=subprocess.STDOUT, start_new_session=True,
                    )
                    if judge_end is not None:
                        judge_end.close()
                        try:
                            runner_end.sendall(helper_plan)
                        except OSError:
                            pass
                        if self._starter is SubjectStarter.Runner:
                            keeper = SubjectKeeper(
                                runner_end, workspace, Path(subjects_root), subjects_file, self._transport,
                                import_paths, environment, sink.fileno(),
                            )
                        else:
                            runner_end.close()
                    try:
                        exit_code = process.wait(timeout=timeout_s)
                    except subprocess.TimeoutExpired:
                        stopped_at = time.monotonic()
                        _stop_judge(process, side)
                        if keeper is not None:
                            keeper.stop_serving()
                        cause = _cause_when_stopped(subjects_file, stopped_at)
                        starting = ", while a subject was starting" if cause is RunCause.SubjectDidNotStart else ""
                        return RunResult(RunState.TimedOut, {}, f"Stopped after {timeout_s} seconds{starting}.\n{_judge_tail(sink)}",
                                         cause)
                finally:
                    if keeper is not None:
                        keeper.close()
                    elif runner_end is not None:
                        runner_end.close()
                if own_namespaces and not _judge_started(sink):
                    raise NamespacesNotMade(_judge_tail(sink))
                result = _result(exit_code, results_file, given_of_path, _judge_tail(sink), stop_at)
            if self._keeps_reports:
                result = dataclasses.replace(result, reports=_kept_reports(reports_file, given_of_path))
            if keeper is not None and result.state is RunState.Completed:
                result = dataclasses.replace(result, files_opened=keeper.files_opened())
            return result


def _judge_started(output: BinaryIO) -> bool:
    """Whether judge_namespaces got as far as starting the judge: it writes STARTED_LINE first, before the judge."""
    return os.pread(output.fileno(), len(judge_namespaces.STARTED_LINE), 0) == judge_namespaces.STARTED_LINE


def _judge_tail(output: BinaryIO) -> str:
    """The end of the judge's output, as `runner._tail` gives it, without judge_namespaces.STARTED_LINE."""
    size = os.fstat(output.fileno()).st_size
    start = max(0, size - DETAIL_CHARS - len(judge_namespaces.STARTED_LINE))
    data = os.pread(output.fileno(), size - start, start)
    if start == 0:
        data = data.removeprefix(judge_namespaces.STARTED_LINE)
    return data[-DETAIL_CHARS:].decode("utf-8", errors="replace")


# The causes a judge writes for its faults: those of SubjectNotStarted, a subject that could not be started, and a
# test it could not serve.
JUDGE_FAULT_CAUSES = frozenset({
    RunCause.SubjectDidNotStart, RunCause.WorkspaceUnusable, RunCause.RunnerFailed, RunCause.CallbacksBeyondLimit,
})


@dataclass(frozen=True)
class JudgeResults:
    """The judge's results file, as `Judge.pytest_sessionfinish` writes it: the node ids collected, the outcome of each
    test that ran, the node ids of the files not collected, how the collection subject's connection ended and why it
    broke, the judge's faults as (cause, text), and the workspace's files the subjects opened (None: not known)."""

    collected: tuple[str, ...]
    outcomes: Mapping[str, TestOutcome]
    collection_errors: tuple[str, ...]
    collection_subject: proxy.ConnectionState | None
    collection_break: proxy.BreakReason | None
    faults: tuple[tuple[RunCause, str], ...]
    opened: tuple[str, ...] | None


def _texts(value: object, name: str) -> tuple[str, ...]:
    if type(value) is not list or any(type(item) is not str for item in value):
        raise JudgeFileRefused(f"{name} is not a list of texts")
    return tuple(value)


def _member_or_none(value: object, kind: type[StrEnum], name: str) -> StrEnum | None:
    if value is None:
        return None
    if type(value) is not str or value not in set(kind):
        raise JudgeFileRefused(f"{name} is neither null nor one of {', '.join(kind)}")
    return kind(value)


def _judge_results(data: bytes) -> JudgeResults:
    """The results file's content checked whole against the shape the judge writes. Raises JudgeFileRefused, naming
    the first part that differs, for anything else: a sealed test can rewrite the file after the judge (issue #588)."""
    try:
        results = json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError):
        raise JudgeFileRefused("it is not JSON in UTF-8") from None
    fields = {field.name for field in dataclasses.fields(JudgeResults)}
    if type(results) is not dict or set(results) != fields:
        raise JudgeFileRefused(f"the fields are not those the judge writes, {', '.join(sorted(fields))}")
    outcomes = results["outcomes"]
    if type(outcomes) is not dict or any(type(outcome) is not str for outcome in outcomes.values()):
        raise JudgeFileRefused("outcomes is not an object of texts")
    if any(outcome not in set(TestOutcome) for outcome in outcomes.values()):
        raise JudgeFileRefused(f"an outcome is not one of {', '.join(TestOutcome)}")
    faults = results["faults"]
    if type(faults) is not list or any(type(fault) is not list or len(fault) != 2 or type(fault[1]) is not str
                                       for fault in faults):
        raise JudgeFileRefused("faults is not a list of a cause and a text each")
    if any(fault[0] not in JUDGE_FAULT_CAUSES for fault in faults):
        raise JudgeFileRefused(f"a fault's cause is not one a judge writes, {', '.join(sorted(JUDGE_FAULT_CAUSES))}")
    return JudgeResults(
        collected=_texts(results["collected"], "collected"),
        outcomes={node_id: TestOutcome(outcome) for node_id, outcome in outcomes.items()},
        collection_errors=_texts(results["collection_errors"], "collection_errors"),
        collection_subject=_member_or_none(results["collection_subject"], proxy.ConnectionState, "collection_subject"),
        collection_break=_member_or_none(results["collection_break"], proxy.BreakReason, "collection_break"),
        faults=tuple((RunCause(cause), text) for cause, text in faults),
        opened=None if results["opened"] is None else _texts(results["opened"], "opened"),
    )


def _result(
    exit_code: int, results_file: Path, given_of_path: Mapping[str, str], detail: str, stop_at: StopAt,
) -> RunResult:
    """The run's result from the judge's results file. The cause of a run that could not run is told in this order: a
    results file that is missing or not of the judge's shape, a fault of the judge (the first one written), a
    collection subject that broke the wire, a test file not collected, and a judge that ended in a way that is not
    pytest's. Under `StopAt.FirstFailure` a test collected after one that is Failed or Errored may have no outcome."""
    try:
        results = _judge_results(_judge_file(results_file))
    except OSError:
        return RunResult(RunState.CouldNotRun, {}, f"The judge ended with exit code {exit_code} and wrote no results.\n{detail}",
                         RunCause.RunnerFailed)
    except JudgeFileRefused as refused:
        return RunResult(RunState.CouldNotRun, {},
                         f"The judge ended with exit code {exit_code}, and its results file was refused: {refused}.\n{detail}",
                         RunCause.RunnerFailed)
    if results.faults:
        cause, _ = results.faults[0]
        ran = {}
        for node_id, outcome in results.outcomes.items():
            path, _, rest = node_id.partition("::")
            if path in given_of_path:
                ran[f"{given_of_path[path]}::{rest}"] = outcome
        return RunResult(RunState.CouldNotRun, ran, "\n".join(text for _, text in results.faults) + f"\n{detail}", cause)
    if results.collection_subject is not proxy.ConnectionState.Ended:
        # It answered its first request, so a request it then left unanswered was running the change's code.
        if results.collection_break is proxy.BreakReason.NoAnswer:
            return RunResult(RunState.CouldNotRun, {}, f"The collection subject did not answer in time.\n{detail}",
                             RunCause.CollectionTimeLimit)
        return RunResult(RunState.CouldNotRun, {}, f"The collection subject broke the wire.\n{detail}", RunCause.WireBroken)
    # The collection subject answered its first request and its wire held, so a file not collected is the code's.
    if results.collection_errors:
        return RunResult(RunState.CouldNotRun, {}, f"A test file could not be collected.\n{detail}", RunCause.TestsNotCollected)
    if exit_code not in (0, 1):
        return RunResult(RunState.CouldNotRun, {}, f"The judge ended with exit code {exit_code}.\n{detail}", RunCause.RunnerFailed)
    if not results.collected:
        return RunResult(RunState.CouldNotRun, {}, f"No test was collected.\n{detail}", RunCause.TestsNotCollected)
    outcomes = {}
    failed = False
    for node_id in results.collected:
        path, _, rest = node_id.partition("::")
        outcome = results.outcomes.get(node_id)
        if outcome is None and failed and stop_at is StopAt.FirstFailure:
            # pytest's -x ran no test after the first that failed.
            continue
        if path not in given_of_path or outcome is None:
            return RunResult(RunState.CouldNotRun, {}, f"The judge has no outcome for {node_id}.\n{detail}", RunCause.RunnerFailed)
        outcomes[f"{given_of_path[path]}::{rest}"] = outcome
        failed = failed or outcome in (TestOutcome.Failed, TestOutcome.Errored)
    # A run whose tests ran and that opened no file of the workspace means the watch saw nothing, not that nothing was
    # read, so it is not known.
    known = bool(results.opened)
    return RunResult(RunState.Completed, outcomes, detail, RunCause.Ran,
                     files_opened=frozenset(results.opened) if known else None)


def _kept_reports(reports_file: Path, given_of_path: Mapping[str, str]) -> dict[str, str]:
    """The reports the judge wrote, by test id as the outcomes are keyed; none when the file is missing or not of the
    judge's shape, which a sealed test can make it, since they decide nothing."""
    try:
        reports = json.loads(_judge_file(reports_file).decode("utf-8"))
    except (OSError, JudgeFileRefused, ValueError, RecursionError):
        return {}
    if type(reports) is not dict or any(type(text) is not str for text in reports.values()):
        return {}
    kept = {}
    for node_id, text in reports.items():
        path, colons, rest = node_id.partition("::")
        kept[f"{given_of_path.get(path, path)}{colons}{rest}"] = text
    return kept


def _cut(text: str, limit: int) -> str:
    """The text, with its middle left out when it is longer than `limit` characters."""
    if len(text) <= limit:
        return text
    half = limit // 2
    return f"{text[:half]}\n... {len(text) - 2 * half} characters left out ...\n{text[len(text) - half:]}"


def _outcome_of(report: pytest.TestReport) -> TestOutcome:
    if report.passed:
        return TestOutcome.Passed
    if report.failed and report.when == "call":
        return TestOutcome.Failed
    if report.skipped:
        return TestOutcome.Skipped
    return TestOutcome.Errored


class SealedFinder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    """The import finder through which the judge imports the sealed test files: from memory, never from disk.

    Every module whose file lies in the judge's folder is claimed: a sealed file is run from the source the judge read
    before any subject started, with pytest's assertion rewriting, and any other file there, such as an `__init__.py`
    or a module a subject wrote, raises ImportError, so its test file is not collected and the run is CouldNotRun.
    A sealed module's import statements pass through `SubjectFinder.refuse_clash`.
    """

    def __init__(self, folder: str, sources: Mapping[str, bytes], config: pytest.Config, names: proxy.SubjectFinder) -> None:
        """`folder` is the judge's folder with its links resolved, and `sources` the sealed files by absolute path."""
        self._folder = folder
        self._sources = sources
        self._config = config

        def sealed_import(name, globals=None, locals=None, fromlist=(), level=0):
            if level == 0:
                names.refuse_clash(name)
            return builtins.__import__(name, globals, locals, fromlist, level)

        self._builtins = {**vars(builtins), "__import__": sealed_import}
        for path, source in sources.items():
            # No modification time, so pytest's tracebacks quote the sealed source and never what is on disk now.
            linecache.cache[path] = (len(source), None, source.decode("utf-8").splitlines(True), path)

    def find_spec(self, fullname: str, path: object, target: ModuleType | None = None) -> ModuleSpec | None:
        """A spec served from memory for a sealed file; None for a module outside the judge's folder."""
        spec = importlib.machinery.PathFinder.find_spec(fullname, path)
        if spec is None or spec.origin is None:
            return None
        origin = os.path.abspath(spec.origin)
        if not origin.startswith(self._folder + os.sep):
            return None
        if origin not in self._sources:
            raise ImportError(f"{origin} is in the judge's folder but is not a sealed file.")
        return importlib.util.spec_from_file_location(
            fullname, origin, loader=self, submodule_search_locations=spec.submodule_search_locations,
        )

    def create_module(self, spec: ModuleSpec) -> None:
        return None

    def exec_module(self, module: ModuleType) -> None:
        origin = module.__spec__.origin
        source = self._sources[origin]
        tree = ast.parse(source, filename=origin)
        rewrite_asserts(tree, source, origin, self._config)
        module.__builtins__ = self._builtins
        exec(compile(tree, origin, "exec", dont_inherit=True), module.__dict__)


@dataclass(eq=False)
class SubjectNotStarted(Exception):
    """A subject could not be started or did not answer its first request. `cause` is a RunCause, `text` the end of a
    sentence for a person."""

    cause: RunCause
    text: str


class RunnerUnreachable(Exception):
    """The judge's channel to the runner's SubjectKeeper failed, or the keeper refused a request; the message says
    which."""


class RunnerChannel:
    """The judge's end of the channel to the runner's SubjectKeeper (SubjectStarter.Runner): the connected socket the
    judge got as its file descriptor judge_namespaces.KEEPER_FD, taken at the first request and made not inheritable,
    so no process the judge or a sealed test starts holds it."""

    def __init__(self, descriptor: int | None) -> None:
        if descriptor is not None:
            os.set_inheritable(descriptor, False)
        self._descriptor = descriptor
        self._socket: socket.socket | None = None
        self._pending = b""

    def start(self) -> tuple[int, int, BinaryIO, BinaryIO, "KeptSubject"]:
        """Have the runner start the next subject, and give its number, its process's pid, its standard input and
        output, and its process as a Connection sees it. Raises SubjectNotStarted when it was not started."""
        try:
            answer, descriptors = self.ask({"kind": ChannelKind.Start}, descriptors=2)
        except RunnerUnreachable as error:
            raise SubjectNotStarted(RunCause.RunnerFailed, f"could not be started: {error}") from None
        if answer.get("kind") == ChannelKind.NotStarted and answer.get("cause") in set(RunCause):
            raise SubjectNotStarted(RunCause(answer["cause"]), str(answer.get("text")))
        number, pid = answer.get("number"), answer.get("pid")
        if answer.get("kind") != ChannelKind.Started or type(number) is not int or type(pid) is not int or len(descriptors) != 2:
            for descriptor in descriptors:
                os.close(descriptor)
            raise SubjectNotStarted(RunCause.RunnerFailed, f"could not be started: the runner answered {answer!r}")
        to_subject, from_subject = (os.fdopen(descriptor, mode, buffering=0) for descriptor, mode in zip(descriptors, ("wb", "rb")))
        return number, pid, to_subject, from_subject, KeptSubject(self, number)

    def ask(self, request: dict, descriptors: int = 0) -> tuple[dict, list[int]]:
        """Send one request and give the runner's answer with the file descriptors passed with it, at most
        `descriptors`. Raises RunnerUnreachable when the channel fails, the answer is not a JSON object, or the
        runner refused."""
        received: list[int] = []
        try:
            if self._socket is None:
                if self._descriptor is None:
                    raise OSError("this judge has no channel to the runner")
                self._socket = socket.socket(fileno=self._descriptor)
                self._socket.set_inheritable(False)
            self._socket.sendall(json.dumps(request).encode("utf-8") + b"\n")
            while b"\n" not in self._pending:
                data, passed, _, _ = socket.recv_fds(self._socket, MAX_CHANNEL_LINE_BYTES, max(descriptors, 1))
                for descriptor in passed:
                    os.set_inheritable(descriptor, False)
                received += passed
                if not data:
                    raise OSError("the runner closed the channel")
                self._pending += data
            line, _, self._pending = self._pending.partition(b"\n")
            answer = json.loads(line)
            if type(answer) is not dict:
                raise ValueError(f"the runner answered {line!r}")
            if answer.get("kind") == ChannelKind.Refused:
                raise ValueError(f"the runner refused: {answer.get('reason')}")
        except (OSError, ValueError, RecursionError) as error:
            for descriptor in received:
                os.close(descriptor)
            raise RunnerUnreachable(str(error)) from None
        return answer, received


class KeptSubject:
    """A subject the runner's SubjectKeeper started, as the judge's Connection sees its process (proxy.SubjectProcess):
    each wait and the kill are requests to the runner."""

    def __init__(self, channel: RunnerChannel, number: int) -> None:
        self._channel = channel
        self._number = number
        self._stopped = False

    def wait(self, timeout: float | None = None) -> int:
        """The subject's exit status once it has exited, asking the runner to wait up to `timeout` seconds, at most
        MAX_WAIT_S; raises subprocess.TimeoutExpired when it has not, or the runner cannot tell."""
        if self._stopped:
            return -signal.SIGKILL
        limit = MAX_WAIT_S if timeout is None else min(max(timeout, 0.0), MAX_WAIT_S)
        try:
            answer, _ = self._channel.ask({"kind": ChannelKind.Wait, "number": self._number, "timeout_s": limit})
        except RunnerUnreachable:
            answer = {}
        if answer.get("kind") == ChannelKind.Exited and type(answer.get("exit_code")) is int:
            return answer["exit_code"]
        raise subprocess.TimeoutExpired(f"subject {self._number}", limit)

    def kill(self) -> None:
        """Have the runner stop the subject, once."""
        if self._stopped:
            return
        self._stopped = True
        try:
            self._channel.ask({"kind": ChannelKind.Stop, "number": self._number})
        except RunnerUnreachable:
            pass


class Judge:
    """The pytest plugin of the judge: it starts and ends every subject and records how each test ended.

    Through collection the collection subject runs; through each test's set-up, call and tear-down, its own subject.
    A test's outcome is the worst of its set-up, call and tear-down as LocalRunner ranks them, and Errored whenever its
    subject broke the wire.
    """

    def __init__(self, plan_file: Path, config: pytest.Config) -> None:
        plan = json.loads(plan_file.read_text(encoding="utf-8"))
        folder = plan["folder"]
        sources = {os.path.join(folder, path): Path(folder, path).read_bytes() for path in plan["sealed"]}
        judge_parent.become_subreaper()
        transport = plan["transport"]
        self._transport = TRANSPORTS[transport["name"]](**transport["fields"])
        self._starter = SubjectStarter(plan["subjects_started_by"])
        self._keeper = RunnerChannel(plan["keeper"])
        self._workspace = Path(plan["workspace"])
        self._import_paths = tuple(plan["import_paths"])
        self._subjects_root = Path(plan["subjects_root"])
        self._results_file = Path(plan["results"])
        self._reports_file = None if plan["reports"] is None else Path(plan["reports"])
        self._reports: dict[str, str] = {}
        self._reports_left = REPORTS_CHARS
        self._subjects_file = Path(plan["subjects"])
        self._request_timeout_s = plan["request_timeout_s"]
        # Before any sealed file is imported, so every change a sealed test makes to it reaches each subject.
        self._environment = proxy.without_pytest_variables(os.environ)
        self._started = 0
        # The running subject's connection, and the subject itself when the judge started it (SubjectStarter.Judge).
        self._running: tuple[proxy.Connection, LaunchedSubject | None] | None = None
        # The files of the workspace any subject this judge started opened; None once that cannot be told whole.
        self._opened: set[str] | None = set()
        self._collection_state: proxy.ConnectionState | None = None
        self._collection_break: proxy.BreakReason | None = None
        self._collection_errors: list[str] = []
        self._collected: list[str] = []
        self._faults: list[list[str]] = []
        self._without_outcome: set[str] = set()
        self._worst: dict[str, TestOutcome] = {}
        self._broken: set[str] = set()
        self._outcomes: dict[str, TestOutcome] = {}
        names = proxy.SubjectFinder(frozenset(plan["workspace_names"]), plan["auditor_package"])
        sys.meta_path.insert(0, names)
        sys.meta_path.insert(0, SealedFinder(folder, sources, config, names))

    def _start(self) -> proxy.Connection:
        """Start the next subject on a fresh copy and see it answer its first request, the release of NO_HANDLE.
        Raises SubjectNotStarted, with the subject ended, when it cannot."""
        if self._starter is SubjectStarter.Runner:
            number, pid, to_subject, from_subject, process = self._keeper.start()
            launched = None
        else:
            self._started += 1
            number = self._started
            environment = proxy.without_pytest_variables(os.environ)
            launched = _launch_subject(self._workspace, self._subjects_root, number, self._transport,
                                       self._import_paths, environment, None)
            if launched.watch is None:
                self._opened = None
            pid, to_subject, from_subject = launched.process.pid, launched.process.stdin, launched.process.stdout
            process = proxy.GroupLeader(launched.process)
            _note(self._subjects_file, SUBJECT_STARTED, pid, number)
        connection = proxy.Connection(to_subject, from_subject, process=process, request_timeout_s=self._request_timeout_s,
                                      environment=self._environment)
        self._running = (connection, launched)
        try:
            connection.request(subject.Kind.Release, {"target": NO_HANDLE})
        except proxy.SubjectBroken as broken:
            self._end()
            raise SubjectNotStarted(RunCause.SubjectDidNotStart,
                                    f"did not answer its first request: {broken.reason}") from None
        _note(self._subjects_file, SUBJECT_READY, pid, number)
        return connection

    def _end(self) -> proxy.Connection | None:
        """End the running subject, if any, and give its connection, whose state and break reason are then final."""
        proxy.enter_phase(proxy.Phase.Idle, None)
        if self._running is None:
            return None
        connection, launched = self._running
        self._running = None
        connection.end()
        judge_parent.kill_descendants(os.getpid())
        judge_parent.reap_children()
        if launched is not None:
            opened = _finish_subject(launched, self._transport, self._subjects_root, self._subjects_file)
            self._opened = None if opened is None or self._opened is None else self._opened | opened
        return connection

    @pytest.hookimpl(wrapper=True)
    def pytest_collection(self, session: pytest.Session):
        try:
            proxy.enter_phase(proxy.Phase.Collecting, self._start())
        except SubjectNotStarted as failed:
            self._faults.append([failed.cause, f"The collection subject {failed.text}"])
        try:
            return (yield)
        finally:
            ended = self._end()
            if ended is not None:
                self._collection_state, self._collection_break = ended.state, ended.reason

    def pytest_collectreport(self, report: pytest.CollectReport) -> None:
        if report.failed:
            self._collection_errors.append(report.nodeid)
            self._keep_report(report.nodeid, report.longreprtext)

    def _keep_report(self, node_id: str, text: str) -> None:
        if self._reports_file is None:
            return
        kept = _cut(text, min(REPORT_CHARS, self._reports_left))
        self._reports_left = max(0, self._reports_left - len(kept))
        self._reports[node_id] = self._reports.get(node_id, "") + kept + "\n"

    def pytest_collection_finish(self, session: pytest.Session) -> None:
        self._collected = [item.nodeid for item in session.items]

    @pytest.hookimpl(tryfirst=True)
    def pytest_pycollect_makeitem(self, collector: pytest.Collector, name: str, obj: object) -> list | None:
        # An object of the change is never a test of the judge, and asking it would run the change's code.
        if isinstance(obj, proxy.Proxy) or (isinstance(obj, type) and issubclass(obj, proxy.RemoteError)):
            return []
        return None

    @pytest.hookimpl(tryfirst=True)
    def pytest_runtest_setup(self, item: pytest.Item) -> None:
        try:
            proxy.enter_phase(proxy.Phase.Testing, self._start())
        except SubjectNotStarted as failed:
            self._faults.append([failed.cause, f"The subject of {item.nodeid} {failed.text}"])
            self._without_outcome.add(item.nodeid)
            raise

    @pytest.hookimpl(wrapper=True)
    def pytest_runtest_teardown(self, item: pytest.Item, nextitem: pytest.Item | None):
        try:
            return (yield)
        finally:
            ended = self._end()
            if ended is not None and ended.reason is proxy.BreakReason.CallbacksBeyondLimit:
                self._faults.append([RunCause.CallbacksBeyondLimit,
                                     f"The subject of {item.nodeid} called the judge from more of the change's own "
                                     f"threads at once than the judge serves ({proxy.MAX_OPEN_CALLBACKS} callbacks, "
                                     f"{proxy.MAX_OPEN_CALLBACK_BYTES} bytes), so the test was not judged."])
                self._without_outcome.add(item.nodeid)
            elif ended is not None and ended.state is proxy.ConnectionState.Broken:
                self._broken.add(item.nodeid)
                self._keep_report(item.nodeid, f"The process that ran the change's code broke the wire: {ended.reason}.")
            if ended is not None and ended.callbacks_running():
                # Its function could still change what a later test sees, so none runs.
                self._faults.append([RunCause.CallbacksBeyondLimit,
                                     f"A call from the change's own threads into a function of {item.nodeid} still "
                                     f"ran after its test ended and was stopped ({proxy.CALLBACK_END_GRACE_S} s to "
                                     f"finish, {proxy.CALLBACK_STOP_S} s to stop), so no later test was run."])
                item.session.shouldstop = "a callback of an earlier test still runs"

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        outcome = _outcome_of(report)
        self._worst[report.nodeid] = max(self._worst.get(report.nodeid, outcome), outcome, key=OUTCOME_SEVERITY.index)
        if self._reports_file is not None and outcome is not TestOutcome.Passed:
            sections = "".join(f"\n{title}:\n{_cut(text, REPORT_CHARS // 4)}" for title, text in report.sections)
            self._keep_report(report.nodeid, f"{report.longreprtext}\n{sections}")
        # A test whose subject did not start showed nothing of the change, and one the judge could not serve is not
        # judged, so neither has an outcome.
        if report.when == "teardown" and report.nodeid not in self._without_outcome:
            broken = report.nodeid in self._broken
            self._outcomes[report.nodeid] = TestOutcome.Errored if broken else self._worst[report.nodeid]

    def pytest_sessionfinish(self, session: pytest.Session) -> None:
        self._end()
        self._results_file.write_text(json.dumps({
            "collected": self._collected,
            "outcomes": self._outcomes,
            "collection_errors": self._collection_errors,
            "collection_subject": self._collection_state,
            "collection_break": self._collection_break,
            "faults": self._faults,
            "opened": None if self._opened is None else sorted(self._opened),
        }), encoding="utf-8")
        if self._reports_file is not None:
            self._reports_file.write_text(json.dumps(self._reports), encoding="utf-8")
