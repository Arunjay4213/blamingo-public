"""Start one run's judge in namespaces of its own, without any supplementary group (issues #570 and #578, and the
review of PR #582).

`sudo unshare --mount --net --ipc --pid --kill-child` runs this file's source as root, with `python -I -S -c`, inside
five new namespaces, as the first process of the new PID namespace. The runner gives it its plan as one line of JSON
on its standard input, never in a file, so no other process can change the plan between its writing and its reading;
it waits at most PLAN_WAIT_S for it. It refuses binds, read-only mounts, the loopback and a new /proc unless its mount
namespace is a new one. It brings the loopback interface up, binds folders as the plan says, so that /tmp, /var/tmp,
/dev/shm, the user's /run/user/<uid> and the other folders any user may write in are folders of the run's own, and the
user's home and /run are empty (`_covers` of split_runner), with the paths the judge needs bound back at their own
paths; makes every mount read only but the plan's writable ones, the run's own folders (issue #583); and mounts a new
/proc, so the judge sees only its run's processes.
It then becomes the user sudo was called by again, with that user's own group and no supplementary group, so the judge
holds no group that opens the Docker socket (the `docker` group is the same as root on the host).
When the plan says so, the rest of its standard input, a socket whose other end the runner's SubjectKeeper serves,
becomes the judge's file descriptor KEEPER_FD, and its standard input /dev/null.
It writes STARTED_LINE to its standard output and, unable to gain privileges again, becomes the judge with the plan's
environment. The judge is then the first process of the PID namespace, so every process of the run ends when it does.
It imports only the standard library, without `site`, and nothing of the change runs before the user is the runner's
again.
"""

import ctypes
import fcntl
import json
import os
import select
import socket
import struct
import time

MS_BIND = 0x1000
MS_REC = 0x4000
MS_NOSUID = 0x2
MS_NODEV = 0x4
MS_NOEXEC = 0x8
SIOCGIFFLAGS = 0x8913
SIOCSIFFLAGS = 0x8914
IFF_UP = 0x1
PR_SET_NO_NEW_PRIVS = 38
# struct ifreq: the interface's name, then a union of which only the flags, a short, are used here.
IFREQ = struct.Struct("16sH22x")
KEEPER_FD = 3
# The first line of the judge's output, written just before the judge starts, so the runner can tell a judge that
# never started from one that did; the runner leaves it out of what it quotes.
STARTED_LINE = b"blamingo-judge-started\n"
MAX_PLAN_BYTES = 1 << 20
# The runner writes the plan right after it starts sudo, so it is waiting before this reads it; a plan that never
# arrives must not keep a root process waiting.
PLAN_WAIT_S = 10
AT_FDCWD = -100
AT_RECURSIVE = 0x8000
MOUNT_ATTR_RDONLY = 0x1


class MountAttr(ctypes.Structure):
    _fields_ = [("attr_set", ctypes.c_uint64), ("attr_clr", ctypes.c_uint64), ("propagation", ctypes.c_uint64),
                ("userns_fd", ctypes.c_uint64)]


def call(name: str, *arguments) -> None:
    if getattr(ctypes.CDLL(None, use_errno=True), name)(*arguments) != 0:
        number = ctypes.get_errno()
        raise OSError(number, f"{name}{arguments!r}: {os.strerror(number)}")


def loopback_up() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        _, flags = IFREQ.unpack(fcntl.ioctl(probe, SIOCGIFFLAGS, IFREQ.pack(b"lo", 0)))
        fcntl.ioctl(probe, SIOCSIFFLAGS, IFREQ.pack(b"lo", flags | IFF_UP))


def caller() -> tuple[int, int]:
    """The user and group sudo was called by, never root."""
    uid, gid = int(os.environ["SUDO_UID"]), int(os.environ["SUDO_GID"])
    if uid == 0 or gid == 0:
        raise PermissionError("the judge never runs as root, and sudo was called by root")
    return uid, gid


def read_plan() -> dict:
    """The plan: one line of JSON on standard input, within PLAN_WAIT_S. Nothing after the line is read."""
    deadline = time.monotonic() + PLAN_WAIT_S
    line = b""
    while not line.endswith(b"\n"):
        ready, _, _ = select.select([0], [], [], max(0.0, deadline - time.monotonic()))
        chunk = os.read(0, 1) if ready else b""
        if not chunk or len(line) > MAX_PLAN_BYTES:
            raise ValueError(f"no whole plan on standard input within {PLAN_WAIT_S} seconds")
        line += chunk
    return json.loads(line)


def set_read_only(path: str, read_only: bool, recursive: bool) -> None:
    """Make the mount at `path`, and with `recursive` every mount below it, read only or writable."""
    attributes = MountAttr(attr_set=MOUNT_ATTR_RDONLY if read_only else 0, attr_clr=0 if read_only else MOUNT_ATTR_RDONLY)
    call("mount_setattr", ctypes.c_int(AT_FDCWD), path.encode(), ctypes.c_uint(AT_RECURSIVE if recursive else 0),
         ctypes.byref(attributes), ctypes.c_size_t(ctypes.sizeof(attributes)))


def in_new_mount_namespace() -> bool:
    """Whether this process's mount namespace is not that of the host's first process, read before /proc is
    mounted again."""
    return os.readlink("/proc/self/ns/mnt") != os.readlink("/proc/1/ns/mnt")


def main() -> None:
    uid, gid = caller()
    plan = read_plan()
    asked = (plan["binds"], plan["read_only"], plan["writable"], plan["loopback"], plan["own_proc"])
    if any(asked) and not in_new_mount_namespace():
        raise PermissionError("binds, read-only mounts, the loopback and /proc are made only in a new mount namespace")
    if plan["loopback"]:
        loopback_up()
    for source, target, recursive in plan["binds"]:
        call("mount", source.encode(), target.encode(), None, MS_BIND | (MS_REC if recursive else 0), None)
    if plan["read_only"]:
        set_read_only("/", True, recursive=True)
    for path in plan["writable"]:
        set_read_only(path, False, recursive=False)
    if plan["own_proc"]:
        if os.getpid() != 1:
            raise PermissionError("/proc is mounted again only by the first process of a new PID namespace")
        call("mount", b"proc", b"/proc", b"proc", MS_NOSUID | MS_NODEV | MS_NOEXEC, None)
    os.setgroups([])
    os.setresgid(gid, gid, gid)
    os.setresuid(uid, uid, uid)
    if plan["keeper"]:
        os.dup2(0, KEEPER_FD)
    devnull = os.open(os.devnull, os.O_RDONLY)
    os.dup2(devnull, 0)
    os.close(devnull)
    os.chdir(plan["cwd"])
    call("prctl", PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0)
    os.write(1, STARTED_LINE)
    os.execve(plan["argv"][0], plan["argv"], plan["environment"])


if __name__ == "__main__":
    main()
