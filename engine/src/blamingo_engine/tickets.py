"""`tickets`: what each ticket as written lacks, read from the lines the engine added to complete its statement.

A ticket is the request: the pull request's text and the issue it closes. The completed statement adds one line for
each name or text the hidden tests need and the request does not give (the fairness check), and with a reading one line
for each behaviour the tests check and the request does not state (the test reading). Those added lines are what the
ticket lacked. Each is put in one kind by its own structure, so no model reads anything here.
"""

import re

from . import authorship, statement
from .report import counted_attempts
from .split import TaskSet, assigned_sets
from .states import KINDS_WITH_READING, CandidateState, Outcome, PartSource, RejectReason, RunState, TicketLack
from .store import RunPaths, load_tasks_with_source, read_json

# A behaviour line with one of these words is about an error, an edge case, or an empty, missing or invalid input.
EDGE_WORDS = re.compile(
    r"\b(empty|missing|none|null|absent|blank|invalid|malformed|unknown|non-?existent|not exist|does not exist|"
    r"no such|not found|errors?|raises?|raised|raising|exceptions?|fails?|failed|failure|zero|negative|omitted|"
    r"not given|not provided|not set|unset|without|duplicates?|disabled|out of range|edge case)\b", re.IGNORECASE)
EXAMPLES_PER_KIND = 3


class TicketsRefused(Exception):
    """The label has attempts on held-out tasks, whose outcomes this command never shows."""


def interface_kind(item: dict) -> TicketLack:
    return TicketLack.EXACT_TEXT if item["kind"] == RejectReason.HIDDEN_MESSAGE else TicketLack.INTERFACE_NAME


def behaviour_kind(line: str) -> TicketLack:
    return TicketLack.EDGE_BEHAVIOUR if EDGE_WORDS.search(line) else TicketLack.OTHER_BEHAVIOUR


def has_reading(task: dict) -> bool:
    """Whether the behaviour lines of the task's statement come from a current reading of its hidden tests. Without
    one, what the ticket lacks in behaviour is not known."""
    return statement.kind_of(task) in KINDS_WITH_READING and statement.current_reading(task) is not None


def lacks(task: dict) -> list[dict]:
    """One entry per line the engine added to the task's statement, with its kind."""
    found = []
    for part in task.get("statement", {}).get("parts", []):
        if part["source"] == PartSource.INTERFACE_REQUIREMENTS:
            found += [{"kind": interface_kind(item), "line": item["line"]} for item in part["items"]]
        elif part["source"] == PartSource.BEHAVIOUR_REQUIREMENTS:
            found += [{"kind": behaviour_kind(item["line"]), "line": item["line"]} for item in part["items"]]
    return found


def _attempts(task: dict, label: str) -> list[dict]:
    return [a for a in counted_attempts(task, label) if a["status"]["state"] == RunState.GRADED]


def pass_split(rows: list[dict], label: str, by_id: dict[str, dict]) -> dict:
    """The label's Graded attempts on tasks whose ticket lacked nothing, against tasks whose ticket lacked something.

    Only tasks whose lack is fully known count: with a reading on any task of the working set, the tasks with one.
    """
    working = [r for r in rows if r["set"] == TaskSet.WORKING]
    basis = "interface and behaviour lines" if any(r["reading"] for r in working) else "interface lines only"
    counted = [r for r in working if r["reading"] or basis == "interface lines only"]
    out = {"label": label, "basis": basis, "tasks_left_out_without_reading": len(working) - len(counted),
           "statement_kinds": sorted({a.get("statement_kind", statement.LEGACY_KIND) for r in counted for a in r["attempts"]})}
    for name, lacked in (("lacked_nothing", False), ("lacked_something", True)):
        group = [r for r in counted if bool(r["lacks"]) == lacked and r["attempts"]]
        attempts = [a for r in group for a in r["attempts"]]
        out[name] = {"tasks": len(group), "attempts": len(attempts),
                     "attempts_passed": sum(1 for a in attempts if a["status"]["outcome"] == Outcome.PASS),
                     "tasks_passed_any": sum(1 for r in group if any(a["status"]["outcome"] == Outcome.PASS
                                                                      for a in r["attempts"])),
                     "by_authorship": authorship.split([(by_id[r["task"]], a["status"]["outcome"] == Outcome.PASS)
                                                        for r in group for a in r["attempts"]])}
    return out


def tickets(paths: RunPaths, label: str | None) -> dict:
    """Reads the run and writes nothing. With `label`, the label must have attempts on working-set tasks only."""
    run = read_json(paths.run_file)
    assigned = assigned_sets(run["split"]) if "split" in run else {}
    every, source = load_tasks_with_source(paths)
    tasks = [t for t in every if t["status"]["state"] == CandidateState.VALIDATED]
    candidates = [t for t in every if t["status"]["state"] == CandidateState.CANDIDATE]
    if label:
        held_out = sorted(t["id"] for t in every if assigned.get(t["id"]) is TaskSet.HELD_OUT
                          and any(a.get("label") == label for a in t.get("attempts", [])))
        if held_out:
            raise TicketsRefused(f"label {label} has attempts on {len(held_out)} held-out tasks ({', '.join(held_out[:3])}); "
                                 "this command shows outcomes of working-set labels only")
    rows = [{"task": t["id"], "number": t["pr"]["number"], "set": assigned.get(t["id"], "not split"),
             "reading": has_reading(t), "lacks": lacks(t), "authorship": authorship.of(t),
             "attempts": _attempts(t, label) if label else []}
            for t in tasks]
    per_kind = {}
    for kind in TicketLack:
        with_kind = [r for r in rows if any(x["kind"] == kind for x in r["lacks"])]
        per_kind[kind] = {"tickets": len(with_kind), "lines": sum(1 for r in rows for x in r["lacks"] if x["kind"] == kind),
                          "examples": [{"task": r["number"], "line": next(x["line"] for x in r["lacks"] if x["kind"] == kind)}
                                       for r in with_kind[:EXAMPLES_PER_KIND]]}
    result = {"run": str(paths.run_dir), "statement_kind": statement.run_kind(run), "validated": len(rows),
              "in_set": {name: sum(1 for r in rows if r["set"] == name) for name in TaskSet},
              "with_reading": sum(1 for r in rows if r["reading"]),
              "lacking": {"all": sum(1 for r in rows if r["lacks"]),
                          **{name: sum(1 for r in rows if r["lacks"] and r["set"] == name) for name in TaskSet}},
              "lacking_by_authorship": {state: {"tickets": sum(1 for r in rows if r["authorship"] == state),
                                                  "lacking": sum(1 for r in rows if r["authorship"] == state and r["lacks"])}
                                          for state in sorted({r["authorship"] for r in rows})},
              "per_kind": per_kind,
              "stored_source": {**source, "keys": ["statement.parts", "test_reading"] + (["attempts[].status"] if label else []),
                                "test_reading_models": sorted({t["test_reading"]["model"] for t in tasks if has_reading(t)})},
              "candidates": {"all": len(candidates), "lacking": sum(1 for t in candidates if lacks(t))},
              "tasks": [{k: r[k] for k in ("task", "set", "reading", "authorship", "lacks")} for r in rows]}
    if label:
        result["pass_split"] = pass_split(rows, label, {t["id"]: t for t in tasks})
    return result


def _rate(k: int, n: int) -> str:
    return f"{k}/{n} ({k / n:.0%})" if n else "-"


def render(result: dict) -> str:
    n, sets = result["validated"], result["in_set"]
    lacking = result["lacking"]
    lines = [f"tickets of {result['run']}: statement kind {result['statement_kind']}; {n} Validated tasks "
             f"({sets[TaskSet.WORKING]} working, {sets[TaskSet.HELD_OUT]} held out)",
             f"  behaviour lines: from a reading of the hidden tests on {result['with_reading']} of {n} tasks"
             if result["with_reading"] else
             "  behaviour lines: none, no reading of the hidden tests ran on this run; interface lines only",
             f"  tickets that lack something: {_rate(lacking['all'], n)}; working {lacking[TaskSet.WORKING]} of "
             f"{sets[TaskSet.WORKING]}, held out {lacking[TaskSet.HELD_OUT]} of {sets[TaskSet.HELD_OUT]}",
             f"  not counted: {result['candidates']['all']} Candidates, which no container has checked, and the "
             f"statements of {result['candidates']['lacking']} of them add lines",
             f"  stored data: {result['stored_source']['task_files']} task files in {result['stored_source']['tasks_dir']}, "
             f"sha256 {result['stored_source']['task_files_sha256'][:16]}; read from "
             f"{', '.join(result['stored_source']['keys'])}"
             + (f"; readings by {', '.join(result['stored_source']['test_reading_models'])}"
                if result["stored_source"]["test_reading_models"] else "")
             + ("" if result["stored_source"]["is_stored_run"] else
                f"; NOT the stored run {result['stored_source']['stored_run']}: a number from this copy holds only "
                "while the copy exists"),
             "  by authorship of the pull request: " + "; ".join(
                 f"{state} {c['lacking']} of {c['tickets']} lack something" for state, c in result["lacking_by_authorship"].items()),
             "",
             "| Kind | Tickets | Lines |", "|---|---|---|"]
    lines += [f"| {kind} | {c['tickets']} | {c['lines']} |" for kind, c in result["per_kind"].items()]
    for kind, c in result["per_kind"].items():
        if c["examples"]:
            lines += ["", f"{kind}:", *[f"  #{e['task']}: {e['line']}" for e in c["examples"]]]
    if "pass_split" in result:
        s = result["pass_split"]
        lines += ["", f"label {s['label']} on the working set, {s['basis']}; the attempts were told: "
                      f"{', '.join(s['statement_kinds']) or '-'}"]
        if s["tasks_left_out_without_reading"]:
            lines.append(f"  {s['tasks_left_out_without_reading']} working tasks have no reading and are left out")
        for name, words in (("lacked_nothing", "ticket lacked nothing"), ("lacked_something", "ticket lacked something")):
            g = s[name]
            lines.append(f"  {words}: {_rate(g['attempts_passed'], g['attempts'])} attempts passed, "
                         f"{_rate(g['tasks_passed_any'], g['tasks'])} tasks passed at least once; by authorship: "
                         f"{authorship.split_text(g['by_authorship'])}")
    return "\n".join(lines)
