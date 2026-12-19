"""End-to-end tests: the real server process on localhost, a fake GitHub API beside it, a stub in place of the engine."""

import copy
import fcntl
import hashlib
import hmac
import html
import json
import logging
import os
import random
import re
import select
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fake_github import BASE_COMMIT, BASE_TREE, FakeGitHub

from blamingo_server import config, render, result, setups, webhook
from blamingo_server.engine import MIN_HELD_OUT_TASKS
from blamingo_server.github import GitHub, GitHubError
from blamingo_server.listener import MAX_CONNECTIONS, REQUEST_DEADLINE_SECONDS, make_server
from blamingo_server.states import JobKind, JobState
from blamingo_server.store import Store
from blamingo_server.worker import Worker

TESTS = Path(__file__).parent
SERVER_DIR = TESTS.parent
APP_ID = "29310"
SECRET = b"test-webhook-secret"
HELLO, SPACE = "Codertocat/Hello-World", "Codertocat/Space"
INSTALLATION = 957387
WAIT_SECONDS = 15
PORT_CLAIMS = Path(tempfile.gettempdir()) / "blamingo-server-test-ports"
# The commit the stub engine's fix.json says the fix was made at. It is older than the fake's default branch head, BASE_COMMIT.
FIX_BASE = "0d1a26e67d8f5eaf1f6ba5c57fc3c7d91ac0fd1c"
FIX_FILES = [{"path": "AGENTS.md", "content": "Run `make seed` before the ledger tests.\n"},
             {"path": "docs/agents/ledger.md", "content": "Seed the ledger first.\n"}]
# A patch as `git diff` writes it: one new file and one changed file, each with its file mode stated.
FIX_PATCH = """diff --git a/AGENTS.md b/AGENTS.md
new file mode 100644
index 0000000..8a1c2f0
--- /dev/null
+++ b/AGENTS.md
@@ -0,0 +1 @@
+Run `make seed` before the ledger tests.
diff --git a/docs/agents/ledger.md b/docs/agents/ledger.md
index 3b18e51..9f4d2aa 100644
--- a/docs/agents/ledger.md
+++ b/docs/agents/ledger.md
@@ -0,0 +1 @@
+Seed the ledger first.
"""


def fixture(name: str) -> dict:
    return json.loads((TESTS / "fixtures" / f"{name}.json").read_text())


def updated_at(pull_request: dict, second: int) -> dict:
    """A `pull_request` payload as GitHub sends it for a later event: its `updated_at` moves, so the body is new and
    is not refused as a replay."""
    later = copy.deepcopy(pull_request)
    later["pull_request"]["updated_at"] = f"2026-12-03T00:{second // 60:02d}:{second % 60:02d}Z"
    return later


def measurement(passed: int, total: int) -> dict:
    return {"kind": "Measured", "passed": passed, "total": total}


def too_few_tasks(passed: int, total: int) -> dict:
    return {"kind": "TooFewTasks", "passed": passed, "total": total, "needed": 5}


def stat(value) -> dict:
    return {"kind": "Measured", "value": value}


def score(passed: int, total: int) -> dict:
    return {"passed": stat(passed), "total": stat(total)}


def example_result() -> dict:
    """Test data in the shape of the engine's result file. None of these numbers is a result of Blamingo."""
    return {
        "mine": {"scanned": stat(40), "kept": stat(12), "heldOut": stat(8)},
        "outcomes": ["Pass", "Fail", "Fail", "Pass"],
        "costPerTask": {"before": stat(0.5), "after": {"kind": "Pending"}},
        "clusters": [
            {"area": "payments/ledger", "failures": stat(2),
             "cause": {"kind": "Named", "text": "The ledger tests need `make seed` first.", "short": ["Unwritten step", "make seed"]}},
            {"area": "other", "failures": {"kind": "Pending"}, "cause": {"kind": "Unnamed"}},
        ],
        "fix": {"number": {"kind": "Pending"}, "files": [{"path": "AGENTS.md", "added": ["Run `make seed` before the ledger tests."]}]},
        "prove": {"heldOut": {"before": score(3, 8), "after": score(7, 8)},
                  "area": {"name": "payments/ledger", "before": score(2, 7), "after": score(6, 7)}},
        "trustMap": [
            {"area": "payments/ledger", "measurements": {"BeforeFix": measurement(2, 7), "AfterFix": measurement(6, 7)}},
            {"area": "docs", "measurements": {"BeforeFix": too_few_tasks(1, 1), "AfterFix": too_few_tasks(1, 1)}},
        ],
        "prCheck": {"area": "payments/ledger", "before": {"kind": "Pending"}, "after": {"kind": "Pending"}},
        "indexRows": [],
        "causeLibrary": {"causes": {"kind": "Pending"}, "repositories": {"kind": "Pending"}},
    }


def claimed_port() -> tuple[int, object]:
    """A localhost port for one harness's server, and the open lock file that claims it until it is closed.

    The tests run in parallel processes (`-n`). A port drawn with bind(0) and released is free again before the server
    binds it, so another test's server or fake GitHub, which bind port 0, could take it in between, and a test could
    then talk to another test's server. A port below the kernel's ephemeral range is never handed out by bind(0), and
    the lock file keeps every other harness on this machine off it, also while a test restarts its server."""
    try:
        low = int(Path("/proc/sys/net/ipv4/ip_local_port_range").read_text().split()[0])
    except (OSError, ValueError, IndexError):
        low = 32768
    PORT_CLAIMS.mkdir(exist_ok=True)
    while True:
        port = random.randrange(10000, low)
        claim = open(PORT_CLAIMS / f"{port}.lock", "w")
        try:
            fcntl.flock(claim, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", port))
            return port, claim
        except OSError:
            claim.close()


class Harness:
    def __init__(self, tmp: Path):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.key_file = tmp / "secrets" / "app.pem"
        self.key_file.parent.mkdir()
        self.key_file.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        secret_file = tmp / "secrets" / "webhook-secret"
        secret_file.write_bytes(SECRET + b"\n")
        self.github = FakeGitHub(APP_ID, key.public_key())
        self.runs = tmp / "runs"
        self.state = tmp / "state"
        self.engine_log = tmp / "engine-calls.jsonl"
        self.hold = tmp / "hold-validate"
        self.run_set_hold = tmp / "hold-validate.run-set"
        self.script_file = tmp / "stub-script.json"
        self.script()
        self.engine_dir = engine_dir = tmp / "engine"
        (engine_dir / "repos").mkdir(parents=True)
        (engine_dir / "repos" / "Codertocat__Hello-World.toml").write_text('attempt_timeout_seconds = 1200\n\n[[gate]]\nname = "lint"\n')
        self.agent_config()
        self.setups_dir = tmp / "setups"
        self.port, self.port_claim = claimed_port()
        self.env = {
            **os.environ,
            "BLAMINGO_APP_ID": APP_ID,
            "BLAMINGO_PRIVATE_KEY_FILE": str(self.key_file),
            "BLAMINGO_WEBHOOK_SECRET_FILE": str(secret_file),
            "BLAMINGO_SERVER_PORT": str(self.port),
            "BLAMINGO_SERVER_STATE": str(self.state),
            "BLAMINGO_RUNS": str(self.runs),
            "BLAMINGO_GITHUB_API": self.github.url,
            "BLAMINGO_ENGINE_DIR": str(engine_dir),
            "BLAMINGO_SETUPS_DIR": str(self.setups_dir),
            "BLAMINGO_ENGINE_COMMAND": f"{sys.executable} {TESTS / 'stub_engine.py'}",
            "STUB_ENGINE_LOG": str(self.engine_log),
            "STUB_ENGINE_HOLD": str(self.hold),
            "STUB_ENGINE_SCRIPT": str(self.script_file),
            "BLAMINGO_PROVIDER": "AnthropicApi",
        }
        self.env.pop("BLAMINGO_DIAGNOSE_MAX_COST_USD", None)
        self.process: subprocess.Popen | None = None

    def script(self, **changes) -> None:
        """How the stub engine's commands end. Unless a test says otherwise, gap writes a fix, its pilot passes and the
        proof accepts it."""
        self.script_file.write_text(json.dumps({
            "mine": {"merged_prs": 103, "by_state": {"Candidate": 60, "Rejected(NoTestChange)": 43}},
            "split": {"working": 20, "held_out": 20}, "fix_patch": FIX_PATCH, "gap_patch": FIX_PATCH, "working_runs": ["Completed"],
            "cluster_ends": ["Completed"], "fix_ends": ["Written"], "heldout_runs": ["Completed"], "pilot_runs": ["Completed"],
            "prove_runs": ["Completed"],
            # With 20 held-out tasks, a proof of 3 rounds is 120 attempts to run, $2.40 at $0.02.
            "plan": {"power": 0.85, "cost_usd_mean": 0.02},
            "verdict": "Accepted", "reason": "PassRateHigherCostNotHigher", "power": 0.85, "result": example_result(),
            "fix": {"base_commit": FIX_BASE, "files": FIX_FILES}} | changes))

    def agent_config(self, model: str = "claude-opus-5-5", max_turns: int = 30) -> None:
        """The engine's agent config, where the model, the effort and two of the limits of an agent attempt come from."""
        (self.engine_dir / "agents").mkdir(parents=True, exist_ok=True)
        (self.engine_dir / "agents" / "claude-code.toml").write_text(
            f'model = "{model}"\neffort = "medium"\nmax_turns = {max_turns}\nmax_budget_usd = 1.00\n')

    def start(self, budget: str | None = None) -> None:
        if budget:
            self.env["BLAMINGO_DIAGNOSE_MAX_COST_USD"] = budget
        self.process = subprocess.Popen([Path(sys.executable).parent / "blamingo-server", "serve"], env=self.env)
        wait_for(self._healthy, "the server to answer /healthz")

    def cli(self, *args: str) -> subprocess.CompletedProcess:
        """A second `blamingo-server` command beside the running server, with the same settings."""
        return subprocess.run([Path(sys.executable).parent / "blamingo-server", *args], env=self.env, capture_output=True, text=True)

    def _healthy(self) -> bool:
        assert self.process.poll() is None, "the server process ended"
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/healthz", timeout=1) as response:
                return response.status == 200
        except OSError:
            return False

    def health(self) -> tuple[int, dict]:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/healthz", timeout=5) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def stop(self, signum: int = signal.SIGTERM) -> None:
        if self.process and self.process.poll() is None:
            self.process.send_signal(signum)
            self.process.wait(WAIT_SECONDS)
        self.process = None

    def deliver(self, event: str, payload: dict, delivery_id: str | None = None, secret: bytes = SECRET, timeout: float = 5) -> tuple[int, dict]:
        body = json.dumps(payload).encode()
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}/webhook", data=body, method="POST", headers={
            "Content-Type": "application/json",
            "X-GitHub-Event": event,
            "X-GitHub-Delivery": delivery_id or str(uuid.uuid4()),
            "X-Hub-Signature-256": "sha256=" + hmac.new(secret, body, hashlib.sha256).hexdigest(),
        })
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def store(self) -> Store:
        return Store(self.state / "server.sqlite3")

    def job(self, kind: JobKind, repo: str):
        return next((j for j in self.store().jobs(repo=repo) if j.kind is kind), None)

    def wait_for_state(self, kind: JobKind, repo: str, state: JobState):
        def reached():
            job = self.job(kind, repo)
            return job if job and job.state is state else None
        return wait_for(reached, f"the {kind} job of {repo} to be {state} (jobs: {self.store().jobs()})")

    def steps(self, job_id: int) -> list[tuple[str, int, str]]:
        return [(s["name"], s["attempt"], s["state"]) for s in self.store().steps(job_id)]

    def engine_calls(self) -> list[dict]:
        return [json.loads(line) for line in self.engine_log.read_text().splitlines()] if self.engine_log.exists() else []

    def caps(self, command: str) -> list[str]:
        """The `--max-cost` of each call of one engine command that got one, in order."""
        return [c["args"][c["args"].index("--max-cost") + 1] for c in self.engine_calls()
                if c["args"][0] == command and "--max-cost" in c["args"]]


def rows(text: str) -> list[str]:
    """The rows of the HTML tables in a rendered text, each as `| cell | cell |` with the character references read."""
    return ["| " + " | ".join(html.unescape(cell) for cell in re.findall(r"<t[dh]>(.*?)</t[dh]>", line)) + " |"
            for line in text.splitlines() if line.startswith("<tr>")]


def wait_for(condition, what: str):
    deadline = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < deadline:
        if value := condition():
            return value
        time.sleep(0.05)
    raise AssertionError(f"timed out waiting for {what}")


def test_bad_signature_is_rejected_and_nothing_is_recorded(harness):
    harness.start()
    status, reply = harness.deliver("installation", fixture("installation.created"), secret=b"not the secret")
    assert (status, reply) == (401, {"error": "bad signature"})
    assert harness.store().deliveries() == []
    assert harness.store().jobs() == []


def signed_head(port: int, body: bytes, stated_length: int | str | None = None, without: tuple[str, ...] = (), more: str = "") -> bytes:
    """The request line and headers of a signed ping, as bytes for a plain socket."""
    headers = {
        "Host": f"127.0.0.1:{port}",
        "Content-Type": "application/json",
        "X-GitHub-Event": "ping",
        "X-GitHub-Delivery": str(uuid.uuid4()),
        "X-Hub-Signature-256": "sha256=" + hmac.new(SECRET, body, hashlib.sha256).hexdigest(),
        "Content-Length": str(len(body) if stated_length is None else stated_length),
    }
    lines = [f"{name}: {value}" for name, value in headers.items() if name not in without]
    return ("POST /webhook HTTP/1.1\r\n" + "\r\n".join(lines) + "\r\n" + more + "\r\n").encode()


def status_of(reply: bytes) -> int:
    return int(reply.split(b" ", 2)[1])


def answer_to(port: int, sent: bytes, half_close: bool = False) -> int:
    """Sends the bytes and nothing more, and returns the status the server answers with while the request is still open."""
    with socket.create_connection(("127.0.0.1", port), timeout=3) as connection:
        connection.sendall(sent)
        if half_close:
            connection.shutdown(socket.SHUT_WR)
        return status_of(connection.recv(4096))


PING = json.dumps(fixture("ping")).encode()


@pytest.mark.parametrize(("sent", "status"), [
    # In each of these the body is announced and never sent, so an answer means the server did not wait for it.
    (lambda port: signed_head(port, PING, stated_length=2 * 1024 * 1024), 413),
    (lambda port: signed_head(port, PING, stated_length="9" * 5000), 413),
    (lambda port: signed_head(port, PING, without=("X-Hub-Signature-256",)), 401),
    (lambda port: signed_head(port, PING, without=("X-GitHub-Event",)), 400),
    (lambda port: signed_head(port, PING, without=("Content-Length",), more="Transfer-Encoding: chunked\r\n"), 411),
    (lambda port: signed_head(port, PING).replace(b"POST /webhook", b"POST /other"), 404),
    (lambda port: signed_head(port, PING).replace(b"POST /webhook", b"GET /webhook"), 405),
    # Headers that never end.
    (lambda port: b"POST /webhook HTTP/1.1\r\n" + (b"X-Filler: " + b"a" * 1000 + b"\r\n") * 10, 431),
], ids=["2 MB body", "length of 5000 digits", "no signature header", "no event header", "chunked", "other path", "GET /webhook",
        "10 KB of headers"])
def test_a_request_that_cannot_be_a_delivery_is_refused_before_its_body_is_read(harness, sent, status):
    harness.start()
    assert answer_to(harness.port, sent(harness.port)) == status
    assert harness.store().deliveries() == []


def test_a_body_that_is_not_as_long_as_it_says_is_not_taken_as_a_delivery(harness):
    harness.start()
    # Shorter than stated, and the sender is done: refused. Longer than stated: only the stated bytes are signed and read.
    assert answer_to(harness.port, signed_head(harness.port, PING, stated_length=len(PING) + 10) + PING, half_close=True) == 400
    assert answer_to(harness.port, signed_head(harness.port, PING, stated_length=len(PING) - 10) + PING) == 401
    assert answer_to(harness.port, signed_head(harness.port, PING) + PING + b"x" * 100_000) == 200
    assert [d["event"] for d in harness.store().deliveries()] == ["ping"]


def test_slow_senders_are_cut_off_at_one_deadline_for_the_request_and_a_delivery_waits_its_turn(harness):
    harness.start()
    started = time.monotonic()
    slow = [socket.create_connection(("127.0.0.1", harness.port)) for _ in range(MAX_CONNECTIONS)]
    for connection in slow:
        connection.sendall(signed_head(harness.port, PING))
    # Every handler is taken, so a real delivery waits and is answered when the first slow sender is cut off.
    ping = {}

    def deliver_ping() -> None:
        ping["answer"] = harness.deliver("ping", fixture("ping"), timeout=REQUEST_DEADLINE_SECONDS + 5)
        ping["at"] = time.monotonic() - started

    delivering = threading.Thread(target=deliver_ping)
    delivering.start()
    answers: dict[socket.socket, tuple[int, float]] = {}
    # One byte a second stays inside any limit on a single read. Only a limit on the whole request ends it.
    while len(answers) < len(slow) and time.monotonic() - started < REQUEST_DEADLINE_SECONDS + 5:
        waiting = [c for c in slow if c not in answers]
        answered, _, _ = select.select(waiting, [], [], 1)
        for connection in answered:
            answers[connection] = (status_of(connection.recv(4096)), time.monotonic() - started)
        if not answered:
            for connection in waiting:
                connection.sendall(b" ")
    delivering.join()
    for connection in slow:
        connection.close()
    assert [status for status, _ in answers.values()] == [408] * MAX_CONNECTIONS
    assert all(REQUEST_DEADLINE_SECONDS - 1 < at < REQUEST_DEADLINE_SECONDS + 3 for _, at in answers.values())
    assert ping["answer"] == (200, {"result": "Pong"}) and ping["at"] > REQUEST_DEADLINE_SECONDS - 1


def test_ping_is_answered_and_a_repeated_delivery_is_ignored(harness):
    harness.start()
    assert harness.deliver("ping", fixture("ping"), "ping-1") == (200, {"result": "Pong"})
    # "Redeliver" in the app's settings sends the same delivery id again (server/REGISTER.md, step 7).
    assert harness.deliver("ping", fixture("ping"), "ping-1") == (200, {"result": "Duplicate"})
    assert harness.deliver("installation", fixture("installation.created"), "delivery-1") == (202, {"result": "Accepted"})
    assert harness.deliver("installation", fixture("installation.created"), "delivery-1") == (200, {"result": "Duplicate"})
    assert [(j.kind, j.repo) for j in harness.store().jobs()] == [(JobKind.DIAGNOSE, HELLO)]


def test_a_signed_body_replayed_with_a_new_delivery_id_is_refused(harness):
    harness.start()
    assert harness.deliver("pull_request", fixture("pull_request.opened"), "opened-1") == (202, {"result": "Accepted"})
    # The signature covers the body and not X-GitHub-Delivery, so a captured delivery can be sent again under a new id.
    assert harness.deliver("pull_request", fixture("pull_request.opened"), "opened-2") == (409, {"result": "ReplayedBody"})
    # Under another event name too, since the event header is not signed either.
    assert harness.deliver("installation", fixture("pull_request.opened"), "opened-3") == (409, {"result": "ReplayedBody"})
    # GitHub's own "Redeliver" keeps the delivery id, and is Duplicate as before.
    assert harness.deliver("pull_request", fixture("pull_request.opened"), "opened-1") == (200, {"result": "Duplicate"})
    assert harness.deliver("installation", fixture("installation.created"), "created-1") == (202, {"result": "Accepted"})
    assert harness.deliver("installation", fixture("installation.created"), "created-2") == (409, {"result": "ReplayedBody"})
    # These payloads hold nothing that changes from one event to the next, so the same body comes again when a repo is
    # added, removed and added again, or a check is re-run twice; each is taken as before.
    for delivery in ("1", "2"):
        assert harness.deliver("installation_repositories", fixture("installation_repositories.added"), f"added-{delivery}")[0] == 202
        assert harness.deliver("installation_repositories", fixture("installation_repositories.removed"), f"removed-{delivery}")[0] == 202
        assert harness.deliver("check_run", fixture("check_run.rerequested"), f"rerun-{delivery}") == (202, {"result": "Accepted"})
    assert sorted(d["id"] for d in harness.store().deliveries()) == sorted([
        "opened-1", "created-1", "added-1", "removed-1", "rerun-1", "added-2", "removed-2", "rerun-2"])
    # The opened pull request's Check job and one for each re-run; none for the replays.
    assert [j.kind for j in harness.store().jobs(repo=HELLO)].count(JobKind.CHECK) == 3


def test_a_database_from_before_body_hashes_keeps_its_deliveries(tmp_path):
    path = tmp_path / "server.sqlite3"
    old = sqlite3.connect(path)
    old.execute("CREATE TABLE deliveries (id TEXT PRIMARY KEY, event TEXT NOT NULL, action TEXT NOT NULL, "
                "outcome TEXT NOT NULL, received_at TEXT NOT NULL)")
    old.execute("INSERT INTO deliveries VALUES ('old-1', 'ping', '', 'Pong', '2026-12-01T00:00:00+00:00')")
    old.commit()
    old.close()
    store = Store(path)
    assert [(d["id"], d["body_sha256"]) for d in store.deliveries()] == [("old-1", None)]
    assert store.delivery_seen("old-1")


def test_a_signed_delivery_that_is_not_utf8_leaves_no_byte_of_its_body_in_the_log(harness, caplog):
    caplog.set_level(logging.DEBUG)
    settings = config.load(harness.env)
    server = make_server(settings, Store(settings.database), lambda: settings.workers)
    serving = threading.Thread(target=server.handle_request)
    serving.start()
    body = b'{"zen": "marker-before \xff\xfe\x80 marker-after", "hook_id": 1}'
    try:
        assert answer_to(harness.port, signed_head(harness.port, body) + body) == 400
    finally:
        serving.join()
        server.server_close()
    lines = [r.getMessage() for r in caplog.records if r.name == "blamingo_server.listener"]
    assert len(lines) == 1 and re.fullmatch(r"delivery \S+ \(ping\) does not have the documented shape: UnicodeDecodeError", lines[0]), lines
    for piece in (b"marker", b"zen", b"hook_id", b"\xff", rb"\xff", b"0xff", b"0x80"):
        assert piece not in caplog.text.encode("utf-8", "backslashreplace"), piece


@pytest.mark.parametrize("header", ["X-GitHub-Delivery", "X-GitHub-Event"])
@pytest.mark.parametrize("value", [b"x\nforged log line", b"forged" * 600, b"forged-\xe9\xff\xc3\xa9"],
                         ids=["newline", "3600 bytes", "not ASCII"])
def test_a_header_value_not_in_githubs_form_leaves_none_of_itself_in_the_log(harness, caplog, header, value):
    caplog.set_level(logging.DEBUG)
    settings = config.load(harness.env)
    server = make_server(settings, Store(settings.database), lambda: settings.workers)
    serving = threading.Thread(target=lambda: [server.handle_request() for _ in range(2)])
    serving.start()
    not_utf8 = b'{"zen": "\xff", "hook_id": 1}'
    delivery_id = str(uuid.uuid4())

    def sent(body: bytes) -> bytes:
        head = signed_head(harness.port, body, without=("X-GitHub-Delivery", "X-GitHub-Event"))[:-2]
        given = {"X-GitHub-Delivery": delivery_id.encode(), "X-GitHub-Event": b"ping", header: value}
        return head + b"".join(name.encode() + b": " + given[name] + b"\r\n" for name in given) + b"\r\n" + body

    try:
        # A delivery that is answered, and one whose body is not JSON: each has a log line of its own.
        assert answer_to(harness.port, sent(PING)) == 200
        assert answer_to(harness.port, sent(not_utf8)) == 400
    finally:
        serving.join()
        server.server_close()
    lines = [r.getMessage() for r in caplog.records if r.name == "blamingo_server.listener"]
    shown_id = "<not a GitHub delivery id>" if header == "X-GitHub-Delivery" else delivery_id
    shown_event = "<not a GitHub event name>" if header == "X-GitHub-Event" else "ping"
    assert lines == [
        f"delivery {shown_id} {shown_event} from 127.0.0.1: {'Pong' if shown_event == 'ping' else 'Ignored'}",
        f"delivery {shown_id} ({shown_event}) does not have the documented shape: UnicodeDecodeError",
    ]
    assert b"forged" not in caplog.text.encode("utf-8", "backslashreplace")


@pytest.mark.parametrize("event", ["ping", "installation", "installation_repositories", "pull_request", "check_run",
                                   "check_suite", "branch_protection_configuration"])
def test_a_delivery_id_and_event_in_githubs_form_are_logged_as_sent(harness, caplog, event):
    caplog.set_level(logging.INFO, logger="blamingo_server.listener")
    settings = config.load(harness.env)
    server = make_server(settings, Store(settings.database), lambda: settings.workers)
    serving = threading.Thread(target=server.handle_request)
    serving.start()
    try:
        assert harness.deliver(event, fixture("ping"), "72d3162e-cc78-11e3-81ab-4c9367dc0958")[0] == 200
    finally:
        serving.join()
        server.server_close()
    lines = [r.getMessage() for r in caplog.records if r.name == "blamingo_server.listener"]
    assert lines == [f"delivery 72d3162e-cc78-11e3-81ab-4c9367dc0958 {event} from 127.0.0.1: "
                     f"{'Pong' if event == 'ping' else 'Ignored'}"]


def result_without_after_values() -> dict:
    measured = example_result()
    for row in measured["trustMap"]:
        row["measurements"]["AfterFix"] = {"kind": "Pending"}
    return measured


def test_an_install_waits_for_a_budget_and_a_repo_config_and_only_mine_gets_the_token(harness):
    harness.start()
    harness.deliver("installation", fixture("installation.created"))
    harness.deliver("installation_repositories", fixture("installation_repositories.added"))
    job = harness.wait_for_state(JobKind.DIAGNOSE, HELLO, JobState.WAITING_FOR_BUDGET)
    assert harness.steps(job.id) == [("Mine", 1, "Succeeded"), ("Validate", 1, "Succeeded"), ("Split", 1, "Succeeded")]
    # The engine has no config for the second repo, so its job starts no engine command.
    waiting = harness.wait_for_state(JobKind.DIAGNOSE, SPACE, JobState.WAITING_FOR_REPO_CONFIG)
    assert harness.steps(waiting.id) == []
    not_yet = harness.cli("resume", str(waiting.id))
    assert (not_yet.returncode, not_yet.stderr) == (1, f"job {waiting.id} stays WaitingForRepoConfig: the engine has no config for {SPACE}\n")

    harness.stop()
    harness.start(budget="10")
    job = harness.wait_for_state(JobKind.DIAGNOSE, HELLO, JobState.SUCCEEDED)
    assert [e["transition"] for e in harness.store().events(job.id)] == ["start", "wait_for_budget", "resume_waiting", "start", "succeed"]
    assert harness.job(JobKind.DIAGNOSE, SPACE).state is JobState.WAITING_FOR_REPO_CONFIG
    calls = harness.engine_calls()
    run_dir = str(harness.runs / "Codertocat__Hello-World" / f"job-{job.id}-try-1")
    assert calls[0]["args"][:5] == ["mine", "--repo", HELLO, "--since", job.data["since"]]
    assert [c["args"] for c in calls[1:3]] == [["validate", "--run", run_dir], ["split", "--run", run_dir]]
    # Only Mine talks to GitHub, so only Mine gets the installation's token.
    assert calls[0]["gh_token"] in harness.github.tokens and calls[0]["git_header"].startswith("AUTHORIZATION: basic ")
    assert all(c["gh_token"] is None and c["git_header"] is None for c in calls[1:])


def test_pull_request_gets_a_neutral_check_run(harness):
    harness.github.pull_request_files[(HELLO, 2)] = ["src/payments/ledger/post.py", "src/payments/ledger/sum.py", "tools/release.py"]
    harness.github.pull_request_files[(SPACE, 2)] = ["README.md"]
    harness.start(budget="10")
    harness.deliver("installation", fixture("installation.created"))
    harness.wait_for_state(JobKind.DIAGNOSE, HELLO, JobState.SUCCEEDED)
    tokens_before = harness.github.token_requests

    opened = fixture("pull_request.opened")
    assert harness.deliver("pull_request", opened) == (202, {"result": "Accepted"})
    job = harness.wait_for_state(JobKind.CHECK, HELLO, JobState.SUCCEEDED)
    assert harness.steps(job.id) == [("CreateCheckRun", 1, "Succeeded"), ("ListChangedFiles", 1, "Succeeded"), ("CompleteCheckRun", 1, "Succeeded")]
    check = harness.github.check_runs[job.data["check_run_id"]]
    # Not "Blamingo", which is only ever the sealed check, so a required check of that name is never this one.
    assert (check["repo"], check["name"], check["head_sha"]) == (HELLO, "Blamingo review", opened["pull_request"]["head"]["sha"])
    assert (check["status"], check["conclusion"]) == ("completed", "neutral")
    assert check["output"]["title"] == "2 areas of the code touched"
    summary = check["output"]["summary"]
    assert "| <code>payments/ledger</code> | 2 | 28% (2 of 7) | 85% (6 of 7) |" in rows(summary)
    assert "| <code>tools</code> | 1 | - | - |" in rows(summary)
    assert "## This change\nNot judged." in summary and render.NO_SETUPS in summary and render.LOCKED in summary

    unmeasured = fixture("pull_request.synchronize")
    unmeasured["repository"]["full_name"] = SPACE
    harness.deliver("pull_request", unmeasured)
    job = harness.wait_for_state(JobKind.CHECK, SPACE, JobState.SUCCEEDED)
    summary = harness.github.check_runs[job.data["check_run_id"]]["output"]["summary"]
    assert "Blamingo has not measured this repo yet" in summary
    assert rows(summary) == ["| Area | Files changed |", "| <code>(top level)</code> | 1 |"]

    # GitHub's answer to the list of changed files is lost three times, so the job fails after its check run exists.
    broken = fixture("pull_request.reopened")
    broken["repository"]["full_name"] = "Codertocat/Broken"
    harness.github.answers_to_lose = {("GET", "&page=1"): 3}
    harness.deliver("pull_request", broken)
    job = harness.wait_for_state(JobKind.CHECK, "Codertocat/Broken", JobState.FAILED)
    assert harness.store().steps(job.id)[-1]["name"] == "ListChangedFiles"
    # The job is marked Failed before its check run is closed, so the test waits for the close.
    check = harness.github.check_runs[job.data["check_run_id"]]
    wait_for(lambda: check.get("status") == "completed", "the failed job's check run to be closed")
    assert (check["status"], check["conclusion"], check["output"]["title"]) == ("completed", "neutral", "Check did not finish")
    # The three pull requests belong to one installation, and its token is fetched once for them and reused.
    assert harness.github.token_requests - tokens_before <= 1


SETUPS_FILE = """run = "Codertocat__Hello-World/stored"
source = "experiments/example/README.md"

[[setup]]
label = "plain"
name = "As the repo is"
"""
SECOND_SETUP = """
[[setup]]
label = "with-rules"
name = "With the rules file"
"""


def test_a_pull_request_gets_the_repos_two_setups_side_by_side_as_compare_prints_them(harness):
    """Test data, none of it a result: the stub prints these figures for the two labels."""
    harness.setups_dir.mkdir()
    (harness.setups_dir / "Codertocat__Hello-World.toml").write_text(SETUPS_FILE + SECOND_SETUP)
    (harness.runs / "Codertocat__Hello-World" / "stored").mkdir(parents=True)
    harness.script(setups={"plain": {"passed": 4, "graded": 10, "cost": 0.25}, "with-rules": {"passed": 7, "graded": 10, "cost": 0.5,
                                                                                            "unknown_cost": 2},
                           "matched_tasks": 10, "gap": 3, "p": 0.03, "cost_higher": 8, "cost_lower": 2})
    harness.github.pull_request_files[(HELLO, 2)] = ["src/payments/ledger/post.py"]
    harness.start()
    harness.deliver("pull_request", fixture("pull_request.opened"))
    job = harness.wait_for_state(JobKind.CHECK, HELLO, JobState.SUCCEEDED)
    assert [s[0] for s in harness.steps(job.id)] == ["CreateCheckRun", "ListChangedFiles", "CompareSetups", "CompleteCheckRun"]
    assert [c["args"] for c in harness.engine_calls()] == [["compare", "--run", str(harness.runs / "Codertocat__Hello-World" / "stored"),
                                                            "--arm", "plain", "--arm", "with-rules", "--outcome", "Tests", "--json"]]
    output = harness.github.check_runs[job.data["check_run_id"]]["output"]
    assert output["title"] == "2 agent setups compared on 10 past pull requests"
    table, text = rows(output["summary"]), html.unescape(output["summary"])
    assert "| As the repo is <code>plain</code> | claude-sonnet-5-5 at medium effort, Claude Code 2.1.326 | 4 of 10 | $0.25 |" in table
    assert ("| With the rules file <code>with-rules</code> | claude-sonnet-5-5 at medium effort, Claude Code 2.1.326 | 7 of 10 | "
            "at least $0.45; 2 of 10 attempts of unknown cost |") in table
    assert ("<code>with-rules</code> against <code>plain</code>: 3 more attempts passed (permutation test over the tasks, p = 0.0300). "
            "On these tasks that gap is larger than chance alone gives, at p of 0.05 or less.") in text
    assert "task files sha256 <code>abababababababab</code>, written up in <code>experiments/example/README.md</code>" in text

    # One setup is a level with nothing beside it, so the file is refused and the check says it did not finish.
    (harness.setups_dir / "Codertocat__Hello-World.toml").write_text(SETUPS_FILE)
    harness.deliver("pull_request", fixture("pull_request.synchronize"))
    failed = wait_for(lambda: next((j for j in harness.store().jobs(repo=HELLO) if j.state is JobState.FAILED), None), "the second check to fail")
    assert harness.store().steps(failed.id)[-1]["name"] == "CompareSetups"
    assert "two [[setup]] tables are needed" in harness.store().steps(failed.id)[-1]["detail"]
    # The job is Failed before its check run is closed, so the test waits for the close.
    closed = wait_for(lambda: harness.github.check_runs[failed.data["check_run_id"]].get("output"), "the check run to be closed")
    assert closed["title"] == "Check did not finish"


def test_every_committed_setups_file_loads_and_names_a_write_up_in_the_repo():
    files = sorted((SERVER_DIR / "setups").glob("*.toml"))
    assert files
    for file in files:
        comparison = setups.load(file)
        assert (SERVER_DIR.parent / comparison.source).is_file(), comparison.source


@pytest.mark.parametrize(("signum", "state_while_down"), [(signal.SIGKILL, JobState.RUNNING), (signal.SIGTERM, JobState.QUEUED)])
def test_a_server_stopped_in_the_middle_of_a_step_resumes_the_job(harness, signum, state_while_down):
    # The real `validate` kills its containers and removes its images before it ends at SIGTERM; the stub takes 2 seconds.
    harness.script(validate_stop_seconds=2)
    harness.hold.touch()
    harness.start(budget="10")
    harness.deliver("installation", fixture("installation.created"))
    job = wait_for(lambda: harness.job(JobKind.DIAGNOSE, HELLO), "the job")
    wait_for(lambda: ("Validate", 1, "Running") in harness.steps(job.id), "Validate to be running")
    wait_for(lambda: harness.engine_calls()[-1]["args"][0] == "validate", "the engine's validate command to start")
    validate_pid = harness.engine_calls()[-1]["pid"]
    stopped_cleanly = Path(f"{harness.engine_log}.validate-stopped")

    harness.stop(signum)
    assert harness.job(JobKind.DIAGNOSE, HELLO).state is state_while_down
    if signum == signal.SIGTERM:
        # The server sent SIGTERM and waited for the command to end, and did not kill it at once.
        assert stopped_cleanly.exists()
    wait_for(lambda: not Path(f"/proc/{validate_pid}").exists(), "the engine command of the stopped server to end")
    wait_for(stopped_cleanly.exists, "the engine command to end at SIGTERM, which setpriv sends when the server is killed")

    harness.hold.unlink()
    harness.start(budget="10")
    job = harness.wait_for_state(JobKind.DIAGNOSE, HELLO, JobState.SUCCEEDED)
    assert harness.steps(job.id)[:6] == [
        ("Mine", 1, "Succeeded"), ("Validate", 1, "Interrupted"), ("Validate", 2, "Succeeded"),
        ("Split", 1, "Succeeded"), ("RunWorkingSet", 1, "Succeeded"), ("Report", 1, "Succeeded")]
    assert [e["transition"] for e in harness.store().events(job.id)] == ["start", "requeue_interrupted", "start", "succeed"]
    assert [c["args"][0] for c in harness.engine_calls()] == [
        "mine", "validate", "validate", "split", "run-set", "report", "gate", "gap", "prove", "pilot-room", "run-set", "compare",
        "prove", "result"]


def test_a_database_error_outside_a_job_ends_the_server_and_its_running_job_goes_on_after_the_restart(harness, capfd):
    harness.hold.touch()
    harness.start()
    assert harness.health() == (200, {"status": "ok", "workers_alive": 2, "workers": 2})
    harness.deliver("installation", fixture("installation.created"))
    job = wait_for(lambda: harness.job(JobKind.DIAGNOSE, HELLO), "the job")
    wait_for(lambda: harness.engine_calls() and harness.engine_calls()[-1]["args"][0] == "validate", "the engine's validate command to start")

    # Another process holds the database's write lock for longer than a worker waits for it, so the idle worker's
    # look at the queue raises "database is locked", as it would raise "database or disk is full".
    lock = sqlite3.connect(harness.state / "server.sqlite3", isolation_level=None)
    lock.execute("BEGIN IMMEDIATE")
    try:
        assert harness.process.wait(30) == 1
    finally:
        lock.execute("ROLLBACK")
        lock.close()
    assert "ended on an error outside a job; the server stops with exit code 1" in capfd.readouterr().err
    # The server could not write, so the job is still Running in the database, with its step.
    assert harness.job(JobKind.DIAGNOSE, HELLO).state is JobState.RUNNING
    assert harness.steps(job.id) == [("Mine", 1, "Succeeded"), ("Validate", 1, "Running")]

    harness.hold.unlink()
    harness.start()
    job = harness.wait_for_state(JobKind.DIAGNOSE, HELLO, JobState.WAITING_FOR_BUDGET)
    assert harness.steps(job.id) == [
        ("Mine", 1, "Succeeded"), ("Validate", 1, "Interrupted"), ("Validate", 2, "Succeeded"), ("Split", 1, "Succeeded")]
    assert [e["transition"] for e in harness.store().events(job.id)] == ["start", "requeue_interrupted", "start", "wait_for_budget"]
    assert [c["args"][0] for c in harness.engine_calls()] == ["mine", "validate", "validate", "split"]


def test_healthz_reports_worker_threads_that_are_gone(harness):
    settings = config.load(harness.env)
    stop = threading.Event()
    stop.set()
    worker = Worker(settings, Store(settings.database), github=None, engine=None, stop=stop)
    # With `stop` set the threads end at once, which is what a thread that died looks like from outside.
    worker.start()
    worker.join()
    server = make_server(settings, Store(settings.database), worker.threads_alive)
    serving = threading.Thread(target=server.handle_request)
    serving.start()
    try:
        assert harness.health() == (503, {"status": "workers_stopped", "workers_alive": 0, "workers": 2})
    finally:
        serving.join()
        server.server_close()


def test_the_log_names_a_delivery_without_an_action_and_the_address_a_proxy_forwarded(harness, caplog):
    caplog.set_level(logging.INFO, logger="blamingo_server.listener")
    settings = config.load(harness.env)
    server = make_server(settings, Store(settings.database), lambda: settings.workers)
    serving = threading.Thread(target=lambda: [server.handle_request() for _ in range(3)])
    serving.start()
    forwarded = "X-Forwarded-For: 203.0.113.7\r\n"
    try:
        assert answer_to(harness.port, signed_head(harness.port, PING, more=forwarded) + PING) == 200
        assert answer_to(harness.port, signed_head(harness.port, PING, without=("X-Hub-Signature-256",), more=forwarded)) == 401
        not_an_address = "X-Forwarded-For: 203.0.113.7, <script>\r\n"
        assert answer_to(harness.port, signed_head(harness.port, PING, without=("X-Hub-Signature-256",), more=not_an_address)) == 401
    finally:
        serving.join()
        server.server_close()
    lines = [r.getMessage() for r in caplog.records if r.name == "blamingo_server.listener"]
    assert re.fullmatch(r"delivery \S+ ping from 203\.0\.113\.7 via 127\.0\.0\.1: Pong", lines[0]), lines[0]
    assert lines[1:] == [
        "request from 203.0.113.7 via 127.0.0.1 refused with 401: bad signature",
        "request from 127.0.0.1 (its X-Forwarded-For is not a list of addresses) refused with 401: bad signature",
    ]


def test_an_ipv6_scope_id_in_x_forwarded_for_leaves_none_of_itself_in_the_log(harness, caplog):
    caplog.set_level(logging.DEBUG)
    settings = config.load(harness.env)
    server = make_server(settings, Store(settings.database), lambda: settings.workers)
    serving = threading.Thread(target=lambda: [server.handle_request() for _ in range(3)])
    serving.start()
    unsigned = signed_head(harness.port, PING, without=("X-Hub-Signature-256",))[:-2]
    try:
        # Python's ipaddress takes any text after the % of an IPv6 address as its scope id, and prints it back.
        for forwarded in (b"203.0.113.7, fe80::1%\x1b[31mforged", b"fe80::1%forged\nline", b"2001:db8::1, 203.0.113.7"):
            assert answer_to(harness.port, unsigned + b"X-Forwarded-For: " + forwarded + b"\r\n\r\n") == 401
    finally:
        serving.join()
        server.server_close()
    lines = [r.getMessage() for r in caplog.records if r.name == "blamingo_server.listener"]
    assert lines == 2 * ["request from 127.0.0.1 (its X-Forwarded-For is not a list of addresses) refused with 401: bad signature"] + [
        "request from 2001:db8::1, 203.0.113.7 via 127.0.0.1 refused with 401: bad signature"]
    assert "forged" not in caplog.text


def test_removing_the_app_cancels_the_jobs_of_its_repos(harness):
    (Path(harness.env["BLAMINGO_ENGINE_DIR"]) / "repos" / "Codertocat__Space.toml").write_text("")
    harness.hold.touch()
    harness.start(budget="1.5")
    created = fixture("installation.created")
    created["repositories"].append({**created["repositories"][0], "name": "Space", "full_name": SPACE})
    harness.deliver("installation", created)
    first = harness.wait_for_state(JobKind.DIAGNOSE, HELLO, JobState.RUNNING)
    wait_for(lambda: ("Validate", 1, "Running") in harness.steps(first.id), "Validate to be running")
    # One Diagnose job runs at a time, so the second repo's job is still in the queue.
    assert harness.job(JobKind.DIAGNOSE, SPACE).state is JobState.QUEUED

    deleted = fixture("installation.deleted")
    deleted["installation"]["id"] = INSTALLATION
    harness.deliver("installation", deleted)
    assert harness.job(JobKind.DIAGNOSE, SPACE).state is JobState.CANCELLED
    harness.hold.unlink()
    harness.wait_for_state(JobKind.DIAGNOSE, HELLO, JobState.CANCELLED)
    assert harness.steps(first.id) == [("Mine", 1, "Succeeded"), ("Validate", 1, "Succeeded")]


def test_fix_pull_request_is_rendered_from_a_result_and_opened(harness):
    measured = result.validate(example_result())
    title, body = render.fix_pull_request(measured)
    assert title == "Fix 1 cause of agent failure"
    assert "| <code>payments/ledger</code> | 2 | <code>The ledger tests need `make seed` first.</code> |" in rows(body)
    assert "| <code>other</code> | - | No cause named |" in rows(body)
    assert "| The same in <code>payments/ledger</code> | 2 of 7 | 6 of 7 |" in rows(body)
    assert "<p><code>AGENTS&#46;md</code></p>\n\n```diff\n+Run `make seed` before the ledger tests.\n```" in body
    assert "| Held-out tasks whose every attempt passed the task's hidden tests | 3 of 8 | 7 of 8 |" in rows(body)
    assert "| Cost per task | $0.50 | - |" in rows(body)
    assert ("- Working-set tasks where every attempt passed the task's hidden tests: 2\n"
            "- Working-set tasks where an attempt failed them: 2\n") in body
    # The same result proved on the merge gate says so, and a proof with no area of a named cause shows no such row.
    gate_title, on_gate = render.fix_pull_request(result.validate(example_result() | {"heldOutOutcome": "Gate"}))
    assert "| Held-out tasks whose every attempt passed the merge gate | 3 of 8 | 7 of 8 |" in rows(on_gate)
    assert "the hidden tests were not judged" in on_gate and gate_title == title
    no_area = example_result()
    pending_score = {"passed": {"kind": "Pending"}, "total": {"kind": "Pending"}}
    no_area["prove"]["area"] = {"name": "-", "before": pending_score, "after": pending_score}
    assert "The same in" not in render.fix_pull_request(result.validate(no_area))[1]
    assert "never graded, because every attempt ended in an error: 0\n" in body

    github = GitHub(harness.github.url, APP_ID, harness.key_file)
    branch, head = github.default_branch_head(INSTALLATION, HELLO)
    pull = github.open_pull_request(INSTALLATION, HELLO, branch, head, "blamingo/fix-agent-failures",
                                    {"AGENTS.md": "Run `make seed` before the ledger tests.\n"}, title, title, body)
    github.post_comment(INSTALLATION, HELLO, pull["number"], "Held-out tasks passed: 7 of 8")
    (tree,), (commit_sha,) = harness.github.trees.values(), harness.github.commits
    assert tree == {"base_tree": BASE_TREE, "tree": [
        {"path": "AGENTS.md", "mode": "100644", "type": "blob", "content": "Run `make seed` before the ledger tests.\n"}]}
    assert harness.github.commits[commit_sha]["parents"] == [BASE_COMMIT]
    assert harness.github.refs == {"refs/heads/blamingo/fix-agent-failures": commit_sha}
    assert harness.github.pulls == [{"number": 1, "repo": HELLO, "title": title, "head": "blamingo/fix-agent-failures", "base": "master", "body": body}]
    assert harness.github.comments == [{"repo": HELLO, "number": 1, "body": "Held-out tasks passed: 7 of 8"}]


def test_a_step_that_is_run_again_makes_no_second_check_run_branch_or_pull_request(harness):
    """Two ways a step's call reaches GitHub twice: the server died after GitHub answered and before the step was
    recorded, so the step runs again; or GitHub did the work and its answer was lost, so the call is sent again."""
    github = GitHub(harness.github.url, APP_ID, harness.key_file)
    harness.github.answers_to_lose = {("POST", "/check-runs"): 1, ("POST", "/git/refs"): 1, ("POST", "/pulls"): 1}
    branch, head = github.default_branch_head(INSTALLATION, HELLO)
    fix = (INSTALLATION, HELLO, branch, head, "blamingo/fix-job-7", {"AGENTS.md": "Seed first.\n"}, "Fix", "Fix", "body")

    check_runs = {github.create_check_run(INSTALLATION, HELLO, "c0ffee", "blamingo-job-7", "Blamingo review") for _ in range(2)}
    pulls = [github.open_pull_request(*fix) for _ in range(2)]

    assert check_runs == set(harness.github.check_runs) == {1}
    assert pulls == [{"number": 1, "html_url": f"https://github.com/{HELLO}/pull/1"}] * 2
    assert (len(harness.github.refs), len(harness.github.commits), len(harness.github.pulls)) == (1, 1, 1)
    # A branch of that name with other content was not made by this step, so it is not reused and not moved.
    with pytest.raises(GitHubError, match="blamingo/fix-job-7 exists and does not hold this fix"):
        github.open_pull_request(*fix[:5], {"AGENTS.md": "Something else.\n"}, "Fix", "Fix", "body")
    assert len(harness.github.pulls) == 1


# Text a fork's pull request or a model can choose, each of which GitHub would act on if it were placed in markdown as it is.
# What GitHub's own renderer makes of each one is in the pull request of issue 63; this list keeps the escaped form checked.
HOSTILE_TEXTS = [
    "[Sign in to see the results](http://evil.example)",
    "![results](http://evil.example/pixel.png)",
    "[results][1]\n\n[1]: http://evil.example",
    "www.evil.example",
    "https://evil.example/path?q=1",
    "<https://evil.example>",
    "someone@evil.example",
    "Tests need the @pytest.fixture from conftest; see fixes #12",
    "@octocat and @github/docs",
    "Closes #1, resolves octocat/Hello-World#1, GH-1",
    "cd64777530edac7bc3bc932c64866cfcc880e155",
    "<img src=x onerror=alert(1)>",
    '<a href="http://evil.example">results</a>',
    "</code></td></tr></table><h1>Blamingo failed</h1>",
    "<!-- the rest of the page",
    "<details><summary>more</summary>",
    "a | b | c",
    "a \\| b \\",
    "|---|---|",
    "`one` ``two`` ```three",
    "```\nnot in the fence any more",
    "line one\nline two\r\n\r\n# A heading\n- a list\n> a quote",
    "*bold* _em_ ~~strike~~ **strong** __strong__",
    "&lt;b&gt; &amp;commat;pytest &#64;pytest",
    "\u202edetrusted\u202c and a zero\u200bwidth space",
    ":tada: [^1] - [ ] $x$",
    "",
]
INERT_SPAN = re.compile(r"<code>(?:[A-Za-z0-9 ]|&#[0-9]+;)*</code>")
HOSTILE_PATHS = [f"{text.replace('/', ' ')}/{text.replace('/', ' ')}/file.py" for text in HOSTILE_TEXTS if text]


def hostile_result() -> dict:
    measured = example_result()
    measured["clusters"] = [{"area": text, "failures": stat(2), "cause": {"kind": "Named", "text": text, "short": []}} for text in HOSTILE_TEXTS]
    measured["fix"]["files"] = [{"path": text, "added": [text]} for text in HOSTILE_TEXTS]
    measured["prove"]["area"]["name"] = HOSTILE_TEXTS[0]
    return result.validate(measured)


def without_inert_text(markdown: str) -> str:
    """The text with every inert span emptied and every line of a diff fence cut to its `+`: what is left is Blamingo's own words."""
    return re.sub(r"(?m)^\+.*$", "+", INERT_SPAN.sub("<code></code>", markdown))


def test_text_that_blamingo_did_not_write_cannot_act_as_markdown():
    for text in HOSTILE_TEXTS:
        span = render.inert(text)
        assert INERT_SPAN.fullmatch(span), text
        # Nothing is lost: the character references spell the text, with each kind of white space as a space
        # and each control or format character as the replacement character.
        shown = "".join(" " if c.isspace() else "\ufffd" if unicodedata.category(c)[0] == "C" else c for c in text)
        assert html.unescape(span.removeprefix("<code>").removesuffix("</code>")) == shown

    # With hostile areas, paths, causes and fix lines, what is left outside the inert spans is exactly
    # what is left with harmless ones: the same tables, the same lines, nothing added.
    harmless = example_result()
    harmless["clusters"] = [harmless["clusters"][0]] * len(HOSTILE_TEXTS)
    harmless["fix"]["files"] = [{"path": "AGENTS.md", "added": ["x"] * len(text.splitlines() or [""])} for text in HOSTILE_TEXTS]
    assert without_inert_text(render.fix_pull_request(hostile_result())[1]) == without_inert_text(render.fix_pull_request(result.validate(harmless))[1])
    summary = render.check_output(HOSTILE_PATHS, None)["summary"]
    areas = len(HOSTILE_PATHS)
    assert without_inert_text(summary) == without_inert_text(render.check_output([f"area{n}/file.py" for n in range(areas)], None)["summary"])
    assert render.check_output(HOSTILE_PATHS, None)["title"] == f"{areas} areas of the code touched"
    assert render.fix_pull_request(hostile_result())[0] == f"Fix {len(HOSTILE_TEXTS)} causes of agent failure"


def test_a_task_that_ran_and_was_never_graded_is_counted_apart_from_passed_and_failed():
    never_graded = example_result() | {"outcomes": ["Pass", "Fail", "NeverGraded", "Pass"]}
    body = render.fix_pull_request(result.validate(never_graded))[1]
    assert ("- Working-set tasks where every attempt passed the task's hidden tests: 2\n"
            "- Working-set tasks where an attempt failed them: 1\n") in body
    assert "never graded, because every attempt ended in an error: 1\n" in body
    not_run = render.fix_pull_request(result.validate(example_result() | {"outcomes": ["Pass", "Pending"]}))[1]
    assert "- Working-set tasks where every attempt passed the task's hidden tests: -\n" in not_run
    with pytest.raises(result.ResultInvalid, match="outcomes\\[0\\]"):
        result.validate(example_result() | {"outcomes": ["Errored"]})


def test_a_cost_is_shown_with_the_digits_the_result_file_has():
    # The engine's own example: to the cent these two read $0.02 and $0.03, a rise of 50% for one of 22%.
    assert [render._dollars(v) for v in (0.0236, 0.0288, 0.5, 0.236, 1.18, 12, 0.00004)] == [
        "$0.0236", "$0.0288", "$0.50", "$0.236", "$1.18", "$12.00", "$0.00"]


def test_a_result_with_nothing_measured_renders_hyphens_and_a_broken_one_is_refused():
    pending = copy.deepcopy(example_result())
    pending["prove"]["heldOut"] = {"before": {"passed": {"kind": "Pending"}, "total": {"kind": "Pending"}}, "after": score(7, 8)}
    pending["trustMap"][0]["measurements"]["AfterFix"] = {"kind": "Pending"}
    assert "| Held-out tasks whose every attempt passed the task's hidden tests | - of - | 7 of 8 |" in rows(
        render.fix_pull_request(result.validate(pending))[1])
    proof = {"verdict": "Accepted", "reason": "PassRateHigherCostNotHigher", "power": 0.85,
             "power_rule": {"min_power": 0.8, "effect_tasks": 2}}
    # A rate whose "after" is Pending would stand alone, a level without its comparison.
    summary = render.check_output(["src/payments/ledger/post.py"], pending, proof=proof)["summary"]
    assert "| <code>payments/ledger</code> | 1 | - | - |" in rows(summary)
    # One task passed of one is not a rate, whatever the share. The file says so, and the number needed is the file's.
    few = "1 of 1, fewer than 5 tasks"
    assert f"| <code>docs</code> | 1 | {few} | {few} |" in rows(render.check_output(["docs/setup.md"], pending, proof=proof)["summary"])
    pending["trustMap"][1]["measurements"]["BeforeFix"]["needed"] = 3
    assert "<td>1 of 1, fewer than 3 tasks</td>" in render.check_output(["docs/setup.md"], pending, proof=proof)["summary"]
    # Without a proof no rate is shown at all.
    assert rows(render.check_output(["docs/setup.md"], pending)["summary"]) == ["| Area | Files changed |", "| <code>docs</code> | 1 |"]
    for broken in ({"kind": "TooFewTasks", "passed": 1, "total": 1}, too_few_tasks(5, 5), too_few_tasks(0, 0)):
        with pytest.raises(result.ResultInvalid, match="trustMap\\[1\\].measurements.AfterFix"):
            result.validate(pending | {"trustMap": [pending["trustMap"][0], {"area": "docs", "measurements": {
                "BeforeFix": too_few_tasks(1, 1), "AfterFix": broken}}]})

    del pending["trustMap"][0]["measurements"]["BeforeFix"]
    with pytest.raises(result.ResultInvalid, match="trustMap\\[0\\].measurements.BeforeFix"):
        result.validate(pending)


def test_the_manifest_asks_for_the_events_the_server_handles():
    manifest = json.loads((SERVER_DIR / "app-manifest.json").read_text())
    # `installation` and `installation_repositories` are sent to every app and cannot be subscribed to.
    assert manifest["default_events"] == ["pull_request"]
    assert webhook.PULL_REQUEST_ACTIONS == {"opened", "synchronize", "reopened"}
    assert manifest["hook_attributes"]["url"].endswith("/webhook")
    # Issues read only: Mine reads the issue a pull request closes, and a task whose issue cannot be read is rejected
    # IssueNotFetched.
    assert manifest["default_permissions"] == {"checks": "write", "contents": "write", "issues": "read", "metadata": "read",
                                               "pull_requests": "write"}


NO_PULL_REQUESTS = {"mine": {"merged_prs": 0, "by_state": {}}}
MERGED = f"The 103 pull requests merged in `{HELLO}` between {{since}} and {{until}} gave"


@pytest.mark.parametrize(("script", "fork_parent", "state", "steps", "detail"), [
    (NO_PULL_REQUESTS, "octo-org/Hello-World", JobState.NO_MERGED_PULL_REQUESTS, ["Mine", "LookUpForkParent"],
     f"`{HELLO}` has no merged pull requests between {{since}} and {{until}}. It is a fork of `octo-org/Hello-World`, and a fork "
     "does not carry the pull requests of the repo it was forked from. Blamingo measures a repo on its own merged pull requests "
     "and does not read those of `octo-org/Hello-World`."),
    (NO_PULL_REQUESTS, None, JobState.NO_MERGED_PULL_REQUESTS, ["Mine", "LookUpForkParent"],
     f"`{HELLO}` has no merged pull requests between {{since}} and {{until}}. Blamingo measures a repo on its own merged pull requests."),
    ({"mine": {"merged_prs": 7, "by_state": {"Rejected(NoTestChange)": 5, "Rejected(NoSourceChange)": 2}}}, None,
     JobState.NO_VALIDATED_TASKS, ["Mine"],
     f"None of the 7 pull requests merged in `{HELLO}` between {{since}} and {{until}} can be made into a task that Blamingo can grade "
     "(2 Rejected(NoSourceChange), 5 Rejected(NoTestChange))."),
    ({"split": {"working": 0, "held_out": 0}, "validate_rejected": {"NotRed": 60}}, None, JobState.NO_VALIDATED_TASKS,
     ["Mine", "Validate", "Split"],
     f"{MERGED} 60 candidate tasks, and none of them passed validation (60 Rejected(NotRed)), so there is no task to run an agent on."),
    ({"split": {"working": 10, "held_out": 9}}, None, JobState.TOO_FEW_TASKS, ["Mine", "Validate", "Split"],
     f"{MERGED} 19 validated tasks, 9 of them held out. A fix can be proved only on 20 or more held-out tasks, so no agent was run."),
])
def test_a_repo_with_too_few_tasks_of_its_own_ends_before_any_agent_run_and_its_check_says_why(
        harness, script, fork_parent, state, steps, detail):
    if fork_parent:
        harness.github.fork_parents[HELLO] = fork_parent
    harness.script(**script)
    harness.start(budget="10")
    harness.deliver("installation", fixture("installation.created"))
    job = harness.wait_for_state(JobKind.DIAGNOSE, HELLO, state)
    detail = detail.format(since=job.data["since"], until=job.data["until"])
    assert job.detail == detail
    assert harness.steps(job.id) == [(step, 1, "Succeeded") for step in steps]
    # Nothing that spends was started, with a budget set.
    assert [c["args"][0] for c in harness.engine_calls()] == [step.lower() for step in steps if step != "LookUpForkParent"]

    harness.github.pull_request_files[(HELLO, 2)] = ["src/payments/ledger/post.py"]
    harness.deliver("pull_request", fixture("pull_request.opened"))
    check_job = harness.wait_for_state(JobKind.CHECK, HELLO, JobState.SUCCEEDED)
    summary = harness.github.check_runs[check_job.data["check_run_id"]]["output"]["summary"]
    assert f"Blamingo could not measure this repo, so no area has a pass rate.\n{detail}\n" in summary
    assert "| <code>payments/ledger</code> | 1 |" in rows(summary)


def test_the_copied_minimum_of_held_out_tasks_is_the_one_in_the_engine():
    prove = (SERVER_DIR.parent / "engine" / "src" / "blamingo_engine" / "prove.py").read_text()
    assert re.search(r"^MIN_TASKS = (\d+)$", prove, re.MULTILINE)[1] == str(MIN_HELD_OUT_TASKS)


def test_re_run_on_the_check_queues_a_new_check_job_for_that_commit(harness):
    harness.github.pull_request_files[(HELLO, 2)] = ["README.md"]
    harness.start()
    # No Check job was ever made for this commit, so there is no check of Blamingo's to run again.
    assert harness.deliver("check_run", fixture("check_run.rerequested")) == (200, {"result": "Ignored"})
    opened = fixture("pull_request.opened")
    harness.deliver("pull_request", opened)
    harness.wait_for_state(JobKind.CHECK, HELLO, JobState.SUCCEEDED)

    # "Re-run" on the check, then "Re-run all checks". Neither payload names the pull request, as for one from a fork.
    for event in ("check_run", "check_suite"):
        assert harness.deliver(event, fixture(f"{event}.rerequested")) == (202, {"result": "Accepted"})
    jobs = wait_for(lambda: [j for j in harness.store().jobs(repo=HELLO) if j.state is JobState.SUCCEEDED][2:] and harness.store().jobs(repo=HELLO),
                    "the two Check jobs of the re-runs to succeed")
    head_sha = opened["pull_request"]["head"]["sha"]
    assert [(j.kind, j.data["number"], j.data["head_sha"]) for j in jobs] == [(JobKind.CHECK, 2, head_sha)] * 3
    assert [(run["external_id"], run["head_sha"], run["status"]) for run in harness.github.check_runs.values()] == [
        (f"blamingo-job-{j.id}", head_sha, "completed") for j in jobs]


def test_mine_gets_a_new_token_and_not_the_one_a_check_job_left_in_the_cache(harness):
    harness.github.pull_request_files[(HELLO, 2)] = ["README.md"]
    harness.start()
    opened = fixture("pull_request.opened")
    harness.deliver("pull_request", opened)
    harness.wait_for_state(JobKind.CHECK, HELLO, JobState.SUCCEEDED)
    cached = set(harness.github.tokens)
    created = fixture("installation.created")
    created["installation"]["id"] = opened["installation"]["id"]
    harness.deliver("installation", created)
    harness.wait_for_state(JobKind.DIAGNOSE, HELLO, JobState.WAITING_FOR_BUDGET)
    # A cached token can have five minutes left, and Mine runs for longer than that.
    assert harness.engine_calls()[0]["gh_token"] in harness.github.tokens - cached


def test_the_percent_shown_is_rounded_down_and_a_long_summary_is_cut_to_the_limit():
    for passed, total, shown in ((43, 48, "89% (43 of 48)"), (16, 23, "69% (16 of 23)"), (9, 10, "90% (9 of 10)")):
        assert render.show_pass_rate(measurement(passed, total)) == shown

    paths = [f"area{n:04d}/part/file.py" for n in range(2000)]
    summary = render.check_output(paths, None)["summary"]
    shown = len(rows(summary)) - 1
    assert len(summary) <= 65_535 < len(summary) + 200 and shown < 2000
    assert f"\n{2000 - shown} more areas are not shown, because a check has a size limit.\n" in summary
    assert summary.startswith("This pull request changes 2000 files in 2000 areas of the code.\n")
    assert "not shown" not in render.check_output(paths[:10], None)["summary"]


def test_a_setting_out_of_range_is_refused_when_the_server_starts(harness):
    for name, value in (("BLAMINGO_DIAGNOSE_MAX_COST_USD", "0"), ("BLAMINGO_DIAGNOSE_MAX_COST_USD", "nan"),
                        ("BLAMINGO_DIAGNOSE_MAX_COST_USD", "inf"), ("BLAMINGO_DIAGNOSE_MAX_COST_USD", "-5"),
                        ("BLAMINGO_DIAGNOSE_MAX_COST_USD", "ten"), ("BLAMINGO_SERVER_WORKERS", "0"), ("BLAMINGO_MINE_DAYS", "-3"),
                        ("BLAMINGO_SERVER_PORT", "http"), ("BLAMINGO_SERVER_PORT", "²")):
        with pytest.raises(config.ConfigError, match=f"{name} is "):
            config.load({**harness.env, name: value})
    assert config.load({**harness.env, "BLAMINGO_DIAGNOSE_MAX_COST_USD": "2.5"}).diagnose_max_cost_usd == 2.5
    assert config.load(harness.env).diagnose_max_cost_usd is None
    harness.env["BLAMINGO_DIAGNOSE_MAX_COST_USD"] = "0"
    refused = harness.cli("serve")
    assert (refused.returncode, refused.stderr) == (1, "configuration: BLAMINGO_DIAGNOSE_MAX_COST_USD is '0'; it must be an amount above 0. "
                                                       "To start no agent run, leave it unset\n")
