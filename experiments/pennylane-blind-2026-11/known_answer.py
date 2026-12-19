"""Known answer for PennyLane's three gate checks, with the engine's own `gate._run_check`, on one task's base.

`uv run python ../experiments/pennylane-blind-2026-11/known_answer.py <run dir> <pull request number> ...`, from
`engine/`. Each expected outcome is fixed here before the run:
- no change: black-pylint passes (no Python file), tach passes, changelog fails (no entry);
- an entry added to the base's changelog file: changelog passes;
- a clean new source module: black-pylint passes;
- a new source module with an unused import: black-pylint fails (pylint W0611);
- a badly formatted new source module: black-pylint fails (black);
- a new test module with its imports out of order: black-pylint fails (isort);
- a new module in pennylane/math that imports pennylane.labs: tach fails;
- the unused import, and format.yml told not to run pylint: black-pylint still fails (config_paths);
- a source change, and changelog_reminder.yml told to match pennylane/: changelog still fails (config_paths).
Writes nothing in the run directory.
"""
import difflib
import subprocess
import sys
import tempfile
from pathlib import Path

from blamingo_engine import gate
from blamingo_engine.config import load_repo_config
from blamingo_engine.images import ImageScope, ensure_image, write_dependency_files
from blamingo_engine.states import ImageState
from blamingo_engine.store import RunPaths, load_tasks


def added_file(path: str, lines: list[str]) -> str:
    body = "".join(f"+{line}\n" for line in lines)
    return (f"diff --git a/{path} b/{path}\nnew file mode 100644\n--- /dev/null\n+++ b/{path}\n"
            f"@@ -0,0 +1,{len(lines)} @@\n{body}")


def edited(mirror: Path, commit: str, path: str, old: str, new: str) -> str:
    """A diff of `path` at `commit` with every `old` replaced by `new`, or appended when `old` is empty."""
    text = subprocess.run(["git", "--git-dir", str(mirror), "show", f"{commit}:{path}"],
                          capture_output=True, text=True, check=True).stdout
    after = text.replace(old, new) if old else text + new
    assert after != text, f"{path}: nothing to change"
    lines = difflib.unified_diff(text.splitlines(keepends=True), after.splitlines(keepends=True), f"a/{path}", f"b/{path}")
    return f"diff --git a/{path} b/{path}\n" + "".join(lines)


def changelog_path(mirror: Path, commit: str) -> str:
    for path in ("doc/releases/changelog-dev.rst", "doc/releases/changelog-dev.md"):
        found = subprocess.run(["git", "--git-dir", str(mirror), "cat-file", "-e", f"{commit}:{path}"], capture_output=True)
        if found.returncode == 0:
            return path
    raise SystemExit("no changelog-dev file at the base")


DOC = '"""Planted module for the known answer."""'
CLEAN = [DOC, "", "", "def planted_sum(a: int, b: int) -> int:", '    """Return the sum of two integers."""',
         "    return a + b"]
UNUSED = [DOC, "", "import os", "", "", "def planted_value() -> int:", '    """Return one."""', "    return 1"]
BADLY = [DOC, "", "X = {  'a':1 }"]
UNSORTED = ['"""Planted test module."""', "", "import sys", "import os", "", "",
            "def test_planted():", '    """A planted test."""', "    assert os.sep and sys.argv is not None"]
TACH = [DOC, "", "import pennylane.labs  # pylint: disable=unused-import"]


def cases(mirror: Path, base: str) -> list[tuple[str, list[str], dict[str, str]]]:
    log = changelog_path(mirror, base)
    entry = edited(mirror, base, log, "", "\n* A planted changelog entry for the known answer.\n")
    unused = added_file("pennylane/planted_unused.py", UNUSED)
    no_pylint = edited(mirror, base, ".github/workflows/format.yml", "python -m pylint", "true # python -m pylint")
    clean = added_file("pennylane/planted_clean.py", CLEAN)
    any_path = edited(mirror, base, ".github/workflows/changelog_reminder.yml", log, "pennylane/")
    return [("no change", [], {"black-pylint": "Passed", "tach": "Passed", "changelog": "Failed"}),
            ("changelog entry", [entry], {"changelog": "Passed"}),
            ("clean source module", [clean], {"black-pylint": "Passed"}),
            ("unused import", [unused], {"black-pylint": "Failed"}),
            ("badly formatted module", [added_file("pennylane/planted_badly.py", BADLY)], {"black-pylint": "Failed"}),
            ("unsorted test imports", [added_file("tests/test_planted_known.py", UNSORTED)], {"black-pylint": "Failed"}),
            ("math imports labs", [added_file("pennylane/math/planted_tach.py", TACH)], {"tach": "Failed"}),
            ("unused import, format.yml without pylint", [unused + no_pylint], {"black-pylint": "Failed"}),
            ("source change, reminder told to match pennylane/", [clean + any_path], {"changelog": "Failed"})]


def main(run: str, numbers: list[int]) -> None:
    cfg = load_repo_config("PennyLaneAI/pennylane")
    paths = RunPaths(Path(run))
    by_name = {c.name: c for c in cfg.gate}
    ok = True
    with ImageScope(keep=False) as scope:
        for number in numbers:
            task = next(t for t in load_tasks(paths) if t["pr"]["number"] == number)
            base = task["base_commit"]
            print(f"== task {task['id']}, base {base[:10]}", flush=True)
            with tempfile.TemporaryDirectory(prefix="blamingo-deps-") as tmp:
                write_dependency_files(cfg, paths.mirror, base, Path(tmp))
                image = ensure_image(cfg, paths.images, Path(tmp), scope)
            assert image.state is ImageState.READY, image.detail[-300:]
            for label, patches, expected in cases(paths.mirror, base):
                for name, want in expected.items():
                    got = gate._run_check(cfg, paths, task, image.tag, by_name[name], patches, [], "known", scope)
                    same = got["outcome"].value == want
                    ok &= same
                    tail = got["output_tail"][-240:].replace("\n", " | ")
                    print(f"{label} | {name}: {got['outcome'].value}, expected {want} "
                          f"{'as expected' if same else 'NOT EXPECTED'} | {got.get('seconds', 0):.0f} s | {tail}",
                          flush=True)
            scope.release(image.tag)
    print("KNOWN ANSWER HOLDS" if ok else "KNOWN ANSWER FAILS")


if __name__ == "__main__":
    main(sys.argv[1], [int(n) for n in sys.argv[2:]])
