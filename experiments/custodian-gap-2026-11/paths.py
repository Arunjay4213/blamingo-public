"""Which kinds of file the human change touches and opus-working's attempts do not, on the same working tasks.

Reads the stored task files only: `uv run python -I paths.py <run dir> <label>` in `engine/`.
A change is the human's gold and test patch, or an attempt's stored diff; the attempts are the engine's counted Graded
ones (`states.counted_graded`), so a grade made before its task was validated again is left out.
"""
import glob
import json
import re
import sys
from collections import Counter

from blamingo_engine.states import counted_graded

KINDS = {
    "resource-map": lambda p: p.endswith("resources/resource_map.py"),
    "recorded-data": lambda p: p.startswith(("tests/data/placebo/", "tools/c7n_gcp/tests/data/flights/",
                                             "tools/c7n_azure/tests_azure/cassettes/")),
    "other-test-data": lambda p: p.startswith(("tests/data/", "tools/c7n_gcp/tests/data/"))
    and not p.startswith(("tests/data/placebo/", "tools/c7n_gcp/tests/data/flights/")),
    "terraform": lambda p: p.endswith((".tf", ".tfvars")) or "/terraform/" in p,
    "test_policy.py": lambda p: p == "tests/test_policy.py",
    "docs": lambda p: p.startswith("docs/"),
}


def paths(patch: str) -> list[str]:
    return re.findall(r"^diff --git a/(\S+) b/", patch or "", re.M)


def main(run: str, label: str) -> None:
    rows = []
    missed_source = Counter()
    for f in sorted(glob.glob(f"{run}/tasks/*.json")):
        task = json.load(open(f))
        if task["status"]["state"] != "Validated":
            continue
        attempts = counted_graded(task, label)
        if not attempts:
            continue
        human = paths(task["gold_patch"]) + paths(task["test_patch"])
        agents = [paths(a.get("diff", "")) for a in attempts]
        rows.append((task["pr"]["number"], human, agents))
        touched = set().union(*map(set, agents))
        for p in paths(task["gold_patch"]):
            if p not in touched:
                missed_source[re.sub(r"[^/]+$", "<file>", p) if not p.endswith("resource_map.py") else p] += 1
    n_attempts = sum(len(a) for _, _, a in rows)
    print(f"{label}: {len(rows)} working tasks, {n_attempts} Graded attempts (per attempt number the latest)")
    print(f"{'kind':16} {'human (tasks)':14} {'agent (attempts)':17} {'no attempt has it':18} an attempt lacks it")
    for kind, has in KINDS.items():
        h = [any(map(has, hp)) for _, hp, _ in rows]
        a = [[any(map(has, ap)) for ap in agents] for _, _, agents in rows]
        none = [n for (n, _, _), hk, ak in zip(rows, h, a) if hk and not any(ak)]
        some = [n for (n, _, _), hk, ak in zip(rows, h, a) if hk and not all(ak)]
        print(f"{kind:16} {sum(h):>2}/{len(rows):<11} {sum(map(sum, a)):>2}/{n_attempts:<14} "
              f"{len(none):<2} {' '.join(map(str, none)):15} {len(some):<2} {' '.join(map(str, some))}")
    print("gold-patch files no attempt of the task touches, by folder:")
    for where, count in missed_source.most_common():
        print(f"  {count:>3}  {where}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
