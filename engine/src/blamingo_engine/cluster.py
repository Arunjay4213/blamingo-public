"""Cluster (3.6): judge each failed working-set attempt against every class, check every RepoKnowledge claim, group the
claims that hold.

A model says yes or no to each class, with evidence, reading the repo at the base commit. For RepoKnowledge it makes a
claim about the repo, which the engine checks against the task data and the base commit. The model never decides that
its own claim holds, and the engine never picks one class of several.
"""

import json
import random
import re
import threading
from collections import Counter
from pathlib import PurePosixPath

from . import fairness, git, modelcall, statement, states, workspace
from .agentbinary import AgentBinary
from .modelcall import Budget, Reservation
from .report import counted_attempts
from .result import main_area
from .states import (
    CallEnd,
    CallsStop,
    CauseState,
    ClaimState,
    ClassifyState,
    ClusterState,
    ConditionState,
    CostKind,
    FailureClass,
    Outcome,
    RunEnd,
    RunState,
    VerdictState,
    WastefulBehaviour,
)
from .store import RunPaths, read_json, write_json
from .variants import NONE, load_variant, patch_paths

# A cause counts only with this many tasks behind it, and a wasteful behaviour only when this many tasks show it.
MIN_TASKS_PER_CAUSE = 2
MIN_TASKS_PER_BEHAVIOUR = 2
# A shorter string in a claim is found in almost any file, so it would prove nothing.
MIN_CLAIM_TEXT_CHARS = 4
MAX_EXAMPLES = 5
MAX_CALLS_SHOWN = 12
# Characters of each part handed to the model. A longer part keeps its start and its end.
CLIP = {"prompt": 8000, "gold_patch": 12000, "test_patch": 10000, "diff": 8000, "final_message": 2500,
        "call_output": 300, "hidden_test_output": 3000}
CLAIM_KEYS = ("knowledge", "path", "text", "agent_evidence", "failing_assertion")
EDIT_TOOLS = ("Edit", "Write", "NotebookEdit")
# cluster.json records how its classes were made, so a file made by another rule is never resumed as if it were this one.
CLASSING = "EveryClassOnItsOwn"
# The reader looks up the repo's conventions in a checkout of the base commit, as the ticket rewriter does.
READER = modelcall.Reader(tools="Read,Grep,Glob", max_turns=20)

CLASSIFY_SYSTEM = """\
You read failed attempts of an AI coding agent at one task and say, for each attempt, which of six classes apply.
The task was made from a merged pull request: the agent got the task text and the repository at the base commit, changed
code, and hidden tests from the pull request were then run on its change. You also get the human fix (the gold patch) and
the hidden test patch. The agent saw neither.
The working directory is the repository at the base commit, the tree the agent started from. Read it with Read, Grep and
Glob to see how the repository already does such things: its docs, its conventions, similar code. You cannot change it.
Read what you need to judge, and no more.

Judge every class on its own, with yes or no and one or two sentences of evidence for each. Several classes can apply to
one attempt. Say yes to each class that applies, and never choose between them.
- Infrastructure: the failure comes from the environment or the grading, not from the agent's change.
- HiddenName: the hidden tests need an exact name, signature, message text, output text or value format that neither
  the task text nor the repository at the base commit gives. A correct fix that words or names it differently fails.
- RanOut: the agent ended at its turn or cost limit with the work unfinished, and that is why it failed.
- VagueTask: the hidden tests check behaviour the task text never asks for, or the task text does not say what to change.
- RepoKnowledge: the agent failed because it lacked a fact about this repository that is already true at the base
  commit and that a short note in the repository could have told it: a file where new things must be registered, a
  generator that must be run, an existing helper or convention that must be used, which of two ways the repository has
  for the same thing is the current one. This can apply when the task text is also vague or the tests also need a
  name: a convention of the repository can settle what the text leaves open. "The agent should have read more code"
  is not such a fact.
- AgentError: the task text and the repository gave enough, and the agent got it wrong.

When RepoKnowledge applies you must make a claim that a program will check against the repository, so be exact:
- knowledge: the fact, stated as something about the repository, in one or two sentences.
- path: one file that exists at the base commit and holds the fact.
- text: one exact string that is in that file at the base commit, such as a symbol name or a line of a registry.
  A string that only the gold patch adds does not exist at the base commit.
- agent_evidence: what in the agent's diff shows that it lacked the fact.
- failing_assertion: one line copied exactly from the hidden test output that follows from the lack.
The claim is rejected if the path or the text is in the task text, if the gold patch neither changes that file nor adds
a line with that text, or if the agent's diff does the same as the gold patch there.
Give no claim when RepoKnowledge does not apply.
When another attempt at the same task passed, the task text and the repository were enough for that attempt, so
HiddenName and VagueTask need strong evidence there.
Answer for every failed attempt listed."""

VERDICT_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["applies", "evidence"],
                  "properties": {"applies": {"type": "boolean"}, "evidence": {"type": "string"}}}

CLASSIFY_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["attempts"],
    "properties": {"attempts": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["attempt", "verdicts"],
        "properties": {
            "attempt": {"type": "string"},
            "verdicts": {"type": "object", "additionalProperties": False, "required": list(FailureClass),
                         "properties": {c: VERDICT_SCHEMA for c in FailureClass}},
            "claim": {"type": "object", "additionalProperties": False, "required": list(CLAIM_KEYS),
                      "properties": {key: {"type": "string"} for key in CLAIM_KEYS}},
        },
    }}},
}

GROUP_SYSTEM = """\
You get claims, each saying that an AI coding agent failed a task because it lacked one fact about a repository.
Group the claims that state the same fact about the repository, however they are worded. Two claims that only share a
topic, a folder or a kind of mistake are different facts and stay apart. A claim may be alone in its group.
For each group give:
- fact: the fact in one or two sentences, as something about the repository that a note in it could tell an agent.
- short: exactly two short lines of at most 40 characters each, the fact as a heading and one line of detail.
- claims: the ids of its claims. Every claim id goes in exactly one group."""

GROUP_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["groups"],
    "properties": {"groups": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["fact", "short", "claims"],
        "properties": {"fact": {"type": "string"}, "short": {"type": "array", "items": {"type": "string"}},
                       "claims": {"type": "array", "items": {"type": "string"}}},
    }}},
}


class ClusterRefused(Exception):
    """The run cannot be clustered as asked, so nothing was read past the refusal and no model was called."""


class NotSealed(Exception):
    """The reader's checkout of the base commit holds something of the change, so the model is not started on it."""


def read_working_task(paths: RunPaths, split: dict, task_id: str) -> dict:
    """The only place this stage opens a task file, so a held-out task is never read."""
    if task_id in split["held_out"] or task_id not in split["working"]:
        raise ClusterRefused(f"{task_id} is not in the working set only; Cluster never reads a held-out task")
    return read_json(paths.task_file(task_id))


def failed_attempts(task: dict, label: str) -> list[dict]:
    return [a for a in counted_attempts(task, label)
            if a["status"]["state"] == RunState.GRADED and a["status"]["outcome"] == Outcome.FAIL]


def collapse(text: str) -> str:
    return " ".join(text.split())


def added_text(patch: str) -> str:
    return "\n".join(line[1:] for line in patch.splitlines() if line.startswith("+") and not line.startswith("+++"))


def _clip(text: str, part: str, clipped: list[str]) -> str:
    limit = CLIP[part]
    if len(text) <= limit:
        return text
    clipped.append(part)
    head = limit * 2 // 3
    return f"{text[:head]}\n[... {len(text) - limit} characters left out ...]\n{text[-(limit - head):]}"


def test_module_sections(task: dict) -> str:
    """The test patch without its data files (recordings, fixtures), which can be megabytes and say nothing here."""
    sections = re.split(r"^(?=diff --git )", task["test_patch"], flags=re.MULTILINE)
    code = fairness.test_code_paths(task)
    kept = [s for s in sections if any(f" b/{path}\n" in s.split("\n", 1)[0] + "\n" for path in code)]
    return "".join(kept) or task["test_patch"]


def calls_of(attempt: dict) -> list[dict]:
    return attempt.get("test_calls") or attempt.get("shell_calls") or []


def call_line(call: dict) -> str:
    return call["line"] if "line" in call else " ".join(call.get("args", []))


def ended_at_limit(attempt: dict) -> bool:
    return str(attempt.get("measures", {}).get("subtype") or "").startswith("error_max")


def hidden_test_output(attempt: dict) -> str:
    return attempt.get("grade_check", {}).get("log_tail", "")


def task_text(task: dict, failed: list[dict], passed: int) -> tuple[str, list[str]]:
    """Everything the model reads about one task, and the parts that were clipped.

    `passed` is how many other attempts at the task passed under the same label.
    """
    clipped: list[str] = []
    parts = [
        f"TASK {task['id']}",
        f"Attempts at this task with the same agent and settings: {len(failed)} failed and are below, {passed} passed.",
        "== Task text the agent was given (title, then body)", _clip(statement.text(task), "prompt", clipped),
        "== Gold patch: the human fix, which the agent never saw", _clip(task["gold_patch"], "gold_patch", clipped),
        "== Hidden test patch, test modules only, which the agent never saw",
        _clip(test_module_sections(task), "test_patch", clipped),
    ]
    for a in failed:
        calls = calls_of(a)
        shown = [f"$ {call_line(c)}\n  ended {c.get('end', {}).get('kind')} {c.get('end', {}).get('code', '')} "
                 f"after {c.get('seconds', '-')}s\n  {_clip(c.get('output_tail', ''), 'call_output', []).strip()}"
                 for c in calls[:MAX_CALLS_SHOWN]]
        parts += [
            f"== Failed attempt {a['id']}",
            f"ended at its turn or cost limit: {'yes' if ended_at_limit(a) else 'no'}; "
            f"turns: {a.get('measures', {}).get('turns', '-')}",
            "-- The agent's diff", _clip(a.get("diff", ""), "diff", clipped) or "(no change)",
            "-- The agent's final message",
            _clip(str((a.get("agent_output") or {}).get("result", "") if isinstance(a.get("agent_output"), dict)
                      else a.get("agent_output", "")), "final_message", clipped),
            f"-- The agent's test or shell calls ({len(calls)} in all)", "\n".join(shown) or "(none)",
            f"-- Hidden test output of the grade, its end ({a['status'].get('detail', '')})",
            _clip(hidden_test_output(a), "hidden_test_output", clipped),
        ]
    return "\n".join(parts), sorted(set(clipped))


def _check(name: str, holds: bool, detail: str) -> dict:
    return {"name": name, "state": ConditionState.HOLDS if holds else ConditionState.FAILS, "detail": detail}


def mechanical_checks(mirror, task: dict, attempt: dict, claim: dict) -> list[dict]:
    """The checks the engine makes itself on one RepoKnowledge claim, in order; the first that fails disproves it.

    Each reads only the task data and the base commit.
    """
    path = str(claim.get("path", "")).strip().removeprefix("./")
    text = str(claim.get("text", "")).strip()
    missing = [key for key in CLAIM_KEYS if not str(claim.get(key, "")).strip()]
    if missing or len(text) < MIN_CLAIM_TEXT_CHARS:
        return [_check("ClaimComplete", False, f"missing: {', '.join(missing)}" if missing
                       else f"text `{text}` is shorter than {MIN_CLAIM_TEXT_CHARS} characters")]
    base, gold, diff, prompt = task["base_commit"], task["gold_patch"], attempt.get("diff", ""), statement.text(task)
    at_base = (git.file_exists(mirror, base, path)
               and text in git.show_file(mirror, base, path).decode(errors="replace"))
    gold_adds, gold_touches = text in added_text(gold), path in patch_paths(gold)
    agent_adds, agent_touches = text in added_text(diff), path in patch_paths(diff)
    in_prompt = [s for s in dict.fromkeys([path, PurePosixPath(path).name, text]) if s in prompt]
    in_output = collapse(claim["failing_assertion"]) in collapse(hidden_test_output(attempt))
    if at_base:
        exists = _check("ExistsAtBase", True, f"`{text}` is in {path} at {base[:7]}")
    elif gold_adds:
        exists = _check("ExistsAtBase", False, f"`{text}` is not in {path} at {base[:7]}, and the gold patch adds it, so "
                        "only the human fix has it")
    else:
        exists = _check("ExistsAtBase", False, f"`{text}` is not in {path} at {base[:7]}")
    uses = [what for what, yes in ((f"changes {path}", gold_touches), (f"adds a line with `{text}`", gold_adds)) if yes]
    agent_same = [what for what, gold_does, agent_does in ((f"changes {path}", gold_touches, agent_touches),
                                                          (f"adds a line with `{text}`", gold_adds, agent_adds))
                  if gold_does and agent_does]
    agent_did_not = bool(uses) and len(agent_same) < len(uses)
    return [
        _check("ClaimComplete", True, "every part of the claim is given"),
        exists,
        _check("NotInPrompt", not in_prompt, "the task text names: " + ", ".join(f"`{s}`" for s in in_prompt) if in_prompt
               else "the task text has neither the path, the file name nor the text"),
        _check("GoldUsesIt", bool(uses), f"the gold patch {' and '.join(uses)}" if uses
               else f"the gold patch neither changes {path} nor adds a line with `{text}`"),
        _check("AgentDidNot", agent_did_not, "the agent's diff does not do what the gold patch does there" if agent_did_not
               else f"the agent's diff also {' and '.join(agent_same)}" if agent_same else "the gold patch does not use it"),
        _check("AssertionInOutput", in_output, "the quoted line is in the stored hidden test output" if in_output
               else "the quoted line is not in the stored hidden test output"),
    ]


def classified_rows(mirror, task: dict, failed: list[dict], output: dict) -> list[dict]:
    """One row per failed attempt from the model's answer: a verdict per class, and the checked claim when the model
    said RepoKnowledge applies. A disproved claim changes no other verdict. Raises ValueError when the answer skips an
    attempt or a class."""
    answers = {a["attempt"]: a for a in output["attempts"]}
    skipped = [a["id"] for a in failed if a["id"] not in answers]
    skipped += [f"{a['id']} {c}" for a in failed if a["id"] in answers for c in FailureClass
                if c not in answers[a["id"]].get("verdicts", {})]
    if skipped:
        raise ValueError(f"the answer has no verdict for {', '.join(skipped)}")
    rows = []
    for attempt in failed:
        answer = answers[attempt["id"]]
        verdicts = {c: {"model_says": bool(answer["verdicts"][c]["applies"]), "evidence": answer["verdicts"][c]["evidence"],
                        "state": VerdictState.APPLIES if answer["verdicts"][c]["applies"] else VerdictState.DOES_NOT_APPLY}
                    for c in FailureClass}
        row = {"id": attempt["id"], "number": attempt.get("number"), "ended_at_limit": ended_at_limit(attempt),
               "verdicts": verdicts}
        if verdicts[FailureClass.REPO_KNOWLEDGE]["model_says"]:
            claim = dict(answer.get("claim") or {})
            claim["checks"] = mechanical_checks(mirror, task, attempt, claim)
            failed_check = next((c for c in claim["checks"] if c["state"] == ConditionState.FAILS), None)
            if failed_check:
                claim["status"] = {"state": ClaimState.DISPROVED, "failed_check": failed_check["name"]}
                verdicts[FailureClass.REPO_KNOWLEDGE]["state"] = VerdictState.DISPROVED
            else:
                claim["status"] = {"state": ClaimState.VERIFIED}
            row["claim"] = claim
        row["classes"] = [c for c in FailureClass if verdicts[c]["state"] == VerdictState.APPLIES]
        rows.append(row)
    return rows


def classify_call(paths: RunPaths, task: dict, text: str, model: str, binary: AgentBinary,
                  budget: Budget | Reservation) -> modelcall.ModelCall:
    """The classing call for one task. The model reads a sealed checkout of the base commit, made for this call and
    removed after it, so it can see the repo's conventions and none of the change.
    Raises NotSealed, with no call made, when the checkout holds anything of the change."""
    checkout = paths.agent_workspace(f"cluster-{task['id']}")
    try:
        # Without the repo config's checkout_files: they are stand-ins the test runs need (zarr-python's version file),
        # and the reader runs nothing. So a run with no repo config, as the synthetic one, can be clustered too.
        problems = workspace.build_sealed(paths.mirror, task, checkout, {}, load_variant(NONE))
        if problems:
            raise NotSealed("; ".join(problems))
        return modelcall.call(f"classify {task['id']}", model, binary, CLASSIFY_SYSTEM, text, CLASSIFY_SCHEMA, budget,
                              checkout, READER)
    finally:
        workspace.remove_workspace(checkout)


def verified_claims(record: dict) -> list[dict]:
    return [{"id": f"{task_id}/{row['id']}", "task": task_id, "knowledge": row["claim"]["knowledge"],
             "path": row["claim"]["path"], "text": row["claim"]["text"]}
            for task_id, entry in record["tasks"].items() for row in entry.get("attempts", [])
            if row.get("claim", {}).get("status", {}).get("state") == ClaimState.VERIFIED]


def checked_groups(claims: list[dict], groups: list[dict]) -> list[dict]:
    """The model's groups with every claim in exactly one: an unknown id is dropped, a second listing is ignored, and a
    claim the model left out is a group of its own."""
    known = {c["id"]: c for c in claims}
    seen: set[str] = set()
    out = []
    for group in groups:
        ids = [c for c in dict.fromkeys(group["claims"]) if c in known and c not in seen]
        seen.update(ids)
        if ids:
            out.append({"fact": group["fact"], "short": (group["short"] + ["", ""])[:2], "claims": ids})
    out += [single_group(c) for c in claims if c["id"] not in seen]
    return out


def single_group(claim: dict) -> dict:
    return {"fact": claim["knowledge"], "short": [claim["path"], claim["text"]], "claims": [claim["id"]]}


def build_causes(groups: list[dict], claims: list[dict], tasks: dict[str, dict]) -> list[dict]:
    """Causes from groups of verified claims. A task stands behind one cause: the group with most of its claims, the
    earlier group on a tie. A cause is Counted with MIN_TASKS_PER_CAUSE tasks behind it."""
    by_id = {c["id"]: c for c in claims}
    votes: dict[str, Counter] = {}
    for index, group in enumerate(groups):
        for claim_id in group["claims"]:
            votes.setdefault(by_id[claim_id]["task"], Counter())[index] += 1
    home = {task: min(counts, key=lambda i: (-counts[i], i)) for task, counts in votes.items()}
    causes = []
    for index, group in enumerate(groups):
        behind = sorted(task for task, chosen in home.items() if chosen == index)
        if not behind:
            continue
        areas = Counter(main_area(tasks[t]) for t in behind)
        causes.append({
            "state": CauseState.COUNTED if len(behind) >= MIN_TASKS_PER_CAUSE else CauseState.NOT_COUNTED,
            "fact": group["fact"], "short": group["short"],
            "area": min(areas, key=lambda a: (-areas[a], a)),
            "tasks": behind, "claims": group["claims"],
            "locations": sorted({(by_id[c]["path"], by_id[c]["text"]) for c in group["claims"]}),
        })
    causes.sort(key=lambda c: (c["state"] != CauseState.COUNTED, -len(c["tasks"]), c["tasks"]))
    return [{"id": f"cause-{n}", **c, "locations": [{"path": p, "text": t} for p, t in c["locations"]]}
            for n, c in enumerate(causes, start=1)]


def causes_file(causes: list[dict], failed: dict[str, dict]) -> dict:
    """causes.json in the shape `result` reads: counted causes by name, every other failed task under Unnamed by area."""
    counted = [c for c in causes if c["state"] == CauseState.COUNTED]
    named = {t for c in counted for t in c["tasks"]}
    by_area: dict[str, list[str]] = {}
    for task_id, task in failed.items():
        if task_id not in named:
            by_area.setdefault(main_area(task), []).append(task_id)
    return {"clusters": [
        *({"area": c["area"], "cause": {"kind": "Named", "text": c["fact"], "short": c["short"]}, "tasks": c["tasks"]}
          for c in counted),
        *({"area": area, "cause": {"kind": "Unnamed"}, "tasks": ids}
          for area, ids in sorted(by_area.items(), key=lambda item: (-len(item[1]), item[0]))),
    ]}


def _test_paths(args: list[str]) -> list[str]:
    """The arguments of a pytest call that name a file or a folder of the repo."""
    paths = []
    for arg in args:
        path = arg.split("::", 1)[0].removeprefix("./").rstrip("/")
        if path and not arg.startswith(("-", "/")) and ("/" in path or path.endswith(".py")) and " " not in path:
            paths.append(path)
    return paths


def _repeated_without_edit(transcript: str) -> list[str]:
    """Commands the agent ran again with no file edit since the same command last ran."""
    edits, last, repeated = 0, {}, []
    for line in transcript.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict) or event.get("type") != "assistant":
            continue
        for part in event.get("message", {}).get("content", []):
            if part.get("type") != "tool_use":
                continue
            if part.get("name") in EDIT_TOOLS:
                edits += 1
            elif part.get("name") == "Bash":
                command = str(part.get("input", {}).get("command", ""))
                if last.get(command) == edits:
                    repeated.append(command)
                last[command] = edits
    return repeated


# A call the engine stopped before the command finished, which cost the agent the call's whole time and gave it no
# result: at the time limit, or because the container went over its memory limit.
STOPPED_CALLS = {RunEnd.TIMED_OUT: WastefulBehaviour.CALL_TIMED_OUT,
                 RunEnd.OUT_OF_MEMORY: WastefulBehaviour.CALL_STOPPED_FOR_MEMORY}


def wasteful_behaviours(paths: RunPaths, tasks: list[dict], label: str) -> list[dict]:
    """Counts from the attempt records of every working-set attempt under the label, passed ones included. No model."""
    found: dict[WastefulBehaviour, list[dict]] = {kind: [] for kind in WastefulBehaviour}
    for task in tasks:
        for attempt in counted_attempts(task, label):
            where = {"task": task["id"], "attempt": attempt["id"]}
            made = set(patch_paths(attempt.get("diff", "")))
            for call in calls_of(attempt):
                stopped = STOPPED_CALLS.get(call.get("end", {}).get("kind"))
                if stopped:
                    found[stopped].append({**where, "call": call_line(call), "seconds": call.get("seconds")})
                for path in _test_paths(call.get("args", [])):
                    in_diff = any(m == path or m.startswith(path + "/") for m in made)
                    if not in_diff and not git.file_exists(paths.mirror, task["base_commit"], path):
                        found[WastefulBehaviour.TEST_PATH_DOES_NOT_EXIST].append(
                            {**where, "call": call_line(call), "path": path, "seconds": call.get("seconds")})
            transcript = paths.run_dir / attempt.get("files", {}).get("transcript", "-")
            if transcript.is_file():
                for command in _repeated_without_edit(transcript.read_text(errors="replace")):
                    found[WastefulBehaviour.REPEATED_CALL_WITHOUT_EDIT].append(
                        {**where, "call": command.replace(str(paths.run_dir), "<run dir>"), "seconds": None})
    out = []
    for kind, calls in found.items():
        task_ids = sorted({c["task"] for c in calls})
        seconds = [c["seconds"] for c in calls if c["seconds"] is not None]
        out.append({"id": f"behaviour-{kind}", "kind": kind,
                    "state": CauseState.COUNTED if len(task_ids) >= MIN_TASKS_PER_BEHAVIOUR else CauseState.NOT_COUNTED,
                    "calls": len(calls), "attempts": len({(c["task"], c["attempt"]) for c in calls}), "tasks": task_ids,
                    "seconds": round(sum(seconds), 1) if seconds else None, "examples": calls[:MAX_EXAMPLES]})
    return out


def summary(record: dict) -> dict:
    entries = [(task_id, row) for task_id, entry in record["tasks"].items() for row in entry.get("attempts", [])]
    rows = [row for _, row in entries]
    claims = [row["claim"] for row in rows if "claim" in row]
    return {
        "failed_tasks": len(record["tasks"]),
        "tasks_by_state": dict(Counter(e["status"]["state"] for e in record["tasks"].values())),
        "failed_attempts_classed": len(rows),
        "per_class": {c: {"model_says": sum(1 for row in rows if row["verdicts"][c]["model_says"]),
                          "applies": sum(1 for row in rows if c in row["classes"]),
                          "applies_alone": sum(1 for row in rows if row["classes"] == [c]),
                          "tasks": len({task_id for task_id, row in entries if c in row["classes"]})}
                      for c in FailureClass},
        "attempts_by_classes": dict(Counter("+".join(row["classes"]) or "None" for row in rows).most_common()),
        "claims": {"made": len(claims),
                   "verified": sum(1 for c in claims if c["status"]["state"] == ClaimState.VERIFIED),
                   "disproved_by_check": dict(Counter(c["status"]["failed_check"] for c in claims
                                                      if c["status"]["state"] == ClaimState.DISPROVED))},
        "causes_counted": sum(1 for c in record.get("causes", []) if c["state"] == CauseState.COUNTED),
        "causes_not_counted": sum(1 for c in record.get("causes", []) if c["state"] == CauseState.NOT_COUNTED),
    }


def drawn(todo: list[str], limit: int | None, seed: int | None) -> list[str]:
    """The tasks a command reads: all of `todo`, or `limit` of them drawn at random with `seed`, in task order. The first
    tasks by number are the longest-open pull requests, so a pilot of them is not like the set (AGENTS.md, section 3)."""
    if limit is None:
        return todo
    ordered = sorted(todo)
    picked = set(random.Random(seed).sample(ordered, min(limit, len(ordered))))
    return [t for t in ordered if t in picked]


def cluster(paths: RunPaths, label: str, model: str, binary: AgentBinary, max_cost: float, calls: int, limit: int | None,
            say=print, seed: int | None = None) -> dict:
    """Run or resume the stage. Writes cluster.json after every task, and causes.json only when it ends Completed.
    With `limit`, `seed` draws the tasks read, and is recorded with them in the command's entry."""
    if limit is not None and limit < 1:
        raise ClusterRefused(f"--limit must be at least 1, not {limit}")
    if limit is not None and seed is None:
        raise ClusterRefused("--limit draws its tasks at random, so it needs --seed, recorded in the run's issue first")
    run = read_json(paths.run_file)
    split = run.get("split")
    if not split:
        raise ClusterRefused("no split in run.json; run split first")
    both = sorted(set(split["working"]) & set(split["held_out"]))
    if both:
        raise ClusterRefused(f"in both the working and the held-out set: {', '.join(both)}")
    tasks = [read_working_task(paths, split, task_id) for task_id in split["working"]]
    failed = {t["id"]: t for t in tasks if failed_attempts(t, label)}

    record_file = paths.run_dir / "cluster.json"
    record = read_json(record_file) if record_file.exists() else {
        "repo": run["repo"], "run_id": run["run_id"], "label": label, "model": model, "classing": CLASSING,
        "min_tasks_per_cause": MIN_TASKS_PER_CAUSE, "tasks": {}, "calls": [], "commands": []}
    if record.get("classing") != CLASSING:
        raise ClusterRefused("cluster.json was made with one class per attempt, the first of a fixed order; remove it "
                             f"to class every attempt against each class on its own ({CLASSING})")
    if (record["label"], record["model"]) != (label, model):
        raise ClusterRefused(f"cluster.json was made with label {record['label']} and model {record['model']}; "
                             "remove it to start again with other settings")
    states.start_cluster(record)
    (paths.run_dir / "causes.json").unlink(missing_ok=True)
    for task_id in [t for t in record["tasks"] if t not in failed]:
        del record["tasks"][task_id]
    for task_id, task in failed.items():
        attempt_ids = [a["id"] for a in failed_attempts(task, label)]
        if record["tasks"].get(task_id, {}).get("failed_attempts") != attempt_ids:
            record["tasks"][task_id] = states.new_cluster_task({"area": main_area(task), "failed_attempts": attempt_ids})

    budget = Budget(max_cost)
    lock = threading.Lock()
    work = paths.work / "model-call"
    earlier_calls = list(record["calls"])
    classify_calls: dict[str, dict] = {}
    cap_stopped = False

    def classify(task_id: str, room) -> dict | None:
        """One task's call, and its result stored in cluster.json as soon as it ends, whatever the order. The calls of
        this command are listed in task order, so the file does not depend on which call ended first. A call the cap
        or the limit ends stopped leaves its task as it was, for the same command again."""
        nonlocal cap_stopped
        task, entry = failed[task_id], record["tasks"][task_id]
        attempts = failed_attempts(task, label)
        passed = sum(1 for a in counted_attempts(task, label) if a["status"].get("outcome") == Outcome.PASS)
        text, clipped = task_text(task, attempts, passed)
        try:
            made = classify_call(paths, task, text, model, binary, room)
        except NotSealed as e:
            made, failure = None, f"NotSealed: {e}"
        else:
            failure = made.record.get("detail", "the model call failed")
            if made.end is CallEnd.ANSWERED:
                try:
                    rows, failure = classified_rows(paths.mirror, task, attempts, made.output), None
                except ValueError as e:
                    failure = str(e)
        with lock:
            if made is not None:
                classify_calls[task_id] = made.record
                record["calls"] = earlier_calls + [classify_calls[t] for t in chosen if t in classify_calls]
            if made is not None and failure and (modelcall.stopped_by_cap(failure) or modelcall.not_started(failure)):
                cap_stopped = cap_stopped or modelcall.stopped_by_cap(failure)
            elif failure:
                states.fail_classify(entry, failure)
            else:
                entry["clipped"], entry["attempts"] = clipped, rows
                states.verify_task(entry)
            write_json(record_file, record)
        return made.record if made else None

    spent_in_order = 0.0

    def say_task(task_id: str, call_record: dict | None) -> None:
        nonlocal spent_in_order
        spent_in_order += modelcall.charged(call_record, budget.max_call_cost) if call_record else 0.0
        entry = record["tasks"][task_id]
        classes = ", ".join(f"{row['id']} {'+'.join(row['classes']) or 'no class'}"
                            + (f" (RepoKnowledge disproved by {row['claim']['status']['failed_check']})"
                               if row.get("claim", {}).get("status", {}).get("state") == ClaimState.DISPROVED else "")
                            for row in entry.get("attempts", []))
        say(f"{task_id}: {entry['status']['state']} {classes or entry['status'].get('detail', '')}".rstrip()
            + f" | spent ${spent_in_order:.4f}")

    todo = [t for t, e in record["tasks"].items() if e["status"]["state"] != ClassifyState.VERIFIED]
    chosen = drawn(todo, limit, seed)
    say(f"{run['repo']} run {run['run_id']}: {len(failed)} failed working-set tasks under {label}, "
        f"{len(failed) - len(todo)} already done, {len(chosen)} to do with {model}"
        + (f" (drawn from {len(todo)} with seed {seed})" if limit is not None else "") + f", cap ${max_cost:.2f}")
    # A stop signal kills the running calls (proc.STOP), whose tasks stay as they were, and starts no other.
    stopped = False
    try:
        modelcall.each(budget, calls, chosen, classify, say_task)
    except KeyboardInterrupt:
        stopped = True

    unfinished = [t for t, e in record["tasks"].items() if e["status"]["state"] != ClassifyState.VERIFIED]
    if not unfinished and not stopped:
        states.start_grouping(record)
        claims = verified_claims(record)
        claim_ids = [c["id"] for c in claims]
        groups = None
        if record.get("grouping", {}).get("claims") == claim_ids:
            groups = record["grouping"]["groups"]
        elif len({c["task"] for c in claims}) < MIN_TASKS_PER_CAUSE:
            # No group could reach the count, so a model call would buy nothing.
            groups = [single_group(c) for c in claims]
        else:
            try:
                made = modelcall.call("group", model, binary, GROUP_SYSTEM, json.dumps({"claims": claims}, indent=1),
                                      GROUP_SCHEMA, budget, work)
            except KeyboardInterrupt:
                stopped = True
            else:
                record["calls"].append(made.record)
                cap_stopped = cap_stopped or modelcall.stopped_by_cap(made.record.get("detail", ""))
                groups = checked_groups(claims, made.output["groups"]) if made.output else None
        if groups is None:
            unfinished = ["grouping"]
        else:
            record["grouping"] = {"claims": claim_ids, "groups": groups}
            record["causes"] = build_causes(groups, claims, failed)
            record["behaviours"] = wasteful_behaviours(paths, tasks, label)
            states.complete_cluster(record)
            write_json(paths.run_dir / "causes.json", causes_file(record["causes"], failed))
    if stopped:
        states.stop_cluster(record, ClusterState.STOPPED_BY_USER, f"not done: {', '.join(unfinished or ['grouping'])}")
    elif unfinished:
        if budget.stop is CallsStop.RATE_LIMITS:
            states.stop_cluster(record, ClusterState.STOPPED_BY_RATE_LIMITS, f"not done: {', '.join(unfinished)}")
        elif cap_stopped:
            states.stop_cluster(record, ClusterState.STOPPED_BY_BUDGET, f"not done: {', '.join(unfinished)}")
        elif limit is not None and len(todo) > len(chosen) and all(
                record["tasks"][t]["status"]["state"] == ClassifyState.VERIFIED for t in chosen):
            states.stop_cluster(record, ClusterState.STOPPED_BY_LIMIT, f"not done: {', '.join(unfinished)}")
        else:
            states.stop_cluster(record, ClusterState.STOPPED_BY_MODEL_ERRORS, f"not done: {', '.join(unfinished)}")

    measured = [c["cost"]["usd"] for c in record["calls"] if c["cost"]["kind"] == CostKind.MEASURED]
    record["cost"] = {"spent_usd": round(sum(measured), 6), "calls": len(record["calls"]),
                      "unknown_cost_calls": sum(1 for c in record["calls"] if c["cost"]["kind"] == CostKind.UNKNOWN)}
    record["commands"].append({"at": states.now(), "max_cost": max_cost, "spent_usd": round(budget.spent, 6),
                               "unknown_cost_calls": budget.unknown_cost_calls, "result": record["status"]["state"],
                               **({"limit": limit, "seed": seed, "drawn": chosen} if limit is not None else {})})
    record["summary"] = summary(record)
    write_json(record_file, record)
    return record


def render(record: dict) -> str:
    s = record["summary"]
    lines = [
        f"result: {record['status']['state']}" + (f" ({record['status']['detail']})" if record["status"].get("detail") else ""),
        f"failed working-set tasks: {s['failed_tasks']} ({', '.join(f'{n} {k}' for k, n in s['tasks_by_state'].items())}); "
        f"failed attempts classed: {s['failed_attempts_classed']}",
        ("each class judged on its own: attempts the model says it applies to, attempts it applies to after the checks, "
         "attempts it is the only class of, tasks"),
    ]
    lines += [f"  {cls:<15} {p['model_says']:>3} {p['applies']:>3} {p['applies_alone']:>3} {p['tasks']:>3}"
              for cls, p in s["per_class"].items()]
    lines.append("attempts by the classes that apply (overlaps are reported, never resolved): "
                 + ", ".join(f"{k} {n}" for k, n in s["attempts_by_classes"].items()))
    claims = s["claims"]
    lines.append(f"RepoKnowledge claims: {claims['made']} made, {claims['verified']} verified, disproved by check: "
                 + (", ".join(f"{k} {n}" for k, n in claims["disproved_by_check"].items()) or "none"))
    for entry_id, entry in record["tasks"].items():
        for row in entry.get("attempts", []):
            claim = row.get("claim")
            if claim:
                check = next((c for c in claim["checks"] if c["state"] == ConditionState.FAILS), None)
                lines.append(f"  {entry_id} {row['id']}: {claim['status']['state']}"
                             + (f", {check['name']} fails: {check['detail']}" if check else "")
                             + f"; {claim.get('path', '-')}: {claim.get('knowledge', '-')}")
    for cause in record.get("causes", []):
        lines.append(f"{cause['id']} {cause['state']}, {len(cause['tasks'])} tasks ({', '.join(cause['tasks'])}), "
                     f"area {cause['area']}: {cause['fact']}")
    if record["status"]["state"] == ClusterState.COMPLETED:
        lines.append(f"causes counted (at least {MIN_TASKS_PER_CAUSE} tasks): {s['causes_counted']}; "
                     f"not counted: {s['causes_not_counted']}; causes.json written")
        lines.append("wasteful behaviour, counted from the attempt records (calls, attempts, tasks, seconds):")
        lines += [f"  {b['kind']:<24} {b['state']:<10} {b['calls']} calls, {b['attempts']} attempts, {len(b['tasks'])} tasks, "
                  f"{'-' if b['seconds'] is None else b['seconds']} s" for b in record["behaviours"]]
    else:
        lines.append("no causes.json: the stage is not complete; the same command again does only what is left")
    cost = record["cost"]
    command = record["commands"][-1]
    # A call killed at a stop has no record in `calls`; it is counted here at the most a call may cost.
    unknown = f" ({command['unknown_cost_calls']} calls of unknown cost)" if command["unknown_cost_calls"] else ""
    lines.append(f"model {record['model']}, Claude Code {modelcall.versions(record['calls'])}: this command ${command['spent_usd']:.4f}{unknown}, all commands "
                 f"${cost['spent_usd']:.4f} measured over {cost['calls']} calls, {cost['unknown_cost_calls']} with no cost reported")
    return "\n".join(lines)
