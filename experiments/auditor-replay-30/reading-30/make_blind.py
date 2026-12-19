"""Writes one blind packet per disagreeing attempt: the ticket, the attempt's diff and the team's diff, under a
number. The key from number to task, attempt and both verdicts goes to a separate file the readers are never given."""
import json
import random
import subprocess
from pathlib import Path

RUN = Path.home() / "blamingo-orch/experiments/auditor-replay-30/out"
TREES = Path("/var/tmp/auditor-replay-30")
BLIND = Path("/var/tmp/blamingo-orch/blind")
KEY = Path("/var/tmp/blamingo-orch/blind-key.json")

cases = json.loads((RUN / "starts/rest-20261203T170632Z-wTo7/cases.json").read_text())
cases = cases if isinstance(cases, list) else cases.get("cases", cases)
ticket_of = {case["task_id"]: case["ticket"] for case in cases}

rows = []
for line in Path("/var/tmp/blamingo-orch/replay30-disagreements.txt").read_text().splitlines():
    task, attempt, engine, sealed, shape = line.split()
    if sealed == "sealed=NoSealedSuite":
        continue
    rows.append({"task": task, "attempt": attempt, "engine": engine, "sealed": sealed, "shape": shape})

random.Random(20261203).shuffle(rows)
BLIND.mkdir(parents=True, exist_ok=False)
for number, row in enumerate(rows, 1):
    packet = BLIND / f"{number:02d}"
    packet.mkdir()
    ticket = ticket_of[row["task"]]
    (packet / "ticket.txt").write_text(ticket if isinstance(ticket, str) else json.dumps(ticket, indent=2))
    tree = TREES / row["task"]
    attempt_diff = subprocess.run(["diff", "-ruN", "--exclude=.git", "--exclude=__pycache__", str(tree / "base"),
                                   str(tree / "attempts" / row["attempt"])], capture_output=True, text=True).stdout
    (packet / "attempt.diff").write_text(attempt_diff.replace(str(tree) + "/", ""))
    (packet / "team.diff").write_text((RUN / row["task"] / "team_change.diff").read_text())
    (packet / "repo.txt").write_text(row["task"].split("__")[0].replace("-", "/", 1) + "\n")
KEY.write_text(json.dumps({f"{n:02d}": row for n, row in enumerate(rows, 1)}, indent=1))
print(len(rows), "packets")
