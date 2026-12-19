"""The parent of a run's judge on the shared host (split_runner.JudgeSide.SharedHost, issue #588), and the steps that
kill a process tree, which the split runner and the judge use too.

The runner starts this file's source with `python -I -S -c`, the judge's command line as its arguments. It becomes a
child subreaper, starts the judge as its only child, waits for it, and then kills every process left below it, round
after round, until none is left: a subject the judge did not end because it ended at once (`os._exit` in a sealed test),
and whatever a subject or a sealed test started, in a session of its own too. So every process of the run ends with
the run, as under JudgeSide.OwnNamespaces, where the judge is the first process of its PID namespace, and the runner
signals only this process, which it started itself, never a pid read from a file the judge or a sealed test can write.
It ends as the judge did: with its exit code, or killed by its signal. It imports only the standard library, without
`site`, and runs nothing of the change or of a sealed test.
"""

import ctypes
import os
import resource
import signal
import sys
import time

# prctl's option that makes a process the parent of every orphan among its descendants (linux/prctl.h).
PR_SET_CHILD_SUBREAPER = 36
# A process tree is killed in rounds, because a process can start another between one listing of the tree and the kill.
MAX_KILL_ROUNDS = 200
KILL_ROUND_PAUSE_S = 0.01
ZOMBIE = "Z"
# The exit code of a judge whose program could not be started.
NOT_STARTED = 127


def become_subreaper() -> None:
    if sys.platform == "linux":
        ctypes.CDLL(None, use_errno=True).prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0)


def process_table() -> dict[int, tuple[int, str]]:
    """Every process of this machine as its parent's pid and its state letter, read from /proc."""
    table = {}
    try:
        names = os.listdir("/proc")
    except OSError:
        return table
    for name in names:
        if not name.isdigit():
            continue
        try:
            with open(f"/proc/{name}/stat", encoding="utf-8", errors="replace") as stat:
                # The command name, in parentheses, may itself hold spaces and parentheses.
                fields = stat.read().rpartition(")")[2].split()
            table[int(name)] = (int(fields[1]), fields[0])
        except (OSError, IndexError, ValueError):
            continue
    return table


def live_descendants(root: int) -> list[int]:
    table = process_table()
    children: dict[int, list[int]] = {}
    for pid, (parent, _) in table.items():
        children.setdefault(parent, []).append(pid)
    found, pending = [], list(children.get(root, []))
    while pending:
        pid = pending.pop()
        found.append(pid)
        pending.extend(children.get(pid, []))
    return [pid for pid in found if table[pid][1] != ZOMBIE]


def kill_descendants(root: int) -> None:
    """Kill every live descendant of `root`, round after round, until none is left.

    With `root` a child subreaper, a process that left its parent, in a session of its own, is still its descendant.
    """
    for _ in range(MAX_KILL_ROUNDS):
        live = live_descendants(root)
        if not live:
            return
        for pid in live:
            try:
                os.kill(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        time.sleep(KILL_ROUND_PAUSE_S)


def reap_children() -> None:
    while True:
        try:
            pid, _ = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError:
            return
        if pid == 0:
            return


def main(judge_argv: list[str]) -> None:
    become_subreaper()
    judge = os.fork()
    if judge == 0:
        try:
            os.execv(judge_argv[0], judge_argv)
        finally:
            os._exit(NOT_STARTED)
    _, status = os.waitpid(judge, 0)
    kill_descendants(os.getpid())
    reap_children()
    if os.WIFSIGNALED(status):
        stopped_by = os.WTERMSIG(status)
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        # SIGKILL's action cannot be set, and is already the default.
        if stopped_by != signal.SIGKILL:
            signal.signal(stopped_by, signal.SIG_DFL)
        os.kill(os.getpid(), stopped_by)
    os._exit(os.waitstatus_to_exitcode(status))


if __name__ == "__main__":
    main(sys.argv[1:])
