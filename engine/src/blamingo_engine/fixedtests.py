"""Per-test results for a run stored before Validate and Grade recorded each test: which hidden tests the human change
fixes, and which of them each stored attempt passes. Containers only, no agent and no model."""

import tempfile
import threading
from collections import Counter
from functools import partial
from pathlib import Path

from . import gate, git, grade, proc, states
from .config import RepoConfig
from .images import ImageScope, base_date, ensure_image, image_key_at, image_tag, write_dependency_files
from .sandbox import TestOutcome, test_report_of
from .states import CandidateState, FixedTestsResult, FixedTestsSource, ImageState, RunState, TestReport, counted_graded
from .store import RunPaths, load_tasks, record_end, save_task
from .validate import PatchDidNotApply, run_check


def _needs_results(attempt: dict, labels: list[str]) -> bool:
    """An empty grade check is a diff that did not apply: such an attempt passed no test and there is nothing to run."""
    check = attempt.get("grade_check", {})
    return (attempt.get("label") in labels and attempt["status"]["state"] == RunState.GRADED and bool(check)
            and test_report_of(check) is TestReport.NOT_RECORDED)


def _fixed(cfg: RepoConfig, paths: RunPaths, task: dict, tag: str) -> str:
    """BASE, RED and GOLD once each with the task's stored patches, as Validate runs them. Recorded only when they end
    as Validate's runs did: BASE Passed, RED Failed, GOLD Passed."""
    test, gold = ("test", task["test_patch"]), ("gold", task["gold_patch"])
    existing = [f for f in task["tests_to_run"] if git.file_exists(paths.mirror, task["base_commit"], f)]
    try:
        base_runs = [run_check(cfg, paths, task, tag, "BASE-FIXED", existing, [])] if existing else []
        red_run = run_check(cfg, paths, task, tag, "RED-FIXED", task["tests_to_run"], [test])
        gold_run = run_check(cfg, paths, task, tag, "GOLD-FIXED", task["tests_to_run"], [test, gold])
    except PatchDidNotApply as e:
        return f"not recorded: {e}"
    ended = ([r["outcome"] for r in base_runs], red_run["outcome"], gold_run["outcome"])
    if ended != ([TestOutcome.PASSED] * len(base_runs), TestOutcome.FAILED, TestOutcome.PASSED):
        return f"not recorded: BASE, RED and GOLD ended {ended}, where Validate had Passed, Failed and Passed"
    record = grade.fixed_tests(base_runs, [red_run], [gold_run], FixedTestsSource.FIXED_TESTS_COMMAND)
    if record is None:
        return "not recorded: pytest wrote no report"
    task["validation"]["fixed_tests"] = {**record, "at": states.now(), "image": tag}
    return f"{len(record['tests'])} fixed tests"


def _rerun(cfg: RepoConfig, paths: RunPaths, task: dict, attempt: dict, scope: ImageScope) -> str:
    """The hidden tests again on the attempt's stored diff, as Grade ran them. Its stored outcome and counts stay;
    `test_report`, `test_results` when pytest wrote a report, and `rerun` are added to its grade check."""
    try:
        result = grade.grade_diff(cfg, paths, task, attempt.get("diff", ""), attempt["id"], scope, gate.variant_paths(attempt))
    except grade.GradeInfraError as e:
        return f"{attempt['id']} not run again: {e.reason}"
    if not result.check:
        return f"{attempt['id']} run again, and its diff did not apply"
    check = attempt["grade_check"]
    check["test_report"] = test_report_of(result.check)
    if "test_results" in result.check:
        check["test_results"] = result.check["test_results"]
    check["rerun"] = {"at": states.now(), "outcome": result.outcome, "counts": result.check.get("counts", {}),
                      "image_id": result.check.get("image_id")}
    counts, stored = result.check.get("counts", {}), check.get("counts", {})
    # A count stored before `subtests_passed` was read has no such key.
    same = (result.outcome == attempt["status"]["outcome"] and set(counts) - set(stored) <= {"subtests_passed"}
            and all(counts.get(k) == v for k, v in stored.items()))
    return "" if same else (f"{attempt['id']} run again: {result.outcome} {result.check.get('counts')}, stored "
                            f"{attempt['status']['outcome']} {check.get('counts')}")


def fixed_tests_stored(cfg: RepoConfig, paths: RunPaths, labels: list[str], scope: ImageScope,
                       jobs: int) -> FixedTestsResult:
    """Each Validated task without fixed tests gets them, and each Graded attempt under `labels` without per-test
    results gets them from its stored diff.

    Tasks are taken image by image; an image is built once and released after its tasks. A task is saved when its work
    is done, so the same command again goes on where a stopped one ended. At a stop signal the runs in progress are
    killed (proc.STOP) and their tasks are not saved.
    """
    done = [0]
    try:
        result = _fixed_tests_stored(cfg, paths, labels, scope, jobs, done)
    except KeyboardInterrupt:
        result = FixedTestsResult.STOPPED_BY_USER
    print(f"fixed-tests: {result}; {done[0]} tasks done", flush=True)
    record_end(paths, "fixed_tests_commands", {"labels": labels, "result": result, "tasks": done[0]})
    return result


def _fixed_tests_stored(cfg: RepoConfig, paths: RunPaths, labels: list[str], scope: ImageScope, jobs: int,
                        done: list[int]) -> FixedTestsResult:
    tasks = [t for t in load_tasks(paths) if t["status"]["state"] == CandidateState.VALIDATED]
    todo = [t for t in tasks if grade.fixed_tests_of(t) is None
            or any(_needs_results(a, labels) for a in t.get("attempts", []))]
    groups: dict[str, list[dict]] = {}
    for task in todo:
        groups.setdefault(image_key_at(cfg, paths.mirror, task["base_commit"]), []).append(task)
    print(f"fixed-tests: {len(todo)} of {len(tasks)} Validated tasks need work, in {len(groups)} images; jobs {jobs}",
          flush=True)
    printing = threading.Lock()

    def one(task: dict, tag: str) -> None:
        lines = []
        if grade.fixed_tests_of(task) is None:
            lines.append(_fixed(cfg, paths, task, tag))
        attempts = [a for a in task.get("attempts", []) if _needs_results(a, labels)]
        lines += [line for a in attempts if (line := _rerun(cfg, paths, task, a, scope))]
        save_task(paths, task)
        with printing:
            done[0] += 1
            print(f"{task['id']}: {len(attempts)} attempts run again; " + "; ".join(lines), flush=True)

    for key, group in groups.items():
        with tempfile.TemporaryDirectory(prefix="blamingo-deps-") as tmp:
            write_dependency_files(cfg, paths.mirror, group[0]["base_commit"], Path(tmp))
            image = ensure_image(cfg, paths.images, Path(tmp), scope, base_date(paths.mirror, group[0]["base_commit"]))
        if image.state is not ImageState.READY:
            print(f"{FixedTestsResult.STOPPED_BY_IMAGE}: image {image_tag(cfg, key)} is {image.state}: "
                  f"{image.detail[-600:]}", flush=True)
            return FixedTestsResult.STOPPED_BY_IMAGE
        proc.in_threads(jobs, partial(one, tag=image.tag), group)
        scope.release(image.tag)
    return FixedTestsResult.COMPLETED


def summary(tasks: list[dict], labels: list[str]) -> str:
    """Per Validated task, the tests the human change fixes and those that passed without it; per label, the Graded
    attempts with per-test results. Reads the tasks, runs nothing."""
    validated = [t for t in tasks if t["status"]["state"] == CandidateState.VALIDATED]
    lines = ["task: fixed tests, of the tests the human change passes (of those, passed in RED; not run in RED and "
             "passed in BASE)"]
    for task in validated:
        record = task.get("validation", {}).get("fixed_tests")
        number = task["id"].rsplit("-", 1)[-1]
        lines.append(f"  {number}: " + (f"{len(record['tests'])} of {record['gold_passed']} ({record['red_passed']}; "
                                         f"{record['old_by_base']}), {record['source']}" if record else "not recorded"))
    recorded = [t for t in validated if t.get("validation", {}).get("fixed_tests")]
    lines.append(f"{len(recorded)} of {len(validated)} Validated tasks have fixed tests")
    for label in labels:
        graded = [a for t in validated for a in counted_graded(t, label)]
        reports = Counter(test_report_of(a["grade_check"]) for a in graded if a.get("grade_check"))
        lines.append(f"label {label}: {reports[TestReport.RECORDED]} of {len(graded)} Graded attempts have per-test "
                     f"results and {reports[TestReport.NO_REPORT]} a run whose pytest wrote no report "
                     f"({sum(1 for a in graded if not a.get('grade_check'))} with a diff that did not apply need none)")
    return "\n".join(lines)
