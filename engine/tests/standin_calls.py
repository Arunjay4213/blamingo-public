"""Runs an engine command whose model calls go to a stand-in for Claude Code, at no cost, and compares two run folders.

usage:
  uv run python tests/standin_calls.py copy <stored run dir> <new folder> [--tasks a,b] [--drop KEY] [--with FILE]
  uv run python tests/standin_calls.py run --folder DIR [--mode MODE] [--backoff SECONDS] -- <engine arguments>
  uv run python tests/standin_calls.py diff <run dir A> <run dir B>
  uv run python tests/standin_calls.py log --folder DIR

`run` writes a stand-in program into DIR, makes it the engine's copy of Claude Code (the engine's folder of copies is
pointed at DIR for this process only, with its sha256 recorded as `agent install` does), uses a made-up Foundry file,
and runs the engine's command line in this process. No request leaves the machine and no real key is read.
The stand-in answers every call from its prompt alone, so the same prompt gets the same answer, cost and time in every
run: an answer in the call's schema (test reading, judged check, cluster's classing and grouping, ticket rewrite, fix),
a cost of $0.0100 to $0.0149, and a sleep. MODE:
  answer         sleeps 0.2 to 1.0 seconds, so calls started together end in another order
  slow           sleeps 2 to 6 seconds
  refuse-twice   as answer, but a quarter of the prompts are first refused twice with the lines Claude Code 2.1.326
                 printed when a stand-in API answered 429
  refuse-always  every try is refused with those lines
  hang           sleeps 60 seconds before it answers, for a command stopped while its calls run (test_stop_commands.py)
Each process start, with its pid, and end is a line of DIR/calls.log. A fresh DIR starts with no tries counted.

`diff` compares every file under two run folders, `work/` left out, byte for byte, after taking the timing keys
(TIMING_KEYS) out of JSON files. It prints each file that differs and exits 1 if any does.
`log` prints, from DIR/calls.log, the processes started, the most at once, and the most the running calls' caps plus
what had been spent ever came to.
"""

import argparse
import json
import shutil
import sys
from pathlib import Path
from unittest import mock

import madeupkey

from blamingo_engine import agentbinary, cli, modelcall
from blamingo_engine.config import CLAUDE_CODE_VERSION

TIMING_KEYS = {"at", "seconds", "waited_seconds"}

STAND_IN = r'''#!{python} -I
import hashlib, json, os, re, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONFIG = json.loads((HERE / "standin.json").read_text())
FOLDER = Path(CONFIG["folder"])
REFUSED_ASSISTANT = {{"type": "assistant", "api_error_status": 429, "error": "rate_limit", "is_api_error_message": True}}
REFUSED_RESULT = {{"type": "result", "subtype": "success", "is_error": True, "api_error_status": 429, "num_turns": 1,
                   "total_cost_usd": 0, "result": "API Error: Request rejected (429) · stand-in: made-up refusal"}}


def log(event):
    with open(FOLDER / "calls.log", "a") as f:
        f.write(json.dumps({{**event, "t": time.time()}}) + "\n")


def section(prompt, title):
    match = re.search(r"^== " + re.escape(title) + r"[^\n]*\n(.*?)(?=^== |\Z)", prompt, re.M | re.S)
    return match.group(1) if match else ""


def answer(schema, prompt, h):
    required = schema.get("required", [])
    if "entries" in required:
        statement = " ".join(section(prompt, "Statement the engineer is given").split())
        names = list(dict.fromkeys(re.findall(r"^\+\s*(?:async\s+)?def (test\w+)", prompt, re.M)))[:3]
        entries = []
        for n, name in enumerate(names):
            if (h + n) % 2 and len(statement) >= 30:
                entries.append({{"tests": [name], "checks": "what the test checks", "verdict": "Stated",
                                "quote": statement[:30], "requirement": ""}})
            else:
                entries.append({{"tests": [name], "checks": "what the test checks", "verdict": "NotStated", "quote": "",
                                "requirement": "The change keeps working when the input is empty."}})
        return {{"entries": entries}}
    if "covered" in required:
        request = " ".join(section(prompt, "Task text the engineer is given").split())
        added = [line[1:].strip() for line in section(prompt, "Hidden test patch").splitlines()
                 if line.startswith("+") and not line.startswith("+++") and len(line.strip()) > 14]
        return {{"tested_change": "stand-in", "covered": ["All", "Some", "None"][h % 3], "request_quote": request[:40],
                "unstated_test_line": added[0] if added else "", "reason": "stand-in reason."}}
    if "attempts" in required:
        ids = re.findall(r"^== Failed attempt (\S+)", prompt, re.M)
        classes = ["RepoKnowledge", "HiddenName", "VagueTask", "AgentError", "RanOut", "Infrastructure"]
        rows = []
        for n, attempt in enumerate(ids):
            knowledge = (h + n) % 2 == 0
            row = {{"attempt": attempt, "verdicts": {{c: {{"applies": c == "AgentError" or (knowledge and c == "RepoKnowledge"),
                                                     "evidence": "stand-in"}} for c in classes}}}}
            if knowledge:
                row["claim"] = {{"knowledge": "New things are listed in the README.", "path": "README.md",
                                "text": "stand-in text", "agent_evidence": "-", "failing_assertion": "-"}}
            rows.append(row)
        return {{"attempts": rows}}
    if "groups" in required:
        claims = json.loads(prompt)["claims"]
        return {{"groups": [{{"fact": c["knowledge"], "short": [c["path"], c["text"]], "claims": [c["id"]]}} for c in claims]}}
    if "ticket" in required:
        ticket = section(prompt, "The ticket as written").strip().splitlines()
        return {{"ticket": "## What\n" + (ticket[0] if ticket else "-")}}
    if "lines" in required:
        ids = list(dict.fromkeys(re.findall(r'"id": "((?:cause|behaviour)-[^"]+)"', prompt)))
        return {{"lines": [{{"id": i, "text": f"Stand-in line for {{i}}.", "justification": "-"}} for i in ids]}}
    return {{}}


def main():
    args = sys.argv[1:]
    if args[:1] == ["--version"]:
        print(CONFIG["version"] + " (Claude Code)")
        return
    if args[:2] == ["auth", "status"]:
        print(json.dumps({{"loggedIn": True, "authMethod": "third_party", "apiProvider": "foundry"}}))
        return
    model = args[args.index("--model") + 1]
    schema = json.loads(args[args.index("--json-schema") + 1])
    cap = float(args[args.index("--max-budget-usd") + 1])
    prompt = args[args.index("--") + 1]
    digest = hashlib.sha256(prompt.encode()).hexdigest()
    h = int(digest[:8], 16)
    tries = FOLDER / "tries" / digest
    tries.parent.mkdir(exist_ok=True)
    number = int(tries.read_text()) + 1 if tries.exists() else 1
    tries.write_text(str(number))
    mode = CONFIG["mode"]
    refused = mode == "refuse-always" or (mode == "refuse-twice" and h % 4 == 0 and number <= 2)
    cost = 0 if refused else round(0.01 + (h % 50) / 10000, 4)
    log({{"event": "start", "prompt": digest[:12], "try": number, "cap": cap, "pid": os.getpid()}})
    time.sleep(60 if mode == "hang" else (2.0 + (h % 9) * 0.5) if mode == "slow" else (0.2 + (h % 9) * 0.1))
    init = {{"type": "system", "subtype": "init", "model": model, "apiKeySource": "none",
            "claude_code_version": CONFIG["version"], "fast_mode_state": "off", "fast_mode_disabled_reason": "not_first_party"}}
    if refused:
        lines = [init, REFUSED_ASSISTANT, REFUSED_RESULT]
    else:
        usage = {{"input_tokens": len(prompt) // 4, "output_tokens": 100}}
        lines = [init, {{"type": "result", "subtype": "success", "is_error": False, "num_turns": 1, "total_cost_usd": cost,
                        "usage": usage, "structured_output": answer(schema, prompt, h),
                        "modelUsage": {{model: {{"costUSD": cost, "provider": "foundry", "costBasis": "list"}}}}}}]
    for line in lines:
        print(json.dumps(line))
    log({{"event": "end", "prompt": digest[:12], "try": number, "cap": cap, "cost": cost, "refused": refused}})


main()
'''


def install(folder: Path, mode: str) -> None:
    version_dir = folder / "claude" / CLAUDE_CODE_VERSION
    version_dir.mkdir(parents=True, exist_ok=False)
    program = version_dir / "claude"
    program.write_text(STAND_IN.format(python=sys.executable))
    program.chmod(0o555)
    (version_dir / "standin.json").write_text(json.dumps({"folder": str(folder), "mode": mode,
                                                          "version": CLAUDE_CODE_VERSION}))
    (version_dir / "claude.sha256").write_text(agentbinary.file_sha256(program) + "\n")


def run(args) -> None:
    folder = Path(args.folder).resolve()
    install(folder, args.mode)
    with madeupkey.made_up_foundry_file(), mock.patch.object(agentbinary, "BINARIES_DIR", folder / "claude"), \
            mock.patch.object(modelcall, "BACKOFF_SECONDS", args.backoff, create=True), \
            mock.patch.object(sys, "argv", ["blamingo-engine", *args.engine]):
        cli.main()


def normalized(path: Path) -> bytes:
    data = path.read_bytes()
    if path.suffix != ".json":
        return data

    def drop(value):
        if isinstance(value, dict):
            return {k: drop(v) for k, v in value.items() if k not in TIMING_KEYS}
        if isinstance(value, list):
            return [drop(v) for v in value]
        return value

    return json.dumps(drop(json.loads(data)), indent=2).encode()


def files(root: Path) -> dict[str, Path]:
    return {str(p.relative_to(root)): p for p in sorted(root.rglob("*")) if p.is_file() and p.relative_to(root).parts[0] != "work"}


def diff(args) -> None:
    a, b = files(Path(args.a)), files(Path(args.b))
    differ = sorted(set(a) ^ set(b)) + [name for name in sorted(set(a) & set(b)) if normalized(a[name]) != normalized(b[name])]
    for name in differ:
        print(f"differs: {name}")
    print(f"{len(set(a) | set(b))} files compared, {len(differ)} differ apart from the keys {sorted(TIMING_KEYS)}")
    sys.exit(1 if differ else 0)


def log(args) -> None:
    events = [json.loads(line) for line in (Path(args.folder) / "calls.log").read_text().splitlines()]
    running: dict[tuple, float] = {}
    spent = most_caps = 0.0
    most = 0
    for event in sorted(events, key=lambda e: (e["t"], e["event"] == "start")):
        key = (event["prompt"], event["try"])
        if event["event"] == "start":
            running[key] = event["cap"]
            most = max(most, len(running))
            most_caps = max(most_caps, spent + sum(running.values()))
        else:
            running.pop(key)
            spent += event["cost"]
    order = sorted(events, key=lambda e: e["t"])
    starts = [(e["prompt"], e["try"]) for e in order if e["event"] == "start"]
    ends = [(e["prompt"], e["try"]) for e in order if e["event"] == "end"]
    print(f"{len(starts)} processes started ({sum(1 for e in events if e.get('refused'))} refused), at most {most} at once, "
          f"{sum(1 for s, e in zip(starts, ends) if s != e)} ended out of the order they started in, "
          f"{order[-1]['t'] - order[0]['t']:.1f} s from the first start to the last end; spent ${spent:.4f}; "
          f"the most that spent plus the caps of the running calls came to: ${most_caps:.4f}")


def copy(args) -> None:
    """A scratch copy of a stored run, which is only read: the repo's mirror, run.json, the task files named (all
    without --tasks) with the keys of --drop taken out, and the run's files named by --with."""
    source = Path(args.run).expanduser().resolve()
    target = Path(args.to).resolve() / source.parent.name / source.name
    target.mkdir(parents=True, exist_ok=False)
    shutil.copytree(source.parent / "mirror.git", target.parent / "mirror.git")
    shutil.copy2(source / "run.json", target / "run.json")
    for name in args.with_files:
        shutil.copy2(source / name, target / name)
    (target / "tasks").mkdir()
    ids = args.tasks.split(",") if args.tasks else sorted(p.stem for p in (source / "tasks").glob("*.json"))
    for task_id in ids:
        task = json.loads((source / "tasks" / f"{task_id}.json").read_text())
        for key in args.drop:
            task.pop(key, None)
        (target / "tasks" / f"{task_id}.json").write_text(json.dumps(task, indent=2) + "\n")
    print(f"{target}: {len(ids)} tasks, dropped {args.drop or 'nothing'}")


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(required=True)
    p = sub.add_parser("copy")
    p.add_argument("run")
    p.add_argument("to")
    p.add_argument("--tasks")
    p.add_argument("--drop", action="append", default=[])
    p.add_argument("--with", dest="with_files", action="append", default=[])
    p.set_defaults(func=copy)
    p = sub.add_parser("run")
    p.add_argument("--folder", required=True, help="a new folder for the stand-in and its log")
    p.add_argument("--mode", choices=["answer", "slow", "refuse-twice", "refuse-always", "hang"], default="answer")
    p.add_argument("--backoff", type=float, default=0.5, help="the engine's BACKOFF_SECONDS for this run")
    p.add_argument("engine", nargs=argparse.REMAINDER)
    p.set_defaults(func=run)
    p = sub.add_parser("diff")
    p.add_argument("a")
    p.add_argument("b")
    p.set_defaults(func=diff)
    p = sub.add_parser("log")
    p.add_argument("--folder", required=True)
    p.set_defaults(func=log)
    args = parser.parse_args()
    if getattr(args, "engine", None) and args.engine[0] == "--":
        args.engine = args.engine[1:]
    args.func(args)


if __name__ == "__main__":
    main()
