"""The stored tasks and attempts of a run as cases for the auditor's replay (docs/DECISIONS.md, decisions 206 row C1
and 207).

Reads the run, the repo's mirror and GitHub; writes only `<run dir>/cases.json`. No container, no agent, no model.
"""

import hashlib
import json
import re
import shutil
import subprocess
import sys
from collections import Counter
from collections.abc import Callable
from pathlib import Path

from . import git, images, leaks, mine, prompttext, statement
from .config import RepoConfig
from .states import (
    GRADE_OUTDATED, NOT_RECORDED, BuildRecord, CandidateState, CaseGrade, CaseSplit, CaseTree, ChangeKind, CodeCut, HumanTextKind, HumanTextState, LinkedIssue,
    Outcome, RunState, StatementSource, outdated_by,
)
from .store import RunPaths, load_tasks, read_json, write_text

CASES_FILE = "cases.json"
# Every prompt suffix of `agents/claude-code.toml` has started with this sentence since engine v0, and `prompt_for`
# puts a blank line between the statement and the suffix, so the statement is the prompt before its last occurrence.
TOOL_LINES_START = "\n\nMake the change described above in this repository, then stop."
CUT_MARK = "[code of the change, left out]"
FENCE_OPEN = re.compile(r"^\s{0,3}(`{3,}|~{3,})\s*([^\s`]*)")
PAGE = 100

Fetch = Callable[[str], list | dict]


class StatementNotRecovered(Exception):
    """An attempt's stored prompt does not give the statement its recorded sha256 names, or has no tool lines."""


class CheckoutRefused(Exception):
    pass


def exported(task: dict) -> bool:
    return task["status"]["state"] == CandidateState.VALIDATED or any(graded(task))


def graded(task: dict) -> list[dict]:
    """The attempts exported with their grade: Graded, and not graded before the task was validated again."""
    return [a for a in task.get("attempts", []) if a["status"]["state"] == RunState.GRADED and not outdated_by(task, a)]


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()


def seen_statement(attempt: dict) -> tuple[str, str, StatementSource]:
    """The statement the attempt was told, its sha256, and whether that sha was recorded at the time."""
    prompt = attempt.get("prompt")
    if prompt is None or TOOL_LINES_START not in prompt:
        raise StatementNotRecovered(f"{attempt['id']} has no stored prompt with the tool lines")
    text = prompt[:prompt.rindex(TOOL_LINES_START)]
    found = sha256(text)
    recorded = attempt.get("statement_sha256")
    if recorded is None:
        return text, found, StatementSource.FROM_PROMPT
    if recorded != found:
        raise StatementNotRecovered(f"{attempt['id']}: its prompt gives the statement {found}, it recorded {recorded}")
    return text, found, StatementSource.RECORDED


def change_lines(task: dict) -> set[str]:
    """The lines the change adds, as the leak check counts them: of the source files and of the hidden tests."""
    source = {c["path"] for c in task["changes"] if c["kind"] == ChangeKind.SOURCE}
    gold = {p: f for p, f in leaks.parse_patch(task["gold_patch"]).items() if p in source}
    return set(leaks.meaningful_added(gold) + leaks.meaningful_added(leaks.parse_patch(task["test_patch"])))


def _closing_fence(rows: list[str], start: int, fence: str) -> int | None:
    for j in range(start, len(rows)):
        stripped = rows[j].strip()
        if len(stripped) >= len(fence) and set(stripped) == {fence[0]}:
            return j
    return None


def _cut_quotes(row: str, lines: set[str], is_new: Callable[[str], bool]) -> tuple[str, int]:
    """The row with every code span that holds a new line of the change of two or more words replaced by the mark, and
    how many characters went. Prose is never cut: a docstring of the change often says what its pull request body
    says, and a single name is what a person would say too."""
    cut = 0

    def mark(span: re.Match) -> str:
        nonlocal cut
        flat = leaks.norm(span[1])
        if not any(len(line.split()) >= 2 and line in flat and is_new(line) for line in lines):
            return span[0]
        cut += len(span[0])
        return CUT_MARK

    return leaks.INLINE.sub(mark, row), cut


def cut_code(text: str, lines: set[str], is_new: Callable[[str], bool] = lambda line: True) -> tuple[str, list[dict]]:
    """The text without code of the change, and one entry per cut, `rule` and `chars`. A `suggestion` block always
    goes; another fenced block goes when one of its lines, without a leading `+` or `-`, is a new line of the change;
    and outside blocks a code span goes when it holds a new line of the change of two or more words. `is_new` says
    whether a line of the change is in no file of the base, so a line such as `import json` or `policies:` that the
    repo has everywhere is not the change's. Each cut leaves CUT_MARK, so a reader knows something was there."""
    rows = text.split("\n")
    kept, removed = [], []
    i = 0
    while i < len(rows):
        opened = FENCE_OPEN.match(rows[i])
        if not opened:
            row, chars = _cut_quotes(rows[i], lines, is_new)
            if chars:
                removed.append({"rule": CodeCut.QUOTES_THE_CHANGE, "chars": chars})
            kept.append(row)
            i += 1
            continue
        closing = _closing_fence(rows, i + 1, opened[1])
        end = len(rows) if closing is None else closing + 1
        inner = rows[i + 1:end if closing is None else closing]
        rule = None
        if opened[2].lower() == "suggestion":
            rule = CodeCut.SUGGESTION_BLOCK
        elif any((line := leaks.norm(r[1:] if r[:1] in "+-" else r)) in lines and is_new(line) for r in inner):
            rule = CodeCut.BLOCK_QUOTES_THE_CHANGE
        if rule:
            removed.append({"rule": rule, "chars": len("\n".join(rows[i:end]))})
            kept.append(CUT_MARK)
        else:
            kept += rows[i:end]
        i = end
    return ("\n".join(kept).strip() if removed else text), removed


def _pages(fetch: Fetch, path: str) -> list[dict]:
    out, page = [], 1
    while True:
        batch = fetch(f"{path}?per_page={PAGE}&page={page}")
        out += batch
        if len(batch) < PAGE:
            return out
        page += 1


def _is_bot(account: dict | None) -> bool:
    return bool(account) and (account.get("type") == "Bot" or account["login"].endswith("[bot]"))


def human_text(repo: str, mirror: Path, task: dict, templates: list[str], fetch: Fetch) -> dict:
    """What people wrote on the issue and the pull request by the merge, in order of time, without code of the change.

    The two bodies are the task's stored ones, which the statement was made from; GitHub gives their times and every
    comment. A review comment's `diff_hunk` is never read into the text. Code is cut only from what was written once
    the pull request was open: an issue's reproducer that the change's tests copied is the reporter's own text."""
    pr, number = task["pr"], task["pr"]["number"]
    try:
        opened = fetch(f"repos/{repo}/issues/{number}")
        raw = [(HumanTextKind.PULL_REQUEST, opened["user"], opened["created_at"], f"{pr['title']}\n\n{pr['body'] or ''}")]
        raw += [(HumanTextKind.PULL_REQUEST_COMMENT, c["user"], c["created_at"], c["body"])
                for c in _pages(fetch, f"repos/{repo}/issues/{number}/comments")]
        raw += [(HumanTextKind.REVIEW, r["user"], r["submitted_at"], r["body"])
                for r in _pages(fetch, f"repos/{repo}/pulls/{number}/reviews") if r.get("submitted_at")]
        raw += [(HumanTextKind.REVIEW_COMMENT, c["user"], c["created_at"], c["body"])
                for c in _pages(fetch, f"repos/{repo}/pulls/{number}/comments")]
        issue = task.get("linked_issue", {})
        if issue.get("state") == LinkedIssue.FOUND:
            got = fetch(f"repos/{repo}/issues/{issue['number']}")
            raw.append((HumanTextKind.ISSUE, got["user"], got["created_at"], f"{issue['title']}\n\n{issue['body']}"))
            raw += [(HumanTextKind.ISSUE_COMMENT, c["user"], c["created_at"], c["body"])
                    for c in _pages(fetch, f"repos/{repo}/issues/{issue['number']}/comments")]
    except subprocess.CalledProcessError as e:
        return {"state": HumanTextState.FETCH_FAILED, "detail": (e.stderr or "").strip()[-300:]}

    lines = change_lines(task)
    checked: dict[str, bool] = {}

    def is_new(line: str) -> bool:
        if line not in checked:
            checked[line] = not git.tree_has_text(mirror, task["base_commit"], line, word=False)
        return checked[line]

    items, left_out = [], Counter(bot_items=0, after_merge=0)
    for kind, account, at, body in sorted(raw, key=lambda item: item[2]):
        if not (body or "").strip():
            continue
        if _is_bot(account):
            left_out["bot_items"] += 1
            continue
        if at > pr["merged_at"]:
            left_out["after_merge"] += 1
            continue
        text, added = prompttext.strip_added_text(body.replace("\r\n", "\n"),
                                                   templates if kind is HumanTextKind.PULL_REQUEST else None)
        text, code = cut_code(text.strip(), lines, is_new) if at >= opened["created_at"] else (text.strip(), [])
        items.append({"kind": kind, "author": (account or {}).get("login", "ghost"), "at": at, "text": text,
                      "removed": [{"rule": r["rule"], "chars": r["chars"]} for r in added] + code})
    return {"state": HumanTextState.FETCHED, "items": items, "left_out": dict(left_out)}


def image_record(cfg: RepoConfig, paths: RunPaths, task: dict) -> dict:
    """The image Validate ran the task in, with its build record when kept, and the image the config builds now."""
    base = task["base_commit"]
    date = images.base_date(paths.mirror, base)
    key = images.image_key_at(cfg, paths.mirror, base)
    stored = task.get("validation", {}).get("image", {})
    record = {"state": BuildRecord.NOT_KEPT}
    if stored.get("image_id"):
        kept = images.build_record_path(paths.images, stored["key"], stored["image_id"])
        if kept.exists():
            record = {"state": BuildRecord.KEPT, "path": str(kept)}
    return {
        "stored": {"tag": stored.get("tag", NOT_RECORDED), "key": stored.get("key", NOT_RECORDED),
                   "image_id": stored.get("image_id", NOT_RECORDED), "base_image": stored.get("base_image", NOT_RECORDED),
                   "build_record": record},
        "now": {"key": key, "tag": images.image_tag(cfg, key), "base_date": date, "dockerfile": images.dockerfile(cfg, date),
                "dependency_files": cfg.dependency_files},
        "same_key": stored.get("key") == key,
    }


def attempt_records(task: dict) -> tuple[list[dict], dict[str, str]]:
    """The task's graded attempts as exported, and the text of each statement they saw, by sha256."""
    out, seen = [], {}
    for a in graded(task):
        text, found, source = seen_statement(a)
        seen[found] = text
        out.append({
            "id": a["id"], "label": a.get("label"), "number": a.get("number"), "model": a["model"],
            "statement_sha256": found, "statement_source": source,
            "variant": a.get("variant", {"name": "none"}),
            "variant_paths_left_out": a["grade_check"]["variant_paths_left_out"],
            "image": {"tag": a.get("image", NOT_RECORDED), "image_id": a.get("image_id", NOT_RECORDED)},
            "diff": a["diff"],
            "grade": CaseGrade.PASSED if a["status"]["outcome"] == Outcome.PASS else CaseGrade.FAILED,
            "grade_detail": a["status"].get("detail", ""),
        })
    return out, seen


def case(cfg: RepoConfig, paths: RunPaths, task: dict, split: dict, attempts: list[dict], seen: dict[str, str],
         fetch: Fetch) -> dict:
    ticket_sha = statement.sha256(task)
    sets = {CaseSplit.WORKING: split.get("working", []), CaseSplit.HELD_OUT: split.get("held_out", [])}
    command = f"blamingo-engine case-checkout --run {paths.run_dir} --task {task['id']} --out DIR"
    return {
        "task_id": task["id"], "repo": cfg.repo, "pr_number": task["pr"]["number"], "url": task["pr"]["url"],
        "base_commit": task["base_commit"], "head_commit": task["pr"]["head_sha"],
        "merged_commit": task["pr"]["merge_commit_sha"], "merged_at": task["pr"]["merged_at"],
        "status": task["status"],
        "split": next((s for s, ids in sets.items() if task["id"] in ids), CaseSplit.NOT_IN_SPLIT),
        "authorship": task.get("authorship", {"state": NOT_RECORDED}),
        "ticket": {"kind": statement.kind_of(task), "state": task.get("statement", {}).get("state", NOT_RECORDED),
                   "sha256": ticket_sha, "text": statement.text(task)},
        "statements_seen": {s: text for s, text in seen.items() if s != ticket_sha},
        "human_text": human_text(cfg.repo, paths.mirror, task, list(git.pull_request_templates(paths.mirror, task["base_commit"]).values()),
                                 fetch),
        "gold_workspace": {"mirror": str(paths.mirror), "commit": task["pr"]["head_sha"], "checkout": command},
        "image": image_record(cfg, paths, task),
        "attempts": attempts,
    }


def export(cfg: RepoConfig, paths: RunPaths, fetch: Fetch = mine.gh_api) -> dict:
    """Write cases.json and say what it holds. Every statement is recovered before the first read of GitHub, so a run
    whose prompts do not give them stops having read nothing and written nothing."""
    split = read_json(paths.run_file).get("split", {})
    tasks = [t for t in load_tasks(paths) if exported(t)]
    records = {t["id"]: attempt_records(t) for t in tasks}
    reads = Counter()

    def counted(path: str) -> list | dict:
        reads["github"] += 1
        return fetch(path)

    out = []
    for task in tasks:
        out.append(case(cfg, paths, task, split, *records[task["id"]], counted))
        print(f"{task['id']}: {len(out[-1]['attempts'])} attempts, human text {out[-1]['human_text']['state']}",
              file=sys.stderr, flush=True)
    target = paths.run_dir / CASES_FILE
    write_text(target, json.dumps(out, indent=2, ensure_ascii=False) + "\n")
    left_out = Counter(GRADE_OUTDATED if outdated_by(t, a) else a["status"]["state"] for t in tasks
                       for a in t.get("attempts", []) if a not in graded(t))
    return {
        "state": "Written", "file": str(target), "bytes": target.stat().st_size, "tasks": len(out),
        "attempts": sum(len(c["attempts"]) for c in out), "attempts_left_out": dict(left_out),
        "attempts_by_model": dict(Counter(a["model"] for c in out for a in c["attempts"])),
        "statement_sources": dict(Counter(a["statement_source"] for c in out for a in c["attempts"])),
        "tasks_with_other_statements_seen": sum(1 for c in out if c["statements_seen"]),
        "human_text": dict(Counter(c["human_text"]["state"] for c in out)),
        "human_text_items": sum(len(c["human_text"].get("items", [])) for c in out),
        "split": dict(Counter(c["split"] for c in out)),
        "github_reads": reads["github"],
    }


def checkout(cfg: RepoConfig, paths: RunPaths, task: dict, tree: CaseTree, dest: Path,
             attempt_id: str | None = None) -> None:
    """Write a case's tree into `dest`, as `CaseTree` names it; `attempt_id` names the attempt of an ATTEMPT tree, whose
    diff goes in without the variant's paths, as Grade applies it. Only files: the repository `materialize` makes beside
    `dest` is removed."""
    if dest.exists() and any(dest.iterdir()):
        raise CheckoutRefused(f"{dest} has files; give an empty or new folder")
    change = ("the human change", task["gold_patch"], [])
    match tree:
        case CaseTree.GOLD:
            patches = [change, ("the hidden tests", task["test_patch"], [])]
        case CaseTree.GOLD_WITHOUT_TESTS:
            patches = [change]
        case CaseTree.BASE:
            patches = []
        case CaseTree.ATTEMPT:
            found = next((a for a in task.get("attempts", []) if a["id"] == attempt_id), None)
            if found is None or found["status"]["state"] != RunState.GRADED:
                raise CheckoutRefused(f"{task['id']} has no graded attempt {attempt_id}")
            patches = [(f"the diff of {attempt_id}", found["diff"], found["grade_check"]["variant_paths_left_out"])]
    git.materialize(paths.mirror, task["base_commit"], dest, cfg.checkout_files)
    try:
        for what, patch, left_out in patches:
            applied, message = git.apply_patch(dest, patch, exclude=left_out)
            if not applied:
                git.remove_checkout(dest)
                raise CheckoutRefused(f"{what} did not apply at {task['base_commit']}: {message}")
    finally:
        shutil.rmtree(git.git_dir(dest), ignore_errors=True)
