"""The known answer of the task-like count: this screen's path rule against tox's stored Mine run, pull request by
pull request. Mine's "task-like" is a task that is not Rejected for NoTestChange, NoSourceChange or OtherBaseBranch.
Reads the stored run only."""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
STRUCTURAL = {"NoTestChange", "NoSourceChange", "OtherBaseBranch"}

tasks_dir = Path(sys.argv[1])
mine = {}
for f in tasks_dir.glob("*.json"):
    task = json.loads(f.read_text())
    status = task["status"]
    mine[task["pr"]["number"]] = (task["pr"].get("base_ref"), status.get("reason"))
screen = {r["number"]: r for r in json.loads((HERE / "runs" / "calibrate-tox.json").read_text())}

on_main = {n for n, (base, _) in mine.items() if base == "main"}
mine_task_like = {n for n, (base, reason) in mine.items() if base == "main" and reason not in STRUCTURAL}
screen_task_like = {n for n, r in screen.items() if r["task_like"]}
print(f"Mine: {len(mine)} merged, {len(on_main)} into main, {len(mine_task_like)} task-like")
print(f"screen: {len(screen)} merged into main, {len(screen_task_like)} task-like")
print(f"merged in screen only: {sorted(set(screen) - on_main)}; in Mine only: {sorted(on_main - set(screen))}")
print(f"task-like in both: {len(mine_task_like & screen_task_like)}")
for n in sorted(screen_task_like - mine_task_like):
    print(f"  screen only {n}: Mine {mine.get(n)}, screen {screen[n]['test_modules']} test modules, "
          f"{screen[n]['source_files']} source files")
for n in sorted(mine_task_like - screen_task_like):
    print(f"  Mine only {n}: screen {screen.get(n)}")
