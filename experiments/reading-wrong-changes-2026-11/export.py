"""export.py OUT RUN=LABEL ...: one dossier per task that has a change CI would pass and the team's tests fail."""
import collections, json, pathlib, sys
from blamingo_engine.store import RunPaths, load_tasks
BAD = {"failed", "error"}
out = pathlib.Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
kinds = collections.Counter(); index = []
def cut(text, n=420):
    lines = (text or "").splitlines()
    return "\n".join(lines[:n]) + (f"\n... [{len(lines) - n} more lines cut]" if len(lines) > n else "")
for spec in sys.argv[2:]:
    run, label = spec.split("=")
    repo = pathlib.Path(run).parent.name
    for t in load_tasks(RunPaths(pathlib.Path(run))):
        fixed = set((t.get("validation") or {}).get("fixed_tests", {}).get("tests", []))
        latest = {}
        for a in t.get("attempts", []):
            if a.get("label") == label:
                latest[a["number"]] = a
        graded = [a for _, a in sorted(latest.items()) if a["status"]["state"] == "Graded" and a.get("gate_check", {}).get("state") in ("Passed", "Failed")]
        picked = None
        for a in graded:
            res = a["grade_check"].get("test_results") or {}
            right = a["status"]["outcome"] == "Pass"
            broke = [k for k, v in res.items() if v in BAD and k not in fixed]
            if a["gate_check"]["state"] == "Passed" and not broke and not right and res:
                picked = (a, res); break
        if not picked:
            continue
        a, res = picked
        kinds[a.get("statement_kind")] += 1
        missed = sorted(k for k in fixed if res.get(k) != "passed")
        outcomes = ["right" if x["status"]["outcome"] == "Pass" else "wrong" for x in graded]
        prompt = a.get("prompt"); prompt = prompt if isinstance(prompt, str) else json.dumps(prompt, indent=1)
        name = f"{repo}--{t['id'].split('-')[-1]}"
        (out / f"{name}.md").write_text(
            f"# {name}\n\nRepo: {repo}. Task: {t['id']}. Agent label: {label}. Attempt shown: #{a['number']}. All graded attempts of this task: {', '.join(outcomes)}.\n\n"
            f"## 1. The task exactly as the agent saw it\n\n```\n{cut(prompt, 260)}\n```\n\n"
            f"## 2. The agent's change (it passed the repo's lint, format, type and release-note checks, and broke no test that passed before)\n\n```diff\n{cut(a.get('diff'))}\n```\n\n"
            f"## 3. The team's tests for this pull request that the agent's change fails ({len(missed)} of {len(fixed)})\n\n" + "\n".join(f"- {m}" for m in missed[:40]) + "\n\n"
            f"## 4. End of the test log\n\n```\n{cut(a['grade_check'].get('log_tail'), 120)}\n```\n\n"
            f"## 5. The team's tests as merged (hidden from the agent)\n\n```diff\n{cut(t.get('test_patch'))}\n```\n\n"
            f"## 6. The team's own change as merged (hidden from the agent)\n\n```diff\n{cut(t.get('gold_patch'))}\n```\n")
        index.append({"item": name, "repo": repo, "attempts": outcomes, "missed": len(missed), "fixed": len(fixed), "statement_kind": a.get("statement_kind")})
(out / "index.json").write_text(json.dumps(index, indent=1))
print(len(index), dict(kinds), collections.Counter(i["repo"] for i in index))
