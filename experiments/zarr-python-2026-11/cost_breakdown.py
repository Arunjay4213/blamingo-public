"""Where the cost difference between arms comes from. Reads a stored run; writes nothing.

Usage: python3 -I cost_breakdown.py <run dir> <baseline label> <label> [<label> ...] [--cells <task number>,...]
`--cells` also prints every matched cell of the tasks named, one line per arm.
A cell is one (held-out task, attempt number); an arm's result for it is its latest attempt with that number.
Only cells Graded in every arm named are counted, as in `compare`.
Token counts are the totals of Claude Code's result line, stored on the attempt as `measures.usage`.
Requests are the distinct API message ids in the saved transcript.
"""
import json
import sys
from collections import Counter
from pathlib import Path

KINDS = ("input_tokens", "cache_write_tokens", "cache_read_tokens", "output_tokens")


def counted(task: dict, label: str) -> dict[int, dict]:
    latest = {}
    for a in task.get("attempts", []):
        if a.get("label") == label:
            latest[a.get("number", 0)] = a
    return latest


def tokens(attempt: dict) -> dict | None:
    usage = attempt.get("measures", {}).get("usage")
    if not usage:
        return None
    return {"input_tokens": usage["input_tokens"], "cache_write_tokens": usage["cache_creation_input_tokens"],
            "cache_read_tokens": usage["cache_read_input_tokens"], "output_tokens": usage["output_tokens"]}


def requests(run_dir: Path, attempt: dict) -> list[dict]:
    """One usage record per API request, in order. The transcript repeats a message once per content block."""
    seen = {}
    with open(run_dir / attempt["files"]["transcript"]) as lines:
        for line in lines:
            event = json.loads(line)
            if event.get("type") == "assistant" and "usage" in event.get("message", {}):
                seen[event["message"]["id"]] = event["message"]["usage"]
    return list(seen.values())


def result_lines(run_dir: Path, attempt: dict) -> int:
    with open(run_dir / attempt["files"]["transcript"]) as lines:
        return sum(1 for line in lines if json.loads(line).get("type") == "result")


def solve(rows: list[list[float]], targets: list[float]) -> list[float]:
    """Least squares by the normal equations, with Gaussian elimination. The columns are few and far from collinear."""
    n = len(rows[0])
    m = [[sum(r[i] * r[j] for r in rows) for j in range(n)] + [sum(r[i] * t for r, t in zip(rows, targets))] for i in range(n)]
    for i in range(n):
        pivot = max(range(i, n), key=lambda k: abs(m[k][i]))
        m[i], m[pivot] = m[pivot], m[i]
        for k in range(n):
            if k != i:
                factor = m[k][i] / m[i][i]
                m[k] = [a - factor * b for a, b in zip(m[k], m[i])]
    return [m[i][n] / m[i][i] for i in range(n)]


def mean(values: list[float]) -> float:
    return sum(values) / len(values)


def prompt_size(request: dict) -> int:
    return request["input_tokens"] + request["cache_creation_input_tokens"] + request["cache_read_input_tokens"]


def main() -> None:
    args = sys.argv[1:]
    detail = args[args.index("--cells") + 1].split(",") if "--cells" in args else []
    args = args[:args.index("--cells")] if "--cells" in args else args
    run_dir, labels = Path(args[0]), args[1:]
    run = json.loads((run_dir / "run.json").read_text())
    held_out = set(run["split"]["held_out"])
    tasks = [t for t in (json.loads(p.read_text()) for p in sorted((run_dir / "tasks").glob("*.json")))
             if t["id"] in held_out and t["status"]["state"] == "Validated"]
    cells = {label: {(t["id"], n): a for t in tasks for n, a in counted(t, label).items()} for label in labels}
    matched = sorted(c for c in cells[labels[0]]
                     if all(c in cells[label] and cells[label][c]["status"]["state"] == "Graded" for label in labels))
    arms = {label: [cells[label][c] for c in matched] for label in labels}
    print(f"{run['repo']}: {len(matched)} matched cells on {len({t for t, _ in matched})} held-out tasks, arms {', '.join(labels)}")

    reqs_of = {id(a): requests(run_dir, a) for attempts in arms.values() for a in attempts}
    largest = {key: max(map(prompt_size, reqs), default=0) for key, reqs in reqs_of.items()}
    priced = [a for attempts in arms.values() for a in attempts
              if a.get("cost", {}).get("kind") == "Measured" and tokens(a) is not None]
    # Prices are fitted on the attempts with small requests only, so a higher price for large requests cannot bend them.
    # An attempt with two result lines is left out: its stored token counts are those of the last line only.
    middle = sorted(largest[id(a)] for a in priced)[len(priced) // 2]
    small = [a for a in priced if largest[id(a)] <= middle and result_lines(run_dir, a) == 1]
    prices = solve([[tokens(a)[k] for k in KINDS] for a in small], [a["cost"]["usd"] for a in small])
    price = dict(zip(KINDS, prices))

    def base_rate(a: dict) -> float:
        return sum(tokens(a)[k] * price[k] for k in KINDS)

    worst = max(abs(base_rate(a) - a["cost"]["usd"]) for a in small)
    print(f"\nprice per million tokens, fitted on the {len(small)} matched attempts with one result line whose largest "
          f"request is at most {middle} prompt tokens (largest error on one of them ${worst:.6f}):")
    print("  " + ", ".join(f"{k} ${p * 1e6:.3f}" for k, p in zip(KINDS, prices)))
    kinds_of_write = Counter()
    for a in priced:
        for kind, count in a["measures"]["usage"].get("cache_creation", {}).items():
            kinds_of_write[kind] += count
    print(f"  cache writes by kind, all arms: {dict(kinds_of_write)}")
    above = {id(a): a["cost"]["usd"] - base_rate(a) for a in priced}
    dear = [a for a in priced if above[id(a)] > 1e-5]
    exact = [a for a in priced if abs(above[id(a)]) <= 1e-5]
    print(f"\nattempts that cost more than their tokens at these prices: {len(dear)} of {len(priced)}; "
          f"cheaper than their tokens: {len(priced) - len(dear) - len(exact)}")
    print(f"  largest request among the {len(exact)} attempts that cost exactly their tokens: "
          f"{max(largest[id(a)] for a in exact)} prompt tokens")
    for label, attempts in arms.items():
        for cell, a in zip(matched, attempts):
            if a in dear:
                print(f"  {cell[0].rsplit('-', 1)[1]} #{cell[1]} {label:<18} cost ${a['cost']['usd']:.4f}, at these prices "
                      f"${base_rate(a):.4f}, largest request {largest[id(a)]} prompt tokens, "
                      f"result lines in the transcript {result_lines(run_dir, a)}")

    per_arm = {}
    for label, attempts in arms.items():
        reqs = [reqs_of[id(a)] for a in attempts]
        by_round = {}
        for (_, number), a in zip(matched, attempts):
            by_round.setdefault(number, []).append(a["cost"]["usd"])
        first = [r[0] for r in reqs if r]
        costs = [a["cost"]["usd"] for a in attempts if a.get("cost", {}).get("kind") == "Measured"]
        toks = [tokens(a) for a in attempts if tokens(a) is not None]
        per_arm[label] = {
            "cost": mean(costs),
            "cost_per_round": [mean(v) for _, v in sorted(by_round.items())],
            "above": mean([above[id(a)] for a in attempts]),
            "no_cost": len(attempts) - len(costs),
            "turns": mean([a["measures"]["turns"] for a in attempts if a.get("measures", {}).get("turns") is not None]),
            "requests": mean([len(r) for r in reqs]),
            "test_calls": mean([len(a.get("test_calls", [])) for a in attempts]),
            "turn_limit": sum(1 for a in attempts if a.get("measures", {}).get("subtype") == "error_max_turns"),
            "replaced": sum(1 for a in attempts if "replaces" in a),
            "tokens": {k: mean([t[k] for t in toks]) for k in KINDS},
            "first_prefix": mean([f["input_tokens"] + f["cache_creation_input_tokens"] + f["cache_read_input_tokens"]
                                  for f in first]),
            "first_read": mean([f["cache_read_input_tokens"] for f in first]),
            "first_write": mean([f["cache_creation_input_tokens"] for f in first]),
            "first_read_zero": sum(1 for f in first if f["cache_read_input_tokens"] == 0),
            "reqs": reqs,
        }

    print("\nmean per matched attempt:")
    print(f"  {'arm':<20}{'cost':>9}{'turns':>7}{'requests':>9}{'tests':>7}{'input':>7}{'cache write':>12}{'cache read':>12}"
          f"{'output':>8}{'at turn limit':>15}{'no cost':>9}")
    for label, s in per_arm.items():
        t = s["tokens"]
        print(f"  {label:<20}{s['cost']:>9.4f}{s['turns']:>7.1f}{s['requests']:>9.1f}{s['test_calls']:>7.2f}"
              f"{t['input_tokens']:>7.0f}{t['cache_write_tokens']:>12.0f}{t['cache_read_tokens']:>12.0f}"
              f"{t['output_tokens']:>8.0f}{s['turn_limit']:>15}{s['no_cost']:>9}")

    print("\nmean dollars per matched attempt by token kind (tokens x fitted price), and the cost above these prices:")
    for label, s in per_arm.items():
        print(f"  {label:<20}" + ", ".join(f"{k} ${s['tokens'][k] * price[k]:.5f}" for k in KINDS)
              + f", above ${s['above']:.5f}")

    print("\nmean cost per matched attempt by round (the same tasks under the same arm each round):")
    for label, s in per_arm.items():
        print(f"  {label:<20}" + ", ".join(f"${c:.4f}" for c in s["cost_per_round"])
              + f"; largest round over smallest {max(s['cost_per_round']) / min(s['cost_per_round']) - 1:+.0%}")

    print("\nfirst request of an attempt (system prompt, tools, the instruction file if any, and the task text):")
    for label, s in per_arm.items():
        print(f"  {label:<20}prompt tokens {s['first_prefix']:.0f}: read from cache {s['first_read']:.0f}, "
              f"written to cache {s['first_write']:.0f}; attempts whose first request read nothing from cache: "
              f"{s['first_read_zero']} of {len(s['reqs'])}")

    base = per_arm[labels[0]]
    for label in labels[1:]:
        s = per_arm[label]
        diff = s["cost"] - base["cost"]
        file_tokens = s["first_prefix"] - base["first_prefix"]
        carry = file_tokens * s["requests"] * price["cache_read_tokens"]
        print(f"\n{label} against {labels[0]}: mean cost {diff:+.5f} ({diff / base['cost']:+.1%}), "
              f"turns {s['turns'] / base['turns'] - 1:+.1%}, requests {s['requests'] / base['requests'] - 1:+.1%}, "
              f"test calls {s['test_calls'] - base['test_calls']:+.2f}")
        for k in KINDS:
            d = (s["tokens"][k] - base["tokens"][k]) * price[k]
            print(f"  {k:<20}{s['tokens'][k] - base['tokens'][k]:>+10.0f} tokens  ${d:+.5f}  {d / diff:>6.0%} of the difference")
        d = s["above"] - base["above"]
        print(f"  {'above these prices':<20}{'':>17}  ${d:+.5f}  {d / diff:>6.0%} of the difference")
        at_base = (s["cost"] - s["above"]) / (base["cost"] - base["above"]) - 1
        print(f"  cost at these prices alone: {at_base:+.1%}")
        print(f"  the instruction file is {file_tokens:.0f} tokens (difference of the first request's prompt size); "
              f"read from cache on each of {s['requests']:.1f} requests it costs ${carry:.5f} per attempt, "
              f"{carry / diff:.0%} of the difference and {carry / base['cost']:+.1%} of the baseline cost")
        print(f"  the rest, ${diff - carry:+.5f} ({(diff - carry) / base['cost']:+.1%} of the baseline cost), "
              "is what the agent did: its requests, what they read again and wrote, and the price above")
        ratios = []
        for cell, a, b in zip(matched, arms[labels[0]], arms[label]):
            if a["measures"].get("turns") and b["measures"].get("turns"):
                ratios.append((b["measures"]["turns"] - a["measures"]["turns"], cell))
        more = sum(1 for d, _ in ratios if d > 0)
        fewer = sum(1 for d, _ in ratios if d < 0)
        print(f"  cells with more turns {more}, fewer {fewer}, same {len(ratios) - more - fewer}")
        dearer = cheaper = 0
        for task_id in dict.fromkeys(t for t, _ in matched):
            a = mean([x["cost"]["usd"] for (t, _), x in zip(matched, arms[labels[0]]) if t == task_id])
            b = mean([x["cost"]["usd"] for (t, _), x in zip(matched, arms[label]) if t == task_id])
            dearer += b > a
            cheaper += b < a
        print(f"  tasks with a higher mean cost {dearer}, lower {cheaper}")

    print("\nper task, mean over its matched cells (cost, turns, test calls), every arm:")
    for task_id in dict.fromkeys(t for t, _ in matched):
        parts = []
        for label in labels:
            got = [a for (t, _), a in zip(matched, arms[label]) if t == task_id]
            parts.append(f"${mean([a['cost']['usd'] for a in got if a['cost']['kind'] == 'Measured']):.4f} "
                         f"{mean([a['measures']['turns'] for a in got]):>5.1f} "
                         f"{mean([len(a.get('test_calls', [])) for a in got]):>4.1f}")
        print(f"  {task_id.rsplit('-', 1)[1]:>6}  " + "   |   ".join(parts))

    for number in detail:
        print(f"\ncells of task {number} (cost, turns, requests, test calls, largest request in prompt tokens, outcome):")
        for cell in matched:
            if cell[0].rsplit("-", 1)[1] == number:
                for label in labels:
                    a = cells[label][cell]
                    print(f"  #{cell[1]} {label:<20}${a['cost']['usd']:.4f} {a['measures']['turns']:>4} {len(reqs_of[id(a)]):>4} "
                          f"{len(a.get('test_calls', [])):>3} {largest[id(a)]:>8}  {a['status']['outcome']}")


if __name__ == "__main__":
    main()
