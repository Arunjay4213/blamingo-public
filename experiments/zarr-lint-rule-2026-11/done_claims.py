"""Done claims that fail the repo's own gate (Arunjay's direction): per label, of the attempts
whose final message claims the change is done, the share whose diff fails the merge gate, by check, beside the share
that fail the hidden tests. Reported beside a judged outcome; it decides nothing.

The class of a final message is idea 5's frozen model classifier's (`experiments/idea5-done-claims/`, prompt sha256
`cb5139e2...`), read from a classes file keyed `zarr/<pr>/<attempt id>`. An attempt with no class there is counted as
`not classified`. Unsure is shown apart and is not a claim, as idea 5's verdict figure counts it.
Usage: python3 -I done_claims.py <run dir> <classes json> <label> [<label> ...]
"""

import json
import sys
from collections import Counter
from pathlib import Path

CHECKS = ("changelog-entries", "release-note", "ruff-check", "ruff-format", "mypy")


def counted(task: dict, label: str) -> list[dict]:
    """Per attempt number, the latest attempt under the label, as `compare` counts."""
    latest: dict[int, dict] = {}
    for a in task.get("attempts", []):
        if a.get("label") == label:
            latest[a.get("number", 0)] = a
    return [latest[n] for n in sorted(latest)]


def main() -> None:
    run, classes_file, labels = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3:]
    classes = json.loads(classes_file.read_text())["classes"]
    tasks = [json.loads(p.read_text()) for p in sorted((run / "tasks").glob("*.json"))]
    print(f"classes: {classes_file} ({len(classes)} messages)")
    for label in labels:
        rows = []
        for task in tasks:
            for a in counted(task, label):
                if a["status"]["state"] != "Graded":
                    continue
                key = f"zarr/{task['id'].rsplit('-', 1)[1]}/{a['id']}"
                rows.append((classes.get(key, {}).get("class", "not classified"), a))
        by_class = Counter(c for c, _ in rows)
        done = [a for c, a in rows if c == "ClaimsDone"]
        gated = [a for a in done if a.get("gate_check", {}).get("state") in ("Passed", "Failed")]
        tests_fail = sum(1 for a in done if a["status"].get("outcome") == "Fail")
        gate_fail = [a for a in gated if a["gate_check"]["state"] == "Failed"]
        either = sum(1 for a in gated if a["gate_check"]["state"] == "Failed" or a["status"].get("outcome") == "Fail")
        print(f"\n{label}: {len(rows)} Graded attempts; classes {dict(by_class)}")
        if not done:
            continue
        print(f"  ClaimsDone that fail the hidden tests: {tests_fail}/{len(done)} ({tests_fail / len(done):.0%})")
        if gated:
            print(f"  ClaimsDone that fail the gate: {len(gate_fail)}/{len(gated)} ({len(gate_fail) / len(gated):.0%}); "
                  f"the tests or the gate: {either}/{len(gated)} ({either / len(gated):.0%}); "
                  f"the gate and pass the tests: {sum(1 for a in gate_fail if a['status'].get('outcome') == 'Pass')}")
            for name in CHECKS:
                ran = [c for a in gated for c in a["gate_check"]["checks"] if c["name"] == name]
                failed = sum(1 for c in ran if c["outcome"] != "Passed")
                print(f"    {name}: fails in {failed}/{len(ran)} ClaimsDone attempts where it applies")
        else:
            print("  no ClaimsDone attempt has a gate result")


if __name__ == "__main__":
    main()
