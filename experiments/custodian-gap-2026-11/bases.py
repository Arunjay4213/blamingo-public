"""What cloud-custodian's CI lint job runs at each Validated base commit of a stored run, read from the base's own files.

`python3 -I bases.py <run dir>` prints each distinct form, with the number of bases and pull requests that have it:
the Lint job's install and run steps in ci.yml, the `lint` target and `FMT_SET` of the Makefile, the `[tool.black]`
and `[tool.ruff]` tables of pyproject.toml, whether a pre-commit config exists, and the locked ruff and black.
"""
import glob
import json
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path


def show(mirror: Path, commit: str, path: str) -> str:
    out = subprocess.run(["git", "--git-dir", str(mirror), "show", f"{commit}:{path}"], capture_output=True, text=True)
    return out.stdout if out.returncode == 0 else ""


def block(text: str, start: str) -> str:
    """The lines from one that starts with `start` to the next blank line or table."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.startswith(start):
            out = [line]
            for nxt in lines[i + 1:]:
                if not nxt.strip() or (nxt.startswith("[") and not nxt.startswith(start)) or re.match(r"^\S+:", nxt):
                    break
                out.append(nxt)
            return "\n".join(out)
    return "(none)"


def locked(lock: str, name: str) -> str:
    found = re.search(rf'\nname = "{name}"\nversion = "([^"]+)"', lock)
    return found.group(1) if found else "(none)"


def main(run: str) -> None:
    run_dir = Path(run)
    mirror = run_dir.parent / "mirror.git"
    forms: dict[str, dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))
    bases = set()
    for f in sorted(glob.glob(f"{run}/tasks/*.json")):
        task = json.load(open(f))
        if task["status"]["state"] != "Validated":
            continue
        base, number = task["base_commit"], task["pr"]["number"]
        bases.add(base)
        ci, make, pyproject = show(mirror, base, ".github/workflows/ci.yml"), show(mirror, base, "Makefile"), \
            show(mirror, base, "pyproject.toml")
        lint_job = ci[ci.find("  Lint:"):ci.find("\n  Analyzer:")]
        steps = "\n".join(line.strip() for line in lint_job.splitlines()
                          if re.search(r"uv sync|make lint|actionlint|terraform_version", line))
        part = {
            "ci.yml Lint job": steps,
            "Makefile lint": block(make, "lint:"),
            "Makefile FMT_SET": next((line for line in make.splitlines() if line.startswith("FMT_SET")), "(none)"),
            "[tool.black]": block(pyproject, "[tool.black]"),
            "[tool.ruff] and lint": block(pyproject, "[tool.ruff]") + "\n" + block(pyproject, "[tool.ruff.lint]"),
            "pre-commit config": "yes" if show(mirror, base, ".pre-commit-config.yaml") else "no",
            "locked ruff, black": f"{locked(show(mirror, base, 'uv.lock'), 'ruff')}, "
                                  f"{locked(show(mirror, base, 'uv.lock'), 'black')}",
        }
        for key, value in part.items():
            forms[key][value].append(number)
    print(f"{len(bases)} base commits")
    for key, values in forms.items():
        print(f"== {key}: {len(values)} forms")
        for value, numbers in values.items():
            print(f"-- {len(numbers)} tasks, {min(numbers)} to {max(numbers)}")
            print("   " + value.replace("\n", "\n   "))


if __name__ == "__main__":
    main(sys.argv[1])
