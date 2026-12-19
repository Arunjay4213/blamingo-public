"""Totals the recorded model calls (every calls.jsonl under the folders given): tokens and dollars
by step, per case, the share of each prompt that repeats the start of an earlier prompt of the same
case (what provider prompt caching could serve), and calls whose step and prompt were sent before
(what an exact-call cache could serve). Reads only; prints JSON.

Usage: python3 model_calls.py OUT_JSON FOLDER [FOLDER ...]
"""

import json
import sys
from collections import defaultdict
from pathlib import Path


def common_prefix(a, b):
    n = min(len(a), len(b))
    i = 0
    while i < n and a[i] == b[i]:
        i += 1
    return i


def main(out_path, folders):
    files = sorted(f for folder in folders for f in Path(folder).rglob("calls.jsonl"))
    by_step = defaultdict(lambda: defaultdict(float))
    by_case = {}
    seen = {}
    repeats = {"calls": 0, "usd": 0.0, "input_tokens": 0, "examples": []}
    prefix = {"prompt_chars": 0, "shared_chars": 0, "input_tokens": 0, "shared_tokens_estimate": 0.0}
    for f in files:
        case_key = str(f.parent)
        earlier = []
        case = by_case.setdefault(case_key, defaultdict(float))
        for line in f.read_text().splitlines():
            call = json.loads(line)
            if "prompt" not in call or "call" not in call:
                continue  # a record of HTTP calls to the server (build 4), not of model calls
            step = call["call"]
            prompt = call.get("prompt", "")
            spends = call.get("spend") or []
            tin = sum(s["input_tokens"] for s in spends)
            tout = sum(s["output_tokens"] for s in spends)
            usd = sum(s["usd"] for s in spends)
            row = by_step[step]
            row["calls"] += 1
            row["responses"] += len(spends)
            row["input_tokens"] += tin
            row["output_tokens"] += tout
            row["usd"] += usd
            row["prompt_chars"] += len(prompt)
            case["calls"] += 1
            case["usd"] += usd
            case["input_tokens"] += tin
            case["output_tokens"] += tout
            shared = max((common_prefix(prompt, p) for p in earlier), default=0)
            prefix["prompt_chars"] += len(prompt)
            prefix["shared_chars"] += shared
            prefix["input_tokens"] += tin
            if prompt:
                prefix["shared_tokens_estimate"] += tin * shared / len(prompt)
            row["shared_prefix_chars"] += shared
            earlier.append(prompt)
            key = (step, prompt)
            if key in seen:
                kind = "same_record" if seen[key] == case_key else "another_record"
                repeats["calls"] += 1
                repeats["usd"] += usd
                repeats["input_tokens"] += tin
                by_kind = repeats.setdefault(kind, defaultdict(lambda: {"calls": 0, "usd": 0.0}))
                by_kind[step]["calls"] += 1
                by_kind[step]["usd"] += usd
                if kind == "another_record" and len(repeats["examples"]) < 10:
                    repeats["examples"].append({"step": step, "first": seen[key], "again": case_key})
            else:
                seen[key] = case_key
    totals = defaultdict(float)
    for row in by_step.values():
        for k, v in row.items():
            totals[k] += v
    result = {
        "files": len(files),
        "totals": totals,
        "by_step": dict(sorted(by_step.items(), key=lambda kv: -kv[1]["usd"])),
        "by_case": dict(sorted(by_case.items(), key=lambda kv: -kv[1]["usd"])),
        "prefix_shared_with_an_earlier_prompt_of_the_case": prefix,
        "exact_repeats_of_step_and_prompt": repeats,
    }
    Path(out_path).write_text(json.dumps(result, indent=1))
    print(json.dumps({k: result[k] for k in ("files", "totals", "prefix_shared_with_an_earlier_prompt_of_the_case")}, indent=1))
    print(json.dumps({k: {m: round(v, 4) for m, v in r.items()} for k, r in result["by_step"].items()}, indent=1))
    print(json.dumps({k: v for k, v in repeats.items() if k != "examples"}))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:])
