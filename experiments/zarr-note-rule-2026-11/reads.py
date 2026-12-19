"""Per label, how many attempts read zarr-python's release-note docs or looked at the existing notes. Reads only.

usage: python3 reads.py <run dir> <label> [<label> ...]

It reads each attempt's transcript (Read, Grep and Glob tool inputs) and its shell call lines.
  rule docs   a Read of, or a shell line naming, changes/README or docs/contributing
  notes       a shell line that lists changes/ or prints a file in it other than its README, or a tool input on changes/
Writing a note is not looking at one, so `cat > changes/...` does not count.
"""
import json
import re
import sys
from pathlib import Path

RUN = Path(sys.argv[1])
DOCS = re.compile(r"changes/README|contributing\.(md|rst)", re.IGNORECASE)
NOTES = re.compile(
    r"\b(ls|find|tree)\b[^\n|;&]*\bchanges\b|\b(cat|head|tail|less)\s+changes/(?!README)"
    r"|\"(file_path|path|pattern)\": \"[^\"]*changes/?(?!README)"
)


def tool_inputs(transcript):
    for line in transcript.read_text().splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        message = event.get("message") or {}
        for part in message.get("content") or []:
            if isinstance(part, dict) and part.get("type") == "tool_use" and part.get("name") in ("Read", "Grep", "Glob"):
                yield json.dumps(part.get("input"))


for label in sys.argv[2:]:
    total = docs = notes = 0
    for path in sorted((RUN / "tasks").glob("*.json")):
        task = json.loads(path.read_text())
        for a in task.get("attempts", []):
            if a.get("label") != label:
                continue
            total += 1
            texts = [c["line"] for c in a.get("shell_calls") or []]
            transcript = RUN / a["files"]["transcript"]
            if transcript.exists():
                texts += list(tool_inputs(transcript))
            docs += any(DOCS.search(t) for t in texts)
            notes += any(NOTES.search(t) for t in texts if "CHANGE_LOG" not in t)
    print(f"{label}: {total} attempts; read the rule docs {docs}; listed or read changes/ {notes}")
