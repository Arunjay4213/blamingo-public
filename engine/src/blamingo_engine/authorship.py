"""Whether a task's pull request says an AI agent wrote it, from its body and its commits, with the line that says so.

A pull request that an agent wrote has hidden tests and an interface the agent chose, so an attempt on it is partly a
model against an agent's earlier work (issue #160, item 2). Only what the pull request itself says is read: a body or a
commit with no such line is `NotStated`, never "written by a human".
"""

import re
from collections import Counter
from pathlib import Path

from . import git
from .states import NOT_RECORDED, Authorship

OTHER_AGENTS = ("Copilot", "Cursor", "Codex", "Devin", "Gemini", "Aider", "OpenHands", "Jules")
TRAILER = r"(?:co-authored-by|assisted-by|generated-by|written-by)\s*:\s*\[?"


def _generic(agent: str) -> list[str]:
    name = re.escape(agent)
    return [TRAILER + name + r"\b", r"generated (?:with|by) \[?" + name + r"\b", r"written by " + name + r"\b",
            r"\b" + name + r"-authored\b"]


# The Claude lines beyond the generic ones are those the audit of issue #160 counted with.
MARKERS: list[tuple[str, re.Pattern]] = [
    (agent, re.compile(pattern, re.IGNORECASE))
    for agent, patterns in [
        ("Claude", [*_generic("Claude"), r"\bby claude\b", r"\bfrom claude\b", r"\bclaude (?:wrote|did|write)\b",
                    r"\bclaude's summary\b", r"noreply@anthropic\.com"]),
        *[(agent, _generic(agent)) for agent in OTHER_AGENTS],
        ("Codex", [r"chatgpt\.com/codex/tasks/"]),
        ("Devin", [r"app\.devin\.ai/sessions/"]),
        ("Copilot", [r"copilot-swe-agent"]),
        ("Cursor", [r"cursoragent@cursor\.com"]),
    ]
    for pattern in patterns
]
MAX_EVIDENCE_CHARS = 300


def _marked(text: str) -> tuple[str, str] | None:
    """(agent, the line) of the first line of `text` that says an agent wrote the change."""
    for line in text.splitlines():
        for agent, pattern in MARKERS:
            if pattern.search(line):
                return agent, line.strip()[:MAX_EVIDENCE_CHARS]
    return None


def read(mirror: Path, task: dict) -> dict:
    """The task's `authorship` record: the pull request body first, then each commit of base..head."""
    found = _marked(task["pr"].get("body") or "")
    if found:
        return {"state": Authorship.AGENT_WRITTEN, "agent": found[0], "source": "pr_body", "evidence": found[1]}
    try:
        commits = git.commit_messages(mirror, task["base_commit"], task["pr"]["head_sha"])
    except git.GitError as e:
        return {"state": Authorship.COMMITS_NOT_READ, "detail": str(e)[:MAX_EVIDENCE_CHARS]}
    for sha, message in commits:
        found = _marked(message)
        if found:
            return {"state": Authorship.AGENT_WRITTEN, "agent": found[0], "source": f"commit {sha[:12]}",
                    "evidence": found[1]}
    return {"state": Authorship.NOT_STATED, "commits_read": len(commits)}


def of(task: dict) -> str:
    """The task's authorship state; NotRecorded for a task no Mine or recheck has read for it."""
    return task.get("authorship", {}).get("state", NOT_RECORDED)


def counts(tasks: list[dict]) -> str:
    """How many of the tasks are of each state, with the agents named, for a summary line."""
    states = Counter(of(t) for t in tasks)
    agents = Counter(t["authorship"]["agent"] for t in tasks if of(t) == Authorship.AGENT_WRITTEN)
    return ", ".join(f"{state} {n}" + (f" ({', '.join(f'{a} {k}' for a, k in agents.most_common())})"
                                       if state == Authorship.AGENT_WRITTEN and agents else "")
                     for state, n in sorted(states.items()))


def split(outcomes: list[tuple[dict, bool]]) -> dict:
    """Per authorship state of the task: tasks, graded attempts and attempts passed. `outcomes`: (task, passed) per
    graded attempt."""
    by_state: dict[str, list[tuple[str, bool]]] = {}
    for task, passed in outcomes:
        by_state.setdefault(of(task), []).append((task["id"], passed))
    return {state: {"tasks": len({t for t, _ in rows}), "graded_attempts": len(rows),
                    "attempts_passed": sum(p for _, p in rows)}
            for state, rows in sorted(by_state.items())}


def split_text(by_state: dict) -> str:
    return "; ".join(f"{state} {s['attempts_passed']}/{s['graded_attempts']} attempts passed on {s['tasks']} tasks"
                     for state, s in by_state.items()) or "-"
