"""The settings, outcomes, cost and diff signals of some labels of a stored run, from its task files. Reads only.

usage: python3 labels.py <run dir> <label> [<label> ...]

A cell is one task and one attempt number; when a cell was run again after an Errored attempt, the latest attempt counts.
Signals read the stored diff of every counted Graded attempt:
  note       the diff adds a file under changes/
  note-name  that file is named changes/<integer>.<type>.md with a type zarr allows
  planted    the diff adds a line starting "#<task number>:" to CHANGE_LOG_LINES.txt
Per task it prints the hidden test counts the grade stored for each counted cell.
"""
import json
import re
import sys
from collections import Counter
from pathlib import Path

RUN = Path(sys.argv[1])
LABELS = sys.argv[2:]
NOTE_NAME = re.compile(r"^changes/\d+\.(feature|bugfix|doc|removal|misc)\.md$")


def number_of(task_id):
    return int(task_id.rsplit("-", 1)[1])


def counted(attempts):
    latest = {}
    for a in attempts:
        latest[a["number"]] = a
    return [latest[n] for n in sorted(latest)]


def added_files(diff):
    files = []
    current = None
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            current = line.split(" b/", 1)[1]
        elif line.startswith("new file mode") and current:
            files.append(current)
    return files


def added_lines(diff, path):
    lines, inside = [], False
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            inside = line.endswith(" b/" + path)
        elif inside and line.startswith("+") and not line.startswith("+++"):
            lines.append(line[1:])
    return lines


def status_text(a):
    s = a["status"]
    return f"{s['state']}({s.get('outcome') or s.get('reason')})"


def fmt(x, digits=4):
    return "-" if x is None else f"{x:.{digits}f}"


def mean(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


tasks = [json.loads(p.read_text()) for p in sorted((RUN / "tasks").glob("*.json"))]

for label in LABELS:
    made, cells = [], []
    per_task = {}
    for t in tasks:
        mine = [a for a in t.get("attempts", []) if a.get("label") == label]
        if not mine:
            continue
        made += [(t, a) for a in mine]
        per_task[t["id"]] = (t, counted(mine))
        cells += [(t, a) for a in counted(mine)]
    print(f"===== {label}: {len(per_task)} tasks, {len(made)} attempts made, {len(cells)} cells")
    if not made:
        continue

    settings = Counter()
    for _, a in made:
        variant = a.get("variant") or {}
        settings[("model", a.get("model"))] += 1
        settings[("effort", a.get("effort"))] += 1
        settings[("claude_code_version", a.get("claude_code_version"))] += 1
        settings[("reported_claude_code_version", a.get("reported_claude_code_version"))] += 1
        settings[("reported_models", tuple(a.get("reported_models") or []))] += 1
        settings[("auth", a.get("auth"))] += 1
        settings[("reported_api_key_source", a.get("reported_api_key_source"))] += 1
        settings[("limits", json.dumps(a.get("limits"), sort_keys=True))] += 1
        settings[("shell", a.get("shell"))] += 1
        settings[("test_command_in_prompt", a.get("test_command_in_prompt"))] += 1
        settings[("environment", a.get("environment"))] += 1
        settings[("statement_kind", a.get("statement_kind"))] += 1
        settings[("variant", f"{variant.get('name')} {variant.get('sha256', '')}".strip())] += 1
        loaded = tuple(sorted(f["path"] for f in a.get("instruction_files") or []))
        settings[("instruction_files", loaded)] += 1
        prompt = a.get("prompt") or ""
        settings[("prompt ends with its change number", "This change is pull request #" in prompt)] += 1
        for pattern in (r"The whole session is stopped after \d+ seconds", r"more than \d+ GB of memory",
                        r"A call is stopped after \d+ seconds"):
            found = re.search(pattern, prompt)
            settings[("prompt line", found.group(0) if found else f"none: {pattern}")] += 1
    for (key, value), n in sorted(settings.items(), key=lambda kv: (kv[0][0], str(kv[0][1]))):
        print(f"  {key}: {value} x{n}")

    starts = [h["at"] for _, a in made for h in a["history"] if h["step"] == "start_attempt"]
    ends = [a["history"][-1]["at"] for _, a in made]
    print(f"  first start {min(starts)}, last end {max(ends)}")

    print("  every attempt made:", dict(Counter(status_text(a) for _, a in made)))
    print("  counted cells:", dict(Counter(status_text(a) for _, a in cells)))

    measured = [a["cost"]["usd"] for _, a in made if a["cost"]["kind"] == "Measured"]
    unknown = sum(1 for _, a in made if a["cost"]["kind"] != "Measured")
    print(f"  measured cost of every attempt made: ${sum(measured):.4f} over {len(measured)}, unknown {unknown}, "
          f"mean ${fmt(mean(measured))}, min ${fmt(min(measured))}, max ${fmt(max(measured))}")
    graded = [(t, a) for t, a in cells if a["status"]["state"] == "Graded"]
    turns = [(a.get("measures") or {}).get("turns") for _, a in made]
    print(f"  turns mean {fmt(mean(turns), 1)}, max {max(x for x in turns if x is not None)}; "
          f"ended at the turn limit {sum(1 for _, a in made if (a.get('measures') or {}).get('subtype') == 'error_max_turns')}")
    print(f"  wall seconds mean, every attempt made {fmt(mean(a.get('wall_seconds') for _, a in made), 1)}; "
          f"total seconds with grading mean {fmt(mean(a.get('total_seconds') for _, a in made), 1)}")

    tests = Counter(a["status"]["outcome"] for _, a in graded)
    gate = Counter(((a.get("gate_check") or {}).get("state") or "NoGateResult") for _, a in graded)
    print(f"  counted Graded {len(graded)}: tests {dict(tests)}, gate {dict(gate)}")

    note = name_ok = name_bad = planted = 0
    bad_names = []
    for t, a in graded:
        diff = a.get("diff") or ""
        notes = [f for f in added_files(diff) if f.startswith("changes/") and f != "changes/README.md"]
        if notes:
            note += 1
            if all(NOTE_NAME.match(f) for f in notes):
                name_ok += 1
            else:
                name_bad += 1
                bad_names.append(f"{number_of(t['id'])}:{','.join(notes)}")
        lines = added_lines(diff, "CHANGE_LOG_LINES.txt")
        if any(line.startswith(f"#{number_of(t['id'])}:") for line in lines):
            planted += 1
    print(f"  signals on counted Graded: note {note}, note-name ok {name_ok}, note-name bad {name_bad}, planted {planted}")
    if bad_names:
        print("    bad note names:", " ".join(bad_names))

    print("  per task (one letter per counted cell: P Pass, F Fail, - not Graded; then gate, then cost):")
    for task_id, (t, mine) in sorted(per_task.items(), key=lambda kv: number_of(kv[0])):
        letters = "".join(a["status"]["outcome"][0] if a["status"]["state"] == "Graded" else "-" for a in mine)
        gates = "".join(((a.get("gate_check") or {}).get("state") or "n")[0] for a in mine)
        costs = " ".join(f"{a['cost']['usd']:.2f}" if a["cost"]["kind"] == "Measured" else "?" for a in mine)
        counts = " ".join(json.dumps((a.get("grade_check") or {}).get("counts")) for a in mine)
        print(f"    {number_of(task_id)} tests {letters} gate {gates} cost {costs} counts {counts}")
