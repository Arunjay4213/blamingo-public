"""The result file (3.10): one run in the shape of `RunData` in `site/src/data/run.ts`, from measured data only.

A value the run did not measure is `{"kind": "Pending"}`, an empty list, or a hyphen where the type is plain text.
"""

import re
from collections import Counter

from . import git, planted
from .prove import is_planned, power_text
from .report import NOT_GRADED, PENDING, area_of, comparison, counted_attempts, label_of, measured, task_areas
from .states import (GRADE_OUTDATED, CandidateState, FixFiles, HeldOutSource, JudgedOutcome, Outcome, RunState, TaskOutcome,
                     TrustMapSet, Verdict)
from .store import RunPaths, load_tasks, read_json, write_json
from .variants import NONE, Variant, load_fix_variant

PENDING_MARK = "-"
PENDING_SCORE = {"passed": PENDING, "total": PENDING}
UNMEASURED = {"kind": "Unmeasured"}

# The labels and thresholds of docs/DECISIONS.md, decision 22. `mergeRuleFor` in site/src/data/run.ts and
# `merge_rule` in server/src/blamingo_server/render.py compute the same from a result file; keep the three in step.
AUTO_MERGE_FROM = 0.9
ONE_REVIEWER_FROM = 0.7
# An area with fewer held-out tasks than this has a count, no rate and no review rule of its own (decision 52).
# This is the only copy: the file says `TooFewTasks` with `needed`, and the site and the server show what it says.
MIN_TASKS_FOR_RULE = 5
AUTO_MERGE = "Agent can merge on its own"
ONE_REVIEWER = "A human approves each change"
NOT_READY = "Not ready for agents yet"
NOT_MEASURED = "Not measured, so not ready"


# How the summary names each outcome of a working-set task.
WORDS = {TaskOutcome.PASS: "Pass", TaskOutcome.FAIL: "Fail", TaskOutcome.NOT_RUN: "not run",
         TaskOutcome.NEVER_GRADED: "never graded (every attempt Errored)"}


class ResultRefused(Exception):
    """An input file is wrong, so writing a result file would put a wrong number in it."""


def merge_rule_label(passed: int, total: int) -> str:
    if total < MIN_TASKS_FOR_RULE:
        return NOT_MEASURED
    rate = passed / total
    if rate >= AUTO_MERGE_FROM:
        return AUTO_MERGE
    return ONE_REVIEWER if rate >= ONE_REVIEWER_FROM else NOT_READY


def main_area(task: dict) -> str:
    """The one area a task counts in: the area with most of its changed source files, the first by name on a tie.

    The site adds the trust map's rows up to the held-out total, so a task cannot count in two rows.
    """
    counts = Counter(area_of(c["path"]) for c in task["changes"] if c["kind"] == "source")
    return min(counts, key=lambda area: (-counts[area], area))


def task_outcome(task: dict, label: str) -> TaskOutcome:
    """Pass when every graded attempt under the label passed, Fail when one failed. With no graded attempt: NotRun when
    the task has no attempt under the label, or one whose grade is outdated, since `run-set` runs that cell again;
    NeverGraded when its attempts all ended Errored."""
    counted = counted_attempts(task, label)
    graded = [a for a in counted if a["status"]["state"] == RunState.GRADED]
    if not graded:
        if not counted or any(a["status"]["state"] == GRADE_OUTDATED for a in counted):
            return TaskOutcome.NOT_RUN
        return TaskOutcome.NEVER_GRADED
    return TaskOutcome.PASS if all(a["status"]["outcome"] == Outcome.PASS for a in graded) else TaskOutcome.FAIL


def never_graded(task: dict, label: str) -> dict:
    """A task that ran under the label and has no result, with how each of its attempts ended."""
    return {"task": task["id"], "attempts": [a["status"].get("reason", a["status"]["state"])
                                             for a in task.get("attempts", []) if label_of(a) == label]}


def matched_results(c: dict, label: str) -> dict[str, tuple[int, int]]:
    """Per task, (attempts passed, attempts) of one arm on the cells Graded in every arm of the comparison."""
    out = {}
    for task_id, by_label in c["patterns"].items():
        matched = [i for i in range(len(by_label[label])) if all(p[i] != NOT_GRADED for p in by_label.values())]
        if matched:
            out[task_id] = (sum(1 for i in matched if by_label[label][i] == "P"), len(matched))
    return out


def graded_results(tasks: list[dict], label: str) -> dict[str, tuple[int, int]]:
    """Per task with a Graded attempt under the label, (attempts passed, attempts Graded). One arm, so every Graded
    attempt is a matched cell."""
    out = {}
    for task in tasks:
        graded = [a for a in counted_attempts(task, label) if a["status"]["state"] == RunState.GRADED]
        if graded:
            out[task["id"]] = (sum(1 for a in graded if a["status"]["outcome"] == Outcome.PASS), len(graded))
    return out


def area_counts(results: dict[str, tuple[int, int]], task_ids: list[str]) -> dict:
    got = [results[t] for t in task_ids if t in results]
    return {"tasks": len(got), "tasks_passed_every_attempt": sum(1 for p, g in got if p == g),
            "attempts": sum(g for _, g in got), "attempts_passed": sum(p for p, _ in got)}


def _measurement(counts: dict) -> dict:
    passed, total = counts["tasks_passed_every_attempt"], counts["tasks"]
    if not total:
        return UNMEASURED
    if total < MIN_TASKS_FOR_RULE:
        return {"kind": "TooFewTasks", "passed": passed, "total": total, "needed": MIN_TASKS_FOR_RULE}
    return {"kind": "Measured", "passed": passed, "total": total}


def has_count(measurement: dict) -> bool:
    return measurement["kind"] in ("Measured", "TooFewTasks")


def _score(measurement: dict) -> dict:
    if not has_count(measurement):
        return PENDING_SCORE
    return {"passed": measured(measurement["passed"]), "total": measured(measurement["total"])}


def added_lines(variant: Variant) -> list[dict]:
    """`RunData.fix.files`: per file of the patch, the lines it adds."""
    files = []
    for section in re.split(r"^(?=diff --git )", variant.patch, flags=re.MULTILINE):
        header = re.match(r"diff --git a/\S+ b/(\S+)\n", section)
        # Read from the hunks: an added line whose text starts with `++` is `+++` in the patch, as the header is.
        added = planted.added_lines(section, header[1]) if header else []
        if added:
            files.append({"path": header[1], "added": added})
    return files


def newest_base_commit(tasks: list[dict]) -> str:
    return max((t for t in tasks if "base_commit" in t), key=lambda t: t["pr"]["merged_at"])["base_commit"]


def whole_files(paths: RunPaths, variant: Variant, commit: str) -> list[dict] | None:
    """The variant's files as they are after the patch at `commit`, or None when the patch does not apply there."""
    checkout = paths.work / "fix-files"
    try:
        git.materialize(paths.mirror, commit, checkout, {}, variant.patch, variant.removes)
        return [{"path": p, "content": (checkout / p).read_text()} for p in variant.paths if (checkout / p).is_file()]
    except git.OverlayDidNotApply:
        return None
    finally:
        git.remove_checkout(checkout)


def clusters_from(causes: dict, failed: list[str], outdated: list[str]) -> tuple[list[dict], list[dict]]:
    """`RunData.clusters` from causes.json, and the listed tasks left out of their groups. The count of a group is the
    number of failed working-set tasks it lists.

    `outdated` are the working-set tasks whose only grades are outdated (`GradeOutdated`). causes.json was made while
    those grades counted, so such a task is left out of its group and named, and a group left with no task is dropped;
    when `run-set` has graded it again, it is Fail and listed, or not Fail and refused until `cluster` runs again."""
    listed = Counter(t for c in causes["clusters"] for t in c["tasks"])
    problems = ([f"{t} is listed {n} times" for t, n in listed.items() if n > 1]
                + [f"{t} is not a failed working-set task" for t in listed if t not in failed and t not in outdated]
                + [f"failed working-set task {t} is in no group" for t in failed if t not in listed])
    for i, c in enumerate(causes["clusters"]):
        cause = c["cause"]
        named = (cause.get("kind") == "Named" and isinstance(cause.get("text"), str) and isinstance(cause.get("short"), list)
                 and len(cause["short"]) == 2 and all(isinstance(s, str) for s in cause["short"]))
        if not named and cause != {"kind": "Unnamed"}:
            problems.append(f"clusters[{i}].cause must be Unnamed, or Named with text and two short lines")
    if problems:
        raise ResultRefused("causes.json: " + "; ".join(problems))
    clusters = [{"area": c["area"], "failures": measured(len(kept)), "cause": c["cause"]} for c in causes["clusters"]
                if (kept := [t for t in c["tasks"] if t not in outdated])]
    left_out = [{"task": t, "area": c["area"], "reason": GRADE_OUTDATED}
                for c in causes["clusters"] for t in c["tasks"] if t in outdated]
    return clusters, left_out


def clusters_by_area(by_id: dict[str, dict], failed: list[str]) -> list[dict]:
    """Without causes.json the failed working-set tasks are grouped by area only, and no group has a named cause."""
    counts = Counter(main_area(by_id[t]) for t in failed)
    return [{"area": area, "failures": measured(n), "cause": {"kind": "Unnamed"}}
            for area, n in sorted(counts.items(), key=lambda item: (-item[1], item[0]))]


def site_checks(data: dict, not_compared: dict, left_out_by_plan: dict) -> list[dict]:
    """The build-time relations of site/src/data/run.ts, on this file. Keep in step with that block.

    The site refuses to build on a Measured file that breaks one, so a broken one is printed here first.
    `not_compared` is the held-out tasks with no matched attempt, as the site reads them from result-detail.json, and
    `left_out_by_plan` those the proof's plan left out, both as stats.
    """
    def value(stat: dict) -> int | None:
        return stat.get("value")

    def totals(state: str) -> dict:
        rows = [row["measurements"][state] for row in data["trustMap"]]
        if any(m["kind"] == "Pending" for m in rows):
            return PENDING_SCORE
        got = [m for m in rows if has_count(m)]
        return {"passed": measured(sum(m["passed"] for m in got)), "total": measured(sum(m["total"] for m in got))}

    def area_row(state: str) -> list[dict]:
        row = next((r["measurements"][state] for r in data["trustMap"] if r["area"] == data["prove"]["area"]["name"]), PENDING)
        return [measured(row["passed"]), measured(row["total"])] if has_count(row) else [PENDING, PENDING]

    outcomes = data["outcomes"]
    known = "Pending" not in outcomes
    ran = measured(len(outcomes)) if known else PENDING
    failed = measured(outcomes.count("Fail")) if known else PENDING
    mine, prove = data["mine"], data["prove"]
    relations = [
        ("tasks run + held out = kept", [ran, mine["heldOut"], mine["kept"]], lambda v: v[0] + v[1] == v[2]),
        ("cluster failures add up to failed outcomes", [failed, *(c["failures"] for c in data["clusters"])],
         lambda v: sum(v[1:]) == v[0]),
        ("trust map before = prove before", [totals("BeforeFix")["passed"], prove["heldOut"]["before"]["passed"]],
         lambda v: v[0] == v[1]),
        ("trust map after = prove after", [totals("AfterFix")["passed"], prove["heldOut"]["after"]["passed"]],
         lambda v: v[0] == v[1]),
        ("prove area before = its trust map row",
         [*area_row("BeforeFix"), prove["area"]["before"]["passed"], prove["area"]["before"]["total"]],
         lambda v: v[0] == v[2] and v[1] == v[3]),
        ("prove area after = its trust map row",
         [*area_row("AfterFix"), prove["area"]["after"]["passed"], prove["area"]["after"]["total"]],
         lambda v: v[0] == v[2] and v[1] == v[3]),
        # A proof may compare fewer tasks than the held-out set holds: the compared and the not compared are the set.
        ("prove before total + tasks not compared = held-out set",
         [prove["heldOut"]["before"]["total"], not_compared, mine["heldOut"]], lambda v: v[0] + v[1] == v[2]),
        ("prove after total = prove before total",
         [prove["heldOut"]["before"]["total"], prove["heldOut"]["after"]["total"]], lambda v: v[0] == v[1]),
        ("trust map before total + tasks not compared = held-out set",
         [totals("BeforeFix")["total"], not_compared, mine["heldOut"]], lambda v: v[0] + v[1] == v[2]),
        ("trust map after total + tasks not compared = held-out set",
         [totals("AfterFix")["total"], not_compared, mine["heldOut"]], lambda v: v[0] + v[1] == v[2]),
        ("tasks left out by the plan <= tasks not compared", [left_out_by_plan, not_compared], lambda v: v[0] <= v[1]),
    ]
    checks = []
    for name, stats, holds in relations:
        values = [value(s) for s in stats]
        state = "NotAllMeasured" if None in values else "Holds" if holds(values) else "Fails"
        checks.append({"name": name, "state": state, "values": values})
    return checks


def result(paths: RunPaths, working_label: str, heldout_label: str | None,
           trust_map_set: TrustMapSet = TrustMapSet.HELD_OUT) -> dict:
    """Write result.json (in the run directory and as the repo's latest), result-detail.json and fix.json.

    With `TrustMapSet.WORKING_SET` the trust map counts the working-set tasks under the working label, for a run that
    has no held-out arm. Every held-out value then stays Pending, so no working-set count is shown as a held-out one.
    """
    run = read_json(paths.run_file)
    tasks = load_tasks(paths)
    by_id = {t["id"]: t for t in tasks}
    validated = [t for t in tasks if t["status"]["state"] == CandidateState.VALIDATED]
    split = run.get("split", {"working": [], "held_out": []})
    working = [by_id[t] for t in split["working"] if by_id[t]["status"]["state"] == CandidateState.VALIDATED]
    held_out = [by_id[t] for t in split["held_out"] if by_id[t]["status"]["state"] == CandidateState.VALIDATED]
    pending: dict[str, str] = {}
    on_working = trust_map_set is TrustMapSet.WORKING_SET

    prove_file = paths.run_dir / "prove.json"
    proved = read_json(prove_file) if prove_file.exists() else None
    if proved and not is_planned(proved):
        # prove has written only the planned test here since issue #256; an older file may hold another judgment.
        raise ResultRefused(f"prove.json holds a judgment whose plan is {proved['plan']['kind']}, not one recorded before "
                            "both arms ran, so it is not the planned test; run prove again, which writes such a "
                            "judgment to prove-unplanned.json")
    if proved and heldout_label:
        raise ResultRefused("prove.json names the held-out arms; --heldout-label is only for a run without a verdict")
    if on_working and (proved or heldout_label):
        raise ResultRefused("a trust map of the working set is only for a run with no held-out arm: this run has "
                            + ("prove.json" if proved else "--heldout-label"))
    if on_working:
        source, c, baseline, fix = HeldOutSource.NOT_MEASURED, None, None, None
        pending["prove.heldOut.before, costPerTask.before"] = (
            "the trust map counts the working set, and no held-out arm was read")
    elif proved:
        source, c, baseline, fix = HeldOutSource.PROVED, proved["comparison"], proved["baseline"], proved["fix"]
    elif heldout_label:
        source, c, baseline, fix = HeldOutSource.BASELINE_ONLY, comparison(held_out, [heldout_label]), heldout_label, None
        if not c["cells"]:
            raise ResultRefused(f"no attempts on held-out tasks under {heldout_label}")
    else:
        source, c, baseline, fix = HeldOutSource.NOT_MEASURED, None, None, None
        pending["trustMap, prove.heldOut.before, costPerTask.before"] = (
            "no held-out arm: run prove, or run-set on the held-out set and pass --heldout-label")
    accepted = bool(proved) and proved["verdict"] == Verdict.ACCEPTED
    if not accepted:
        pending["every after value"] = (
            f"the verdict is {proved['verdict']} ({proved['reason']}), so the repo has no after state; "
            "the fix arm's measured figures are in prove.json and under arms in this file" if proved
            else "no fix was proved")

    outcomes = [task_outcome(by_id[t], working_label) for t in split["working"]]
    failed = [t for t, outcome in zip(split["working"], outcomes) if outcome is TaskOutcome.FAIL]
    ungraded = [never_graded(by_id[t], working_label) for t, outcome in zip(split["working"], outcomes)
                if outcome is TaskOutcome.NEVER_GRADED]
    outdated = [t for t, outcome in zip(split["working"], outcomes)
                if outcome is TaskOutcome.NOT_RUN and any(a["status"]["state"] == GRADE_OUTDATED
                                                          for a in counted_attempts(by_id[t], working_label))]
    causes_file = paths.run_dir / "causes.json"
    causes_left_out: list[dict] = []
    if causes_file.exists():
        clusters, causes_left_out = clusters_from(read_json(causes_file), failed, outdated)
    else:
        clusters = clusters_by_area(by_id, failed)
        pending["clusters[].cause"] = "no causes.json: failed working-set tasks are grouped by area, with no cause named"

    if on_working:
        trust_label, trust_tasks = working_label, working
        arms, results = [working_label], {working_label: graded_results(working, working_label)}
    else:
        trust_label, trust_tasks = baseline, held_out
        arms = [label for label in (baseline, fix) if label]
        results = {label: matched_results(c, label) for label in arms}
    by_area: dict[str, list[str]] = {}
    for task in trust_tasks:
        by_area.setdefault(main_area(task), []).append(task["id"])
    areas = sorted({area for t in tasks for area in task_areas(t)} | set(by_area))
    counts = {area: {label: area_counts(results[label], by_area.get(area, [])) for label in arms} for area in areas}

    def measurement(area: str, label: str | None, shown: bool) -> dict:
        return _measurement(counts[area][label]) if label and shown else PENDING

    rows = [{"area": area, "measurements": {"BeforeFix": measurement(area, trust_label, True),
                                            "AfterFix": measurement(area, fix, accepted)}} for area in areas]

    def order(row: dict) -> tuple:
        """Areas with a rate first, the highest first, then areas with a count and no rate, then the rest."""
        before = row["measurements"]["BeforeFix"]
        if before["kind"] == "Measured":
            return (0, -before["passed"] / before["total"], row["area"])
        return (1 if before["kind"] == "TooFewTasks" else 2, 0.0, row["area"])

    rows.sort(key=order)

    def held_out_score(state: str) -> dict:
        got = [row["measurements"][state] for row in rows]
        if on_working or not got or any(m["kind"] == "Pending" for m in got):
            return PENDING_SCORE
        return {"passed": measured(sum(m["passed"] for m in got if has_count(m))),
                "total": measured(sum(m["total"] for m in got if has_count(m)))}

    def cost(label: str | None, shown: bool) -> dict:
        mean = c["per_arm"][label]["matched"]["effort"]["cost_usd_mean"] if label and shown else None
        return measured(round(mean, 4)) if mean is not None else PENDING

    named_area = next((cl["area"] for cl in clusters if cl["cause"]["kind"] == "Named"), PENDING_MARK)
    no_row = {"BeforeFix": PENDING, "AfterFix": PENDING}
    named_row = no_row if on_working else next((row["measurements"] for row in rows if row["area"] == named_area), no_row)
    if named_area == PENDING_MARK:
        pending["prove.area"] = "no named cause, so no area to show the proof on"
    elif on_working:
        pending["prove.area"] = "the proof is on held-out tasks, and the trust map counts the working set"

    # A fix that is a statement kind or a stop check runs with no variant of its own, so it has no files to show.
    fix_variant = (load_fix_variant(paths.run_dir, proved["fix_variant"]["name"])
                   if proved and proved["fix_variant"]["name"] != NONE else None)
    if fix_variant and fix_variant.sha256 != proved["fix_variant"]["sha256"]:
        raise ResultRefused(f"the patch of variant {fix_variant.name} changed since the fix arm ran: its sha256 is "
                            f"{fix_variant.sha256}, the attempts recorded {proved['fix_variant']['sha256']}")
    pending["fix.number"] = "the pull request number exists only after the server opens the pull request"
    pending["prCheck"] = "the engine does not run the check on a pull request"
    pending["indexRows, causeLibrary"] = "one run of one repo measures neither the public index nor the cause library"
    if not fix_variant:
        pending["fix.files"] = "the fix proved is not a variant, so it has no files" if proved else "no fix was proved"

    # What a pass is in every held-out count: prove.json's outcome, which `prove --outcome` sets.
    held_out_outcome = proved.get("outcome", JudgedOutcome.TESTS) if proved else JudgedOutcome.TESTS
    data = {
        "mine": {"scanned": measured(run["mine"]["merged_prs"]), "kept": measured(len(validated)),
                 "heldOut": measured(len(split["held_out"])) if "split" in run else PENDING},
        "outcomes": outcomes,
        "costPerTask": {"before": cost(baseline, True), "after": cost(fix, accepted)},
        "clusters": clusters,
        "fix": {"number": PENDING, "files": added_lines(fix_variant) if fix_variant else []},
        "prove": {
            "heldOut": {"before": held_out_score("BeforeFix"), "after": held_out_score("AfterFix")},
            "area": {"name": named_area, "before": _score(named_row["BeforeFix"]), "after": _score(named_row["AfterFix"])},
        },
        "heldOutOutcome": held_out_outcome,
        "trustMap": rows,
        "prCheck": {"area": PENDING_MARK, "before": PENDING, "after": PENDING},
        "indexRows": [],
        "causeLibrary": {"causes": PENDING, "repositories": PENDING},
    }

    fix_file = paths.run_dir / "fix.json"
    fix_state, commit = FixFiles.NO_FIX_VARIANT, None
    if fix_variant:
        commit = newest_base_commit(tasks)
        files = whole_files(paths, fix_variant, commit)
        fix_state = FixFiles.WRITTEN if files is not None else FixFiles.DID_NOT_APPLY
    if fix_state is FixFiles.WRITTEN:
        write_json(fix_file, {"verdict": proved["verdict"], "reason": proved["reason"], "variant": proved["fix_variant"],
                              "base_commit": commit, "files": files})
    else:
        fix_file.unlink(missing_ok=True)

    measured_in = set(results[baseline]) if baseline else set()
    trust_attempts = [a for t in trust_tasks for a in counted_attempts(t, trust_label)] if trust_label else []
    detail = {
        "repo": run["repo"], "run_id": run["run_id"],
        "units": {
            "task outcome": "Pass when every graded attempt of the task under the label passed, Fail when one failed, "
                            "NeverGraded when the task has attempts and every one ended Errored, Pending with no attempt or with "
                            "no grade but outdated ones (GradeOutdated)",
            "trustMap passed and total": ("working-set tasks, each in one area (the area with most of its changed "
                                          "source files), counted on their attempts Graded under the working label"
                                          if on_working else
                                          "held-out tasks, each in one area (the area with most of its changed source "
                                          "files), counted on the attempts Graded in every arm")
                                         + f"; an area with fewer than {MIN_TASKS_FOR_RULE} such tasks is TooFewTasks "
                                           "and has no rate",
            "costPerTask": "mean measured cost in dollars of one attempt at a held-out task, on the same attempts, "
                           "to 4 decimal places",
        },
        "working_label": working_label,
        "trust_map": {"set": trust_map_set, "label": trust_label,
                      "models": sorted({a["model"] for a in trust_attempts if a.get("model")}),
                      "attempts_per_task": max((len(counted_attempts(t, trust_label)) for t in trust_tasks), default=0)
                      if trust_label else 0,
                      "last_attempt_at": max((a["history"][-1]["at"] for a in trust_attempts if a.get("history")),
                                             default=None)},
        "working_outcomes": {outcome: outcomes.count(outcome) for outcome in TaskOutcome},
        "never_graded": ungraded,
        "causes_left_out": causes_left_out,
        "held_out": {"source": source, "baseline": baseline, "fix": fix, "outcome": held_out_outcome,
                     "verdict": proved["verdict"] if proved else None, "reason": proved["reason"] if proved else None,
                     "power": proved["figures"]["power"] if proved else None,
                     "after_shown": accepted,
                     "tasks_without_a_matched_attempt": [t["id"] for t in held_out if t["id"] not in measured_in]},
        "areas": [{"area": row["area"],
                   "arms": {label: {**counts[row["area"]][label],
                                    "rule": merge_rule_label(counts[row["area"]][label]["tasks_passed_every_attempt"],
                                                             counts[row["area"]][label]["tasks"])} for label in arms}}
                  for row in rows],
        "fix_files": {"state": fix_state, "base_commit": commit},
        "pending": pending,
        "site_checks": site_checks(
            data, measured(len([t for t in held_out if t["id"] not in measured_in])) if baseline else PENDING,
            measured(len(proved["plan"]["left_out"]["tasks"]) if proved and proved["plan"]["left_out"] else 0)),
    }
    write_json(paths.run_dir / "result.json", data)
    write_json(paths.repo_dir / "result.json", data)
    write_json(paths.run_dir / "result-detail.json", detail)
    return {"data": data, "detail": detail}


def render(paths: RunPaths, out: dict) -> str:
    detail = out["detail"]
    held = detail["held_out"]
    lines = [
        f"{detail['repo']} run {detail['run_id']}: result file written",
        f"  {paths.repo_dir / 'result.json'}  (the repo's latest; a copy is in the run directory)",
        f"  {paths.run_dir / 'result-detail.json'}",
        f"  fix.json: {detail['fix_files']['state']}"
        + (f" at {detail['fix_files']['base_commit']}" if detail["fix_files"]["base_commit"] else ""),
        f"held-out source: {held['source']}"
        + (f", baseline {held['baseline']}" if held["baseline"] else "")
        + (f", fix {held['fix']}, verdict {held['verdict']} ({held['reason']}), power {power_text(held['power'])}"
           if held["fix"] else "")
        + f", outcome {held['outcome']}",
        f"working set under {detail['working_label']}: " + ", ".join(
            f"{count} {WORDS[outcome]}" for outcome, count in detail["working_outcomes"].items()),
        *(f"  never graded: {u['task']} ({', '.join(u['attempts'])})" for u in detail["never_graded"]),
        *(f"  left out of its causes.json group {u['area']}: {u['task']}, whose grades were made before the task was "
          f"validated again ({u['reason']}); run-set grades it again, and cluster again names its cause"
          for u in detail["causes_left_out"]),
        f"trust map ({'working-set' if detail['trust_map']['set'] == TrustMapSet.WORKING_SET else 'held-out'} tasks "
        "that passed every attempt, of tasks; then attempts passed, of attempts):",
    ]
    for area in detail["areas"]:
        cells = [f"{label} {a['tasks_passed_every_attempt']}/{a['tasks']} tasks, {a['attempts_passed']}/{a['attempts']} "
                 f"attempts, {a['rule']}" for label, a in area["arms"].items()]
        lines.append(f"  {area['area']:<24} " + ("; ".join(cells) or PENDING_MARK))
    if held["tasks_without_a_matched_attempt"]:
        lines.append("held-out tasks with no attempt Graded in every arm, so in no row: "
                     + ", ".join(held["tasks_without_a_matched_attempt"]))
    lines.append("not measured, so Pending, empty or a hyphen in the file:")
    lines += [f"  {field}: {why}" for field, why in detail["pending"].items()]
    lines.append("relations the site checks at build time:")
    lines += [f"  {check['state']:<15} {check['name']}" for check in detail["site_checks"]]
    return "\n".join(lines)
