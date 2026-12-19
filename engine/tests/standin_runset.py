"""run-set's own loop (plan, admission under the cap, rounds, stops, the run.json record) with the attempt stood in.

Nothing here starts Claude Code, Docker or git. `stand_in_attempt` does to the task file what agent.run_attempt does
(queue, save, start, save, end, save) and takes its length, outcome, cost or exception from `behave(task_id, label,
number)`. Made from the audit's `runset_harness.py` (issue #233).
"""

import threading
import time
from contextlib import ExitStack, contextmanager
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from blamingo_engine import runset, states
from blamingo_engine.agent import Limits
from blamingo_engine.agentbinary import AgentBinary
from blamingo_engine.states import Effort, ShellAccess, StatementKind, TestCommandInPrompt
from blamingo_engine.store import RunPaths, save_task, write_json
from blamingo_engine.variants import Variant

BINARY = AgentBinary("2.1.326", Path("/owned/claude"), "0" * 64)
KIND = StatementKind.PULL_REQUEST_WITH_INTERFACE


class Scope:
    def release(self, tag, say=None):
        pass


def make_run(root: Path, n_tasks: int) -> tuple[RunPaths, list[str]]:
    paths = RunPaths(root / "o__r" / "v1")
    paths.tasks.mkdir(parents=True)
    ids = [f"o__r-{i}" for i in range(1, n_tasks + 1)]
    for task_id in ids:
        task = {"id": task_id, "base_commit": "c" + task_id, "changes": []}
        states.new_candidate(task)
        states.accept(task)
        save_task(paths, task)
    write_json(paths.run_file, {"repo": "o/r", "run_id": "v1", "statement_kind": KIND})
    return paths, ids


def arms(*names: str) -> list[runset.Arm]:
    return [runset.Arm(name, Variant(name, "p", "sha-" + name, ["AGENTS.md"]), ShellAccess.CONTAINER_SHELL,
                       TestCommandInPrompt.NOT_NAMED) for name in names]


def silent(*args, **kwargs):
    pass


@contextmanager
def stood_in(behave, started: list, printer=silent):
    lock = threading.Lock()

    def stand_in_attempt(cfg, agent, paths, task, spec, scope, cancel, replaces=None):
        with lock:
            started.append((task["id"], spec.label, spec.number))
        attempt = states.queue_attempt(task, {
            "label": spec.label, "number": spec.number, "agent": agent.name, "model": spec.model, "effort": spec.effort,
            "claude_code_version": spec.binary.version, "auth": "ApiKey", "provider": "Foundry", "remote_flags": "Off",
            "variant": spec.variant.record(), "shell": spec.shell, "test_command_in_prompt": spec.test_command_in_prompt,
            "environment": spec.environment, "stop_check": spec.stop_check, "statement_kind": spec.statement_kind,
            "statement_sha256": "s", "limits": asdict(spec.limits), "cost": {"kind": "NotStarted"}})
        if replaces:
            attempt["replaces"] = replaces
        save_task(paths, task)
        states.start_attempt(attempt)
        save_task(paths, task)
        what = behave(task["id"], spec.label, spec.number)
        deadline = time.monotonic() + what.get("seconds", 0.01)
        while time.monotonic() < deadline and not cancel.is_set():
            time.sleep(0.002)
        if "raise" in what:
            raise what["raise"]
        attempt["cost"] = what.get("cost", {"kind": "Measured", "usd": 0.1})
        if cancel.is_set():
            states.error_attempt(attempt, states.ErrorReason.INTERRUPTED, "stopped")
        else:
            states.grade_attempt(attempt, what.get("outcome", states.Outcome.PASS), "stand-in")
        attempt["total_seconds"] = 0.0
        save_task(paths, task)
        return attempt

    with ExitStack() as stack:
        for target, name, value in (
                (runset, "run_attempt", stand_in_attempt),
                (runset, "interrupt_unfinished", lambda paths, task: []),
                (runset.apikey, "read", lambda: SimpleNamespace(provider=states.Provider.FOUNDRY)),
                (runset.statement, "run_kind", lambda run: KIND),
                (runset.statement, "not_ready", lambda task, kind, arm_kind: None),
                (runset.statement, "refused_rewrite", lambda task: None),
                (runset.statement, "sha256", lambda task, kind: "s"),
                (runset.hostprograms, "versions", lambda: {}),
                (runset.hostprograms, "summary", lambda host: "-"),
                (runset, "bases_of", lambda tasks, labels: {"validated_tasks": {}, "graded_attempts": {}}),
                (runset, "image_key_at", lambda cfg, mirror, commit: commit),
                (runset, "image_tag", lambda cfg, key: key),
                (runset.sandbox, "blamingo_containers", lambda: [])):
            stack.enter_context(mock.patch.object(target, name, value))
        stack.enter_context(mock.patch("builtins.print", printer))
        yield


def run(paths: RunPaths, ids: list[str], the_arms: list[runset.Arm], behave, jobs: int = 4,
        max_cost: float = 100.0, printer=silent) -> tuple[states.SetResult, list]:
    """run-set with the stand-in attempt. Returns its result and the cells started, in order. `printer` stands in
    for `print`."""
    started: list = []
    with stood_in(behave, started, printer):
        result = runset.run_set(SimpleNamespace(base_image="base@sha256:x", gate=[]), SimpleNamespace(name="claude-code"),
                                paths, ids, the_arms, "claude-sonnet-5-5", Effort.MEDIUM, BINARY, Limits(30, 1.0, 600),
                                1, jobs, max_cost, runset.ErrorStop(3, 5), Scope())
    return result, started
