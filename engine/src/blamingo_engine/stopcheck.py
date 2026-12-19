"""The engine's Stop hook, for an arm with stop check RepoChecks: the agent cannot stop while the repo's checks fail.

Claude Code 2.1.326 runs the hook each time the agent is about to end its turn, on the host, as a program with
arguments and no shell. The hook runs the repo's merge gate (gate.py) on the agent's diff as it stands: each check that
applies to the task, in a container of the task's prepared image, on a fresh checkout of the base commit, exactly as
Grade's gate runs it. While a check fails it prints `{"decision": "block", "reason": ...}`, and Claude Code hands the
reason to the agent as its next message instead of ending the turn. After STOP_CHECK_CAP such answers it lets the agent
stop. Every firing is one line of a log outside the workspace, which becomes the attempt's `stop_checks`.
"""

import hashlib
import json
import os
import shlex
import shutil
import signal
import sys
import time
from dataclasses import asdict, replace
from pathlib import Path

from . import gate, git, states
from .config import GateCheck, RepoConfig, load_repo_config
from .images import ImageScope
from .sandbox import TestOutcome
from .states import GateState, StopCheckDecision
from .store import RunPaths, read_jsonl

# How many times the hook may send the agent back. Claude Code has its own cap of 8 blocks in a row
# (`CLAUDE_CODE_STOP_HOOK_BLOCK_CAP`), which this stays under, so the engine's cap is the one that acts.
STOP_CHECK_CAP = 3
# The first line of every reason the hook gives. The rest names each failing check with the end of its output.
SENT_BACK_TEXT = "The repository's own checks fail on your change, so the change is not done. Fix what they report, then stop again."
# The variables of the engine's environment the hook gets, and no other.
HOOK_ENV = ("PATH", "HOME", "LANG")


def program(workspace: Path) -> Path:
    """The hook's program, beside the workspace.

    Claude Code 2.1.326 tells the agent the hook's whole command with each reason ("Stop hook blocking error from
    command: ..."), so the command is this one short path, which names no folder the agent does not already know.
    """
    return workspace.with_name(workspace.name + ".stop-check")


def write_spec(spec_file: Path, cfg: RepoConfig, paths: RunPaths, task: dict, label: str, image: str, session: str,
               workspace: Path, variant_paths: list[str], log: Path, scratch: Path) -> None:
    """What the hook of one attempt needs, frozen when the attempt starts: the checks, the task's gate record, the
    prepared image and where to write; and the hook's program. `label` names the checkouts of the checks. Raises
    ValueError when the task has no current gate record, since then no check is known to apply.

    The program starts the engine's Python with a fixed environment, so the hook never holds the API key that Claude
    Code's environment has.
    """
    if not gate.is_current(cfg, task):
        raise ValueError(f"{task['id']} has no current gate record; run `gate` on the run first")
    spec_file.write_text(json.dumps({
        "repo": cfg.repo, "run_dir": str(paths.run_dir), "label": label, "image": image, "session": session,
        "workspace": str(workspace), "task": {"id": task["id"], "base_commit": task["base_commit"], "gate": task["gate"]},
        "checks": [asdict(check) for check in cfg.gate], "variant_paths": variant_paths,
        "log": str(log), "scratch": str(scratch), "cap": STOP_CHECK_CAP,
    }, indent=2))
    spec_file.chmod(0o444)
    fixed = " ".join(shlex.quote(f"{name}={os.environ[name]}") for name in HOOK_ENV if name in os.environ)
    run = program(workspace)
    run.write_text(f"#!/bin/sh\nexec {shutil.which('env') or '/usr/bin/env'} -i {fixed} {shlex.quote(sys.executable)} "
                   f"-I -m blamingo_engine.stopcheck {shlex.quote(str(spec_file))}\n")
    run.chmod(0o555)


def hook(workspace: Path, timeout_seconds: int) -> dict:
    """The Stop hook entry of the session's settings, in the exec form (`args`), so no shell of the host reads it.

    Its time limit is the attempt's, so the engine's own time limit is the one that ends a long check.
    """
    return {"type": "command", "command": str(program(workspace)), "args": [], "timeout": timeout_seconds}


def reason(checked: dict) -> str:
    """What the agent is told when it is sent back: the fixed line, then each check that did not pass with its output."""
    parts = [SENT_BACK_TEXT]
    if checked.get("detail"):
        parts.append(checked["detail"])
    sources = {c["name"]: c["source"] for c in checked["definitions"]}
    for check in checked["checks"]:
        if check["outcome"] != TestOutcome.PASSED:
            exit_code = check.get("run", {}).get("code")
            parts.append(f"Check `{check['name']}` ({sources.get(check['name'], '')}), exit {exit_code}:\n"
                         f"{check['output_tail'].strip()}")
    return "\n\n".join(parts)


def run_checks(spec: dict, number: int) -> dict:
    """The gate on the workspace's diff as it stands now."""
    cfg = replace(load_repo_config(spec["repo"]), gate=[GateCheck(**c) for c in spec["checks"]])
    scratch = Path(spec["scratch"])
    scratch.mkdir(parents=True, exist_ok=True)
    diff = git.diff_of_copy(Path(spec["workspace"]), scratch)
    # A hook check runs in the CI lint image, which the agent's own container already is, so it is found and kept.
    with ImageScope(keep=True) as scope:
        checked = gate.grade(cfg, RunPaths(Path(spec["run_dir"])), spec["task"], diff, f"{spec['label']}-stop{number}",
                             spec["image"], spec["variant_paths"], scope, spec["session"])
    return {**checked, "diff_sha256": hashlib.sha256(diff.encode("utf-8", "surrogateescape")).hexdigest()[:16],
            "definitions": spec["checks"]}


DECISION_OF_STATE = {GateState.PASSED: StopCheckDecision.PASSED, GateState.FAILED: StopCheckDecision.SENT_BACK,
                     GateState.NOT_COMPLETED: StopCheckDecision.NOT_COMPLETED}


def fire(spec: dict, hook_input: dict) -> tuple[dict, dict | None]:
    """One firing: the log line, and the answer for Claude Code, None to let the agent stop."""
    earlier = read_jsonl(Path(spec["log"]))
    entry = {"number": len(earlier) + 1, "at": states.now(), "stop_hook_active": hook_input.get("stop_hook_active"),
             "environment": sorted(os.environ)}
    started = time.monotonic()
    answer = None
    try:
        if sum(1 for e in earlier if e["decision"] == StopCheckDecision.SENT_BACK) >= spec["cap"]:
            entry["decision"] = StopCheckDecision.CAP_REACHED
        else:
            checked = run_checks(spec, entry["number"])
            entry["decision"] = DECISION_OF_STATE[GateState(checked["state"])]
            entry["gate"] = {k: v for k, v in checked.items() if k != "definitions"}
            if entry["decision"] is StopCheckDecision.SENT_BACK:
                answer = {"decision": "block", "reason": reason(checked)}
                entry["reason"] = answer["reason"]
    except Exception as e:  # noqa: BLE001 - the agent must be let stop whatever went wrong here, and the line says what
        entry.update(decision=StopCheckDecision.ENGINE_ERROR, detail=f"{type(e).__name__}: {e}"[-1500:])
    entry["seconds"] = round(time.monotonic() - started, 1)
    return entry, answer


def summary(fired: list[dict]) -> dict:
    """An attempt's `stop_check_summary`: how often the hook fired, how often it sent the agent back, and its last answer."""
    return {"cap": STOP_CHECK_CAP, "fired": len(fired),
            "sent_back": sum(1 for e in fired if e["decision"] == StopCheckDecision.SENT_BACK),
            "last": fired[-1]["decision"] if fired else None}


def not_run_as_set(fired: list[dict] | None, subtype: str, killed_at_time_limit: bool) -> str | None:
    """Why an attempt of a RepoChecks arm did not get its stop check, or None when it did.

    A session that ended its turn on its own (result `success`, not killed) passed the Stop hook at least once. One that
    ended at its turn or dollar limit, or was killed, may never have reached it.
    """
    errors = [e for e in fired or [] if e["decision"] == StopCheckDecision.ENGINE_ERROR]
    if errors:
        return f"firing {errors[0]['number']} of the stop check failed: {errors[0].get('detail', '')}"
    if not fired and subtype == "success" and not killed_at_time_limit:
        return "the session ended its turn and the stop check never fired"
    return None


def _stop_on_term(_signum, _frame) -> None:
    # SIGTERM from Claude Code at the hook's time limit: exit through `finally`, which removes the check's container.
    raise SystemExit(1)


def main() -> None:
    signal.signal(signal.SIGTERM, _stop_on_term)
    spec = json.loads(Path(sys.argv[1]).read_text())
    try:
        hook_input = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        hook_input = {}
    entry, answer = fire(spec, hook_input)
    # One unbuffered append is one write, so a line is never half written.
    with open(spec["log"], "ab", buffering=0) as log:
        log.write((json.dumps(entry) + "\n").encode())
    if answer is not None:
        print(json.dumps(answer), flush=True)


if __name__ == "__main__":
    main()
