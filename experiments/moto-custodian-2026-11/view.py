"""Show one task and its attempts, for reading failures and flips. Reads only.

Usage: python3 -I view.py <run dir> <pull request number> <label or ""> [prompt] [gold] [test] [calls] [files] [result] [diff] [grade] [gradefull] [nNNNN]
nNNNN caps each long text at NNNN characters (default 3000).
"""
import json
import re
import sys
from pathlib import Path


def main() -> None:
    run, number, label, what = Path(sys.argv[1]), sys.argv[2], sys.argv[3], set(sys.argv[4:])
    cap = int(next((w[1:] for w in what if re.fullmatch(r"n\d+", w)), "3000"))
    task = json.loads(next((run / "tasks").glob(f"*-{number}.json")).read_text())
    print("TASK", number, task["base_commit"], task["prompt"]["title"])
    if "prompt" in what:
        print(task["prompt"]["body"][:cap])
    if "gold" in what:
        print("GOLD PATCH\n" + task["gold_patch"][:cap * 2])
    if "test" in what:
        print("TEST PATCH\n" + task["test_patch"][:cap * 2])
    for a in task["attempts"]:
        if label and a["label"] != label:
            continue
        if a["label"].startswith("heldout") and "unblind" not in what:
            # Held-out outcomes stay unread until the diagnosed patch is frozen; pass `unblind` after that.
            continue
        measures = a.get("measures") or {}
        print("-" * 70)
        print(a["id"], a["label"], f"#{a['number']}", a["status"], "turns", measures.get("turns"), measures.get("subtype"),
              a["cost"], a.get("wall_seconds"))
        if "calls" in what:
            for c in a.get("test_calls", []):
                tail = c.get("output_tail", "").strip().splitlines()
                print("  CALL", c["args"], c["end"], c["seconds"], tail[-1][:150] if tail else "")
        if "files" in what:
            print("FILES:", re.findall(r"^diff --git a/(\S+)", a.get("diff") or "", re.M))
        if "result" in what:
            print("FINAL MESSAGE:", str((a.get("agent_output") or {}).get("result"))[:cap])
        if "diff" in what:
            print("DIFF:\n" + (a.get("diff") or "")[:cap * 2])
        if "grade" in what:
            tail = (a.get("grade_check") or {}).get("log_tail", "")
            lines = [l for l in tail.splitlines() if l.startswith(("E ", "FAILED", "ERROR")) or re.search(r"\d+ (passed|failed)|rror", l)]
            print("HIDDEN TESTS:")
            print("\n".join(l[:260] for l in lines[:25]))
        if "gradefull" in what:
            print("HIDDEN TEST LOG TAIL:\n" + (a.get("grade_check") or {}).get("log_tail", "")[-cap:])


if __name__ == "__main__":
    main()
