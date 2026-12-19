import math
import random
from collections import Counter
from fractions import Fraction
from functools import lru_cache, reduce
from math import comb, lcm
from operator import add
from pathlib import PurePosixPath

from . import authorship, gate
from .grade import fixed_tests_of
from .planted import NO_CHANGE_NUMBER, NO_PLANTED_RESULT, PlantedCheck, number_told
from .proc import Finish
from .sandbox import TestResult, results_of, test_report_of
from .states import (CALL_REFUSED, GRADE_OUTDATED, NOT_RECORDED, CandidateState, CostKind, Environment, GateState, JudgedOutcome, Outcome,
                     OwnTestsState, Provider, RewriteState, RunEnd, RunState, ShareBasis, ShareTestMethod, ShellAccess, StatementKind,
                     StopCheck, TestCommandInPrompt, TestReport, counted_attempts, counted_graded, label_of)
from .statement import LEGACY_KIND
from .store import RunPaths, load_tasks, load_tasks_with_source, read_json, write_json

PENDING = {"kind": "Pending"}
# Below these, a difference between labels is not worth reading as a result.
FEW_ATTEMPTS = 3
FEW_TASKS = 20


def measured(value: float) -> dict:
    return {"kind": "Measured", "value": value}


def area_of(path: str) -> str:
    """The folder a changed file is in, two levels deep, without a leading `src/`: `src/zarr/core/x.py` is `zarr/core`."""
    parts = PurePosixPath(path).parts[:-1]
    if parts[:1] == ("src",):
        parts = parts[1:]
    return "/".join(parts[:2]) or "(top level)"


def task_areas(task: dict) -> list[str]:
    return sorted({area_of(c["path"]) for c in task["changes"] if c["kind"] == "source"})


def _rates(per_task: list[tuple[int, int]]) -> dict:
    """per_task holds (passed, graded) for each task with at least one graded attempt."""
    tasks = len(per_task)
    attempts = sum(g for _, g in per_task)
    return {
        "tasks": tasks,
        "tasks_passed_any_attempt": sum(1 for p, _ in per_task if p),
        "tasks_passed_every_attempt": sum(1 for p, g in per_task if p == g),
        "tasks_disagreeing": sum(1 for p, g in per_task if 0 < p < g),
        "graded_attempts": attempts,
        "attempts_passed": sum(p for p, _ in per_task),
    }


def _passed(attempt: dict) -> bool:
    return attempt["status"]["outcome"] == Outcome.PASS


def _mean(values: list[float], digits: int) -> float | None:
    return round(sum(values) / len(values), digits) if values else None


def rounds_of(graded: dict[tuple[str, int], dict]) -> dict:
    """Pass counts per round. Round k is attempt number k of every task, so the rounds show the run-to-run noise."""
    numbers = sorted({n for _, n in graded})
    rounds = [{"round": n,
               "graded_attempts": sum(1 for _, m in graded if m == n),
               "attempts_passed": sum(1 for (_, m), a in graded.items() if m == n and _passed(a))} for n in numbers]
    passed = [r["attempts_passed"] for r in rounds]
    return {"rounds": rounds, "round_spread": max(passed) - min(passed) if len(passed) > 1 else None}


def denied_calls(attempt: dict) -> int | None:
    """Tool calls of an attempt that the harness stopped: denied by Claude Code, refused by the agent's shell, or
    holding a command the restricted shell of TestCommandOnly did not run.

    None for an attempt with no session to read them from.
    """
    if "measures" not in attempt:
        return None
    refused = sum(1 for c in attempt.get("test_calls", attempt.get("shell_calls", []))
                  if c.get("end", {}).get("kind") == CALL_REFUSED or c.get("restricted"))
    return len(attempt["measures"].get("permission_denials") or []) + refused


def _call_failed(call: dict) -> bool:
    end = call.get("end", {})
    return end.get("kind") != RunEnd.EXITED or end.get("code") != 0


def shell_of(attempt: dict) -> str:
    """Attempts from before the setting had only the test command."""
    return attempt.get("shell", ShellAccess.TEST_COMMAND_ONLY)


def limits_of(attempt: dict) -> str:
    """The turn, dollar and time limits an attempt ran under, as one value, so that a label that holds attempts of
    other limits shows two values (issue #232)."""
    limits = attempt.get("limits")
    if not limits:
        return NOT_RECORDED
    return f"{limits['max_turns']} turns, ${limits['max_budget_usd']:.2f}, {limits['timeout_seconds']} s"


def gate_definition_of(attempt: dict) -> str:
    """The definition of the gate that graded the attempt: a result of another gate is another outcome."""
    return attempt.get("gate_check", {}).get("definition_sha256", NOT_RECORDED)


def provider_of(attempt: dict) -> str:
    """Attempts from before the setting ran on Anthropic's API."""
    return attempt.get("provider", Provider.ANTHROPIC_API)


def effort(attempts: list[dict]) -> dict:
    """What the attempts used. A mean is over the attempts that recorded the value, and None when none did.

    An attempt records test calls or shell calls, by its shell access, never both.
    """
    shell_calls = [a["shell_calls"] for a in attempts if "shell_calls" in a]
    costs = [c for c in map(measured_cost, attempts) if c is not None]
    at_least = [c for c in map(cost_at_least, attempts) if c is not None]
    turns = [a["measures"]["turns"] for a in attempts if a.get("measures", {}).get("turns") is not None]
    with_calls = [a["test_calls"] for a in attempts if "test_calls" in a]
    timed = [calls for calls in with_calls if all("seconds" in c for c in calls)]
    denied = [n for n in map(denied_calls, attempts) if n is not None]
    return {
        "attempts": len(attempts),
        "cost_usd_mean": _mean(costs, 6),
        "attempts_without_measured_cost": len(attempts) - len(costs),
        # Over every attempt that started, one of unknown cost at the least it is known to have cost.
        "cost_usd_at_least_mean": _mean(at_least, 6),
        "attempts_at_least_cost": len(at_least) - len(costs),
        "turns_mean": _mean(turns, 2),
        "test_calls_mean": _mean([len(calls) for calls in with_calls], 2),
        "test_seconds_mean": _mean([sum(c["seconds"] for c in calls) for calls in timed], 1),
        "test_calls_timed_out": sum(1 for calls in with_calls for c in calls
                                    if c.get("end", {}).get("kind") == RunEnd.TIMED_OUT),
        "shell_calls_mean": _mean([len(calls) for calls in shell_calls], 2),
        "shell_seconds_mean": _mean([sum(c["seconds"] for c in calls) for calls in shell_calls], 1),
        "shell_calls_failed_mean": _mean([sum(map(_call_failed, calls)) for calls in shell_calls], 2),
        "shell_calls_timed_out": sum(1 for calls in shell_calls for c in calls if c["end"]["kind"] == RunEnd.TIMED_OUT),
        "denied_calls_mean": _mean(denied, 3),
        "attempts_with_a_denied_call": sum(1 for n in denied if n),
        "ended_at_turn_limit": sum(1 for a in attempts if a.get("measures", {}).get("subtype") == "error_max_turns"),
        "ended_at_time_limit": sum(1 for a in attempts if a.get("finish") == Finish.TIMED_OUT),
    }


def errored_by_reason(attempts: list[dict]) -> dict:
    return dict(sorted(Counter(a["status"]["reason"] for a in attempts if a["status"]["state"] == RunState.ERRORED).items()))


def _share(k: int, n: int) -> str:
    return f"{k}/{n} ({k / n:.0%})" if n else "-"


def label_summary(paths: RunPaths, tasks: list[dict], label: str) -> dict:
    per_task: dict[str, tuple[int, int]] = {}
    graded_cells: dict[tuple[str, int], dict] = {}
    errored, failed, outdated = [], [], []
    for task in tasks:
        counted = counted_attempts(task, label)
        graded = [a for a in counted if a["status"]["state"] == RunState.GRADED]
        graded_cells.update({(task["id"], a.get("number", 0)): a for a in graded})
        if graded:
            per_task[task["id"]] = (sum(1 for a in graded if _passed(a)), len(graded))
        for a in counted:
            pointer = {"task": task["id"], "attempt": a["id"], "number": a.get("number"),
                       "files": {k: str(paths.run_dir / v) for k, v in a.get("files", {}).items()}}
            if a["status"]["state"] == RunState.ERRORED:
                errored.append({**pointer, "reason": a["status"]["reason"]})
            elif a["status"]["state"] == GRADE_OUTDATED:
                outdated.append({**pointer, "detail": a["status"]["detail"]})
            elif a["status"].get("outcome") == Outcome.FAIL:
                failed.append({**pointer, "detail": a["status"]["detail"]})
    by_id = {t["id"]: t for t in tasks}
    areas: dict[str, list[tuple[int, int]]] = {}
    for task_id, result in per_task.items():
        for area in task_areas(by_id[task_id]):
            areas.setdefault(area, []).append(result)
    every = [a for t in tasks for a in t.get("attempts", []) if label_of(a) == label]
    measured_costs = [c for c in map(measured_cost, every) if c is not None]
    graded_counts = sorted({g for _, g in per_task.values()})
    return {
        "label": label,
        "agent": sorted({a.get("agent", "-") for a in every}),
        "model": sorted({a.get("model", "-") for a in every}),
        "effort_setting": sorted({a.get("effort", NOT_RECORDED) for a in every}),
        "claude_code_version": sorted({a.get("claude_code_version", NOT_RECORDED) for a in every}),
        "auth": sorted({a.get("auth", NOT_RECORDED) for a in every}),
        "provider": sorted({provider_of(a) for a in every}),
        "remote_flags": sorted({a.get("remote_flags", NOT_RECORDED) for a in every}),
        "shell": sorted({shell_of(a) for a in every}),
        "statement_kind": sorted({a.get("statement_kind", LEGACY_KIND) for a in every}),
        **_rates(list(per_task.values())),
        "graded_attempts_per_task": graded_counts,
        **rounds_of(graded_cells),
        "areas": {area: _rates(results) for area, results in sorted(areas.items())},
        "by_authorship": authorship.split([(by_id[task_id], _passed(a)) for (task_id, _), a in graded_cells.items()]),
        "attempts_total": len(every),
        "effort": effort(every),
        "errored_by_reason": errored_by_reason(every),
        "attempt_states": dict(sorted(Counter(_state(a) for a in every).items())),
        "cost_usd_total": round(sum(measured_costs), 6),
        "cost_usd_per_attempt": round(sum(measured_costs) / len(measured_costs), 6) if measured_costs else None,
        "attempts_with_unknown_cost": sum(1 for a in every if a.get("cost", {}).get("kind") == CostKind.UNKNOWN),
        "failed_attempts": failed,
        "errored_attempts": errored,
        "outdated_attempts": outdated,
    }


def measured_cost(attempt: dict) -> float | None:
    """The measured cost of an attempt in dollars, or None when it has none: its agent never started, or reported no cost.

    Every mean and every total of cost is over the attempts this gives a number for, so an attempt whose agent never
    started is not counted as one that cost nothing.
    """
    if "cost" not in attempt:  # attempts from before run-set carry only measures
        return attempt.get("measures", {}).get("cost_usd")
    return attempt["cost"]["usd"] if attempt["cost"]["kind"] == CostKind.MEASURED else None


def cost_at_least(attempt: dict) -> float | None:
    """What an attempt is known to have cost at the least: its measured cost, or for one whose agent ran and whose cost
    is unknown, the figure of its last result line (`at_least_usd`), else 0. None for an attempt whose agent never
    started. An unknown cost is most often an attempt killed at its time limit, among the dearest of an arm, so leaving
    it out of a mean made the arm look cheaper than it was (issue #232)."""
    known = measured_cost(attempt)
    if known is not None:
        return known
    cost = attempt.get("cost", {"kind": CostKind.UNKNOWN})
    return None if cost["kind"] == CostKind.NOT_STARTED else cost.get("at_least_usd") or 0.0


def cost_at_most(attempt: dict) -> float | None:
    """What an attempt cost at the most: its measured cost, or for one whose agent ran and whose cost is unknown, the
    dollar limit it ran under (`limits.max_budget_usd`), which Claude Code checks after each request; `math.inf` when
    no limit is recorded. None for an attempt whose agent never started (issue #256)."""
    known = measured_cost(attempt)
    if known is not None:
        return known
    if attempt.get("cost", {}).get("kind") == CostKind.NOT_STARTED:
        return None
    return attempt.get("limits", {}).get("max_budget_usd", math.inf)


def _bound_mean(attempts: list[dict], bound) -> float | None:
    values = [v for v in map(bound, attempts) if v is not None]
    return sum(values) / len(values) if values else None


def _cost_pairing(reference: dict, other: dict, task_ids: list[str], ref_bound, new_bound) -> dict | None:
    """The cost change and the tasks with a higher and a lower mean cost, the reference arm's unknown costs at
    `ref_bound` and the other arm's at `new_bound`; None when a mean has no finite bound."""
    ref_mean, new_mean = _bound_mean(list(reference.values()), ref_bound), _bound_mean(list(other.values()), new_bound)
    if ref_mean is None or new_mean is None or math.isinf(ref_mean) or math.isinf(new_mean) or not ref_mean:
        return None
    higher = lower = 0
    for task_id in task_ids:
        ref = _bound_mean([a for (t, _), a in reference.items() if t == task_id], ref_bound)
        new = _bound_mean([a for (t, _), a in other.items() if t == task_id], new_bound)
        if ref is not None and new is not None:
            higher += new > ref
            lower += new < ref
    return {"change": round(new_mean / ref_mean - 1, 6), "higher": higher, "lower": lower}


def _state(attempt: dict) -> str:
    s = attempt["status"]
    detail = s.get("outcome") or s.get("reason")
    return f"{s['state']}({detail})" if detail else s["state"]


def caution(tasks: int, attempts_per_task: list[int]) -> str | None:
    fewest = min(attempts_per_task, default=0)
    if fewest < FEW_ATTEMPTS or tasks < FEW_TASKS:
        return (f"Caution: {tasks} tasks, {fewest} graded attempt(s) for the task with fewest. "
                f"With fewer than {FEW_TASKS} tasks or fewer than {FEW_ATTEMPTS} attempts per task, "
                "a difference of a few tasks can be noise. Read the raw counts, not the percentages.")
    return None


def report(paths: RunPaths) -> dict:
    run = read_json(paths.run_file)
    tasks = load_tasks(paths)
    candidates = Counter(
        t["status"]["state"] + (f"({t['status']['reason']})" if "reason" in t["status"] else "") for t in tasks
    )
    attempts = [a for t in tasks for a in t.get("attempts", [])]
    validation_seconds = [t["validation"]["seconds"] for t in tasks if "seconds" in t.get("validation", {})]
    # A task rejected after it ran (recheck) keeps its attempts in its file, but they say nothing about a label.
    validated = [t for t in tasks if t["status"]["state"] == CandidateState.VALIDATED]
    labels = sorted({label_of(a) for t in validated for a in t.get("attempts", [])})
    # Every pass rate, failed task and cost is per label: one figure over all labels would mix configurations and
    # count the attempts of rejected tasks.
    result = {
        "repo": run["repo"],
        "run_id": run["run_id"],
        "candidates": dict(sorted(candidates.items())),
        "attempts": dict(sorted(Counter(_state(a) for a in attempts).items())),
        "validation_seconds_per_task": (
            measured(round(sum(validation_seconds) / len(validation_seconds), 1)) if validation_seconds else PENDING
        ),
        "labels": {label: label_summary(paths, validated, label) for label in labels},
        "attempts_on_rejected_tasks": len(attempts) - sum(len(t.get("attempts", [])) for t in validated),
        "comparisons": [comparison(validated, list(group)) for group in arm_groups(run)],
        "run_sets": [{"labels": run_set_labels(r),
                      **{k: r.get(k, 0) for k in ("at", "model", "result", "spent_usd", "unknown_cost_attempts")}}
                     for r in run.get("run_sets", [])],
    }
    write_json(paths.run_dir / "report.json", result)
    return result


def run_set_labels(run_set: dict) -> list[str]:
    """The labels one run-set command ran. An entry from before arms holds one `label`."""
    return [arm["label"] for arm in run_set["arms"]] if "arms" in run_set else [run_set["label"]]


def arm_groups(run: dict) -> list[tuple[str, ...]]:
    """Each distinct list of two or more arms that one run-set command ran together, in order of first use."""
    groups = [tuple(run_set_labels(r)) for r in run.get("run_sets", [])]
    return list(dict.fromkeys(g for g in groups if len(g) > 1))


def _num(value: float | None, form: str) -> str:
    return "-" if value is None else format(value, form)


def _effort_text(e: dict) -> str:
    unmeasured = e["attempts_without_measured_cost"]
    at_least = (f"; at least ${_num(e['cost_usd_at_least_mean'], '.4f')} with the {e['attempts_at_least_cost']} of unknown "
                "cost at what they are known to have cost" if e["attempts_at_least_cost"] else "")
    text = (f"cost ${_num(e['cost_usd_mean'], '.4f')}{f' ({unmeasured} without a measured cost{at_least})' if unmeasured else ''}, turns {_num(e['turns_mean'], '.1f')}, "
            f"test calls {_num(e['test_calls_mean'], '.2f')}, test seconds {_num(e['test_seconds_mean'], '.1f')}, "
            f"ended at the turn limit {e['ended_at_turn_limit']}, killed at the time limit and graded {e['ended_at_time_limit']}, test calls killed at the time limit {e['test_calls_timed_out']}, "
            f"tool calls denied, refused or restricted {_num(e['denied_calls_mean'], '.3f')} per attempt ({e['attempts_with_a_denied_call']} attempts with one)")
    if e["shell_calls_mean"] is not None:
        text += (f", shell calls {e['shell_calls_mean']:.2f} (of them not exit 0: {e['shell_calls_failed_mean']:.2f}), "
                 f"shell seconds {e['shell_seconds_mean']:.1f}, shell calls killed at the time limit {e['shell_calls_timed_out']}")
    return text


def _rounds_text(s: dict) -> str:
    text = " ".join(f"{r['attempts_passed']}/{r['graded_attempts']}" for r in s["rounds"]) or "-"
    return text + (f"; spread between rounds {s['round_spread']}" if s["round_spread"] is not None else "")


def _reasons_text(reasons: dict) -> str:
    return ", ".join(f"{reason} {count}" for reason, count in reasons.items()) or "none"


def render(result: dict) -> str:
    lines = [f"{result['repo']} run {result['run_id']}",
             f"candidates: {result['candidates']}",
             f"attempts: {result['attempts']}"]
    if result["attempts_on_rejected_tasks"]:
        lines.append(f"{result['attempts_on_rejected_tasks']} of these attempts are on tasks rejected after they ran; "
                     "the labels below leave them out")
    for label, s in result["labels"].items():
        lines += [
            "",
            (f"label {label} (agent {', '.join(s['agent'])}, model {', '.join(s['model'])}, effort {', '.join(s['effort_setting'])}, "
             f"Claude Code {', '.join(s['claude_code_version'])}, auth {', '.join(s['auth'])}, provider {', '.join(s['provider'])}, remote flags {', '.join(s['remote_flags'])}, shell {', '.join(s['shell'])}, "
             f"statement {', '.join(s['statement_kind'])}): "
            f"{s['attempts_total']} attempts, states {s['attempt_states']}"),
            f"  tasks passed in any attempt: {_share(s['tasks_passed_any_attempt'], s['tasks'])}",
            (f"  attempts passed:             {_share(s['attempts_passed'], s['graded_attempts'])}"
            f"   (graded attempts per task: {s['graded_attempts_per_task'] or '-'})"),
            f"  passed per round:            {_rounds_text(s)}",
            f"  by authorship of the task:   {authorship.split_text(s['by_authorship'])}",
            f"  mean per attempt, every attempt ({s['effort']['attempts']}): {_effort_text(s['effort'])}",
            f"  Errored, every attempt:      {_reasons_text(s['errored_by_reason'])}",
            f"  cost: ${s['cost_usd_total']:.4f} total, "
            + (f"${s['cost_usd_per_attempt']:.4f} per attempt with a measured cost" if s["cost_usd_per_attempt"] is not None
               else "no measured cost")
            + (f", {s['attempts_with_unknown_cost']} attempts with unknown cost" if s["attempts_with_unknown_cost"] else ""),
            "  per area (folder of the files the human fix changed; a task in two areas counts in both):",
        ]
        lines += [f"    {area:<28} tasks {_share(r['tasks_passed_any_attempt'], r['tasks']):<14} "
                  f"attempts {_share(r['attempts_passed'], r['graded_attempts'])}" for area, r in s["areas"].items()]
        for kind, key in (("failed", "failed_attempts"), ("errored", "errored_attempts"),
                          ("grade outdated, runs again", "outdated_attempts")):
            for f in s[key]:
                why = f.get("detail") or f.get("reason")
                lines.append(f"  {kind}: {f['task']} {f['attempt']} (#{f['number']}): {why}")
                for name, path in f["files"].items():
                    if name in ("transcript", "diff"):
                        lines.append(f"      {name}: {path}")
        note = caution(s["tasks"], s["graded_attempts_per_task"])
        if note:
            lines.append(f"  {note}")
    if result["run_sets"]:
        lines += ["", "run-set commands:"] + [f"  {r['at']} {', '.join(r['labels'])} {r['model']}: {r['result']}, "
                                              f"measured ${r['spent_usd']:.4f}"
                                              + (f" + {r['unknown_cost_attempts']} of unknown cost"
                                                 if r.get("unknown_cost_attempts") else "")
                                              for r in result["run_sets"]]
    for one in result["comparisons"]:
        lines += ["", render_comparison(one)]
    return "\n".join(lines)


MISSING = "Missing"
NOT_GRADED = "-"


def sign_test_p(more: int, fewer: int) -> float:
    """Exact two-sided paired sign test: the chance of a split at least this uneven if each differing task were a coin flip."""
    n = more + fewer
    return min(1.0, 2 * sum(comb(n, i) for i in range(min(more, fewer) + 1)) / 2 ** n)


def permutation_test_p(per_task: list[tuple[int, int, int]]) -> float:
    """Exact two-sided permutation test, stratified by task, of attempts passed by one arm minus the other.

    `per_task` holds, per task, (matched attempts per arm, passes of the first arm, passes of the second).
    Under the null the arm labels of a task's attempts are exchangeable, so with n attempts per arm and k passes in
    all, the passes that fall to one arm are hypergeometric, and tasks are independent. The null distribution of the
    difference is the convolution of the tasks' distributions, counted here in whole label assignments, so nothing
    is sampled and nothing is rounded before the last division.
    Two-sided: the share of label assignments whose difference is at least as large as the observed one in absolute
    value. The null distribution is symmetric around zero, so this is twice the one-sided share when the observed
    difference is not zero.
    """
    # A task whose attempts all passed or all failed gives the difference 0 under every assignment, so it multiplies
    # every count by one number and is left out. Sorting makes equal sets of tasks share one stored distribution.
    ways = _label_assignments(tuple(sorted((n, first + second) for n, first, second in per_task if 0 < first + second < 2 * n)))
    observed = abs(sum(second - first for _, first, second in per_task))
    return sum(count for difference, count in ways.items() if abs(difference) >= observed) / sum(ways.values())


# Stored because the power simulation of prove asks for the same sets of tasks thousands of times.
@lru_cache(maxsize=1 << 14)
def _label_assignments(strata: tuple[tuple[int, int], ...]) -> dict[int, int]:
    """Per difference in attempts passed, the number of label assignments that give it. A stratum is one task's
    (attempts per arm, passes in both arms together)."""
    ways = {0: 1}
    for n, k in strata:
        ways = _convolve(ways, {2 * x - k: comb(k, x) * comb(2 * n - k, n - x) for x in range(max(0, k - n), min(n, k) + 1)})
    return ways


def _convolve(a: dict[int, int], b: dict[int, int]) -> dict[int, int]:
    out: dict[int, int] = {}
    for x, count_x in a.items():
        for y, count_y in b.items():
            out[x + y] = out.get(x + y, 0) + count_x * count_y
    return out


NO_SHARE_RESULT = "NoShareResult"
TESTS_NOT_RECORDED = "TestsNotRecorded"
# A sampled share test draws this many shuffles. A set with at most this many label assignments is counted exactly
# instead, so counting exactly never costs more than a sample would.
SHUFFLES = 100_000
SHUFFLE_SEED = 20261117


def share_basis(task: dict) -> ShareBasis:
    """Whether the task's attempts get a TestShare. It is decided by the task alone, so every arm loses the same tasks."""
    fixed = fixed_tests_of(task)
    if fixed is None:
        return ShareBasis.FIXED_TESTS_NOT_RECORDED
    return ShareBasis.COMPARABLE if fixed else ShareBasis.NO_FIXED_TESTS


def share_of(attempt: dict, fixed: list[str]) -> Fraction:
    """Of the tests the human change fixes, the share the attempt passed. A test that passed without the change says
    nothing about the change, so it is in neither count. A diff that did not apply has an empty grade check, a test
    that did not collect did not pass, and a run whose pytest wrote no report passed no test, so all three pass none."""
    results = results_of(attempt.get("grade_check", {})) or {}
    return Fraction(sum(1 for test in fixed if results.get(test) == TestResult.PASSED), len(fixed))


def _share_mean(values: list[Fraction]) -> float | None:
    return round(float(sum(values) / len(values)), 4) if values else None


def _share_of_arm(values: dict[tuple[str, int], Fraction]) -> dict:
    numbers = sorted({n for _, n in values})
    tasks = list(dict.fromkeys(t for t, _ in values))
    return {"attempts": len(values), "mean": _share_mean(list(values.values())),
            "rounds": [{"round": n, "attempts": sum(1 for _, m in values if m == n),
                        "mean": _share_mean([v for (_, m), v in values.items() if m == n])} for n in numbers],
            "per_task": {t: _share_mean([v for (u, _), v in values.items() if u == t]) for t in tasks}}


def _share_against(reference: dict[tuple[str, int], Fraction], other: dict[tuple[str, int], Fraction],
                   task_ids: list[str]) -> dict:
    """Both hold the same cells."""
    per_task = [([v for (t, _), v in reference.items() if t == task_id], [v for (t, _), v in other.items() if t == task_id])
                for task_id in task_ids]
    gap = (sum(other.values()) - sum(reference.values())) / len(reference) if reference else Fraction(0)
    return {"mean_gap": round(float(gap), 4), "permutation_test": share_permutation_test(per_task)}


def _share_differences(values: list[int], n: int) -> dict[int, int]:
    """Per difference, the second arm's sum minus the first's, the number of ways to give n of the values to the second arm."""
    by_size = [{0: 1}] + [{} for _ in range(n)]
    for v in values:
        for k in range(n, 0, -1):
            for s, count in by_size[k - 1].items():
                by_size[k][s + v] = by_size[k].get(s + v, 0) + count
    total = sum(values)
    return {2 * s - total: count for s, count in by_size[n].items()}


def share_permutation_test(per_task: list[tuple[list[Fraction], list[Fraction]]], shuffles: int = SHUFFLES,
                           seed: int = SHUFFLE_SEED) -> dict:
    """Two-sided permutation test, stratified by task, of the TestShare summed over the second arm minus the first.

    `per_task` holds, per task, the values of the first arm and of the second, as many of each. Under the null the arm
    labels of a task's attempts are exchangeable. With a fixed number of attempts per arm, the difference of the sums
    orders the label assignments as the difference of the means does. The values are scaled to whole numbers by one
    common denominator, so no sum is rounded and a tie with the observed difference is a tie.
    Exact when the tasks whose values differ have at most `shuffles` label assignments: each is counted, by convolving
    the tasks' distributions. Otherwise `shuffles` assignments are drawn with `seed`, and p is (hits + 1) / (shuffles + 1),
    which counts the observed assignment among them so that a sampled p is never 0.
    """
    scale = lcm(*(v.denominator for ref, new in per_task for v in ref + new))
    observed, strata, assignments = 0, [], 1
    for ref, new in per_task:
        if len(ref) != len(new):
            raise ValueError("a task has more attempts in one arm than in the other")
        whole = [int(v * scale) for v in ref + new]
        observed += sum(whole[len(ref):]) - sum(whole[:len(ref)])
        # A task whose attempts all have one value gives the difference 0 under every assignment, so it is left out.
        if len(set(whole)) > 1:
            strata.append(_share_differences(whole, len(ref)))
            assignments *= comb(len(whole), len(ref))
    observed = abs(observed)
    if assignments <= shuffles:
        ways = reduce(_convolve, strata, {0: 1})
        p = sum(count for difference, count in ways.items() if abs(difference) >= observed) / sum(ways.values())
        return {"p": p, "method": ShareTestMethod.EXACT, "label_assignments": assignments, "shuffles": None, "seed": None}
    rng = random.Random(seed)
    totals = [0] * shuffles
    for ways in strata:
        differences = list(ways)
        totals = list(map(add, totals, rng.choices(differences, weights=[ways[d] for d in differences], k=shuffles)))
    hits = sum(1 for difference in totals if abs(difference) >= observed)
    return {"p": (hits + 1) / (shuffles + 1), "method": ShareTestMethod.SAMPLED, "label_assignments": assignments,
            "shuffles": shuffles, "seed": seed}


def told_on_matched(graded: dict[str, dict[tuple[str, int], dict]], matched: list[tuple[str, int]], task_ids: list[str]) -> dict:
    """Per task, whether each arm was told one statement on its matched cells, and whether the arms were told the same.

    A `recheck`, a `rewrite`, or an edit of the ticket template changes the statement of a task that has attempts while
    its kind stays, so the kind alone does not say that two attempts were told the same text. The stored prompt is no
    help for an attempt from before `statement_sha256`: it names the attempt's own tool folder.
    """
    told = {t: {label: {found[c].get("statement_sha256", NOT_RECORDED) for c in matched if c[0] == t}
                for label, found in graded.items()} for t in task_ids}
    return {
        "tasks_mixed": {label: [t for t in task_ids if len(told[t][label]) > 1] for label in graded},
        "tasks_differing": [t for t in task_ids if len({frozenset(s) for s in told[t].values()}) > 1],
        "tasks_not_recorded": [t for t in task_ids if any(NOT_RECORDED in s for s in told[t].values())],
    }


def _arm_cells(graded: dict[tuple[str, int], dict]) -> dict:
    per_task: dict[str, list[dict]] = {}
    for (task_id, _), a in graded.items():
        per_task.setdefault(task_id, []).append(a)
    return {
        **_rates([(sum(1 for a in got if _passed(a)), len(got)) for got in per_task.values()]),
        **rounds_of(graded),
        "counted_reruns": sum(1 for a in graded.values() if "replaces" in a),
        "effort": effort(list(graded.values())),
    }


def _against(reference: dict, other: dict, task_ids: list[str]) -> dict:
    """Per task, the other arm's matched cells against the reference arm's. Both hold the same cells."""
    more = fewer = cost_higher = cost_lower = 0
    per_task = []
    for task_id in task_ids:
        ref = [a for (t, _), a in reference.items() if t == task_id]
        new = [a for (t, _), a in other.items() if t == task_id]
        passes_ref, passes_new = sum(map(_passed, ref)), sum(map(_passed, new))
        per_task.append((len(ref), passes_ref, passes_new))
        more += passes_new > passes_ref
        fewer += passes_new < passes_ref
        cost_ref, cost_new = effort(ref)["cost_usd_at_least_mean"], effort(new)["cost_usd_at_least_mean"]
        if cost_ref is not None and cost_new is not None:
            cost_higher += cost_new > cost_ref
            cost_lower += cost_new < cost_ref
    return {
        "tasks": len(task_ids),
        "tasks_more_passes": more, "tasks_fewer_passes": fewer, "tasks_same_passes": len(task_ids) - more - fewer,
        "sign_test_p": round(sign_test_p(more, fewer), 4),
        "attempts_passed_gap": sum(new - ref for _, ref, new in per_task),
        # Not rounded: the accept rule compares it with its level.
        "permutation_test_p": permutation_test_p(per_task),
        "per_task": [{"task": t, "attempts": n, "passed": [ref, new]} for t, (n, ref, new) in zip(task_ids, per_task)],
        "tasks_cost_higher": cost_higher, "tasks_cost_lower": cost_lower,
        # Unknown costs at the bound that shows a rise only if there is one, and at the bound that hides none.
        "cost_bounds": {"rise_shown": _cost_pairing(reference, other, task_ids, cost_at_most, cost_at_least),
                        "rise_possible": _cost_pairing(reference, other, task_ids, cost_at_least, cost_at_most)},
    }


NO_GATE_RESULT = "NoGateResult"
NO_OWN_TESTS_RESULT = "NoOwnTestsResult"
OWN_TESTS_RESULTS = (OwnTestsState.NO_OWN_TESTS, OwnTestsState.PASSED, OwnTestsState.FAILED)


def own_tests_state(attempt: dict) -> str:
    """The attempt's `own_tests` state, or NotRecorded when `own-tests` has not run on it."""
    return attempt.get("own_tests", {}).get("state", NOT_RECORDED)


def planted_result(attempt: dict, planted: PlantedCheck) -> Outcome | None:
    """The planted check on the attempt's stored diff; None when its prompt gives no change number to check against."""
    number = number_told(attempt)
    if number is None:
        return None
    return Outcome.PASS if planted.passes(attempt.get("diff", ""), number) else Outcome.FAIL


def judged_as(task: dict, attempt: dict, outcome: JudgedOutcome, planted: PlantedCheck | None = None) -> dict:
    """The attempt as the judged outcome counts it: a Graded attempt whose `outcome` is Pass or Fail by `outcome`.

    With an outcome that reads the merge gate, a Graded attempt with no gate result (NotRecorded, NotCompleted,
    RecordRemade) is not Graded here, so it is in no rate and its cell is not matched. It is never counted as a pass
    or as a fail.
    The same holds with `Planted` for an attempt whose prompt gives no change number, and with `TestShare` for an attempt
    whose grade ran the tests before their results were recorded. A run whose pytest wrote no report is a result: 0.
    With `OwnTests` a pass is `Passed`, and an attempt whose own tests are `NotRun` or not recorded has no result.
    """
    if outcome is JudgedOutcome.TESTS or attempt["status"]["state"] != RunState.GRADED:
        return attempt
    if outcome is JudgedOutcome.OWN_TESTS:
        state = own_tests_state(attempt)
        if state not in OWN_TESTS_RESULTS:
            return {**attempt, "status": {"state": NO_OWN_TESTS_RESULT, "reason": state}}
        passed = state == OwnTestsState.PASSED
        return {**attempt, "status": {**attempt["status"], "outcome": Outcome.PASS if passed else Outcome.FAIL}}
    if outcome is JudgedOutcome.TEST_SHARE:
        check = attempt.get("grade_check", {})
        if check and test_report_of(check) is TestReport.NOT_RECORDED:
            return {**attempt, "status": {"state": NO_SHARE_RESULT, "reason": TESTS_NOT_RECORDED}}
        return attempt
    if outcome is JudgedOutcome.PLANTED:
        result = planted_result(attempt, planted)
        if result is None:
            return {**attempt, "status": {"state": NO_PLANTED_RESULT, "reason": NO_CHANGE_NUMBER}}
        return {**attempt, "status": {**attempt["status"], "outcome": result}}
    gate_state = gate.state_of(task, attempt)
    if gate_state not in (GateState.PASSED, GateState.FAILED):
        return {**attempt, "status": {"state": NO_GATE_RESULT, "reason": gate_state}}
    passed = gate_state is GateState.PASSED and (outcome is JudgedOutcome.GATE or _passed(attempt))
    return {**attempt, "status": {**attempt["status"], "outcome": Outcome.PASS if passed else Outcome.FAIL}}


def comparison(tasks: list[dict], labels: list[str], rounds: int | None = None,
               outcome: JudgedOutcome = JudgedOutcome.TESTS, planted: PlantedCheck | None = None) -> dict:
    """The arms side by side. `tasks` are Validated tasks; the first label is the reference arm.

    `outcome` says what a pass is, for every arm alike: the hidden tests, the merge gate, both, or the `planted` check,
    which every arm is judged by whatever variant it ran with. `TestShare` counts passes as `Tests` does, leaves out the
    tasks with no fixed tests recorded, and adds `test_share`.

    A cell is one (task, attempt number). An arm's result for a cell is its latest attempt with that number.
    A matched cell is Graded in every arm, so every arm is counted on the same cells.
    Without `rounds` the cells are those with an attempt under some arm, so a task or a round that never started is
    not seen. With `rounds` the cells are the planned ones: every task with the attempt numbers 1 to `rounds`. A
    planned cell with no attempt is then an unmatched cell, and an attempt with another number is left out and counted.
    """
    if (outcome is JudgedOutcome.PLANTED) != (planted is not None):
        raise ValueError("a planted check is given with the outcome Planted and only then")
    share = outcome is JudgedOutcome.TEST_SHARE
    # Without `rounds` a task is a cell only when some arm has an attempt on it, so only such a task is named as left out.
    bases = {t["id"]: share_basis(t) for t in tasks
             if share and (rounds is not None or any(counted_attempts(t, label) for label in labels))}
    tasks = [t for t in tasks if not share or bases.get(t["id"]) is ShareBasis.COMPARABLE]
    every_cell ={label: {(t["id"], a.get("number", 0)): judged_as(t, a, outcome, planted) for t in tasks
                          for a in counted_attempts(t, label)} for label in labels}
    order = {t["id"]: i for i, t in enumerate(tasks)}
    by_id = {t["id"]: t for t in tasks}
    if rounds is None:
        cells = sorted({cell for label in labels for cell in every_cell[label]}, key=lambda c: (order[c[0]], c[1]))
    else:
        cells = [(t["id"], number) for t in tasks for number in range(1, rounds + 1)]
    in_cells = set(cells)
    counted = {label: {cell: a for cell, a in found.items() if cell in in_cells} for label, found in every_cell.items()}
    graded = {label: {cell: a for cell, a in found.items() if a["status"]["state"] == RunState.GRADED}
              for label, found in counted.items()}
    matched = [cell for cell in cells if all(cell in graded[label] for label in labels)]
    task_ids = list(dict.fromkeys(t for t, _ in cells))
    matched_tasks = list(dict.fromkeys(t for t, _ in matched))
    numbers = sorted({n for _, n in cells})

    arms = {}
    for label in labels:
        every = [a for t in tasks for a in t.get("attempts", []) if label_of(a) == label]
        graded_with_task = [(t, a) for t in tasks for a in counted_graded(t, label)]
        arms[label] = {
            "variant": sorted({a.get("variant", {}).get("name", "none") for a in every}),
            "model": sorted({a.get("model", "-") for a in every}),
            "effort_setting": sorted({a.get("effort", NOT_RECORDED) for a in every}),
            "claude_code_version": sorted({a.get("claude_code_version", NOT_RECORDED) for a in every}),
            "auth": sorted({a.get("auth", NOT_RECORDED) for a in every}),
            "provider": sorted({provider_of(a) for a in every}),
            "remote_flags": sorted({a.get("remote_flags", NOT_RECORDED) for a in every}),
            "shell": sorted({shell_of(a) for a in every}),
            "test_command_in_prompt": sorted({a.get("test_command_in_prompt", TestCommandInPrompt.NAMED) for a in every}),
            "environment": sorted({a.get("environment", Environment.PREPARED) for a in every}),
            "statement_kind": sorted({a.get("statement_kind", LEGACY_KIND) for a in every}),
            "stop_check": sorted({a.get("stop_check", StopCheck.NONE) for a in every}),
            "limits": sorted({limits_of(a) for a in every}),
            "gate_definition": sorted({gate_definition_of(a) for t, a in graded_with_task
                                       if gate.state_of(t, a) in (GateState.PASSED, GateState.FAILED)}),
            "gate_states": dict(sorted(Counter(gate.state_of(t, a) for t, a in graded_with_task).items())),
            "planted_results": None if planted is None else dict(sorted(Counter(
                planted_result(a, planted) or NO_PLANTED_RESULT for _, a in graded_with_task).items())),
            "own_tests_states": None if outcome is not JudgedOutcome.OWN_TESTS else dict(sorted(Counter(
                own_tests_state(a) for _, a in graded_with_task).items())),
            "matched": _arm_cells({cell: graded[label][cell] for cell in matched}),
            "matched_by_authorship": authorship.split([(by_id[cell[0]], _passed(graded[label][cell])) for cell in matched]),
            "all_graded": _arm_cells(graded[label]),
            "every_attempt": effort(every),
            "errored_by_reason": errored_by_reason(every),
        }

    patterns = {task_id: {label: "".join(graded[label][(task_id, n)]["status"]["outcome"][0]
                                         if (task_id, n) in graded[label] else NOT_GRADED for n in numbers)
                          for label in labels} for task_id in task_ids}
    letters = {task_id: set("".join(by_label.values())) - {NOT_GRADED} for task_id, by_label in patterns.items()}
    passed = [arms[label]["matched"]["attempts_passed"] for label in labels]
    spreads = [arms[label]["matched"]["round_spread"] for label in labels if arms[label]["matched"]["round_spread"] is not None]
    per_task_matched = Counter(t for t, _ in matched)
    matched_set = set(matched)
    test_share = None
    if share:
        fixed = {t["id"]: fixed_tests_of(t) for t in tasks}
        values = {label: {cell: share_of(graded[label][cell], fixed[cell[0]]) for cell in matched} for label in labels}
        test_share = {
            "tasks_left_out": [{"task": i, "reason": b} for i, b in bases.items() if b is not ShareBasis.COMPARABLE],
            "fixed_tests": {task_id: len(fixed[task_id]) for task_id in matched_tasks},
            "per_arm": {label: _share_of_arm(values[label]) for label in labels},
            "against_first_arm": {label: _share_against(values[labels[0]], values[label], matched_tasks)
                                  for label in labels[1:]},
        }
    return {
        "arms": labels,
        "outcome": outcome,
        "planted_check": None if planted is None else {"name": planted.name, "file": planted.file,
                                                       "line_prefix": planted.line_prefix, "words": planted.words()},
        "test_share": test_share,
        "tasks": len(task_ids),
        "cells": len(cells),
        "matched_cells": len(matched),
        "matched_tasks": len(matched_tasks),
        "planned_rounds": rounds,
        "cells_without_attempt": {label: len(cells) - len(counted[label]) for label in labels},
        "attempts_outside_planned_rounds": {label: len(every_cell[label]) - len(counted[label]) for label in labels},
        "unmatched_cells": [{"task": t, "number": n,
                             "states": {label: _state(counted[label][(t, n)]) if (t, n) in counted[label] else MISSING
                                        for label in labels}}
                            for t, n in cells if (t, n) not in matched_set],
        "per_arm": arms,
        "told": told_on_matched(graded, matched, matched_tasks),
        "against_first_arm": {label: _against({c: graded[labels[0]][c] for c in matched},
                                              {c: graded[label][c] for c in matched}, matched_tasks)
                              for label in labels[1:]},
        "largest_gap_between_arms": max(passed) - min(passed),
        "largest_round_spread": max(spreads) if spreads else None,
        "tasks_always_passed": sum(1 for found in letters.values() if found == {"P"}),
        "tasks_always_failed": sum(1 for found in letters.values() if found == {"F"}),
        "tasks_varying": sum(1 for found in letters.values() if found == {"P", "F"}),
        "patterns": patterns,
        "differing_tasks": [t for t in task_ids if len(set(patterns[t].values())) > 1],
        "caution": caution(len(matched_tasks), list(per_task_matched.values())),
    }


GATE_OUTCOMES = (JudgedOutcome.GATE, JudgedOutcome.TESTS_AND_GATE)


def gates_mixed(c: dict) -> str:
    """For an outcome that reads the merge gate, the gate definitions per arm when the arms' results are of more than
    one; else an empty string. A baseline graded by an older gate against a fix arm graded by the current one gives a
    gap with the same agents (issue #232)."""
    found = {label: arm["gate_definition"] for label, arm in c["per_arm"].items()}
    if c["outcome"] not in GATE_OUTCOMES or len({d for definitions in found.values() for d in definitions}) <= 1:
        return ""
    return "; ".join(f"{label} {', '.join(d) or '-'}" for label, d in found.items())


def refused_before_attempts(task: dict, labels: list[str]) -> str:
    """The check that refused the task's stored rewrite, when no attempt under `labels` was told a rewrite at the task
    and none was queued before the refusal; else an empty string.

    It is judged by when the refusal was made, not by the template of now: an edit of the template after the run
    would otherwise decide which tasks the stored attempts are counted on (decision 154).
    """
    stored = task.get("ticket_rewrite") or {}
    attempts = [a for a in task.get("attempts", []) if label_of(a) in labels]
    if stored.get("state") != RewriteState.REFUSED or any(a.get("statement_kind") == StatementKind.TICKET_REWRITTEN
                                                           for a in attempts):
        return ""
    queued = [a["history"][0]["at"] for a in attempts if a.get("history")]
    return "" if "at" in stored and any(at < stored["at"] for at in queued) else stored["detail"]


def without_refused_rewrites(tasks: list[dict], labels: list[str]) -> tuple[list[dict], list[dict]]:
    """The tasks to compare, and the tasks left out of every arm by name: when an arm was told the ticket rewritten,
    each task whose rewrite was refused before any attempt at it. That arm never ran on it, and the refusal came first
    (decision 144), so leaving it out depends on no outcome."""
    told = any(a.get("statement_kind") == StatementKind.TICKET_REWRITTEN
               for t in tasks for a in t.get("attempts", []) if label_of(a) in labels)
    refused = {t["id"]: detail for t in tasks if told and (detail := refused_before_attempts(t, labels))}
    return ([t for t in tasks if t["id"] not in refused],
            [{"task": task_id, "detail": detail} for task_id, detail in refused.items()])


def refused_text(refused: list[dict]) -> str:
    return ", ".join(f"{r['task']} ({r['detail']})" for r in refused)


def compare(paths: RunPaths, labels: list[str], outcome: JudgedOutcome = JudgedOutcome.TESTS,
            planted: PlantedCheck | None = None) -> dict:
    """Reads the run and writes nothing."""
    tasks, source = load_tasks_with_source(paths)
    validated = [t for t in tasks if t["status"]["state"] == CandidateState.VALIDATED]
    compared, refused = without_refused_rewrites(validated, labels)
    result = comparison(compared, labels, outcome=outcome, planted=planted)
    return {**result, "rewrite_refused": refused, "stored_source": stored_source(source, compared, labels, outcome, planted)}


# The keys of a task file each outcome's numbers are read from.
OUTCOME_KEYS = {
    JudgedOutcome.TESTS: ["attempts[].status"],
    JudgedOutcome.GATE: ["attempts[].gate_check"],
    JudgedOutcome.TESTS_AND_GATE: ["attempts[].status", "attempts[].gate_check"],
    JudgedOutcome.PLANTED: ["attempts[].diff", "attempts[].prompt"],
    JudgedOutcome.TEST_SHARE: ["attempts[].status", "attempts[].grade_check.test_results", "validation.fixed_tests"],
    JudgedOutcome.OWN_TESTS: ["attempts[].own_tests"],
}


def stored_source(source: dict, tasks: list[dict], labels: list[str], outcome: JudgedOutcome,
                  planted: PlantedCheck | None) -> dict:
    """Which stored files and keys a comparison's numbers come from, so a write-up can name them."""
    out = {**source, "keys": OUTCOME_KEYS[outcome]}
    if planted:
        out["planted_check"] = planted.name
    if outcome is JudgedOutcome.TEST_SHARE:
        graded = [a for t in tasks for label in labels for a in counted_attempts(t, label)
                  if a["status"]["state"] == RunState.GRADED]
        out["fixed_tests_by_source"] = dict(sorted(Counter(
            t["validation"]["fixed_tests"].get("source", "-") for t in tasks if fixed_tests_of(t) is not None).items()))
        out["test_results"] = {"at_grade": sum(1 for a in graded if "test_results" in a.get("grade_check", {})
                                               and "rerun" not in a["grade_check"]),
                               "rerun_by_fixed_tests": sum(1 for a in graded if "rerun" in a.get("grade_check", {})),
                               "none": sum(1 for a in graded if "test_results" not in a.get("grade_check", {}))}
    return out


def source_text(s: dict) -> str:
    text = (f"stored data: {s['task_files']} task files in {s['tasks_dir']}, sha256 {s['task_files_sha256'][:16]}; "
            f"read from {', '.join(s['keys'])}")
    if not s["is_stored_run"]:
        text += f"; NOT the stored run {s['stored_run']}: a number from this copy holds only while the copy exists"
    if "planted_check" in s:
        text += f" and variants/{s['planted_check']}.planted.toml"
    if "fixed_tests_by_source" in s:
        r = s["test_results"]
        text += (f"; fixed tests recorded by {_reasons_text(s['fixed_tests_by_source'])}; per-test results of the "
                 f"counted attempts: at grade {r['at_grade']}, rerun by fixed-tests {r['rerun_by_fixed_tests']}, "
                 f"none {r['none']}")
    return text


OUTCOME_WORDS = {
    JudgedOutcome.TESTS: "the hidden tests pass",
    JudgedOutcome.GATE: "every check of the repo's merge gate that applies to the task passes; the hidden tests are not read",
    JudgedOutcome.TESTS_AND_GATE: "the hidden tests pass and every check of the repo's merge gate that applies to the task passes",
}


SHARE_WORDS = ("Per Graded attempt: of the hidden tests the human change fixes, which fail at the base commit and pass "
               "with the human change, the share it passed; a test that passed without the change is in neither count. "
               "0 when it passed none, as when the tests did not collect, pytest wrote no report, or the diff did not "
               "apply. The pass counts below are those of Tests; the TestShare figures follow them. A Graded attempt "
               f"graded before per-test results were recorded shows as {NO_SHARE_RESULT} and is in no count.")


def _outcome_text(c: dict) -> str:
    if c["outcome"] == JudgedOutcome.TEST_SHARE:
        return SHARE_WORDS
    if c["outcome"] == JudgedOutcome.PLANTED:
        return (f"An attempt passes when {c['planted_check']['words']}. A Graded attempt whose prompt gives no change "
                f"number shows as {NO_PLANTED_RESULT} and is in no count.")
    if c["outcome"] == JudgedOutcome.OWN_TESTS:
        return ("An attempt passes when its own tests, the test functions its diff adds or changes, pass with its "
                "whole change (`own-tests`); a diff that adds no test function fails. A Graded attempt whose own tests "
                f"were not run shows as {NO_OWN_TESTS_RESULT} and is in no count.")
    return (f"An attempt passes when {OUTCOME_WORDS[c['outcome']]}."
            + ("" if c["outcome"] == JudgedOutcome.TESTS else
               f" A Graded attempt with no gate result shows as {NO_GATE_RESULT} and is in no count."))


def _share_test_text(t: dict) -> str:
    if t["method"] == ShareTestMethod.EXACT:
        return f"exact over {t['label_assignments']} label assignments"
    return f"{t['shuffles']} shuffles drawn with seed {t['seed']}, of {t['label_assignments']:.3g} label assignments"


def _render_share(c: dict) -> list[str]:
    s, first = c["test_share"], c["arms"][0]
    lines = ["", "TestShare, matched cells: of the hidden tests the human change fixes (they fail without it and pass "
                 "with it), the share an attempt passes"]
    if s["tasks_left_out"]:
        lines.append("  tasks left out, with no fixed tests recorded or none fixed: "
                     + ", ".join(f"{x['task']} ({x['reason']})" for x in s["tasks_left_out"]))
    lines += [f"  {label}: mean {_num(a['mean'], '.4f')} over {a['attempts']} attempts; per round "
              + (" ".join(f"{_num(r['mean'], '.4f')}" for r in a["rounds"]) or "-") for label, a in s["per_arm"].items()]
    for label, a in s["against_first_arm"].items():
        t = a["permutation_test"]
        lines.append(f"  {label} against {first}: difference of means {a['mean_gap']:+.4f}, permutation test p = "
                     f"{t['p']:.4f} ({_share_test_text(t)})")
    lines.append("  The permutation test is two-sided and stratified by task: it shuffles the arm labels of the attempts "
                 "inside each task and asks how often the difference of the mean TestShare is at least this large.")
    lines.append("  per task, fixed tests, then the mean TestShare of the matched attempts: " + ", ".join(c["arms"]))
    lines += [f"    {task}: {s['fixed_tests'][task]:>4}  " + "  ".join(_num(a["per_task"][task], ".4f")
                                                              for a in s["per_arm"].values())
              for task in s["per_arm"][first]["per_task"]]
    return lines


def render_comparison(c: dict) -> str:
    first = c["arms"][0]
    lines = [
        f"compare {', '.join(c['arms'])} on {c['tasks']} tasks",
        f"outcome judged: {c['outcome']}. {_outcome_text(c)}",
        (f"cells (one task, one attempt number): {c['cells']}; matched (Graded in every arm): {c['matched_cells']}. "
         "Only the matched counts compare the arms on equal ground."),
    ]
    if c.get("stored_source"):
        lines.append(source_text(c["stored_source"]))
    if c.get("rewrite_refused"):
        lines.append(f"left out of every arm, their ticket rewrite was Refused: {refused_text(c['rewrite_refused'])}")
    told = c["told"]
    for label, mixed in told["tasks_mixed"].items():
        if mixed:
            lines.append(f"arm {label} was told more than one statement at {len(mixed)} tasks: {', '.join(mixed)}")
    if told["tasks_differing"]:
        lines.append(f"at {len(told['tasks_differing'])} tasks an arm was told another statement than another arm: "
                     f"{', '.join(told['tasks_differing'])}. Unless the arms differ in their statement kind on purpose, "
                     "they are not compared on equal ground there.")
    if told["tasks_not_recorded"]:
        lines.append(f"at {len(told['tasks_not_recorded'])} tasks a matched attempt is from before the statement it "
                     "was told was recorded (statement_sha256), so the statements are not compared there")
    if c["unmatched_cells"]:
        lines.append("not matched:")
        lines += [f"  {u['task']} #{u['number']}: " + ", ".join(f"{label} {state}" for label, state in u["states"].items())
                  for u in c["unmatched_cells"]]
    for label, arm in c["per_arm"].items():
        m, g, e = arm["matched"], arm["all_graded"], arm["every_attempt"]
        lines += [
            "",
            (f"arm {label} (variant {', '.join(arm['variant']) or '-'}, model {', '.join(arm['model']) or '-'}, effort {', '.join(arm['effort_setting']) or '-'}, "
             f"Claude Code {', '.join(arm['claude_code_version']) or '-'}, auth {', '.join(arm['auth']) or '-'}, provider {', '.join(arm['provider']) or '-'}, remote flags {', '.join(arm['remote_flags']) or '-'}, shell {', '.join(arm['shell']) or '-'}, test command in prompt {', '.join(arm['test_command_in_prompt']) or '-'}, "
             f"environment {', '.join(arm['environment']) or '-'}, statement {', '.join(arm['statement_kind']) or '-'}, "
             f"stop check {', '.join(arm['stop_check']) or '-'}, limits {'; '.join(arm['limits']) or '-'})"),
            (f"  attempts passed, matched:   {_share(m['attempts_passed'], m['graded_attempts'])}"
             f"   all graded: {_share(g['attempts_passed'], g['graded_attempts'])}"),
            (f"  tasks, matched:             passed at least once {m['tasks_passed_any_attempt']}/{m['tasks']}, "
             f"passed every attempt {m['tasks_passed_every_attempt']}, attempts disagree {m['tasks_disagreeing']}"),
            f"  passed per round, matched:  {_rounds_text(m)}",
            f"  matched, by authorship of the task: {authorship.split_text(arm['matched_by_authorship'])}",
            f"  mean per attempt, matched:  {_effort_text(m['effort'])}",
            f"  mean per attempt, every attempt ({e['attempts']}, Errored and replaced ones included): {_effort_text(e)}",
            f"  Errored, every attempt:     {_reasons_text(arm['errored_by_reason'])}",
            f"  merge gate, every Graded attempt: {_reasons_text(arm['gate_states'])}; graded by the gate "
            f"{', '.join(arm['gate_definition']) or '-'}",
            *([] if arm["planted_results"] is None else
              [f"  planted check, every Graded attempt: {_reasons_text(arm['planted_results'])}"]),
            *([] if arm["own_tests_states"] is None else
              [f"  own tests, every Graded attempt: {_reasons_text(arm['own_tests_states'])}"]),
            (f"  counted attempts that are a rerun of an Errored one: matched {m['counted_reruns']}, "
             f"all graded {g['counted_reruns']}"),
        ]
    if c["against_first_arm"]:
        lines += ["", f"against {first}, per task on matched cells:"]
        lines += [(f"  {label}: attempts passed {a['attempts_passed_gap']:+d}, permutation test p = "
                   f"{a['permutation_test_p']:.4f}; more passes in {a['tasks_more_passes']} tasks, fewer in "
                   f"{a['tasks_fewer_passes']}, same in {a['tasks_same_passes']}, sign test p = {a['sign_test_p']:.2f}; "
                   f"mean cost higher in {a['tasks_cost_higher']} tasks, lower in {a['tasks_cost_lower']} (an attempt of "
                   "unknown cost at what it is known to have cost)")
                  for label, a in c["against_first_arm"].items()]
        lines.append("  The permutation test is exact and two-sided: it shuffles the arm labels of the attempts inside each "
                     "task and asks how often the gap in attempts passed is at least this large. It uses every attempt.")
        lines.append("  The sign test is exact, paired and two-sided, over the tasks whose pass counts differ. "
                     "It counts a task once whatever happened inside it, so it is the weaker of the two.")
    if c["test_share"]:
        lines += _render_share(c)
    lines += ["", (f"matched attempts passed: the arms differ by at most {c['largest_gap_between_arms']}; "
                   f"the rounds of one arm differ by at most {_num(c['largest_round_spread'], 'd')}")]
    if c["largest_round_spread"] is not None and c["largest_gap_between_arms"] <= c["largest_round_spread"]:
        lines.append("The gap between arms is not larger than the spread between rounds of one arm, "
                     "so this run does not tell the arms apart.")
    lines.append(f"tasks with the same result in every graded attempt of every arm: {c['tasks_always_passed']} always passed, "
                 f"{c['tasks_always_failed']} always failed; {c['tasks_varying']} vary")
    lines.append(f"outcome pattern differs between arms in {len(c['differing_tasks'])} tasks "
                 f"(one letter per attempt number: P Pass, F Fail, {NOT_GRADED} not Graded):")
    lines += [f"  {t}: " + "  ".join(f"{label} {p}" for label, p in c["patterns"][t].items()) for t in c["differing_tasks"]]
    if c["caution"]:
        lines.append(c["caution"])
    return "\n".join(lines)
