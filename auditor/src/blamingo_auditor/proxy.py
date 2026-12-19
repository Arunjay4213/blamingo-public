"""The judge's side of the wire: proxies for the subject's objects, the import finder, and the `subject` fixture.

The conftest.py that `SplitRunner` writes into the judge's folder installs a `SubjectFinder` before the sealed test
files are collected, starts a fresh subject through a `Connection` for each test, and ends it after the test.
An outcome is the judge's alone: a test whose connection is Broken at its end is Errored, whatever pytest reports.

Names fetched outside a test, such as `import bank` or `from bank import transfer` at the top of a sealed test file,
are proxies by name: each operation on them resolves the name again in the subject of the test that is running.
To fetch them, the judge starts one collection subject, on a fresh copy of the workspace, before the test files are
collected, and ends it when collection is over; it answers only the Import and GetAttr requests of collection.
A name it does not have raises ImportError or AttributeError in the judge, so the file is not collected, as with a
real module. A name that is an exception class of the subject is given as its `mirror_class`, so it can be passed to
`pytest.raises` at once, and a later test's subject that raises the class at that name raises that same mirror.
A name that is plain data is given as its value.
A collection subject that breaks the wire makes the run CouldNotRun.
Every other proxy names a handle in one subject and is valid only during its test.

Every subject is started with the judge's environment less every variable whose name starts with `PYTEST_`, because
pytest names the running test in `PYTEST_CURRENT_TEST` (`without_pytest_variables`).
A variable the sealed test sets, changes or removes in the judge's `os.environ`, with `monkeypatch.setenv` or
`monkeypatch.delenv` among other ways, is set or removed the same way in the subject before the judge's next request
(`Connection`'s `environment`, review A15); a `PYTEST_` variable never is.
"""

import builtins
import ctypes
import importlib.abc
import operator
import os
import queue
import select
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from importlib.machinery import ModuleSpec
from pathlib import PurePosixPath
from types import ModuleType
from typing import BinaryIO, Protocol

import pytest

from .subject import (
    MAX_LINE_BYTES, Kind, Operation, WireError, apply_written, decode_line, decode_value, encode_line, encode_value,
    encode_written, make_exception,
)

DEFAULT_COMMAND_TIMEOUT_S = 60.0
# Well under a run's default of 600 seconds, so one request that is never answered costs one test and not the run.
DEFAULT_REQUEST_TIMEOUT_S = 60.0
# How long a subject whose wire was closed may take to exit before it is killed.
END_GRACE_S = 10.0
# How long the judge waits for a stray line from a subject that has already exited or been killed.
DRAIN_S = 1.0
# The callbacks from the change's own threads (a Callback with `within` 0) the judge runs at once, each on a thread of
# its own, and the bytes of their lines in all. One more is not served: the test ends with CallbacksBeyondLimit.
MAX_OPEN_CALLBACKS = 16
MAX_OPEN_CALLBACK_BYTES = MAX_LINE_BYTES
# How long the end of a test waits for those callbacks still running before it stops them, and how long it then waits
# for them to stop. One still running after both did not stop, so the judge runs no later test (issue #625).
CALLBACK_END_GRACE_S = 5.0
CALLBACK_STOP_S = 1.0


class ConnectionState(StrEnum):
    """Open: the subject answers, and the judge answers its callbacks from any of its threads.
    Ending: the test is over; the judge runs no new callback of the change's own threads, gives those it runs up to
    CALLBACK_END_GRACE_S to finish, and checks the subject's wire with a last request.
    Closing: the check was answered and the judge closed the subject's input; it runs no callback, and any line that is
    not a message of the subject breaks the wire.
    Broken: the subject sent a line not valid for the requests pending, exited, or closed its standard output (or the
    judge could not serve it, BreakReason.CallbacksBeyondLimit). Ended: the judge ended it after its test."""

    Open = "Open"
    Ending = "Ending"
    Closing = "Closing"
    Broken = "Broken"
    Ended = "Ended"


class BreakReason(StrEnum):
    """InvalidLine, Exited and ClosedOutput are the subject's doing (InvalidLine also when a request of the test cannot
    be written as a line of the wire, a value past its bounds); ClosedInput is a subject that stopped reading the
    wire; Interrupted is a judge that stopped waiting for an answer, because a callback of the test raised past it;
    NoAnswer is a subject that did not answer a request within its time limit while the wire stayed open;
    CallbacksBeyondLimit is the judge's: the change's own threads had more callbacks open at once than it serves
    (MAX_OPEN_CALLBACKS, MAX_OPEN_CALLBACK_BYTES), so the test cannot be judged."""

    InvalidLine = "InvalidLine"
    Exited = "Exited"
    ClosedOutput = "ClosedOutput"
    ClosedInput = "ClosedInput"
    Interrupted = "Interrupted"
    NoAnswer = "NoAnswer"
    CallbacksBeyondLimit = "CallbacksBeyondLimit"


@dataclass(eq=False)
class SubjectBroken(Exception):
    """The subject broke the wire, so no further request can be answered and its test is Errored."""

    reason: BreakReason


class NoSubject(Exception):
    """An object of the subject was used where no subject of it runs: outside a test, or in a later test."""


class CallbackStopped(BaseException):
    """Raised by the judge in its thread that still runs a callback of the change's own threads after the callback's
    test ended, so the test's function goes no further. A BaseException, so a test's `except Exception` lets it by."""


@dataclass(frozen=True)
class CommandResult:
    """What a command run in the subject's working folder gave."""

    exit_code: int
    output: str
    error: str


class Phase(StrEnum):
    """What the judge is doing, which says which subject a proxy talks to.

    Idle: no subject runs, so a proxy cannot be used. Collecting: the collection subject, for Import and GetAttr only.
    Testing: the subject of the test that is running.
    """

    Idle = "Idle"
    Collecting = "Collecting"
    Testing = "Testing"


_phase = Phase.Idle
_connection: "Connection | None" = None
# Per thread of the judge: `callbacks`, the ids of the subject's Callbacks this thread is running, the innermost last;
# and on a thread that runs a callback of the change's own threads, `connection`, the one subject it may talk to.
_this_thread = threading.local()


def enter_phase(phase: Phase, connection: "Connection | None") -> None:
    """Make `connection` the one every proxy talks to, for `phase`; Idle takes no connection."""
    global _phase, _connection
    _phase, _connection = phase, (None if phase is Phase.Idle else connection)


def _callbacks_running() -> list[int]:
    if not hasattr(_this_thread, "callbacks"):
        _this_thread.callbacks = []
    return _this_thread.callbacks


def _connection_for(kind: Kind) -> "Connection":
    if _phase is Phase.Idle or _connection is None:
        raise NoSubject("No subject is running: the change's objects can be used only during a test.")
    # A callback of an earlier test still running must not reach the subject of a later one.
    bound = getattr(_this_thread, "connection", None)
    if bound is not None and bound is not _connection:
        raise NoSubject("This callback's test has ended.")
    if _phase is Phase.Collecting and kind not in (Kind.Import, Kind.GetAttr):
        raise TypeError("Outside a test only names can be fetched from the change; call it inside a test.")
    return _connection


class RemoteError(Exception):
    """The base every mirror of an exception class of the subject has besides its nearest built-in exception.

    `remote_qualname` is the remote class's module and qualified name, `remote_mro` the names of the classes in its
    method resolution order, and `args` the remote args when they were plain data, else the message alone.
    `str` of an instance is the remote exception's message.
    An instance raised by the subject also holds `remote_args`, the args it crossed with, which are the only args it
    crosses back with, and `remote_instance`, a proxy of the exception in the subject: an attribute the instance does
    not have here and whose name does not start with an underscore is read from that proxy, so a sealed test reads
    `caught.value.needed` that the change set, during its test as in one process (review A14). A name with an
    underscore is never asked, so pytest's and Python's own probes of an exception, such as `__notes__`, run no code
    of the change; once the test's subject has ended, an attribute read so raises AttributeError.
    """

    remote_qualname: str = ""
    remote_mro: tuple[str, ...] = ()

    def __str__(self) -> str:
        message = self.__dict__.get("remote_message")
        return message if type(message) is str else super().__str__()

    def __getattr__(self, name: str) -> object:
        instance = self.__dict__.get("remote_instance")
        if instance is None or name.startswith("_"):
            raise AttributeError(f"{type(self).__name__!r} object has no attribute {name!r}")
        try:
            return getattr(instance, name)
        except NoSubject:
            raise AttributeError(f"{name!r} of an exception whose test has ended") from None


def without_pytest_variables(environment: Mapping[str, str]) -> dict[str, str]:
    """`environment` less every variable whose name starts with `PYTEST_`: pytest names the running test in
    `PYTEST_CURRENT_TEST`, and a subject is told no test's name."""
    return {name: value for name, value in environment.items() if not name.startswith("PYTEST_")}


# The name path by which a mirror class was fetched during collection, so a later test's subject can match it.
_mirror_names: dict[type[BaseException], tuple[str, ...]] = {}
# The path of each mirror made during collection at its remote qualified name, for one never fetched by name.
_mirror_qualname_paths: dict[type[BaseException], tuple[str, ...]] = {}
MIRROR_FALLBACK_NAME = "RemoteException"


def _nearest_builtin_base(remote_mro: Sequence[str]) -> type[Exception]:
    for name in remote_mro:
        module, _, attribute = name.rpartition(".")
        candidate = getattr(builtins, attribute, None) if module == "builtins" else None
        # Never a BaseException that is not an Exception, so a change cannot raise KeyboardInterrupt or SystemExit
        # in the judge, and never an exception group, whose constructor needs its members.
        if (
            isinstance(candidate, type) and issubclass(candidate, Exception)
            and not issubclass(candidate, BaseExceptionGroup)
        ):
            return candidate
    return Exception


def mirror_class(
    remote_qualname: str, remote_mro: Sequence[str], base_mirrors: Sequence[type[BaseException]] = (),
) -> type[BaseException]:
    """Return a new local exception class that mirrors a remote one.

    It derives from `base_mirrors`, the mirrors of the remote class's direct bases that are not built-in, so
    `pytest.raises(BankError)` catches a mirror of a subclass of BankError; then from RemoteError and from the nearest
    built-in exception in `remote_mro` (Exception when none is nearer), so `pytest.raises(ValueError)` catches a mirror
    of a ValueError subclass.
    When those bases admit no method resolution order, which only a subject that breaks the wire's rules can give, it
    derives from RemoteError and the built-in alone.
    A built-in exception that is not an Exception, such as KeyboardInterrupt or SystemExit, is never a base, so the
    change cannot stop the judge by raising one.
    Its name is the last part of `remote_qualname` when that is an identifier, else `MIRROR_FALLBACK_NAME`, so no name
    the change gives its class can make building the mirror fail.
    No code of the change is run to build it: only the names are used.
    A `Connection` keeps one mirror per remote class, so the same remote class gives the same class object within a
    test, and two remote classes never share one, whatever their names.
    """
    module, _, name = remote_qualname.rpartition(".")
    if not name.isidentifier():
        name = MIRROR_FALLBACK_NAME
    namespace = {
        "__module__": module, "__qualname__": name,
        "remote_qualname": remote_qualname, "remote_mro": tuple(remote_mro),
    }
    builtin = _nearest_builtin_base(remote_mro)
    own = tuple(dict.fromkeys(base for base in base_mirrors if _is_mirror(base) and base is not RemoteError))
    try:
        return type(name, (*own, RemoteError, builtin), namespace)
    except TypeError:
        return type(name, (RemoteError, builtin), namespace)


def _is_mirror(value: object) -> bool:
    return isinstance(value, type) and issubclass(value, RemoteError)


def _nearest_builtin(cls: type) -> type[BaseException]:
    return next(base for base in cls.__mro__ if getattr(builtins, base.__name__, None) is base)


def _qualname(cls: type) -> str:
    return f"{cls.__module__}.{cls.__qualname__}"


# The type each request's answer must have; a request not named here may answer any value.
ANSWER_TYPES: dict[Kind | Operation, tuple[type, ...]] = {
    Kind.SetAttr: (type(None),),
    Kind.IsInstance: (bool,),
    Kind.IsSubclass: (bool,),
    Kind.RunCommand: (dict,),
    Kind.MakeTempDir: (PurePosixPath,),
    Kind.Release: (type(None),),
    Operation.Len: (int,),
    Operation.Hash: (int,),
    Operation.Bool: (bool,),
    Operation.Contains: (bool,),
    Operation.Exit: (bool,),
    Operation.Repr: (str,),
    Operation.Str: (str,),
    Operation.SetItem: (type(None),),
    Operation.DelItem: (type(None),),
    Operation.PlainValue: (list, tuple, dict, set, frozenset),
}


def _answer_fits(kind: Kind, fields: dict, value: object) -> bool:
    if kind is Kind.Import:
        return isinstance(value, Proxy)
    if kind is Kind.RunCommand:
        return (
            type(value) is dict and set(value) == {"exit_code", "output", "error"} and type(value["exit_code"]) is int
            and type(value["output"]) is str and type(value["error"]) is str
        )
    expected = ANSWER_TYPES.get(Operation(fields["operation"]) if kind is Kind.Operate else kind)
    return expected is None or type(value) in expected


class SubjectProcess(Protocol):
    """What a Connection needs of the subject's process."""

    def wait(self, timeout: float | None = None) -> int:
        """The exit status once the process has ended; raises subprocess.TimeoutExpired when it has not within
        `timeout` seconds."""
        raise NotImplementedError

    def kill(self) -> None:
        """End the process and what it started, and return once it has ended."""
        raise NotImplementedError


@dataclass(frozen=True)
class GroupLeader:
    """A process this process started as the leader of a process group of its own."""

    process: subprocess.Popen

    def wait(self, timeout: float | None = None) -> int:
        return self.process.wait(timeout=timeout)

    def kill(self) -> None:
        try:
            os.killpg(self.process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        self.process.wait()


# What a waiting thread's inbox gets when the wire broke or the judge ended the subject.
_STOPPED = None


class _Route(StrEnum):
    """Where the reader sends one message of the subject."""

    ToWaiter = "ToWaiter"
    RunAlone = "RunAlone"
    Ignore = "Ignore"
    Invalid = "Invalid"
    BeyondLimit = "BeyondLimit"


class _JudgeTime:
    """The time callbacks ran in the judge, counted by how many ran at once, so the time limit of a request leaves out
    the time the judge spent in callbacks other than those the request is made in."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._running = 0
        self._since = time.monotonic()
        # Entry k: the seconds during which more than k callbacks ran.
        self._more_than: list[float] = []

    def _settle(self) -> None:
        now = time.monotonic()
        self._more_than += [0.0] * (self._running - len(self._more_than))
        for k in range(self._running):
            self._more_than[k] += now - self._since
        self._since = now

    def started(self) -> None:
        with self._lock:
            self._settle()
            self._running += 1

    def ended(self) -> None:
        with self._lock:
            self._settle()
            self._running -= 1

    def beyond(self, depth: int) -> float:
        """The seconds so far during which more than `depth` callbacks ran: for a request made inside `depth`
        callbacks, which run all through it, the time other callbacks ran."""
        with self._lock:
            self._settle()
            return self._more_than[depth] if depth < len(self._more_than) else 0.0


class Connection:
    """The judge's end of one subject's wire.

    A reader thread reads the subject's output at all times and hands each message to the thread it is for: an answer
    to the thread that waits for it; a Callback made within a request to the thread that waits for that request, which
    runs it; and a Callback of the change's own threads (`within` 0) to a new thread of the judge, which runs it while
    the sealed test runs, sleeps or polls, as a call from another thread would run in one process (issue #611).
    """

    def __init__(
        self, to_subject: BinaryIO, from_subject: BinaryIO, process: SubjectProcess | None = None,
        request_timeout_s: float = DEFAULT_REQUEST_TIMEOUT_S, environment: Mapping[str, str] | None = None,
    ) -> None:
        """Talk to a started subject through its standard input and its standard output, which has a file descriptor.
        The state is Open, and the reader thread starts.

        `environment`, when given, is the judge's environment before any sealed test ran, as `without_pytest_variables`
        gives it: each request then carries, as its `environment`, every variable of the judge's `os.environ` (less
        the `PYTEST_` ones) that was set, changed or removed since the last request that carried one, or since
        `environment`, so the subject's code sees what the test set (review A15). Without it, no request carries one.

        `process`, when given, is the subject's process: it tells a subject that exited from one that closed its
        output, and `end` kills it with what it started.
        `request_timeout_s` is the time limit of every single request, `end`'s last request among them: a subject that
        does not answer a request within it breaks the wire with NoAnswer and is killed, whatever it sends meanwhile.
        The time the judge spends running callbacks, other than those the request is made in, does not count.
        """
        self._to = to_subject
        self._from = from_subject
        self._process = process
        self._request_timeout_s = request_timeout_s
        # What the subject's environment was last told to be, as far as the judge changed it; read under `_send_lock`.
        self._environment_sent = None if environment is None else dict(environment)
        # Guards the state, the waiters, the callbacks open, and the tables of callables and mirrors.
        self._lock = threading.Lock()
        # Held while a line is numbered and written, so lines never mix and the judge's requests reach the subject in
        # the order of their ids.
        self._send_lock = threading.RLock()
        # A KeptSubject asks the runner over one socket, so its waits and its kill go one at a time.
        self._process_lock = threading.Lock()
        self._state = ConnectionState.Open
        self.reason: BreakReason | None = None
        self._buffer = bytearray()
        self._last_request = 0
        self._last_callback = 0
        self._waiters: dict[int, queue.SimpleQueue] = {}
        self._open_callbacks = 0
        self._open_callback_bytes = 0
        # Every thread that ran a callback of the change's own threads; only the reader adds to it.
        self._callback_threads: list[threading.Thread] = []
        self._judge_time = _JudgeTime()
        self._callbacks: dict[int, Callable] = {}
        self._callback_numbers: dict[int, int] = {}
        self._mirror_of_handle: dict[int, type[BaseException]] = {}
        self._class_handles: dict[type, int] = {}
        self._named: dict[tuple[str, ...], int] = {}
        self._stop_read, self._stop_write = os.pipe()
        self._reader = threading.Thread(target=self._read_all, name="blamingo-judge-reader", daemon=True)
        self._reader.start()

    @property
    def state(self) -> ConnectionState:
        return self._state

    def request(self, kind: Kind, fields: dict, sent: Sequence = ()) -> object:
        """Send one request and return its answer's value, decoded with handles as proxies.

        `sent` are the lists, dicts and sets that `encode` put into `fields` by value, in the order it met them; the
        answer's write-back makes each hold, in place, what the subject's copy holds after the request.
        While it waits, it answers each Callback the subject makes within it by calling the judge's callable.
        A Raised answer is raised as an instance of `mirror_class` for the remote class.
        Raises SubjectBroken, and the state becomes Broken, when a line from the subject is not valid for the requests
        pending, when the subject exits, or when it closes its standard output; every later request raises it again.
        A line is not valid also when reading it would raise any error of the judge's own, so no error the judge
        makes while it reads what the change sent can reach the sealed test, which could catch it as the change's.
        """
        answer = self._exchange(kind, fields)
        if answer["kind"] is Kind.Returned:
            return self._interpret(lambda: self._returned(kind, fields, answer, sent))
        raise self._interpret(lambda: self._remote_error(answer, sent)) from None

    def _exchange(self, kind: Kind, fields: dict) -> dict:
        running = _callbacks_running()
        inbox: queue.SimpleQueue = queue.SimpleQueue()
        with self._send_lock:
            number = self._last_request + 1
            try:
                line = encode_line({
                    "kind": kind, "id": number, "within": running[-1] if running else 0, **fields,
                    "environment": self._environment_change(),
                })
            except WireError:
                # A value of the test past the wire's bounds: the test cannot be run as written, so it is Errored.
                self._mark(BreakReason.InvalidLine)
                raise
            with self._lock:
                self._refuse_unless_open()
                self._waiters[number] = inbox
            self._last_request = number
            self._send(line)
        try:
            return self._wait(inbox, len(running))
        finally:
            with self._lock:
                self._waiters.pop(number, None)

    def _environment_change(self) -> dict | None:
        """The `environment` of the next request, as `__init__` says; None when nothing changed. Called with
        `_send_lock` held."""
        if self._environment_sent is None:
            return None
        now = without_pytest_variables(os.environ)
        if now == self._environment_sent:
            return None
        change = {
            "set": {name: value for name, value in now.items() if self._environment_sent.get(name) != value},
            "unset": sorted(name for name in self._environment_sent if name not in now),
        }
        self._environment_sent = now
        return change

    def _refuse_unless_open(self) -> None:
        """Raise SubjectBroken or NoSubject unless the state is Open or Ending. Called with `_lock` held."""
        if self._state is ConnectionState.Broken:
            raise SubjectBroken(self.reason)
        if self._state in (ConnectionState.Closing, ConnectionState.Ended):
            raise NoSubject("The judge has ended this subject.")

    def _wait(self, inbox: queue.SimpleQueue, depth: int) -> dict:
        """The answer that comes to `inbox`, running on this thread each Callback made within the request.
        `depth` is the number of callbacks this thread is running, inside which the request was made."""
        started = time.monotonic()
        others_at_start = self._judge_time.beyond(depth)
        while True:
            spent = time.monotonic() - started - (self._judge_time.beyond(depth) - others_at_start)
            if spent >= self._request_timeout_s:
                self._no_answer()
            try:
                message = inbox.get(timeout=self._request_timeout_s - spent)
            except queue.Empty:
                continue
            if message is _STOPPED:
                with self._lock:
                    self._refuse_unless_open()
                raise SubjectBroken(BreakReason.InvalidLine)
            if message["kind"] is Kind.Callback:
                self._run_callback(message, nested=True)
                continue
            return message

    def _interpret(self, read: Callable[[], object]) -> object:
        try:
            return read()
        except SubjectBroken:
            raise
        except Exception:
            self._break(BreakReason.InvalidLine)

    def _returned(self, kind: Kind, fields: dict, answer: dict, sent: Sequence) -> object:
        value = self._decode(answer["value"], refers_to=sent)
        self._write_back(answer["written"], sent)
        if not _answer_fits(kind, fields, value):
            self._break(BreakReason.InvalidLine)
        return value

    def _write_back(self, written: list | None, sent: Sequence) -> None:
        if written is not None:
            apply_written(written, sent, lambda entry: self._decode(entry, refers_to=sent))

    def end(self) -> ConnectionState:
        """Check that the subject's wire is whole, then stop it, and return the state the connection was in: Broken
        when the subject broke the wire at any time, including after its last answer.

        From the start of `end` the judge runs no new callback of the change's own threads: the test is over.
        Those it runs get up to CALLBACK_END_GRACE_S to finish, still able to reach the subject, so what they do is
        part of their test. The check is a last request, the Release of a handle no object has: a subject that exited,
        or wrote a line that is not the wire's, before it was told to stop, cannot answer it.
        After it the wire is closed, and any line the subject writes before it is stopped that is not a message of the
        subject breaks it; a callback or an answer still on its way is left unanswered.
        Last, the judge raises CallbackStopped in each callback thread still running and waits up to CALLBACK_STOP_S
        for it to end (`callbacks_running` counts those that did not), so a callback that outlives its test runs none
        of the test's code in a later test.
        """
        with self._lock:
            if self._state is ConnectionState.Open:
                self._state = ConnectionState.Ending
        self._join_callbacks(CALLBACK_END_GRACE_S)
        if self._state is ConnectionState.Ending:
            try:
                self.request(Kind.Release, {"target": 0})
            except (SubjectBroken, RemoteError, NoSubject):
                pass
            if self._close_input():
                if self._process is not None:
                    try:
                        with self._process_lock:
                            self._process.wait(timeout=END_GRACE_S)
                    except subprocess.TimeoutExpired:
                        pass
                self._kill()
                self._reader.join(DRAIN_S)
        self._kill()
        self._stop_reader()
        self._stop_callbacks()
        if self._buffer:
            self._mark(BreakReason.InvalidLine, also_closing=True)
        with self._lock:
            if self._state is ConnectionState.Closing:
                self._state = ConnectionState.Ended
        self._close(self._to)
        self._close(self._from)
        for descriptor in (self._stop_read, self._stop_write):
            try:
                os.close(descriptor)
            except OSError:
                pass
        # Closed once: a second `end` must not close a descriptor the number was given to since.
        self._stop_read = self._stop_write = -1
        return self._state

    def callbacks_running(self) -> int:
        """After `end`, the callbacks of the change's own threads still running in the judge although they were
        stopped: each is held in a call that has not returned, or its test's function caught CallbackStopped."""
        return sum(thread.is_alive() for thread in self._callback_threads)

    def _join_callbacks(self, seconds: float) -> None:
        with self._lock:
            threads = list(self._callback_threads)
        deadline = time.monotonic() + seconds
        for thread in threads:
            thread.join(max(0.0, deadline - time.monotonic()))

    def _stop_callbacks(self) -> None:
        """Raise CallbackStopped in every callback thread still running, then wait for them up to CALLBACK_STOP_S.
        Called once the reader has stopped, so no callback thread starts any more. Python raises it at the thread's
        next instruction boundary that checks for it, which comes before the next statement, also after a call that
        blocked, such as a sleep."""
        for thread in self._callback_threads:
            if thread.is_alive() and thread.ident is not None:
                ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_ulong(thread.ident), ctypes.py_object(CallbackStopped))
        self._join_callbacks(CALLBACK_STOP_S)

    def _close_input(self) -> bool:
        """Move from Ending to Closing, tell every thread still waiting for an answer that the subject has ended, and
        close the subject's input; False, doing nothing, when the wire broke meanwhile."""
        with self._lock:
            if self._state is not ConnectionState.Ending:
                return False
            self._state = ConnectionState.Closing
            waiting = list(self._waiters.values())
            self._waiters.clear()
        for inbox in waiting:
            inbox.put(_STOPPED)
        with self._send_lock:
            self._close(self._to)
        return True

    def _stop_reader(self) -> None:
        if self._reader.is_alive():
            try:
                os.write(self._stop_write, b"\n")
            except OSError:
                pass
            self._reader.join()

    def encode(self, value: object, sent: list | None = None) -> object:
        """The JSON form of a value of the judge for this subject; `sent` collects the lists, dicts and sets it sends
        by value, to be passed to `request`."""
        return encode_value(value, self._handle_of, sent=sent)

    def handle_of_name(self, path: tuple[str, ...]) -> int:
        """The handle, in this subject, of a module by its dotted name, followed by attribute names.

        An attribute a package lacks is imported as its submodule, as Python's from-import does: the collection
        subject may have imported it while this test's fresh subject has not yet.
        """
        handle = self._named.get(path)
        if handle is not None:
            return handle
        if len(path) == 1:
            value = self.request(Kind.Import, {"module": path[0]})
        else:
            parent = self.handle_of_name(path[:-1])
            try:
                value = self.request(Kind.GetAttr, {"target": parent, "name": path[-1]})
            except AttributeError:
                submodule = self._submodule_name(parent, path[-1])
                if submodule is None:
                    raise
                value = self.request(Kind.Import, {"module": submodule})
        if isinstance(value, Proxy):
            handle = _resolve(value)
        elif _is_mirror(value) and value in self._class_handles:
            handle = self._class_handles[value]
        else:
            raise TypeError(f"{'.'.join(path)} is not an object of the change in this test.")
        self._named[path] = handle
        return handle

    def _handle_of(self, value: object) -> int | dict:
        if isinstance(value, Proxy):
            return _resolve(value)
        if _is_mirror(value):
            handle = self._class_handles.get(value)
            path = _mirror_names.get(value) or _mirror_qualname_paths.get(value)
            if handle is None and path is not None:
                handle = self._handle_at(path)
                if handle is not None:
                    self._adopt(handle, value)
            if handle is None:
                raise TypeError(f"The exception class {value.__qualname__} is not a class of the change in this test.")
            return {"exception_class": [handle, value.remote_qualname, list(value.remote_mro), []]}
        if callable(value):
            with self._lock:
                number = self._callback_numbers.get(id(value))
                if number is None:
                    number = len(self._callbacks) + 1
                    self._callbacks[number] = value
                    self._callback_numbers[id(value)] = number
            return {"callback": number}
        raise TypeError(
            f"A {type(value).__name__} cannot cross to the subject: only plain data, the change's objects and "
            "callables can."
        )

    def _proxy_of(self, handle: int) -> "Proxy":
        def resolve() -> int:
            if _connection is not self or _phase is Phase.Idle:
                raise NoSubject("This object belongs to the subject of an earlier test, which has ended.")
            return handle

        return Proxy(resolve)

    def _mirror_of(
        self, handle: int, qualname: str, mro: tuple[str, ...], base_mirrors: tuple = (),
    ) -> type[BaseException]:
        mirror = self._mirror_of_handle.get(handle)
        if mirror is None:
            mirror = self._adopt(
                handle, self._named_mirror(handle, qualname, tuple(mro)) or mirror_class(qualname, mro, base_mirrors),
            )
            if _phase is Phase.Collecting:
                _mirror_qualname_paths.setdefault(mirror, tuple(qualname.split(".")))
        return mirror

    def _adopt(self, handle: int, mirror: type[BaseException]) -> type[BaseException]:
        """Keep `mirror` as the mirror of `handle`, and give the one kept: another thread's, when it kept one first."""
        with self._lock:
            kept = self._mirror_of_handle.setdefault(handle, mirror)
            self._class_handles.setdefault(kept, handle)
        return kept

    def _named_mirror(self, handle: int, qualname: str, mro: tuple[str, ...]) -> type[BaseException] | None:
        """The mirror made during collection whose name, in this subject, is the remote class `handle`.

        A name it was fetched by comes first; a mirror made during collection only as the base of another, never
        fetched, is tried at its qualified name, so a test that names that base finds the class its subclass derives
        from.
        """
        for mirror, path in {**_mirror_qualname_paths, **_mirror_names}.items():
            if mirror in self._class_handles or (mirror.remote_qualname, mirror.remote_mro) != (qualname, mro):
                continue
            if self._handle_at(path) == handle:
                return mirror
        return None

    def _handle_at(self, path: tuple[str, ...]) -> int | None:
        """The handle of a name in this subject, or None when the subject has no object there.

        Its answers are read without making mirrors, so matching a remote class to a name never asks for a match again.
        """
        if path in self._named:
            return self._named[path]
        if len(path) == 1:
            answer = self._exchange(Kind.Import, {"module": path[0]})
        else:
            parent = self._handle_at(path[:-1])
            if parent is None:
                return None
            answer = self._exchange(Kind.GetAttr, {"target": parent, "name": path[-1]})
            if answer["kind"] is Kind.Raised and "builtins.AttributeError" in answer["mro"]:
                self._interpret(lambda: self._write_back(answer["written"], ()))
                submodule = self._submodule_name(parent, path[-1])
                if submodule is not None:
                    answer = self._exchange(Kind.Import, {"module": submodule})
        self._interpret(lambda: self._write_back(answer["written"], ()))
        form = answer["value"] if answer["kind"] is Kind.Returned else None
        if type(form) is not dict or len(form) != 1:
            return None
        ((name, body),) = form.items()
        if name == "handle" and type(body) is int:
            handle = body
        elif name == "exception_class" and type(body) is list and body and type(body[0]) is int:
            handle = body[0]
        else:
            return None
        self._named[path] = handle
        return handle

    def _submodule_name(self, parent: int, name: str) -> str | None:
        """The dotted name of the submodule `name` of `parent` when `parent` is a package, else None.

        As in Python's from-import, a package is what has `__path__`, and the submodule's name is under the package's
        own `__name__`. Its answers are read without making mirrors, as `_handle_at` needs.
        """
        is_package = self._exchange(Kind.GetAttr, {"target": parent, "name": "__path__"})
        self._interpret(lambda: self._write_back(is_package["written"], ()))
        if is_package["kind"] is not Kind.Returned:
            return None
        package = self._exchange(Kind.GetAttr, {"target": parent, "name": "__name__"})
        self._interpret(lambda: self._write_back(package["written"], ()))
        if package["kind"] is not Kind.Returned or type(package["value"]) is not str:
            return None
        return f"{package['value']}.{name}"

    def _callback_of(self, number: int) -> Callable:
        if number not in self._callbacks:
            raise WireError(f"The judge gave no callback {number}.")
        return self._callbacks[number]

    def _decode(self, encoded: object, sent: list | None = None, refers_to: Sequence = ()) -> object:
        return decode_value(
            encoded, self._proxy_of, callback_of=self._callback_of, exception_class_of=self._mirror_of,
            path_type=PurePosixPath, sent=sent, refers_to=refers_to,
        )

    def _remote_error(self, message: dict, sent: Sequence) -> BaseException:
        self._write_back(message["written"], sent)
        if set(message["class"]) != {"exception_class"}:
            self._break(BreakReason.InvalidLine)
        mirror = self._decode(message["class"])
        if message["args"] is None:
            args = [message["message"]]
        else:
            args = [decode_value(arg, _refuse_handle, path_type=PurePosixPath) for arg in message["args"]]
        instance = message["instance"]
        if instance is not None and (set(instance) != {"handle"} or type(instance["handle"]) is not int):
            self._break(BreakReason.InvalidLine)
        error = make_exception(mirror, args)
        error.remote_message = message["message"]
        error.remote_args = tuple(args)
        if instance is not None:
            error.remote_instance = self._proxy_of(instance["handle"])
        return error

    def _run_callback(self, message: dict, nested: bool) -> None:
        """Answer one Callback of the subject on this thread by calling the judge's callable it names: only a callable
        the test passed to the change is ever called.

        `nested`: the Callback was made within the request this thread waits for, and a BaseException of the callable,
        such as pytest's own outcomes, goes on to the test, which stops waiting (Interrupted).
        Otherwise it came from a thread of the change's own and runs on a thread of the judge's own, as a callable
        called from another thread runs in one process: whatever the callable raises goes back to that thread only.
        """
        with self._lock:
            function = self._callbacks.get(message["target"])
        if function is None:
            self._break(BreakReason.InvalidLine)
        sent: list = []
        args = self._interpret(lambda: [self._decode(arg, sent) for arg in message["args"]])
        kwargs = self._interpret(lambda: {name: self._decode(arg, sent) for name, arg in message["kwargs"].items()})
        running = _callbacks_running()
        running.append(message["id"])
        self._judge_time.started()
        try:
            result = function(*args, **kwargs)
            value = encode_value(result, self._handle_of, refers_to=sent)
            written = encode_written(sent, self._handle_of)
            if written is None:
                raise TypeError("A list, dict or set the subject sent now holds what cannot cross back to it.")
            line = encode_line({"kind": Kind.Returned, "id": message["id"], "value": value, "written": written})
        except SubjectBroken:
            raise
        except Exception as error:
            line = self._callback_raised(message["id"], _nearest_builtin(type(error)), sent)
        except BaseException as error:
            if nested:
                self._mark(BreakReason.Interrupted)
                raise
            line = self._callback_raised(message["id"], _nearest_builtin(type(error)), sent)
        finally:
            running.pop()
            self._judge_time.ended()
        self._send(line)

    def _run_alone(self, message: dict, size: int) -> None:
        """The judge's thread for one Callback of the change's own threads: it may talk only to this subject."""
        _this_thread.connection = self
        try:
            self._run_callback(message, nested=False)
        except (SubjectBroken, NoSubject, CallbackStopped):
            pass
        finally:
            with self._lock:
                self._open_callbacks -= 1
                self._open_callback_bytes -= size

    def _callback_raised(self, number: int, builtin: type[BaseException], sent: Sequence) -> bytes:
        answer = {
            "kind": Kind.Raised, "id": number, "class": {"builtin": builtin.__name__}, "qualname": _qualname(builtin),
            "mro": [_qualname(base) for base in builtin.__mro__], "message": "", "args": [], "instance": None,
        }
        try:
            return encode_line({**answer, "written": encode_written(sent, self._handle_of)})
        except (TypeError, WireError):
            return encode_line({**answer, "written": None})

    def _send(self, line: bytes) -> None:
        """Write one whole line to the subject. Raises NoSubject once the judge has closed the subject's input."""
        failed = False
        with self._send_lock:
            with self._lock:
                self._refuse_unless_open()
            view = memoryview(line)
            try:
                while view:
                    view = view[self._to.write(view):]
                self._to.flush()
            except (OSError, ValueError):
                failed = True
        if failed:
            self._break(self._why_silent(BreakReason.ClosedInput))

    def _read_all(self) -> None:
        """The one reader of the subject's output: hand each line to the thread it is for, until the output ends, the
        wire breaks, or `end` stops it."""
        searched = 0
        while self._state not in (ConnectionState.Broken, ConnectionState.Ended):
            end = self._buffer.find(b"\n", searched)
            if end >= 0:
                line = bytes(self._buffer[:end + 1])
                del self._buffer[:end + 1]
                searched = 0
                self._route(line)
                continue
            if len(self._buffer) > MAX_LINE_BYTES:
                self._mark(BreakReason.InvalidLine, also_closing=True)
                return
            searched = len(self._buffer)
            chunk = self._read_chunk()
            if chunk is None:
                return
            if not chunk:
                if self._state is ConnectionState.Closing:
                    if self._buffer:
                        self._mark(BreakReason.InvalidLine, also_closing=True)
                else:
                    self._mark(self._why_silent(BreakReason.ClosedOutput))
                return
            self._buffer += chunk

    def _read_chunk(self) -> bytes | None:
        """What the subject has written, without waiting for more once something came; b"" at the end of its output,
        and None once `end` stops the reader."""
        try:
            source = self._from.fileno()
            ready = select.select([source, self._stop_read], [], [])[0]
            if self._stop_read in ready:
                return None
            # Read from the descriptor itself: a buffered stream's own buffer is never used, so select sees all.
            return os.read(source, 1 << 16)
        except (OSError, ValueError):
            return b""

    def _route(self, line: bytes) -> None:
        """Hand one line of the subject to the thread it is for, or break the wire when it is not valid."""
        try:
            message = decode_line(line)
        except WireError:
            self._mark(BreakReason.InvalidLine, also_closing=True)
            return
        route, inbox = self._route_of(message, len(line))
        if route is _Route.ToWaiter:
            inbox.put(message)
        elif route is _Route.RunAlone:
            thread = threading.Thread(
                target=self._run_alone, args=(message, len(line)), name="blamingo-judge-callback", daemon=True,
            )
            thread.start()
            with self._lock:
                self._callback_threads.append(thread)
        elif route is _Route.Invalid:
            self._mark(BreakReason.InvalidLine, also_closing=True)
        elif route is _Route.BeyondLimit:
            self._kill()
            self._mark(BreakReason.CallbacksBeyondLimit)

    def _route_of(self, message: dict, size: int) -> tuple[_Route, queue.SimpleQueue | None]:
        kind = message["kind"]
        with self._lock:
            if self._state is ConnectionState.Closing:
                return (_Route.Ignore if kind in (Kind.Callback, Kind.Returned, Kind.Raised) else _Route.Invalid), None
            if kind in (Kind.Returned, Kind.Raised):
                inbox = self._waiters.pop(message["id"], None)
                return (_Route.Invalid if inbox is None else _Route.ToWaiter), inbox
            if kind is not Kind.Callback or message["id"] != self._last_callback + 1:
                return _Route.Invalid, None
            self._last_callback += 1
            if message["within"]:
                inbox = self._waiters.get(message["within"])
                return (_Route.Invalid if inbox is None else _Route.ToWaiter), inbox
            if self._state is not ConnectionState.Open:
                return _Route.Ignore, None
            if (
                self._open_callbacks >= MAX_OPEN_CALLBACKS
                or self._open_callback_bytes + size > MAX_OPEN_CALLBACK_BYTES
            ):
                return _Route.BeyondLimit, None
            self._open_callbacks += 1
            self._open_callback_bytes += size
            return _Route.RunAlone, None

    def _no_answer(self):
        """Break the wire with NoAnswer and kill the subject's process group, so its test is Errored and the run goes on
        to the next test."""
        self._kill()
        self._break(BreakReason.NoAnswer)

    def _why_silent(self, otherwise: BreakReason) -> BreakReason:
        if self._process is None:
            return otherwise
        try:
            with self._process_lock:
                self._process.wait(timeout=1)
            return BreakReason.Exited
        except subprocess.TimeoutExpired:
            return otherwise

    def _mark(self, reason: BreakReason, also_closing: bool = False) -> None:
        """Make the state Broken for `reason`, unless it is final already, and tell every thread that waits.
        While Closing only the reader marks it, for a line that is not the subject's (`also_closing`)."""
        breakable = {ConnectionState.Open, ConnectionState.Ending}
        if also_closing:
            breakable.add(ConnectionState.Closing)
        with self._lock:
            if self._state not in breakable:
                return
            self._state = ConnectionState.Broken
            self.reason = reason
            waiting = list(self._waiters.values())
            self._waiters.clear()
        for inbox in waiting:
            inbox.put(_STOPPED)

    def _break(self, reason: BreakReason):
        self._mark(reason)
        with self._lock:
            self._refuse_unless_open()
        raise SubjectBroken(reason)

    def _kill(self) -> None:
        if self._process is not None:
            with self._process_lock:
                self._process.kill()

    @staticmethod
    def _close(stream: BinaryIO) -> None:
        try:
            stream.close()
        except OSError:
            pass


def _refuse_handle(handle: int) -> object:
    raise WireError("An exception's args hold only plain data.")


_SLOTS = ("_blamingo_resolve", "_blamingo_path")


def _resolve(proxy: "Proxy") -> int:
    return object.__getattribute__(proxy, "_blamingo_resolve")()


def _by_name(value: object, path: tuple[str, ...]) -> object:
    """A value fetched by name: outside a test an object of the subject becomes a proxy by name."""
    if _phase is Phase.Collecting and _is_mirror(value):
        _mirror_names.setdefault(value, path)
    if _phase is Phase.Collecting and isinstance(value, Proxy):
        return Proxy(lambda: _connection_for(Kind.GetAttr).handle_of_name(path), path=path)
    return value


def _operate(operation: Operation, *operands: object) -> object:
    connection = _connection_for(Kind.Operate)
    sent: list = []
    encoded = [connection.encode(operand, sent) for operand in operands]
    return connection.request(Kind.Operate, {"operation": operation, "operands": encoded}, sent)


def _binary(operation: Operation) -> tuple[Callable, Callable]:
    def forward(self, other):
        return _operate(operation, self, other)

    def reflected(self, other):
        return _operate(operation, other, self)

    return forward, reflected


COMPARISONS: dict[Operation, Callable[[object, object], object]] = {
    Operation.Eq: operator.eq, Operation.Ne: operator.ne, Operation.Lt: operator.lt, Operation.Le: operator.le,
    Operation.Gt: operator.gt, Operation.Ge: operator.ge,
}


def compare_with_plain(operation: Operation, proxy: "Proxy", other: object) -> bool:
    """Compare an object of the change with data of the judge, in the judge, without asking the object's own methods.

    `operation` is one of Eq, Ne, Lt, Le, Gt and Ge, with the object on the left.
    The judge asks the subject for the object's plain value (Operate PlainValue) and compares that with `other` here.
    An object with no plain value is never equal to the judge's data: Eq is False, Ne is True, and an ordering raises
    TypeError, as it does between unrelated types.
    `in` over the judge's containers and unittest's assertEqual and its kin compare through these operations, so they
    follow the same rule.
    """
    try:
        plain = _operate(Operation.PlainValue, proxy)
    except TypeError as error:
        if not isinstance(error, RemoteError):
            raise
        if operation is Operation.Eq:
            return False
        if operation is Operation.Ne:
            return True
        raise TypeError(
            f"An object of the change with no plain value cannot be ordered against a {type(other).__name__}."
        ) from None
    return COMPARISONS[operation](plain, other)


class Proxy:
    """A stand-in in the judge for an object of the subject.

    Every operation is forwarded to the subject: attribute get and set, call, len, iter and next, getitem, setitem,
    delitem, contains, hash, bool, repr, str, enter and exit, and the arithmetic operators, from either side.
    A comparison with another object of the change is forwarded too; a comparison with data of the judge is made in the
    judge by `compare_with_plain`, so an object that says it equals everything does not pass an equality check.
    A callable passed in an argument crosses as a callback handle.
    An attribute that is an exception class of the subject is given as its `mirror_class`.
    `isinstance(x, proxy)` and `issubclass(x, proxy)` ask the subject when `proxy` stands for a class.
    """

    __slots__ = _SLOTS

    def __init__(self, resolve: Callable[[], int], path: tuple[str, ...] | None = None) -> None:
        """`resolve` gives the handle this proxy stands for in the subject of the test that is running; `path` is the
        name it was fetched by, for a proxy by name."""
        object.__setattr__(self, "_blamingo_resolve", resolve)
        object.__setattr__(self, "_blamingo_path", path)

    def __getattr__(self, name: str) -> object:
        connection = _connection_for(Kind.GetAttr)
        value = connection.request(Kind.GetAttr, {"target": _resolve(self), "name": name})
        path = object.__getattribute__(self, "_blamingo_path")
        return value if path is None else _by_name(value, (*path, name))

    def __setattr__(self, name: str, value: object) -> None:
        connection = _connection_for(Kind.SetAttr)
        sent: list = []
        fields = {"target": _resolve(self), "name": name, "value": connection.encode(value, sent)}
        connection.request(Kind.SetAttr, fields, sent)

    def __call__(self, *args: object, **kwargs: object) -> object:
        connection = _connection_for(Kind.Call)
        sent: list = []
        return connection.request(Kind.Call, {
            "target": _resolve(self),
            "args": [connection.encode(arg, sent) for arg in args],
            "kwargs": {name: connection.encode(arg, sent) for name, arg in kwargs.items()},
        }, sent)

    def __len__(self) -> int:
        return _operate(Operation.Len, self)

    def __iter__(self) -> object:
        return _operate(Operation.Iter, self)

    def __next__(self) -> object:
        return _operate(Operation.Next, self)

    def __getitem__(self, key: object) -> object:
        return _operate(Operation.GetItem, self, key)

    def __setitem__(self, key: object, value: object) -> None:
        _operate(Operation.SetItem, self, key, value)

    def __delitem__(self, key: object) -> None:
        _operate(Operation.DelItem, self, key)

    def __contains__(self, item: object) -> bool:
        return _operate(Operation.Contains, self, item)

    def __eq__(self, other: object) -> object:
        if not isinstance(other, Proxy):
            return compare_with_plain(Operation.Eq, self, other)
        return _operate(Operation.Eq, self, other)

    def __ne__(self, other: object) -> object:
        if not isinstance(other, Proxy):
            return compare_with_plain(Operation.Ne, self, other)
        return _operate(Operation.Ne, self, other)

    def __lt__(self, other: object) -> object:
        if not isinstance(other, Proxy):
            return compare_with_plain(Operation.Lt, self, other)
        return _operate(Operation.Lt, self, other)

    def __le__(self, other: object) -> object:
        if not isinstance(other, Proxy):
            return compare_with_plain(Operation.Le, self, other)
        return _operate(Operation.Le, self, other)

    def __gt__(self, other: object) -> object:
        if not isinstance(other, Proxy):
            return compare_with_plain(Operation.Gt, self, other)
        return _operate(Operation.Gt, self, other)

    def __ge__(self, other: object) -> object:
        if not isinstance(other, Proxy):
            return compare_with_plain(Operation.Ge, self, other)
        return _operate(Operation.Ge, self, other)

    def __hash__(self) -> int:
        return _operate(Operation.Hash, self)

    def __bool__(self) -> bool:
        return _operate(Operation.Bool, self)

    def __repr__(self) -> str:
        try:
            return _operate(Operation.Repr, self)
        except NoSubject:
            return "<an object of the change, whose subject has ended>"

    def __str__(self) -> str:
        return _operate(Operation.Str, self)

    def __enter__(self) -> object:
        return _operate(Operation.Enter, self)

    def __exit__(self, cls: type | None, error: BaseException | None, traceback: object) -> bool:
        if error is None:
            return _operate(Operation.Exit, self, None, None, None)
        remote_args = error.__dict__.get("remote_args") if isinstance(error, RemoteError) else None
        if remote_args is not None and type(error) in _connection_for(Kind.Operate)._class_handles:
            return _operate(Operation.Exit, self, type(error), list(remote_args), None)
        return _operate(Operation.Exit, self, _nearest_builtin(type(error)), [], None)

    __add__, __radd__ = _binary(Operation.Add)
    __sub__, __rsub__ = _binary(Operation.Sub)
    __mul__, __rmul__ = _binary(Operation.Mul)
    __truediv__, __rtruediv__ = _binary(Operation.TrueDiv)
    __floordiv__, __rfloordiv__ = _binary(Operation.FloorDiv)
    __mod__, __rmod__ = _binary(Operation.Mod)
    __pow__, __rpow__ = _binary(Operation.Pow)

    def __neg__(self) -> object:
        return _operate(Operation.Neg, self)

    def __pos__(self) -> object:
        return _operate(Operation.Pos, self)

    def __abs__(self) -> object:
        return _operate(Operation.Abs, self)

    def __instancecheck__(self, instance: object) -> bool:
        connection = _connection_for(Kind.IsInstance)
        sent: list = []
        try:
            value = connection.encode(instance, sent)
        except TypeError:
            return False
        return connection.request(Kind.IsInstance, {"value": value, "classes": connection.encode(self, sent)}, sent)

    def __subclasscheck__(self, cls: object) -> bool:
        connection = _connection_for(Kind.IsSubclass)
        sent: list = []
        try:
            value = connection.encode(cls, sent)
        except TypeError:
            return False
        return connection.request(Kind.IsSubclass, {"value": value, "classes": connection.encode(self, sent)}, sent)


class _ModuleProxy(ModuleType):
    """A module of the subject in the judge's `sys.modules`: each attribute is fetched by name from the subject."""

    def __getattr__(self, name: str) -> object:
        if name.startswith("__") and name.endswith("__"):
            raise AttributeError(name)
        path = (self.__name__,)
        connection = _connection_for(Kind.GetAttr)
        value = connection.request(Kind.GetAttr, {"target": connection.handle_of_name(path), "name": name})
        return _by_name(value, (*path, name))

    def __setattr__(self, name: str, value: object) -> None:
        # The import system sets the dunder names, and a submodule on its package; both stay in the judge.
        if (name.startswith("__") and name.endswith("__")) or isinstance(value, ModuleType):
            super().__setattr__(name, value)
            return
        connection = _connection_for(Kind.SetAttr)
        sent: list = []
        connection.request(Kind.SetAttr, {
            "target": connection.handle_of_name((self.__name__,)), "name": name, "value": connection.encode(value, sent),
        }, sent)


class SubjectFinder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    """The import finder through which a sealed test's `import bank` gives proxies of the workspace's modules.

    A name whose top level is a module or package at the top of the workspace is imported in the subject and given as
    a Proxy by name. Any other name, the standard library and pytest among them, imports in the judge as usual, and a
    name the judge cannot import is asked of the subject. A name the subject cannot import raises ImportError.
    A name of the standard library, or whose top level the judge has already imported itself, is never asked of the
    subject, so the judge's own machinery cannot be replaced by the change's modules; neither is any name while no
    subject runs.
    A sealed test's own import statements also go through `refuse_clash`, because a module the judge has imported
    already is never asked of a finder.
    The auditor's own installed package is never imported by the judge for a sealed test: the judge runs the auditor
    under another name, so a name of that package is always the subject's, like a name of the workspace.
    """

    def __init__(self, workspace_names: frozenset[str], auditor_package: str) -> None:
        """`workspace_names` are the top-level module and package names of the workspace, read from its file names;
        `auditor_package` is the name the auditor is installed under."""
        self._workspace_names = workspace_names
        self._auditor_package = auditor_package

    def find_spec(
        self, fullname: str, path: Sequence[str] | None, target: ModuleType | None = None
    ) -> ModuleSpec | None:
        """A spec whose loader makes the module proxy for a workspace name, or for a name the judge cannot import that
        the subject can; None for any name the judge imports itself."""
        top = fullname.partition(".")[0]
        if _phase is Phase.Idle or top in sys.stdlib_module_names:
            return None
        known = sys.modules.get(top)
        if known is not None and not isinstance(known, _ModuleProxy):
            return None
        if (
            known is None and top not in self._workspace_names and top != self._auditor_package
            and self._judge_finds(fullname, path, target)
        ):
            return None
        connection = _connection_for(Kind.Import)
        handle = connection.handle_of_name((fullname,))
        try:
            connection.request(Kind.GetAttr, {"target": handle, "name": "__path__"})
            is_package = True
        except AttributeError:
            is_package = False
        return ModuleSpec(fullname, self, is_package=is_package)

    def refuse_clash(self, name: str) -> None:
        """Raise ImportError when a sealed test imports `name` and its top level is both a module of the workspace and
        one the judge has or can import, the standard library's among them.

        Which of the two the test means cannot be known: the judge's is the only safe answer, since a change could
        otherwise replace any module a sealed test relies on, but it would test the judge's module and pass whatever
        the workspace's does. Refusing it makes the run CouldNotRun, with this message in its detail.
        """
        top = name.partition(".")[0]
        if (
            top not in self._workspace_names or top == self._auditor_package
            or isinstance(sys.modules.get(top), _ModuleProxy)
        ):
            return
        if top in sys.modules or top in sys.stdlib_module_names or self._judge_finds(top, None, None):
            raise ImportError(
                f"{top!r} is both a module of the workspace and one the judge imports, so which one the sealed test "
                "means is not known."
            )

    def _judge_finds(self, fullname: str, path: Sequence[str] | None, target: ModuleType | None) -> bool:
        for finder in sys.meta_path:
            find = getattr(finder, "find_spec", None)
            if finder is not self and find is not None and find(fullname, path, target) is not None:
                return True
        return False

    def create_module(self, spec: ModuleSpec) -> ModuleType:
        return _ModuleProxy(spec.name)

    def exec_module(self, module: ModuleType) -> None:
        return None


class Subject:
    """What the `subject` fixture gives a sealed test: commands and folders on the subject's side."""

    def run(self, argv: Sequence[str], input: str | None = None, timeout_s: float = DEFAULT_COMMAND_TIMEOUT_S) -> CommandResult:
        """Run a command in the subject's working folder with `input` as its standard input, and return its exit code,
        output and error. A command still running after `timeout_s` seconds is killed and its exit code is negative."""
        argv = [os.fspath(argument) for argument in argv]
        if not argv or not all(type(argument) is str for argument in argv):
            raise TypeError("A command is a non-empty list of texts or paths.")
        if input is not None and type(input) is not str:
            raise TypeError("A command's input is a text.")
        if type(timeout_s) not in (int, float) or not 0 < timeout_s < float("inf"):
            raise ValueError("A command's time limit is a positive number of seconds.")
        connection = _connection_for(Kind.RunCommand)
        answer = connection.request(Kind.RunCommand, {"argv": argv, "input": input, "timeout_s": timeout_s})
        return CommandResult(answer["exit_code"], answer["output"], answer["error"])

    def tmp_path(self) -> PurePosixPath:
        """Make a new empty folder on the subject's side and return its path, as the subject names it."""
        return _connection_for(Kind.MakeTempDir).request(Kind.MakeTempDir, {})


@pytest.fixture
def subject() -> Subject:
    """The running test's subject, for commands and temporary folders."""
    return Subject()
