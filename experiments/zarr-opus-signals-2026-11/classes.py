"""The reader's class and evidence for each failed attempt in a run's cluster.json. Reads only.

usage: python3 classes.py <run dir>
"""
import json
import sys
from collections import Counter
from pathlib import Path

cluster = json.loads((Path(sys.argv[1]) / "cluster.json").read_text())
print(f"label {cluster['label']}, model {cluster['model']}, status {json.dumps(cluster['status'])}")
classes = Counter()
for task_id, task in sorted(cluster["tasks"].items()):
    for a in task["attempts"]:
        classes[a["class"]] += 1
        print(f"{task_id.rsplit('-', 1)[1]} {task['area']} {a['id']} #{a['number']} {a['class']} (model said {a['model_class']}): {a['evidence']}")
    if task.get("clipped"):
        print(f"    clipped: {json.dumps(task['clipped'])}")
print(dict(classes))
