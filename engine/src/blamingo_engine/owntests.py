"""`own-tests`: each Graded attempt's own tests, the test functions its diff adds or changes, run on its whole change as
Grade runs the hidden tests. Containers only, no agent and no model (issue #282, for #267's visible measure)."""

import ast
import re
import tempfile
import threading
from collections import Counter
from collections.abc import Callable
from functools import partial
from pathlib import Path

from . import git, proc, states
from .config import RepoConfig, is_test_module
from .gate import variant_paths
from .images import Image, ImageScope, base_date, ensure_image, image_key_at, image_tag, write_dependency_files
from .sandbox import INFRA_OUTCOMES, TestResult, results_of, run_tests, test_command
from .signals import Change, adds_test_function
from .states import CandidateState, ImageState, OwnTestsResult, OwnTestsState, RunState, counted_graded
from .store import RunPaths, load_tasks, record_end, save_task
from .variants import NONE, Variant, load_fix_variant, patch_sections, plus_path

HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def adds_no_test(cfg: RepoConfig, diff: str, left_out: list[str]) -> bool:
    """The diff adds no test function, by the `test-function` signal, without the variant's paths."""
    return not adds_test_function(cfg, Change([diff], left_out))


def changed_lines(section: str) -> tuple[set[int], set[int]]:
    """For one file's section of a patch: the lines it adds, by their number in the new file, and the points where it
    removes lines, each the number of the new file's line the removed ones followed."""
    added, removed_after, line, in_hunk = set(), set(), 0, False
    for text in section.split("\n"):
        if m := HUNK.match(text):
            line, in_hunk = int(m[1]) - 1, True
        elif not in_hunk:
            continue
        elif text.startswith("+"):
            line += 1
            added.add(line)
        elif text.startswith("-"):
            removed_after.add(line)
        elif text.startswith(" "):
            line += 1
    return added, removed_after


def _collected_class(node: ast.ClassDef) -> bool:
    """A class pytest collects tests from: `Test...` by its default `python_classes`, or a unittest case."""
    names = [b.attr if isinstance(b, ast.Attribute) else getattr(b, "id", "") for b in node.bases]
    return node.name.startswith("Test") or any(n.endswith("TestCase") for n in names)


def test_nodes(path: str, text: str) -> list[tuple[str, int, int]] | None:
    """Each test pytest's default rules collect from a module, as (node id, first line, last line), a decorator's lines
    included; None when the module does not parse."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return None
    nodes = []

    def walk(body: list[ast.stmt], prefix: str) -> None:
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
                start = min([node.lineno, *(d.lineno for d in node.decorator_list)])
                nodes.append((f"{prefix}::{node.name}", start, node.end_lineno))
            elif isinstance(node, ast.ClassDef) and _collected_class(node):
                walk(node.body, f"{prefix}::{node.name}")

    walk(tree.body, path)
    return nodes


def selected_tests(cfg: RepoConfig, diff: str, read: Callable[[str], str | None]) -> tuple[list[str], list[str]]:
    """The test files and the tests, by node id, that the diff adds or changes: in each module pytest is given
    (`runnable_test_globs`), every test whose lines hold a line the diff adds or a point where it removes lines.
    `read` gives a file's text after the change. A module that does not parse is selected whole, so its collection
    error fails it."""
    files, tests = [], []
    for section in patch_sections(diff):
        plus = next((plus_path(line) for line in section.split("\n") if line.startswith("+++ ")), None)
        if plus is None or not plus.endswith(".py") or not is_test_module(plus, cfg.runnable_test_globs):
            continue
        text = read(plus)
        if text is None:
            continue
        added, removed_after = changed_lines(section)
        nodes = test_nodes(plus, text)
        chosen = [plus] if nodes is None else [
            node for node, first, last in nodes
            if any(first <= n <= last for n in added) or any(first <= n < last for n in removed_after)]
        if chosen:
            files.append(plus)
            tests += chosen
    return files, list(dict.fromkeys(tests))


def _of_test(node: str, result_id: str) -> bool:
    """Whether a JUnit result `<classname>::<name>` is of the node `path[::Class...]::function`, any parametrization,
    or, for a node that is a whole file, of any test in it. pytest's classname is the node's path with `/` as `.` and
    no `.py`, then its classes."""
    path, *names = node.split("::")
    module = path.removesuffix(".py").replace("/", ".")
    classname, _, name = result_id.partition("::")
    if not names:
        return classname == module or classname.startswith(module + ".")
    return classname == ".".join([module, *names[:-1]]) and (name == names[-1] or name.startswith(names[-1] + "["))


def verdict(tests: list[str], check: dict) -> tuple[OwnTestsState, str]:
    """`Passed` when each selected test has a result in the run's JUnit report and every result of it passed. A skip
    is not a pass, and a run with no report gave none."""
    if check["outcome"] in INFRA_OUTCOMES:
        return OwnTestsState.NOT_RUN, f"the run ended {check['outcome']}: {check['run']}"
    results = results_of(check) or {}
    of = {t: [r for result_id, r in results.items() if _of_test(t, result_id)] for t in tests}
    missing = [t for t, found in of.items() if not found]
    failing = [t for t, found in of.items() if any(r != TestResult.PASSED for r in found)]
    if missing or failing:
        parts = ([f"not collected: {', '.join(missing)}"] if missing else []) + (
            [f"did not pass: {', '.join(failing)}"] if failing else [])
        return OwnTestsState.FAILED, "; ".join(parts)
    return OwnTestsState.PASSED, f"{len(tests)} tests passed"


def _record(state: OwnTestsState, detail: str, **found) -> dict:
    return {"at": states.now(), "state": state, "detail": detail, "files": [], "tests": [], **found}


def no_own_tests(cfg: RepoConfig, attempt: dict) -> dict | None:
    """The record of an attempt whose diff adds no test function, which needs no container; None for any other."""
    if not adds_no_test(cfg, attempt.get("diff", ""), variant_paths(attempt)):
        return None
    return _record(OwnTestsState.NO_OWN_TESTS, "the diff adds no test function")


def _variant(paths: RunPaths, attempt: dict) -> tuple[Variant | None, str]:
    stored = attempt.get("variant") or {"name": NONE}
    try:
        variant = load_fix_variant(paths.run_dir, stored["name"])
    except (OSError, ValueError) as e:
        return None, f"the variant {stored['name']} cannot be loaded: {e}"
    if stored["name"] != NONE and variant.sha256 != stored.get("sha256"):
        return None, f"the variant {stored['name']} is not the one the attempt ran with (sha256 {variant.sha256[:16]})"
    return variant, ""


def run_own_tests(cfg: RepoConfig, paths: RunPaths, task: dict, attempt: dict, image: Image) -> dict:
    """On a checkout of the base commit with the attempt's variant, its whole diff, its own tests and edits to hidden
    test files included, and no test patch: the tests its diff adds or changes, in the prepared image with the repo's
    test command, environment and limits, as Grade runs the hidden tests."""
    variant, why = _variant(paths, attempt)
    if variant is None:
        return _record(OwnTestsState.NOT_RUN, why)
    checkout = paths.work / f"own-tests-{task['id']}-{attempt['id']}"
    try:
        try:
            git.materialize(paths.mirror, task["base_commit"], checkout, cfg.checkout_files, variant.patch,
                            variant.removes)
        except git.OverlayDidNotApply as e:
            return _record(OwnTestsState.NOT_RUN, f"the variant does not apply: {e}")
        diff = attempt.get("diff", "")
        applied, message = git.apply_patch(checkout, diff)
        if not applied:
            return _record(OwnTestsState.FAILED, f"diff did not apply: {message}")

        def read(rel: str) -> str | None:
            file = checkout / rel
            return file.read_text(errors="replace") if file.is_file() else None

        files, tests = selected_tests(cfg, diff, read)
        if not tests:
            return _record(OwnTestsState.FAILED, "no test function the diff adds or changes is one pytest collects",
                           files=files)
        check = run_tests(cfg, image.tag, checkout, tests, cfg.test_timeout_seconds)
        state, detail = verdict(tests, check)
        return _record(state, detail, files=files, tests=tests, command=test_command(cfg, tests), exit=check["run"],
                       seconds=check["seconds"], counts=check["counts"], test_report=check["test_report"],
                       test_results=check.get("test_results", {}), log_tail=check["log_tail"], image=image.tag,
                       image_id=image.image_id)
    finally:
        git.remove_checkout(checkout)


def _needs_record(attempt: dict, labels: list[str]) -> bool:
    return (attempt.get("label") in labels and attempt["status"]["state"] == RunState.GRADED
            and attempt.get("own_tests", {}).get("state") in (None, OwnTestsState.NOT_RUN))


def own_tests_stored(cfg: RepoConfig, paths: RunPaths, labels: list[str], scope: ImageScope,
                     jobs: int) -> OwnTestsResult:
    """Each Graded attempt under `labels` with no `own_tests`, or one `NotRun`, gets it. The diffs that add no test
    function are recorded first, with no container. Then tasks are taken image by image; an image is built once and
    released after its tasks. A task is saved when its work is done, so the same command again goes on where a stopped
    one ended. At a stop signal the runs in progress are killed (proc.STOP) and their tasks are not saved."""
    done = [0]
    try:
        result = _own_tests_stored(cfg, paths, labels, scope, jobs, done)
    except KeyboardInterrupt:
        result = OwnTestsResult.STOPPED_BY_USER
    print(f"own-tests: {result}; {done[0]} tasks run", flush=True)
    record_end(paths, "own_tests_commands", {"labels": labels, "result": result, "tasks": done[0]})
    return result


def _own_tests_stored(cfg: RepoConfig, paths: RunPaths, labels: list[str], scope: ImageScope, jobs: int,
                      done: list[int]) -> OwnTestsResult:
    tasks = [t for t in load_tasks(paths) if t["status"]["state"] == CandidateState.VALIDATED]
    to_run: list[dict] = []
    for task in tasks:
        decided = 0
        for a in [a for a in task.get("attempts", []) if _needs_record(a, labels)]:
            record = no_own_tests(cfg, a)
            if record is None:
                continue
            a["own_tests"] = record
            decided += 1
        if decided:
            save_task(paths, task)
        if any(_needs_record(a, labels) for a in task.get("attempts", [])):
            to_run.append(task)
    groups: dict[str, list[dict]] = {}
    for task in to_run:
        groups.setdefault(image_key_at(cfg, paths.mirror, task["base_commit"]), []).append(task)
    print(f"own-tests: {len(to_run)} tasks have attempts with own tests to run, in {len(groups)} images; jobs {jobs}",
          flush=True)
    printing = threading.Lock()

    def one(task: dict, image: Image) -> None:
        attempts = [a for a in task["attempts"] if _needs_record(a, labels)]
        for a in attempts:
            a["own_tests"] = run_own_tests(cfg, paths, task, a, image)
        save_task(paths, task)
        with printing:
            done[0] += 1
            print(f"{task['id']}: " + "; ".join(f"{a['label']}#{a.get('number')} {a['own_tests']['state']} "
                                                f"({a['own_tests']['detail'][:300]})" for a in attempts), flush=True)

    for key, group in groups.items():
        with tempfile.TemporaryDirectory(prefix="blamingo-deps-") as tmp:
            write_dependency_files(cfg, paths.mirror, group[0]["base_commit"], Path(tmp))
            image = ensure_image(cfg, paths.images, Path(tmp), scope, base_date(paths.mirror, group[0]["base_commit"]))
        if image.state is not ImageState.READY:
            print(f"{OwnTestsResult.STOPPED_BY_IMAGE}: image {image_tag(cfg, key)} is {image.state}: "
                  f"{image.detail[-600:]}", flush=True)
            return OwnTestsResult.STOPPED_BY_IMAGE
        proc.in_threads(jobs, partial(one, image=image), group)
        scope.release(image.tag)
    return OwnTestsResult.COMPLETED


def summary(tasks: list[dict], labels: list[str]) -> str:
    """Per label, the Graded attempts by `own_tests` state, and each attempt whose diff adds a test. Runs nothing."""
    lines = []
    for label in labels:
        graded = [(t, a) for t in tasks if t["status"]["state"] == CandidateState.VALIDATED
                  for a in counted_graded(t, label)]
        found = Counter(a.get("own_tests", {}).get("state", states.NOT_RECORDED) for _, a in graded)
        lines.append(f"label {label}: {len(graded)} Graded attempts; own tests "
                     + ", ".join(f"{state} {n}" for state, n in sorted(found.items())))
        for t, a in graded:
            record = a.get("own_tests", {})
            if record.get("state") not in (None, OwnTestsState.NO_OWN_TESTS):
                lines.append(f"  {t['id'].rsplit('-', 1)[-1]} {label}#{a.get('number')}: {record['state']}, "
                             f"{len(record['tests'])} tests ({record['detail'][:200]}); hidden tests "
                             f"{a['status'].get('outcome')}")
    return "\n".join(lines)
