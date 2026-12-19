"""A stand-in for `gh api`, for e2e/pull_requests.sh: the pull requests and checks of one repo, kept in the JSON file
named by FAKE_GH_STATE.

The state holds `heads` (branch to commit), `verdicts` (commit to the conclusion its judge gives), `pulls`, `checks`
(commit to check runs), `bound` (task to pull request) and two switches: `binds`, the server of decision 229, under
which a pull request naming a task bound to another open one gets the failure check "Blamingo task belongs to another
pull request" instead of a verdict; and `names_task`, under which every check's summary opens with its task, as
`sealedcheck.about_task` writes it. A new pull request gets its check at once, completed.
"""

import datetime
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit


def check(task: str, conclusion: str, title: str, text: str, names_task: bool) -> dict:
    opening = f"This check is for task {task}. The first line of its ticket:\n\n    Refuse a negative transfer.\n\n"
    return {"name": "Blamingo", "status": "completed", "conclusion": conclusion,
            "started_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "output": {"title": title, "summary": (opening if names_task else "") + text}}


def open_pull_request(state: dict, fields: dict) -> dict:
    number = max([pull["number"] for pull in state["pulls"]] + [0]) + 1
    pull = {"number": number, "state": "open", "body": fields["body"], "title": fields["title"],
            "head": {"ref": fields["head"], "sha": state["heads"][fields["head"]], "repo": {"full_name": state["repo"]}},
            "base": {"ref": fields["base"]}}
    state["pulls"].append(pull)
    task = re.search(r"^Blamingo-Task: (\S+)$", fields["body"], re.MULTILINE).group(1)
    owner = state["bound"].get(task)
    owner_open = any(other["number"] == owner and other["state"] == "open" for other in state["pulls"])
    head = pull["head"]["sha"]
    if state["binds"] and owner_open:
        made = check(task, "failure", "Blamingo task belongs to another pull request",
                     f"This pull request's description names a task with the line `Blamingo-Task:`, and that task "
                     f"belongs to pull request #{owner}, the first pull request that named it.\n", state["names_task"])
    else:
        state["bound"].setdefault(task, number)
        conclusion = state["verdicts"][head]
        title = "Blamingo: the sealed tests passed" if conclusion == "success" else "Blamingo: a sealed test failed"
        made = check(task, conclusion, title, "The verdict.\n", state["names_task"])
    state["checks"].setdefault(head, []).append(made)
    return pull


def answer(state: dict, method: str, path: str, fields: dict):
    url = urlsplit(path)
    query = parse_qs(url.query)
    parts = url.path.strip("/").split("/")
    if parts[:3] != ["repos", *state["repo"].split("/")]:
        raise SystemExit(f"fake gh: no route for {path}")
    rest = parts[3:]
    if method == "GET" and rest == ["pulls"]:
        return [pull for pull in state["pulls"]
                if pull["state"] == query["state"][0] and pull["base"]["ref"] == query["base"][0]]
    if method == "POST" and rest == ["pulls"]:
        return open_pull_request(state, fields)
    if method == "PATCH" and len(rest) == 2 and rest[0] == "pulls":
        pull = next(pull for pull in state["pulls"] if pull["number"] == int(rest[1]))
        pull.update(fields)
        return pull
    if method == "GET" and len(rest) == 3 and rest[0] == "commits" and rest[2] == "check-runs":
        runs = state["checks"].get(rest[1], [])
        return {"total_count": len(runs), "check_runs": runs}
    raise SystemExit(f"fake gh: no route for {method} {path}")


def main(arguments: list[str]) -> int:
    if arguments[:1] != ["api"]:
        raise SystemExit(f"fake gh: only `gh api` is stood in for, not {arguments}")
    method, path, fields, jq = None, None, {}, None
    words = iter(arguments[1:])
    for word in words:
        if word == "-X":
            method = next(words)
        elif word in ("-f", "-F"):
            key, _, value = next(words).partition("=")
            fields[key] = value
        elif word == "--jq":
            jq = next(words)
        else:
            path = word
    method = method or ("POST" if fields else "GET")
    state_file = Path(os.environ["FAKE_GH_STATE"])
    state = json.loads(state_file.read_text())
    state.setdefault("calls", []).append([method, path, fields])
    reply = answer(state, method, path, fields)
    state_file.write_text(json.dumps(state, indent=1))
    text = json.dumps(reply)
    if jq is not None:
        text = subprocess.run(["jq", "-r", "-c", jq], input=text, capture_output=True, text=True, check=True).stdout
    sys.stdout.write(text if text.endswith("\n") else text + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
