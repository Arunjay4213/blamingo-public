"""Print the write-up's tables in markdown from counts.json, so no number in README.md is typed by hand."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
counts = json.loads((HERE / "counts.json").read_text())
ranking = [ln.split()[1] for ln in (HERE / "ranking.txt").read_text().splitlines()[1:]]


def frac(k, n):
    return f"{k} of {n} ({k / n:.1%})" if n else "-"


print("### Ranking\n")
print("| Rank | Repo | First-push fix (the score) | Bot autofix | Maintainer request | Not the score: without docs checks |"
      " Measured of task-like |")
print("|---|---|---|---|---|---|---|")
for i, repo in enumerate(ranking, 1):
    c = counts[repo]
    n = c["with_ci"]
    print(f"| {i}{' (chosen)' if i <= 5 else ''} | `{repo}` | {frac(c['first_push_fix'], n)} | "
          f"{frac(c['bot_autofix'], n)} | {frac(c['maintainer_request'], n)} | "
          f"{frac(c['first_push_fix_without_docs'], n)} | {c['measured']} of {c['task_like_human']} |")

print("\n### Checks behind each first-push fix share\n")
print("| Repo | By category (pull requests) | The checks that failed first and passed later most often |")
print("|---|---|---|")
for repo in ranking:
    c = counts[repo]
    cats = ", ".join(f"{k} {v}" for k, v in sorted(c["first_push_fix_by_category"].items(), key=lambda kv: -kv[1]))
    checks = "; ".join(f"`{k}` {v}" for k, v in list(c["first_push_fix_checks"].items())[:4])
    print(f"| `{repo}` | {cats} | {checks} |")

print("\n### Filter\n")
print("| Repo | Merged | Human | Task-like human | Filter |")
print("|---|---|---|---|---|")
for repo, c in counts.items():
    verdict = "pass" if c["filter"] == "pass" else c["filter"]
    print(f"| `{repo}` | {c.get('merged', '-')} | {c.get('merged_human', '-')} | {c.get('task_like_human', '-')} | "
          f"{verdict} |")
