"""Stands where `blamingo-engine` stands and runs the real engine's `cli.main()`, with only what needs GitHub, Docker, a
paid agent or a model call stood in. Run with the engine's interpreter: `uv run --project engine python real_engine.py`.

What is stood in, and with what:
1. The engine's folder of configs is `BLAMINGO_ENGINE_DIR`, the test's copy, so `gap` writes its variant there.
2. `mine` copies the tasks of the stored run `REAL_ENGINE_STORED_RUN` without their attempts, and its repo's mirror.
   The stored run is only read. `validate` records a `validations` entry and nothing else: the stored tasks are
   Validated, and the copy names their gate records, and the attempts' gate results of the same gate, by the gate of
   now.
3. `run_attempt`, the agent and its Grade, replays a stored attempt of the same task: its diff, cost, grade and gate
   result, under the label, number and settings the real `run_attempt` records. `SOURCE` says which stored label stands
   for which arm. Nothing such a run prints is a result.
4. `agent show` and the key check: no copy of the engine's Claude Code is used, and no model is called.

Everything else is the engine's own code: the parser, split, the run_set loop and its `run_sets` entry, report, gate
(which finds nothing to do, because every replayed attempt has a current gate result, as Grade stores one), gap,
prove --plan, pilot-room, compare, prove with its plan record and judgment, and result.
"""

import json
import os
import shutil
import sys
import time
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace

from blamingo_engine import config

ENGINE_DIR = Path(os.environ["BLAMINGO_ENGINE_DIR"])
config.ENGINE_DIR = ENGINE_DIR

from blamingo_engine import agent as agent_module  # noqa: E402
from blamingo_engine import apikey, cli, gate, planted, runset, statement, states, variants  # noqa: E402
from blamingo_engine.agent import AUTH_API_KEY, FLAGS_OFF  # noqa: E402
from blamingo_engine.states import CostKind, Outcome  # noqa: E402
from blamingo_engine.store import RunPaths, save_task, write_json  # noqa: E402

for module in (cli, variants, planted):
    module.ENGINE_DIR = ENGINE_DIR

STORED_RUN = Path(os.environ["REAL_ENGINE_STORED_RUN"])
# The stored attempts by task, label and number, written by `mine` below.
BANK = Path(os.environ["REAL_ENGINE_BANK"])
# The stored label whose attempts stand for each arm. A held-out fix arm is any label that starts with `heldout-` and
# is not `heldout-none`.
SOURCE = {"baseline": "opus-working", "pilot-none": "opus-working", "pilot-fix": "lint2-pilot-rule",
          "heldout-none": "lint-none", "heldout-fix": "lint-rule"}
FIX_ARMS = ("pilot-fix", "heldout-fix")
PROVIDER = SimpleNamespace(value=os.environ["BLAMINGO_PROVIDER"])
BINARY = SimpleNamespace(version=config.CLAUDE_CODE_VERSION, path="/stand-in/claude", sha256="0" * 64,
                         record=lambda: {"version": config.CLAUDE_CODE_VERSION, "path": "/stand-in/claude", "sha256": "0" * 64})


def stand_in_mine(args) -> None:
    paths = RunPaths(Path(args.runs_dir).expanduser().resolve() / config.repo_slug(args.repo) / args.run_id)
    if paths.run_dir.exists():
        sys.exit(f"{paths.run_dir} already exists")
    paths.tasks.mkdir(parents=True)
    if not paths.mirror.exists():
        shutil.copytree(STORED_RUN.parent / "mirror.git", paths.mirror, symlinks=True)
    bank, by_state = {}, {}
    gate_now = gate.definition_sha256(config.load_repo_config(args.repo))
    for file in sorted((STORED_RUN / "tasks").glob("*.json")):
        task = json.loads(file.read_text())
        # The stored records were made under an older name of the gate (the environment names it since decision
        # 204). The copy names them by the gate of now, standing in for a Validate and Grade made now, so `gate` finds
        # nothing to do, as on a run made today; the stored run itself is unchanged.
        stored_gate = task.get("gate", {}).get("definition_sha256")
        if stored_gate:
            task["gate"]["definition_sha256"] = gate_now
        for a in task.pop("attempts", []):
            if stored_gate and a.get("gate_check", {}).get("definition_sha256") == stored_gate:
                a["gate_check"]["definition_sha256"] = gate_now
            if a["status"]["state"] == "Graded":
                bank.setdefault(task["id"], {}).setdefault(a["label"], {})[str(a["number"])] = a
        task["attempts"] = []
        state = task["status"]["state"] + (f"({task['status']['reason']})" if task["status"].get("reason") else "")
        # As after mine: a Validated task was a Candidate then.
        state = "Candidate" if state == "Validated" else state
        by_state[state] = by_state.get(state, 0) + 1
        save_task(paths, task)
    BANK.write_text(json.dumps(bank))
    write_json(paths.run_file, {"repo": args.repo, "run_id": args.run_id, "created_at": states.now(),
                                "statement_kind": "PullRequestWithInterface",
                                "mine": {"window": {"since": args.since, "until": args.until},
                                         "merged_prs": sum(by_state.values()), "by_state": by_state, "host": {}}})
    print(f"run dir: {paths.run_dir}")


def stand_in_validate(args) -> None:
    paths = RunPaths(Path(args.run).expanduser().resolve())
    run = json.loads(paths.run_file.read_text())
    run.setdefault("validations", []).append({"at": states.now(), "base_image": "stand-in", "host": {}, "result": "Completed"})
    write_json(paths.run_file, run)


def made_up_gate_check(task: dict, passed: bool) -> dict:
    """For a cell with no stored attempt of the arm's own label: a gate result in the shape `gate.grade` writes."""
    record = task["gate"]
    return {"at": states.now(), "definition_sha256": record["definition_sha256"], "image": "stand-in",
            "variant_paths_left_out": [], "not_applicable": [], "made_up": True,
            "checks": [{"name": c["name"], "outcome": "Passed" if passed else "Failed", "seconds": 0.0, "output_tail": "made up"}
                       for c in record["checks"] if c["applies"]],
            "state": "Passed" if passed else "Failed"}


def stored_attempt(task: dict, label: str, number: int) -> dict:
    """The stored attempt that stands for this arm's cell: of the arm's own stored label where there is one, else of
    another label, then with a made-up gate result (a pass for a fix arm)."""
    bank = json.loads(BANK.read_text()).get(task["id"], {})
    kind = label if label in SOURCE else ("heldout-fix" if label.startswith("heldout-") else "baseline")
    fix_arm = kind in FIX_ARMS
    for source in (SOURCE[kind], "lint-rule" if fix_arm else "lint-none", "opus-working", "heldout-none", "baseline"):
        numbers = bank.get(source, {})
        for n in (str(number), "1", "2"):
            if n in numbers:
                stored = dict(numbers[n])
                current = stored.get("gate_check", {}).get("definition_sha256") == task["gate"]["definition_sha256"]
                if (source != SOURCE[kind] or not current) and (fix_arm or not current):
                    stored["gate_check"] = made_up_gate_check(task, True)
                stored["replayed_from"] = f"{source}#{n}"
                return stored
    sys.exit(f"stand-in engine: no stored attempt of any label for {task['id']}")


def replay_attempt(cfg, agent, paths, task, spec, scope, cancel, replaces=None) -> dict:
    """The fields and the saves of the real `agent.run_attempt`, in its order: queued and saved, started and saved,
    then the stored attempt's work in place of the agent and Grade, graded and saved."""
    started = time.monotonic()
    attempt = states.queue_attempt(task, {
        "label": spec.label, "number": spec.number, "agent": agent.name, "model": spec.model, "effort": spec.effort,
        "claude_code_version": spec.binary.version, "agent_binary": spec.binary.record(), "auth": AUTH_API_KEY,
        "provider": PROVIDER.value, "remote_flags": FLAGS_OFF,
        "variant": spec.variant.record(), "shell": spec.shell, "test_command_in_prompt": spec.test_command_in_prompt,
        "environment": spec.environment, "stop_check": spec.stop_check,
        "statement_kind": spec.statement_kind or statement.kind_of(task),
        "statement_sha256": statement.sha256(task, spec.statement_kind),
        "limits": asdict(spec.limits), "cost": {"kind": CostKind.NOT_STARTED},
        "run_dir": str(paths.run_dir.resolve()),
    })
    if replaces:
        attempt["replaces"] = replaces
    attempt["session"] = agent_module.new_session(task["id"], attempt["id"])
    save_task(paths, task)
    stored = stored_attempt(task, spec.label, spec.number)
    states.start_attempt(attempt)
    save_task(paths, task)
    kept = ("diff", "cost", "grade_check", "gate_check", "turns", "shell_calls", "test_calls", "wall_seconds", "exit_code",
            "usage", "result_event", "replayed_from")
    attempt.update({k: stored[k] for k in kept if k in stored})
    if os.environ.get("REAL_ENGINE_FIX_COSTS_AS_BASELINE") and spec.label.startswith("heldout-") and spec.label != "heldout-none":
        # So that a test reaches the verdict Accepted and the steps after it: a fix arm's cell costs what the baseline's does.
        attempt["cost"] = stored_attempt(task, "heldout-none", spec.number)["cost"]
    states.grade_attempt(attempt, Outcome(stored["status"]["outcome"]), "replayed: " + stored["status"].get("detail", "")[:200])
    attempt["total_seconds"] = round(time.monotonic() - started, 1)
    save_task(paths, task)
    return attempt


def main() -> None:
    cli.cmd_mine = stand_in_mine
    cli.cmd_validate = stand_in_validate
    cli.cmd_agent_show = lambda args: print(f"Claude Code {BINARY.version} at {BINARY.path}, sha256 {BINARY.sha256}, as installed")
    cli._for_model_calls = lambda: BINARY
    runset.run_attempt = replay_attempt
    runset.apikey.read = lambda: SimpleNamespace(provider=PROVIDER)
    apikey.read = runset.apikey.read
    runset.hostprograms.versions = lambda: {}
    runset.hostprograms.summary = lambda host: "-"
    runset.sandbox.blamingo_containers = lambda: []
    cli.main()


main()
