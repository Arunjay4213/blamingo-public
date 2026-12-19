"""Every number of the write-up, from the task files of a run folder. Reads only.

usage, in engine/: uv run python outcomes.py <run dir> [label] [older label]
A cell's attempt is the engine's counted one (`states.counted_attempts`), so a grade made before its task was validated
again shows as not graded.
"""
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath

from blamingo_engine.states import counted_attempts

RUN = Path(sys.argv[1])
LABEL = sys.argv[2] if len(sys.argv) > 2 else "opus-working"
OLDER = sys.argv[3] if len(sys.argv) > 3 else "baseline"
FIXED_LINE_START = "Make the change described above"


def area_of(path):
    parts = PurePosixPath(path).parts[:-1]
    return "/".join(parts[:2]) or "(top level)"


def areas(task):
    return sorted({area_of(c["path"]) for c in task["changes"] if c["kind"] == "source"})


def short(task_id):
    return task_id.rsplit("-", 1)[1]


def of_label(task, label):
    return [a for a in task.get("attempts", []) if a.get("label") == label]


def counted(task, label):
    return counted_attempts(task, label)


def letter(a):
    s = a["status"]
    return s["outcome"][0] if s["state"] == "Graded" else "-"


def mean(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def fmt(x, digits=2):
    return "-" if x is None else f"{x:.{digits}f}"


def version(attempt):
    path = RUN / attempt["files"]["transcript"]
    if not path.exists():
        return "NoTranscript"
    with path.open() as f:
        first = f.readline()
    try:
        return json.loads(first).get("claude_code_version", "NotInFirstLine")
    except json.JSONDecodeError:
        return "FirstLineNotJson"


def task_text(attempt):
    return attempt["prompt"].split(FIXED_LINE_START)[0].strip()


def effort_rows(name, attempts):
    turns = mean([(a.get("measures") or {}).get("turns") for a in attempts])
    cost = mean([a["cost"].get("usd") for a in attempts])
    calls = mean([len(a["shell_calls"]) for a in attempts if "shell_calls" in a])
    failed = mean([sum(1 for c in a["shell_calls"] if c["end"].get("code") != 0) for a in attempts if "shell_calls" in a])
    secs = mean([sum(c.get("seconds") or 0 for c in a["shell_calls"]) for a in attempts if "shell_calls" in a])
    wall = mean([a.get("wall_seconds") for a in attempts])
    total = mean([a.get("total_seconds") for a in attempts])
    print(f"  {name:28} n={len(attempts):3} cost ${fmt(cost, 4)} turns {fmt(turns, 1)} shell calls {fmt(calls)} "
          f"(not exit 0: {fmt(failed)}) shell s {fmt(secs, 1)} agent wall s {fmt(wall, 1)} total s {fmt(total, 1)}")


tasks = {}
for path in sorted((RUN / "tasks").glob("*.json")):
    t = json.loads(path.read_text())
    if of_label(t, LABEL) or of_label(t, OLDER):
        tasks[t["id"]] = t

mine = {i: t for i, t in tasks.items() if of_label(t, LABEL)}
every = [a for t in mine.values() for a in of_label(t, LABEL)]
cells = [(i, a) for i, t in mine.items() for a in counted(t, LABEL)]
graded = [(i, a) for i, a in cells if a["status"]["state"] == "Graded"]

print(f"label {LABEL}: {len(mine)} tasks, {len(every)} attempts, {len(cells)} cells, {len(graded)} graded")
print("states, every attempt:", dict(Counter(
    a["status"]["state"] + "(" + (a["status"].get("outcome") or a["status"].get("reason") or "") + ")" for a in every)))
print("settings:", {k: sorted({json.dumps(a.get(k), sort_keys=True) for a in every})
                    for k in ("agent", "model", "effort", "limits", "shell", "test_command_in_prompt", "environment", "variant", "instruction_files")})
print("models the sessions reported:", dict(Counter(m for a in every for m in (a.get("reported_models") or []))))
print("Claude Code version in the first transcript line:", dict(Counter(version(a) for a in every)))
print("task status:", dict(Counter(t["status"]["state"] for t in mine.values())))
print("prompt source:", dict(Counter(t["prompt"].get("source") for t in mine.values())))
print("tasks with fairness evidence left:", sum(bool(t.get("fairness_check", {}).get("evidence")) for t in mine.values()))
print("attempt start and end:", min(a["history"][0]["at"] for a in every), max(a["history"][-1]["at"] for a in every))

print("\nrounds (counted cells):")
for n in sorted({a["number"] for _, a in cells}):
    g = [a for _, a in graded if a["number"] == n]
    print(f"  round {n}: {sum(a['status']['outcome'] == 'Pass' for a in g)} of {len(g)} graded passed")
passed = sum(a["status"]["outcome"] == "Pass" for _, a in graded)
print(f"  all: {passed} of {len(graded)} passed, {len(graded) - passed} failed")

patterns = {i: "".join(letter(a) for a in counted(t, LABEL)) for i, t in mine.items()}
groups = defaultdict(list)
for i, p in patterns.items():
    groups[p].append(short(i))
print("\ntasks by pattern (round 1, round 2; - is not graded):")
for p in sorted(groups):
    print(f"  {p}: {len(groups[p])}: {' '.join(sorted(groups[p]))}")
print("  tasks with a pass:", sum("P" in p for p in patterns.values()), "of", len(patterns))
print("  tasks with a failed attempt:", sum("F" in p for p in patterns.values()))

print("\nper area (a task in two areas counts in both):")
by_area = defaultdict(list)
for i, t in mine.items():
    for ar in areas(t):
        by_area[ar].append(i)
for ar in sorted(by_area):
    g = [a for i, a in graded if i in by_area[ar]]
    ok = sum(a["status"]["outcome"] == "Pass" for a in g)
    tp = sum("P" in patterns[i] for i in by_area[ar])
    print(f"  {ar:18} tasks {tp}/{len(by_area[ar])} attempts {ok}/{len(g)}  "
          + " ".join(f"{short(i)}:{patterns[i]}" for i in sorted(by_area[ar])))

print("\nErrored attempts:")
for i, t in mine.items():
    for a in of_label(t, LABEL):
        if a["status"]["state"] == "Errored":
            print(f"  {short(i)} {a['id']} #{a['number']} {a['status']['reason']} {a['status'].get('detail')} "
                  f"cost {a['cost']['kind']} wall {a.get('wall_seconds')} shell calls {len(a.get('shell_calls', []))} replaces {a.get('replaces')}")

measured = [a["cost"]["usd"] for a in every if a["cost"]["kind"] == "Measured"]
print(f"\ncost: ${sum(measured):.4f} over {len(measured)} attempts with a measured cost, "
      f"{sum(a['cost']['kind'] != 'Measured' for a in every)} without; largest ${max(measured):.4f}, smallest ${min(measured):.4f}")
list_prices = [(a.get("measures") or {}).get("cost_at_list_prices_usd") for a in every]
print(f"cost at list prices, engine's own sum: ${sum(x for x in list_prices if x is not None):.4f}")
print("denied tool calls:", sum(len((a.get("measures") or {}).get("permission_denials") or []) for a in every),
      "; shell calls Refused:", sum(c["end"]["kind"] == "Refused" for a in every for c in a.get("shell_calls", [])),
      "; shell calls by end:", dict(Counter(c["end"]["kind"] for a in every for c in a.get("shell_calls", []))))
print("ended at the turn limit:", sum((a.get("measures") or {}).get("subtype") == "error_max_turns" for a in every),
      "; result subtypes:", dict(Counter(str((a.get("measures") or {}).get("subtype")) for a in every)))
print("largest turns:", max((a.get("measures") or {}).get("turns") or 0 for a in every))

print("\nmeans per attempt:")
effort_rows("every attempt", every)
effort_rows("graded", [a for _, a in graded])
effort_rows("graded Pass", [a for _, a in graded if a["status"]["outcome"] == "Pass"])
effort_rows("graded Fail", [a for _, a in graded if a["status"]["outcome"] == "Fail"])
print("  attempts with no shell call:", sum(1 for a in every if not a.get("shell_calls")))
setups = [a.get("setup") or {} for _, a in graded]
print("  graded attempts with a test run of their own:", sum(s.get("first_test_run_call") is not None for s in setups),
      "of", len(setups), "; with a missing-module call:", sum(bool(s.get("calls_with_missing_module")) for s in setups))

print("\nrun-set commands of the label:")
for rs in json.loads((RUN / "run.json").read_text())["run_sets"]:
    if any(arm.get("label") == LABEL for arm in rs.get("arms", [])):
        print(f"  {rs['at']} tasks {len(rs['tasks'])} rounds {rs['attempts']} jobs {rs['jobs']} cap ${rs['max_cost_usd']} "
              f"{rs['result']} finished {len(rs['attempts_finished'])} spent ${rs['spent_usd']:.4f} unknown {rs['unknown_cost_attempts']}")

older = {i: t for i, t in tasks.items() if of_label(t, OLDER)}
both = sorted(set(older) & set(mine))
print(f"\nbeside {OLDER}: {len(older)} tasks there, {len(mine)} here, {len(both)} in both")
print("  only in", OLDER + ":", " ".join(short(i) for i in sorted(set(older) - set(mine))),
      [older[i]["status"] for i in sorted(set(older) - set(mine))])
print("  only in", LABEL + ":", " ".join(short(i) for i in sorted(set(mine) - set(older))))
old_all = [a for t in older.values() for a in counted(t, OLDER)]
print(f"  {OLDER}, its whole list: {sum(letter(a) == 'P' for a in old_all)} of {sum(letter(a) != '-' for a in old_all)}")
o = [a for i in both for a in counted(older[i], OLDER)]
n = [a for i in both for a in counted(mine[i], LABEL)]
print(f"  on the {len(both)} tasks in both: {OLDER} {sum(letter(a) == 'P' for a in o)} of {sum(letter(a) != '-' for a in o)} graded attempts, "
      f"{LABEL} {sum(letter(a) == 'P' for a in n)} of {sum(letter(a) != '-' for a in n)}")
print(f"  tasks with a pass: {OLDER} {sum(any(letter(a) == 'P' for a in counted(older[i], OLDER)) for i in both)}, "
      f"{LABEL} {sum('P' in patterns[i] for i in both)}")
same_text = [i for i in both if task_text(of_label(older[i], OLDER)[0]) == task_text(of_label(mine[i], LABEL)[0])]
print(f"  tasks whose task text (before the fixed line) is the same in both labels: {len(same_text)} of {len(both)}")
for name, ids in (("same text", same_text), ("changed text", [i for i in both if i not in same_text])):
    o = [a for i in ids for a in counted(older[i], OLDER)]
    n = [a for i in ids for a in counted(mine[i], LABEL)]
    print(f"    {name}: {len(ids)} tasks; {OLDER} {sum(letter(a) == 'P' for a in o)} of {sum(letter(a) != '-' for a in o)}, "
          f"{LABEL} {sum(letter(a) == 'P' for a in n)} of {sum(letter(a) != '-' for a in n)}")
print("  per task (older pattern, this pattern, * where the task text changed):")
moved = Counter()
for i in both:
    op = "".join(letter(a) for a in counted(older[i], OLDER))
    np_ = patterns[i]
    moved[(op.count("P") > 0, "P" in np_)] += 1
    print(f"    {short(i)} {op} {np_}{'' if i in same_text else ' *'}")
print("  tasks (passed at least once in older, in this):", dict(moved))
print("  Claude Code version of", OLDER + ":", dict(Counter(version(a) for a in old_all)))
