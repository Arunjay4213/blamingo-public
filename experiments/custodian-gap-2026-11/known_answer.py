"""Known answer for cloud-custodian's two gate checks, with the engine's own `gate._run_check`, on one task's base.

`uv run python ../experiments/custodian-gap-2026-11/known_answer.py <run dir> <pull request number>`, from `engine/`.
Planted diffs, each expected outcome fixed here before the run:
- no change: ruff and black pass;
- an unused import and a line of 120 characters in a c7n source file: ruff fails (F401, E501), black passes;
- a badly formatted line in a file black checks (tools/c7n_left): black fails;
- an edit to pyproject.toml that turns ruff's rules off, beside the unused import: ruff still fails (config_paths).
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
    tail = old[-1]
    body = f" {tail}\n" + "".join(f"+{line}\n" for line in extra)
    return f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -{n},1 +{n},{1 + len(extra)} @@\n{body}"


def main(run: str, number: int) -> None:
    cfg = load_repo_config("cloud-custodian/cloud-custodian")
    paths = RunPaths(Path(run))
    task = next(t for t in load_tasks(paths) if t["pr"]["number"] == number)
    base = task["base_commit"]
    unused = added_file("c7n/planted_known.py", ["import os", "", "", "X = '" + "x" * 110 + "'"])
    badly = added_file("tools/c7n_left/c7n_left/planted_known.py", ["x = {  'a':1 }"])
    loosen = appended(paths.mirror, base, "pyproject.toml", ["", "[tool.ruff.lint.per-file-ignores]", '"c7n/*" = ["F", "E"]'])
    cases = [("no change", [], {"ruff": "Passed", "black": "Passed"}),
             ("unused import, long line", [unused], {"ruff": "Failed", "black": "Passed"}),
             ("black-checked file badly formatted", [badly], {"black": "Failed"}),
             ("rules turned off in pyproject.toml", [unused + loosen], {"ruff": "Failed"})]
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
