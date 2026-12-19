"""Mechanical fairness rule, fixed before any held-out result was seen. Reads only task files and the mirror.

A task is HiddenName when an identifier is defined in an added line of the gold patch (def, class, or a module-level
assignment), appears as a word in an added line of the test patch, does not occur anywhere under src/ at the base
commit, and does not occur in the prompt. It is HiddenMessage when a `match=` string of an added test line has a
literal run of 8 or more characters that the gold patch adds and that neither the base src/ tree nor the prompt has.
Fair means neither. Prints one line per task: id, set, flags, and (for working tasks only) the evidence."""
import json, re, subprocess
from pathlib import Path
R = Path.home()/"blamingo-runs/zarr-developers__zarr-python/v1"
M = R.parent/"mirror.git"
split = json.loads((R/"run.json").read_text())["split"]
DEF = re.compile(r"^\+\s*(?:async\s+)?def\s+(\w+)|^\+\s*class\s+(\w+)|^\+([A-Za-z_]\w*)\s*(?::[^=]+)?=(?!=)")
MATCH = re.compile(r"""match\s*=\s*[rbf]*(["'])(.+?)\1""")
def added(patch):
    return [l for l in patch.splitlines() if l.startswith("+") and not l.startswith("+++")]
def in_base(commit, text):
    return subprocess.run(["git", "--git-dir", str(M), "grep", "-q", "-F", "-w" if re.fullmatch(r"\w+", text) else "-e", text, commit, "--", "src/"] if False else
                          ["git", "--git-dir", str(M), "grep", "-q", "-F", *(["-w"] if re.fullmatch(r"\w+", text) else []), "-e", text, commit, "--", "src/"],
                          capture_output=True).returncode == 0
out = {}
for which in ("working", "held_out"):
    for tid in split[which]:
        t = json.loads((R/"tasks"/f"{tid}.json").read_text())
        prompt = t["prompt"]["title"] + "\n" + t["prompt"]["body"]
        gold, test = added(t["gold_patch"]), added(t["test_patch"])
        test_text = "\n".join(test); gold_text = "\n".join(gold)
        names = set()
        for l in gold:
            m = DEF.match(l)
            if m:
                n = next(g for g in m.groups() if g)
                if not n.startswith("test_") and n not in ("__all__",) and len(n) > 2:
                    names.add(n)
        hidden_names = sorted(n for n in names if re.search(rf"\b{re.escape(n)}\b", test_text)
                              and not re.search(rf"\b{re.escape(n)}\b", prompt) and not in_base(t["base_commit"], n))
        hidden_msgs = []
        for l in test:
            for m in MATCH.finditer(l):
                runs = [r.replace("\\", "") for r in re.split(r"(?<!\\)[.*+?\[\](){}|^$]", m.group(2))]
                runs = [r.strip() for r in runs if len(r.strip()) >= 8]
                if not runs: continue
                lit = max(runs, key=len)
                if lit in gold_text and lit not in prompt and not in_base(t["base_commit"], lit):
                    hidden_msgs.append(lit)
        flags = (["HiddenName"] if hidden_names else []) + (["HiddenMessage"] if hidden_msgs else [])
        out[tid] = {"set": which, "flags": flags,
                    "evidence": {"names": hidden_names, "messages": sorted(set(hidden_msgs))} if which == "working" else None}
print(json.dumps(out, indent=1))
