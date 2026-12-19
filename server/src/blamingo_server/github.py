"""Everything the server says to GitHub: app authentication and the few API calls it needs."""

import base64
import http.client
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

# Only the sealed check of a pull request linked to a task is named Blamingo, so a required check of that name can
# only ever pass on a verified pass (`docs/DECISIONS.md`, decision 213). The earlier review check of decision 198 has
# its own name.
SEALED_CHECK_NAME = "Blamingo"
REVIEW_CHECK_NAME = "Blamingo review"
# GitHub rejects an app token that claims more than 10 minutes, and its clock may be behind ours.
JWT_BACKDATE_SECONDS = 60
JWT_LIFETIME_SECONDS = 540
TOKEN_REFRESH_MARGIN_SECONDS = 300
RETRIED_STATUS = {502, 503, 504}
ATTEMPTS = 3
MAX_RETRY_AFTER_SECONDS = 60
PAGE_SIZE = 100


class GitHubError(Exception):
    def __init__(self, method: str, path: str, status: int | None, message: str):
        super().__init__(f"{method} {path}: {status or 'no response'}: {message}")
        self.status = status
        # No answer, or a gateway's answer: the request may have been carried out all the same.
        self.answer_lost = status is None or status in RETRIED_STATUS


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


class GitHub:
    def __init__(self, api_url: str, app_id: str, private_key_file: Path):
        self._api_url = api_url
        self._app_id = app_id
        self._key = serialization.load_pem_private_key(private_key_file.read_bytes(), password=None)
        self._tokens: dict[int, tuple[str, float]] = {}
        self._lock = threading.Lock()

    def app_jwt(self) -> str:
        now = int(time.time())
        claims = {"iat": now - JWT_BACKDATE_SECONDS, "exp": now + JWT_LIFETIME_SECONDS, "iss": self._app_id}
        signed = ".".join(_b64url(json.dumps(part, separators=(",", ":")).encode()) for part in ({"alg": "RS256", "typ": "JWT"}, claims))
        signature = self._key.sign(signed.encode(), padding.PKCS1v15(), hashes.SHA256())
        return f"{signed}.{_b64url(signature)}"

    def installation_token(self, installation_id: int) -> str:
        with self._lock:
            token, expires_at = self._tokens.get(installation_id, ("", 0.0))
            if time.time() < expires_at - TOKEN_REFRESH_MARGIN_SECONDS:
                return token
            return self._new_installation_token(installation_id)

    def _new_installation_token(self, installation_id: int) -> str:
        """Called with the lock held."""
        reply = self._request("POST", f"/app/installations/{installation_id}/access_tokens", self.app_jwt(), resend=True)
        expires_at = datetime.fromisoformat(reply["expires_at"].replace("Z", "+00:00")).timestamp()
        self._tokens[installation_id] = (reply["token"], expires_at)
        return reply["token"]

    def git_auth_env(self, installation_id: int) -> dict[str, str]:
        """Environment that lets `git` and `gh` in a child process act as the installation.

        The token goes in the environment, not in a clone URL, so it is never written to a `.git/config`
        and never shows in a process list.
        The token is a new one, with its whole lifetime ahead: the child runs for much longer than one API call,
        and a cached token may have only TOKEN_REFRESH_MARGIN_SECONDS left.
        """
        with self._lock:
            token = self._new_installation_token(installation_id)
        basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        return {
            "GH_TOKEN": token,
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
            "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {basic}",
        }

    def pull_request_files(self, installation_id: int, repo: str, number: int) -> list[str]:
        paths: list[str] = []
        page = 1
        while True:
            files = self._as_installation(installation_id, "GET", f"/repos/{repo}/pulls/{number}/files?per_page={PAGE_SIZE}&page={page}")
            paths += [f["filename"] for f in files]
            if len(files) < PAGE_SIZE:
                return paths
            page += 1

    def create_check_run(self, installation_id: int, repo: str, head_sha: str, external_id: str, name: str) -> int:
        """The id of the check run named `name` with this `external_id` on the commit, made now unless it is already
        there."""
        def find() -> int | None:
            query = urllib.parse.urlencode({"check_name": name, "filter": "all", "per_page": PAGE_SIZE})
            listed = self._as_installation(installation_id, "GET", f"/repos/{repo}/commits/{head_sha}/check-runs?{query}")
            return next((run["id"] for run in listed["check_runs"] if run.get("external_id") == external_id), None)

        def create() -> int:
            body = {"name": name, "head_sha": head_sha, "status": "in_progress", "external_id": external_id}
            return self._as_installation(installation_id, "POST", f"/repos/{repo}/check-runs", body, resend=False)["id"]

        return _find_or_create(find, create)

    def complete_check_run(self, installation_id: int, repo: str, check_run_id: int, conclusion: str, output: dict) -> None:
        body = {"status": "completed", "conclusion": conclusion, "output": output}
        self._as_installation(installation_id, "PATCH", f"/repos/{repo}/check-runs/{check_run_id}", body)

    def post_comment(self, installation_id: int, repo: str, number: int, body: str) -> None:
        self._as_installation(installation_id, "POST", f"/repos/{repo}/issues/{number}/comments", {"body": body}, resend=False)

    def fork_parent(self, installation_id: int, repo: str) -> str | None:
        """The full name of the repo this one was forked from, or None when it is not a fork."""
        described = self._as_installation(installation_id, "GET", f"/repos/{repo}")
        return described["parent"]["full_name"] if described["fork"] else None

    def default_branch_head(self, installation_id: int, repo: str) -> tuple[str, str]:
        """The default branch's name and the commit it points at."""
        branch = self._as_installation(installation_id, "GET", f"/repos/{repo}")["default_branch"]
        ref = self._as_installation(installation_id, "GET", f"/repos/{repo}/git/ref/heads/{branch}")
        return branch, ref["object"]["sha"]

    def blob_sha(self, installation_id: int, repo: str, path: str, commit: str) -> str | None:
        """The hash of a file's content at a commit, or None when the commit has no such file."""
        try:
            entry = self._as_installation(installation_id, "GET", f"/repos/{repo}/contents/{urllib.parse.quote(path)}?ref={commit}")
        except GitHubError as e:
            if e.status == 404:
                return None
            raise
        if not isinstance(entry, dict) or entry.get("type") != "file":
            raise GitHubError("GET", path, 200, f"{path} at {commit} is not a file")
        return entry["sha"]

    def open_pull_request(self, installation_id: int, repo: str, base: str, parent: str, branch: str,
                          files: dict[str, str], commit_message: str, title: str, body: str) -> dict:
        """One commit with `files` (path to full text) on the branch `branch` from `parent`, then a pull request into `base`.

        The caller names `parent`, so the commit sits on the commit the caller compared the files with,
        even if the base branch has moved since.
        A branch that already holds exactly this commit content, and a pull request already open from it, are used
        as they are, so calling this again after a lost answer or a crash makes nothing twice.
        Returns the pull request's `number` and `html_url`.
        """
        def call(method: str, path: str, payload: dict | None = None, resend: bool | None = None):
            return self._as_installation(installation_id, method, f"/repos/{repo}{path}", payload, resend)

        base_tree = call("GET", f"/git/commits/{parent}")["tree"]["sha"]
        entries = [{"path": path, "mode": "100644", "type": "blob", "content": text} for path, text in sorted(files.items())]
        # A tree's hash is its content, so sending it again makes the same tree.
        tree = call("POST", "/git/trees", {"base_tree": base_tree, "tree": entries}, resend=True)["sha"]

        def find_branch() -> str | None:
            try:
                commit = call("GET", f"/git/ref/heads/{branch}")["object"]["sha"]
            except GitHubError as e:
                if e.status == 404:
                    return None
                raise
            found = call("GET", f"/git/commits/{commit}")
            if found["tree"]["sha"] != tree or [p["sha"] for p in found["parents"]] != [parent]:
                raise GitHubError("GET", f"/repos/{repo}/git/ref/heads/{branch}", 200,
                                  f"the branch {branch} exists and does not hold this fix on {parent}")
            return commit

        def create_branch() -> str:
            # A commit that no branch points at is not visible, so one left behind by a lost answer does no harm.
            commit = call("POST", "/git/commits", {"message": commit_message, "tree": tree, "parents": [parent]}, resend=True)["sha"]
            call("POST", "/git/refs", {"ref": f"refs/heads/{branch}", "sha": commit}, resend=False)
            return commit

        def find_pull() -> dict | None:
            owner = repo.split("/")[0]
            pulls = call("GET", f"/pulls?head={urllib.parse.quote(f'{owner}:{branch}')}&state=all")
            return pulls[0] if pulls else None

        _find_or_create(find_branch, create_branch)
        pull = _find_or_create(find_pull, lambda: call(
            "POST", "/pulls", {"title": title, "head": branch, "base": base, "body": body}, resend=False))
        return {"number": pull["number"], "html_url": pull["html_url"]}

    def _as_installation(self, installation_id: int, method: str, path: str, body: dict | None = None, resend: bool | None = None):
        return self._request(method, path, self.installation_token(installation_id), body, resend)

    def _request(self, method: str, path: str, bearer: str, body: dict | None = None, resend: bool | None = None):
        return api_request(self._api_url, method, path, bearer, body, resend)


@dataclass(frozen=True)
class Fetched:
    """A GET's JSON answer and the ETag GitHub gave it, empty when it gave none."""
    etag: str
    answer: object


def api_request(api_url: str, method: str, path: str, bearer: str, body: dict | None = None, resend: bool | None = None):
    """One call to GitHub's API with `bearer` as the credential, and its JSON answer.

    `resend` says whether the request may be sent again when its answer is lost. GET and PATCH always may.
    A POST makes something, and GitHub may have made it before the answer was lost, so a POST is sent again
    only when the caller says a second copy does no harm. Otherwise the caller looks for what the first made
    (`_find_or_create`).
    A request GitHub refused for its rate limit (429, or 403 with a Retry-After) is sent again whatever `resend`
    says, after the wait Retry-After names, at most MAX_RETRY_AFTER_SECONDS.
    """
    return _api_call(api_url, method, path, bearer, body, resend, None).answer


def api_get_unless_unchanged(api_url: str, path: str, bearer: str, last: Fetched | None) -> Fetched:
    """A GET like `api_request`'s, sent with `last`'s ETag as If-None-Match; `last` itself when GitHub answers 304
    Not Modified. GitHub does not count a 304 against the credential's rate limit, so an answer that rarely changes
    can be asked for often. With no ETag from GitHub it is a plain GET each time."""
    if last is None or not last.etag:
        return _api_call(api_url, "GET", path, bearer, None, None, None)
    return _api_call(api_url, "GET", path, bearer, None, None, last.etag) or last


def _api_call(api_url: str, method: str, path: str, bearer: str, body: dict | None, resend: bool | None,
              if_none_match: str | None) -> Fetched | None:
    """The call of `api_request`, its answer with its ETag; None when GitHub answers 304 to `if_none_match`."""
    may_resend = method != "POST" if resend is None else resend
    headers = {
        "Authorization": f"Bearer {bearer}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "blamingo-server",
        "Content-Type": "application/json",
    }
    if if_none_match is not None:
        headers["If-None-Match"] = if_none_match
    request = urllib.request.Request(
        api_url + path, method=method, data=json.dumps(body).encode() if body is not None else None, headers=headers)
    for attempt in range(1, ATTEMPTS + 1):
        wait = attempt
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                answer = response.read()
                etag = response.headers.get("ETag") or ""
        except urllib.error.HTTPError as e:
            if e.code == 304 and if_none_match is not None:
                return None
            retry_after = _retry_after_seconds(e.headers.get("Retry-After"))
            # GitHub refused a rate-limited request, so it made nothing and even a POST may be sent again.
            rate_limited = e.code == 429 or (e.code == 403 and retry_after is not None)
            if not (rate_limited or (may_resend and e.code in RETRIED_STATUS)) or attempt == ATTEMPTS:
                raise GitHubError(method, path, e.code, e.read().decode(errors="replace")[:500]) from None
            if rate_limited and retry_after is not None:
                wait = min(retry_after, MAX_RETRY_AFTER_SECONDS)
        # OSError holds URLError, timeouts and a reset connection; HTTPException holds RemoteDisconnected and a
        # cut-off body. Each is an answer lost: the request may have been carried out.
        except (OSError, http.client.HTTPException) as e:
            if not may_resend or attempt == ATTEMPTS:
                raise GitHubError(method, path, None, f"{type(e).__name__}: {e}") from None
        else:
            try:
                return Fetched(etag, json.loads(answer or b"null"))
            except ValueError:
                # A proxy's page in place of GitHub's answer: the request may have been carried out all the same.
                if not may_resend or attempt == ATTEMPTS:
                    raise GitHubError(method, path, None, f"the answer is not JSON: {answer[:200]!r}") from None
        time.sleep(wait)
    raise AssertionError("unreachable")


def _retry_after_seconds(value: str | None) -> int | None:
    """The seconds a Retry-After header names, or None when it is not a whole number of seconds.

    GitHub sends whole seconds; an HTTP date, an empty value or a negative number counts as no header (#437).
    """
    if value is None or not re.fullmatch(r"[0-9]+", value.strip()):
        return None
    return int(value)


def _find_or_create[T](find: Callable[[], T | None], create: Callable[[], T]) -> T:
    """Makes a thing on GitHub at most once: `find` looks for it by a name only this caller uses, before every `create`.

    `create` sends its request once. When the answer is lost, GitHub may or may not have made the thing,
    and the next `find` tells which.
    """
    for attempt in range(1, ATTEMPTS + 1):
        found = find()
        if found is not None:
            return found
        try:
            return create()
        except GitHubError as e:
            if not e.answer_lost or attempt == ATTEMPTS:
                raise
        time.sleep(attempt)
    raise AssertionError("unreachable")
