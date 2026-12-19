"""Known answer for tox's three gate checks, with the engine's own `gate._run_check`, on one task's base.

`uv run python ../experiments/blind-loop-2026-11/known_answer.py <run dir> <pull request number>`, from `engine/`.
Planted diffs, each expected outcome fixed here before the run:
- no change: news fails (no fragment), ruff-check and ruff-format pass;
- a fragment `docs/changelog/99999.bugfix.rst` with a sentence: news passes;
- an orphan fragment `docs/changelog/+planted-known.feature.rst` with a sentence: news passes;
- a fragment of a type the base's [tool.towncrier] does not have (`99999.oops.rst`): news fails;
- a good fragment beside an empty one: news fails;
- a source file with an unused import: ruff-check fails, ruff-format passes;
- a badly formatted source file: ruff-format fails;
- the unused import, and pyproject.toml told to ignore F401: ruff-check still fails (config_paths).
Writes nothing in the run directory.
"""
import subprocess
import sys
import tempfile
from pathlib import Path

from blamingo_engine import gate
from blamingo_engine.config import load_repo_config
from blamingo_engine.images import ImageScope, base_date, ensure_image, write_dependency_files
from blamingo_engine.states import ImageState
from blamingo_engine.store import RunPaths, load_tasks


def added_file(path: str, lines: list[str]) -> str:
    body = "".join(f"+{line}\n" for line in lines)
    return (f"diff --git a/{path} b/{path}\nnew file mode 100644\n--- /dev/null\n+++ b/{path}\n"
            f"@@ -0,0 +1,{len(lines)} @@\n{body}")


def appended(mirror: Path, commit: str, path: str, extra: list[str]) -> str:
    old = subprocess.run(["git", "--git-dir", str(mirror), "show", f"{commit}:{path}"],
                         capture_output=True, text=True, check=True).stdout.splitlines()
    n = len(old)
    body = f" {old[-1]}\n" + "".join(f"+{line}\n" for line in extra)
    return f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -{n},1 +{n},{1 + len(extra)} @@\n{body}"


def main(run: str, number: int) -> None:
    cfg = load_repo_config("tox-dev/tox")
    paths = RunPaths(Path(run))
    task = next(t for t in load_tasks(paths) if t["pr"]["number"] == number)
    base = task["base_commit"]
    note = added_file("docs/changelog/99999.bugfix.rst", ["Planted fragment for the known answer."])
    orphan = added_file("docs/changelog/+planted-known.feature.rst", ["Planted orphan fragment."])
    wrong_type = added_file("docs/changelog/99999.oops.rst", ["Planted fragment of no configured type."])
    empty = added_file("docs/changelog/99998.bugfix.rst", [""])
    # The first run planted a last empty line here too, which ruff-format rightly failed (runs/known-answer-first.txt).
    unused = added_file("src/tox/planted_known.py", ["from __future__ import annotations", "", "import os"])
    badly = added_file("src/tox/planted_format.py", ["from __future__ import annotations", "", "X = {  'a':1 }"])
    loosen = appended(paths.mirror, base, "pyproject.toml", ["", "[tool.ruff.lint.per-file-ignores]",
                                                             '"src/tox/planted_known.py" = ["F401"]'])
    cases = [("no change", [], {"news": "Failed", "ruff-check": "Passed", "ruff-format": "Passed"}),
             ("numbered fragment", [note], {"news": "Passed"}),
             ("orphan fragment", [orphan], {"news": "Passed"}),
             ("fragment of an unknown type", [wrong_type], {"news": "Failed"}),
             ("good fragment and an empty one", [note + empty], {"news": "Failed"}),
             ("unused import", [unused], {"ruff-check": "Failed", "ruff-format": "Passed"}),
             ("badly formatted file", [badly], {"ruff-format": "Failed"}),
             ("F401 ignored in pyproject.toml", [unused + loosen], {"ruff-check": "Failed"})]
    by_name = {c.name: c for c in cfg.gate}
    ok = True
    with ImageScope(keep=False) as scope:
        with tempfile.TemporaryDirectory(prefix="blamingo-deps-") as tmp:
            write_dependency_files(cfg, paths.mirror, base, Path(tmp))
            image = ensure_image(cfg, paths.images, Path(tmp), scope, base_date(paths.mirror, base))
        assert image.state is ImageState.READY, image.detail[-300:]
        for label, patches, expected in cases:
            for name, want in expected.items():
                got = gate._run_check(cfg, paths, task, image.tag, by_name[name], patches, [], "known", scope)
                same = got["outcome"].value == want
                ok &= same
                print(f"{label} | {name}: {got['outcome'].value}, expected {want} "
                      f"{'as expected' if same else 'NOT EXPECTED'} | {got['output_tail'][-200:]!r}", flush=True)
    print("KNOWN ANSWER HOLDS" if ok else "KNOWN ANSWER FAILS")


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]))
