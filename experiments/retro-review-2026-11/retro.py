"""Retro-review (issue #266): which merged pull requests a later bug fix's own tests show were wrong when merged.

For each Validated bug fix of a stored run, the lines its human change removes are blamed to the earlier merged pull
request, and the fix's tests run in the engine's sealed container at that pull request's merge commit and at its first
parent. No agent and no model; the stored run is only read. Run from `engine/` (see README.md in this folder).
"""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from collections import Counter
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from xml.etree import ElementTree

from blamingo_engine import git, proc
from blamingo_engine.config import load_repo_config, repo_slug
from blamingo_engine.images import MOUNT, ImageScope, base_date, ensure_image, image_key_at, write_dependency_files
from blamingo_engine.sandbox import INFRA_OUTCOMES, run_container, test_command
from blamingo_engine.states import CandidateState, ImageState
from blamingo_engine.store import RunPaths, load_tasks, read_json, write_json

TITLE_WORDS = re.compile(r"\b(fix|fixes|fixed|fixing|bug|bugs|bugfix|regression)\b", re.IGNORECASE)
JUNIT_FILE = ".retro-junit.xml"
# A fixed test that fails at the fix's own base only because it imports a name the fix adds says nothing about an
# earlier commit, where that name is missing too.
IMPORT_FAILURES = {"ImportError", "ModuleNotFoundError"}
MAX_CHAIN = 3


class Route(StrEnum):
    """Why a Validated task gave no pair, or how a pair ended."""

    NOT_BUG_FIX = "NotBugFix"
    NO_REMOVED_LINES = "NoRemovedLines"
    NO_BASE_FAILURE = "NoBaseFailure"
    PAIRED = "Paired"


class PullRequestFound(StrEnum):
    IN_WINDOW = "InWindow"
    OUTSIDE_WINDOW = "OutsideWindow"
    NOT_MINED = "NotMined"
    NO_PULL_REQUEST = "NoPullRequest"


class TestAt(StrEnum):
    PASSED = "Passed"
    SAME_FAILURE = "SameFailure"
    CANNOT_REACH = "CannotReach"


class PairState(StrEnum):
    INTRODUCED_HERE = "IntroducedHere"
    PREDATES = "Predates"
    NOT_COMPARABLE = "NotComparable"
    NOT_BROKEN_AT_MERGE = "NotBrokenAtMerge"
    PATCH_DID_NOT_APPLY = "PatchDidNotApply"
    IMAGE_BUILD_FAILED = "ImageBuildFailed"
    RUN_DID_NOT_END = "RunDidNotEnd"


def gh_json(endpoint: str) -> object:
    done = subprocess.run(["gh", "api", endpoint], capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise RuntimeError(f"gh api {endpoint}: {done.stderr.strip()}")
    return json.loads(done.stdout)


class Cache:
    """Answers of the GitHub API, kept in the output folder so a second run reads the same labels and pulls."""

    def __init__(self, path: Path):
        self.path = path
        self.data = read_json(path) if path.exists() else {}

    def get(self, endpoint: str, pick) -> object:
        if endpoint not in self.data:
            self.data[endpoint] = pick(gh_json(endpoint))
            write_json(self.path, self.data)
        return self.data[endpoint]


def label_names(cache: Cache, repo: str, number: int) -> list[str]:
    return cache.get(f"repos/{repo}/issues/{number}", lambda d: sorted(label["name"] for label in d.get("labels", [])))


def bug_fix_reason(cache: Cache, task: dict) -> str:
    """The rule of the plan (issue #266): a label with `bug` on the pull request or the issue it closes, or a word of
    TITLE_WORDS in the pull request title. Empty when it is not a bug fix."""
    pr = task["pr"]
    for name in label_names(cache, task["repo"], pr["number"]):
        if "bug" in name.lower():
            return f"pull request label {name!r}"
    issue = task.get("linked_issue") or {}
    if issue.get("state") == "Found":
        match = re.match(r"https://github\.com/([^/]+/[^/]+)/issues/(\d+)", issue.get("url", ""))
        if match:
            for name in label_names(cache, match[1], int(match[2])):
                if "bug" in name.lower():
                    return f"issue #{match[2]} label {name!r}"
    word = TITLE_WORDS.search(pr["title"])
    return f"title word {word[0]!r}" if word else ""


def removed_lines(patch: str) -> list[tuple[str, int]]:
    """Each non-blank line a unified diff removes, as (old path, old line number). Hunk lengths are counted, so a
    removed line whose text starts with `-- ` is never read as a file header."""
    out: list[tuple[str, int]] = []
    old_path, old_no, old_left, new_left = None, 0, 0, 0
    for line in patch.splitlines():
        if old_left or new_left:
            if line.startswith("\\"):
                continue
            tag, text = line[:1], line[1:]
            if tag == "-":
                if old_path and text.strip():
                    out.append((old_path, old_no))
                old_no, old_left = old_no + 1, old_left - 1
            elif tag == "+":
                new_left -= 1
            else:
                old_no, old_left, new_left = old_no + 1, old_left - 1, new_left - 1
            continue
        if line.startswith("--- "):
            name = line[4:].split("\t")[0]
            old_path = None if name == "/dev/null" else name.removeprefix("a/")
        elif line.startswith("@@"):
            m = re.match(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", line)
            old_no = int(m[1])
            old_left = int(m[2]) if m[2] is not None else 1
            new_left = int(m[4]) if m[4] is not None else 1
    return out


def blame(mirror: Path, commit: str, path: str, lines: list[int]) -> list[dict]:
    """`git blame -w -M --first-parent` of `lines` of `path` at `commit`: per line the first-parent commit that last
    changed it, and the path and line number it has in that commit."""
    ranges = [f"-L{n},{n}" for n in sorted(set(lines))]
    out = git.git("--git-dir", mirror, "blame", "-w", "-M", "--first-parent", "--line-porcelain", *ranges, commit,
                  "--", path)
    found, current = [], None
    for line in out.splitlines():
        head = re.match(r"^([0-9a-f]{40}) (\d+) (\d+)", line)
        if head:
            current = {"sha": head[1], "orig_line": int(head[2]), "line": int(head[3])}
        elif line.startswith("filename ") and current is not None:
            current["orig_path"] = line[len("filename "):]
        elif line.startswith("\t") and current is not None:
            current["text"] = line[1:][:200]
            found.append(current)
            current = None
    return found


def pull_request_of(cache: Cache, repo: str, sha: str, by_merge: dict, since: str) -> tuple[PullRequestFound, dict]:
    """The merged pull request whose merge commit is `sha`: from the stored mine first, then from GitHub."""
    if sha in by_merge:
        return PullRequestFound.IN_WINDOW, by_merge[sha]
    pulls = cache.get(f"repos/{repo}/commits/{sha}/pulls", lambda d: [
        {"number": p["number"], "merged_at": p["merged_at"], "url": p["html_url"]}
        for p in d if p.get("merged_at") and p.get("merge_commit_sha") == sha])
    if not pulls:
        return PullRequestFound.NO_PULL_REQUEST, {"sha": sha}
    pr = pulls[0]
    found = PullRequestFound.OUTSIDE_WINDOW if pr["merged_at"][:10] < since else PullRequestFound.NOT_MINED
    return found, {**pr, "merge_commit_sha": sha}


def diff_hunks(mirror: Path, parent: str, commit: str) -> dict[str, list[dict]]:
    """The hunks of `parent..commit` by new path, each with its new line range and the old lines it removes."""
    patch = git.git("--git-dir", mirror, "diff", "-U0", "-M", "--no-color", parent, commit)
    hunks: dict[str, list[dict]] = {}
    old_path = new_path = None
    current = None
    for line in patch.splitlines():
        if line.startswith("--- "):
            name = line[4:].split("\t")[0]
            old_path = None if name == "/dev/null" else name.removeprefix("a/")
        elif line.startswith("+++ "):
            name = line[4:].split("\t")[0]
            new_path = None if name == "/dev/null" else name.removeprefix("b/")
        elif line.startswith("@@"):
            m = re.match(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", line)
            old_start = int(m[1])
            new_start, new_count = int(m[3]), int(m[4]) if m[4] is not None else 1
            current = {"old_path": old_path, "new_start": new_start, "new_count": new_count, "removed": [],
                       "old_next": old_start}
            hunks.setdefault(new_path or "", []).append(current)
        elif current is not None and line.startswith("-") and not line.startswith("--- "):
            if old_path and line[1:].strip():
                current["removed"].append(current["old_next"])
            current["old_next"] += 1
    return hunks


def test_paths(patch: str) -> list[str]:
    paths = set()
    for line in patch.splitlines():
        m = re.match(r"^diff --git a/(.+) b/(.+)$", line)
        if m:
            paths.update([m[1], m[2]])
    return sorted(paths)


def exception_name(message: str) -> str:
    text = message.strip()
    if text == "assert" or text.startswith("assert ") or text.startswith("AssertionError"):
        return "AssertionError"
    m = re.match(r"([A-Za-z_][\w.]*)(?::|$)", text)
    return m[1].rsplit(".", 1)[-1] if m else text[:60]


def junit_entries(xml: str, wanted: set[str]) -> dict[str, dict]:
    """Each wanted test of a JUnit report with its result and, for a failure or an error, its message."""
    out: dict[str, dict] = {}
    for case in ElementTree.fromstring(xml).iter("testcase"):
        test = f"{case.get('classname', '')}::{case.get('name', '')}"
        if test not in wanted:
            continue
        entry = {"result": "passed"}
        for child in case:
            if child.tag in ("failure", "error", "skipped"):
                entry = {"result": child.tag, "message": (child.get("message") or "")[:400],
                         "text": (child.text or "")[-1500:]}
                break
        # A test that passes and then errors in its teardown is listed twice; the worse entry stays.
        if test not in out or out[test]["result"] == "passed":
            out[test] = entry
    return out


class Runner:
    """Runs a fix's tests at a commit in the sealed container, one at a time; an image is kept until the key changes."""

    def __init__(self, cfg, paths: RunPaths, scope: ImageScope):
        self.cfg, self.paths, self.scope = cfg, paths, scope
        self.image_key, self.image_tag = None, None

    def _image(self, commit: str) -> tuple[ImageState, str, str]:
        key = image_key_at(self.cfg, self.paths.mirror, commit)
        if key != self.image_key and self.image_tag:
            self.scope.release(self.image_tag)
            self.image_key = self.image_tag = None
        with tempfile.TemporaryDirectory(prefix="retro-deps-") as tmp:
            write_dependency_files(self.cfg, self.paths.mirror, commit, Path(tmp))
            image = ensure_image(self.cfg, self.paths.images, Path(tmp), self.scope,
                                 base_date(self.paths.mirror, commit))
        if image.state is ImageState.READY:
            self.image_key, self.image_tag = key, image.tag
        return image.state, image.tag, image.detail[-600:]

    def run(self, fix: dict, commit: str, name: str) -> dict:
        record = {"commit": commit, "name": name, "at": datetime.now(UTC).isoformat(timespec="seconds"),
                  "load": " ".join(f"{x:.2f}" for x in os.getloadavg())}
        state, tag, detail = self._image(commit)
        record["image"] = tag
        if state is not ImageState.READY:
            return {**record, "ended": PairState.IMAGE_BUILD_FAILED, "detail": detail}
        checkout = self.paths.work / f"{fix['id']}-{name}"
        try:
            git.materialize(self.paths.mirror, commit, checkout, self.cfg.checkout_files)
            files = test_paths(fix["test_patch"])
            bring = "" if commit == fix["base_commit"] else git.git(
                "--git-dir", self.paths.mirror, "diff", "--binary", commit, fix["base_commit"], "--",
                *[f":(literal){p}" for p in files])
            for which, patch in (("test files at the fix's base", bring), ("fix's test patch", fix["test_patch"])):
                applied, message = git.apply_patch(checkout, patch)
                if not applied:
                    return {**record, "ended": PairState.PATCH_DID_NOT_APPLY, "detail": f"{which}: {message[-600:]}"}
            run = run_container(self.cfg, tag, checkout, [*test_command(self.cfg, fix["tests_to_run"]),
                                                          "--continue-on-collection-errors",
                                                          f"--junitxml={MOUNT}/{JUNIT_FILE}"],
                                self.cfg.test_timeout_seconds)
            record.update({"run": run.summary(), "seconds": round(run.seconds, 1),
                           "log_tail": proc.tail(run.stdout + run.stderr, 2500)})
            if run.test_outcome() in INFRA_OUTCOMES:
                return {**record, "ended": PairState.RUN_DID_NOT_END}
            report = checkout / JUNIT_FILE
            xml = report.read_text(errors="replace") if report.exists() else "<testsuites/>"
            record["tests"] = junit_entries(xml, set(fix["validation"]["fixed_tests"]["tests"]))
            record["ended"] = "Ran"
            return record
        finally:
            git.remove_checkout(checkout)

    def close(self) -> None:
        if self.image_tag:
            self.scope.release(self.image_tag)


def at_commit(entry: dict | None, base_name: str) -> TestAt:
    if entry is None or entry["result"] in ("error", "skipped"):
        return TestAt.CANNOT_REACH
    if entry["result"] == "passed":
        return TestAt.PASSED
    return TestAt.SAME_FAILURE if exception_name(entry["message"]) == base_name else TestAt.CANNOT_REACH


def judge(base_names: dict[str, str], at_merge: dict, at_parent: dict | None) -> PairState:
    merge = {t: at_commit(at_merge["tests"].get(t), n) for t, n in base_names.items()}
    same = [t for t, v in merge.items() if v is TestAt.SAME_FAILURE]
    if not same:
        return (PairState.NOT_BROKEN_AT_MERGE if all(v is TestAt.PASSED for v in merge.values())
                else PairState.NOT_COMPARABLE)
    parent = {t: at_commit(at_parent["tests"].get(t), base_names[t]) for t in same}
    return PairState.PREDATES if all(v is TestAt.SAME_FAILURE for v in parent.values()) else PairState.INTRODUCED_HERE


def pr_brief(task: dict) -> dict:
    pr = task["pr"]
    return {"number": pr["number"], "url": pr["url"], "title": pr["title"], "merged_at": pr["merged_at"],
            "merge_commit_sha": pr["merge_commit_sha"], "authorship": (task.get("authorship") or {}).get("state",
                                                                                                         "NotRecorded"),
            "authorship_evidence": (task.get("authorship") or {}).get("evidence", "")}


def run_repo(run_dir: Path, scratch: Path, out_dir: Path, only: list[int], no_containers: bool) -> None:
    stored = RunPaths(run_dir)
    tasks = load_tasks(stored)
    repo = tasks[0]["repo"]
    cfg = load_repo_config(repo)
    window = read_json(stored.run_file)["mine"]["window"]
    scratch_repo = scratch / repo_slug(repo)
    (scratch_repo / "v1" / "work").mkdir(parents=True, exist_ok=True)
    (scratch_repo / "images").mkdir(exist_ok=True)
    if not (scratch_repo / "mirror.git").exists():
        (scratch_repo / "mirror.git").symlink_to(stored.mirror)
    paths = RunPaths(scratch_repo / "v1")
    cache = Cache(out_dir / f"{repo_slug(repo)}.github.json")
    out_file = out_dir / f"{repo_slug(repo)}.json"
    by_merge = {t["pr"]["merge_commit_sha"]: t for t in tasks if t["pr"].get("merge_commit_sha")}
    validated = sorted((t for t in tasks if t["status"]["state"] == CandidateState.VALIDATED),
                       key=lambda t: t["pr"]["number"])
    if only:
        validated = [t for t in validated if t["pr"]["number"] in only]
    fixes, pairs = [], []

    # Pure reading first: the rule, the blame and the pull requests.
    for task in validated:
        fix = {"task": task["id"], "pr": pr_brief(task), "base_commit": task["base_commit"],
               "fixed_tests": task["validation"]["fixed_tests"]["tests"]}
        fixes.append(fix)
        fix["bug_fix_reason"] = bug_fix_reason(cache, task)
        if not fix["bug_fix_reason"]:
            fix["route"] = Route.NOT_BUG_FIX
            continue
        lines = removed_lines(task["gold_patch"])
        if not lines:
            fix["route"] = Route.NO_REMOVED_LINES
            continue
        blamed = []
        for path in sorted({p for p, _ in lines}):
            blamed += [{**b, "path": path} for b in blame(stored.mirror, task["base_commit"], path,
                                                           [n for p, n in lines if p == path])]
        fix["removed_lines"] = len(lines)
        fix["blamed"] = {}
        for b in blamed:
            fix["blamed"].setdefault(b["sha"], []).append(b)
        fix["route"] = Route.PAIRED
        for sha, its_lines in fix["blamed"].items():
            found, earlier = pull_request_of(cache, repo, sha, by_merge, window["since"])
            pair = {"fix": task["id"], "fix_number": task["pr"]["number"], "step": 1, "blamed_sha": sha,
                    "blamed_lines": len(its_lines), "found": found}
            set_earlier(pair, found, earlier)
            pairs.append(pair)
    by_id = {t["id"]: t for t in tasks}
    write_json(out_file, {"repo": repo, "window": window, "fixes": fixes, "pairs": pairs, "runs": {}})
    if no_containers:
        return

    with ImageScope(False) as scope:
        runner = Runner(cfg, paths, scope)
        runs: dict[str, dict] = {}
        base_names: dict[str, dict[str, str]] = {}
        try:
            # A fix whose every pair is outside the window or has no pull request needs no run.
            to_run = {p["fix"] for p in pairs if "state" not in p}
            for fix in [f for f in fixes if f["route"] is Route.PAIRED and f["task"] in to_run]:
                task = by_id[fix["task"]]
                red = runner.run(task, task["base_commit"], "fix-base")
                runs[f"{task['id']}@{task['base_commit']}"] = red
                names = {}
                for t in fix["fixed_tests"]:
                    entry = (red.get("tests") or {}).get(t)
                    if entry and entry["result"] == "failure":
                        name = exception_name(entry["message"])
                        if name not in IMPORT_FAILURES:
                            names[t] = name
                fix["base_failures"] = names
                base_names[task["id"]] = names
                if not names:
                    fix["route"] = Route.NO_BASE_FAILURE
                print(f"{task['id']}: fix base {red['ended']}, {len(names)} of {len(fix['fixed_tests'])} fixed tests "
                      f"fail there by their own exception (load {red['load']})", flush=True)
            usable = {f["task"] for f in fixes if f["route"] is Route.PAIRED}
            queue = [p for p in pairs if "state" not in p and p["fix"] in usable]
            for p in [p for p in pairs if "state" not in p and p["fix"] not in usable]:
                p["state"] = Route.NO_BASE_FAILURE
            while queue:
                pair = queue.pop(0)
                task = by_id[pair["fix"]]
                names = base_names[task["id"]]
                merge = pair["earlier"]["merge_commit_sha"]
                parent = git.git("--git-dir", stored.mirror, "rev-parse", f"{merge}^1").strip()
                pair["parent_commit"] = parent
                at_merge = run_once(runs, runner, task, merge, "merge")
                at_parent = None
                if at_merge["ended"] == "Ran" and any(at_commit(at_merge["tests"].get(t), n) is TestAt.SAME_FAILURE
                                                      for t, n in names.items()):
                    at_parent = run_once(runs, runner, task, parent, "parent")
                ended = [r["ended"] for r in (at_merge, at_parent) if r and r["ended"] != "Ran"]
                pair["state"] = ended[0] if ended else judge(names, at_merge, at_parent)
                print(f"{task['id']} <- #{pair['earlier']['number']} (step {pair['step']}): {pair['state']} "
                      f"(load {at_merge['load']})", flush=True)
                if pair["state"] is PairState.PREDATES and pair["step"] < MAX_CHAIN:
                    more = next_step(cache, repo, stored.mirror, by_merge, window["since"], pair,
                                     fixes_by_task(fixes)[pair["fix"]])
                    pairs.extend(more)
                    queue.extend(q for q in more if "state" not in q)
                write_json(out_file, {"repo": repo, "window": window, "fixes": fixes, "pairs": pairs, "runs": runs})
        finally:
            runner.close()
            write_json(out_file, {"repo": repo, "window": window, "fixes": fixes, "pairs": pairs, "runs": runs})


NOT_RUN = {PullRequestFound.OUTSIDE_WINDOW: "OutsideWindow", PullRequestFound.NOT_MINED: "NotMined",
           PullRequestFound.NO_PULL_REQUEST: "NoPullRequest"}


def set_earlier(pair: dict, found: PullRequestFound, earlier: dict) -> None:
    """A pull request in the window is run; any other gets its route as its state and is not run."""
    if found is PullRequestFound.IN_WINDOW:
        pair["earlier"] = pr_brief(earlier)
    else:
        pair["earlier"], pair["state"] = earlier, NOT_RUN[found]


def run_once(runs: dict, runner: Runner, task: dict, commit: str, name: str) -> dict:
    """One run per fix and commit: two pairs of the same fix can share a commit, as a merge and another's parent."""
    key = f"{task['id']}@{commit}"
    if key not in runs:
        runs[key] = runner.run(task, commit, name)
    return runs[key]


def fixes_by_task(fixes: list[dict]) -> dict[str, dict]:
    return {f["task"]: f for f in fixes}


def next_step(cache: Cache, repo: str, mirror: Path, by_merge: dict, since: str, pair: dict, fix: dict) -> list[dict]:
    """Predates: blame from the earlier pull request's parent the lines it removed in the hunks where it wrote the
    blamed lines. A hunk that only added lines gives none, and the chain stops there."""
    merge, parent = pair["earlier"]["merge_commit_sha"], pair["parent_commit"]
    hunks = diff_hunks(mirror, parent, merge)
    lines = pair.get("lines_at_merge") or [(b["orig_path"], b["orig_line"]) for b in fix["blamed"][pair["blamed_sha"]]]
    removed: dict[str, set[int]] = {}
    for path, line in lines:
        for h in hunks.get(path, []):
            if h["new_start"] <= line < h["new_start"] + max(h["new_count"], 1) and h["old_path"]:
                removed.setdefault(h["old_path"], set()).update(h["removed"])
    pair["chain_lines"] = sum(len(v) for v in removed.values())
    if not removed or not pair["chain_lines"]:
        pair["chain_end"] = "the earlier pull request only added the blamed lines"
        return []
    blamed: dict[str, list] = {}
    for path, numbers in removed.items():
        if not numbers:
            continue
        for b in blame(mirror, parent, path, sorted(numbers)):
            blamed.setdefault(b["sha"], []).append(b)
    out = []
    for sha, its in blamed.items():
        found, earlier = pull_request_of(cache, repo, sha, by_merge, since)
        step = {"fix": pair["fix"], "fix_number": pair["fix_number"], "step": pair["step"] + 1, "blamed_sha": sha,
                "blamed_lines": len(its), "found": found, "from_pair": pair["earlier"].get("number"),
                "lines_at_merge": [(b["orig_path"], b["orig_line"]) for b in its]}
        set_earlier(step, found, earlier)
        out.append(step)
    return out


def cases(data: dict) -> None:
    """What the hand reading starts from: every route and state counted, then each IntroducedHere pair with each
    usable fixed test's result at the fix's base, at the earlier merge and at its parent."""
    print(f"# {data['repo']}, window {data['window']['since']} to {data['window']['until']}")
    print("routes of Validated tasks:", dict(sorted(Counter(str(f["route"]) for f in data["fixes"]).items())))
    print("states of pairs:", dict(sorted(Counter(str(p.get("state")) for p in data["pairs"]).items())))
    fix_of = {f["task"]: f for f in data["fixes"]}
    for p in data["pairs"]:
        if p.get("state") != PairState.INTRODUCED_HERE:
            continue
        fix, earlier = fix_of[p["fix"]], p["earlier"]
        print(f"\n## #{earlier['number']} ({earlier['authorship']}, merged {earlier['merged_at']}) {earlier['title']}")
        print(f"fix #{fix['pr']['number']} (merged {fix['pr']['merged_at']}, "
              f"{days(earlier['merged_at'], fix['pr']['merged_at'])} days later) {fix['pr']['title']}")
        print(f"blamed lines {p['blamed_lines']} of {fix['removed_lines']}; step {p['step']}")
        for where, commit in (("fix base", fix["base_commit"]), ("merge", earlier["merge_commit_sha"]),
                              ("parent", p["parent_commit"])):
            run = data["runs"].get(f"{p['fix']}@{commit}")
            print(f"  {where} {commit[:10]}: {run['ended'] if run else 'not run'}")
            for test, name in sorted(fix["base_failures"].items()):
                entry = (run or {}).get("tests", {}).get(test)
                shown = f"{entry['result']} {entry.get('message', '')[:140]}" if entry else "absent from the report"
                print(f"    {test.split('::', 1)[1]} [{at_commit(entry, name)}] {shown}")


def days(start: str, end: str) -> float:
    def parse(stamp: str) -> datetime:
        return datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    return round((parse(end) - parse(start)).total_seconds() / 86400, 1)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run")
    run.add_argument("run_dir", type=Path)
    run.add_argument("--scratch", type=Path, required=True)
    run.add_argument("--out", type=Path, required=True)
    run.add_argument("--only", type=int, nargs="*", default=[])
    run.add_argument("--no-containers", action="store_true", help="the rule, the blame and the pairs only")
    shown = sub.add_parser("cases", help="the routes, the pair states, and each IntroducedHere pair with its output")
    shown.add_argument("result", type=Path)
    args = parser.parse_args()
    if args.command == "run":
        run_repo(args.run_dir.expanduser().resolve(), args.scratch.resolve(), args.out.resolve(), args.only,
                 args.no_containers)
    else:
        cases(read_json(args.result.resolve()))


if __name__ == "__main__":
    sys.exit(main())
