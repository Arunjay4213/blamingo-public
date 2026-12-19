"""Fix (3.7): write the repo change for the counted causes of a completed Cluster stage, each line tied to its cause.

With no counted cause there is no fix, and the stage says so by name instead of writing something to prove.
"""

import hashlib
import json
import re
from collections.abc import Callable
from pathlib import Path

from . import git, modelcall, states
from .agentbinary import AgentBinary
from .modelcall import Budget
from .result import newest_base_commit
from .states import FIX_STATE_OF, CallEnd, CandidateState, CauseState, ClaimState, ClusterState, ConditionState, FixReason
from .store import RunPaths, load_tasks, read_json, write_json, write_text
from .variants import patch_paths

# Claude Code 2.1.326 loads AGENTS.md at a repo root only where the repo has no CLAUDE.md, so lines written to an
# AGENTS.md beside a CLAUDE.md would never reach the agent they were proved with.
CLAUDE_FILES = ("CLAUDE.md", ".claude/CLAUDE.md")
AGENTS_FILE = "AGENTS.md"
IMPORTS_AGENTS_FILE = re.compile(r"^@(\.{1,2}/)*AGENTS\.md\s*$", re.MULTILINE)
MAX_LINES_PER_ID = 3
MAX_LINE_CHARS = 300
CAUSES_HEADING = "## Facts about this repository that agent runs here missed"
BEHAVIOURS_HEADING = "## Running tests here"
PATH_LIKE = re.compile(r"`([\w.-]+(?:/[\w.-]+)+/?|[\w.-]+\.(?:py|md|toml|cfg|ini|txt|json|ya?ml|sh))`")

FIX_SYSTEM = f"""\
You write lines for the instruction file at the root of a repository, which AI coding agents read before they work in it.
You get causes: facts about the repository that agents lacked in past runs, each with where it lives and what the agents
did without it. You may also get wasteful behaviours counted from those runs, which cost time but caused no failure.

Write at most {MAX_LINES_PER_ID} lines per cause id and per behaviour id, each at most {MAX_LINE_CHARS} characters, one sentence or two.
- A line states one fact about this repository that an agent can act on, and names the file or symbol in backticks.
- Name only paths that exist in the repository, exactly as given to you.
- No general advice that would fit any repository: nothing like "read the code first", "run the tests", "follow the style".
- Use only what you are given. Do not add facts from memory of this project.
- Do not repeat what the existing file already says.
For each line give the id it is for and a justification: which tasks and what evidence the line rests on."""

FIX_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["lines"],
    "properties": {"lines": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["id", "text", "justification"],
        "properties": {"id": {"type": "string"}, "text": {"type": "string"}, "justification": {"type": "string"}},
    }}},
}


class FixRefused(Exception):
    """The run is not ready for a fix, or holds a fix.patch this stage did not write."""


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()


def _status(reason: FixReason | None, detail: str) -> dict:
    if reason is None:
        return {"state": states.FixState.WRITTEN, "detail": detail}
    return {"state": FIX_STATE_OF[reason], "reason": reason, "detail": detail}


def fix_input(record: dict, existing: str) -> dict:
    """What the model reads: counted causes with their verified claims, counted behaviours, and the file as it is."""
    claims = {f"{task_id}/{row['id']}": row["claim"] for task_id, entry in record["tasks"].items()
              for row in entry["attempts"] if row.get("claim", {}).get("status", {}).get("state") == ClaimState.VERIFIED}
    return {
        "causes": [{"id": c["id"], "fact": c["fact"], "where": c["locations"], "tasks": len(c["tasks"]),
                    "evidence": [{"claim": claim_id, "knowledge": claims[claim_id]["knowledge"],
                                  "what_the_agent_did": claims[claim_id]["agent_evidence"]} for claim_id in c["claims"]]}
                   for c in record["causes"] if c["state"] == CauseState.COUNTED],
        "wasteful_behaviours": [{"id": b["id"], "kind": b["kind"], "calls": b["calls"], "tasks": len(b["tasks"]),
                                 "seconds": b["seconds"], "examples": b["examples"]}
                                for b in record["behaviours"] if b["state"] == CauseState.COUNTED],
        "existing_file": existing,
    }


def checked_lines(lines: list[dict], known: dict[str, dict], path_exists) -> tuple[list[dict], list[dict]]:
    """The model's lines the engine keeps, and the ones it drops, each with its named checks."""
    kept, dropped, per_id = [], [], {}
    for line in lines:
        text = " ".join(line["text"].split())
        named = PATH_LIKE.findall(text)
        missing = [p for p in named if not path_exists(p.rstrip("/"))]
        per_id[line["id"]] = per_id.get(line["id"], 0) + 1
        checks = [
            ("KnownId", line["id"] in known, "the id is a counted cause or a counted behaviour"),
            ("WithinLength", 0 < len(text) <= MAX_LINE_CHARS, f"{len(text)} characters, at most {MAX_LINE_CHARS}"),
            ("WithinLinesPerId", per_id[line["id"]] <= MAX_LINES_PER_ID, f"at most {MAX_LINES_PER_ID} lines per id"),
            ("PathsExist", not missing, f"paths named: {', '.join(named) or 'none'}; not at the newest base commit: "
                                         f"{', '.join(missing) or 'none'}"),
        ]
        entry = {"id": line["id"], "text": text, "justification": line["justification"],
                 "checks": [{"name": n, "state": ConditionState.HOLDS if ok else ConditionState.FAILS, "detail": d}
                            for n, ok, d in checks]}
        if all(ok for _, ok, _ in checks):
            entry["basis"] = known[line["id"]]["basis"]
            entry["tasks"] = known[line["id"]]["tasks"]
            kept.append(entry)
        else:
            per_id[line["id"]] -= 1
            dropped.append(entry)
    return kept, dropped


def fix_files(read) -> list[str]:
    """The root instruction files the fix is written to, the one Claude Code loads first. `read(path)` is a file's text or None.

    No CLAUDE.md: AGENTS.md, which Claude Code then loads and other agents read. A CLAUDE.md that imports AGENTS.md:
    AGENTS.md, which reaches both. A CLAUDE.md beside an AGENTS.md it does not import: both files, because Claude Code
    reads only the first and other agents only the second. A CLAUDE.md alone: that file.
    """
    claude = next((path for path in CLAUDE_FILES if read(path) is not None), None)
    if claude is None:
        return [AGENTS_FILE]
    if read(AGENTS_FILE) is None:
        return [claude]
    return [AGENTS_FILE] if IMPORTS_AGENTS_FILE.search(read(claude)) else [claude, AGENTS_FILE]


def file_text(path: str, existing: str, lines: list[dict]) -> str:
    """The whole file after the fix: the existing one with the new sections after it, or a new one."""
    sections = []
    for heading, basis in ((CAUSES_HEADING, "Cause"), (BEHAVIOURS_HEADING, "WastefulBehaviour")):
        bullets = [f"- {line['text']}" for line in lines if line["basis"] == basis]
        if bullets:
            sections.append("\n".join([heading, "", *bullets]))
    start = existing.rstrip("\n") if existing.strip() else f"# {path}"
    return "\n\n".join([start, *sections]) + "\n"


def fix(paths: RunPaths, model: str, binary: AgentBinary, max_cost: float) -> dict:
    """Write fix.patch and fix-notes.json, or fix-notes.json alone with the reason there is no fix."""
    cluster_file = paths.run_dir / "cluster.json"
    if not cluster_file.exists():
        raise FixRefused("no cluster.json; run cluster first")
    record = read_json(cluster_file)
    if record["status"]["state"] != ClusterState.COMPLETED:
        raise FixRefused(f"the Cluster stage is {record['status']['state']}, not Completed; run cluster again")
    patch_file, notes_file = paths.run_dir / "fix.patch", paths.run_dir / "fix-notes.json"
    earlier = read_json(notes_file) if notes_file.exists() else {}
    if patch_file.exists() and _sha256(patch_file.read_text(errors="surrogateescape")) != earlier.get("patch", {}).get("sha256"):
        raise FixRefused(f"{patch_file} was not written by this stage; move it away first")
    # The fix depends on the causes and behaviours alone, so a repeated cluster that finds the same costs no new call.
    causes_sha = _sha256(json.dumps([record["causes"], record["behaviours"]], sort_keys=True))
    done = earlier.get("status", {}).get("state")
    if earlier.get("causes_sha256") == causes_sha and (
            done == states.FixState.NO_FIX or (done == states.FixState.WRITTEN and patch_file.exists())):
        return earlier

    notes = {"at": states.now(), "repo": record["repo"], "run_id": record["run_id"], "causes_sha256": causes_sha,
             "model": model, "calls": [], "lines": [], "dropped_lines": []}

    def end(reason: FixReason | None, detail: str) -> dict:
        notes["status"] = _status(reason, detail)
        if reason is not None:
            patch_file.unlink(missing_ok=True)
        write_json(notes_file, notes)
        return notes

    budget = Budget(max_cost)
    try:
        return _fix(paths, record, model, binary, budget, notes, end, patch_file)
    except KeyboardInterrupt:
        # The model call, if it ran, was killed and has no record; it counts at the most a call may cost.
        notes["cost_usd"] = round(budget.spent, 6)
        return end(FixReason.STOPPED_BY_USER, "stopped by a signal; the same command again starts over"
                   + (f", and ${budget.spent:.4f} counts for the model call it killed" if budget.spent else ""))


def _fix(paths: RunPaths, record: dict, model: str, binary: AgentBinary, budget: Budget, notes: dict,
         end: Callable[[FixReason | None, str], dict], patch_file: Path) -> dict:
    known = {c["id"]: {"basis": "Cause", "tasks": c["tasks"]} for c in record["causes"] if c["state"] == CauseState.COUNTED}
    if not known:
        return end(FixReason.NO_COUNTED_CAUSE,
                   f"no cause has {record['min_tasks_per_cause']} tasks behind it, so there is nothing to fix")
    known |= {b["id"]: {"basis": "WastefulBehaviour", "tasks": b["tasks"]}
              for b in record["behaviours"] if b["state"] == CauseState.COUNTED}

    # Only `status`, `base_commit` and the merge date of each task are read here, never a held-out attempt or patch.
    tasks = [t for t in load_tasks(paths) if t["status"]["state"] == CandidateState.VALIDATED]
    newest = newest_base_commit(tasks)

    def read(path: str) -> str | None:
        if not git.file_exists(paths.mirror, newest, path):
            return None
        return git.show_file(paths.mirror, newest, path).decode(errors="replace")

    targets = fix_files(read)
    existing = {path: read(path) or "" for path in targets}

    made = modelcall.call("fix", model, binary, FIX_SYSTEM, json.dumps(fix_input(record, existing[targets[0]]), indent=1), FIX_SCHEMA, budget,
                          paths.work / "model-call")
    notes["calls"].append(made.record)
    notes["cost_usd"] = round(budget.spent, 6)
    if made.end is not CallEnd.ANSWERED:
        return end(FixReason.BUDGET if modelcall.stopped_by_cap(made.record.get("detail", "")) else FixReason.MODEL_ERROR, made.record.get("detail", ""))
    notes["lines"], notes["dropped_lines"] = checked_lines(
        made.output["lines"], known, lambda p: git.file_exists(paths.mirror, newest, p))
    without = [i for i, k in known.items() if k["basis"] == "Cause" and not any(line["id"] == i for line in notes["lines"])]
    if without:
        return end(FixReason.LINES_REJECTED, f"no line was kept for {', '.join(without)}; the same command asks again")

    checkout = paths.work / "fix-build"
    try:
        git.materialize(paths.mirror, newest, checkout, {})
        for path in targets:
            (checkout / path).write_text(file_text(path, existing[path], notes["lines"]))
        patch = git.working_diff(checkout)
    finally:
        git.remove_checkout(checkout)
    missing = [path for path in targets if path not in patch_paths(patch)]
    if missing:
        raise FixRefused(f"{', '.join(missing)} is ignored by the repo's .gitignore at {newest}, so it cannot be in a patch")
    commits = sorted({t["base_commit"] for t in tasks})
    failing = [c for c in commits if not git.applies_at(paths.mirror, c, patch, paths.work / "fix-apply.index")]
    notes["patch"] = {"files": [{"path": path, "mode": "Appended" if existing[path].strip() else "Created"} for path in targets],
                      "made_at_commit": newest,
                      "sha256": _sha256(patch), "base_commits_checked": len(commits), "does_not_apply_at": failing}
    if failing:
        del notes["patch"]["sha256"]
        return end(FixReason.DID_NOT_APPLY_AT_EVERY_BASE,
                   f"the patch does not apply at {len(failing)} of {len(commits)} task base commits, so prove could not "
                   "run it on those tasks")
    write_text(patch_file, patch)
    return end(None, f"{len(notes['lines'])} lines for {len({line['id'] for line in notes['lines']})} ids; applies at "
                     f"all {len(commits)} task base commits")


def render(paths: RunPaths, notes: dict) -> str:
    status = notes["status"]
    lines = [f"result: {status['state']}" + (f"({status['reason']})" if "reason" in status else "") + f": {status['detail']}"]
    if status["state"] == states.FixState.WRITTEN:
        patch = notes["patch"]
        written = ", ".join(f"{f['path']} {f['mode']}" for f in patch["files"])
        lines.append(f"{paths.run_dir / 'fix.patch'}: {written} at {patch['made_at_commit'][:7]}, "
                     f"sha256 {patch['sha256'][:12]}")
    lines += [f"  [{line['id']}, {line['basis']}, {len(line['tasks'])} tasks] {line['text']}" for line in notes["lines"]]
    lines += [f"  dropped ({', '.join(c['name'] for c in line['checks'] if c['state'] == ConditionState.FAILS)}): "
              f"{line['text']}" for line in notes["dropped_lines"]]
    lines.append(f"{paths.run_dir / 'fix-notes.json'}; model {notes['model']}, Claude Code "
                 f"{modelcall.versions(notes['calls'])}, ${notes.get('cost_usd', 0):.4f} over "
                 f"{len(notes['calls'])} calls")
    return "\n".join(lines)
