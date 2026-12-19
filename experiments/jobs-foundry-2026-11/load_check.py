"""Per level, how the host's load looked over the level's samples: the share of samples with a 1-minute load above 3,
the load's median and top, and how often a container that is not this run's was running (another agent's work).
This run's containers, the agent's shell calls and Grade, are all named `blamingo-<12 hex digits>`. Work of another
agent on the host itself, outside a container, shows only in the load.
Usage: python3 -I load_check.py <runs dir> <level name>..."""

import json
import re
import statistics
import sys
from pathlib import Path

OWN = re.compile(r"^blamingo-[0-9a-f]{12}$")
runs = Path(sys.argv[1])
for name in sys.argv[2:]:
    samples = [json.loads(line) for line in (runs / f"samples{name}.jsonl").read_text().splitlines() if line.strip()]
    loads = [s["load1"] for s in samples]
    named = [s for s in samples if "names" in s]
    foreign = [s for s in named if any(not OWN.match(n.split(" ", 1)[1]) for n in s["names"])]
    kinds = sorted({re.sub(r"[-_][0-9a-f]{6,}.*$|-\d+.*$", "", n.split(" ", 1)[1])
                    for s in named for n in s["names"] if not OWN.match(n.split(" ", 1)[1])})
    print(f"level {name}: {len(samples)} samples; load1 > 3 in {sum(x > 3 for x in loads) / len(loads):.0%}, "
          f"> 5 in {sum(x > 5 for x in loads) / len(loads):.0%}; median {statistics.median(loads)}, max {max(loads)}; "
          f"another agent's container running in {len(foreign)} of {len(named)} named samples: {', '.join(kinds) or 'none'}")
