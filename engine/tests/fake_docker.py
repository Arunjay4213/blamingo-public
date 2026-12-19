"""A stand-in for the `docker` program, for an engine command run whole with no Docker: test_validate_ends.py.

Usage: fake_docker.py <state folder> <docker arguments...>. Every call is appended to `calls.log` in the state folder
as one JSON list. An image is a file under `images/`, a container a file under `containers/` holding its pid. The
files `build_mode` (`hang`, `fail` or absent) and `run_mode` (`hang` or absent) say how `docker build` and a
container's `docker run` behave: a hanging one sleeps HANG_SECONDS, as a long build or test run would.
"""

import hashlib
import json
import os
import signal
import sys
from pathlib import Path
from urllib.parse import quote

HANG_SECONDS = "60"

state, args = Path(sys.argv[1]), sys.argv[2:]
with (state / "calls.log").open("a") as log:
    log.write(json.dumps(args) + "\n")
images, containers = state / "images", state / "containers"
images.mkdir(exist_ok=True)
containers.mkdir(exist_ok=True)


def mode(name: str) -> str:
    return (state / name).read_text().strip() if (state / name).exists() else ""


def option(name: str) -> str:
    return args[args.index(name) + 1]


def kill(container: str) -> None:
    file = containers / container
    if file.exists():
        try:
            os.kill(int(file.read_text()), signal.SIGKILL)
        except ProcessLookupError:
            pass


command = args[0]
if command == "build":
    if mode("build_mode") == "hang":
        (state / "build.pid").write_text(str(os.getpid()))
        os.execvp("sleep", ["sleep", HANG_SECONDS])
    if mode("build_mode") == "fail":
        sys.exit("stand-in docker: the install command failed")
    (images / quote(option("--tag"), safe="")).touch()
elif args[:2] == ["image", "inspect"]:
    ref = args[-1]
    if not (images / quote(ref, safe="")).exists():
        sys.exit(f"Error: No such image: {ref}")
    if "--format" in args:
        print(1000 if "Size" in option("--format") else f"sha256:{hashlib.sha256(ref.encode()).hexdigest()}")
    else:
        print("[]")
elif command == "run" and "--entrypoint" in args:
    print("{}")
elif command == "run":
    name = option("--name")
    (containers / name).write_text(str(os.getpid()))
    if mode("run_mode") == "hang":
        os.execvp("sleep", ["sleep", HANG_SECONDS])
    print("1 passed in 0.01s")
elif command == "kill":
    kill(args[1])
elif command == "inspect":
    print(json.dumps({"ExitCode": 0, "OOMKilled": False, "Error": ""}))
elif command == "rm":
    kill(args[-1])
elif command == "rmi":
    for tag in args[2:]:
        (images / quote(tag, safe="")).unlink(missing_ok=True)
