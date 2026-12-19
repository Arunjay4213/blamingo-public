"""Reads stored attempts from the run directories, which are opened read only."""
import json
from pathlib import Path

from blamingo_engine.states import counted_graded, label_of

RUNS = Path.home() / "blamingo-runs"
REPOS = [
    "Arunjay4213__MadHacks",
    "cloud-custodian__cloud-custodian",
    "getmoto__moto",
    "zarr-developers__zarr-python",
]
SHORT = {
    "Arunjay4213__MadHacks": "MadHacks",
    "cloud-custodian__cloud-custodian": "cloud-custodian",
    "getmoto__moto": "moto",
    "zarr-developers__zarr-python": "zarr",
}
MODEL = "claude-opus-5-5"


def iter_attempts(repo):
    for path in sorted((RUNS / repo / "v1" / "tasks").glob("*.json")):
        task = json.loads(path.read_text())
        for attempt in task.get("attempts", []):
            yield task, attempt


def opus_graded(repo):
    """The engine's counted Graded attempts of every label, so a grade made before its task was validated again is
    left out (review B3)."""
    for path in sorted((RUNS / repo / "v1" / "tasks").glob("*.json")):
        task = json.loads(path.read_text())
        for label in sorted({label_of(a) for a in task.get("attempts", [])}):
            for attempt in counted_graded(task, label):
                if attempt.get("model") == MODEL:
                    yield task, attempt


def last_transcript_text(run_dir, attempt):
    """The last text block of the main session; a subagent's lines carry a parent_tool_use_id."""
    path = run_dir / attempt["files"]["transcript"]
    last = None
    if not path.exists():
        return None
    for line in path.read_text().splitlines():
        entry = json.loads(line)
        if entry.get("type") != "assistant" or entry.get("parent_tool_use_id"):
            continue
        texts = [b["text"] for b in entry["message"]["content"] if b.get("type") == "text" and b["text"].strip()]
        if texts:
            last = texts[-1]
    return last


def final_message(run_dir, attempt):
    """The agent's final message and where it was read: the result line, else the transcript."""
    output = attempt.get("agent_output")
    if isinstance(output, dict) and isinstance(output.get("result"), str) and output["result"].strip():
        return output["result"], "agent_output.result"
    text = last_transcript_text(run_dir, attempt)
    if text:
        return text, "transcript"
    return "", "none"
