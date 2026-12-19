"""The numbers of issue #212 per attempt and per level, and the pass rule of the issue applied to them.
Usage: python3 -I measure.py <scratch run dir> <runs dir with level<N>.log and samples<N>.jsonl> <out.json>"""

import json
import re
import statistics
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

# Per level, the name of its log and samples, its --jobs and its labels. "4s" is the sustained command of the issue's
# comment 6987775918, which can only lower the choice.
LEVELS = {"4": (4, ["jobs4-foundry"]), "3": (3, ["jobs3-foundry"]), "2": (2, ["jobs2-foundry"]),
          "1": (1, ["jobs1-foundry"]), "4r": (4, ["jobs4r-foundry"]), "3r": (3, ["jobs3r-foundry"]),
          "2r": (2, ["jobs2r-foundry"]), "4s": (4, ["jobs4s-a-foundry", "jobs4s-b-foundry"])}
# Levels 4, 3 and 2 ran beside other agents' CPU-busy work, and level 1 did not; their reruns "4r", "3r" and "2r" are
# the ones judged when they exist (issue #212, the rerun comment).
JUDGED = {"1": "1", "2": "2r", "3": "3r", "4": "4r"}
TASKS = 4
SLOWDOWN_LIMIT = 1.2
MIN_AVAILABLE_BYTES = 1 << 30
LIMIT_REASONS = {"RateLimited", "Overloaded"}

run_dir, runs, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])


def stamp(text: str) -> float:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()


def attempt_row(task_id: str, attempt: dict) -> dict:
    calls = attempt.get("shell_calls") or []
    measures = attempt.get("measures") or {}
    transcript = run_dir / attempt["files"]["transcript"] if attempt.get("files", {}).get("transcript") else None
    retries = Counter()
    if transcript and transcript.exists():
        for line in transcript.read_text().splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict) and event.get("type") == "system" and event.get("subtype") == "api_retry":
                retries[str(event.get("error_status"))] += 1
    history = {h["step"]: h["at"] for h in attempt.get("history", [])}
    ended = history.get("grade_attempt") or history.get("error_attempt")
    shell_seconds = sum(c.get("seconds") or 0 for c in calls)
    wall = attempt.get("wall_seconds")
    turns = measures.get("turns")
    status = attempt["status"]
    # The session's working window, as far as its shell calls show it: from the first call's start to the last call's end.
    window = ((stamp(calls[0]["at"]), max(stamp(c["at"]) + (c.get("seconds") or 0) for c in calls)) if calls else None)
    # The parts of an attempt the agent does not choose: Grade's run of the hidden tests on the final diff (the same
    # command at every level), pytest's own time inside it, the gate's mypy over the whole tree, and the gate's short
    # checks, which take about as long as a container takes to start.
    grade = attempt.get("grade_check") if isinstance(attempt.get("grade_check"), dict) else {}
    pytest_time = re.findall(r" in ([\d.]+)s", grade.get("log_tail") or "")
    gate_checks = {c["name"]: c.get("seconds") for c in (attempt.get("gate_check") or {}).get("checks", [])}
    short = [gate_checks[n] for n in ("changelog-entries", "release-note", "ruff-check", "ruff-format")
             if gate_checks.get(n) is not None]
    usage = measures.get("usage") or {}
    all_tokens = sum(usage.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens",
                                                  "output_tokens"))
    return {
        "grade_seconds": grade.get("seconds"), "grade_pytest_seconds": float(pytest_time[-1]) if pytest_time else None,
        "gate_mypy_seconds": gate_checks.get("mypy"),
        "gate_short_check_seconds": statistics.median(short) if short else None,
        "window": window,
        "tokens_all": all_tokens, "tokens_input_output": (usage.get("input_tokens") or 0) + (usage.get("output_tokens") or 0),
        "tokens_all_per_minute": round(all_tokens / (wall / 60)) if wall else None,
        "task": task_id.rsplit("-", 1)[1], "attempt": attempt["id"], "state": status["state"],
        "outcome": status.get("outcome"), "reason": status.get("reason"),
        "wall_seconds": wall, "finish": attempt.get("finish"), "turns": turns, "subtype": measures.get("subtype"),
        "cost": attempt.get("cost"), "shell_calls": len(calls), "shell_seconds": round(shell_seconds, 1),
        "outside_shell_seconds": round(wall - shell_seconds, 1) if wall is not None else None,
        "outside_shell_seconds_per_turn": round((wall - shell_seconds) / turns, 2) if wall is not None and turns else None,
        "shell_ends": dict(Counter(c.get("end", {}).get("kind") for c in calls)),
        "grade_check": (attempt.get("grade_check") or {}).get("state") if isinstance(attempt.get("grade_check"), dict) else attempt.get("grade_check"),
        "api_retry_by_status": dict(retries),
        "cell_seconds": round(stamp(ended) - stamp(history["start_attempt"]), 0) if ended and "start_attempt" in history else None,
    }


def level_samples(jobs: int) -> dict:
    path = runs / f"samples{jobs}.jsonl"
    samples = [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.exists() else []
    peaks: dict[str, dict] = {}
    for s in samples:
        for cid, c in s["containers"].items():
            if c["peak"] >= peaks.get(cid, {"peak": -1})["peak"]:
                peaks[cid] = c
    at_limit = [cid for cid, c in peaks.items() if c["limit"] and c["peak"] >= c["limit"]]
    top = max(peaks.values(), key=lambda c: c["peak"], default=None)
    return {
        "samples": len(samples),
        "load1_max": max((s["load1"] for s in samples), default=None),
        "load1_median": statistics.median(s["load1"] for s in samples) if samples else None,
        "mem_available_min_gib": round(min(s["mem_available"] for s in samples) / 2**30, 2) if samples else None,
        "swap_used_max_mib": round(max(s["swap_used"] for s in samples) / 2**20, 1) if samples else None,
        "containers_seen": len(peaks), "containers_at_once_max": max((len(s["containers"]) for s in samples), default=0),
        "container_peak_max_gib": round(top["peak"] / 2**30, 2) if top else None,
        "container_peak_max_limit_gib": round(top["limit"] / 2**30, 2) if top and top["limit"] else None,
        "containers_at_memory_limit": len(at_limit),
    }


def command_window(jobs: int) -> dict:
    log = (runs / f"level{jobs}.log").read_text()
    start = re.search(r"=== start (\S+) .*?cap ([\d.]+);", log)
    end = re.search(r"=== exit (\d+) (\S+);", log)
    ends = re.findall(r"run-set [^:\n]+: (Completed|StoppedBy\w+);", log)
    return {"start": start.group(1), "cap": float(start.group(2)), "exit": int(end.group(1)), "end": end.group(2),
            "command_seconds": round(stamp(end.group(2)) - stamp(start.group(1))), "run_set_end": ends[-1] if ends else None}


levels = {}
for name, (jobs, labels) in LEVELS.items():
    if not (runs / f"level{name}.log").exists() or "=== exit" not in (runs / f"level{name}.log").read_text():
        continue
    rows = []
    for task_file in sorted((run_dir / "tasks").glob("*.json")):
        task = json.loads(task_file.read_text())
        rows += [{"label": a["label"], **attempt_row(task["id"], a)}
                 for a in task.get("attempts", []) if a.get("label") in labels]
    walls = [r["wall_seconds"] for r in rows if r["wall_seconds"] is not None]
    levels[name] = {"jobs": jobs, "labels": labels, **command_window(name), **level_samples(name), "attempts": rows,
                    "median_wall_seconds": statistics.median(walls) if walls else None,
                    "median_outside_shell_seconds_per_turn": statistics.median(
                        [r["outside_shell_seconds_per_turn"] for r in rows if r["outside_shell_seconds_per_turn"]] or [0]),
                    "median_shell_seconds": statistics.median([r["shell_seconds"] for r in rows] or [0]),
                    "cost_usd": round(sum(r["cost"]["usd"] for r in rows if r["cost"] and r["cost"].get("kind") == "Measured"), 4)}

def overlap(rows: list[dict]) -> dict:
    """How many sessions worked at once, by their shell-call windows, checked once a second."""
    windows = [r["window"] for r in rows if r["window"]]
    if not windows:
        return {"sessions_at_once_max": 0, "seconds_with_2_or_more": 0}
    counts = Counter()
    for t in range(int(min(w[0] for w in windows)), int(max(w[1] for w in windows)) + 1):
        counts[sum(1 for a, b in windows if a <= t < b)] += 1
    return {"sessions_at_once_max": max(k for k in counts if counts[k]),
            "seconds_by_sessions_at_once": dict(sorted(counts.items())),
            "seconds_with_2_or_more": sum(v for k, v in counts.items() if k >= 2)}


for level in levels.values():
    level.update(overlap(level["attempts"]))

reference = levels.get("1", {}).get("median_wall_seconds")
for level in levels.values():
    rows = level["attempts"]
    memory = (sum(r["shell_ends"].get("OutOfMemory", 0) for r in rows) == 0
              and not any((r["reason"] or "").endswith("OutOfMemory") for r in rows)
              and level["containers_at_memory_limit"] == 0
              and (level["mem_available_min_gib"] or 0) >= MIN_AVAILABLE_BYTES / 2**30)
    checks = {
        "all_attempts_finished": len(rows) == TASKS * len(level["labels"])
                                 and all(r["state"] in ("Graded", "Errored") for r in rows)
                                   and level["run_set_end"] == "Completed",
        "no_time_or_memory_limit": memory and not any(r["finish"] == "TimedOut" for r in rows),
        "no_rate_limit_end": not any(r["reason"] in LIMIT_REASONS for r in rows),
        "median_within_20pct": reference is not None and level["median_wall_seconds"] is not None
                               and level["median_wall_seconds"] <= SLOWDOWN_LIMIT * reference,
    }
    level["checks"], level["passes"] = checks, all(checks.values())
    level["median_wall_vs_jobs1"] = round(level["median_wall_seconds"] / reference, 3) if reference and level["median_wall_seconds"] else None

FIXED_PER_TASK = ("grade_seconds", "grade_pytest_seconds", "gate_mypy_seconds")
FIXED_PER_LEVEL = ("gate_short_check_seconds", "outside_shell_seconds_per_turn")


def fixed_parts(level: dict, base: dict | None) -> dict:
    """Beside the rule: per part the agent does not choose, the level's median and its ratio to --jobs 1. For the
    per-task parts the ratio is the median over attempts of the attempt's value against the same task's at --jobs 1."""
    if not base:
        return {}
    by_task = {r["task"]: r for r in base["attempts"]}
    parts = {}
    for key in FIXED_PER_TASK:
        ratios = [r[key] / by_task[r["task"]][key] for r in level["attempts"]
                  if r[key] and by_task.get(r["task"], {}).get(key)]
        values = [r[key] for r in level["attempts"] if r[key] is not None]
        parts[key] = {"median": statistics.median(values) if values else None,
                      "median_ratio_to_jobs1_same_task": round(statistics.median(ratios), 3) if ratios else None}
    for key in FIXED_PER_LEVEL:
        values = [r[key] for r in level["attempts"] if r[key]]
        reference_values = [r[key] for r in base["attempts"] if r[key]]
        median = statistics.median(values) if values else None
        parts[key] = {"median": median, "ratio_to_jobs1_median": round(median / statistics.median(reference_values), 3)
                      if median and reference_values else None}
    return parts


for level in levels.values():
    level["fixed_parts"] = fixed_parts(level, levels.get("1"))

chosen, first_fail = None, None
for plain in ("1", "2", "3", "4"):
    name = JUDGED[plain] if JUDGED[plain] in levels else plain
    if name not in levels or first_fail is not None:
        continue
    if levels[name]["passes"]:
        chosen = levels[name]["jobs"]
    else:
        first_fail = levels[name]["jobs"]
sustained = levels.get("4s", {}).get("passes")
if chosen == 4 and sustained is not True:
    chosen = 3
judged = [JUDGED[p] if JUDGED[p] in levels else p for p in ("1", "2", "3", "4")]
out.write_text(json.dumps({"levels": levels, "judged_levels": judged, "chosen_jobs": chosen, "first_failing_level": first_fail,
                           "sustained_passes": sustained}, indent=1) + "\n")

for name, level in levels.items():
    print(f"level {name} (--jobs {level['jobs']}, {', '.join(level['labels'])}): {level['run_set_end']}, command {level['command_seconds']}s, cost ${level['cost_usd']}, "
          f"median wall {level['median_wall_seconds']}s ({level['median_wall_vs_jobs1']} of jobs 1), "
          f"median outside-shell s/turn {level['median_outside_shell_seconds_per_turn']}, "
          f"load1 max {level['load1_max']} median {level['load1_median']}, min available {level['mem_available_min_gib']} GiB, "
          f"swap max {level['swap_used_max_mib']} MiB, container peak max {level['container_peak_max_gib']} of "
          f"{level['container_peak_max_limit_gib']} GiB, containers at once max {level['containers_at_once_max']}, "
          f"sessions at once by shell-call windows {level.get('seconds_by_sessions_at_once')}; "
          f"passes {level['passes']} {level['checks']}")
    print("    not chosen by the agent: " + "; ".join(
        f"{k} median {v['median']} ratio {v.get('median_ratio_to_jobs1_same_task', v.get('ratio_to_jobs1_median'))}"
        for k, v in level["fixed_parts"].items()))
    for r in level["attempts"]:
        print(f"    {r['task']} {r['label']} {r['attempt']}:{r['state']} {r['outcome'] or r['reason']}, wall {r['wall_seconds']}s, "
              f"finish {r['finish']}, turns {r['turns']} ({r['subtype']}), shell {r['shell_calls']} calls {r['shell_seconds']}s "
              f"{r['shell_ends']}, outside shell {r['outside_shell_seconds']}s, cell {r['cell_seconds']}s, "
              f"retries {r['api_retry_by_status']}, tokens {r['tokens_all']} ({r['tokens_all_per_minute']}/min, "
              f"input+output {r['tokens_input_output']}), cost {r['cost']}")
print(f"judged levels: {', '.join(judged)}; chosen --jobs: {chosen}; first failing level: {first_fail}; "
      f"sustained --jobs 4 passes: {sustained}")
