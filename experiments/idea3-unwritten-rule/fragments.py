"""The release-note fragments at the base commits of the used tasks, for the removal list of version 2.

Usage: python fragments.py <mirror.git> <tasks.json> [--write FILE]

A fragment is `changes/<n>.<type>.md` or `packages/<p>/changes/<n>.<type>.md`. Some are named after a used task's own
pull request, such as `changes/4128.feature.md`, present at bases after 4128 merged. Before #177 Grade left every listed
path out of the agent's diff at every task, which would have dropped the agent's own note of that name; the script
prints, per used base, the fragments the base has that are named after a Validated task. --write writes every fragment.
"""

import json
import re
import subprocess
import sys
from pathlib import Path

# Every file of a changes/ folder is a fragment but its README and .gitignore; towncrier also writes a counter into
# the name when one pull request has several notes of a type, as `4222.removal.2.md`.
CHANGES_FILE = re.compile(r"^(packages/[^/]+/)?changes/[^/]+$")
KEPT = {"README.md", ".gitignore"}
NUMBER = re.compile(r"/?(\d+)\.[^/]+$")


def at(mirror: Path, commit: str) -> list[str]:
    out = subprocess.run(["git", "--git-dir", str(mirror), "ls-tree", "-r", "--name-only", commit],
                         capture_output=True, text=True, check=True).stdout
    return [p for p in out.splitlines() if CHANGES_FILE.match(p) and p.rsplit("/", 1)[-1] not in KEPT]


def main() -> None:
    mirror, tasks = Path(sys.argv[1]), json.loads(Path(sys.argv[2]).read_text())
    used = [t for t in tasks if t["used"]]
    own = {t["number"] for t in tasks}
    per_task = {t["id"]: at(mirror, t["base_commit"]) for t in used}
    every = sorted({p for found in per_task.values() for p in found})
    named_after_task = [p for p in every if (m := NUMBER.search(p)) and int(m[1]) in own]
    print(f"{len(every)} fragments over {len(used)} used bases; {len(named_after_task)} named after a Validated task's "
          f"pull request: {' '.join(named_after_task)}")
    for t in used:
        left = [p for p in per_task[t["id"]] if p in named_after_task]
        print(f"{t['number']} {t['set']:<8} fragments {len(per_task[t['id']]):>2}, named after a task {len(left)}: "
              f"{' '.join(left) or '-'}")
    if "--write" in sys.argv:
        first = (Path(__file__).parents[2] / "engine/variants/zarr-unwritten.remove").read_text()
        docs = [line for line in first.splitlines() if line.strip() and not line.startswith("#")]
        Path(sys.argv[sys.argv.index("--write") + 1]).write_text("\n".join([
            "# zarr-python as a stand-in for a company repo where the release-note rule is not written down, version 2",
            "# (idea 3 of issue #147, issue of version 2 named in experiments/idea3-unwritten-rule/README.md).",
            "# The files of zarr-unwritten.remove, then every release-note fragment in changes/ and packages/*/changes/",
            "# at any used base commit, as in a towncrier repo right after a release. Written by fragments.py.",
            "# The CI and config that enforce or build release notes stay.",
            *docs, *every]) + "\n")


if __name__ == "__main__":
    main()
