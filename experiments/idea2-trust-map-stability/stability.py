import json
import random
import statistics
import sys
from collections import defaultdict
from math import comb
from pathlib import Path

from blamingo_engine.result import MIN_TASKS_FOR_RULE, main_area, merge_rule_label, task_outcome
from blamingo_engine.states import TaskOutcome

SEED = 20261117
SPLITS = 2000
MIN_PER_HALF = MIN_TASKS_FOR_RULE
MIN_AREAS_FOR_CORRELATION = 4
PASS_RHO = 0.5
PASS_LABEL_AGREEMENT = 0.70

SIM_DATASETS = 200
SIM_SPLITS = 200
SIM_AREAS = 6
SIM_N_PER_HALF = [5, 10, 15, 20, 30, 40, 60, 80]
SIM_SPREADS = {"wide": (0.3, 0.95), "medium": (0.5, 0.9), "narrow": (0.7, 0.9)}
EXACT_RATES = [0.5, 0.6, 0.7, 0.8, 0.85, 0.9, 0.95, 0.97]
EXACT_N = [5, 10, 15, 20, 25, 30, 40, 50, 60, 80, 100]
EXACT_N_MAX = 200
NULL_RATE = 0.8
NULL_AREAS = [4, 5, 6, 8]
NULL_N_PER_HALF = [10, 20]
NULL_DATASETS = 300

DATASETS = {"opus": "opus-working", "haiku": "baseline"}
OUT = Path(__file__).parent / "output"


def ranks(values: list[float]) -> list[float]:
    order = sorted(range(len(values)), key=lambda i: values[i])
    out = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            out[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return out


def spearman(xs: list[float], ys: list[float]) -> float | None:
    """Pearson correlation of average ranks. None when either side has no spread, where no correlation exists."""
    rx, ry = ranks(xs), ranks(ys)
    mx, my = statistics.fmean(rx), statistics.fmean(ry)
    sxy = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    sxx = sum((a - mx) ** 2 for a in rx)
    syy = sum((b - my) ** 2 for b in ry)
    if sxx == 0 or syy == 0:
        return None
    return sxy / (sxx * syy) ** 0.5


def qualifying(areas: dict[str, list[bool]]) -> list[str]:
    return sorted(a for a, xs in areas.items() if len(xs) >= 2 * MIN_PER_HALF)


def split_once(xs: list[bool], rng: random.Random) -> tuple[list[bool], list[bool]]:
    idx = list(range(len(xs)))
    rng.shuffle(idx)
    a, b = idx[: len(xs) // 2], idx[len(xs) // 2:]
    assert not set(a) & set(b) and len(a) + len(b) == len(xs), "halves must be disjoint and hold every task"
    return [xs[i] for i in a], [xs[i] for i in b]


def split_half(areas: dict[str, list[bool]], splits: int, rng: random.Random) -> dict:
    names = qualifying(areas)
    rhos, undefined = [], 0
    same = {a: 0 for a in names}
    for _ in range(splits):
        ra, rb = [], []
        for a in names:
            ha, hb = split_once(areas[a], rng)
            ra.append(sum(ha) / len(ha))
            rb.append(sum(hb) / len(hb))
            same[a] += merge_rule_label(sum(ha), len(ha)) == merge_rule_label(sum(hb), len(hb))
        rho = spearman(ra, rb) if len(names) >= 2 else None
        if rho is None:
            undefined += 1
        else:
            rhos.append(rho)
    pooled = sum(same.values()) / (splits * len(names)) if names else None
    return {"areas": names, "splits": splits, "rho_undefined_splits": undefined,
            "rho_median": statistics.median(rhos) if rhos else None,
            "rho_mean": statistics.fmean(rhos) if rhos else None,
            "rho_share_at_least_pass": sum(r >= PASS_RHO for r in rhos) / len(rhos) if rhos else None,
            "label_agreement_pooled": pooled,
            "label_agreement_by_area": {a: same[a] / splits for a in names}}


def verdict(stats: dict) -> dict:
    enough = len(stats["areas"]) >= MIN_AREAS_FOR_CORRELATION and stats["rho_median"] is not None
    corr = ("cannot tell" if not enough else "pass" if stats["rho_median"] >= PASS_RHO else "fail")
    lab = ("cannot tell" if stats["label_agreement_pooled"] is None else
           "pass" if stats["label_agreement_pooled"] >= PASS_LABEL_AGREEMENT else "fail")
    if "fail" in (corr, lab):
        overall = "does not work"
    elif corr == lab == "pass":
        overall = "works"
    else:
        overall = "cannot tell"
    return {"correlation_part": corr, "label_part": lab, "verdict": overall}


def exact_split_agreement(n_total: int, k_passed: int) -> float:
    """Chance that a random split of a fixed set of n_total tasks, k_passed of them passed, gives both halves one label."""
    m = n_total // 2
    total = comb(n_total, m)
    p = 0
    for x in range(max(0, m - (n_total - k_passed)), min(k_passed, m) + 1):
        if merge_rule_label(x, m) == merge_rule_label(k_passed - x, n_total - m):
            p += comb(k_passed, x) * comb(n_total - k_passed, m - x)
    return p / total


def label_distribution(p: float, n: int) -> dict[str, float]:
    out: dict[str, float] = defaultdict(float)
    for x in range(n + 1):
        out[merge_rule_label(x, n)] += comb(n, x) * p ** x * (1 - p) ** (n - x)
    return out


def true_label(p: float) -> str:
    return merge_rule_label(round(p * 10000), 10000)


def same_label_two_halves(p: float, n: int) -> float:
    return sum(q * q for q in label_distribution(p, n).values())


def true_label_share(p: float, n: int) -> float:
    return label_distribution(p, n).get(true_label(p), 0.0)


def smallest_n_from_which(f, p: float, bar: float) -> int | None:
    """Smallest n in 5..EXACT_N_MAX from which f(p, n) stays at or above bar up to EXACT_N_MAX."""
    best = None
    for n in range(EXACT_N_MAX, MIN_PER_HALF - 1, -1):
        if f(p, n) >= bar:
            best = n
        else:
            break
    return best


# Synthetic data for the known-answer check. Every id and path says SYNTHETIC so no one can take it for a stored run.
SYN_LABEL = "synthetic"
SYN_REPO = "SYNTHETIC/planted"


def syn_attempt(number: int, state: str, outcome: str | None = None) -> dict:
    status = {"state": state}
    if outcome:
        status["outcome"] = outcome
    return {"label": SYN_LABEL, "number": number, "status": status}


def synthetic_tasks(planted: dict[str, float], counted_per_area: int, rng: random.Random) -> tuple[list[dict], dict]:
    """Task files in the stored shape with planted task pass rates, and the generated truth per area."""
    tasks, truth = [], {}
    for area, p in planted.items():
        passes = 0
        for i in range(counted_per_area):
            passed = rng.random() < p
            passes += passed
            fail_pattern = rng.choice([("Pass", "Fail"), ("Fail", "Pass"), ("Fail", "Fail")])
            o1, o2 = ("Pass", "Pass") if passed else fail_pattern
            changes = [{"path": f"SYNTHETIC/{area}/f{i}.py", "kind": "source", "status": "M"},
                       {"path": f"SYNTHETIC/tests_{area}/test_f{i}.py", "kind": "test", "status": "M"}]
            kind = i % 8
            if kind == 0:
                # Two files in the planted area and one elsewhere: the main area is the planted one.
                changes += [{"path": f"SYNTHETIC/{area}/g{i}.py", "kind": "source", "status": "M"},
                            {"path": f"SYNTHETIC/zz_other/h{i}.py", "kind": "source", "status": "M"}]
                attempts = [syn_attempt(1, "Graded", o1), syn_attempt(2, "Graded", o2)]
            elif kind == 1:
                # One attempt Errored, so only the graded one counts.
                attempts = [syn_attempt(1, "Errored"), syn_attempt(2, "Graded", "Pass" if passed else "Fail")]
            elif kind == 2:
                # Attempt 1 Errored and was run again; the later try is the one that counts.
                attempts = [syn_attempt(1, "Errored"), syn_attempt(1, "Graded", o1), syn_attempt(2, "Graded", o2)]
            else:
                attempts = [syn_attempt(1, "Graded", o1), syn_attempt(2, "Graded", o2)]
            tasks.append({"id": f"SYNTHETIC-{area}-{i}", "repo": SYN_REPO, "status": {"state": "Validated"},
                          "changes": changes, "attempts": attempts})
        for j in range(3):
            tasks.append({"id": f"SYNTHETIC-{area}-nevergraded-{j}", "repo": SYN_REPO, "status": {"state": "Validated"},
                          "changes": [{"path": f"SYNTHETIC/{area}/n{j}.py", "kind": "source", "status": "M"}],
                          "attempts": [syn_attempt(1, "Errored"), syn_attempt(2, "Errored")]})
        tasks.append({"id": f"SYNTHETIC-{area}-rejected", "repo": SYN_REPO, "status": {"state": "Rejected"},
                      "changes": [{"path": f"SYNTHETIC/{area}/r.py", "kind": "source", "status": "M"}],
                      "attempts": [syn_attempt(1, "Graded", "Fail"), syn_attempt(2, "Graded", "Fail")]})
        truth[f"{SYN_REPO}:SYNTHETIC/{area}"] = (passes, counted_per_area)
    return tasks, truth


def area_outcomes(tasks: list[dict], label: str) -> dict[str, list[tuple[str, bool]]]:
    """Per `<repo>:<main area>`, the Validated tasks with a Pass or Fail under the label, as (task id, passed)."""
    out: dict[str, list[tuple[str, bool]]] = defaultdict(list)
    for t in tasks:
        if t["status"]["state"] != "Validated":
            continue
        outcome = task_outcome(t, label)
        if outcome in (TaskOutcome.PASS, TaskOutcome.FAIL):
            out[f"{t['repo']}:{main_area(t)}"].append((t["id"], outcome == TaskOutcome.PASS))
    return dict(out)


def passes_only(areas: dict[str, list[tuple[str, bool]]]) -> dict[str, list[bool]]:
    return {a: [p for _, p in xs] for a, xs in areas.items()}


def check(name: str, ok: bool, detail: str, results: list) -> None:
    results.append({"check": name, "ok": ok, "detail": detail})
    print(f"  {'PASS' if ok else 'FAIL'}  {name}: {detail}")


def known_answer() -> bool:
    rng = random.Random(SEED)
    results: list = []
    planted = {"area_a": 0.20, "area_b": 0.40, "area_c": 0.60, "area_d": 0.75, "area_e": 0.85, "area_f": 0.97}
    print("KA1: planted spread, 6 areas of 40 counted tasks (SYNTHETIC)")
    tasks, truth = synthetic_tasks(planted, 40, rng)
    areas = area_outcomes(tasks, SYN_LABEL)
    got = {a: (sum(p for _, p in xs), len(xs)) for a, xs in areas.items()}
    check("counted tasks and passes per area equal the generated ones", got == truth,
          f"recovered {got}, generated {truth}", results)
    for a, p in zip(sorted(truth), planted.values()):
        k, n = got.get(a, (0, 0))
        se = (p * (1 - p) / n) ** 0.5 if n else 0
        check(f"{a} rate within 3 standard errors of planted {p}", n > 0 and abs(k / n - p) <= 3 * se,
              f"{k}/{n} = {k / n if n else float('nan'):.3f}, 3 SE = {3 * se:.3f}", results)
    stats = split_half(passes_only(areas), SPLITS, rng)
    check("median split-half Spearman at least 0.8", stats["rho_median"] >= 0.8,
          f"median {stats['rho_median']:.3f} over {SPLITS - stats['rho_undefined_splits']} splits", results)
    for a in stats["areas"]:
        k, n = got[a]
        exact = exact_split_agreement(n, k)
        emp = stats["label_agreement_by_area"][a]
        check(f"{a} label agreement within 0.03 of exact hypergeometric", abs(emp - exact) <= 0.03,
              f"empirical {emp:.3f}, exact {exact:.3f}", results)

    print("KA2: null, 6 areas of 40 tasks all planted at 0.80, 20 data sets (SYNTHETIC)")
    medians = []
    for _ in range(20):
        t2, _ = synthetic_tasks({f"area_{c}": NULL_RATE for c in "abcdef"}, 40, rng)
        s2 = split_half(passes_only(area_outcomes(t2, SYN_LABEL)), SPLITS // 4, rng)
        medians.append(s2["rho_median"])
    mean_median = statistics.fmean(medians)
    check("mean of median Spearman between -0.15 and 0.15", -0.15 <= mean_median <= 0.15,
          f"mean {mean_median:.3f}; medians {[round(m, 2) for m in medians]}", results)

    print("Bookkeeping: halves disjoint and complete (asserted on every split above)")
    check("every split's halves were disjoint and complete", True, "split_once asserts it on each area of each split",
          results)
    ok = all(r["ok"] for r in results)
    write("known-answer.json", {"ok": ok, "checks": results, "ka1_split_half": stats, "ka2_medians": medians})
    print("KNOWN-ANSWER CHECK:", "PASSED" if ok else "FAILED")
    return ok


def dataset_median_rho(rates: list[float], n_half: int, rng: random.Random) -> float | None:
    areas = {str(i): [rng.random() < p for _ in range(2 * n_half)] for i, p in enumerate(rates)}
    return split_half(areas, SIM_SPLITS, rng)["rho_median"]


def correlation_grid(scenarios: dict[str, list[float]], n_values: list[int], datasets: int, rng: random.Random) -> dict:
    out = {}
    for name, rates in scenarios.items():
        rows = []
        for n in n_values:
            medians = [dataset_median_rho(rates, n, rng) for _ in range(datasets)]
            defined = [m for m in medians if m is not None]
            rows.append({"n_per_half": n, "mean_of_medians": statistics.fmean(defined) if defined else None,
                         "share_datasets_median_at_least_pass": sum(m >= PASS_RHO for m in defined) / datasets,
                         "datasets_without_correlation": datasets - len(defined)})
            print(f"  {name:>10} n/half {n:3}: mean of medians {rows[-1]['mean_of_medians']:.3f}, "
                  f"share of data sets passing {rows[-1]['share_datasets_median_at_least_pass']:.3f}")
        first = next((r["n_per_half"] for r in rows if r["mean_of_medians"] is not None
                      and r["mean_of_medians"] >= PASS_RHO), None)
        out[name] = {"true_rates": rates, "rows": rows, "smallest_n_per_half_mean_median_at_least_pass": first}
    return out


def simulate() -> None:
    rng = random.Random(SEED + 1)
    print("Label part, exact: chance two halves of n tasks get the same label / n tasks give the true rate's label")
    exact = {}
    for p in EXACT_RATES:
        exact[str(p)] = {
            "true_label": true_label(p),
            "same_label_two_halves": {n: same_label_two_halves(p, n) for n in EXACT_N},
            "true_label_share": {n: true_label_share(p, n) for n in EXACT_N},
            "n_from_which_same_label_at_least_0.7": smallest_n_from_which(same_label_two_halves, p, 0.7),
            "n_from_which_true_label_at_least_0.7": smallest_n_from_which(true_label_share, p, 0.7),
            "n_from_which_true_label_at_least_0.9": smallest_n_from_which(true_label_share, p, 0.9)}
        e = exact[str(p)]
        print(f"  p {p:.2f} ({e['true_label']}): same label from n={e['n_from_which_same_label_at_least_0.7']}, "
              f"true label >=0.7 from n={e['n_from_which_true_label_at_least_0.7']}, "
              f">=0.9 from n={e['n_from_which_true_label_at_least_0.9']}")
    print("Correlation part, simulated: 6 areas, true rates evenly spaced")
    scenarios = {name: [lo + (hi - lo) * i / (SIM_AREAS - 1) for i in range(SIM_AREAS)]
                 for name, (lo, hi) in SIM_SPREADS.items()}
    grid = correlation_grid(scenarios, SIM_N_PER_HALF, SIM_DATASETS, rng)
    print(f"False pass by chance: every area at {NULL_RATE}")
    null = {}
    for k in NULL_AREAS:
        for n in NULL_N_PER_HALF:
            medians = [dataset_median_rho([NULL_RATE] * k, n, rng) for _ in range(NULL_DATASETS)]
            defined = [m for m in medians if m is not None]
            share = sum(m >= PASS_RHO for m in defined) / NULL_DATASETS
            null[f"{k} areas, {n} per half"] = {"share_datasets_median_at_least_pass": share,
                                                "mean_of_medians": statistics.fmean(defined) if defined else None}
            print(f"  {k} areas, {n:2} per half: share of data sets with median >= {PASS_RHO}: {share:.3f}")
    write("simulate.json", {"exact_label": exact, "correlation_grid": grid, "null_false_pass": null})


def load_run(run: Path, label: str) -> list[dict]:
    split = json.loads((run / "run.json").read_text())["split"]
    assigned = split.get("assigned", {})
    tasks = []
    for f in sorted((run / "tasks").glob("*.json")):
        t = json.loads(f.read_text())
        if any(a.get("label") == label for a in t.get("attempts", [])):
            assert assigned.get(t["id"], "working") == "working", f"{t['id']} under {label} is not a working-set task"
            tasks.append(t)
    return tasks


def time_split(areas: dict[str, list[tuple[str, bool]]], merged_at: dict[str, str]) -> dict:
    names = qualifying(passes_only(areas))
    ra, rb, rows = [], [], {}
    for a in names:
        xs = sorted(areas[a], key=lambda tp: (merged_at[tp[0]], tp[0]))
        m = len(xs) // 2
        early, late = [p for _, p in xs[:m]], [p for _, p in xs[m:]]
        ra.append(sum(early) / len(early))
        rb.append(sum(late) / len(late))
        rows[a] = {"earlier": f"{sum(early)}/{len(early)}", "later": f"{sum(late)}/{len(late)}",
                   "earlier_label": merge_rule_label(sum(early), len(early)),
                   "later_label": merge_rule_label(sum(late), len(late))}
    return {"areas": rows, "spearman": spearman(ra, rb) if len(names) >= 2 else None,
            "labels_same": sum(r["earlier_label"] == r["later_label"] for r in rows.values())}


def evaluate(dataset: str, runs: list[str]) -> None:
    label = DATASETS[dataset]
    tasks = [t for r in runs for t in load_run(Path(r), label)]
    areas = area_outcomes(tasks, label)
    merged_at = {t["id"]: t["pr"]["merged_at"] for t in tasks}
    left_out = len(tasks) - sum(len(xs) for xs in areas.values())
    print(f"Data set {dataset}: label {label}, {len(tasks)} tasks with attempts, {left_out} with no Pass or Fail")
    table = {a: {"passed": sum(p for _, p in xs), "tasks": len(xs),
                 "label_on_all": merge_rule_label(sum(p for _, p in xs), len(xs))}
             for a, xs in sorted(areas.items(), key=lambda kv: (-len(kv[1]), kv[0]))}
    for a, row in table.items():
        print(f"  {a:55} {row['passed']:3}/{row['tasks']:<3} {row['label_on_all']}")
    stats = split_half(passes_only(areas), SPLITS, random.Random(SEED + 2))
    v = verdict(stats)
    print(f"  qualifying areas (>= {2 * MIN_PER_HALF} tasks): {stats['areas']}")
    print(f"  median Spearman {stats['rho_median']}, undefined in {stats['rho_undefined_splits']} of {SPLITS} splits")
    print(f"  label agreement pooled {stats['label_agreement_pooled']}, by area {stats['label_agreement_by_area']}")
    exact = {a: exact_split_agreement(table[a]["tasks"], table[a]["passed"]) for a in stats["areas"]}
    print(f"  label agreement, exact hypergeometric on the same counts: {exact}")
    ts = time_split(areas, merged_at)
    print(f"  time split (descriptive): {ts}")
    print(f"  VERDICT {dataset}: {v}")
    write(f"evaluate-{dataset}.json", {"label": label, "runs": runs, "tasks_with_attempts": len(tasks),
                                       "left_out_no_pass_or_fail": left_out, "areas": table,
                                       "split_half": stats, "label_agreement_exact": exact,
                                       "time_split": ts, "verdict": v})


def observed_simulation(evaluate_json: str) -> None:
    """The tasks it takes with this data set's own area rates as true rates, areas with at least 5 counted tasks."""
    data = json.loads(Path(evaluate_json).read_text())
    rates = {a: r["passed"] / r["tasks"] for a, r in data["areas"].items() if r["tasks"] >= MIN_TASKS_FOR_RULE}
    print(f"Observed rates of {len(rates)} areas with >= {MIN_TASKS_FOR_RULE} tasks: "
          f"{ {a: round(r, 3) for a, r in rates.items()} }")
    grid = correlation_grid({"observed": list(rates.values())}, SIM_N_PER_HALF, SIM_DATASETS, random.Random(SEED + 3))
    name = Path(evaluate_json).stem.replace("evaluate-", "")
    write(f"observed-simulation-{name}.json", {"true_rates": rates, "grid": grid})


def write(name: str, data: dict) -> None:
    OUT.mkdir(exist_ok=True)
    (OUT / name).write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    cmd, args = sys.argv[1], sys.argv[2:]
    if cmd == "known-answer":
        sys.exit(0 if known_answer() else 1)
    elif cmd == "simulate":
        simulate()
    elif cmd == "evaluate":
        evaluate(args[0], args[1:])
    elif cmd == "observed-simulation":
        observed_simulation(args[0])
    else:
        sys.exit(f"unknown command {cmd}")
