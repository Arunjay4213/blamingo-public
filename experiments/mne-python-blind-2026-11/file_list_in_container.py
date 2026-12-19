"""The hook path list of `hooks.with_file_list` in a real container of a Blamingo image, offline: a whole tree's list
of 6,000 paths (about 330 KB, more than one argument may hold) reaches `ruff check` through the file, in batches.
Run from engine/: uv run python ../experiments/mne-python-blind-2026-11/file_list_in_container.py <image> <scratch dir>
"""

import subprocess
import sys
from pathlib import Path

from blamingo_engine import hooks

image, folder = sys.argv[1], Path(sys.argv[2])
(folder / "pkg").mkdir(parents=True, exist_ok=True)
paths = [f"pkg/a_long_module_name_for_a_whole_tree_of_files_{n:05}.py" for n in range(6000)]
for path in paths:
    (folder / path).write_text("x = 1\n")
(folder / paths[4321]).write_text("import os\n")
command = hooks.with_file_list(folder, ".blamingo-check", ["ruff", "check", "--no-cache", "--isolated", "--select", "F401",
                                                                "--output-format", "concise"],
                               paths)
done = subprocess.run(["docker", "run", "--rm", "--network", "none", "--user", "1000:1000", "-v", f"{folder}:/work",
                       "-w", "/work", "--entrypoint", command[0], image, *command[1:]],
                      capture_output=True, text=True)
print(f"longest argument {max(len(a.encode()) for a in command)} bytes, all {sum(len(a.encode()) for a in command)}; "
      f"paths {sum(len(p) + 1 for p in paths)} bytes")
print(f"exit {done.returncode}; F401 found in: {sorted(set(l.split(':')[0] for l in done.stdout.splitlines() if 'F401' in l))}"
      f"; 'Found' lines (one per batch with a finding): {sum(1 for l in done.stdout.splitlines() if l.startswith('Found'))}")
print(done.stderr.strip()[-300:])
