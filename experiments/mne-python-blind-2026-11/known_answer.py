"""Known answer for mne-python's four gate checks, with the engine's own `gate._run_check`, on one task's base.

`uv run python ../experiments/mne-python-blind-2026-11/known_answer.py <run dir> <pull request number>`, from
`engine/`. N is the task's pull request number. Planted diffs, each expected outcome fixed here before the run:
- no change: changelog fails (no fragment); changelog-names, ruff-check and ruff-format pass;
- `doc/changes/dev/N.bugfix.rst` crediting `Eric Larson`_: changelog and changelog-names pass;
- a stub `doc/changes/dev/bugfix.rst`, which autofix.ci renames to N: changelog passes;
- a stub with a count, `doc/changes/dev/bugfix.2.rst`: changelog passes at a base with the rename-towncrier action;
- `doc/changes/dev/99999.bugfix.rst`, another number: changelog fails;
- `doc/changes/dev/N.fix.rst`, a type the base does not have: changelog fails;
- `N.bugfix.rst` crediting `Planted Nobody`_: changelog passes, changelog-names fails;
- the same with `.. _Planted Nobody:` added to doc/changes/names.inc: changelog-names passes;
- `mne/planted_unused.py` with an unused import: ruff-check fails, ruff-format passes;
- `mne/planted_doc.py`, a public function with no docstring: ruff-check fails (D103, the first entry);
- the same file as `examples/planted_doc.py`: ruff-check passes (the third entry ignores D103);
- `mne/planted_npy.py` using `np.float_`: ruff-check fails (NPY201, the second entry);
- the same file as `examples/planted_npy.py`: ruff-check passes (no entry for examples selects NPY201);
- a badly formatted `mne/planted_format.py`: ruff-format fails;
- the unused import, and pyproject.toml told to ignore F401 there: ruff-check still fails (config_paths).
Writes nothing in the run directory.
"""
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


def appended(mirror: Path, commit: str, path: str, extra: list[str]) -> str:
    old = subprocess.run(["git", "--git-dir", str(mirror), "show", f"{commit}:{path}"],
                         capture_output=True, text=True, check=True).stdout.splitlines()
    n = len(old)
    body = f" {old[-1]}\n" + "".join(f"+{line}\n" for line in extra)
    return f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -{n},1 +{n},{1 + len(extra)} @@\n{body}"


def main(run: str, number: int) -> None:
    cfg = load_repo_config("mne-tools/mne-python")
    paths = RunPaths(Path(run))
    task = next(t for t in load_tasks(paths) if t["pr"]["number"] == number)
    base = task["base_commit"]
    dev = "doc/changes/dev"
    good = added_file(f"{dev}/{number}.bugfix.rst", ["Planted fragment for the known answer, by `Eric Larson`_."])
    stub = added_file(f"{dev}/bugfix.rst", ["Planted stub for the known answer, by `Eric Larson`_."])
    counted = added_file(f"{dev}/bugfix.2.rst", ["Planted counted stub, by `Eric Larson`_."])
    other = added_file(f"{dev}/99999.bugfix.rst", ["Planted fragment of another number, by `Eric Larson`_."])
    wrong_type = added_file(f"{dev}/{number}.fix.rst", ["Planted fragment of no configured type."])
    nobody = added_file(f"{dev}/{number}.bugfix.rst", ["Planted fragment, by `Planted Nobody`_."])
    named = appended(paths.mirror, base, "doc/changes/names.inc", [".. _Planted Nobody: https://github.com/planted"])
    unused = added_file("mne/planted_unused.py", ['"""Planted module."""', "", "import os"])
    undocumented = ['"""Planted module."""', "", "", "def planted():", "    return 1"]
    npy = ['"""Planted module."""', "", "import numpy as np", "", "X = np.float_"]
    badly = added_file("mne/planted_format.py", ['"""Planted module."""', "", "X = {  'a':1 }"])
    loosen = appended(paths.mirror, base, "pyproject.toml", ["", "[tool.ruff.lint.per-file-ignores]",
                                                             '"mne/planted_unused.py" = ["F401"]'])
    cases = [("no change", [], {"changelog": "Failed", "changelog-names": "Passed", "ruff-check": "Passed",
                                "ruff-format": "Passed"}),
             ("numbered fragment", [good], {"changelog": "Passed", "changelog-names": "Passed"}),
             ("stub by type", [stub], {"changelog": "Passed"}),
             ("stub by type and count", [counted], {"changelog": "Passed"}),
             ("fragment of another number", [other], {"changelog": "Failed"}),
             ("fragment of an unknown type", [wrong_type], {"changelog": "Failed"}),
             ("credit with no link target", [nobody], {"changelog": "Passed", "changelog-names": "Failed"}),
             ("credit with its link target", [nobody + named], {"changelog-names": "Passed"}),
             ("unused import in mne/", [unused], {"ruff-check": "Failed", "ruff-format": "Passed"}),
             ("no docstring in mne/", [added_file("mne/planted_doc.py", undocumented)], {"ruff-check": "Failed"}),
             ("no docstring in examples/", [added_file("examples/planted_doc.py", undocumented)],
              {"ruff-check": "Passed"}),
             ("np.float_ in mne/", [added_file("mne/planted_npy.py", npy)], {"ruff-check": "Failed"}),
             ("np.float_ in examples/", [added_file("examples/planted_npy.py", npy)], {"ruff-check": "Passed"}),
             ("badly formatted file", [badly], {"ruff-format": "Failed"}),
             ("F401 ignored in pyproject.toml", [unused + loosen], {"ruff-check": "Failed"})]
    by_name = {c.name: c for c in cfg.gate}
    ok = True
    with ImageScope(keep=False) as scope:
        with tempfile.TemporaryDirectory(prefix="blamingo-deps-") as tmp:
            write_dependency_files(cfg, paths.mirror, base, Path(tmp))
            image = ensure_image(cfg, paths.images, Path(tmp), scope)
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
