"""A stand-in for `blamingo-engine` that takes the same commands, records each call and does no work.

It writes what the real engine writes where the server reads it: task files with every agent attempt and its cost,
saved as the attempt starts and ends; a `run_sets` entry per agent command with the settings it ran with; a
`validations` entry per `validate`; `commands` in `cluster.json`; `at` in `fix-notes.json` and `prove.json`.

`validate` waits while the file named by STUB_ENGINE_HOLD exists, and a `run-set` whose scripted end is `Hold` saves one
Graded and one Running attempt and waits while that name with `.run-set` added exists, so a test can stop the server in
the middle of a step. `validate` takes `validate_stop_seconds` to end after SIGTERM, as the real one takes to kill its
containers and remove its images, then records `StoppedByUser` and exits 2 as it does, and writes `<log>.validate-stopped`.
The file named by STUB_ENGINE_SCRIPT says how the commands end, one entry per call of the command, in order:
`validate_ends`, `working_runs`, `heldout_runs`, `pilot_runs`, `prove_runs`, `cluster_ends`, `fix_ends` (`Written`, or a
state with its reason such as `NoFix(NoCountedCause)`), `gap_end`; then `verdict`, `reason`, `power` (null when a data
condition failed), `result` and `fix` for `prove` and `result`. `mine` is what `mine` records, `split` the sizes of the
two sets, `validate_rejected` the tasks `validate` rejects by reason, `fix_patch` and `gap_patch` the text of the
patches, `plan` what `prove --plan` prints for its 3 rounds (`power`, `cost_usd_mean`, `tasks_without_result`,
`does_not_apply_at`), `pilot_room` the room it prints, `pilot`
the passes per arm `compare` prints for the pilot, `setups` what it prints for two stored labels, `gap_rules` the rules of the patch `gap` writes, and `claude_code_version` what
`agent show` names. `result` writes the script's `result` as the real one would for this run: `heldOutOutcome` is
`prove.json`'s outcome, and with no `causes.json` no cluster has a named cause.
Every command refuses what the real one refuses where the server could get it wrong: `run-set` and `prove` an arm
without the shell in the container (`docs/DECISIONS.md`, decision 83), `gap` a baseline of fewer than 3 rounds, `prove`
another number of rounds than it recorded, `result` a held-out label beside `prove.json`.
`test_real_engine.py` runs the same server against the real engine, for what no stub can promise.
"""

import hashlib
import json
import os
import re
import signal
import sys
import time
import tomllib
from pathlib import Path

STOPPED_EXIT, NO_FIX_EXIT, NO_IMAGE_BUILT_EXIT = 2, 3, 3
SHELL = "ContainerShell"
ATTEMPT_LIMIT_USD = 0.05
# What one attempt costs, per command. The first attempt of every working-set run reports no cost, and is counted at
# its limit of ATTEMPT_LIMIT_USD.
ATTEMPT_USD = {"working": 0.01, "heldout": 0.015, "pilot": 0.025, "prove": 0.005}
# One cluster command: a call with a measured cost, one that reported none, and one that was never started.
CLUSTER_CALLS = [{"cost": {"kind": "Measured", "usd": 0.4}}, {"cost": {"kind": "Unknown"}}, {"cost": {"kind": "NotStarted"}}]
FIX_CALL_USD = 0.05
# The rules of the patch `gap` writes unless the script says otherwise: kind, name, human share, attempts share, tasks.
GAP_RULES = [("GateCheck", "lint", "20/20", "51/60", 3), ("Signal", "test-function", "19/20", "50/60", 2)]


def option(args: list[str], name: str) -> str:
    return args[args.index(name) + 1]


def options(args: list[str], name: str) -> list[str]:
    return [args[i + 1] for i, a in enumerate(args) if a == name]


def read(path: Path) -> dict:
    return json.loads(path.read_text())


def write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))


def engine_dir() -> Path:
    return Path(os.environ["BLAMINGO_ENGINE_DIR"])


def settings(script: dict, run_dir: Path | None = None) -> dict:
    """What an agent command records it ran with; with `run_dir`, the limits of an attempt too, as `run_sets` holds them."""
    agent = tomllib.loads((engine_dir() / "agents" / "claude-code.toml").read_text())
    recorded = {"model": agent["model"], "effort": agent["effort"], "claude_code_version": script.get("claude_code_version", "2.1.326"),
                "provider": os.environ["BLAMINGO_PROVIDER"]}
    if run_dir:
        repo = tomllib.loads((engine_dir() / "repos" / f"{read(run_dir / 'run.json')['repo'].replace('/', '__')}.toml").read_text())
        recorded["limits"] = {"max_turns": agent["max_turns"], "max_budget_usd": agent["max_budget_usd"],
                              "timeout_seconds": repo["attempt_timeout_seconds"]}
    return recorded


def early(ended: str) -> None:
    """Two ends any command can have before it records anything. `UsageError`: what the engine's argument parser
    does with an option it does not know, and `uv run` when it cannot start the engine, exit 2. `Refused`: a refusal
    of the engine, exit 1."""
    if ended == "UsageError":
        print("usage: blamingo-engine [-h] COMMAND\nblamingo-engine: error: unrecognized arguments", file=sys.stderr)
        sys.exit(2)
    if ended == "Refused":
        sys.exit("stub engine: refused")


def held(path: str) -> None:
    while Path(path).exists():
        time.sleep(0.05)


def task_file(run_dir: Path, task_id: str) -> Path:
    return run_dir / "tasks" / f"{task_id}.json"


def add_attempts(run_dir: Path, task_ids: list[str], labels: list[str], rounds: int, usd: float, unknown_first: bool = False) -> None:
    for n, task_id in enumerate(task_ids):
        task = read(task_file(run_dir, task_id))
        for label in labels:
            for number in range(1, rounds + 1):
                cost = {"kind": "Unknown"} if unknown_first and n == 0 and number == 1 and label == labels[0] else {"kind": "Measured", "usd": usd}
                task.setdefault("attempts", []).append({"label": label, "number": number, "cost": cost,
                                                        "limits": {"max_budget_usd": ATTEMPT_LIMIT_USD}, "status": {"state": "Graded"}})
        write(task_file(run_dir, task_id), task)


def refuse_other_settings(run_dir: Path, labels: list[str], script: dict) -> None:
    """As the real engine: a label whose attempts ran with other settings, the limits of an attempt included, gets no more."""
    now = settings(script, run_dir)
    for entry in read(run_dir / "run.json").get("run_sets", []):
        shared = [arm["label"] for arm in entry["arms"] if arm["label"] in labels]
        differ = {k: (entry[k], v) for k, v in now.items() if entry.get(k) != v}
        if shared and differ:
            sys.exit(f"label {shared[0]} already has attempts with other settings: {differ}")


def record_run_set(run_dir: Path, labels: list[str], ended: str, script: dict) -> None:
    run = read(run_dir / "run.json")
    run.setdefault("run_sets", []).append({"arms": [{"label": label} for label in labels], "result": ended, **settings(script, run_dir)})
    write(run_dir / "run.json", run)


def arm(text: str) -> tuple[str, str]:
    """The label and variant of an `--arm`, which must give the agent the shell in the container."""
    name, *rest = text.split(",")
    label, _, variant = name.partition("=")
    if rest != [SHELL]:
        sys.exit(f"stub engine: the arm {label} has the settings {rest}, not [{SHELL!r}]")
    return label, variant or "none"


def end_stopped(command: str, ended: str) -> None:
    if ended == "StoppedByAuth":
        print(f"stub engine: {command} ended {ended}")
        sys.exit(1)
    if ended != "Completed":
        print(f"stub engine: {command} ended {ended}")
        sys.exit(STOPPED_EXIT)


def sets(run_dir: Path) -> dict:
    return read(run_dir / "run.json")["split"]


def run_set(args: list[str], script: dict, earlier: list[list[str]]) -> None:
    run_dir, arms = Path(option(args, "--run")), [arm(a) for a in options(args, "--arm")]
    labels, rounds = [label for label, _ in arms], int(option(args, "--attempts")) if "--attempts" in args else 1
    if "--tasks" in args:
        kind, task_ids = "pilot", option(args, "--tasks").split(",")
        unknown = [t for t in task_ids if t not in sets(run_dir)["working"]]
        if unknown:
            sys.exit(f"stub engine: not working-set tasks: {unknown}")
        if arms[1][1] != "none" and not (engine_dir() / "variants" / f"{arms[1][1]}.patch").exists():
            sys.exit(f"stub engine: no variants/{arms[1][1]}.patch")
    else:
        kind = option(args, "--set")
        task_ids = sets(run_dir)["working" if kind == "working" else "held_out"]
    same = sum(1 for a in earlier if a[0] == "run-set" and ("--tasks" in a) == ("--tasks" in args)
               and ("--tasks" in a or option(a, "--set") == option(args, "--set")))
    ended = script[{"working": "working_runs", "heldout": "heldout_runs", "pilot": "pilot_runs"}[kind]][same]
    early(ended)
    refuse_other_settings(run_dir, labels, script)
    if ended == "Hold":
        add_attempts(run_dir, task_ids[:1], labels, 1, ATTEMPT_USD[kind])
        task = read(task_file(run_dir, task_ids[1]))
        task.setdefault("attempts", []).append({"label": labels[0], "number": 1, "cost": {"kind": "NotStarted"},
                                                "limits": {"max_budget_usd": ATTEMPT_LIMIT_USD}, "status": {"state": "Running"}})
        write(task_file(run_dir, task_ids[1]), task)
        held(os.environ["STUB_ENGINE_HOLD"] + ".run-set")
        sys.exit("stub engine: a held run-set is only ever killed")
    add_attempts(run_dir, task_ids, labels, rounds, ATTEMPT_USD[kind], unknown_first=kind == "working")
    record_run_set(run_dir, labels, ended, script)
    end_stopped("run-set", ended)


def validate(args: list[str], script: dict, earlier_calls: int) -> None:
    run_dir = Path(option(args, "--run"))
    stop_seconds = script.get("validate_stop_seconds", 0)
    if stop_seconds:
        def stop_slowly(*_) -> None:
            time.sleep(stop_seconds)
            run = read(run_dir / "run.json")
            run.setdefault("validations", []).append({"result": "StoppedByUser"})
            write(run_dir / "run.json", run)
            Path(os.environ["STUB_ENGINE_LOG"] + ".validate-stopped").write_text("stopped after SIGTERM\n")
            sys.exit(STOPPED_EXIT)
        signal.signal(signal.SIGTERM, stop_slowly)
    held(os.environ["STUB_ENGINE_HOLD"])
    ends = script.get("validate_ends", [])
    ended = ends[earlier_calls] if earlier_calls < len(ends) else "Completed"
    early(ended)
    names = [f"{name}-{n}" for name, size in script["split"].items() for n in range(size)]
    states = [(task_id, {"state": "Validated"}) for task_id in names] + [
        (f"rejected-{reason}-{n}", {"state": "Rejected", "reason": reason})
        for reason, count in script.get("validate_rejected", {}).items() for n in range(count)]
    for task_id, status in states:
        if not task_file(run_dir, task_id).exists():
            write(task_file(run_dir, task_id), {"id": task_id, "status": status})
    run = read(run_dir / "run.json")
    run.setdefault("validations", []).append({"result": ended})
    write(run_dir / "run.json", run)
    if ended == "NoImageBuilt":
        print("validate: NoImageBuilt; every task's image failed to build")
        sys.exit(NO_IMAGE_BUILT_EXIT)
    if ended != "Completed":
        print(f"validate: {ended}; run validate again to resume")
        sys.exit(STOPPED_EXIT)


def gap(args: list[str], script: dict, earlier: list[list[str]]) -> None:
    run_dir, name = Path(option(args, "--run")), option(args, "--variant")
    working = [a for a in earlier if a[0] == "run-set" and "--set" in a and option(a, "--set") == "working"]
    if option(args, "--label") != "baseline" or not working or option(working[-1], "--attempts") != "3":
        sys.exit("stub engine: the tasks of baseline have fewer than 3 attempts with a gate result; the baseline needs at least 3 rounds")
    ended = script.get("gap_end", "Written")
    early(ended)
    # A written patch's rules are its `sentences`, in the shape of gap.json (engine/README.md).
    sentences = [{"text": f"stub sentence for {name}", "quote": [], "kind": kind, "gap": name,
                  "tasks": [f"working-{n}" for n in range(tasks)], "human": human, "attempts": attempts}
                 for kind, name, human, attempts, tasks in script.get("gap_rules", GAP_RULES)]
    write(Path(option(args, "--json")), {"result": ended, "run": str(run_dir)} | ({"sentences": sentences} if ended == "Written" else {}))
    if ended == "Written":
        target = engine_dir() / "variants" / f"{name}.patch"
        if target.exists() and target.read_text() != script["gap_patch"]:
            sys.exit(f"stub engine: variants/{name}.patch exists with another text")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(script["gap_patch"])
        return
    print(f"gap: {ended}")
    sys.exit(NO_FIX_EXIT)


def variant_record(name: str) -> dict:
    patch = engine_dir() / "variants" / f"{name}.patch"
    if not patch.exists():
        sys.exit(f"stub engine: --fix-variant {name}: no variants/{name}.patch")
    return {"name": name, "sha256": hashlib.sha256(patch.read_bytes()).hexdigest()}


def plan(args: list[str], script: dict) -> None:
    run_dir = Path(option(args, "--run"))
    if option(args, "--baseline") != "baseline" or "--outcome" not in args:
        sys.exit("stub engine: the plan is from the working-set baseline, on an outcome")
    if "--attempts" in args:
        sys.exit("stub engine: with --plan give only --run, --baseline, --outcome, --baseline-variant, --leave-out, "
                 "--fix-variant and --max-cost: a proof runs 3 rounds")
    fix = variant_record(option(args, "--fix-variant"))
    split, given = sets(run_dir), script["plan"]
    tasks, held_out = len(split["working"]) - given.get("tasks_without_result", 0), len(split["held_out"])
    cost, attempts_to_run = given["cost_usd_mean"], held_out * 3 * 2
    # `uv run` writes lines like this one to the standard error of the real command.
    print("Installed 1 package in 2ms", file=sys.stderr)
    print(json.dumps({
        "label": "baseline", "outcome": option(args, "--outcome"), "tasks": tasks, "held_out_tasks": held_out,
        "graded_attempts_per_task": [3, 3], "cost_usd_mean": cost, "rule": {"EFFECT": "NeverToAlways", "MIN_POWER": 0.8},
        "fix_variant": {**fix, "base_commits": 3, "does_not_apply_at": given.get("does_not_apply_at", [])},
        "rounds": 3, "power": {"NeverToAlways": given["power"], "VaryingRise": 0.3}, "attempts_to_run": attempts_to_run,
        "expected_cost_usd": None if cost is None else round(attempts_to_run * cost, 2), "max_cost_usd": None}, indent=2))


def pilot_room(args: list[str], script: dict) -> None:
    run_dir = Path(option(args, "--run"))
    tasks = [line for line in Path(option(args, "--tasks-file")).read_text().splitlines() if line and not line.startswith("#")]
    if option(args, "--baseline") != "baseline" or any(t not in sets(run_dir)["working"] for t in tasks):
        sys.exit("stub engine: not Validated tasks of the baseline")
    print(json.dumps({"largest_gain": script.get("pilot_room", 3), "baseline": {"passed": 30, "graded": 40},
                      "rounds": int(option(args, "--rounds")), "tasks": tasks}))


def compare(args: list[str], script: dict) -> None:
    arms = options(args, "--arm")
    if arms != ["pilot-none", "pilot-fix"]:
        compare_setups(args, arms, script)
        return
    passed = script.get("pilot", {"without": 7, "with": 11})
    print(json.dumps({"cells": 12, "matched_cells": 12, "outcome": option(args, "--outcome"), "per_arm": {
        "pilot-none": {"matched": {"attempts_passed": passed["without"]}},
        "pilot-fix": {"matched": {"attempts_passed": passed["with"]}}}}))


def compare_setups(args: list[str], arms: list[str], script: dict) -> None:
    """Two stored labels side by side, in the fields of the real `compare --json` the server reads. `setups` in the
    script gives, per label, `passed`, `graded`, `cost` and `unknown_cost` (the attempts of unknown cost, each counted at
    half the mean in the bound), then `gap`, `p`, `cost_higher`, `cost_lower` and `matched_tasks`. Like the real one it
    refuses a label with no attempts."""
    setups, run_dir = script["setups"], Path(option(args, "--run"))
    missing = [label for label in arms if label not in setups]
    if missing or not run_dir.is_dir():
        sys.exit(f"no attempts on Validated tasks under: {', '.join(missing) or run_dir}")

    def arm(label: str) -> dict:
        s = setups[label]
        return {"model": ["claude-sonnet-5-5"], "effort_setting": ["medium"], "claude_code_version": ["2.1.326"], "matched": {
            "attempts_passed": s["passed"], "graded_attempts": s["graded"], "effort": {
                "cost_usd_mean": s["cost"], "attempts_without_measured_cost": s.get("unknown_cost", 0),
                "cost_usd_at_least_mean": None if s["cost"] is None else s["cost"] * (1 - s.get("unknown_cost", 0) / (2 * s["graded"]))}}}
    print(json.dumps({"outcome": option(args, "--outcome"), "matched_tasks": setups["matched_tasks"],
                      "per_arm": {label: arm(label) for label in arms},
                      "against_first_arm": {arms[1]: {"attempts_passed_gap": setups["gap"], "permutation_test_p": setups["p"],
                                                      "tasks_cost_higher": setups["cost_higher"], "tasks_cost_lower": setups["cost_lower"]}},
                      "caution": None, "stored_source": {"task_files_sha256": "ab" * 32}}))


def prove(args: list[str], script: dict, earlier_calls: int) -> None:
    run_dir = Path(option(args, "--run"))
    if "--shell" not in args or option(args, "--shell") != SHELL:
        sys.exit(f"stub engine: prove without --shell {SHELL}")
    fix, outcome = variant_record(option(args, "--fix-variant")), option(args, "--outcome")
    plans_file, rounds = run_dir / "prove-plans.json", int(option(args, "--attempts"))
    if plans_file.exists() and read(plans_file)["heldout-fix"] != {"rounds": rounds, "outcome": outcome}:
        sys.exit(f"stub engine: heldout-fix was planned with another number of rounds or outcome than {rounds}, {outcome}")
    write(plans_file, {"heldout-fix": {"rounds": rounds, "outcome": outcome}})
    ended = script["prove_runs"][earlier_calls]
    early(ended)
    labels = ["heldout-none", f"heldout-{fix['name']}"]
    refuse_other_settings(run_dir, labels, script)
    add_attempts(run_dir, sets(run_dir)["held_out"], labels, rounds, ATTEMPT_USD["prove"])
    record_run_set(run_dir, labels, ended, script)
    if ended == "StoppedByAuth":
        end_stopped("prove", ended)
    completed = ended == "Completed"
    write(run_dir / "prove.json", {
        "at": f"prove command {earlier_calls + 1}", "outcome": outcome,
        "verdict": script["verdict"] if completed else "Inconclusive",
        "reason": script["reason"] if completed else "RunNotCompleted",
        "explanation": f"stub explanation of {script['reason']}" if completed else "the run did not end Completed",
        "rule": {"MIN_POWER": 0.8, "EFFECT_TASKS": 2}, "figures": {"power": script["power"]},
        "fix_variant": fix, "run": {"kind": "Ran", "result": ended}})
    end_stopped("prove", ended)


def result(args: list[str], script: dict) -> None:
    run_dir = Path(option(args, "--run"))
    proved = read(run_dir / "prove.json") if (run_dir / "prove.json").exists() else None
    if proved and ("--heldout-label" in args or "--trust-map-set" in args):
        sys.exit("stub engine: prove.json names the held-out arms; --heldout-label and --trust-map-set are for a run without a verdict")
    if not proved and "--heldout-label" not in args and "--trust-map-set" not in args:
        sys.exit("stub engine: no held-out arm")
    trust_map_set = option(args, "--trust-map-set") if "--trust-map-set" in args else "HeldOut"
    written = dict(script["result"])
    # As the real `result`: what a pass is in every held-out count is prove.json's outcome, and with no causes.json
    # (the path of `gap`, which runs no `cluster`) no failure has a named cause.
    written["heldOutOutcome"] = proved["outcome"] if proved else "Tests"
    if not (run_dir / "causes.json").exists():
        written["clusters"] = [{**c, "cause": {"kind": "Unnamed"}} for c in written["clusters"]]
    for file in (run_dir / "result.json", run_dir.parent / "result.json"):
        file.write_text(json.dumps(written))
    write(run_dir / "result-detail.json", {"trust_map": {"set": trust_map_set}})
    if proved:
        write(run_dir / "fix.json", {"verdict": proved["verdict"], "reason": proved["reason"], "variant": proved["fix_variant"], **script["fix"]})


def cluster(run_dir: Path, ended: str) -> None:
    early(ended)
    record_file = run_dir / "cluster.json"
    record = read(record_file) if record_file.exists() else {"calls": [], "commands": []}
    record["calls"] += CLUSTER_CALLS
    record["commands"].append({"result": ended})
    record["status"] = {"state": ended}
    write(record_file, record)
    if ended != "Completed":
        print(f"stub engine: cluster ended {ended}")
        sys.exit(STOPPED_EXIT)
    (run_dir / "causes.json").write_text("{}")


def fix(run_dir: Path, ended: str, earlier_calls: int, patch: str) -> None:
    early(ended)
    state, reason = re.fullmatch(r"(\w+)(?:\((\w+)\))?", ended).groups()
    # The real `fix` calls no model when no cause is counted, and then writes no cost.
    cost = {} if reason == "NoCountedCause" else {"cost_usd": FIX_CALL_USD}
    status = {"state": state, "detail": f"stub detail of {ended}"} | ({"reason": reason} if reason else {})
    write(run_dir / "fix-notes.json", {"at": f"fix command {earlier_calls + 1}", "status": status, **cost})
    if state == "Written":
        (run_dir / "fix.patch").write_text(patch)
        return
    print(f"stub engine: fix ended {ended}")
    sys.exit(STOPPED_EXIT if state == "Stopped" else NO_FIX_EXIT)


def main() -> None:
    args = sys.argv[1:]
    script = json.loads(Path(os.environ["STUB_ENGINE_SCRIPT"]).read_text())
    command = args[0]
    if command == "agent":
        # Read before every agent command; it changes nothing, so it is not in the log of calls.
        print(f"Claude Code {settings(script)['claude_code_version']} at /stub/claude, sha256 0123, as installed")
        return
    call = {"args": args, "pid": os.getpid(), "gh_token": os.environ.get("GH_TOKEN"), "git_header": os.environ.get("GIT_CONFIG_VALUE_0")}
    log_file = Path(os.environ["STUB_ENGINE_LOG"])
    earlier = [json.loads(line)["args"] for line in log_file.read_text().splitlines()] if log_file.exists() else []
    with log_file.open("a") as log:
        log.write(json.dumps(call) + "\n")
    earlier_calls = sum(1 for a in earlier if a[0] == command and ("--plan" in a) == ("--plan" in args))
    if command == "mine":
        run_dir = Path(option(args, "--runs-dir")) / option(args, "--repo").replace("/", "__") / option(args, "--run-id")
        run_dir.mkdir(parents=True)
        write(run_dir / "run.json", {"repo": option(args, "--repo"), "mine": script["mine"]})
    elif command == "validate":
        validate(args, script, earlier_calls)
    elif command == "run-set":
        run_set(args, script, earlier)
    elif command == "split":
        run_file = Path(option(args, "--run")) / "run.json"
        split = {name: [f"{name}-{n}" for n in range(size)] for name, size in script["split"].items()}
        write(run_file, read(run_file) | {"split": split})
    elif command == "gate":
        if option(args, "--label") != "baseline":
            sys.exit("stub engine: gate of another label")
        ended = script.get("gate_end", "Completed")
        early(ended)
        print(f"gate: {ended}")
        if ended != "Completed":
            sys.exit(STOPPED_EXIT)
    elif command == "gap":
        gap(args, script, earlier)
    elif command == "cluster":
        cluster(Path(option(args, "--run")), script["cluster_ends"][earlier_calls])
    elif command == "fix":
        fix(Path(option(args, "--run")), script["fix_ends"][earlier_calls], earlier_calls, script["fix_patch"])
    elif command == "prove" and "--plan" in args:
        plan(args, script)
        return
    elif command == "pilot-room":
        pilot_room(args, script)
        return
    elif command == "compare":
        compare(args, script)
        return
    elif command == "prove":
        prove(args, script, earlier_calls)
    elif command == "result":
        result(args, script)
    elif command != "report":
        sys.exit(f"stub engine: unknown command {command}")
    print(f"stub engine: {command} done")


main()
