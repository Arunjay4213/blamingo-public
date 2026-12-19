"""The repo screen of issue #226, step 1: GitHub API reads only, no agent and no model call.

Subcommands, run in this order (each writes under runs/ beside this file):
  meta      repo metadata of every candidate (default branch, archived, language)
  prs       every merged pull request of the window into the default branch, with its changed paths classified
  ci        the CI workflow files and test settings of each repo with enough task-like pull requests, for the
            pytest and offline judgement written by hand in fit.json
  measure   for each repo that passes the filter, the three measures on its task-like human pull requests
  table     counts.json (every repo's raw counts) and ranking.txt
"""
import base64
import calendar
import hashlib
import json
import random
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUNS = HERE / "runs"
SINCE, UNTIL = "2026-06-01", "2026-11-18"
MIN_TASK_LIKE = 150
SAMPLE_CAP = 300
SEED = 20261118
TOP = 5
POOL = 6
RATE_FLOOR = 800

BOT_LOGINS = {"pre-commit-ci", "dependabot", "renovate", "github-actions", "copilot-swe-agent", "Copilot"}
NON_SOURCE_SEGMENTS = {"tests", "test", "testing", "docs", "doc", "examples", "example", "benchmarks", "benchmark",
                       "asv_bench", ".github"}
NON_SOURCE_FILES = {"setup.py", "noxfile.py", "conftest.py", "tasks.py", "conf.py"}

CATEGORIES = {
    "changelog": re.compile(r"changelog|change[- _]log|\bnews\b|newsfragment|towncrier|changie|release[- _]?notes?"
                            r"|release[- _]?file", re.I),
    "type": re.compile(r"mypy|pyright|\bpyre\b|pyrefly|type[- _]?check|typing|\btypes?\b|\bty\b", re.I),
    "lint": re.compile(r"lint|flake8|ruff|pylint|pre-?commit|codespell|spell|style|isort|\bblack\b|format|\bfmt\b"
                       r"|prettier|pyupgrade|autofix", re.I),
    "docs": re.compile(r"\bdocs?\b|documentation|sphinx|readthedocs|mkdocs", re.I),
}
FAILED = {"FAILURE", "ERROR"}
PASSED = {"SUCCESS"}

AUTOFIX_MESSAGE = re.compile(r"pre-commit\.ci|auto[- ]?fix|auto[- ]?format|apply automatic|format|lint|style|ruff"
                             r"|black|isort|prettier", re.I)
MAINTAINER = {"OWNER", "MEMBER", "COLLABORATOR"}
REQUEST_WORDS = re.compile(r"\b(add|adding|need|needs|needed|missing|include|forgot|forget|please|required|requires"
                           r"|can you|could you|run|rerun)\b", re.I)
NOTE_TERMS = re.compile(r"news ?fragment|news (entry|file|item)|\bnews\b|changelog|change log|release[- ]?notes?"
                        r"|towncrier|what'?s ?new|whatsnew|changes? (file|entry|note)", re.I)
FORMAT_TERMS = re.compile(r"pre-?commit|\bblack\b|\bruff\b|\bisort\b|formatter|\bformat(ting)?\b|\blint(er|ing)?\b"
                          r"|tox -e|nox -s|make (format|lint|fmt)", re.I)

_lock = threading.Lock()
_rate = {"remaining": 5000, "reset": 0}


def log(*parts):
    with _lock:
        print(*parts, file=sys.stderr, flush=True)


def graphql(query: str, variables: dict | None = None, tries: int = 5) -> dict:
    """One GraphQL call through gh, waiting out the rate limit and backing off on 403, 429, 5xx and timeouts."""
    body = json.dumps({"query": query, "variables": variables or {}})
    for attempt in range(tries):
        with _lock:
            low = _rate["remaining"] < RATE_FLOOR
            reset = _rate["reset"]
        if low and reset > time.time():
            # A reset time read from one answer can be stale by the next, so wait at most 5 minutes, then ask again.
            wait = min(reset - time.time() + 5, 300)
            log(f"rate limit low ({_rate['remaining']}), waiting {wait:.0f} s")
            time.sleep(wait)
            with _lock:
                _rate["remaining"] = RATE_FLOOR
        proc = subprocess.run(["gh", "api", "graphql", "--input", "-"], input=body, capture_output=True, text=True)
        out = proc.stdout
        try:
            data = json.loads(out) if out.strip() else {}
        except json.JSONDecodeError:
            data = {}
        if proc.returncode == 0 and "data" in data and not data.get("errors"):
            note_rate(data["data"].get("rateLimit"))
            return data["data"]
        text = (proc.stderr + out)[:600]
        # A node that does not exist is an answer, not a failure: the rest of the data is good.
        if data.get("data") and all(e.get("type") == "NOT_FOUND" for e in data.get("errors", [])):
            note_rate(data["data"].get("rateLimit"))
            return data["data"]
        retryable = re.search(r"rate limit|403|429|50[0-9]|timeout|timed out|something went wrong|abuse|EOF"
                              r"|connection|unexpected end of JSON", text, re.I)
        if not retryable:
            raise RuntimeError(f"graphql failed: {text}")
        wait = min(600, 30 * 2 ** attempt) * (1 + random.random())
        log(f"retry {attempt + 1} in {wait:.0f} s: {text[:200]!r}")
        time.sleep(wait)
    raise RuntimeError(f"graphql failed after {tries} tries")


def note_rate(rate: dict | None) -> None:
    if not rate:
        return
    with _lock:
        _rate["remaining"] = rate["remaining"]
        _rate["reset"] = calendar.timegm(time.strptime(rate["resetAt"], "%Y-%m-%dT%H:%M:%SZ"))


def rest(path: str) -> dict | list | None:
    for attempt in range(6):
        proc = subprocess.run(["gh", "api", path], capture_output=True, text=True)
        if proc.returncode == 0:
            return json.loads(proc.stdout)
        if "404" in proc.stderr or "Not Found" in proc.stdout:
            return None
        wait = min(600, 30 * 2 ** attempt) * (1 + random.random())
        log(f"rest retry {attempt + 1} in {wait:.0f} s: {proc.stderr[:200]!r}")
        time.sleep(wait)
    raise RuntimeError(f"rest failed: {path}")


def slug(repo: str) -> str:
    return repo.replace("/", "__")


def candidates() -> list[str]:
    return [line.strip() for line in (HERE / "candidates.txt").read_text().splitlines() if line.strip()]


def is_bot(author: dict | None) -> bool:
    if not author:
        return False
    login = author.get("login") or ""
    return author.get("__typename") == "Bot" or login.endswith("[bot]") or login in BOT_LOGINS


def is_test_module(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    return name.endswith(".py") and (name.startswith("test_") or name.endswith("_test.py"))


def is_source(path: str) -> bool:
    parts = path.split("/")
    return (path.endswith((".py", ".pyi", ".pyx")) and not is_test_module(path)
            and parts[-1] not in NON_SOURCE_FILES and not NON_SOURCE_SEGMENTS.intersection(parts[:-1]))


# ---- meta

def cmd_meta() -> None:
    repos = candidates()
    parts = [f'r{i}: repository(owner: "{r.split("/")[0]}", name: "{r.split("/")[1]}") {{ nameWithOwner isArchived '
             f'primaryLanguage {{ name }} defaultBranchRef {{ name }} stargazerCount pushedAt }}'
             for i, r in enumerate(repos)]
    data = graphql("query { rateLimit { cost remaining resetAt } " + " ".join(parts) + " }")
    meta = {r: data.get(f"r{i}") for i, r in enumerate(repos)}
    RUNS.mkdir(exist_ok=True)
    (RUNS / "meta.json").write_text(json.dumps(meta, indent=1, sort_keys=True) + "\n")
    for r, m in meta.items():
        print(r, "MISSING" if not m else f"{m['nameWithOwner']} archived={m['isArchived']} "
              f"lang={(m['primaryLanguage'] or {}).get('name')} branch={m['defaultBranchRef']['name']} "
              f"pushed={m['pushedAt'][:10]}")


# ---- prs

SEARCH = """query($q: String!, $after: String) {
  rateLimit { cost remaining resetAt }
  search(query: $q, type: ISSUE, first: 50, after: $after) {
    issueCount
    pageInfo { hasNextPage endCursor }
    nodes { ... on PullRequest { number mergedAt baseRefName author { login __typename }
      files(first: 100) { totalCount nodes { path } } } }
  }
}"""


def epoch(s: str) -> int:
    return calendar.timegm(time.strptime(s, "%Y-%m-%d"))


def day(s: str, delta: int) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(epoch(s) + delta * 86400))


def days_between(a: str, b: str) -> int:
    return (epoch(b) - epoch(a)) // 86400


def search_range(repo: str, branch: str, a: str, b: str) -> list[dict]:
    """Merged pull requests of [a, b] by search, halving the range while search's cap of 1000 results would cut it."""
    q = f"repo:{repo} is:pr is:merged base:{branch} merged:{a}..{b}"
    first = graphql(SEARCH, {"q": q, "after": None})["search"]
    if first["issueCount"] > 1000 and a != b:
        mid = day(a, days_between(a, b) // 2)
        return search_range(repo, branch, a, mid) + search_range(repo, branch, day(mid, 1), b)
    if first["issueCount"] > 1000:
        raise RuntimeError(f"{repo} merged more than 1000 pull requests on {a}")
    nodes, page = list(first["nodes"]), first
    while page["pageInfo"]["hasNextPage"]:
        page = graphql(SEARCH, {"q": q, "after": page["pageInfo"]["endCursor"]})["search"]
        nodes += page["nodes"]
    return nodes


def pr_row(node: dict) -> dict:
    paths = [f["path"] for f in node["files"]["nodes"]]
    tests = sum(map(is_test_module, paths))
    sources = sum(map(is_source, paths))
    return {"number": node["number"], "merged_at": node["mergedAt"], "author": (node["author"] or {}).get("login"),
            "bot": is_bot(node["author"]), "files": node["files"]["totalCount"], "files_read": len(paths),
            "test_modules": tests, "source_files": sources, "task_like": tests > 0 and sources > 0}


def fetch_prs(repo: str, branch: str, since: str, until: str) -> list[dict]:
    nodes = search_range(repo, branch, since, until)
    rows = {n["number"]: pr_row(n) for n in nodes if n and n.get("mergedAt")
            and since <= n["mergedAt"][:10] <= until}
    return sorted(rows.values(), key=lambda r: r["number"])


def cmd_prs(only: list[str]) -> None:
    meta = json.loads((RUNS / "meta.json").read_text())
    out = RUNS / "prs"
    out.mkdir(exist_ok=True)

    def one(repo):
        target = out / f"{slug(repo)}.json"
        if target.exists():
            return
        m = meta[repo]
        rows = fetch_prs(repo, m["defaultBranchRef"]["name"], SINCE, UNTIL)
        target.write_text(json.dumps(rows) + "\n")
        log(f"{repo}: {len(rows)} merged, {sum(r['task_like'] and not r['bot'] for r in rows)} task-like human")

    with ThreadPoolExecutor(POOL) as pool:
        list(pool.map(one, only or [r for r in candidates() if meta.get(r)]))


def cmd_calibrate() -> None:
    """The known answer for the task-like count: tox over its own Mine window, against Mine's stored counts."""
    rows = fetch_prs("tox-dev/tox", "main", "2026-05-18", "2026-11-18")
    (RUNS / "calibrate-tox.json").write_text(json.dumps(rows) + "\n")
    print(f"tox 2026-05-18..2026-11-18 into main: {len(rows)} merged, task-like {sum(r['task_like'] for r in rows)}"
          f" (all authors), {sum(r['task_like'] and not r['bot'] for r in rows)} (human)")


# ---- ci

CI_FILES = ["pyproject.toml", "tox.ini", "setup.cfg", "pytest.ini", "noxfile.py", ".pre-commit-config.yaml",
            "Makefile"]


def cmd_ci() -> None:
    meta = json.loads((RUNS / "meta.json").read_text())
    out = RUNS / "ci"
    out.mkdir(exist_ok=True)

    def one(repo):
        rows = json.loads((RUNS / "prs" / f"{slug(repo)}.json").read_text())
        if sum(r["task_like"] and not r["bot"] for r in rows) < MIN_TASK_LIKE:
            return
        target = out / f"{slug(repo)}.txt"
        if target.exists():
            return
        branch = meta[repo]["defaultBranchRef"]["name"]
        lines = [f"# {repo} at {branch}"]
        listing = rest(f"repos/{repo}/contents/.github/workflows?ref={branch}") or []
        for entry in [e for e in listing if e["name"].endswith((".yml", ".yaml"))]:
            text = file_text(repo, entry["path"], branch)
            lines += ci_summary(entry["path"], text)
        for name in CI_FILES:
            text = file_text(repo, name, branch)
            if text is not None:
                lines += [f"## {name}"] + [ln for ln in text.splitlines()
                                           if re.search(r"pytest|network|socket|services|docker|addopts|marker|-m ",
                                                        ln, re.I)][:40]
        target.write_text("\n".join(lines) + "\n")
        log(f"{repo}: ci summary written")

    with ThreadPoolExecutor(POOL) as pool:
        list(pool.map(one, [r for r in candidates() if (RUNS / "prs" / f"{slug(r)}.json").exists()]))


def file_text(repo: str, path: str, ref: str) -> str | None:
    data = rest(f"repos/{repo}/contents/{path}?ref={ref}")
    if not data or isinstance(data, list) or "content" not in data:
        return None
    return base64.b64decode(data["content"]).decode("utf-8", "replace")


def ci_summary(path: str, text: str) -> list[str]:
    """The lines of one workflow a reader needs for the judgement: triggers, services, secrets, the test commands."""
    keep = re.compile(r"^\s*(on:|pull_request|push:|services:|\w[\w-]*:\s*$)|pytest|tox |nox |make |secrets\.|"
                      r"image:|postgres|redis|mysql|mongo|rabbit|docker|network|--run-|-m ", re.I)
    return [f"## {path}"] + [ln.rstrip() for ln in text.splitlines() if keep.search(ln)][:80]


# ---- measure

ROLLUP = """statusCheckRollup { contexts(first: 100) { totalCount nodes { __typename
  ... on CheckRun { name conclusion startedAt checkSuite { app { slug } workflowRun { workflow { name } } } }
  ... on StatusContext { context state createdAt } } } }"""
PR_TEMPLATE = """number author { login __typename }
  commits(first: 25) { totalCount nodes { commit { oid committedDate messageHeadline author { name user { login } }
    %s } } }
  timelineItems(itemTypes: [HEAD_REF_FORCE_PUSHED_EVENT], first: 10) { nodes { ... on HeadRefForcePushedEvent {
    beforeCommit { oid %s } } } }
  comments(first: 50) { nodes { author { login __typename } authorAssociation body } }
  reviews(first: 30) { nodes { author { login __typename } authorAssociation body } }
  reviewThreads(first: 20) { nodes { comments(first: 3) { nodes { author { login __typename } authorAssociation
    body } } } }"""
PR_FIELDS = PR_TEMPLATE % (ROLLUP, ROLLUP)
PR_FIELDS_NO_CHECKS = PR_TEMPLATE % ("", "")
CHECK_COUNT = "statusCheckRollup { contexts(first: 1) { totalCount } }"
PR_FIELDS_CHECK_COUNTS = PR_TEMPLATE % (CHECK_COUNT, CHECK_COUNT)
CONTEXT_PAGE = """statusCheckRollup { contexts(first: 100, after: %s) { totalCount pageInfo { hasNextPage endCursor }
  nodes { __typename
  ... on CheckRun { name conclusion startedAt checkSuite { app { slug } workflowRun { workflow { name } } } }
  ... on StatusContext { context state createdAt } } } }"""
BATCH = 2


def sample(rows: list[dict]) -> list[int]:
    """The task-like human pull requests a repo is measured on: all of them, or SAMPLE_CAP chosen by the seed."""
    numbers = sorted(r["number"] for r in rows if r["task_like"] and not r["bot"])
    if len(numbers) <= SAMPLE_CAP:
        return numbers
    key = lambda n: hashlib.sha256(f"{SEED}:{n}".encode()).hexdigest()
    return sorted(sorted(numbers, key=key)[:SAMPLE_CAP])


def heads(pr: dict) -> list[dict]:
    """Each commit CI ran on, with the time its first check started and its result per check, oldest first."""
    commits = [c["commit"] for c in pr["commits"]["nodes"]]
    commits += [e["beforeCommit"] for e in pr["timelineItems"]["nodes"] if e and e.get("beforeCommit")]
    seen, out = set(), []
    for c in commits:
        if c["oid"] in seen or not c.get("statusCheckRollup"):
            continue
        seen.add(c["oid"])
        checks, times = {}, []
        for node in c["statusCheckRollup"]["contexts"]["nodes"]:
            if node["__typename"] == "CheckRun":
                run = (node["checkSuite"] or {}).get("workflowRun") or {}
                workflow = ((run.get("workflow") or {}).get("name") or "")
                name = f"{workflow} / {node['name']}" if workflow else node["name"]
                checks[name] = node["conclusion"]
                if node["startedAt"]:
                    times.append(node["startedAt"])
            else:
                checks[node["context"]] = node["state"]
                times.append(node["createdAt"])
        if checks and times:
            contexts = c["statusCheckRollup"]["contexts"]
            out.append({"oid": c["oid"], "time": min(times), "checks": checks,
                        "cut": len(contexts["nodes"]) < contexts["totalCount"]})
    return sorted(out, key=lambda h: h["time"])


def category(name: str) -> str | None:
    for cat, pattern in CATEGORIES.items():
        if pattern.search(name):
            return cat
    return None


def first_push_fixes(hs: list[dict]) -> list[dict]:
    """The rule checks that failed on the first CI run and passed on a later run of the same pull request."""
    if len(hs) < 2:
        return []
    first, later = hs[0], hs[1:]
    found = []
    for name, conclusion in first["checks"].items():
        cat = category(name)
        if cat and conclusion in FAILED and any(h["checks"].get(name) in PASSED for h in later):
            found.append({"check": name, "category": cat})
    return found


def bot_autofix(pr: dict) -> list[str]:
    out = []
    for node in pr["commits"]["nodes"]:
        c = node["commit"]
        login = ((c.get("author") or {}).get("user") or {}).get("login") or ""
        name = (c.get("author") or {}).get("name") or ""
        bot = login.endswith("[bot]") or name.endswith("[bot]") or login == "pre-commit-ci"
        if bot and "dependabot" not in login + name and AUTOFIX_MESSAGE.search(c["messageHeadline"]):
            out.append(f"{login or name}: {c['messageHeadline']}")
    return out


def sentences(body: str) -> list[str]:
    body = re.sub(r"```.*?```", " ", body or "", flags=re.S)
    body = "\n".join(ln for ln in body.splitlines() if not ln.lstrip().startswith(">"))
    return [s for s in re.split(r"[.!?\n]+", body) if s.strip()]


def maintainer_requests(pr: dict) -> list[dict]:
    pr_author = (pr["author"] or {}).get("login")
    comments = list(pr["comments"]["nodes"]) + list(pr["reviews"]["nodes"])
    for thread in pr["reviewThreads"]["nodes"]:
        comments += thread["comments"]["nodes"]
    out = []
    for c in comments:
        author = c.get("author") or {}
        if c.get("authorAssociation") not in MAINTAINER or is_bot(author) or author.get("login") == pr_author:
            continue
        for s in sentences(c.get("body")):
            if not REQUEST_WORDS.search(s):
                continue
            kind = "note" if NOTE_TERMS.search(s) else "format" if FORMAT_TERMS.search(s) else None
            if kind:
                out.append({"kind": kind, "by": author.get("login"), "text": s.strip()[:200]})
                break
    return out


def measure_pr(pr: dict) -> dict:
    hs = heads(pr)
    return {"number": pr["number"], "ci_heads": len(hs), "ci_heads_cut_at_100_checks": sum(h["cut"] for h in hs),
            "commits": pr["commits"]["totalCount"],
            "first_push_fixes": first_push_fixes(hs), "bot_autofix": bot_autofix(pr),
            "maintainer_requests": maintainer_requests(pr)}


def fetch_batch(repo: str, numbers: list[int]) -> list[dict]:
    owner, name = repo.split("/")
    parts = " ".join(f"p{n}: pullRequest(number: {n}) {{ {PR_FIELDS} }}" for n in numbers)
    data = graphql(f'query {{ rateLimit {{ cost remaining resetAt }} repository(owner: "{owner}", name: "{name}") '
                   f'{{ {parts} }} }}', tries=2)
    return [measure_pr(data["repository"][f"p{n}"]) for n in numbers if data["repository"].get(f"p{n}")]


def fetch_split(repo: str, number: int) -> dict | None:
    """The same data as fetch_batch for one pull request in small queries: the pull request without its checks, then
    each commit's checks on their own, for pull requests whose one query times out."""
    owner, name = repo.split("/")
    head = f'query {{ rateLimit {{ cost remaining resetAt }} repository(owner: "{owner}", name: "{name}") '
    pr = graphql(head + f'{{ p: pullRequest(number: {number}) {{ {PR_FIELDS_NO_CHECKS} }} }} }}')["repository"]["p"]
    if not pr:
        return None
    commits = [c["commit"] for c in pr["commits"]["nodes"]]
    commits += [e["beforeCommit"] for e in pr["timelineItems"]["nodes"] if e and e.get("beforeCommit")]
    for c in commits:
        found = graphql(head + f'{{ o: object(oid: "{c["oid"]}") {{ ... on Commit {{ {ROLLUP} }} }} }} }}')
        c["statusCheckRollup"] = (found["repository"]["o"] or {}).get("statusCheckRollup")
    return measure_pr(pr)


def fetch_full(repo: str, number: int) -> dict | None:
    """One pull request read past 100 checks a CI run: the first CI run whole, and each later run page by page until
    every rule check that failed on the first run is found in it, which gives the same first-push fixes as reading
    every page of every run."""
    owner, name = repo.split("/")
    head = f'query {{ rateLimit {{ cost remaining resetAt }} repository(owner: "{owner}", name: "{name}") '
    pr = graphql(head + f'{{ p: pullRequest(number: {number}) {{ {PR_FIELDS_CHECK_COUNTS} }} }} }}')["repository"]["p"]
    if not pr:
        return None
    commits = [c["commit"] for c in pr["commits"]["nodes"]]
    commits += [e["beforeCommit"] for e in pr["timelineItems"]["nodes"] if e and e.get("beforeCommit")]
    cursors: dict[str, str | None] = {}

    def next_page(c: dict) -> None:
        found = graphql(head + f'{{ o: object(oid: "{c["oid"]}") {{ ... on Commit {{ '
                               f'{CONTEXT_PAGE % cursors.get(c["oid"], "null")} }} }} }} }}')["repository"]["o"]
        page = found["statusCheckRollup"]["contexts"]
        if c["oid"] not in cursors:
            c["statusCheckRollup"] = {"contexts": {"totalCount": 0, "nodes": []}}
        contexts = c["statusCheckRollup"]["contexts"]
        contexts["nodes"] += page["nodes"]
        contexts["totalCount"] = page["totalCount"]
        cursors[c["oid"]] = json.dumps(page["pageInfo"]["endCursor"]) if page["pageInfo"]["hasNextPage"] else None

    for c in commits:
        if not c.get("statusCheckRollup") or not c["statusCheckRollup"]["contexts"]["totalCount"]:
            c["statusCheckRollup"] = None
        elif c["oid"] not in cursors:
            next_page(c)
    by_oid = {c["oid"]: c for c in commits}
    hs = heads(pr)
    if len(hs) >= 2:
        first = by_oid[hs[0]["oid"]]
        while cursors.get(first["oid"]):
            next_page(first)
        for h in heads(pr)[1:]:
            c = by_oid[h["oid"]]
            while cursors.get(c["oid"]):
                hs = heads(pr)
                failed = {n for n, s in hs[0]["checks"].items() if category(n) and s in FAILED}
                passed_later = {n for x in hs[1:] for n, s in x["checks"].items() if s in PASSED}
                if failed <= passed_later:
                    break
                next_page(c)
    return measure_pr(pr)


def cmd_complete(only: list[str]) -> None:
    """Measure again, past 100 checks a CI run, each measured pull request whose first-push fix could change: one with
    a CI run cut at 100 checks, at least two CI runs, and no first-push fix found yet (more checks cannot remove one)."""
    out = RUNS / "measure"
    repos = only or [r for r in candidates() if (out / f"{slug(r)}.jsonl").exists()]
    jobs = []
    for repo in repos:
        for ln in (out / f"{slug(repo)}.jsonl").read_text().splitlines():
            row = json.loads(ln)
            if row["ci_heads_cut_at_100_checks"] > 0 and row["ci_heads"] >= 2 and not row["first_push_fixes"]:
                jobs.append((repo, row["number"]))
    log(f"complete: {len(jobs)} pull requests")
    done_rows: dict[str, dict[int, dict]] = {r: {} for r in repos}
    partial = RUNS / "complete-partial.jsonl"
    if partial.exists():
        for ln in partial.read_text().splitlines():
            row = json.loads(ln)
            done_rows[row["repo"]][row["row"]["number"]] = row["row"]
    failed = []

    def one(job):
        repo, number = job
        if number in done_rows[repo]:
            return
        try:
            row = fetch_full(repo, number)
        except RuntimeError as e:
            log(f"{repo} {number}: {e}")
            failed.append(job)
            return
        with _lock, partial.open("a") as f:
            done_rows[repo][number] = row
            f.write(json.dumps({"repo": repo, "row": row}) + "\n")

    done = 0
    with ThreadPoolExecutor(POOL) as pool:
        for _ in pool.map(one, jobs):
            done += 1
            if done % 50 == 0:
                log(f"complete: {done}/{len(jobs)}, rate remaining {_rate['remaining']}")
    if failed:
        log(f"complete: failed {failed}; run again")
        return
    for repo in repos:
        target = out / f"{slug(repo)}.jsonl"
        rows = [json.loads(ln) for ln in target.read_text().splitlines()]
        rows = [done_rows[repo].get(r["number"], r) for r in rows]
        target.write_text("".join(json.dumps(r) + "\n" for r in rows))
    log(f"complete: {len(jobs)} pull requests replaced")


def passes_fit(repo: str) -> bool:
    fit = json.loads((HERE / "fit.json").read_text())
    rows = json.loads((RUNS / "prs" / f"{slug(repo)}.json").read_text())
    judged = fit.get(repo, {})
    return (sum(r["task_like"] and not r["bot"] for r in rows) >= MIN_TASK_LIKE
            and judged.get("pytest") is True and judged.get("offline") is True
            and judged.get("pure_python", True) is True)


def cmd_measure(only: list[str]) -> None:
    out = RUNS / "measure"
    out.mkdir(exist_ok=True)
    repos = only or [r for r in candidates() if (RUNS / "prs" / f"{slug(r)}.json").exists() and passes_fit(r)]
    jobs = []
    for repo in repos:
        target = out / f"{slug(repo)}.jsonl"
        # Each batch is appended as it ends, so a stopped run resumes with the numbers not yet measured.
        have = {json.loads(ln)["number"] for ln in target.read_text().splitlines()} if target.exists() else set()
        numbers = [n for n in sample(json.loads((RUNS / "prs" / f"{slug(repo)}.json").read_text())) if n not in have]
        jobs += [(repo, numbers[i:i + BATCH]) for i in range(0, len(numbers), BATCH)]
    failed = []

    def one(job):
        repo, numbers = job
        try:
            rows = fetch_batch(repo, numbers)
        except RuntimeError as e:
            log(f"{repo} {numbers}: {str(e)[:120]}; in small queries")
            rows = []
            for n in numbers:
                try:
                    row = fetch_split(repo, n)
                except RuntimeError as e2:
                    log(f"{repo} {n}: {e2}")
                    failed.append((repo, [n]))
                    continue
                if row:
                    rows.append(row)
        with _lock, (out / f"{slug(repo)}.jsonl").open("a") as f:
            f.write("".join(json.dumps(r) + "\n" for r in rows))

    done = 0
    with ThreadPoolExecutor(POOL) as pool:
        for _ in pool.map(one, jobs):
            done += 1
            if done % 20 == 0:
                log(f"measure: {done}/{len(jobs)} batches, rate remaining {_rate['remaining']}")
    for repo in repos:
        target = out / f"{slug(repo)}.jsonl"
        if target.exists():
            rows = sorted({json.loads(ln)["number"]: json.loads(ln) for ln in target.read_text().splitlines()}.values(),
                          key=lambda r: r["number"])
            target.write_text("".join(json.dumps(r) + "\n" for r in rows))
    log(f"measure: {len(jobs) - len(failed)} of {len(jobs)} batches done; failed {failed}")


# ---- table

def share(k: int, n: int) -> float | None:
    return round(k / n, 4) if n else None


def cmd_table() -> None:
    fit = json.loads((HERE / "fit.json").read_text())
    meta = json.loads((RUNS / "meta.json").read_text())
    counts = {}
    for repo in candidates():
        m = meta.get(repo)
        row: dict = {"default_branch": m["defaultBranchRef"]["name"] if m else None}
        prs_file = RUNS / "prs" / f"{slug(repo)}.json"
        if prs_file.exists():
            prs = json.loads(prs_file.read_text())
            human = [r for r in prs if not r["bot"]]
            row |= {"merged": len(prs), "merged_human": len(human),
                    "task_like_human": sum(r["task_like"] for r in human),
                    "files_cut_at_100": sum(r["files"] > r["files_read"] for r in human)}
        judged = fit.get(repo)
        if judged:
            row |= {"pytest": judged.get("pytest"), "offline": judged.get("offline"), "fit_reason": judged["reason"]}
        filters = []
        if row.get("task_like_human", 0) < MIN_TASK_LIKE:
            filters.append(f"task-like human pull requests {row.get('task_like_human')} < {MIN_TASK_LIKE}")
        elif not judged:
            filters.append("not judged")
        else:
            if judged.get("pytest") is not True:
                filters.append("pytest: " + judged["reason"])
            if judged.get("offline") is not True:
                filters.append("offline: " + judged["reason"])
            if judged.get("pure_python", True) is not True:
                filters.append("candidate rule, not pure Python: " + judged["reason"])
        row["filter"] = "pass" if not filters else "; ".join(filters)
        mfile = RUNS / "measure" / f"{slug(repo)}.jsonl"
        if mfile.exists():
            ms = [json.loads(ln) for ln in mfile.read_text().splitlines()]
            with_ci = [r for r in ms if r["ci_heads"] >= 1]
            ff = sum(bool(r["first_push_fixes"]) for r in with_ci)
            by_cat = {}
            for r in with_ci:
                for cat in sorted({f["category"] for f in r["first_push_fixes"]}):
                    by_cat[cat] = by_cat.get(cat, 0) + 1
            checks = {}
            for r in with_ci:
                for f in r["first_push_fixes"]:
                    checks[f["check"]] = checks.get(f["check"], 0) + 1
            row |= {"measured": len(ms), "with_ci": len(with_ci),
                    "with_a_ci_run_cut_at_100_checks": sum(r["ci_heads_cut_at_100_checks"] > 0 for r in with_ci),
                    "two_or_more_ci_runs": sum(r["ci_heads"] >= 2 for r in with_ci),
                    "first_push_fix": ff, "first_push_fix_by_category": by_cat,
                    "first_push_fix_checks": dict(sorted(checks.items(), key=lambda kv: -kv[1])[:8]),
                    "bot_autofix": sum(bool(r["bot_autofix"]) for r in with_ci),
                    "maintainer_request": sum(bool(r["maintainer_requests"]) for r in with_ci),
                    "maintainer_request_note": sum(any(q["kind"] == "note" for q in r["maintainer_requests"])
                                                   for r in with_ci),
                    "maintainer_request_format": sum(any(q["kind"] == "format" for q in r["maintainer_requests"])
                                                     for r in with_ci)}
            # Not the posted score: shown beside it because docs builds fail and pass again on one pull request often.
            ff_no_docs = sum(any(f["category"] != "docs" for f in r["first_push_fixes"]) for r in with_ci)
            row |= {"first_push_fix_without_docs": ff_no_docs,
                    "first_push_fix_without_docs_share": share(ff_no_docs, len(with_ci))}
            row |= {"score": share(ff, len(with_ci)), "bot_autofix_share": share(row["bot_autofix"], len(with_ci)),
                    "maintainer_request_share": share(row["maintainer_request"], len(with_ci))}
        counts[repo] = row
    (HERE / "counts.json").write_text(json.dumps(counts, indent=1) + "\n")
    ranked = sorted([r for r in counts if counts[r]["filter"] == "pass" and counts[r].get("score") is not None],
                    key=lambda r: (-counts[r]["score"], -counts[r]["bot_autofix_share"],
                                   -counts[r]["maintainer_request_share"]))
    lines = ["rank repo score(first-push fix) bot_autofix maintainer_request measured with_ci task_like_human"
             " | not the score: first-push fix without docs checks"]
    for i, r in enumerate(ranked, 1):
        c = counts[r]
        lines.append(f"{i} {r} {c['first_push_fix']}/{c['with_ci']}={c['score']:.3f} "
                     f"{c['bot_autofix']}/{c['with_ci']}={c['bot_autofix_share']:.3f} "
                     f"{c['maintainer_request']}/{c['with_ci']}={c['maintainer_request_share']:.3f} "
                     f"{c['measured']} {c['with_ci']} {c['task_like_human']}"
                     f" | {c['first_push_fix_without_docs']}/{c['with_ci']}={c['first_push_fix_without_docs_share']:.3f}"
                     + ("  <- chosen" if i <= TOP else ""))
    (HERE / "ranking.txt").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    command, rest_args = sys.argv[1], sys.argv[2:]
    {"meta": lambda: cmd_meta(), "prs": lambda: cmd_prs(rest_args), "calibrate": lambda: cmd_calibrate(),
     "ci": lambda: cmd_ci(), "measure": lambda: cmd_measure(rest_args), "fill": lambda: cmd_complete(rest_args),
     "table": lambda: cmd_table()}[command]()
