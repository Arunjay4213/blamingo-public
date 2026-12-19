"""A stand-in for the GitHub API on localhost. It checks the app token's signature the way GitHub does."""

import base64
import hashlib
import json
import re
import threading
import time
import urllib.parse
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding

DEFAULT_BRANCH = "master"
BASE_COMMIT = "f95f852bd8fca8fcc58a9a2d6c842781e32a215e"
BASE_TREE = "aa218f56b14c9653891f9e74264a383fa43fefbd"
# The inputs each of the vault repo's workflows declares (#352, sections 1 and 7).
VAULT_WORKFLOW_INPUTS = {
    "start.yml": {"task", "request", "repo", "base", "ticket", "requested_by", "replies_fixture", "shape"},
    "seal.yml": {"task", "request", "answers", "replies_fixture"},
    "judge.yml": {"task", "request", "head", "agent", "model", "replies_fixture"},
}
VAULT_BRANCHES = frozenset({"main", "vault-data"})
# How many requests for the list of a workflow's runs a new run is missing from.
RUN_LIST_DELAY = 2


def _unb64url(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class FakeGitHub:
    def __init__(self, app_id: str, public_key):
        self.app_id = app_id
        self.public_key = public_key
        self.token_requests = 0
        self.tokens: set[str] = set()
        self.pull_request_files: dict[tuple[str, int], list[str]] = {}
        # A fork to the repo it was forked from. A repo that is not here is not a fork.
        self.fork_parents: dict[str, str] = {}
        # (commit, path) to the hash of the file's content there. A pair that is not here is a file that does not exist.
        self.blobs: dict[tuple[str, str], str] = {}
        self.check_runs: dict[int, dict] = {}
        self.trees: dict[str, dict] = {}
        self.commits: dict[str, dict] = {}
        self.refs: dict[str, str] = {}
        self.pulls: list[dict] = []
        self.comments: list[dict] = []
        # (method, end of the path) to a number of requests the fake carries out and then answers with 502,
        # which is what a client sees when GitHub did the work and the answer was lost on the way.
        self.answers_to_lose: dict[tuple[str, str], int] = {}
        # The same, answered with 200 and a body that is not JSON, as a proxy in the way may answer.
        self.answers_to_garble: dict[tuple[str, str], int] = {}
        # (repo, branch, path) to a file's text, served by the contents API with `ref=<branch>`.
        self.files: dict[tuple[str, str, str], str] = {}
        # A workflow's job, such as "start", to what its run writes as `open/<task>/<job>-<request>.json` on
        # `vault-data`, from the run's inputs. A job not here ends its run red with no result file.
        self.vault_results: dict[str, Callable[[dict], dict]] = {}
        # While set, a dispatched run stays in progress until `release_runs`.
        self.hold_runs = False
        self.workflow_runs: list[dict] = []
        self.dispatches: list[dict] = []
        self.run_list_requests = 0
        # (repo, branch, path) of each request to the contents API of a vault branch.
        self.content_reads: list[tuple[str, str, str]] = []
        # A private repo to the one token that reaches it. GitHub answers 404 to any other token.
        self.private_repos: dict[str, str] = {}
        self._lock = threading.Lock()
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def _handle(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length)) if length else None
                with fake._lock:
                    status, reply = fake.respond(self.command, self.path, self.headers.get("Authorization", ""), body)
                    for (method, path_end), left in fake.answers_to_lose.items():
                        if left and status < 300 and method == self.command and self.path.endswith(path_end):
                            fake.answers_to_lose[(method, path_end)] = left - 1
                            status, reply = 502, {"message": "Bad Gateway"}
                    garbled = False
                    for (method, path_end), left in fake.answers_to_garble.items():
                        if left and status < 300 and method == self.command and self.path.endswith(path_end):
                            fake.answers_to_garble[(method, path_end)] = left - 1
                            status, garbled = 200, True
                data = b"<html>upstream error</html>" if garbled else b"" if status == 204 else json.dumps(reply).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = do_PATCH = _handle

            def log_message(self, *args) -> None:
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_port}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def release_runs(self) -> None:
        """Completes every run held in progress, and lets later runs complete as soon as they are dispatched."""
        with self._lock:
            self.hold_runs = False
            for run in self.workflow_runs:
                if run["status"] != "completed":
                    self._complete(run)

    def dispatched(self, job: str) -> list[dict]:
        """The inputs of each dispatch of `<job>.yml`, in order."""
        with self._lock:
            return [d["inputs"] for d in self.dispatches if d["workflow"] == f"{job}.yml"]

    def _complete(self, run: dict) -> None:
        """Called with the lock held. Writes the run's result file, as the vault's last step does, then ends it."""
        job, inputs = run["workflow"].removesuffix(".yml"), run["inputs"]
        if job in self.vault_results:
            path = f"open/{inputs['task']}/{job}-{inputs['request']}.json"
            self.files[(run["repo"], "vault-data", path)] = json.dumps(self.vault_results[job](inputs))
            run["conclusion"] = "success"
        else:
            run["conclusion"] = "failure"
        run["status"] = "completed"

    def _workflow(self, method: str, repo: str, rest: str, query: str, body) -> tuple[int, object] | None:
        """The Actions API of a vault repo: dispatch a workflow, and list a workflow's runs."""
        if method == "POST" and (w := re.fullmatch(r"/actions/workflows/([\w.-]+)/dispatches", rest)):
            if w[1] not in VAULT_WORKFLOW_INPUTS:
                return 404, {"message": "Not Found"}
            inputs = body.get("inputs", {})
            # As GitHub does, an input the workflow does not declare refuses the dispatch.
            if unexpected := set(inputs) - VAULT_WORKFLOW_INPUTS[w[1]]:
                return 422, {"message": f"Unexpected inputs provided: {sorted(unexpected)}"}
            if not {"task", "request"} <= set(inputs):
                return 422, {"message": "Required input 'task' or 'request' not provided"}
            self.dispatches.append({"repo": repo, "workflow": w[1], "ref": body["ref"], "inputs": inputs,
                                    "runs_in_progress": sum(r["status"] != "completed" for r in self.workflow_runs)})
            # As on GitHub, the workflow's `run-name: <job> <task> <request>` names the run, and a new run shows in
            # the list of runs only some time after the dispatch.
            run = {"id": len(self.workflow_runs) + 1, "repo": repo, "workflow": w[1], "inputs": inputs,
                   "display_title": f"{w[1].removesuffix('.yml')} {inputs['task']} {inputs['request']}",
                   "status": "in_progress", "conclusion": None, "lists_hidden_from": RUN_LIST_DELAY}
            self.workflow_runs.append(run)
            if not self.hold_runs:
                self._complete(run)
            return 204, None
        if method == "GET" and (w := re.fullmatch(r"/actions/workflows/([\w.-]+)/runs", rest)):
            self.run_list_requests += 1
            runs = []
            for r in reversed(self.workflow_runs):
                if (r["repo"], r["workflow"]) != (repo, w[1]):
                    continue
                if r["lists_hidden_from"]:
                    r["lists_hidden_from"] -= 1
                    continue
                runs.append({k: r[k] for k in ("id", "display_title", "status", "conclusion")})
            return 200, {"total_count": len(runs), "workflow_runs": runs}
        if method == "GET" and (f := re.fullmatch(r"/contents/(.+)", rest)):
            path, ref = urllib.parse.unquote(f[1]), urllib.parse.parse_qs(query).get("ref", [""])[0]
            if ref not in VAULT_BRANCHES:
                return None
            self.content_reads.append((repo, ref, path))
            if (repo, ref, path) not in self.files:
                return 404, {"message": "Not Found"}
            content = self.files[(repo, ref, path)].encode()
            # GitHub breaks the base64 text into lines of 60 characters.
            encoded = base64.b64encode(content).decode()
            return 200, {"type": "file", "path": path, "sha": hashlib.sha1(content).hexdigest(), "encoding": "base64",
                         "content": "".join(encoded[i:i + 60] + "\n" for i in range(0, len(encoded), 60))}
        return None

    def _app_token_valid(self, token: str) -> bool:
        try:
            header, claims, signature = token.split(".")
            self.public_key.verify(_unb64url(signature), f"{header}.{claims}".encode(), padding.PKCS1v15(), hashes.SHA256())
            claims = json.loads(_unb64url(claims))
        except Exception:
            return False
        now = time.time()
        return claims["iss"] == self.app_id and claims["iat"] <= now < claims["exp"] <= claims["iat"] + 600

    def respond(self, method: str, path: str, authorization: str, body) -> tuple[int, object]:
        bearer = authorization.removeprefix("Bearer ")
        if m := re.fullmatch(r"/app/installations/(\d+)/access_tokens", path):
            if not self._app_token_valid(bearer):
                return 401, {"message": "A JSON web token could not be decoded"}
            self.token_requests += 1
            token = f"ghs_fake_{m[1]}_{self.token_requests}"
            self.tokens.add(token)
            expires = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 3600))
            return 201, {"token": token, "expires_at": expires}
        if bearer not in self.tokens:
            return 401, {"message": "Bad credentials"}
        m = re.fullmatch(r"/repos/([^/]+/[^/]+)(/[^?]*)?(?:\?(.*))?", path)
        if not m:
            return 404, {"message": "Not Found"}
        repo, rest, query = m[1], m[2] or "", m[3] or ""
        if repo in self.private_repos and bearer != self.private_repos[repo]:
            return 404, {"message": "Not Found"}
        if "/check-runs" in rest and not bearer.startswith("ghs_"):
            return 403, {"message": "You must authenticate via a GitHub App."}
        if (answered := self._workflow(method, repo, rest, query, body)) is not None:
            return answered
        if method == "GET" and (f := re.fullmatch(r"/pulls/(\d+)/files", rest)):
            page = int(re.search(r"(?:^|&)page=(\d+)", query)[1])
            per_page = int(re.search(r"(?:^|&)per_page=(\d+)", query)[1])
            files = self.pull_request_files.get((repo, int(f[1])), [])
            return 200, [{"filename": name, "status": "modified"} for name in files[(page - 1) * per_page : page * per_page]]
        if method == "GET" and (f := re.fullmatch(r"/contents/(.+)", rest)):
            path, commit = urllib.parse.unquote(f[1]), re.search(r"(?:^|&)ref=(\w+)", query)[1]
            if (commit, path) not in self.blobs:
                return 404, {"message": "Not Found"}
            return 200, {"type": "file", "path": path, "sha": self.blobs[(commit, path)]}
        if method == "POST" and rest == "/check-runs":
            check_run_id = len(self.check_runs) + 1
            self.check_runs[check_run_id] = {"id": check_run_id, "repo": repo, **body}
            return 201, {"id": check_run_id}
        if method == "GET" and (c := re.fullmatch(r"/commits/(\w+)/check-runs", rest)):
            name = urllib.parse.parse_qs(query)["check_name"][0]
            runs = [r for r in self.check_runs.values() if (r["repo"], r["head_sha"], r["name"]) == (repo, c[1], name)]
            return 200, {"total_count": len(runs), "check_runs": runs}
        if method == "PATCH" and (c := re.fullmatch(r"/check-runs/(\d+)", rest)):
            self.check_runs[int(c[1])].update(body)
            return 200, {"id": int(c[1])}
        if method == "GET" and rest == "":
            fork = {"fork": True, "parent": {"full_name": self.fork_parents[repo]}} if repo in self.fork_parents else {"fork": False}
            return 200, {"full_name": repo, "default_branch": DEFAULT_BRANCH, **fork}
        if method == "GET" and (r := re.fullmatch(r"/git/ref/(heads/.+)", rest)):
            sha = BASE_COMMIT if r[1] == f"heads/{DEFAULT_BRANCH}" else self.refs.get(f"refs/{r[1]}")
            if sha is None:
                return 404, {"message": "Not Found"}
            return 200, {"ref": f"refs/{r[1]}", "object": {"sha": sha, "type": "commit"}}
        if method == "GET" and rest == f"/git/commits/{BASE_COMMIT}":
            return 200, {"sha": BASE_COMMIT, "tree": {"sha": BASE_TREE}, "parents": []}
        if method == "GET" and (c := re.fullmatch(r"/git/commits/(\w+)", rest)) and c[1] in self.commits:
            commit = self.commits[c[1]]
            return 200, {"sha": c[1], "tree": {"sha": commit["tree"]}, "parents": [{"sha": sha} for sha in commit["parents"]]}
        if method == "POST" and rest == "/git/trees":
            # As on GitHub, the same content is the same tree.
            sha = hashlib.sha1(json.dumps(body, sort_keys=True).encode()).hexdigest()
            self.trees[sha] = body
            return 201, {"sha": sha}
        if method == "POST" and rest == "/git/commits":
            sha = f"commit{len(self.commits) + 1:034d}"
            self.commits[sha] = body
            return 201, {"sha": sha}
        if method == "POST" and rest == "/git/refs":
            if body["ref"] in self.refs:
                return 422, {"message": "Reference already exists"}
            self.refs[body["ref"]] = body["sha"]
            return 201, {"ref": body["ref"], "object": {"sha": body["sha"]}}
        if method == "GET" and rest == "/pulls":
            head = urllib.parse.parse_qs(query)["head"][0].split(":", 1)[1]
            return 200, [{"number": p["number"], "html_url": f"https://github.com/{repo}/pull/{p['number']}"}
                         for p in self.pulls if (p["repo"], p["head"]) == (repo, head)]
        if method == "POST" and rest == "/pulls":
            if any((p["repo"], p["head"]) == (repo, body["head"]) for p in self.pulls):
                return 422, {"message": f"A pull request already exists for {body['head']}"}
            number = len(self.pulls) + 1
            self.pulls.append({"number": number, "repo": repo, **body})
            return 201, {"number": number, "html_url": f"https://github.com/{repo}/pull/{number}"}
        if method == "POST" and (i := re.fullmatch(r"/issues/(\d+)/comments", rest)):
            self.comments.append({"repo": repo, "number": int(i[1]), **body})
            return 201, {"id": len(self.comments)}
        return 404, {"message": "Not Found"}
