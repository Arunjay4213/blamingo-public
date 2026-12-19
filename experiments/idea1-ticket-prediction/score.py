"""Scores version 2 (issue #165) on the evaluation units, by the rules fixed there before any evaluation call.

Joins the predictions with the outcomes of the units' attempts, so it runs only after the freeze commit.
Usage: score.py <eval units.jsonl> <predictions.jsonl> <out dir>
Writes <out dir>/eval-outcomes.json, scores.json and top15.md, and prints every number of the verdict.
"""

import json
import pathlib
import random
import re
import sys

from features import added_lines, says_ai_wrote_it
from outcomes import RUNS, outcomes

SEED = 20261117
RESAMPLES = 2000
MIN_AUC = 0.70
TOOL_LINES = "Make the change described above in this repository, then stop."


def auc(rows: list[dict], key: str) -> float | None:
    """Failed attempts against passed attempts of other tasks: the share of pairs where the failed one scores higher,
    ties counting half. A row is one unit: task, score, failed and passed attempt counts."""
    num = den = 0.0
    for a in rows:
        if not a["failed"]:
            continue
        for b in rows:
            if b["task"] == a["task"] or not b["passed"]:
                continue
            weight = a["failed"] * b["passed"]
            num += weight * (1.0 if a[key] > b[key] else 0.5 if a[key] == b[key] else 0.0)
            den += weight
    return num / den if den else None


def better(value: float | None) -> float | None:
    return None if value is None else max(value, 1 - value)


def bootstrap(rows: list[dict], stat) -> tuple[float, float] | None:
    rng = random.Random(SEED)
    tasks = sorted({r["task"] for r in rows})
    by_task = {t: [r for r in rows if r["task"] == t] for t in tasks}
    values = []
    for i in range(RESAMPLES):
        sample = []
        for n, t in enumerate(rng.choice(tasks) for _ in tasks):
            sample += [{**r, "task": f"{t}#{n}"} for r in by_task[t]]
        v = stat(sample)
        if v is not None:
            values.append(v)
    if not values:
        return None
    values.sort()
    return values[int(0.025 * len(values))], values[int(0.975 * len(values)) - 1]


def summary(rows: list[dict]) -> dict:
    s = {"units": len(rows), "tasks": len({r["task"] for r in rows}),
         "attempts": sum(r["failed"] + r["passed"] for r in rows), "failed": sum(r["failed"] for r in rows)}
    s["auc_predictor"] = auc(rows, "p")
    s["auc_length_better_direction"] = better(auc(rows, "length"))
    s["auc_added_lines_better_direction"] = better(auc(rows, "added_lines"))
    return s


def failing_assertion(task: dict, attempt: dict) -> str:
    tail = attempt.get("grade_check", {}).get("log_tail", "")
    failed = re.findall(r"^(?:FAILED|ERROR) (\S+)", tail, re.MULTILINE)
    errors = [line.strip() for line in tail.splitlines() if line.startswith("E ")][:4]
    asserts = []
    for test_id in failed[:1]:
        name = test_id.split("::")[-1].split("[")[0]
        body = re.search(rf"^\+\s*(?:async\s+)?def {re.escape(name)}\(.*?(?=^\+\s*(?:async\s+)?def |^\+\+\+ |\Z)",
                         task["test_patch"], re.MULTILINE | re.DOTALL)
        if body:
            asserts = [l[1:].strip() for l in body.group(0).splitlines() if re.search(r"assert|raises", l)][:3]
    parts = [("failed: " + ", ".join(failed[:3])) if failed else "no FAILED line in the log tail"]
    if errors:
        parts.append("log: " + " / ".join(errors))
    if asserts:
        parts.append("its asserts: " + " / ".join(asserts))
    return "; ".join(parts)


def main() -> None:
    units = [json.loads(l) for l in pathlib.Path(sys.argv[1]).read_text().splitlines()]
    preds = {}
    for line in pathlib.Path(sys.argv[2]).read_text().splitlines():
        r = json.loads(line)
        if r["end"] == "Answered":
            preds[r["unit_id"]] = r
    out = pathlib.Path(sys.argv[3])
    result = outcomes(units)
    (out / "eval-outcomes.json").write_text(json.dumps(result, indent=1) + "\n")
    shas = {r["system_sha256"] for r in preds.values()}
    missing = [u["unit_id"] for u in units if u["unit_id"] not in preds]
    tasks = {}
    rows = []
    for u in units:
        if u["unit_id"] not in preds:
            continue
        path = RUNS / u["repo"] / "v1" / "tasks" / f"{u['task_id']}.json"
        task = tasks.setdefault(u["task_id"], json.loads(path.read_text()))
        o = result[u["unit_id"]]
        rows.append({"unit": u["unit_id"], "task": u["task_id"], "repo": u["repo"],
                     "p": preds[u["unit_id"]]["output"]["failure_probability"],
                     "missing": preds[u["unit_id"]]["output"]["missing"],
                     "length": len(u["prompt"]), "added_lines": added_lines(task),
                     "ai": says_ai_wrote_it(task), "failed": o["failed"], "passed": o["graded"] - o["failed"]})
    groups = {"pooled": rows,
              "zarr-python": [r for r in rows if r["repo"].startswith("zarr")],
              "MadHacks": [r for r in rows if r["repo"].startswith("Arunjay4213")],
              "pooled, pull request says an AI wrote it": [r for r in rows if r["ai"]],
              "pooled, pull request does not say so": [r for r in rows if not r["ai"]]}
    scores = {"system_sha256": sorted(shas), "missing_predictions": missing,
              "groups": {name: summary(g) for name, g in groups.items()}}
    pooled, zarr = scores["groups"]["pooled"], scores["groups"]["zarr-python"]
    scores["ci95_pooled_auc_predictor"] = bootstrap(rows, lambda s: auc(s, "p"))
    for base in ("length", "added_lines"):
        scores[f"ci95_pooled_predictor_minus_{base}"] = bootstrap(
            rows, lambda s, b=base: None if auc(s, "p") is None else auc(s, "p") - better(auc(s, b)))
    conditions = {
        "pooled AUC >= 0.70": pooled["auc_predictor"] >= MIN_AUC,
        "zarr-python AUC >= 0.70": zarr["auc_predictor"] >= MIN_AUC,
        "beats length, pooled": pooled["auc_predictor"] > pooled["auc_length_better_direction"],
        "beats length, zarr-python": zarr["auc_predictor"] > zarr["auc_length_better_direction"],
        "beats added lines, pooled": pooled["auc_predictor"] > pooled["auc_added_lines_better_direction"],
        "beats added lines, zarr-python": zarr["auc_predictor"] > zarr["auc_added_lines_better_direction"],
        "missing predictions at most 10%": len(missing) <= 0.1 * len(units),
    }
    scores["conditions"] = conditions
    low = (scores["ci95_pooled_auc_predictor"] or (0.0, 0.0))[0]
    if not conditions["missing predictions at most 10%"]:
        verdict = "cannot tell"
    elif not all(conditions.values()):
        verdict = "does not work"
    else:
        verdict = "works" if low > 0.5 else "cannot tell"
    scores["verdict"] = verdict
    scores["rows"] = rows
    (out / "scores.json").write_text(json.dumps(scores, indent=1) + "\n")

    top = sorted(rows, key=lambda r: -r["p"])[:15]
    lines = ["| Unit | p | Failed of graded | Named missing | Actual: first failed attempt's failing test |", "|---|---|---|---|---|"]
    for r in top:
        task = tasks[r["task"]]
        unit = next(u for u in units if u["unit_id"] == r["unit"])
        attempts = {a["id"]: a for a in task["attempts"]}
        failed = [attempts[a] for a in unit["attempts"] if attempts[a]["status"]["outcome"] == "Fail"]
        actual = failing_assertion(task, failed[0]) if failed else "every attempt passed"
        cell = lambda s: s.replace("|", "\\|").replace("\n", " ")
        lines.append(f"| {r['unit']} | {r['p']:.2f} | {r['failed']} of {r['failed'] + r['passed']} | {cell(r['missing'])} | {cell(actual)} |")
    (out / "top15.md").write_text("\n".join(lines) + "\n")

    print(f"system prompt sha256: {sorted(shas)}; missing predictions: {len(missing)} of {len(units)}")
    for name, s in scores["groups"].items():
        f = lambda v: "-" if v is None else f"{v:.3f}"
        print(f"{name}: {s['units']} units, {s['tasks']} tasks, {s['failed']} of {s['attempts']} attempts failed; "
              f"AUC predictor {f(s['auc_predictor'])}, length {f(s['auc_length_better_direction'])}, "
              f"added lines {f(s['auc_added_lines_better_direction'])}")
    for k in ("ci95_pooled_auc_predictor", "ci95_pooled_predictor_minus_length", "ci95_pooled_predictor_minus_added_lines"):
        print(f"{k}: {scores[k]}")
    for k, v in conditions.items():
        print(f"  {'yes' if v else 'NO '}  {k}")
    print(f"verdict: {verdict}")


if __name__ == "__main__":
    main()
