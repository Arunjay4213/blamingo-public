"""`suite`: the repo's whole test suite with no change, at the base commits of a seeded random sample of Validated tasks,
in the prepared image with the repo config's settings, as an agent's own whole-suite run gets it.

A config's claim that the whole suite is clean at the base was measured at one base (tox: task 4449), and an agent at
another base met failures that were not of its change (audit of 2026-11-19, part 4, item 4). A test that fails here at
a base is the setup's until shown otherwise, and the claim holds only for the bases this measured.
"""

import random
from collections import Counter

from . import git
from .config import RepoConfig
from .images import ImageScope, base_date, ensure_image, image_key_at
from .sandbox import TestResult, run_tests
from .states import CandidateState, ImageState, SuiteResult, TestReport, now
from .store import RunPaths, load_tasks, record_end, write_json

SAMPLE = 10
SEED = 20261119


def suite_folders(cfg: RepoConfig) -> list[str]:
    """The folders the config's test globs name, the whole suite a developer runs."""
    return sorted({glob.split("*", 1)[0].rstrip("/") for glob in cfg.test_globs if glob.split("*", 1)[0].rstrip("/")})


def sample(tasks: list[dict], size: int, seed: int) -> list[dict]:
    validated = sorted((t for t in tasks if t["status"]["state"] == CandidateState.VALIDATED), key=lambda t: t["id"])
    return random.Random(seed).sample(validated, min(size, len(validated)))


def measure(cfg: RepoConfig, paths: RunPaths, size: int, seed: int, pytest_args: list[str],
            scope: ImageScope) -> tuple[SuiteResult, dict | None]:
    """Runs the whole suite at each sampled base and writes `<run dir>/suite.json`: per base the counts and the tests
    that did not pass, and per such test the bases it failed at. At a stop signal the suite in progress is killed
    (proc.STOP) and no suite.json is written. The end is recorded in run.json `suite_commands`."""
    bases: list[dict] = []
    try:
        record = _measure(cfg, paths, size, seed, pytest_args, scope, bases)
        result = SuiteResult.COMPLETED
    except KeyboardInterrupt:
        record, result = None, SuiteResult.STOPPED_BY_USER
    print(f"suite: {result}; {len(bases)} bases done", flush=True)
    record_end(paths, "suite_commands", {"seed": seed, "sample": size, "pytest_args": pytest_args, "result": result,
                                         "bases": len(bases)})
    return result, record


def _measure(cfg: RepoConfig, paths: RunPaths, size: int, seed: int, pytest_args: list[str], scope: ImageScope,
             bases: list[dict]) -> dict:
    chosen = sample(load_tasks(paths), size, seed)
    by_image: dict[str, list[dict]] = {}
    for task in chosen:
        by_image.setdefault(image_key_at(cfg, paths.mirror, task["base_commit"]), []).append(task)
    for group in by_image.values():
        tag = None
        for task in group:
            checkout = paths.work / f"suite-{task['id']}"
            try:
                git.materialize(paths.mirror, task["base_commit"], checkout, cfg.checkout_files)
                image = ensure_image(cfg, paths.images, checkout, scope, base_date(paths.mirror, task["base_commit"]))
                if image.state is not ImageState.READY:
                    bases.append({"task": task["id"], "base_commit": task["base_commit"], "image": image.state})
                    continue
                tag = image.tag
                check = run_tests(cfg, image.tag, checkout, [*pytest_args, *suite_folders(cfg)], cfg.test_timeout_seconds)
            finally:
                git.remove_checkout(checkout)
            not_passed = sorted(test for test, result in check.get("test_results", {}).items()
                                if result in (TestResult.FAILED, TestResult.ERROR))
            bases.append({"task": task["id"], "base_commit": task["base_commit"], "outcome": check["outcome"],
                          "run": check["run"], "seconds": check["seconds"], "counts": check["counts"],
                          "test_report": check["test_report"], "not_passed": not_passed})
            print(f"{task['id']} {task['base_commit'][:10]}: {check['counts']} in {check['seconds']:.0f} s; "
                  f"{len(not_passed)} did not pass", flush=True)
        if tag:
            scope.release(tag)
    failing = Counter(test for base in bases for test in base.get("not_passed", []))
    record = {"at": now(), "seed": seed, "sample": size, "validated_tasks": sum(
        1 for t in load_tasks(paths) if t["status"]["state"] == CandidateState.VALIDATED),
              "folders": suite_folders(cfg), "pytest_args": pytest_args, "bases": bases,
              "bases_clean": sum(1 for base in bases if "not_passed" in base and not base["not_passed"]
                                 and base["test_report"] is TestReport.RECORDED),
              "tests_not_passed": [{"test": test, "bases": n} for test, n in failing.most_common()]}
    write_json(paths.run_dir / "suite.json", record)
    return record


def render(record: dict) -> str:
    lines = [f"whole suite ({' '.join(record['folders'])}) at {len(record['bases'])} bases of "
             f"{record['validated_tasks']} Validated tasks, seed {record['seed']}: {record['bases_clean']} clean"]
    lines += [f"  {b['task']}: {b.get('counts', b.get('image'))}, {len(b.get('not_passed', []))} did not pass"
              for b in record["bases"]]
    if record["tests_not_passed"]:
        lines.append("tests that did not pass, with the number of bases:")
        lines += [f"  {t['bases']:3d}  {t['test']}" for t in record["tests_not_passed"]]
    return "\n".join(lines)
