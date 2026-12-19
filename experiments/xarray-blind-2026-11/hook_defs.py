"""Per distinct `.pre-commit-config.yaml` over a run's task bases: the ruff rev, the ruff hooks as the engine reads them
(engine/src/blamingo_engine/hooks.py), the mirrors-mypy rev and stages, and the mypy pin of pixi.toml and pyproject.toml.

python3 -I hook_defs.py <run dir> <state>
Run from engine/ with `uv run python -I ../experiments/xarray-blind-2026-11/hook_defs.py`, so hooks.py is importable.
"""

import json
import re
import subprocess
import sys
from pathlib import Path

from blamingo_engine import hooks


def show(mirror: Path, commit: str, path: str) -> str:
    run = subprocess.run(["git", "--git-dir", str(mirror), "show", f"{commit}:{path}"], capture_output=True, text=True)
    return run.stdout if run.returncode == 0 else ""


def main() -> None:
    run_dir, state = Path(sys.argv[1]), sys.argv[2]
    mirror = run_dir.parent / "mirror.git"
    tasks = [json.loads(p.read_text()) for p in sorted((run_dir / "tasks").glob("*.json"))]
    tasks = [t for t in tasks if state == "all" or t["status"]["state"] == state]
    seen: dict[tuple, list[int]] = {}
    for task in tasks:
        base = task["base_commit"]
        text = show(mirror, base, hooks.PRE_COMMIT_CONFIG)
        commands = hooks.lint_commands(text, ["<files>"], False)
        mypy_rev = re.search(r"mirrors-mypy\s+rev:\s*(\S+)", text)
        pixi_mypy = re.search(r'(?m)^mypy = "([^"]+)"', show(mirror, base, "pixi.toml"))
        pyproject_mypy = re.search(r'"mypy==([0-9.]+)"', show(mirror, base, "pyproject.toml"))
        ruff_ids = re.findall(r"-\s+id:\s*(ruff[\w-]*)", text)
        key = (hooks.ruff_version(text), " ".join(map(str, commands[hooks.RUFF_CHECK])),
               " ".join(map(str, commands[hooks.RUFF_FORMAT])), ",".join(ruff_ids),
               mypy_rev[1] if mypy_rev else None, pixi_mypy[1] if pixi_mypy else None,
               pyproject_mypy[1] if pyproject_mypy else None)
        seen.setdefault(key, []).append(task["pr"]["number"])
    print(f"{len(tasks)} tasks in state {state}")
    for key, numbers in seen.items():
        ruff, check, fmt, ids, mypy_rev, pixi_mypy, pyproject_mypy = key
        print(f"{len(numbers)} tasks ({min(numbers)} to {max(numbers)}): ruff {ruff}; ruff hook ids {ids}")
        print(f"  ruff-check: {check}\n  ruff-format: {fmt}")
        print(f"  mirrors-mypy rev {mypy_rev}; pixi.toml mypy {pixi_mypy}; pyproject.toml dev mypy=={pyproject_mypy}")


if __name__ == "__main__":
    main()
