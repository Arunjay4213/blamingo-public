"""Per base commit of the sample: the repo's root instruction files and what an agent's session loads of them, by the
engine's rule (engine/README.md, Instruction files; Claude Code 2.1.326): a root CLAUDE.md at session start, a file
it imports with `@path` with it, and a root AGENTS.md only where there is no CLAUDE.md. Also whether AGENTS.md holds
the section the `changelog` check quotes, and which file `gap` would write its line to (`fix.fix_files`).
Run from engine/: uv run python ../experiments/mne-python-blind-2026-11/instruction_files.py <run dir>
"""

import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

from blamingo_engine.fix import IMPORTS_AGENTS_FILE, fix_files

SECTION = "Changelog is per-PR fragment files (towncrier), not a single hand-edited file"
run = Path(sys.argv[1])
mirror = run.parent / "mirror.git"
ids = json.loads((run / "run.json").read_text())["validate_sample"]["tasks"]
shapes = Counter()
for task_id in ids:
    base = json.loads((run / "tasks" / f"{task_id}.json").read_text())["base_commit"]

    def read(path: str) -> str | None:
        done = subprocess.run(["git", "--git-dir", str(mirror), "show", f"{base}:{path}"], capture_output=True,
                              text=True, check=False)
        return done.stdout if done.returncode == 0 else None
    claude, agents = read("CLAUDE.md"), read("AGENTS.md")
    if claude is not None:
        loaded = "CLAUDE.md" + (" and AGENTS.md (imported)" if agents is not None and IMPORTS_AGENTS_FILE.search(claude)
                                else "")
    else:
        loaded = "AGENTS.md" if agents is not None else "nothing"
    section = agents is not None and SECTION in agents
    shapes[(f"CLAUDE.md {'yes' if claude is not None else 'no'}", f"AGENTS.md {'yes' if agents is not None else 'no'}",
            f"loaded: {loaded}", f"changelog section in AGENTS.md: {'yes' if section else 'no'}",
            f"gap writes: {', '.join(fix_files(read))}")] += 1
print(f"{len(ids)} sample tasks")
for shape, n in shapes.most_common():
    print(f"  {n}: {'; '.join(shape)}")
