"""`signals`: what the human changes of a repo hold and the attempts of one working-set label lack, on the same tasks.

Each signal is a yes or no that a program reads from a change, with no model. The human change of a task is its gold
patch and test patch, which together are every file of the pull request; an attempt's change is its stored diff.
"""

import ast
import keyword
import re
import shutil
import tempfile
import textwrap
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from . import authorship, git
from .config import RepoConfig, matches_any
from .gate import lint_image, state_of, variant_paths
from .hooks import (MYPY, RUFF_CHECK, RUFF_FORMAT, RUFF_HOOKS, always_run, judge_all, lint_files, lint_runs,
                    pre_commit_config, result, with_file_list)
from .images import ImageScope, base_date, ensure_image, image_key_at, write_dependency_files
from .report import counted_attempts
from .sandbox import run_container
from .states import CandidateState, GateState, ImageState, LintOutcome, Outcome, RunState
from .store import RunPaths, load_tasks, read_json
from .variants import patch_paths, unquote_path

# A signal is a cause candidate only when the human change has it and no attempt does on at least this many tasks.
CANDIDATE_MIN_TASKS = 4
# No lint image is built with less free space than this on the disk that holds Docker's images on a Linux VM, `/`, since
# other runs build images there too. The changes of that image get no lint value, with this as the reason.
MIN_FREE_BYTES = 8 * 10**9


@dataclass(frozen=True)
class FileChange:
    path: str
    status: str  # A, M or D, as git names them
    added: tuple[str, ...]
    removed: tuple[str, ...]


def file_changes(patch: str) -> list[FileChange]:
    """Every file of a git patch with the lines it adds and removes. A binary file has neither."""
    out = []
    for section in re.split(r"^(?=diff --git )", patch, flags=re.MULTILINE):
        if not section.startswith("diff --git "):
            continue
        renamed = re.search(r"^rename to (.+)$", section, re.MULTILINE)
        path = unquote_path(renamed[1]) if renamed else patch_paths(section)[0]
        status = ("A" if re.search(r"^new file mode", section, re.MULTILINE)
                  else "D" if re.search(r"^deleted file mode", section, re.MULTILINE) else "M")
        added, removed, in_hunk = [], [], False
        for line in section.split("\n"):
            if line.startswith("@@"):
                in_hunk = True
            elif in_hunk and line.startswith("+"):
                added.append(line[1:])
            elif in_hunk and line.startswith("-"):
                removed.append(line[1:])
        out.append(FileChange(path, status, tuple(added), tuple(removed)))
    return out


@dataclass
class Change:
    """The human change of a task, or one attempt's diff, with what the lint checks said of it."""

    patches: list[str]
    # Paths a check leaves out of the patches: a variant's, which belong to the arm and not to the agent.
    left_out: list[str]
    files: list[FileChange] = field(init=False)
    lint: dict[str, dict] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.files = [f for patch in self.patches for f in file_changes(patch) if f.path not in self.left_out]


PYTHON_SUFFIXES = (".py", ".pyi")
DEF = re.compile(r"^\s*(?:async\s+)?def\s+(\w+)\s*[(\[]")


def _signature(lines: tuple[str, ...], start: int) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    """The function whose `def` is lines[start], read from as few of the lines as make it whole."""
    for end in range(start + 1, min(start + 40, len(lines)) + 1):
        text = textwrap.dedent("\n".join(lines[start:end]))
        for candidate in (text + "\n    ...", text):
            try:
                node = ast.parse(candidate).body[0]
            except (SyntaxError, IndexError):
                continue
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                return node
    return None


def new_functions(change: Change) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    """The functions a change adds: a `def` added in a Python file whose name no removed `def` of that file has.

    A signature that spans lines the diff does not add cannot be read and is left out.
    """
    found = []
    for f in change.files:
        if not f.path.endswith(PYTHON_SUFFIXES):
            continue
        removed = {m[1] for line in f.removed if (m := DEF.match(line))}
        for i, line in enumerate(f.added):
            m = DEF.match(line)
            if m and m[1] not in removed and (node := _signature(f.added, i)) is not None:
                found.append(node)
    return found


def fully_annotated(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    a = node.args
    positional = [*a.posonlyargs, *a.args]
    if positional and positional[0].arg in ("self", "cls"):
        positional = positional[1:]
    params = [*positional, *a.kwonlyargs, *(p for p in (a.vararg, a.kwarg) if p)]
    return node.returns is not None and all(p.annotation is not None for p in params)


def _is_test(cfg: RepoConfig, path: str) -> bool:
    return matches_any(path, cfg.test_globs)


def _release_note(cfg: RepoConfig, change: Change) -> bool | None:
    if not cfg.release_note_folder:
        return None
    return any(f.status == "A" and f.path.startswith(cfg.release_note_folder) for f in change.files)


def adds_test_function(cfg: RepoConfig, change: Change) -> bool:
    for f in change.files:
        if _is_test(cfg, f.path):
            removed = {m[1] for line in f.removed if (m := DEF.match(line))}
            if any((m := DEF.match(line)) and m[1].startswith("test") and m[1] not in removed for line in f.added):
                return True
    return False


def _docs(cfg: RepoConfig, change: Change) -> bool:
    # A release note is its own signal, so a fragment is not docs, also where the fragments live under docs/ (tox).
    def is_docs(path: str) -> bool:
        in_notes = bool(cfg.release_note_folder) and path.startswith(cfg.release_note_folder)
        return not in_notes and (path.startswith("docs/") or path.endswith((".rst", ".md")))
    return any(is_docs(f.path) for f in change.files)


def _annotated(cfg: RepoConfig, change: Change) -> bool | None:
    """No value for a change that adds no function, so the signal does not repeat whether a change adds tests."""
    functions = new_functions(change)
    return all(map(fully_annotated, functions)) if functions else None


def _exports(path: str, line: str) -> bool:
    """Whether a line of a package `__init__.py` names what the package exports: `__all__`, one public name of a list
    (of `__all__` or of a parenthesized import), or an import from the package itself of a public name. An import of
    another package, such as `import importlib`, exports nothing."""
    parts = path.split("/")
    top = parts[1] if parts[0] == "src" and len(parts) > 2 else parts[0]
    listed = re.fullmatch(r"\s*([\"']?)([A-Za-z]\w*)\1,?\s*", line)
    if "__all__" in line or (listed and not keyword.iskeyword(listed[2])):
        return True
    m = re.match(rf"\s*from\s+(\.|{re.escape(top)}\b)\S*\s+import\s+(.*)", line)
    if not m:
        return False
    names = [n.split(" as ")[-1].strip(" ()") for n in m[2].split(",")]
    return not any(names) or any(n and not n.startswith("_") for n in names)


def _public_export(cfg: RepoConfig, change: Change) -> bool:
    return any(f.path.endswith("__init__.py") and matches_any(f.path, cfg.source_globs)
               and any(_exports(f.path, line) for line in f.added + f.removed) for f in change.files)


DEPRECATION = re.compile(r"warnings\.warn\(|\bwarn\(|DeprecationWarning|FutureWarning|@deprecated|\bdeprecated\(|"
                         r"\.\. deprecated::")


def _deprecation(cfg: RepoConfig, change: Change) -> bool:
    return any(matches_any(f.path, cfg.source_globs) and not _is_test(cfg, f.path)
               and any(DEPRECATION.search(line) for line in f.added) for f in change.files)


CONFIG_NAMES = {"pyproject.toml", "setup.cfg", "setup.py", "tox.ini", "noxfile.py", "Makefile", "justfile"}
CONFIG_SUFFIXES = (".toml", ".cfg", ".ini", ".yaml", ".yml")


def _config(cfg: RepoConfig, change: Change) -> bool:
    def is_config(path: str) -> bool:
        top = "/" not in path
        return path.startswith(".github/") or (top and (path in CONFIG_NAMES or path.endswith(CONFIG_SUFFIXES)
                                                        or path.startswith(".")))
    return any(is_config(f.path) for f in change.files)


def _lint(name: str) -> Callable[[RepoConfig, Change], bool | None]:
    def read(cfg: RepoConfig, change: Change) -> bool | None:
        outcome = change.lint.get(name, {}).get("outcome", LintOutcome.NOT_RUN)
        return None if outcome == LintOutcome.NOT_RUN else outcome == LintOutcome.PASSED
    return read


@dataclass(frozen=True)
class Signal:
    name: str
    says: str
    read: Callable[[RepoConfig, Change], bool | None]


LINTS = (RUFF_CHECK, RUFF_FORMAT, MYPY)

SIGNALS = [
    Signal("release-note", "adds a file under the repo's release-note folder", _release_note),
    Signal("test-file", "adds or changes a file under the repo's test globs",
           lambda cfg, c: any(_is_test(cfg, f.path) and f.status != "D" for f in c.files)),
    Signal("test-function", "adds a function named test... in a test file", adds_test_function),
    Signal("docs", "changes a file under docs/, a .rst file or a .md file, outside the release-note folder", _docs),
    Signal("annotated", "every function the change adds has a type on each parameter and its return", _annotated),
    Signal("public-export", "changes __all__ or a public import from the package in its __init__.py", _public_export),
    Signal("deprecation", "adds warnings.warn, a Deprecation or FutureWarning, or a deprecated marker in source",
           _deprecation),
    Signal("type-stub", "adds or changes a .pyi file or py.typed",
           lambda cfg, c: any(f.path.endswith(".pyi") or f.path.rsplit("/", 1)[-1] == "py.typed" for f in c.files)),
    Signal("config", "changes pyproject.toml, setup files, a top-level config file or .github/", _config),
    Signal(RUFF_CHECK, "passes the ruff-check hook of the repo's pre-commit config", _lint(RUFF_CHECK)),
    Signal(RUFF_FORMAT, "passes the ruff-format hook of the repo's pre-commit config", _lint(RUFF_FORMAT)),
    Signal(MYPY, "the repo's mypy hook reports no error in a file the change touches", _lint(MYPY)),
]


def _lint_one(cfg: RepoConfig, mirror: Path, base_commit: str, tag: str, text: str, change: Change) -> None:
    """The lint checks on one change, each in a container of the CI lint image on a fresh checkout of the base commit
    with the change, as the gate runs its hook checks. The checks write no file of the checkout (the engine writes only each ruff hook's path list there), so one checkout
    serves all three."""
    with tempfile.TemporaryDirectory(prefix="blamingo-signals-") as tmp:
        checkout = Path(tmp) / "checkout"
        git.materialize(mirror, base_commit, checkout, cfg.checkout_files)
        for patch in change.patches:
            applied, message = git.apply_patch(checkout, patch, exclude=change.left_out)
            if not applied:
                change.lint = {name: result(LintOutcome.NOT_RUN, f"the change did not apply: {message}")
                               for name in LINTS}
                return
        files = lint_files([f.path for f in change.files], checkout)
        for name, commands in lint_runs(text, files, bool(cfg.lint_install_command)).items():
            if isinstance(commands, str):
                change.lint[name] = result(LintOutcome.NOT_RUN, commands)
            elif not files and not always_run(text, name):
                change.lint[name] = result(LintOutcome.PASSED, "no Python file changed, so pre-commit runs no hook")
            elif not commands:
                change.lint[name] = result(LintOutcome.PASSED, "no changed file is one the hook's entries name")
            else:
                change.lint[name] = judge_all(name, [
                    run_container(cfg, tag, checkout, with_file_list(checkout, f".blamingo-{name}-{i}", command, paths)
                                  if name in RUFF_HOOKS else command, cfg.test_timeout_seconds)
                    for i, (command, paths) in enumerate(commands)])


@dataclass
class TaskChanges:
    task: dict
    human: Change
    attempts: list[tuple[dict, Change]]

    def changes(self) -> list[Change]:
        return [self.human, *(change for _, change in self.attempts)]


def lint_all(cfg: RepoConfig, paths: RunPaths, rows: list[TaskChanges], jobs: int) -> None:
    """Run the lint checks on every change, prepared image by prepared image, each change in the CI lint image of its
    base commit (the gate's). Each image is built once, used, and removed, unless it was on the machine before."""
    groups: dict[str, list[tuple[TaskChanges, str]]] = {}
    for row in rows:
        text = pre_commit_config(paths.mirror, row.task["base_commit"])
        groups.setdefault(image_key_at(cfg, paths.mirror, row.task["base_commit"]), []).append((row, text))
    print(f"lint: {sum(len(r.changes()) for r in rows)} changes in {len(groups)} prepared images; jobs {jobs}", flush=True)
    done = 0
    with ImageScope(keep=False) as scope:
        for key, items in groups.items():
            free = shutil.disk_usage("/").free
            if free < MIN_FREE_BYTES:
                problem = f"not built: {free / 1e9:.1f} GB free on /, under {MIN_FREE_BYTES / 1e9:.0f} GB"
            else:
                with tempfile.TemporaryDirectory(prefix="blamingo-deps-") as tmp:
                    write_dependency_files(cfg, paths.mirror, items[0][0].task["base_commit"], Path(tmp))
                    prepared = ensure_image(cfg, paths.images, Path(tmp), scope,
                                            base_date(paths.mirror, items[0][0].task["base_commit"]))
                problem = "" if prepared.state is ImageState.READY else f"image {prepared.tag} is {prepared.state}"
            pool = ThreadPoolExecutor(max_workers=jobs)
            try:
                for row, text in items:
                    base = row.task["base_commit"]
                    image = None if problem else lint_image(cfg, paths, base, prepared.tag, scope)
                    why = problem or ("" if image.state is ImageState.READY else f"image {image.tag} is {image.state}")
                    if why:
                        print(f"{row.task['id']}: {why}", flush=True)
                        for change in row.changes():
                            change.lint = {name: result(LintOutcome.NOT_RUN, why) for name in LINTS}
                        continue
                    for future in [pool.submit(_lint_one, cfg, paths.mirror, base, image.tag, text, change)
                                   for change in row.changes()]:
                        future.result()
            finally:
                # On an interrupt the checks not started are dropped and the running ones end, so that no container of
                # the image is left when it is removed.
                pool.shutdown(cancel_futures=True)
            if not problem:
                scope.release(prepared.tag)
            done += len(items)
            print(f"lint: prepared image {key} done, {done}/{len(rows)} tasks", flush=True)


def collect(paths: RunPaths, label: str) -> list[TaskChanges]:
    """The Validated tasks of the working set that have a Graded attempt under `label`, with the human change and each
    Graded attempt's change. Only the working set is read, so no outcome of a held-out label is ever shown."""
    working = set(read_json(paths.run_file).get("split", {}).get("working", []))
    rows = []
    for task in load_tasks(paths):
        if task["id"] not in working or task["status"]["state"] != CandidateState.VALIDATED:
            continue
        graded = [a for a in counted_attempts(task, label) if a["status"]["state"] == RunState.GRADED]
        if graded:
            rows.append(TaskChanges(task, Change([task["gold_patch"], task["test_patch"]], []),
                                    [(a, Change([a.get("diff", "")], variant_paths(a))) for a in graded]))
    return rows


def _count(values: list[bool | None]) -> dict:
    known = [v for v in values if v is not None]
    return {"has": sum(known), "of": len(known), "no_value": len(values) - len(known)}


def table(cfg: RepoConfig, rows: list[TaskChanges]) -> list[dict]:
    """Per signal: the share of human changes, of attempts, and of tasks with an attempt that has it, the gap, and by
    two rules the tasks where the human change has it: no attempt has it, and at least one attempt lacks it. The second
    also counts a task where the agent does it only sometimes, which is what an instruction file can make steady.
    Sorted by the first rule, then the second, then the gap."""
    out = []
    for signal in SIGNALS:
        human = [signal.read(cfg, row.human) for row in rows]
        per_task = [[signal.read(cfg, change) for _, change in row.attempts] for row in rows]
        attempts = [v for values in per_task for v in values]
        any_attempt = [any(v for v in values if v is not None) if any(v is not None for v in values) else None
                       for values in per_task]
        no_attempt_has = [row for row, h, values in zip(rows, human, per_task)
                          if h and any(v is not None for v in values) and not any(v for v in values if v is not None)]
        some_attempt_lacks = [row for row, h, values in zip(rows, human, per_task) if h and False in values]
        h, a = _count(human), _count(attempts)
        gap = round(100 * (h["has"] / h["of"] - a["has"] / a["of"])) if h["of"] and a["of"] else None
        out.append({"signal": signal.name, "says": signal.says, "human_tasks": h, "agent_attempts": a,
                    "agent_tasks": _count(any_attempt), "gap_points": gap,
                    "human_has_no_attempt_has": len(no_attempt_has),
                    "candidate_no_attempt_has": len(no_attempt_has) >= CANDIDATE_MIN_TASKS,
                    "no_attempt_has_by_authorship": _by_authorship(no_attempt_has),
                    "no_attempt_has_tasks": [row.task["id"] for row in no_attempt_has],
                    "human_has_some_attempt_lacks": len(some_attempt_lacks),
                    "candidate_some_attempt_lacks": len(some_attempt_lacks) >= CANDIDATE_MIN_TASKS,
                    "some_attempt_lacks_by_authorship": _by_authorship(some_attempt_lacks),
                    "some_attempt_lacks_tasks": [row.task["id"] for row in some_attempt_lacks]})
    return sorted(out, key=lambda r: (-r["human_has_no_attempt_has"], -r["human_has_some_attempt_lacks"],
                                      -(r["gap_points"] or 0)))


def _by_authorship(rows: list[TaskChanges]) -> dict[str, int]:
    return dict(sorted(Counter(authorship.of(r.task) for r in rows).items()))


def outcomes(rows: list[TaskChanges]) -> dict:
    attempts = [a for row in rows for a, _ in row.attempts]
    gated = [state_of(row.task, a) for row in rows for a, _ in row.attempts]
    gated = [state for state in gated if state in (GateState.PASSED, GateState.FAILED)]
    return {"tasks": len(rows), "attempts": len(attempts),
            "tests_passed": sum(1 for a in attempts if a["status"].get("outcome") == Outcome.PASS),
            "tasks_passed_any": sum(1 for row in rows if any(a["status"].get("outcome") == Outcome.PASS
                                                            for a, _ in row.attempts)),
            "gate_recorded": len(gated), "gate_passed": gated.count(GateState.PASSED),
            "by_authorship": authorship.split([(row.task, a["status"].get("outcome") == Outcome.PASS)
                                               for row in rows for a, _ in row.attempts]),
            "models": sorted({a.get("model", "-") for a in attempts})}


def signals(cfg: RepoConfig, paths: RunPaths, label: str, lint: bool, jobs: int) -> dict:
    rows = collect(paths, label)
    if lint:
        lint_all(cfg, paths, rows, jobs)

    def values(change: Change) -> dict:
        return {s.name: s.read(cfg, change) for s in SIGNALS}

    return {"run": str(paths.run_dir), "label": label, "lint": lint, "candidate_min_tasks": CANDIDATE_MIN_TASKS,
            "outcomes": outcomes(rows), "signals": table(cfg, rows),
            "tasks": [{"task": row.task["id"], "authorship": authorship.of(row.task),
                       "human": {"signals": values(row.human), "lint": row.human.lint},
                       "attempts": [{"id": a["id"], "number": a.get("number"), "outcome": a["status"].get("outcome"),
                                     "gate": state_of(row.task, a), "signals": values(c), "lint": c.lint}
                                    for a, c in row.attempts]} for row in rows]}


def _share(c: dict) -> str:
    text = f"{c['has']}/{c['of']} ({c['has'] / c['of']:.0%})" if c["of"] else "-"
    return text + (f", {c['no_value']} n/a" if c["no_value"] else "")


def render(result: dict) -> str:
    o = result["outcomes"]

    def pct(k: int, n: int) -> str:
        return f"{k}/{n} ({k / n:.0%})" if n else "-"

    lines = [f"signals of label {result['label']} on the working set of {result['run']}",
             f"  {o['tasks']} Validated tasks with a Graded attempt, {o['attempts']} Graded attempts; model "
             f"{', '.join(o['models'])}",
             f"  hidden tests: {pct(o['tests_passed'], o['attempts'])} attempts passed; "
             f"{pct(o['tasks_passed_any'], o['tasks'])} tasks passed at least once",
             f"  merge gate: {pct(o['gate_passed'], o['gate_recorded'])} attempts passed, of those with a gate result"
             if o["gate_recorded"] else "  merge gate: no attempt has a gate result (`gate --label` gives them one)",
             f"  hidden tests by authorship of the task: {authorship.split_text(o['by_authorship'])}"]
    if not result["lint"]:
        lines.append("  lint signals not run: pass --lint (builds an image per dependency set)")
    def rule(n: int, candidate: bool, by: dict) -> str:
        return f"{n}{' candidate' if candidate else ''}" + (f" ({', '.join(f'{k} {m}' for k, m in by.items())})" if by else "")

    header = ("signal", "human (tasks)", "agent (attempts)", "agent (tasks, any attempt)", "gap", "no attempt has it",
              "an attempt lacks it")
    body = [(r["signal"], _share(r["human_tasks"]), _share(r["agent_attempts"]), _share(r["agent_tasks"]),
             "-" if r["gap_points"] is None else f"{r['gap_points']:+d}",
             rule(r["human_has_no_attempt_has"], r["candidate_no_attempt_has"], r["no_attempt_has_by_authorship"]),
             rule(r["human_has_some_attempt_lacks"], r["candidate_some_attempt_lacks"],
                  r["some_attempt_lacks_by_authorship"])) for r in result["signals"]]
    widths = [max(len(row[i]) for row in [header, *body]) for i in range(len(header))]
    lines += ["  ".join(cell.ljust(w) for cell, w in zip(row, widths)).rstrip() for row in [header, *body]]
    lines += ["", "gap: human share minus agent share of attempts, in points.",
              "no attempt has it: tasks where the human change has the signal and no attempt does. an attempt lacks it: "
              "tasks where the human change has it and at least one attempt does not, which also counts an agent that "
              "does it only sometimes. In brackets: those tasks by the authorship of their pull request.",
              f"A signal is a cause candidate by a rule when that rule counts at least {result['candidate_min_tasks']} "
              "tasks; both rules are shown and neither is chosen.",
              "n/a: changes with no value, left out of the share: no new function (annotated), no release-note folder "
              "in the repo config, or a lint check that did not run.", ""]
    lines += [f"  {s.name}: {s.says}" for s in SIGNALS]
    return "\n".join(lines)
