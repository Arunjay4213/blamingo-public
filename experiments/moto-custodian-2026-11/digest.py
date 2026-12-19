"""One short block per failed attempt of a label: files against the gold files, test calls, final message, hidden tests.

Usage: python3 -I digest.py <run dir> <label> [task numbers...] [unblind]
Reads only. A label that starts with `heldout` is refused without `unblind`.
"""
import json
import re
import sys
from pathlib import Path


def files_of(patch: str) -> list[str]:
    return re.findall(r"^diff --git a/(\S+)", patch or "", re.M)


def main() -> None:
    run, label, rest = Path(sys.argv[1]), sys.argv[2], sys.argv[3:]
    if label.startswith("heldout") and "unblind" not in rest:
        sys.exit("held-out label: pass `unblind` once the diagnosed patch is frozen")
    wanted = {r for r in rest if r.isdigit()}
    for path in sorted((run / "tasks").glob("*.json")):
        task = json.loads(path.read_text())
        number = task["id"].rsplit("-", 1)[1]
        if wanted and number not in wanted:
            continue
        failed = [a for a in task.get("attempts", []) if a["label"] == label and a["status"].get("outcome") == "Fail"]
        if not failed:
            continue
        gold = files_of(task["gold_patch"])
        print("=" * 100)
        print(f"TASK {number} [{task['prompt']['source']}] {task['prompt']['title']}")
        print(f"  gold files ({len(gold)}): {gold[:8]}; tests_to_run: {task['tests_to_run']}")
        for a in failed:
            measures = a.get("measures") or {}
            mine = files_of(a.get("diff"))
            print(f"-- #{a['number']} {a['id']} turns {measures.get('turns')} {measures.get('subtype')} "
                  f"${(a['cost'].get('usd') or 0):.4f} {a.get('wall_seconds', 0):.0f}s; {a['status'].get('detail')}")
            print(f"   agent files ({len(mine)}): {mine[:8]}; gold files not touched: {[g for g in gold if g not in mine][:8]}")
            for c in a.get("test_calls", []):
                tail = c.get("output_tail", "").strip().splitlines()
                print(f"   CALL {' '.join(c['args'])[:150]} -> {c['end']} {c['seconds']:.0f}s | {tail[-1][:120] if tail else ''}")
            print("   FINAL:", " ".join(str((a.get("agent_output") or {}).get("result")).split())[:500])
            tail = (a.get("grade_check") or {}).get("log_tail", "")
            lines = [l for l in tail.splitlines()
                     if l.startswith(("E ", "FAILED", "ERROR")) or re.search(r"\d+ (passed|failed|error)", l)]
            seen = []
            for line in lines:
                if line not in seen:
                    seen.append(line)
            for line in seen[:10]:
                print("   HIDDEN:", line[:230])


if __name__ == "__main__":
    main()
