"""On a scratch copy under /var/tmp only: make the named Rejected tasks of a tox run Candidates again, so that validate
checks them in the images of the new rule. The stored run is never touched."""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

run = Path(sys.argv[1])
assert str(run.resolve()).startswith("/var/tmp/"), f"not a scratch copy: {run}"
for pr in sys.argv[2:]:
    path = run / "tasks" / f"tox-dev__tox-{pr}.json"
    t = json.loads(path.read_text())
    assert t["status"]["state"] == "Rejected", (pr, t["status"])
    old = t["status"]
    t["status"] = {"state": "Candidate"}
    t.setdefault("history", []).append({"at": datetime.now(timezone.utc).isoformat(), "from": old,
                                        "to": t["status"], "by": "stored_reset.py on a scratch copy (issue #245)"})
    path.write_text(json.dumps(t, indent=2))
    print(pr, old["state"], old.get("reason"), "-> Candidate")
