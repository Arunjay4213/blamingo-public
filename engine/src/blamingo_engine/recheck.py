"""The prompt rule and the checks that read the prompt, applied again to an existing run. No container runs.

For a run mined or validated before the prompt rule, the leak check or the fairness check changed. Each task that
passed Mine's structure checks gets its prompt composed again and is decided again, and the judged check can be added.
"""

import statistics
from collections import Counter
from dataclasses import dataclass
from enum import StrEnum

from . import authorship, coverage, fairness, mine, modelcall, proc, statement, states, testreading
from .agentbinary import AgentBinary
from .config import RepoConfig
from .report import counted_attempts, label_of
from .runset import _run_lock
from .split import TaskSet, assigned_sets
from .states import (
    PROMPT_REASONS,
    CallsStop,
    CandidateState,
    ChangeKind,
    Outcome,
    PromptCoverage,
    PromptSignal,
    RecheckResult,
    RemovedFrom,
    RunState,
    StatementKind,
    StatementState,
)
from .store import RunPaths, load_tasks, read_json, save_task, write_json


DECIDE_JOBS = 4


class Change(StrEnum):
    """What `recheck` did to one task."""

    KEPT = "Kept"
    REJECTED = "Rejected"
    REASON_CHANGED = "ReasonChanged"
    # Rejected before, not rejected now, and its stored validation passed: Validated again without a container.
    RESTORED = "Restored"
    # Rejected before the container checks ran, not rejected now: a Candidate for `validate`.
    REOPENED = "Reopened"
    # Its patches changed (the test support rule moved a file between them), and no check that reads the statement
    # rejects it: a Candidate for `validate`, whatever it was before.
    TO_VALIDATE_AGAIN = "ToValidateAgain"


@dataclass(frozen=True)
class Judge:
    """The judged check is asked for: one model call per Validated task that has no judgement for its prompt yet."""

    model: str
    max_cost: float
    binary: AgentBinary
    calls: int = modelcall.DEFAULT_CALLS


@dataclass(frozen=True)
class Reader:
    """The reading of the hidden tests is asked for: one model call per task whose statement waits for one."""

    model: str
    max_cost: float
    binary: AgentBinary
    calls: int = modelcall.DEFAULT_CALLS


def _key(status: dict) -> str:
    return status["state"] + (f"({status['reason']})" if "reason" in status else "")


def _text(prompt: dict) -> tuple[str, str]:
    """What the agent reads of a prompt. The evidence keys beside it are not part of the request."""
    return prompt["title"], prompt["body"]


def _removed_share(task: dict) -> float:
    """Removed characters as a share of the stored texts they were cut out of."""
    stored = {RemovedFrom.PR_BODY: task["pr"]["body"], RemovedFrom.ISSUE_BODY: task["linked_issue"].get("body", "")}
    pieces = task["prompt"]["removed"]
    whole = sum(len(stored[where]) for where in {piece["from"] for piece in pieces})
    return sum(piece["chars"] for piece in pieces) / whole if whole else 0.0


def decide(cfg: RepoConfig, paths: RunPaths, task: dict, kind: StatementKind,
           sources: list[fairness.PublicSource]) -> tuple[list[str], tuple[states.RejectReason, str] | None]:
    """Split the change, fetch an issue that could not be fetched before, compose the statement by the current rules,
    and run every check that reads it. Returns the paths that moved between the patches, and the first rejection.
    A task whose only source files moved to the test patch has no fix left and is NoSourceChange, as at Mine."""
    moved = mine.split_again(cfg, paths.mirror, task)
    mine.fetch_issue_again(cfg, task)
    verdict = statement.settle(cfg, paths.mirror, task, kind, sources) or statement.too_long(task) or coverage.rejection(task)
    if moved and not any(c["kind"] == ChangeKind.SOURCE for c in task["changes"]):
        verdict = states.RejectReason.NO_SOURCE_CHANGE, ("no source file is left once the test support rule moved "
                                                         + ", ".join(moved))
    return moved, verdict


def apply(task: dict, verdict: tuple[states.RejectReason, str] | None, moved: list[str]) -> Change:
    """Move the task to the state the verdict gives it, through named transitions only."""
    status = task["status"]
    if moved:
        was = status["state"]
        states.revalidate(task, "the test support rule moved files between the gold patch and the test patch: "
                          + ", ".join(moved))
        if not verdict:
            return Change.TO_VALIDATE_AGAIN
        states.reject(task, *verdict)
        if was != CandidateState.REJECTED:
            return Change.REJECTED
        return Change.KEPT if verdict[0] == status["reason"] else Change.REASON_CHANGED
    if status["state"] == CandidateState.VALIDATED:
        if verdict:
            states.reject_validated(task, *verdict)
            return Change.REJECTED
        return Change.KEPT
    if status["state"] == CandidateState.CANDIDATE:
        if verdict:
            states.reject(task, *verdict)
            return Change.REJECTED
        return Change.KEPT
    if verdict and (verdict[0], verdict[1]) == (status["reason"], status["detail"]):
        return Change.KEPT
    old_reason = status["reason"]
    states.reopen(task, f"{old_reason} no longer holds under the current prompt rule and checks")
    if verdict:
        states.reject(task, *verdict)
        return Change.KEPT if verdict[0] == old_reason else Change.REASON_CHANGED
    if states.validation_holds(task):
        states.accept(task)
        return Change.RESTORED
    return Change.REOPENED


def recheck(cfg: RepoConfig, paths: RunPaths, dry_run: bool, judge: Judge | None = None, say=print,
            kind: StatementKind | None = None, reader: Reader | None = None) -> dict:
    """Every task whose state can depend on the statement: Candidate, Validated, and Rejected for a prompt reason.

    A rejected task keeps its attempts and leaves the split's lists, a restored one returns to the set it was in, and
    no task moves between the sets. With `dry_run` nothing is written and no model is called.
    `kind` is the statement kind to bring the run to. Without it the run keeps its kind, and a run from before
    statements had a kind gets the default one.
    `reader` asks for the reading of the hidden tests, for every task whose statement waits for one.
    The calls of either run `calls` at once, and each spends up to its own `max_cost`, so the two are never asked
    together.
    """
    if judge and reader:
        raise ValueError("the judged check and the test reading each spend up to their own cap: ask for one at a time")
    if dry_run:
        return _recheck(cfg, paths, True, None, say, kind, None)
    with _run_lock(paths):
        return _recheck(cfg, paths, False, judge, say, kind, reader)


def record_authorship(paths: RunPaths) -> tuple[RecheckResult, dict]:
    """Authorship on every task file, and nothing else changed: no split, statement or state. For a stored run whose
    other records must stay as they were made. A stop signal ends it between two tasks; the entry in `rechecks` says so,
    and the same command again reads every task."""
    with _run_lock(paths):
        run = read_json(paths.run_file)
        tasks = load_tasks(paths)
        checked = 0
        try:
            for task in tasks:
                task["authorship"] = authorship.read(paths.mirror, task)
                save_task(paths, task)
                checked += 1
            result = RecheckResult.COMPLETED
        except KeyboardInterrupt:
            result = RecheckResult.STOPPED_BY_USER
        split = run.get("split") or {}
        validated = [t for t in tasks[:checked] if t["status"]["state"] == CandidateState.VALIDATED]
        counts = {"all tasks": authorship.counts(tasks[:checked]), "Validated": authorship.counts(validated),
                  **{name: authorship.counts([t for t in validated if t["id"] in split.get(name, [])])
                     for name in TaskSet if split}}
        run.setdefault("rechecks", []).append({"at": states.now(), "checked": checked, "result": result,
                                               "authorship_only": counts})
        write_json(paths.run_file, run)
    return result, counts


def _reading_counts(task: dict) -> dict[str, int]:
    """Per state, how many tests the task's current reading holds. Empty with no current reading."""
    reading = statement.current_reading(task)
    counts: dict[str, int] = {}
    for entry in reading["entries"] if reading else []:
        tests = len(entry["tests"]) or len(entry["unknown_tests"])
        counts[str(entry["state"])] = counts.get(str(entry["state"]), 0) + tests
    return counts


def _recheck(cfg: RepoConfig, paths: RunPaths, dry_run: bool, judge: Judge | None, say, kind: StatementKind | None,
             reader: Reader | None) -> dict:
    run = read_json(paths.run_file)
    kind_before = statement.run_kind(run)
    kind = kind or (kind_before if "statement_kind" in run else statement.DEFAULT_KIND)
    split = run.get("split")
    assigned = assigned_sets(split) if split else {}
    budget = modelcall.Budget(judge.max_cost) if judge else None
    reading_budget = modelcall.Budget(reader.max_cost, testreading.MAX_READING_COST_USD) if reader else None
    result = RecheckResult.COMPLETED
    rows = []
    tasks = [t for t in load_tasks(paths)
             if t["status"]["state"] != CandidateState.REJECTED or t["status"]["reason"] in PROMPT_REASONS]
    old_prompts = [t["prompt"] for t in tasks]
    old_statements = [statement.text(t) for t in tasks]
    sources = fairness.public_sources(cfg, paths.public_sources)
    try:
        # Each task's checks read only the mirror, and most of their time is one search of the base tree per name.
        decided = proc.in_threads(DECIDE_JOBS, lambda t: decide(cfg, paths, t, kind, sources), tasks)
        verdicts = [verdict for _, verdict in decided]
        if judge or reader:
            asked = [i for i, (task, (moved, verdict)) in enumerate(zip(tasks, decided)) if not verdict and (
                (judge and not moved and coverage.needs_judgement(task)
                 and (task["status"]["state"] == CandidateState.VALIDATED or states.validation_holds(task)))
                or (reader and task["statement"]["state"] == StatementState.AWAITING_TEST_READING))]
            calls_budget = budget or reading_budget

            def ask(index: int, room) -> dict | None:
                """One task's call, its answer stored on the task file as soon as the call ends; the statement and the
                state follow in task order below."""
                task = tasks[index]
                made = (coverage.judge(task, judge.model, judge.binary, room, paths.work / "model-call") if judge
                        else testreading.read(task, reader.model, reader.binary, room, paths.work / "model-call"))
                if made is None and judge:
                    # A judge that Claude Code ended at its own cap ends the judging, as the cap does.
                    calls_budget.halt(CallsStop.BUDGET)
                if made is not None:
                    save_task(paths, task)
                return made

            def say_task(index: int, made: dict | None) -> None:
                nonlocal result
                task = tasks[index]
                if made is None:
                    if result is RecheckResult.COMPLETED:
                        result = (RecheckResult.STOPPED_BY_RATE_LIMITS if calls_budget.stop is CallsStop.RATE_LIMITS
                                  else RecheckResult.STOPPED_BY_BUDGET)
                        say(f"{result}: ${calls_budget.spent:.4f} spent of ${calls_budget.max_cost:.2f}; the tasks from "
                            f"{task['id']} on are not {'judged' if judge else 'read'} (the same command again "
                            f"{'judges' if judge else 'reads'} them)")
                elif judge:
                    say(f"{task['id']}: prompt coverage {made['state']}"
                        + (f" | {made['judgement']['reason']}" if "judgement" in made else f" | {made['detail']}"))
                    verdicts[index] = coverage.rejection(task)
                else:
                    verdicts[index] = statement.apply_reading(task)
                    say(f"{task['id']}: test reading {made['state']}"
                        + (f" | {made['detail']}" if "detail" in made else f" | {_reading_counts(task)}")
                        + f" | ${made['call']['cost'].get('usd', 0):.4f}")

            modelcall.each(calls_budget, (judge or reader).calls, asked, ask, say_task)
            if result is RecheckResult.COMPLETED and calls_budget.stop is CallsStop.RATE_LIMITS:
                result = RecheckResult.STOPPED_BY_RATE_LIMITS
        # Every task's new state is made here, in memory, and written below in one step with the split.
        for task, old_prompt, old_statement, (moved, _), verdict in zip(tasks, old_prompts, old_statements, decided,
                                                                         verdicts):
            before = dict(task["status"])
            change = apply(task, verdict, moved)
            task["authorship"] = authorship.read(paths.mirror, task)
            rows.append({"id": task["id"], "set": assigned.get(task["id"], "not split"), "before": _key(before),
                         "authorship": authorship.of(task),
                         "after": _key(task["status"]), "change": change, "detail": task["status"].get("detail", ""),
                         "prompt_changed": _text(task["prompt"]) != _text(old_prompt),
                         "statement_changed": statement.text(task) != old_statement,
                         "requirement_lines": sum(len(part["items"]) for part in task["statement"]["parts"]
                                                  if "items" in part),
                         "statement_state": task["statement"]["state"], "reading": _reading_counts(task),
                         "moved": moved,
                         "removed": [{"rule": piece["rule"], "chars": piece["chars"]} for piece in task["prompt"]["removed"]],
                         "removed_share": _removed_share(task),
                         "signals": task.get("prompt_check", {}).get("signals", []),
                         "coverage": (coverage.current(task) or {}).get("state"), "attempts": _graded_by_label(task)})
    except KeyboardInterrupt:
        # A stop signal: the running calls were killed (proc.STOP), and the answers of those that ended are on their
        # task files. No task's state, statement or set changes; the same command again decides every task.
        result = RecheckResult.STOPPED_BY_USER
        rows = []

    def write() -> None:
        """The task files of every task decided and the split their states give, with the command's entry. A stop
        signal cannot break this off (proc.last_step), so the split is never behind the task states."""
        written = {r["id"] for r in rows}
        for task in tasks:
            if task["id"] in written:
                save_task(paths, task)
        if result is not RecheckResult.STOPPED_BY_USER:
            validated = {r["id"] for r in rows if r["after"] == CandidateState.VALIDATED}
            if split:
                for name in TaskSet:
                    split[name] = [task_id for task_id, in_set in assigned.items()
                                   if in_set is name and task_id in validated]
                split["assigned"] = assigned
            run["statement_kind"] = kind
        entry = {"at": states.now(), "checked": len(rows), "result": result, "statement_kind": kind,
                 **{change: {r["id"]: r["after"] for r in rows if r["change"] == change}
                    for change in Change if change is not Change.KEPT}}
        if judge:
            entry["judge"] = {"model": judge.model, "max_cost_usd": judge.max_cost, "spent_usd": round(budget.spent, 4),
                              "unknown_cost_calls": budget.unknown_cost_calls,
                              "tasks_judged": sum(1 for r in rows if r["coverage"])}
        if reader:
            entry["reader"] = {"model": reader.model, "max_cost_usd": reader.max_cost,
                               "spent_usd": round(reading_budget.spent, 4),
                               "unknown_cost_calls": reading_budget.unknown_cost_calls,
                               "tasks_with_a_reading": sum(1 for r in rows if r["reading"])}
        run.setdefault("rechecks", []).append(entry)
        write_json(paths.run_file, run)

    if not dry_run:
        proc.last_step(write)
    return {"dry_run": dry_run, "result": result, "tasks": rows, "split": bool(split),
            "statement_kind": kind, "statement_kind_before": kind_before,
            "spent_usd": round(budget.spent, 4) if budget else None,
            "reading_spent_usd": round(reading_budget.spent, 4) if reading_budget else None}


def _graded_by_label(task: dict) -> dict[str, tuple[int, int]]:
    """Per label, (passed, graded) over the latest attempt of each attempt number."""
    result = {}
    for label in sorted({label_of(a) for a in task.get("attempts", [])}):
        graded = [a for a in counted_attempts(task, label) if a["status"]["state"] == RunState.GRADED]
        if graded:
            result[label] = (sum(1 for a in graded if a["status"]["outcome"] == Outcome.PASS), len(graded))
    return result


def render(result: dict, outcomes: bool = True) -> str:
    """One line per task whose state changed, counts per set and per state, then the recorded pass rates of the tasks
    rejected now against those still Validated. `outcomes` False leaves the pass rates out, for a run with arms that
    are not judged yet."""
    rows = result["tasks"]
    lines = [f"{r['id']}: {r['change']} {r['before']} -> {r['after']} | {r['detail']}" for r in rows if r["change"] != Change.KEPT]
    lines += ["", f"recheck{' (dry run, nothing written)' if result['dry_run'] else ''}: {result['result']}; "
              f"{len(rows)} tasks checked; the prompt changed for {sum(1 for r in rows if r['prompt_changed'])}"]
    stripped = [r for r in rows if r["removed"]]
    if stripped:
        by_rule = {}
        for r in stripped:
            for rule in {piece["rule"] for piece in r["removed"]}:
                by_rule[rule] = by_rule.get(rule, 0) + 1
        lines.append(f"text of a tool, an attribution line or the repo's pull request template was cut out of {len(stripped)} prompts ("
                     + ", ".join(f"{rule} {n}" for rule, n in sorted(by_rule.items()))
                     + f"); median share of the body removed: {statistics.median(r['removed_share'] for r in stripped):.1%}")
    lines.append(f"statement kind {result['statement_kind']}"
                 + (f" (the run was {result['statement_kind_before']})"
                    if result["statement_kind_before"] != result["statement_kind"] else "")
                 + f"; the statement changed for {sum(1 for r in rows if r['statement_changed'])}")
    open_rows = [r for r in rows if not r["after"].startswith(CandidateState.REJECTED)]
    with_lines = sorted(r["requirement_lines"] for r in open_rows if r["requirement_lines"])
    if with_lines:
        lines.append(f"of the {len(open_rows)} tasks not rejected after, {len(with_lines)} statements hold requirement "
                     f"lines: median {statistics.median(with_lines):g}, largest {with_lines[-1]}")
    waiting = sum(1 for r in open_rows if r["statement_state"] == StatementState.AWAITING_TEST_READING)
    read = [r for r in rows if r["reading"]]
    if read or waiting:
        by_state: dict[str, int] = {}
        for r in read:
            for state, n in r["reading"].items():
                by_state[state] = by_state.get(state, 0) + n
        lines.append(f"test reading: {len(read)} tasks hold a reading of their hidden tests"
                     + (" (" + ", ".join(f"{state} {n}" for state, n in sorted(by_state.items())) + " tests)" if read else "")
                     + f"; {waiting} statements wait for one (recheck --read-tests --max-cost USD)"
                     + (f"; ${result['reading_spent_usd']:.4f} spent by this command"
                        if result["reading_spent_usd"] is not None else ""))
    moved = [r for r in rows if r["moved"]]
    if moved:
        lines.append(f"the test support rule moved files between the gold patch and the test patch in {len(moved)} tasks: "
                     + "; ".join(f"{r['id'].rsplit('-', 1)[-1]} ({', '.join(r['moved'])})" for r in moved))
    kept = [r for r in rows if r["after"] == CandidateState.VALIDATED]
    lines.append(f"authorship of the {len(kept)} tasks Validated after: "
                 + ", ".join(f"{state} {n}" for state, n in sorted(Counter(r["authorship"] for r in kept).items())))
    lines.append(f"of the {len(kept)} tasks Validated after, the prompt of "
                 f"{sum(1 for r in kept if PromptSignal.DESCRIPTION_NAMES_FILES in r['signals'])} names a changed source "
                 "file or a function the fix is in, and of "
                 f"{sum(1 for r in kept if PromptSignal.DESCRIPTION_NAMES_HIDDEN_TESTS in r['signals'])} a hidden test file")
    if result["spent_usd"] is not None:
        by_state = {state: sum(1 for r in rows if r["coverage"] == state) for state in PromptCoverage}
        lines.append(f"judged check: ${result['spent_usd']:.4f} spent; stored judgements: "
                     + ", ".join(f"{state} {n}" for state, n in by_state.items() if n))
    lines += ["", "| Set | Validated before | Rejected now | Restored | Validated after | Reopened as Candidate "
                  "| To validate again |", "|---|---|---|---|---|---|---|"]
    for name in dict.fromkeys(r["set"] for r in rows):
        in_set = [r for r in rows if r["set"] == name]
        before = sum(1 for r in in_set if r["before"] == CandidateState.VALIDATED)
        rejected = sum(1 for r in in_set if r["before"] == CandidateState.VALIDATED and r["change"] == Change.REJECTED)
        counts = {change: sum(1 for r in in_set if r["change"] == change)
                  for change in (Change.RESTORED, Change.REOPENED, Change.TO_VALIDATE_AGAIN)}
        lines.append(f"| {name} | {before} | {rejected} | {counts[Change.RESTORED]} | "
                     f"{sum(1 for r in in_set if r['after'] == CandidateState.VALIDATED)} | {counts[Change.REOPENED]} | "
                     f"{counts[Change.TO_VALIDATE_AGAIN]} |")
    moves: dict[str, int] = {}
    for r in rows:
        if r["before"] != r["after"]:
            moves[f"{r['before']} -> {r['after']}"] = moves.get(f"{r['before']} -> {r['after']}", 0) + 1
    lines += ["", *[f"{n:4d}  {move}" for move, n in sorted(moves.items())]]
    unassigned = sum(1 for r in rows if r["after"] == CandidateState.VALIDATED and r["set"] == "not split")
    if result["split"] and unassigned:
        lines.append(f"{unassigned} Validated tasks are in no set; run split with the stored seed and fraction to add them")
    if any(r["change"] in (Change.REOPENED, Change.TO_VALIDATE_AGAIN) for r in rows):
        lines.append("run validate for the Candidates, then split with the stored seed and fraction")
    labels = sorted({label for r in rows for label in r["attempts"]}) if outcomes else []
    if labels:
        lines += ["", "Graded attempts already recorded, passed of graded, on tasks that were Validated before:", "",
                  "| Label | On tasks rejected now | On tasks still Validated |", "|---|---|---|"]
    for label in labels:
        cells = []
        for kept in (False, True):
            counts = [r["attempts"][label] for r in rows if label in r["attempts"]
                      and r["before"] == CandidateState.VALIDATED and (r["after"] == CandidateState.VALIDATED) == kept]
            passed, graded = sum(p for p, _ in counts), sum(g for _, g in counts)
            cells.append(f"{passed}/{graded} ({passed / graded:.0%}) on {len(counts)} tasks" if graded else "-")
        lines.append(f"| {label} | {cells[0]} | {cells[1]} |")
    return "\n".join(lines)
