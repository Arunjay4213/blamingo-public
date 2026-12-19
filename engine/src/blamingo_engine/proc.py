import os
import select
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import BinaryIO


class Finish(StrEnum):
    EXITED = "Exited"
    TIMED_OUT = "TimedOut"
    CANCELLED = "Cancelled"


@dataclass(frozen=True)
class Result:
    finish: Finish
    exit_code: int
    stdout: str
    stderr: str
    seconds: float


# Every program `run` starts is started through this, which asks Linux to kill the program with SIGKILL when the
# engine process dies, and then becomes the program (exec keeps the request). The program is in a session of its own,
# so no signal to the engine reaches it, and without this a SIGKILL of the engine (`kill -9`, the out-of-memory killer),
# which no `finally` sees, left a Claude Code session running and paying, charged to no cap. The request ends with the
# engine's thread that started the program, and `run` waits in that thread until the program ends. A `preexec_fn`
# would do the same before exec, and is not safe in a process with threads. 1 is PR_SET_PDEATHSIG, 9 SIGKILL.
DIE_WITH_ENGINE = """\
import ctypes, os, sys
if ctypes.CDLL(None, use_errno=True).prctl(1, 9) != 0:
    sys.exit(f"prctl(PR_SET_PDEATHSIG) failed: {os.strerror(ctypes.get_errno())}")
if os.getppid() != int(sys.argv[1]):
    sys.exit("the engine ended before the program started")
try:
    os.execvp(sys.argv[2], sys.argv[2:])
except OSError as e:
    sys.stderr.write(f"{sys.argv[2]}: {e}\\n")
    os._exit(127)
"""
# How long the output is still read after the program and its process group ended. A process that left the group
# (`setsid`) and still holds the output open is not waited for longer.
DRAIN_SECONDS = 10.0


class Stopped(Exception):
    """The command was stopped (STOP) while the program ran, so the program was killed and its end means nothing."""


# Set at a stop signal, by the engine's handler (stop_on_signals) or by validate's own. Every `run` in every thread then
# kills its program as at a cancel and raises Stopped, and starts none, so no caller can take a killed program's end
# for a result, such as a timeout of a test run or a failed image build. One event for the process, because a signal is
# to the process: a `cancel` passed down would have to reach every function that starts a container or a model call.
STOP = threading.Event()


def _collect(stream: BinaryIO, chunks: list[bytes], mirror: BinaryIO | None, done: threading.Event) -> None:
    try:
        while not done.is_set() and (chunk := os.read(stream.fileno(), 65536)):
            chunks.append(chunk)
            if mirror is not None:
                mirror.write(chunk)
                mirror.flush()
    finally:
        # Closed here and not by `run`: a reader still in `os.read` would read whatever file took the number next.
        stream.close()


def _ended(pidfd: int, seconds: float) -> bool:
    """Whether the program ended within `seconds`, without reaping it: until it is reaped its pid, which is its group's
    id, cannot be given to another process, so killing the group cannot reach another program."""
    return bool(select.select([pidfd], [], [], seconds)[0])


def check_python() -> None:
    """Refuse to start where `run` cannot wait for a program: it waits on `os.pidfd_open`, which a Python built without
    the pidfd_open system call lacks (the uv Python on WSL2, issue #256). Without this the command started and failed
    at its first program, with its work half done."""
    if getattr(os, "pidfd_open", None) is None:
        sys.exit(f"blamingo-engine needs os.pidfd_open, which this Python lacks ({sys.executable}, {sys.version.split()[0]}): "
                 "it needs Linux 5.3 or later and a Python built with the call, as the Linux VM's uv Python is")


def _kill_group(pid: int) -> None:
    try:
        os.killpg(pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def run(
    cmd: list[str], cwd: Path, env: dict[str, str] | None = None, timeout: float = 600,
    on_kill: Callable[[], None] | None = None, cancel: threading.Event | None = None, echo: bool = False,
) -> Result:
    """Run in its own process group, so a timeout or a cancel kills every child it started too, and so does the end
    of the program: a child it left running is killed when it exits. The program dies with the engine (DIE_WITH_ENGINE).

    `on_kill` runs first, for work the process group does not cover, such as a container the process asked Docker to start.
    A set `cancel` event stops the process the same way and ends it as CANCELLED.
    With `echo`, the output is also written to this process's own standard output and error as it comes.
    A program that cannot be started exits 127, with the reason on its standard error.
    Raises Stopped when STOP is set before or while the program runs.
    """
    if STOP.is_set():
        raise Stopped(cmd[0])
    started = time.monotonic()
    proc = subprocess.Popen([sys.executable, "-I", "-S", "-c", DIE_WITH_ENGINE, str(os.getpid()), *cmd], cwd=cwd, env=env,
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            start_new_session=True)
    out: list[bytes] = []
    err: list[bytes] = []
    done_reading = threading.Event()
    readers = [threading.Thread(target=_collect, args=(proc.stdout, out, sys.stdout.buffer if echo else None, done_reading),
                                daemon=True),
               threading.Thread(target=_collect, args=(proc.stderr, err, sys.stderr.buffer if echo else None, done_reading),
                                daemon=True)]
    for reader in readers:
        reader.start()
    deadline = started + timeout
    finish = Finish.EXITED
    pidfd = os.pidfd_open(proc.pid)

    def end_group() -> None:
        _kill_group(proc.pid)
        proc.wait()

    stopped = False
    try:
        while not _ended(pidfd, min(0.1, max(0.0, deadline - time.monotonic()))):
            if STOP.is_set():
                stopped = True
            elif cancel is not None and cancel.is_set():
                finish = Finish.CANCELLED
            elif time.monotonic() >= deadline:
                finish = Finish.TIMED_OUT
            else:
                continue
            if on_kill:
                on_kill()
            break
        # A process the program started and left running would hold its output open, and the readers below would wait
        # for it without end.
        end_group()
    except BaseException:
        # An interrupt of the engine (stop_on_signals) arrives here as KeyboardInterrupt. The process is in a session
        # of its own, so no signal reached it, and it would run on after the engine, with its container.
        if proc.returncode is None:
            if on_kill and not _ended(pidfd, 0):
                on_kill()
            end_group()
        raise
    finally:
        os.close(pidfd)
    drain_until = time.monotonic() + DRAIN_SECONDS
    for reader in readers:
        reader.join(max(0.0, drain_until - time.monotonic()))
    done_reading.set()
    if stopped:
        raise Stopped(cmd[0])

    def text(chunks: list[bytes]) -> str:
        # The line ends Python's text mode gives, which every reader of a Result was written against.
        return b"".join(list(chunks)).decode(errors="replace").replace("\r\n", "\n").replace("\r", "\n")

    return Result(finish, proc.returncode, text(out), text(err), round(time.monotonic() - started, 2))


def drop_output() -> None:
    """Send this process's standard output and error to /dev/null, for a hang-up: the terminal is gone, and a write to
    it would raise in the middle of the clean-up. A run's log file keeps what run-set prints."""
    devnull = os.open(os.devnull, os.O_WRONLY)
    os.dup2(devnull, sys.stdout.fileno())
    os.dup2(devnull, sys.stderr.fileno())
    os.close(devnull)


STOP_SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
# Set while the main thread runs a command's last step (`last_step`), which a stop signal must not break off.
_IN_LAST_STEP = threading.Event()


def _interrupt_once(signum, _frame) -> None:
    # The interrupt reaches the main thread only; STOP reaches the programs of every other thread.
    STOP.set()
    # A hang-up or a Ctrl-C reaches the engine twice at once: from the terminal, and forwarded by `uv run`. A second
    # KeyboardInterrupt would break off the clean-up the first one started.
    for s in STOP_SIGNALS:
        signal.signal(s, signal.SIG_IGN)
    if signum == signal.SIGHUP:
        drop_output()
    if not _IN_LAST_STEP.is_set():
        raise KeyboardInterrupt


def last_step[R](step: Callable[[], R]) -> R:
    """Run a command's last step, which writes what the command decided and must be written whole, such as `recheck`'s
    task states and the split that follows from them. A stop signal while it runs raises no KeyboardInterrupt, so the
    step ends, and the command with it, as if the signal had come a moment later. STOP is still set at once, so the
    step must start no program (`run` would raise Stopped)."""
    _IN_LAST_STEP.set()
    try:
        return step()
    finally:
        _IN_LAST_STEP.clear()


def stop_on_signals() -> None:
    """Make SIGINT, SIGTERM and SIGHUP stop a command with KeyboardInterrupt in its main thread and STOP in all of them,
    so every `finally` of the engine runs and every program is killed at once, in a worker thread too: a container is
    removed, a checkout deleted, a model call ended. By default SIGTERM and SIGHUP end Python at once, and a container
    started for the command runs on and stays, exited, with its checkout (a tmux kill-session sends SIGHUP). Python
    hands a signal to the main thread only, so without STOP a worker pool would run every job it holds to its end."""
    for s in STOP_SIGNALS:
        signal.signal(s, _interrupt_once)


def in_threads[T, R](jobs: int, work: Callable[[T], R], items: list[T]) -> list[R]:
    """`work(item)` for every item, `jobs` at once, the results in item order.

    At an exception, in a job or in this thread (a stop's KeyboardInterrupt), the items not started are dropped, and it
    is raised here once the running ones ended; after a stop signal they end at their next program, which STOP kills.
    Leaving `with ThreadPoolExecutor` on the exception would start every item still queued first.
    """
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        try:
            futures = [pool.submit(work, item) for item in items]
            return [future.result() for future in futures]
        except BaseException:
            pool.shutdown(cancel_futures=True)
            raise


def tail(text: str, limit: int = 3000) -> str:
    return text if len(text) <= limit else "...\n" + text[-limit:]
