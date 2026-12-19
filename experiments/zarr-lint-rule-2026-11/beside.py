"""Figures reported beside the judged outcome, per label: gate fails by check, mean turns, and attempts that ran the
tests through `uv run` (in the CI lint environment, which lacks the test extras; the proof reader's point), with their
hidden-test outcome. Reads only. Usage: python3 -I beside.py <run dir> <label> [<label> ...]"""

import json
import re
import sys
from collections import Counter
from pathlib import Path

UV_PYTEST = re.compile(r"\buv run\b[^\n;|&]*\bpytest\b")

run, labels = Path(sys.argv[1]), sys.argv[2:]
tasks = [json.loads(p.read_text()) for p in sorted((run / "tasks").glob("*.json"))]
for label in labels:
    graded = [a for t in tasks for a in t.get("attempts", []) if a.get("label") == label and a["status"]["state"] == "Graded"]
    fails = Counter(c["name"] for a in graded for c in a["gate_check"]["checks"] if c["outcome"] != "Passed")
    turns = [a["measures"]["turns"] for a in graded if a.get("measures", {}).get("turns") is not None]
    uv = [a for a in graded if any(UV_PYTEST.search(c.get("line", "")) for c in a.get("shell_calls", []))]
    print(f"{label}: {len(graded)} Graded; gate fails by check {dict(fails)}; "
          f"mean turns {sum(turns) / len(turns):.1f} over {len(turns)}; "
          f"ran pytest through `uv run`: {len(uv)}, of which hidden tests Pass {sum(a['status']['outcome'] == 'Pass' for a in uv)}")
