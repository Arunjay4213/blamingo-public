"""`ci-would-pass`: for each Graded attempt of a label that fails the hidden tests, whether the repo's CI would have
passed its change, so the change CI passes and the team's tests fail can be counted (docs/DECISIONS.md, decision 193).

CI passes a change when the merge gate passes it and, in the repo's whole suite as `suite` runs it, no test fails that
did not fail at the base commit: every test that passed there still passes, and the agent's own new tests pass.
The suite at a base commit runs once; its record in `<run dir>/ci-base/<commit>.json` is reused by every attempt there.
"""

import hashlib
import json
import tempfile
import threading
from collections import Counter, defaultdict
from functools import partial
from pathlib import Path

from . import gate, git, proc
from .config import RepoConfig, load_repo_config, matches_any
from .images import ImageScope, base_date, ensure_image, image_key_at, prepared_recipe, write_dependency_files
from .report import counted_attempts
from .result import main_area
from .sandbox import INFRA_OUTCOMES, TestResult, results_of, run_tests, test_command
from .states import (CandidateState, CiFailReason, CiGate, CiNotMeasured, CiState, CiWouldPassResult, GateState,
                     ImageState, Outcome, RunState, TestReport, now)
from .store import RunPaths, load_tasks, read_json, record_end, save_task, write_json
from .suite import suite_folders
from .variants import patch_paths

BAD = {TestResult.FAILED, TestResult.ERROR}
BASE_DIR = "ci-base"
SHOWN = 5


def suite_args(cfg: RepoConfig, pytest_args: list[str]) -> list[str]:
    return [*pytest_args, *suite_folders(cfg)]


def definition_sha256(cfg: RepoConfig, pytest_args: list[str]) -> str:
    """Names the whole-suite run a record was made with: its command, the variables of its container, which hold the
    config's deselections (`PYTEST_ADDOPTS`), and the environment it runs in, the prepared image's recipe and the
    files written into the checkout, so a record made before either changed is not current (issue #275)."""
    definition = {"command": test_command(cfg, suite_args(cfg, pytest_args)), "env": cfg.env,
                  "prepared_image": prepared_recipe(cfg), "checkout_files": cfg.checkout_files}
    return hashlib.sha256(json.dumps(definition, sort_keys=True).encode()).hexdigest()[:16]


def failures(base: dict[str, TestResult], change: dict[str, TestResult]) -> dict:
    """The tests that fail or error with the change, split by how they ended at the base commit. One that failed there
    too is not the change's: a developer's checkout fails it as well."""
    failing = {test for test, result in change.items() if result in BAD}
    passed_at_base = {test for test, result in base.items() if result == TestResult.PASSED}
    failing_at_base = {test for test, result in base.items() if result in BAD}
    return {"regressed": sorted(failing & passed_at_base), "new_failing": sorted(failing - passed_at_base - failing_at_base),
            "failing_at_base_too": len(failing & failing_at_base)}


def decide(regressed: list[str], new_failing: list[str]) -> tuple[CiState, CiFailReason | None]:
    if regressed:
        return CiState.CI_WOULD_FAIL, CiFailReason.TESTS_REGRESSED
    if new_failing:
        return CiState.CI_WOULD_FAIL, CiFailReason.NEW_TESTS_FAIL
    return CiState.CI_WOULD_PASS, None


def file_of(test: str, exists) -> str | None:
    """The test file of a JUnit id, `<classname>::<name>`: pytest writes `tests/a/test_b.py::C::t` as classname
    `tests.a.test_b.C`, and a file that does not collect as classname `` and name `tests.a.test_b`. The longest dotted
    prefix that is a file of the checkout is the file."""
    classname, _, name = test.partition("::")
    parts = (classname or name.split("[", 1)[0]).split(".")
    for end in range(len(parts), 0, -1):
        path = "/".join(parts[:end]) + ".py"
        if exists(path):
            return path
    return None


def gate_of(cfg: RepoConfig, task: dict, attempt: dict) -> dict:
    """The attempt's stored gate result, and whether it was made with the gate the config has now."""
    if not cfg.gate:
        return {"state": CiGate.NO_GATE_IN_CONFIG}
    state = gate.state_of(task, attempt)
    record = attempt.get("gate_check", {})
    return {"state": {GateState.PASSED: CiGate.PASSED, GateState.FAILED: CiGate.FAILED}.get(state, CiGate.NO_RESULT),
            "gate_state": state, "definition_sha256": record.get("definition_sha256"),
            "current": record.get("definition_sha256") == gate.definition_sha256(cfg)}


def attempts_failing_hidden_tests(task: dict, label: str) -> list[dict]:
    return [a for a in counted_attempts(task, label)
            if a["status"]["state"] == RunState.GRADED and a["status"]["outcome"] == Outcome.FAIL]


def touched_judgment(cfg: RepoConfig, task: dict, attempt: dict) -> dict:
    """The first count's rule (experiments/green-but-wrong-2026-11/green.py), from the stored grade alone, for any Graded
    attempt: the gate, then the hidden test files in the team's version, where a test outside the task's fixed tests
    that fails counts as one that passed before. The agent's own tests in other files are not run there."""
    gate_part = gate_of(cfg, task, attempt)
    if gate_part["state"] is CiGate.FAILED:
        return {"state": CiState.CI_WOULD_FAIL, "reason": CiFailReason.GATE_FAILED, "failing": []}
    if gate_part["state"] is CiGate.NO_RESULT:
        return {"state": CiState.NOT_MEASURED, "reason": CiNotMeasured.NO_GATE_RESULT, "failing": []}
    if not attempt.get("grade_check"):
        return {"state": CiState.CI_WOULD_FAIL, "reason": CiFailReason.DIFF_DID_NOT_APPLY, "failing": []}
    results = results_of(attempt["grade_check"])
    if attempt["status"]["outcome"] == Outcome.PASS:
        # Every hidden test passed, so none outside the fixed tests failed, with or without per-test results.
        results = results or {}
    elif not results:
        return {"state": CiState.NOT_MEASURED, "reason": CiNotMeasured.NO_TEST_RESULTS, "failing": []}
    fixed = set((task.get("validation") or {}).get("fixed_tests", {}).get("tests", []))
    failing = sorted(test for test, result in results.items() if result in BAD and test not in fixed)
    state, reason = decide(failing, [])
    return {"state": state, "reason": reason, "failing": failing}


def touched_files_count(tasks: list[dict], label: str) -> dict:
    """Of every Graded attempt of the label, limited to the touched test files: how many CI would pass, and how many of
    those fail the hidden tests. An attempt with no answer is left out and named."""
    configs: dict[str, RepoConfig] = {}
    count, left_out = Counter(), []
    for task in tasks:
        cfg = configs.setdefault(task["repo"], load_repo_config(task["repo"])) if task.get("attempts") else None
        for attempt in counted_attempts(task, label):
            if attempt["status"]["state"] != RunState.GRADED:
                continue
            judged = touched_judgment(cfg, task, attempt)
            if judged["state"] is CiState.NOT_MEASURED:
                left_out.append({"task": task["id"], "attempt": attempt["number"], "reason": judged["reason"]})
                continue
            failed = attempt["status"]["outcome"] == Outcome.FAIL
            passes = judged["state"] is CiState.CI_WOULD_PASS
            count["judged"] += 1
            count["failed_team_tests"] += failed
            count["ci_would_pass"] += passes
            count["ci_would_pass_failed_team_tests"] += passes and failed
    return {**{k: count[k] for k in ("judged", "failed_team_tests", "ci_would_pass", "ci_would_pass_failed_team_tests")},
            "left_out": left_out}


def _ended(check: dict) -> bool:
    return check["outcome"] not in INFRA_OUTCOMES and check["test_report"] == TestReport.RECORDED


def _run_summary(check: dict) -> dict:
    return {k: check.get(k) for k in ("outcome", "run", "seconds", "counts", "test_report")}


def base_record(cfg: RepoConfig, paths: RunPaths, commit: str, tag: str, key: str, pytest_args: list[str]) -> dict:
    """The whole suite at the base commit with no change: the stored record when it was made with this definition and
    image key, else a run, stored only when it ended with a report, so one that did not end runs again next time."""
    file = paths.run_dir / BASE_DIR / f"{commit}.json"
    sha = definition_sha256(cfg, pytest_args)
    if file.exists():
        record = read_json(file)
        if record.get("definition_sha256") == sha and record.get("image_key") == key:
            return record
    checkout = paths.work / f"ci-base-{commit[:12]}"
    try:
        git.materialize(paths.mirror, commit, checkout, cfg.checkout_files)
        check = run_tests(cfg, tag, checkout, suite_args(cfg, pytest_args), cfg.test_timeout_seconds)
    finally:
        git.remove_checkout(checkout)
    record = {"at": now(), "definition_sha256": sha, "base_commit": commit, "image_key": key, "image": tag,
              "suite_args": suite_args(cfg, pytest_args), **_run_summary(check),
              "test_results": check.get("test_results", {})}
    if _ended(check):
        write_json(file, record)
    return record


def change_record(cfg: RepoConfig, paths: RunPaths, task: dict, attempt: dict, tag: str, base: dict,
                  gate_part: dict, pytest_args: list[str]) -> dict:
    """The whole suite on a fresh base checkout with the attempt's whole diff, its own tests included, as the pull
    request it would open, without the variant's paths, as the gate takes it. A test that fails and passes when its
    file runs again alone is `passed_on_rerun` and not counted, so a test that fails at random fails no change."""
    out = {"at": now(), "definition_sha256": definition_sha256(cfg, pytest_args), "gate": gate_part,
           "base": {"commit": task["base_commit"], "file": f"{BASE_DIR}/{task['base_commit']}.json",
                    "at": base["at"], "counts": base["counts"], "seconds": base["seconds"]}}
    checkout = paths.work / f"ci-{task['id']}-{attempt['id']}"
    try:
        git.materialize(paths.mirror, task["base_commit"], checkout, cfg.checkout_files)
        applied, message = git.apply_patch(checkout, attempt.get("diff", ""), exclude=gate.variant_paths(attempt))
        if not applied:
            return {**out, "state": CiState.CI_WOULD_FAIL, "reason": CiFailReason.DIFF_DID_NOT_APPLY, "detail": message}
        check = run_tests(cfg, tag, checkout, suite_args(cfg, pytest_args), cfg.test_timeout_seconds)
        out["change"] = _run_summary(check)
        if check["outcome"] in INFRA_OUTCOMES:
            return {**out, "state": CiState.NOT_MEASURED, "reason": CiNotMeasured.SUITE_DID_NOT_END,
                    "detail": f"the suite with the change: {check['run']}"}
        if check["test_report"] != TestReport.RECORDED:
            return {**out, "state": CiState.CI_WOULD_FAIL, "reason": CiFailReason.NO_TEST_REPORT,
                    "detail": check.get("log_tail", "")[-600:]}
        found = failures(base["test_results"], check["test_results"])
        passed_on_rerun: list[str] = []
        failing = found["regressed"] + found["new_failing"]
        if failing:
            files = sorted({f for test in failing if (f := file_of(test, lambda p: (checkout / p).is_file()))})
            rerun = run_tests(cfg, tag, checkout, [*pytest_args, *files], cfg.test_timeout_seconds) if files else None
            if rerun is not None:
                out["rerun"] = {"files": files, **_run_summary(rerun)}
                if _ended(rerun):
                    passed_on_rerun = sorted(t for t in failing if rerun["test_results"].get(t) == TestResult.PASSED)
        regressed = [t for t in found["regressed"] if t not in passed_on_rerun]
        new_failing = [t for t in found["new_failing"] if t not in passed_on_rerun]
        passed_at_base = {t for t, r in base["test_results"].items() if r == TestResult.PASSED}
        state, reason = decide(regressed, new_failing)
        return {**out, "state": state, **({"reason": reason} if reason else {}), "regressed": regressed,
                "new_failing": new_failing, "passed_on_rerun": passed_on_rerun,
                "failing_at_base_too": found["failing_at_base_too"],
                "not_run_with_change": len(passed_at_base - set(check["test_results"]))}
    finally:
        git.remove_checkout(checkout)


def _current(attempt: dict, sha: str) -> bool:
    """A record of this definition with an answer. A `NotMeasured` one is tried again."""
    record = attempt.get("ci_check", {})
    return record.get("definition_sha256") == sha and record.get("state") != CiState.NOT_MEASURED


def ci_would_pass_stored(cfg: RepoConfig, paths: RunPaths, label: str, pytest_args: list[str], scope: ImageScope,
                         jobs: int) -> CiWouldPassResult:
    """Each Graded attempt of the label that fails the hidden tests and has no current `ci_check` gets one.

    A gate fail needs no run. The rest are taken base commit by base commit, the bases image by image: an image is
    built once and released after its bases. A task is saved when the work at its base is done, so the same command
    again goes on where a stopped one ended. At a stop signal the suites in progress are killed (proc.STOP) and their
    bases are not saved. The end is recorded in run.json `ci_would_pass_commands`.
    """
    sha = definition_sha256(cfg, pytest_args)
    done = [0]
    try:
        _ci_would_pass_stored(cfg, paths, label, pytest_args, scope, jobs, sha, done)
        result = CiWouldPassResult.COMPLETED
    except KeyboardInterrupt:
        result = CiWouldPassResult.STOPPED_BY_USER
    print(f"ci-would-pass: {result}; {done[0]} base commits done", flush=True)
    record_end(paths, "ci_would_pass_commands", {"definition_sha256": sha, "label": label, "result": result,
                                                 "base_commits": done[0]})
    return result


def _ci_would_pass_stored(cfg: RepoConfig, paths: RunPaths, label: str, pytest_args: list[str], scope: ImageScope,
                          jobs: int, sha: str, done: list[int]) -> None:
    tasks = [t for t in load_tasks(paths) if t["status"]["state"] == CandidateState.VALIDATED
             and any(not _current(a, sha) for a in attempts_failing_hidden_tests(t, label))]
    by_base: dict[str, list[dict]] = defaultdict(list)
    for task in tasks:
        by_base[task["base_commit"]].append(task)
    by_image: dict[str, list[str]] = defaultdict(list)
    for commit in by_base:
        by_image[image_key_at(cfg, paths.mirror, commit)].append(commit)
    print(f"ci-would-pass {sha} ({' '.join(suite_args(cfg, pytest_args))}): {len(tasks)} tasks at {len(by_base)} base "
          f"commits in {len(by_image)} images need work; jobs {jobs}", flush=True)
    printing = threading.Lock()

    def record(attempt: dict, **fields) -> None:
        attempt["ci_check"] = {"at": now(), "definition_sha256": sha, **fields}

    def one_base(commit: str, key: str, tag: str | None, image_detail: str) -> None:
        pending = [(t, a) for t in by_base[commit] for a in attempts_failing_hidden_tests(t, label) if not _current(a, sha)]
        to_run = []
        for task, attempt in pending:
            gate_part = gate_of(cfg, task, attempt)
            if gate_part["state"] is CiGate.FAILED:
                record(attempt,gate=gate_part, state=CiState.CI_WOULD_FAIL, reason=CiFailReason.GATE_FAILED)
            elif gate_part["state"] is CiGate.NO_RESULT:
                record(attempt,gate=gate_part, state=CiState.NOT_MEASURED, reason=CiNotMeasured.NO_GATE_RESULT)
            elif tag is None:
                record(attempt,gate=gate_part, state=CiState.NOT_MEASURED, reason=CiNotMeasured.IMAGE_NOT_READY,
                       detail=image_detail)
            else:
                to_run.append((task, attempt, gate_part))
        base = base_record(cfg, paths, commit, tag, key, pytest_args) if to_run else None
        for task, attempt, gate_part in to_run:
            if not _ended(base):
                record(attempt,gate=gate_part, state=CiState.NOT_MEASURED,
                       reason=CiNotMeasured.BASE_SUITE_DID_NOT_END, detail=f"the suite at the base commit: {base['run']}")
            else:
                attempt["ci_check"] = change_record(cfg, paths, task, attempt, tag, base, gate_part, pytest_args)
        for task in by_base[commit]:
            save_task(paths, task)
        with printing:
            done[0] += 1
            ends = ", ".join(f"{t['id'].rsplit('-', 1)[-1]}#{a['number']} {a['ci_check']['state']}"
                             + (f"({a['ci_check']['reason']})" if a["ci_check"].get("reason") else "")
                             for t, a in pending)
            seconds = f"base {base['seconds']:.0f} s, " if base else ""
            print(f"{commit[:10]}: {seconds}{ends} | {done[0]}/{len(by_base)}", flush=True)

    for key, commits in by_image.items():
        with tempfile.TemporaryDirectory(prefix="blamingo-deps-") as tmp:
            write_dependency_files(cfg, paths.mirror, commits[0], Path(tmp))
            image = ensure_image(cfg, paths.images, Path(tmp), scope, base_date(paths.mirror, commits[0]))
        ready = image.state is ImageState.READY
        detail = "" if ready else f"image {image.tag} is {image.state}: {image.detail[-600:]}"
        proc.in_threads(jobs, partial(one_base, key=key, tag=image.tag if ready else None, image_detail=detail), commits)
        if ready:
            scope.release(image.tag)


def summary(cfg: RepoConfig, tasks: list[dict], label: str, pytest_args: list[str]) -> dict:
    """Per attempt that fails the hidden tests: the stored whole-suite record beside the touched-files rule, its area
    and whether its diff touches a test file; the counts per repo and per area; and the attempts where the two differ.
    Reads the tasks, runs nothing."""
    sha = definition_sha256(cfg, pytest_args)
    rows = []
    for task in tasks:
        for attempt in attempts_failing_hidden_tests(task, label):
            record = attempt.get("ci_check", {})
            whole = record if record.get("definition_sha256") == sha else {}
            touched = touched_judgment(cfg, task, attempt)
            rows.append({"task": task["id"], "attempt": attempt["number"], "area": main_area(task),
                         "whole_suite": whole.get("state", "NoRecord"), "whole_suite_reason": whole.get("reason"),
                         "touched_files": touched["state"], "touched_files_reason": touched["reason"],
                         "regressed": whole.get("regressed", []), "new_failing": whole.get("new_failing", []),
                         "passed_on_rerun": whole.get("passed_on_rerun", []),
                         "touched_failing": touched["failing"],
                         "gate_current": (whole.get("gate") or {}).get("current"),
                         "diff_touches_test_files": any(matches_any(p, cfg.test_globs)
                                                        for p in patch_paths(attempt.get("diff", "")))})
    areas: dict[str, Counter] = defaultdict(Counter)
    for row in rows:
        c = areas[row["area"]]
        c["failed_team_tests"] += 1
        c["whole_suite_measured"] += row["whole_suite"] in (CiState.CI_WOULD_PASS, CiState.CI_WOULD_FAIL)
        c["whole_suite_ci_would_pass"] += row["whole_suite"] == CiState.CI_WOULD_PASS
        c["touched_files_measured"] += row["touched_files"] in (CiState.CI_WOULD_PASS, CiState.CI_WOULD_FAIL)
        c["touched_files_ci_would_pass"] += row["touched_files"] == CiState.CI_WOULD_PASS
    total = sum(areas.values(), Counter())
    return {"label": label, "definition_sha256": sha, "suite_args": suite_args(cfg, pytest_args),
            "gate": [check.name for check in cfg.gate], "counts": {k: total[k] for k in sorted(total)},
            "whole_suite": dict(Counter(f"{r['whole_suite']}" + (f"({r['whole_suite_reason']})" if r["whole_suite_reason"] else "")
                                        for r in rows)),
            "touched_files": dict(Counter(f"{r['touched_files']}" + (f"({r['touched_files_reason']})" if r["touched_files_reason"] else "")
                                          for r in rows)),
            "gate_not_current": sum(1 for r in rows if r["gate_current"] is False),
            "areas": {area: dict(c) for area, c in sorted(areas.items())},
            "differ": [r for r in rows if r["whole_suite"] in (CiState.CI_WOULD_PASS, CiState.CI_WOULD_FAIL)
                       and r["touched_files"] in (CiState.CI_WOULD_PASS, CiState.CI_WOULD_FAIL)
                       and r["whole_suite"] != r["touched_files"]],
            "touched_files_all_graded": touched_files_count(tasks, label), "rows": rows}


def render(result: dict) -> str:
    c = result["counts"]
    lines = [f"ci-would-pass {result['definition_sha256']} ({' '.join(result['suite_args'])}), label {result['label']}, "
             f"gate {', '.join(result['gate']) or 'none in the config'}",
             f"attempts that fail the hidden tests: {c.get('failed_team_tests', 0)}",
             f"  whole suite: CI would pass {c.get('whole_suite_ci_would_pass', 0)} of {c.get('whole_suite_measured', 0)} "
             f"measured; {result['whole_suite']}",
             f"  touched test files: CI would pass {c.get('touched_files_ci_would_pass', 0)} of "
             f"{c.get('touched_files_measured', 0)} measured; {result['touched_files']}"]
    if result["gate_not_current"]:
        lines.append(f"  {result['gate_not_current']} judged on a stored gate result of another gate definition than "
                     "the config's now")
    t = result["touched_files_all_graded"]
    lines.append(f"touched test files, every Graded attempt: CI would pass {t['ci_would_pass']} of {t['judged']}, of "
                 f"those {t['ci_would_pass_failed_team_tests']} fail the hidden tests; left out {len(t['left_out'])}: "
                 + ", ".join(f"{x['task'].rsplit('-', 1)[-1]}#{x['attempt']} {x['reason']}" for x in t["left_out"]))
    lines.append("per area: failed the hidden tests, whole suite CI would pass / measured, touched files CI would pass / "
                 "measured")
    for area, a in result["areas"].items():
        lines.append(f"  {area}: {a.get('failed_team_tests', 0)}, {a.get('whole_suite_ci_would_pass', 0)}/{a.get('whole_suite_measured', 0)}, "
                     f"{a.get('touched_files_ci_would_pass', 0)}/{a.get('touched_files_measured', 0)}")
    if result["differ"]:
        lines.append("where the whole suite and the touched files differ:")
    for r in result["differ"]:
        names = r["regressed"] or r["new_failing"] or r["touched_failing"]
        lines.append(f"  {r['task'].rsplit('-', 1)[-1]}#{r['attempt']} ({r['area']}): whole suite {r['whole_suite']}"
                     + (f"({r['whole_suite_reason']})" if r["whole_suite_reason"] else "")
                     + f", touched files {r['touched_files']}; " + ", ".join(names[:SHOWN])
                     + (f" and {len(names) - SHOWN} more" if len(names) > SHOWN else ""))
    return "\n".join(lines)
