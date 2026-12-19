"""Print task chunks for a set, one line of comma-separated ids per chunk, each chunk needing at most MAX images."""
import json, sys
from collections import defaultdict
from pathlib import Path
from blamingo_engine.config import load_repo_config
from blamingo_engine.images import image_key_at
R = Path.home()/"blamingo-runs/zarr-developers__zarr-python/v1"
cfg = load_repo_config("zarr-developers/zarr-python")
which, MAX = sys.argv[1], int(sys.argv[2])
ids = json.loads((R/"run.json").read_text())["split"][which]
groups = defaultdict(list)
for tid in ids:
    t = json.loads((R/"tasks"/f"{tid}.json").read_text())
    groups[image_key_at(cfg, R.parent/"mirror.git", t["base_commit"])].append(tid)
ordered = sorted(groups.values(), key=len, reverse=True)
chunks = [ordered[i:i + MAX] for i in range(0, len(ordered), MAX)]
# A last chunk of one or two tasks would run its attempts one after another; fold it into the one before.
if len(chunks) > 1 and sum(map(len, chunks[-1])) < 3:
    # pop first: `chunks[-2] += chunks.pop()` picks its target index before the pop and overwrites the wrong chunk.
    last = chunks.pop()
    chunks[-1] = chunks[-1] + last
for c in chunks:
    print(",".join(t for grp in c for t in grp))
