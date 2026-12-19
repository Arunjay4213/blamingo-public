import json
import re
import subprocess
import time
from fnmatch import fnmatch
from pathlib import Path

from . import authorship, git, hostprograms, prompttext, statement, states
from .config import RepoConfig, is_test_module, matches_any, repo_slug
from .states import (
    HIDDEN_KINDS,
    CandidateState,
    ChangeKind,
    LinkedIssue,
    RejectReason,
    StatementKind,
    TestSupportRule,
)
from .store import RunPaths, save_task, write_json


DOCUMENT_SUFFIXES = (".md", ".rst")
# GitHub answers a read with HTTP 502 or 503 now and then, and the same read a few seconds later succeeds.
GH_API_WAITS_SECONDS = (2, 4, 8, 16)


def gh_api(path: str, waits: tuple[float, ...] = GH_API_WAITS_SECONDS) -> list | dict:
    """One read of the GitHub API, tried again after each wait in `waits`. Raises the last CalledProcessError."""
    def once() -> list | dict:
        return json.loads(subprocess.run(["gh", "api", path], capture_output=True, text=True, check=True).stdout)

    for wait in waits:
        try:
            return once()
        except subprocess.CalledProcessError:
            time.sleep(wait)
    return once()


def closing_reference(repo: str, body: str) -> int | None:
    """The first issue the body says it closes: `Fixes #N`, `Closes owner/repo#N` or a link to the issue."""
    target = rf"(?:#|{re.escape(repo)}#|https://github\.com/{re.escape(repo)}/issues/)(\d+)"
    # An HTML comment is not shown and closes nothing; templates put example references in one (`resolves: #1234`).
    shown = re.sub(r"<!--.*?(?:-->|\Z)", "", body, flags=re.DOTALL)
    m = re.search(rf"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\b:?\s+{target}", shown, re.IGNORECASE)
    return int(m[1]) if m else None


def fetch_linked_issue(repo: str, body: str) -> dict:
    """The issue the body closes. FetchFailed only after every try of `gh_api`; the task is then left out by
    statement.settle_request, and `recheck` fetches again (`fetch_issue_again`)."""
    number = closing_reference(repo, body)
    if number is None:
        return {"state": LinkedIssue.NOT_REFERENCED}
    try:
        issue = gh_api(f"repos/{repo}/issues/{number}")
    except subprocess.CalledProcessError as e:
        return {"state": LinkedIssue.FETCH_FAILED, "number": number,
                "detail": f"{e.stderr.strip()[-300:]} ({len(GH_API_WAITS_SECONDS) + 1} tries)"}
    if "pull_request" in issue:
        return {"state": LinkedIssue.NOT_AN_ISSUE, "number": number}
    return {"state": LinkedIssue.FOUND, "number": number, "url": issue["html_url"],
            "title": issue["title"], "body": issue["body"] or ""}


def linked_issue(cfg: RepoConfig, pr: dict) -> dict:
    # The author's own text names the issue. A review tool's block can say "fixes #N" about another one.
    return fetch_linked_issue(cfg.repo, prompttext.strip_added_text(pr["body"])[0])


def fetch_issue_again(cfg: RepoConfig, task: dict) -> None:
    """For a stored task whose issue could not be fetched: fetch it now, and store what GitHub answers."""
    if task["linked_issue"]["state"] == LinkedIssue.FETCH_FAILED:
        task["linked_issue"] = linked_issue(cfg, task["pr"])


def list_merged_prs(repo: str, since: str, until: str) -> list[dict]:
    """Merged pull requests with a merge date in [since, until], both YYYY-MM-DD, oldest first.

    Uses the pulls listing, not the search API: search has a low secondary rate limit.
    """
    found: list[dict] = []
    page = 1
    while True:
        batch = gh_api(f"repos/{repo}/pulls?state=closed&sort=updated&direction=desc&per_page=100&page={page}")
        found += [pr for pr in batch if pr["merged_at"] and since <= pr["merged_at"][:10] <= until]
        # A pull request is updated no earlier than it is merged, so once updates are older than the window, stop.
        if len(batch) < 100 or batch[-1]["updated_at"][:10] < since:
            return sorted(found, key=lambda pr: pr["merged_at"])
        page += 1


def classify(cfg: RepoConfig, path: str) -> ChangeKind:
    if matches_any(path, cfg.test_globs):
        return ChangeKind.TEST
    if matches_any(path, cfg.source_globs):
        return ChangeKind.SOURCE
    return ChangeKind.OTHER


def test_support(cfg: RepoConfig, mirror: Path, head: str, changes: list[dict]) -> dict[str, dict]:
    """The changed files that are neither test nor source by their path and that only the tests read: path to why.

    Such a file is part of what the hidden tests need to run, not of what the agent is asked to write: a fixture, an
    environment file the test runner loads, recorded data. Left in the gold patch, it is missing when an agent's
    change is graded, and the task fails for a file no request would ask for.

    The general rule: a changed test file names the file, by its path or its file name, and no source file at the head
    commit does. A document (DOCUMENT_SUFFIXES) is never test support by this rule: it is written for people, and a
    test that names one checks the document, so writing it is part of the change. A file the tests read without
    naming it (a runner setting loads it) cannot be found that way, so the repo config lists it under
    `test_support_globs`.

    A package's testing module (zarr's `zarr.testing`: store test base classes, Hypothesis strategies) is under the
    source globs, yet it is test code: the human's new tests can live there and run through a test module that
    subclasses them. Such a file is test support, whatever its kind, when the tests import the module and no source
    file outside it does (`testing_module`).
    """
    test_texts = {}
    for change in changes:
        if change["kind"] == ChangeKind.TEST and change["status"] != "D":
            test_texts[change["path"]] = git.show_file(mirror, head, change["path"]).decode("utf-8", "replace")
    found = {}
    for change in changes:
        path = change["path"]
        if change["kind"] == ChangeKind.TEST or change["status"] == "D":
            continue
        if testing := testing_module(cfg, mirror, head, path, test_texts):
            found[path] = {"rule": TestSupportRule.TESTING_MODULE, **testing}
            continue
        if change["kind"] != ChangeKind.OTHER:
            continue
        glob = next((g for g in cfg.test_support_globs if fnmatch(path, g)), None)
        name = path.rsplit("/", 1)[-1]
        named_in = next((test for test, text in test_texts.items() if name in text), None)
        if glob:
            found[path] = {"rule": TestSupportRule.CONFIG_GLOB, "glob": glob}
        elif (named_in and not name.endswith(DOCUMENT_SUFFIXES)
              and not git.tree_has_text(mirror, head, name, False, tuple(cfg.source_globs))):
            found[path] = {"rule": TestSupportRule.NAMED_BY_HIDDEN_TESTS_ONLY, "named_in": named_in}
    return found


def testing_folder(cfg: RepoConfig, path: str) -> str | None:
    """The package testing module `path` is in: the deepest folder named `testing` below another folder, or a folder of
    the config's `testing_folders`, for a repo whose testing module has another name (conan's `conan/test`)."""
    listed = next((f.rstrip("/") for f in cfg.testing_folders if path.startswith(f.rstrip("/") + "/")), None)
    if listed:
        return listed
    folders = path.split("/")[:-1]
    found = [i for i, name in enumerate(folders) if name == "testing" and i > 0]
    return "/".join(folders[:found[-1] + 1]) if found else None


def testing_module(cfg: RepoConfig, mirror: Path, head: str, path: str, test_texts: dict[str, str]) -> dict | None:
    """Why `path` is in a testing module only the tests use, or None.

    The module is named as Python imports it, by its folder and the one above (`zarr.testing` for `src/zarr/testing`),
    which every longer import name holds. A changed test file must name it, and no file under the source globs
    outside the folder may, nor import it relatively. A source file that only mentions it in a comment keeps it in the
    fix: wrong that way is a task graded on a file the agent need not write, never a task that cannot pass.
    """
    folder = testing_folder(cfg, path)
    if folder is None:
        return None
    parent, name = folder.split("/")[-2:]
    module = f"{parent}.{name}"
    imported_in = next((test for test, text in test_texts.items()
                        if re.search(rf"(?<![\w.]){re.escape(module)}(?!\w)", text)), None)
    if imported_in is None:
        return None
    outside = (*cfg.source_globs, f":(exclude){folder}/*")
    for text, word in ((module, True), (f"from .{name} import", False), (f"from ..{name} import", False)):
        if git.tree_has_text(mirror, head, text, word, outside):
            return None
    return {"folder": folder, "module": module, "imported_in": imported_in}


def split_change(cfg: RepoConfig, mirror: Path, base: str, head: str) -> dict:
    """The pull request's change as the engine uses it: every changed path with its kind, the hidden test patch (test
    files and test support files) and the gold patch (everything else)."""
    changes = []
    # -z: without it git quotes a non-ASCII path, and the quoted text names no file.
    fields = git.git("--git-dir", mirror, "diff", "--name-status", "--no-renames", "-z", base, head).split("\0")[:-1]
    for status, path in zip(fields[0::2], fields[1::2]):
        changes.append({"path": path, "status": status, "kind": classify(cfg, path)})
    for path, why in test_support(cfg, mirror, head, changes).items():
        change = next(c for c in changes if c["path"] == path)
        change |= {"kind": ChangeKind.TEST_SUPPORT, "test_support": why}

    def patch(paths: list[str]) -> str:
        if not paths:
            return ""
        return git.git("--git-dir", mirror, "diff", "--binary", "--no-renames", base, head, "--",
                       *(f":(literal){p}" for p in paths))

    return {"changes": changes,
            "test_patch": patch([c["path"] for c in changes if c["kind"] in HIDDEN_KINDS]),
            "gold_patch": patch([c["path"] for c in changes if c["kind"] not in HIDDEN_KINDS])}


def structure_check(cfg: RepoConfig, task: dict) -> None:
    """Reject a candidate this config cannot grade, naming why. The first reason that applies is the one recorded."""
    changes = task["changes"]
    unsupported = [c["path"] for c in changes if matches_any(c["path"], cfg.unsupported_globs)]
    # The image is built from the base commit's dependency files, so a fix that changes them cannot pass GOLD.
    dependency_changes = [c["path"] for c in changes if c["path"] in cfg.dependency_files]
    excluded = cfg.excluded(task["pr"]["number"])
    if cfg.base_branches and task["pr"]["base_ref"] not in cfg.base_branches:
        states.reject(task, RejectReason.OTHER_BASE_BRANCH, f"into {task['pr']['base_ref']}")
    elif unsupported:
        states.reject(task, RejectReason.UNSUPPORTED_SUBPROJECT, "changes " + ", ".join(unsupported[:5]))
    elif excluded:
        states.reject(task, RejectReason.EXCLUDED_BY_CONFIG, excluded)
    elif not task["tests_to_run"]:
        test_changed = any(c["kind"] == ChangeKind.TEST for c in changes)
        detail = "test changes have no runnable test module" if test_changed else "no test file changed"
        states.reject(task, RejectReason.NO_TEST_CHANGE, detail)
    elif not any(c["kind"] == ChangeKind.SOURCE for c in changes):
        states.reject(task, RejectReason.NO_SOURCE_CHANGE, "no source file changed")
    elif cfg.reject_dependency_changes and dependency_changes:
        states.reject(task, RejectReason.DEPENDENCY_CHANGE, "changes " + ", ".join(dependency_changes))


def build_task(cfg: RepoConfig, mirror, pr: dict, kind: StatementKind = statement.DEFAULT_KIND) -> dict:
    head = pr["head"]["sha"]
    # The pull request's own change is base..head from the point where its branch left the target branch.
    # This is exact for merge, squash and rebase merges alike, and never picks up unrelated work on main.
    base = git.git("--git-dir", mirror, "merge-base", pr["base"]["sha"], head).strip()
    change = split_change(cfg, mirror, base, head)
    task = {
        "id": f"{repo_slug(cfg.repo)}-{pr['number']}",
        "repo": cfg.repo,
        "pr": {
            "number": pr["number"],
            "url": pr["html_url"],
            "title": pr["title"],
            "body": pr["body"] or "",
            "author": pr["user"]["login"],
            "merged_at": pr["merged_at"],
            "head_sha": head,
            "base_ref": pr["base"]["ref"],
            "base_branch_sha": pr["base"]["sha"],
            "merge_commit_sha": pr["merge_commit_sha"],
        },
        "base_commit": base,
        "changes": change["changes"],
        "tests_to_run": [
            c["path"] for c in change["changes"]
            if c["kind"] == ChangeKind.TEST and c["status"] != "D" and is_test_module(c["path"], cfg.runnable_test_globs)
        ],
        "test_patch": change["test_patch"],
        "gold_patch": change["gold_patch"],
    }
    task["authorship"] = authorship.read(mirror, task)
    task["linked_issue"] = linked_issue(cfg, task["pr"])
    task["prompt"] = statement.compose_request(cfg, task["pr"], task["linked_issue"],
                                               git.pull_request_templates(mirror, base))
    states.new_candidate(task)
    structure_check(cfg, task)
    if task["status"]["state"] == CandidateState.CANDIDATE:
        leak = statement.start(cfg, mirror, task, kind)
        if leak:
            states.reject(task, *leak)
    return task


def split_again(cfg: RepoConfig, mirror: Path, task: dict) -> list[str]:
    """Split the task's change by the current rule. Returns the paths whose kind changed, and when there are any the
    task holds the new kinds and patches, which no stored validation has run."""
    change = split_change(cfg, mirror, task["base_commit"], task["pr"]["head_sha"])
    old = {c["path"]: c["kind"] for c in task["changes"]}
    moved = [c["path"] for c in change["changes"] if old[c["path"]] != c["kind"]]
    if moved:
        task |= change
    return moved


def mine(cfg: RepoConfig, paths: RunPaths, since: str, until: str, kind: StatementKind = statement.DEFAULT_KIND) -> dict:
    prs = list_merged_prs(cfg.repo, since, until)
    git.ensure_mirror(paths.mirror, cfg.repo)
    git.fetch_pull_heads(paths.mirror, [pr["number"] for pr in prs])
    counts: dict[str, int] = {}
    for pr in prs:
        task = build_task(cfg, paths.mirror, pr, kind)
        save_task(paths, task)
        key = task["status"]["state"] + (f"({task['status']['reason']})" if "reason" in task["status"] else "")
        counts[key] = counts.get(key, 0) + 1
    summary = {"window": {"since": since, "until": until}, "merged_prs": len(prs), "by_state": counts}
    write_json(paths.run_file, {"repo": cfg.repo, "run_id": paths.run_dir.name, "created_at": states.now(),
                                "statement_kind": kind, "mine": {**summary, "host": hostprograms.versions()}})
    return summary
