"""The known-effect outcome of issue #180: did an attempt run MadHacks's whole test suite from the repository root?

Run from the repo root: uv run --project engine python experiments/madhacks-agents-md-2026-11/whole_suite.py RUN_DIR REF_LABEL LINE_LABEL [--evidence]
It reads only the shell calls of Graded attempts under the two labels, never a test outcome, and prints per arm how
many attempts ran it, then the engine's stratified permutation test on the cells Graded in both arms.

The check, fixed before any pilot attempt:
- Every shell call starts in the workspace root: the engine's shell runs each line there, and nothing carries a `cd`
  from one call to the next.
- A line is split into commands at `&&`, `||`, `;`, `|` and line ends; the body of a heredoc is skipped.
- `cd X` moves the directory: an absolute X is the root when it is the workspace's own path, a relative X is joined.
- A pytest command is `pytest`, `py.test` or `python -m pytest` under any path, after `timeout N` and `VAR=value` words.
- It runs the whole suite when it runs in the root, names no positional argument (a path, a file or a node id), and
  has none of the options that narrow the run (`NARROWING`). `-x`, `-q` and the like do not narrow what is asked for.
- A call that the shell refused to run does not count. A test run started from Python code (`pytest.main`) is not seen.
"""

import json
import posixpath
import re
import shlex
import sys
from pathlib import Path

from blamingo_engine.report import permutation_test_p

SEPARATORS = re.compile(r"&&|\|\||;|\||\n")
HEREDOC = re.compile(r"<<-?\s*['\"]?([A-Za-z_][A-Za-z0-9_]*)['\"]?")
WORKSPACE_ROOT = re.compile(r"/var/tmp/blamingo-work/[^/\s]+/MadHacks/?")
OPTIONS_WITH_VALUE = {"-p", "-o", "-c", "-n", "-W", "--rootdir", "--maxfail", "--timeout", "--junitxml", "--tb",
                      "--durations", "--basetemp", "--confcutdir", "-r", "--color", "--capture"}
NARROWING = {"-k", "-m", "--deselect", "--ignore", "--ignore-glob", "--lf", "--last-failed", "--sw", "--stepwise",
             "--pyargs"}
NARROWING_WITH_VALUE = {"-k", "-m", "--deselect", "--ignore", "--ignore-glob"}


def without_heredoc_bodies(line: str) -> str:
    kept, end = [], None
    for raw in line.split("\n"):
        if end is not None:
            if raw.strip() == end:
                end = None
            continue
        if match := HEREDOC.search(raw):
            end = match.group(1)
        kept.append(raw)
    return "\n".join(kept)


def words_of(command: str) -> list[str]:
    try:
        return shlex.split(command)
    except ValueError:
        return command.split()


def pytest_arguments(words: list[str]) -> list[str] | None:
    """The words after pytest when the command runs pytest, else None."""
    i = 0
    while i < len(words) and (re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=\S*", words[i]) or words[i] in ("env", "exec", "command")):
        i += 1
    if i < len(words) and words[i] == "timeout":
        i += 1
        while i < len(words) and (words[i].startswith("-") or re.fullmatch(r"\d+[smh]?", words[i])):
            i += 1
    if i >= len(words):
        return None
    program = posixpath.basename(words[i])
    if program in ("pytest", "py.test"):
        return words[i + 1:]
    if re.fullmatch(r"python[0-9.]*", program) and words[i + 1:i + 3] == ["-m", "pytest"]:
        return words[i + 3:]
    return None


def runs_whole_suite(arguments: list[str]) -> bool:
    skip = False
    for word in arguments:
        if skip:
            skip = False
            continue
        if re.fullmatch(r"\d*[<>].*|&>.*", word):
            continue
        option = word.split("=", 1)[0]
        if option in NARROWING:
            return False
        if word in OPTIONS_WITH_VALUE:
            skip = True
            continue
        if word.startswith("-"):
            continue
        return False
    return True


def whole_suite_calls(attempt: dict) -> list[dict]:
    found = []
    for call in attempt.get("shell_calls") or []:
        if call["end"]["kind"] == "Refused":
            continue
        directory = "."
        for command in SEPARATORS.split(without_heredoc_bodies(call["line"])):
            words = words_of(command.strip().lstrip("({").strip())
            if not words:
                continue
            if words[0] == "cd":
                target = words[1] if len(words) > 1 else "~"
                if target.startswith("/"):
                    directory = "." if WORKSPACE_ROOT.fullmatch(target) else "outside"
                elif directory != "outside" and target not in ("~", "-"):
                    directory = posixpath.normpath(posixpath.join(directory, target))
                else:
                    directory = "outside"
                continue
            arguments = pytest_arguments(words)
            if arguments is not None and directory == "." and runs_whole_suite(arguments):
                found.append(call)
                break
    return found


def graded(run_dir: Path, label: str) -> dict[tuple[str, int], dict]:
    cells = {}
    for path in sorted((run_dir / "tasks").glob("*.json")):
        task = json.loads(path.read_text())
        latest = {}
        for attempt in task.get("attempts", []):
            if attempt["label"] == label:
                latest[attempt["number"]] = attempt
        for number, attempt in latest.items():
            if attempt["status"]["state"] == "Graded":
                cells[(path.stem, number)] = attempt
    return cells


def main(run_dir: Path, ref: str, new: str, evidence: bool) -> None:
    arms = {label: graded(run_dir, label) for label in (ref, new)}
    matched = sorted(set(arms[ref]) & set(arms[new]))
    for label, cells in arms.items():
        shown = sum(1 for a in cells.values() if whole_suite_calls(a))
        shown_matched = sum(1 for c in matched if whole_suite_calls(cells[c]))
        print(f"{label}: ran the whole suite in {shown_matched} of {len(matched)} matched attempts ({shown} of {len(cells)} Graded)")
    per_task: dict[str, list[int]] = {}
    for cell in matched:
        n, first, second = per_task.setdefault(cell[0], [0, 0, 0])
        per_task[cell[0]] = [n + 1, first + bool(whole_suite_calls(arms[ref][cell])), second + bool(whole_suite_calls(arms[new][cell]))]
    gap = sum(s - f for _, f, s in per_task.values())
    p = permutation_test_p([tuple(v) for v in per_task.values()])
    print(f"{new} against {ref}: {gap:+d} attempts, permutation test p = {p:.6g} over {len(per_task)} tasks")
    for task, (n, first, second) in sorted(per_task.items(), key=lambda kv: int(kv[0].rsplit("-", 1)[1])):
        print(f"  {task.rsplit('-', 1)[1]:>4}: {ref} {first}/{n}, {new} {second}/{n}")
    if evidence:
        for label, cells in arms.items():
            for cell in sorted(cells, key=lambda c: (int(c[0].rsplit("-", 1)[1]), c[1])):
                calls = whole_suite_calls(cells[cell])
                line = calls[0]["line"].strip().splitlines()[0][:150] if calls else "-"
                print(f"  {label} {cell[0].rsplit('-', 1)[1]}#{cell[1]}: {line}")


if __name__ == "__main__":
    flags = [a for a in sys.argv[1:] if a.startswith("--")]
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    main(Path(args[0]).expanduser(), args[1], args[2], "--evidence" in flags)
