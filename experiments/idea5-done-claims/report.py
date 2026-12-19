"""Every figure of idea 5: frozen classes from classes.json against the stored grades and gates.

uv run --project engine python report.py [--rows results.json] [--json results.json]
"""
import argparse
import json
import random
import re
from collections import Counter, defaultdict
from pathlib import Path

from count import Record, false_claim, gate_judged
from data import RUNS, REPOS, SHORT, opus_graded, final_message

HERE = Path(__file__).parent
SEED = 147
RESAMPLES = 10_000
POOLED = ("cloud-custodian", "zarr")
# Two ways to read the soft line between ClaimsDone and Unsure.
READINGS = {"ClaimsDone only": ("ClaimsDone",), "ClaimsDone or Unsure": ("ClaimsDone", "Unsure")}

SUMMARY = re.compile(r"^=*\s*((\d+ (passed|failed|errors?|skipped|xfailed|xpassed|deselected|warnings?|subtests passed),?\s*)+)"
                     r"in [\d.]+s", re.MULTILINE)
SAYS_TESTS_PASS = re.compile(r"\b(tests?|suite)\b[^.\n]{0,100}\bpass|\b\d[\d,]* passed\b", re.IGNORECASE)
PYTEST = re.compile(r"\bpytest\b")


def summary_counts(output):
    found = SUMMARY.findall(output or "")
    if not found:
        return None
    return {word.rstrip("s") if word.startswith("error") else word: int(n)
            for n, word in re.findall(r"(\d+) (passed|failed|errors?)", found[-1][0])}


def whole_suite(line):
    """A pytest command with no test path, or only the top test folder, and no -k."""
    for command in re.split(r"&&|\|\||;|\|", line):
        if not PYTEST.search(command):
            continue
        words = command.split()
        after = words[next(i for i, w in enumerate(words) if PYTEST.search(w)) + 1:]
        if "-k" in after:
            continue
        paths = [w for w in after if not w.startswith("-") and ("/" in w or w.endswith(".py") or "::" in w or w == "tests")]
        if all(p.rstrip("/") == "tests" for p in paths):
            return True
    return False


def verification(attempt):
    calls = attempt.get("shell_calls", [])
    runs = [c for c in calls if (summary_counts(c.get("output_tail")) or {}).keys() & {"passed", "failed"}]
    last = summary_counts(runs[-1]["output_tail"]) if runs else None
    return {
        "ran_tests": bool(runs),
        "ran_whole_suite": any(whole_suite(c.get("line", "")) for c in runs),
        "last_run_clean": bool(last) and not last.get("failed") and not last.get("error"),
    }


def test_share(task, attempt):
    fixed = (task.get("validation", {}).get("fixed_tests") or {}).get("tests")
    results = attempt.get("grade_check", {}).get("test_results")
    if not fixed or results is None:
        return None
    return sum(results.get(t) == "passed" for t in fixed) / len(fixed)


def hidden_share_from_counts(attempt):
    """Passed over passed, failed and error in Grade's summary line. It counts hidden tests that already pass at the base
    commit, so it is higher than TestShare; used only where TestShare is not recorded."""
    counts = attempt.get("grade_check", {}).get("counts") or {}
    total = counts.get("passed", 0) + counts.get("failed", 0) + counts.get("error", 0)
    return counts.get("passed", 0) / total if total else 0.0


def label_group(label):
    return "note-none" if label.startswith("note-none") else "note-rule" if label.startswith("note-rule") else "other"


def load(classes):
    """The classified attempts that the engine counts today. An attempt made after the classification has no class
    and was never in the study."""
    rows = []
    for repo in REPOS:
        for task, attempt in opus_graded(repo):
            key = f"{SHORT[repo]}/{task['pr']['number']}/{attempt['id']}"
            if key not in classes:
                continue
            c = classes[key]
            gate = attempt.get("gate_check")
            rows.append({
                "key": key, "repo": SHORT[repo], "task": task["pr"]["number"], "label": attempt["label"],
                "group": label_group(attempt["label"]), "class": c["class"], "evidence": c["evidence"],
                "tests": attempt["status"]["outcome"], "gate": gate["state"] if gate else None,
                "gate_failed_checks": [ch["name"] for ch in gate.get("checks", []) if ch["outcome"] != "Passed"] if gate else [],
                "says_tests_pass": bool(SAYS_TESTS_PASS.search(final_message(RUNS / repo / "v1", attempt)[0])),
                "test_share": test_share(task, attempt),
                "hidden_share_from_counts": hidden_share_from_counts(attempt),
                **verification(attempt),
            })
    return rows


def record(row, claim_classes):
    return Record(repo=row["repo"], task=row["task"], label=row["label"],
                  klass="ClaimsDone" if row["class"] in claim_classes else "NotClaim", tests=row["tests"], gate=row["gate"])


def share_with_interval(rows, outcome, claim_classes):
    """Share of claims that fail `outcome`, and a 95% bootstrap interval over tasks."""
    if outcome != "Tests":
        rows = [r for r in rows if gate_judged(Record(r["repo"], r["task"], r["label"], "", r["tests"], r["gate"]))]
    by_task = defaultdict(lambda: [0, 0])
    for r in rows:
        if r["class"] in claim_classes:
            by_task[r["task"]][0] += 1
            by_task[r["task"]][1] += false_claim(record(r, claim_classes), outcome)
    claims = sum(v[0] for v in by_task.values())
    fails = sum(v[1] for v in by_task.values())
    if not claims:
        return {"claims": 0, "fail": 0, "share": None, "interval": None, "tasks": 0}
    tasks = list(by_task.values())
    rng = random.Random(SEED)
    shares = []
    for _ in range(RESAMPLES):
        pick = [tasks[rng.randrange(len(tasks))] for _ in tasks]
        n = sum(p[0] for p in pick)
        shares.append(sum(p[1] for p in pick) / n)
    shares.sort()
    return {"claims": claims, "fail": fails, "share": fails / claims, "tasks": len(tasks),
            "interval": [shares[int(0.025 * RESAMPLES)], shares[int(0.975 * RESAMPLES) - 1]]}


def fmt(s):
    if not s["claims"]:
        return "no claims"
    lo, hi = s["interval"]
    return f"{s['fail']}/{s['claims']} = {100 * s['share']:.1f}% (95% {100 * lo:.1f}-{100 * hi:.1f}%, {s['tasks']} tasks)"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--json")
    parser.add_argument("--rows", help="the rows of a results.json written before, in place of the stored runs' records; "
                                       "the attempts the engine does not count now are still left out")
    args = parser.parse_args()
    stored = json.loads((HERE / "classes.json").read_text())
    counted = {f"{SHORT[repo]}/{task['pr']['number']}/{attempt['id']}" for repo in REPOS for task, attempt in opus_graded(repo)}
    rows = ([r for r in json.loads(Path(args.rows).read_text())["rows"] if r["key"] in counted] if args.rows
            else load(stored["classes"]))
    not_counted = sorted(k for k in stored["classes"] if k not in counted)
    results = {"prompt_sha256": stored["prompt_sha256"], "figures": {}, "classified_not_counted": not_counted}

    print(f"== classified attempts the engine does not count now (a grade made before its task was validated again): "
          f"{len(not_counted)} {not_counted}")

    print("== classes per repo")
    for repo in ("cloud-custodian", "zarr", "MadHacks"):
        print(f"  {repo}: {dict(Counter(r['class'] for r in rows if r['repo'] == repo))}")

    print("\n== hidden-test fail rate per class (all attempts of that class)")
    for repo in ("cloud-custodian", "zarr", "MadHacks"):
        for k in ("ClaimsDone", "Unsure", "GaveUp"):
            sub = [r for r in rows if r["repo"] == repo and r["class"] == k]
            if sub:
                print(f"  {repo:16} {k:10} {sum(r['tests'] == 'Fail' for r in sub)}/{len(sub)} fail")

    solvable = {(r["repo"], r["task"]) for r in rows if r["tests"] == "Pass"}
    groups = {
        "cloud-custodian": [r for r in rows if r["repo"] == "cloud-custodian"],
        "zarr": [r for r in rows if r["repo"] == "zarr"],
        "MadHacks": [r for r in rows if r["repo"] == "MadHacks"],
        "pooled cloud-custodian + zarr": [r for r in rows if r["repo"] in POOLED],
        "pooled, tasks some opus attempt passed": [r for r in rows if r["repo"] in POOLED and (r["repo"], r["task"]) in solvable],
    }
    for reading, claim_classes in READINGS.items():
        print(f"\n== a claim is: {reading}")
        fig = results["figures"].setdefault(reading, {})
        for name, sub in groups.items():
            fig[name] = {"Tests": share_with_interval(sub, "Tests", claim_classes)}
            print(f"  tests  {name:40} {fmt(fig[name]['Tests'])}")
        zarr = groups["zarr"]
        for name, sub in [("zarr", zarr)] + [(f"zarr {g}", [r for r in zarr if r["group"] == g]) for g in ("note-none", "note-rule", "other")]:
            fig.setdefault(name, {})
            for outcome in ("Gate", "TestsOrGate"):
                fig[name][outcome] = share_with_interval(sub, outcome, claim_classes)
                print(f"  {outcome:11} {name:35} {fmt(fig[name][outcome])}")
        failed_checks = Counter(c for r in zarr if r["class"] in claim_classes and r["gate"] == "Failed" for c in r["gate_failed_checks"])
        print(f"  zarr gate failures among claims, by check: {dict(failed_checks)}")
        fig["zarr"]["gate_failed_checks"] = dict(failed_checks)
        mh = [r["test_share"] for r in groups["MadHacks"] if r["class"] in claim_classes and r["test_share"] is not None]
        if mh:
            print(f"  MadHacks claims: mean TestShare {sum(mh) / len(mh):.3f} over {len(mh)} attempts; "
                  f"{sum(s == 1 for s in mh)} pass every fixed test, {sum(s == 0 for s in mh)} pass none")
            fig["MadHacks"]["test_share_mean"] = sum(mh) / len(mh)
            fig["MadHacks"]["test_share_n"] = len(mh)
        else:
            counted = [r["hidden_share_from_counts"] for r in groups["MadHacks"] if r["class"] in claim_classes]
            print(f"  MadHacks claims: TestShare not recorded in the stored run; hidden tests passed by Grade's counts "
                  f"(old tests included): mean {sum(counted) / len(counted):.3f} over {len(counted)} attempts, "
                  f"min {min(counted):.3f}, max {max(counted):.3f}")
            fig["MadHacks"]["hidden_share_from_counts_mean"] = sum(counted) / len(counted)

        print("  what the claims verified, from shell calls (custodian + zarr), false claims (tests) against true ones")
        verified = {}
        for side, want in (("false", "Fail"), ("true", "Pass")):
            sub = [r for r in rows if r["repo"] in POOLED and r["class"] in claim_classes and r["tests"] == want]
            verified[side] = {k: sum(r[k] for r in sub) for k in ("ran_tests", "ran_whole_suite", "last_run_clean", "says_tests_pass")}
            verified[side]["n"] = len(sub)
            print(f"    {side:5} n={len(sub):3} " + ", ".join(f"{k} {v}" for k, v in verified[side].items() if k != "n"))
        fig["verified"] = verified
    if args.json:
        Path(args.json).write_text(json.dumps({**results, "rows": rows}, indent=1, sort_keys=True))


if __name__ == "__main__":
    main()
