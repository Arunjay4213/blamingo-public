"""Asks the predictor, once per unit, for the chance that the agent fails the hidden tests and what the text lacks.

The predictor gets the unit's prompt, exactly the text the agent got, and Read, Grep and Glob in a sealed checkout of
the task's base commit made by the engine. It gets nothing else of the task. Every call is appended to calls.jsonl, and
the cap covers the sum of every call there.

Run from the engine project: uv run --project engine python experiments/idea1-ticket-prediction/predict.py \
    --units <units.jsonl> --out <predictions.jsonl> [--max-cost USD] [--jobs N] [--only UNIT_ID ...]
"""

import argparse
import hashlib
import json
import pathlib
import threading
from concurrent.futures import ThreadPoolExecutor

from blamingo_engine import cli, git, modelcall, workspace
from blamingo_engine.config import load_repo_config
from blamingo_engine.states import CallEnd
from blamingo_engine.store import RunPaths
from blamingo_engine.variants import NONE, load_variant

HERE = pathlib.Path(__file__).resolve().parent
RUNS = pathlib.Path.home() / "blamingo-runs"
LEDGER = HERE / "calls.jsonl"
# Version 1 (issue #153) had $8.00 and spent $0.9294; version 2 (issue #165) adds $5.00 on the same ledger.
TOTAL_CAP_USD = 5.9294
MAX_CALL_COST_USD = 0.30
MODEL = "claude-opus-5-5"
READER = modelcall.Reader(tools="Read,Grep,Glob", max_turns=20)

SYSTEM_FILES = {"v1": "predictor-system.md", "v2": "predictor-system-v2.md"}
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["failure_probability", "missing"],
          "properties": {"failure_probability": {"type": "number", "minimum": 0, "maximum": 1},
                         "missing": {"type": "string"}}}

_ledger_lock = threading.Lock()


def spent_so_far() -> float:
    if not LEDGER.exists():
        return 0.0
    total = 0.0
    for line in LEDGER.read_text().splitlines():
        cost = json.loads(line)["cost"]
        total += cost["usd"] if cost["kind"] == "Measured" else MAX_CALL_COST_USD
    return total


def user_prompt(unit: dict) -> str:
    return "\n".join(["== The text the agent was given, exactly as it got it", unit["prompt"], "== End of the text"])


def predict_one(unit: dict, system: str, binary, budget: modelcall.Budget, out: pathlib.Path) -> None:
    slug = unit["repo"]
    paths = RunPaths(RUNS / slug / "v1")
    cfg = load_repo_config(slug.replace("__", "/", 1))
    task = json.loads(paths.task_file(unit["task_id"]).read_text())
    assert task["base_commit"] == unit["base_commit"]
    checkout = paths.agent_workspace(f"idea1-predict-{unit['unit_id']}")
    try:
        problems = workspace.build_sealed(paths.mirror, task, checkout, cfg.checkout_files, load_variant(NONE))
        if problems:
            raise RuntimeError(f"{unit['unit_id']}: checkout not sealed: {problems}")
        made = modelcall.call(f"idea1 predict {unit['unit_id']}", MODEL, binary, system, user_prompt(unit), SCHEMA,
                              budget, checkout, READER)
    finally:
        git.remove_checkout(checkout)
        # remove_checkout leaves the empty folder of the key.
        if checkout.parent.exists() and not any(checkout.parent.iterdir()):
            checkout.parent.rmdir()
    record = {"unit_id": unit["unit_id"], "system_sha256": hashlib.sha256(system.encode()).hexdigest(),
              "prompt_sha256": unit["prompt_sha256"], "model": MODEL, "end": str(made.end), "output": made.output,
              "cost": made.record["cost"], "detail": made.record.get("detail"), "call": made.record}
    with _ledger_lock:
        if made.record["cost"]["kind"] != "NotStarted":
            with LEDGER.open("a") as f:
                f.write(json.dumps({"unit_id": unit["unit_id"], "out": out.name, "cost": made.record["cost"]}) + "\n")
        with out.open("a") as f:
            f.write(json.dumps(record) + "\n")
    shown = made.output if made.end is CallEnd.ANSWERED else made.record.get("detail")
    print(f"{unit['unit_id']}: {made.end} {made.record['cost']} {json.dumps(shown)[:200]}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--units", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--max-cost", type=float, default=TOTAL_CAP_USD)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--only", nargs="*")
    parser.add_argument("--system", choices=sorted(SYSTEM_FILES), default="v1")
    parser.add_argument("--expect-system-sha256", help="refuse to start unless the system prompt has this sha256")
    args = parser.parse_args()
    system = (HERE / SYSTEM_FILES[args.system]).read_text()
    digest = hashlib.sha256(system.encode()).hexdigest()
    if args.expect_system_sha256 and digest != args.expect_system_sha256:
        raise SystemExit(f"system prompt sha256 {digest} is not the frozen {args.expect_system_sha256}")
    print(f"system prompt {SYSTEM_FILES[args.system]}, sha256 {digest}")
    out = pathlib.Path(args.out)
    done = set()
    if out.exists():
        done = {json.loads(line)["unit_id"] for line in out.read_text().splitlines()
                if json.loads(line)["end"] == str(CallEnd.ANSWERED)}
    units = [json.loads(line) for line in pathlib.Path(args.units).read_text().splitlines()]
    units = [u for u in units if u["unit_id"] not in done and (not args.only or u["unit_id"] in args.only)]
    remaining = TOTAL_CAP_USD - spent_so_far()
    cap = min(args.max_cost, remaining)
    print(f"{len(units)} units to ask; ${spent_so_far():.4f} spent of ${TOTAL_CAP_USD:.2f}; this command may spend ${cap:.4f}")
    binary = cli._for_model_calls()
    budget = modelcall.Budget(cap, MAX_CALL_COST_USD)
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        list(pool.map(lambda u: predict_one(u, system, binary, budget, out), units))
    print(f"spent by this command ${budget.spent:.4f}; in all ${spent_so_far():.4f}")


if __name__ == "__main__":
    main()
