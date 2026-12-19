"""The shell behind the agent's Bash tool: every command line runs in a container that sees only the workspace.

Claude Code starts the program named in `CLAUDE_CODE_SHELL` for everything its Bash tool runs. The engine names this
module there, so no line the agent writes is ever parsed or run by a shell on the host, and Claude Code can allow the
whole Bash tool. What a line can do is set here, by the attempt's shell access: anything, or only the test command.
The container is a new one per call with environment Prepared, and the attempt's one environment container with Bare.
"""

import json
import os
import re
import shlex
import shutil
import sys
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from . import git, proc
from .config import RepoConfig, load_repo_config
from .sandbox import environment_name, pytest_counts, run_container, run_in_environment, test_command
from .states import CALL_REFUSED, Environment, RunEnd, ShellAccess, now

# Claude Code takes a shell override only when its path contains "bash" or "zsh".
SHELL_NAME = "bash"
# With TestCommandOnly the line runs in a restricted bash (`bash -r`): no `cd`, no command name with a slash, no
# redirect to a file, and a PATH that holds only the test command and these programs, which read and never write.
# A rule on the text of a line would not hold: with only the first word checked, `claude-opus-5-5` wrote
# `blamingo-test --co -q tests; sed -i ...; ruff check ...` in 4 of 4 attempts.
TEST_COMMAND_NAME = "blamingo-test"
FILTERS = ("cat", "cut", "grep", "head", "sort", "tail", "tr", "uniq", "wc")
# Dependencies keep data compressed (botocore's service models are `.json.gz`). `gzip` itself is not on the PATH,
# because `gzip <file>` replaces the file; this one only writes what it reads to its output.
ZCAT = "zcat"
RESTRICTED_PATH = "/tmp/.blamingo-bin"
# What the restricted bash prints for a command it does not run. A call with such a line cost the agent a turn.
RESTRICTED_MESSAGE = re.compile(r"^\S*bash: line \d+: .*(restricted|command not found|readonly variable)", re.MULTILINE)
# The attempt key and file name its calls are kept under.
CALLS_KEYS = {ShellAccess.TEST_COMMAND_ONLY: "test_calls", ShellAccess.CONTAINER_SHELL: "shell_calls"}
# Exit codes for ends that are not the command's own, chosen to match what a shell user would expect.
INFRA_EXIT = {RunEnd.TIMED_OUT: 124, RunEnd.OUT_OF_MEMORY: 137, RunEnd.DOCKER_ERROR: 125}
REFUSED_EXIT = 126
# Calls of one attempt run at once and none waits for another: Claude Code moves a command to the background when it
# passes Claude Code's own time limit or when the agent asks, and the agent goes on with other commands. A Bare call
# locks this file beside the shell (see sandbox.run_in_environment).
RUNNING_LOCK = "running"
# The workspace's files when the agent starts, one path per line, beside the shell.
REPO_FILES = "repo-files.txt"
FILES_GONE_SHOWN = 10
# Folders whose files a call can drop with no loss: what a test run writes (git.LOCAL_EXCLUDES) and `.git`.
WATCHED_NOT = frozenset({".git", "__pycache__", ".pytest_cache"})

# How Claude Code 2.1.296 hands a Bash tool command to its shell: `-c`, or `-c -l` when it has no shell snapshot, then
# one script that ends `eval '<the command>' < /dev/null && pwd -P >| <file>`. The command is one word made of
# single-quoted pieces, with `"'"` for each quote inside it; a command of plain characters only, such as `pwd`, is
# not quoted; a command with a here-document has no `< /dev/null`. The scripts were recorded on 2.1.296; on 2.1.326
# every command of tests/claude_probe.py is read back from its script to the exact line.
EVAL = " && eval "
QUOTED_PIECE = re.compile(r"'[^']*'|\"'\"|[\w@%+=:,./-]+", re.ASCII)
AFTER_COMMAND = re.compile(r"(?: < /dev/null)? && pwd -P >\| \S+")
# The two calls Claude Code makes for itself before the first command: it reads the environment and saves a snapshot
# of the user's shell setup. Neither holds anything the agent wrote, and the container needs neither.
SETUP_SCRIPT = re.compile(r"env|SNAPSHOT_FILE=\S+\n.*", re.DOTALL)


class Request(StrEnum):
    """What one start of the shell is."""

    COMMAND = "Command"
    SETUP = "Setup"
    UNKNOWN = "Unknown"


@dataclass(frozen=True)
class Parsed:
    request: Request
    line: str = ""


def parse_request(args: list[str]) -> Parsed:
    """Read the arguments Claude Code starts its shell with. Anything not in a known form is UNKNOWN and is never run.

    `--line <line>` is the form for a person or a test, which Claude Code never sends.
    """
    if len(args) == 2 and args[0] == "--line":
        return Parsed(Request.COMMAND, args[1])
    if args[:2] == ["-c", "-l"]:
        args = ["-c", *args[2:]]
    if len(args) != 2 or args[0] != "-c":
        return Parsed(Request.UNKNOWN)
    script = args[1]
    start = script.find(EVAL)
    if start >= 0:
        at, pieces = start + len(EVAL), []
        while piece := QUOTED_PIECE.match(script, at):
            pieces.append("'" if piece[0] == "\"'\"" else piece[0][1:-1] if piece[0][0] == "'" else piece[0])
            at = piece.end()
        if pieces and AFTER_COMMAND.fullmatch(script, at):
            return Parsed(Request.COMMAND, "".join(pieces))
    return Parsed(Request.SETUP if SETUP_SCRIPT.fullmatch(script) else Request.UNKNOWN)


def test_args(line: str) -> list[str]:
    """The pytest arguments of a line that starts with the test command: the words after it, up to the first shell operator."""
    lexer = shlex.shlex(line, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    words: list[str] = []
    try:
        for word in lexer:
            if word and all(c in lexer.punctuation_chars for c in word):
                # `2>&1` leaves its file descriptor behind as the last word.
                if word[0] in "<>" and words and words[-1].isdigit():
                    words.pop()
                break
            words.append(word)
    except ValueError:
        pass
    return words[1:] if words[:1] == [TEST_COMMAND_NAME] else []


def container_command(cfg: RepoConfig, shell: ShellAccess, line: str) -> list[str]:
    """What the container runs for one line: bash on the line, restricted to the test command when the attempt has only that."""
    if shell is ShellAccess.CONTAINER_SHELL:
        return ["bash", "-c", line]
    test = " ".join(shlex.quote(w) if w != "{args}" else '"$@"' for w in test_command(cfg, ["{args}"]))
    # The unrestricted part makes the PATH folder, then replaces itself with the restricted bash that runs the line.
    setup = (f"mkdir {RESTRICTED_PATH} && printf '#!/bin/sh\\nexec %s\\n' {shlex.quote(test)} > {RESTRICTED_PATH}/{TEST_COMMAND_NAME}"
             f" && printf '#!/bin/sh\\nexec %s -cd \"$@\"\\n' \"$(command -v gzip)\" > {RESTRICTED_PATH}/{ZCAT}"
             f" && chmod +x {RESTRICTED_PATH}/{TEST_COMMAND_NAME} {RESTRICTED_PATH}/{ZCAT}"
             f" && for f in {' '.join(FILTERS)}; do ln -s \"$(command -v $f)\" {RESTRICTED_PATH}/$f; done"
             f" && PATH={RESTRICTED_PATH} exec \"$BASH\" -r -c \"$1\"")
    return ["bash", "-c", setup, "bash", line]


def background_output_dir(workspace: Path) -> Path:
    """The folder Claude Code is given as `CLAUDE_CODE_TMPDIR` for the agent of `workspace`, beside the workspace.

    Claude Code writes the output of a background command there, under `claude-<uid>/<project>/<session>/tasks/`, and
    gives the agent that path. Every call's container has the folder read-only at the same path, so the agent reads
    the file with the shell as it would on its own machine, and with the Read tool as Claude Code tells it to.
    """
    return workspace.with_name(workspace.name + ".claude-tmp")


def write_shell(tools_dir: Path, cfg: RepoConfig, image: str, workspace: Path, calls_log: Path, session: str,
                shell: ShellAccess, environment: Environment = Environment.PREPARED) -> Path:
    """The program for `CLAUDE_CODE_SHELL`, outside the workspace, so neither the agent's file tools nor a container can change it.

    It also makes the folder of background_output_dir, private, as Claude Code wants it.
    """
    tools_dir.mkdir(parents=True)
    background_output_dir(workspace).mkdir(mode=0o700, exist_ok=True)
    spec = tools_dir / "spec.json"
    spec.write_text(json.dumps({
        "repo": cfg.repo, "image": image, "workspace": str(workspace), "shell": shell, "environment": environment,
        "calls_log": str(calls_log), "session": session, "timeout_seconds": cfg.test_timeout_seconds,
    }, indent=2))
    (tools_dir / RUNNING_LOCK).touch()
    program = tools_dir / SHELL_NAME
    # -I: ignore PYTHON* variables and never import from the current directory, which is the agent's workspace.
    program.write_text(
        "#!/bin/sh\n"
        f"exec {shlex.quote(sys.executable)} -I -m blamingo_engine.agentcall {shlex.quote(str(spec))} \"$@\"\n"
    )
    # The repository's files as the agent gets them, so a call that leaves one gone can say it is the repository's.
    files = sorted(workspace_files(workspace))
    (tools_dir / REPO_FILES).write_text("".join(f"{f}\n" for f in files))
    (tools_dir / REPO_FILES).chmod(0o444)
    spec.chmod(0o444)
    program.chmod(0o555)
    tools_dir.chmod(0o555)
    return program


def workspace_files(workspace: Path) -> set[str]:
    """Every file of the workspace, by its path in it, but those of folders a test run or an install writes and the
    diff leaves out (`__pycache__`, `.pytest_cache`, a virtual environment) and of `.git`."""
    found = set()
    for folder, dirs, names in os.walk(workspace):
        dirs[:] = [d for d in dirs if d not in WATCHED_NOT and not (Path(folder, d) / git.VENV_MARKER).is_file()]
        found.update(str(Path(folder, name).relative_to(workspace)) for name in names)
    return found


def _listed(paths: list[str]) -> str:
    return ", ".join(paths[:FILES_GONE_SHOWN]) + (f" and {len(paths) - FILES_GONE_SHOWN} more"
                                                   if len(paths) > FILES_GONE_SHOWN else "")


def shell_started_marker(calls_log: Path) -> Path:
    """A file the shell makes the first time Claude Code starts it, so the engine knows the Bash tool went through it."""
    return calls_log.with_name(calls_log.name + ".started")


def remove_tools(tools_dir: Path) -> None:
    if tools_dir.exists():
        tools_dir.chmod(0o755)
        shutil.rmtree(tools_dir)


def _record(call: dict) -> str:
    return json.dumps({"at": now(), **call}) + "\n"


def _refuse(spec: dict, line: str, why: str) -> None:
    with open(spec["calls_log"], "a") as log:
        log.write(_record({"line": line, "end": {"kind": CALL_REFUSED, "detail": why}, "seconds": 0.0, "output_tail": ""}))
    print(f"blamingo: {why}", file=sys.stderr)
    sys.exit(REFUSED_EXIT)


def main() -> None:
    spec = json.loads(Path(sys.argv[1]).read_text())
    shell = ShellAccess(spec["shell"])
    shell_started_marker(Path(spec["calls_log"])).touch()
    parsed = parse_request(sys.argv[2:])
    if parsed.request is Request.SETUP:
        return
    if parsed.request is Request.UNKNOWN:
        _refuse(spec, " ".join(sys.argv[2:])[:2000], "the engine does not know this form of shell start, so it ran nothing")
    if not parsed.line.strip():
        _refuse(spec, parsed.line, "the command line is empty")
    cfg = load_repo_config(spec["repo"])
    workspace = Path(spec["workspace"])
    tools_dir = Path(sys.argv[1]).parent
    repo_files = set((tools_dir / REPO_FILES).read_text().splitlines()) if (tools_dir / REPO_FILES).exists() else set()
    before = workspace_files(workspace)
    # The output goes to Claude Code as it comes, so the file of a background command fills while the command runs.
    if Environment(spec["environment"]) is Environment.BARE:
        # By absolute path: the agent can write to the first folders of the container's PATH.
        run = run_in_environment(cfg, environment_name(spec["session"]), ["/bin/bash", "-c", parsed.line],
                                 spec["timeout_seconds"], workdir=str(workspace), running=tools_dir / RUNNING_LOCK,
                                 echo=True)
    else:
        run = run_container(cfg, spec["image"], workspace, container_command(cfg, shell, parsed.line),
                            spec["timeout_seconds"], session=spec["session"], target=str(workspace),
                            background_output=background_output_dir(workspace), echo=True)
    call = {"line": parsed.line}
    if shell is ShellAccess.TEST_COMMAND_ONLY:
        call["args"] = test_args(parsed.line)
        call["restricted"] = RESTRICTED_MESSAGE.search(run.stderr) is not None
    gone = sorted(before - workspace_files(workspace))
    if gone:
        # A file moved to /tmp to try the code without it is lost when the call's container goes (tox 4332, audit of
        # 2026-11-19, part 4, item 4), and a deleted file is a deletion in the diff. The agent is told at once, for a
        # file of the repository and for one it made in an earlier call (the review's item I) alike.
        call["files_gone"] = gone
        ours = [f for f in gone if f in repo_files]
        made = [f for f in gone if f not in repo_files]
        if ours:
            print(f"\nblamingo: since this call started, {len(ours)} file(s) of the repository are gone from the workspace: "
                  f"{_listed(ours)}. Nothing outside the workspace, /tmp included, is kept after a call, and a file that "
                  "is not back is deleted in your diff.", file=sys.stderr)
        if made:
            print(f"\nblamingo: since this call started, {len(made)} file(s) you made in an earlier call are no longer at "
                  f"their paths: {_listed(made)}. Nothing outside the workspace, /tmp included, is kept after a call, and "
                  "a file that is not in the workspace is not in your diff.", file=sys.stderr)
    record = _record({**call, "end": run.summary(), "seconds": run.seconds,
                      "output_tail": proc.tail(run.stdout + run.stderr, 1500)})
    # Calls of one attempt end at the same time, and an unbuffered append is one write, so two records never mix.
    with open(spec["calls_log"], "ab", buffering=0) as log:
        log.write(record.encode())
    if run.end is RunEnd.EXITED:
        sys.exit(run.exit_code)
    print(f"\nblamingo: {run.end}: {run.detail} (the command did not finish)", file=sys.stderr)
    sys.exit(INFRA_EXIT[run.end])


# Python prints this for a missing import under ModuleNotFoundError, under ImportError (a pytest plugin), and for `python -m`.
MISSING_MODULE = "No module named"


def setup_effort(calls: list[dict]) -> dict:
    """What the shell calls show of the work before the first test run, read from their output only.

    A test run is a call whose output ends with a pytest summary line that counts a passed or a failed test.
    Which calls were installs is not said: that would be a guess from the text of the line.
    """
    def ran_tests(call: dict) -> bool:
        counts = pytest_counts(call["output_tail"])
        return bool(counts.get("passed") or counts.get("failed"))

    first = next((i for i, call in enumerate(calls) if ran_tests(call)), None)
    before = calls if first is None else calls[:first]
    return {
        "first_test_run_call": None if first is None else first + 1,
        "calls_before_first_test_run": len(before),
        "calls_not_exit_0_before_first_test_run": sum(
            1 for c in before if c["end"]["kind"] != RunEnd.EXITED or c["end"].get("code") != 0),
        "seconds_in_calls_before_first_test_run": round(sum(c["seconds"] for c in before), 1),
        "calls_with_missing_module": sum(1 for c in calls if MISSING_MODULE in c["output_tail"]),
    }


if __name__ == "__main__":
    main()
