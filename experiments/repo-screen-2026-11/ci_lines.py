"""Print the lines of a repo's CI summary (runs/ci/<slug>.txt) that the pytest and offline judgement turns on:
file headings, service containers, secrets other than the default token, and the test commands."""
import re
import sys
from pathlib import Path

KEEP = re.compile(r"^## |services:|postgres|redis|mysql|mongo|rabbit|kafka|secrets\.|pytest|tox -e|nox |"
                  r"network|socket|--run-|-m ", re.I)
DROP = re.compile(r"secrets\.GITHUB_TOKEN|secrets\.CODECOV", re.I)

for name in sys.argv[1:]:
    path = Path(__file__).resolve().parent / "runs" / "ci" / f"{name.replace('/', '__')}.txt"
    print(f"=== {name}")
    lines = [ln for ln in path.read_text().splitlines() if KEEP.search(ln) and not DROP.search(ln)]
    print("\n".join(lines[:90]))
