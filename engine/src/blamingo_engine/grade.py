from dataclasses import dataclass

from . import gate, git
from .config import RepoConfig
from .images import ImageScope, base_date, ensure_image
from .sandbox import TestOutcome, TestResult, results_of, run_tests
from .states import HIDDEN_KINDS, ErrorReason, FixedTestsSource, ImageState, Outcome
from .store import RunPaths

INFRA_ERRORS = {
    TestOutcome.TIMED_OUT: ErrorReason.GRADE_TIMED_OUT,
    TestOutcome.OUT_OF_MEMORY: ErrorReason.GRADE_OUT_OF_MEMORY,
    TestOutcome.DOCKER_ERROR: ErrorReason.GRADE_DOCKER_ERROR,
}


class GradeInfraError(Exception):
    def __init__(self, reason: ErrorReason, detail: str, check: dict | None = None):
        super().__init__(detail)
        self.reason = reason
        self.detail = detail
        self.check = check or {}


def gold_passed_count(task: dict) -> int | None:
    """How many hidden tests passed with the human fix in Validate, or None for a task validated before the counts
    were stored."""
    gold = [c for c in task.get("validation", {}).get("checks", []) if c["name"].startswith("GOLD")]
    return gold[-1].get("counts", {}).get("passed") if gold else None


def _passed(check: dict) -> set[str]:
    return {t for t, r in results_of(check).items() if r == TestResult.PASSED}


def fixed_tests(base: list[dict], red: list[dict], gold: list[dict], source: FixedTestsSource) -> dict | None:
    """The tests the human change fixes: passed in every GOLD run, and failed at the base commit.

    A test a RED run ran failed at the base commit when it passed in no RED run. A test no RED run ran is in a file
    that cannot be collected at the base commit, as one that imports a name the fix adds. It failed there unless the
    BASE run, the test files as they were at the base commit, passed a test of the same id: that test was already
    there and passing, and it is counted as old even if the test patch changed it.
    `base` is empty when every hidden test file is new. A run whose pytest wrote no report ran no test. None when a
    run's results are not recorded, as a check stored before they were.
    """
    if not red or not gold or any(results_of(c) is None for c in base + red + gold):
        return None
    ran_red = {t for c in red for t in results_of(c)}
    passed_red = set().union(*map(_passed, red))
    passed_gold = set.intersection(*map(_passed, gold))
    passed_base = set().union(*map(_passed, base))
    old_by_base = {t for t in passed_gold - ran_red if t in passed_base}
    return {"source": source, "tests": sorted(passed_gold - passed_red - old_by_base), "gold_passed": len(passed_gold),
            "red_passed": len(passed_red & passed_gold), "old_by_base": len(old_by_base), "base_runs": len(base),
            "red_runs": len(red), "gold_runs": len(gold)}


def fixed_tests_of(task: dict) -> list[str] | None:
    """The tests the human change fixes, as Validate or `fixed-tests` recorded them, or None."""
    record = task.get("validation", {}).get("fixed_tests")
    return record["tests"] if record else None


@dataclass(frozen=True)
class GradeResult:
    outcome: Outcome
    detail: str
    check: dict
    # The merge gate of the same diff, a second outcome that never changes the first: the `gate_check` of an attempt.
    # None when the task has no gate record for the gate the repo config has now.
    gate_check: dict | None


def grade_diff(cfg: RepoConfig, paths: RunPaths, task: dict, diff: str, label: str, scope: ImageScope,
               variant_paths: list[str] | None = None) -> GradeResult:
    """Fresh base checkout, then the diff, then the hidden tests, then the GOLD test command in a container.
    Then, in checkouts of their own, the checks of the repo's merge gate that apply to the task.

    The checkout never has the variant the agent saw: the diff is taken against the variant, so its edits to the
    variant's paths are dropped, and a variant alone can never make a task pass.

    Raises only for our own failures, and for a container that timed out or ran out of memory, which is recorded as
    what it is and never as a Fail.
    """
    checkout = paths.work / f"grade-{task['id']}-{label}"
    variant_paths = variant_paths or []

    def graded(outcome: Outcome, detail: str, check: dict) -> GradeResult:
        gate_check = (gate.grade(cfg, paths, task, diff, label, image.tag, variant_paths, scope)
                      if gate.is_current(cfg, task) else None)
        return GradeResult(outcome, detail, check, gate_check)

    try:
        git.materialize(paths.mirror, task["base_commit"], checkout, cfg.checkout_files)
        image = ensure_image(cfg, paths.images, checkout, scope, base_date(paths.mirror, task["base_commit"]))
        if image.state is not ImageState.READY:
            raise GradeInfraError(ErrorReason.GRADE_ENV_FAILED, f"image {image.state}: {image.detail[-800:]}")
        # The hidden tests always win: the diff's edits to any file the test patch touches are dropped.
        test_paths = [c["path"] for c in task["changes"] if c["kind"] in HIDDEN_KINDS]
        applied, message = git.apply_patch(checkout, diff, exclude=test_paths + variant_paths)
        if not applied:
            return graded(Outcome.FAIL, f"diff did not apply: {message}", {})
        touched = git.changed_paths(checkout, variant_paths)
        if touched:
            raise GradeInfraError(ErrorReason.GRADE_SETUP_FAILED, f"variant paths changed in the graded checkout: {touched}")
        applied, message = git.apply_patch(checkout, task["test_patch"])
        if not applied:
            raise GradeInfraError(ErrorReason.GRADE_SETUP_FAILED, f"test patch did not apply on top of the diff: {message}")
        check = {"image": image.tag, "image_id": image.image_id, "variant_paths_left_out": variant_paths,
                 **run_tests(cfg, image.tag, checkout, task["tests_to_run"], cfg.test_timeout_seconds)}
        if check["outcome"] in INFRA_ERRORS:
            raise GradeInfraError(INFRA_ERRORS[check["outcome"]], f"hidden tests {check['run']}", check)
        if check["outcome"] is TestOutcome.PASSED and not check["counts"].get("passed"):
            return graded(Outcome.FAIL, f"hidden tests ran no test: {check['counts'] or 'no pytest summary'}", check)
        # Exit 0 does not say every hidden test ran: a conftest.py or a pytest setting in the diff can deselect or skip
        # the ones that would fail. The human fix passed this many in Validate, so fewer is not a pass.
        gold_passed = gold_passed_count(task)
        check["gold_passed"] = gold_passed if gold_passed is not None else "NotStored"
        if check["outcome"] is TestOutcome.PASSED and gold_passed is not None and check["counts"]["passed"] < gold_passed:
            return graded(Outcome.FAIL, f"hidden tests exit 0 but only {check['counts']['passed']} passed, and "
                                             f"{gold_passed} pass with the human fix", check)
        if check["outcome"] is TestOutcome.PASSED:
            return graded(Outcome.PASS, "hidden tests pass", check)
        return graded(Outcome.FAIL, f"hidden tests {check['outcome']} (exit {check['run']['code']})", check)
    finally:
        git.remove_checkout(checkout)
