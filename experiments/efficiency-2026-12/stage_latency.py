"""Joins the server's Vault jobs (a copy of its sqlite, opened read-only) with the vault's
workflow runs (runs.json of vault_runs.py) by request id, and prints where each stage's
seconds go: the server's steps, GitHub's queue, the runner's setup steps and the auditor's job.

Usage: python3 stage_latency.py SERVER_SQLITE_COPY RUNS_JSON OUT_JSON
"""

import json
import math
import sqlite3
import statistics
import sys
from datetime import datetime

AUDITOR_STEPS = {"job-start", "job-seal", "job-judge"}
IMAGE_STEPS = {"Plan the target's image", "Cache the target's image", "Build the target's image"}
LEAN_STEPS = {"Tell whether the proofs need Lean", "Restore the Lean archive from the cache", "Install Lean", "Save the Lean archive to the cache"}


def at(text):
    return datetime.fromisoformat(text)


def main(db_path, runs_path, out_path):
    db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    runs = {r["name"].split()[-1]: r for r in json.load(open(runs_path))}
    fixture = {t: f != "" for t, f in db.execute("select id, replies_fixture from tasks")}
    rows = []
    for job_id, state, detail, data, created, changed in db.execute(
        "select id, state, detail, data, created_at, changed_at from jobs where kind='Vault' order by id"
    ):
        d = json.loads(data)
        steps = {}
        for name, step_state, started, ended in db.execute(
            "select name, state, started_at, ended_at from job_steps where job_id=? order by id", (job_id,)
        ):
            if ended:
                steps[name] = steps.get(name, 0) + (at(ended) - at(started)).total_seconds()
        run = runs.get(d.get("request"))
        row = {
            "job_id": job_id,
            "task": d["task"],
            "stage": d["job"],
            "replies": "fixture" if fixture.get(d["task"]) else "model",
            "state": state,
            "detail": detail,
            "server_seconds": (at(changed) - at(created)).total_seconds(),
            "server_steps": steps,
        }
        if run:
            gh_steps = {s["name"]: s["seconds"] or 0 for s in run["jobs"][0]["steps"]}
            row.update(
                run_id=run["id"],
                run_conclusion=run["conclusion"],
                run_seconds=run["run_seconds"],
                queued_seconds=run["jobs"][0]["queued_seconds"],
                auditor_seconds=sum(v for k, v in gh_steps.items() if k in AUDITOR_STEPS),
                image_seconds=sum(v for k, v in gh_steps.items() if k in IMAGE_STEPS),
                lean_seconds=sum(v for k, v in gh_steps.items() if k in LEAN_STEPS),
                other_runner_seconds=sum(
                    v for k, v in gh_steps.items() if k not in AUDITOR_STEPS | IMAGE_STEPS | LEAN_STEPS
                ),
            )
        rows.append(row)
    json.dump(rows, open(out_path, "w"), indent=1)
    cols = ["job_id", "task", "stage", "replies", "detail", "server_seconds", "run_seconds",
            "queued_seconds", "auditor_seconds", "image_seconds", "lean_seconds", "other_runner_seconds"]
    print("\t".join(cols) + "\tserver_steps")
    for r in rows:
        print("\t".join(str(r.get(c, "-")) for c in cols) + "\t" + json.dumps(r["server_steps"]))
    print("\nmedians of runs that read a result (state Succeeded), by stage and replies:")
    parts = ["server_seconds", "run_seconds", "queued_seconds", "auditor_seconds", "image_seconds", "lean_seconds",
             "other_runner_seconds"]
    groups = {}
    for r in rows:
        if r["state"] == "Succeeded" and "run_seconds" in r:
            groups.setdefault((r["stage"], r["replies"]), []).append(r)
    for (stage, replies), members in sorted(groups.items()):
        medians = {p: statistics.median(m[p] for m in members) for p in parts}
        medians["server_minus_run"] = statistics.median(m["server_seconds"] - m["run_seconds"] for m in members)
        print(stage, replies, f"n={len(members)}", json.dumps(medians))
    print("\nrunner time per task, every vault run (GitHub rounds each job up to the minute):")
    per_task = {}
    for run in runs.values():
        task = run["name"].split()[1]
        entry = per_task.setdefault(task, {"runs": 0, "run_seconds": 0.0, "job_minutes_rounded_up": 0})
        entry["runs"] += 1
        entry["run_seconds"] += run["run_seconds"]
        entry["job_minutes_rounded_up"] += sum(math.ceil((job["seconds"] or 0) / 60) for job in run["jobs"])
    for task, entry in sorted(per_task.items()):
        print(task, json.dumps(entry))


if __name__ == "__main__":
    main(*sys.argv[1:4])
