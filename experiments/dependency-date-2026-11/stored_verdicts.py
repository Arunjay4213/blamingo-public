"""Per task: the verdict on the scratch copy beside the stored one, with each check's outcome, how its container ended
and its seconds, the image key, and the reason of a rejection."""
import json
import re
import sys
from pathlib import Path

copy, stored = Path(sys.argv[1]), Path(sys.argv[2])


def checks(t: dict) -> str:
    return " ".join(f"{c['name']}={c['outcome']}/{(c.get('run') or {}).get('kind')}/{c.get('seconds', 0):.0f}s"
                    for c in t["validation"].get("checks", []))


def verdict(t: dict) -> str:
    s = t["status"]
    return f"{s['state']}({s['reason']})" if s.get("reason") else s["state"]


for pr in sys.argv[3:]:
    name = f"tasks/tox-dev__tox-{pr}.json"
    new, old = json.loads((copy / name).read_text()), json.loads((stored / name).read_text())
    print(f"{pr}: stored {verdict(old)} [{checks(old)}] key {old['validation']['image']['key'][:16]}")
    print(f"      now {verdict(new)} [{checks(new)}] key {new['validation']['image']['key'][:16]}")
    detail = re.sub(r"\x1b\[[0-9;]*m", "", new["status"].get("detail") or "").replace("\n", " ")
    if detail:
        print(f"      detail: {detail[:240]}")
    if new["status"]["state"] == "Validated":
        gate = ", ".join(f"{c['name']} {c['human']['outcome']}" + (f" ({c['dropped']})" if c.get("dropped") else "")
                         for c in new.get("gate", {}).get("checks", []))
        print(f"      human change at the gate: {gate}; fixed tests {len(new['validation']['fixed_tests']['tests'])}")
