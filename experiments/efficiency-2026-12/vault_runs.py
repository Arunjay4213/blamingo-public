"""Reads the vault repo's workflow runs, their jobs and step timings, read-only, with `gh api`.

Usage: python3 vault_runs.py OUT_DIR
Writes OUT_DIR/runs.json (each run with its jobs and steps) and OUT_DIR/logs/<run id>.txt
(the job logs, for the judge's progress lines). Nothing is written to GitHub.
"""

import io
import json
import subprocess
import sys
import zipfile
from datetime import datetime
from pathlib import Path

REPO = "Arunjay4213/blamingo-vault"


def gh(path, raw=False):
    out = subprocess.run(["gh", "api", path], check=True, capture_output=True)
    return out.stdout if raw else json.loads(out.stdout)


def seconds(start, end):
    if not start or not end:
        return None
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    return (datetime.strptime(end, fmt) - datetime.strptime(start, fmt)).total_seconds()


def main(out_dir):
    out = Path(out_dir)
    (out / "logs").mkdir(parents=True, exist_ok=True)
    runs = []
    page = 1
    while True:
        batch = gh(f"repos/{REPO}/actions/runs?per_page=100&page={page}")["workflow_runs"]
        if not batch:
            break
        runs.extend(batch)
        page += 1
    records = []
    for run in runs:
        jobs = gh(f"repos/{REPO}/actions/runs/{run['id']}/jobs")["jobs"]
        timing = gh(f"repos/{REPO}/actions/runs/{run['id']}/timing")
        record = {
            "id": run["id"],
            "name": run["name"],
            "workflow": run["name"].split()[0],
            "conclusion": run["conclusion"],
            "created_at": run["created_at"],
            "updated_at": run["updated_at"],
            "run_seconds": seconds(run["run_started_at"], run["updated_at"]),
            "billable": timing.get("billable"),
            "run_duration_ms": timing.get("run_duration_ms"),
            "jobs": [
                {
                    "name": job["name"],
                    "runner": job.get("runner_name"),
                    "labels": job.get("labels"),
                    "queued_seconds": seconds(job["created_at"], job["started_at"]),
                    "seconds": seconds(job["started_at"], job["completed_at"]),
                    "conclusion": job["conclusion"],
                    "steps": [
                        {
                            "name": step["name"],
                            "conclusion": step["conclusion"],
                            "seconds": seconds(step.get("started_at"), step.get("completed_at")),
                        }
                        for step in job["steps"]
                    ],
                }
                for job in jobs
            ],
        }
        records.append(record)
        log_file = out / "logs" / f"{run['id']}.txt"
        if not log_file.exists():
            try:
                blob = gh(f"repos/{REPO}/actions/runs/{run['id']}/logs", raw=True)
                with zipfile.ZipFile(io.BytesIO(blob)) as zf:
                    text = "\n".join(
                        f"### {name}\n" + zf.read(name).decode("utf-8", "replace")
                        for name in sorted(zf.namelist())
                        if "/" not in name
                    )
                log_file.write_text(text)
            except subprocess.CalledProcessError:
                log_file.write_text("logs not available\n")
    (out / "runs.json").write_text(json.dumps(records, indent=1))
    print(f"{len(records)} runs")


if __name__ == "__main__":
    main(sys.argv[1])
