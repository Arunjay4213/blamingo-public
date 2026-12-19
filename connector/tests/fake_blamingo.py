"""A small Blamingo server for the tests, with the `/connector` routes of issue #352, section 2, and a git clone whose origin is a bare repo on disk."""

import json
import subprocess
import threading
from dataclasses import dataclass, field
from enum import Enum
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

TASK = "t20261203-1"


@dataclass
class Request:
    method: str
    path: str
    authorization: str
    body: dict[str, Any]


@dataclass
class FakeTask:
    stage: str
    result: dict[str, Any] | None
    ending: str = "NotEnded"
    last_judge_run: str = "NotRun"
    ticket: str | None = None


AGREE = "Agree"

SHAPE_QUESTION = (
    "Do you agree that the change gives the code this outside shape? Each name is shown beside the nearest name "
    "its module already has, so you can tell whether it fits the code around it."
)
"""The first line of the auditor's shape question (`shape.shape_question`); one line per entry follows it."""


class JudgeRun(Enum):
    GivesResult = "GivesResult"
    FailsBeforeResult = "FailsBeforeResult"
    StaysRunning = "StaysRunning"


class SealRun(Enum):
    GivesResult = "GivesResult"
    FailsBeforeResult = "FailsBeforeResult"
    StaysRunning = "StaysRunning"


@dataclass
class FakeBlamingo:
    """Moves a task one stage on at each request that the real server would queue a vault job for, with the result the test gives.

    A seal run that `GivesResult` moves the task to `Sealed` with `seal_result` as the answers are taken.
    One that `StaysRunning` keeps the task at `Sealing` with the start result, as the real server holds it while `seal.yml` runs, until the test writes the result itself.
    One that `FailsBeforeResult` ends the task with the ending `VaultRunEndedWithoutResult` and keeps the start result, as the real server's `end_task` does after a seal run that wrote no result.
    A start run of a task whose `start_stage` is `Ended` ends it with the ending `Result`.
    A judge run that `GivesResult` writes `judged(head)` for the posted head, and the task's last judge run is `ResultRead`.
    One that `FailsBeforeResult` leaves the task at the stage and result it had, with the last judge run `VaultJobFailed`, as the real server does after that failure (issue #352, section 2).
    One that `StaysRunning` keeps the task at `Judging` with the result it had, until the test writes the result itself.
    `forced` maps a method and path to the status and body given instead, to play a server that breaks the contract.
    With `sends_run_states` False, `GET` gives no `ending` and no `last_judge_run`, as a server before issue #454.
    `GET` gives the task's `ticket` as posted, which a test may change to play a server that holds another text, or null for a task the test made itself without one.
    Answers are taken only with `confirmation` `TicketConfirmed` and an object `answers`, as the seal run plays them; `TicketNotConfirmed` ends the task with that ending and seals nothing; any other body is `400`, as the real server answers (decision 230).

    A task posted with a `shape` that is not empty plays `job-start`'s check of it (issue #352, section 7): with `shape_faults` set, the start result names them and offers no question of the shape; else it gets one more question, of kind `Shape`, whose topic is the auditor's: `SHAPE_QUESTION`, then one line per entry with its change, kind, name and signature, and the choices "Agree" and "No answer".
    """

    token: str
    start_result: dict[str, Any] = field(default_factory=dict)
    start_stage: str = "WaitingForAnswers"
    shape_faults: list[dict[str, Any]] | None = None
    seal_result: dict[str, Any] = field(default_factory=dict)
    judge_result: dict[str, Any] = field(default_factory=dict)
    seal_run: SealRun = SealRun.GivesResult
    judge_run: JudgeRun = JudgeRun.GivesResult
    sends_run_states: bool = True
    tasks: dict[str, FakeTask] = field(default_factory=dict)
    requests: list[Request] = field(default_factory=list)
    forced: dict[tuple[str, str], tuple[int, dict[str, Any]]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self._http = ThreadingHTTPServer(("127.0.0.1", 0), _handler_for(self))
        self._thread = threading.Thread(target=self._http.serve_forever, args=(0.05,), daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._http.server_address[1]}"

    def __enter__(self) -> "FakeBlamingo":
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._http.shutdown()
        self._http.server_close()

    def posted(self, suffix: str) -> list[dict[str, Any]]:
        return [r.body for r in self.requests if r.method == "POST" and r.path.endswith(suffix)]

    def answer(self, method: str, path: str, authorization: str, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        self.requests.append(Request(method, path, authorization, body))
        if (method, path) in self.forced:
            return self.forced[(method, path)]
        if authorization != f"Bearer {self.token}":
            return 401, {"error": "token"}
        parts = path.strip("/").split("/")
        if parts[:2] != ["connector", "tasks"]:
            return 404, {}
        if method == "POST" and len(parts) == 2:
            ending = "Result" if self.start_stage == "Ended" else "NotEnded"
            self.tasks[TASK] = FakeTask(self.start_stage, self.started(body.get("shape")), ending, ticket=body.get("ticket"))
            return 202, {"task": TASK, "stage": "Reading"}
        task = self.tasks.get(parts[2]) if len(parts) > 2 else None
        if task is None:
            return 404, {}
        if method == "GET" and len(parts) == 3:
            status = {"task": parts[2], "stage": task.stage, "ticket": task.ticket, "result": task.result}
            if self.sends_run_states:
                status |= {"ending": task.ending, "last_judge_run": task.last_judge_run}
            return 200, status
        if method == "POST" and parts[3:] == ["answers"]:
            confirmation = body.get("confirmation")
            if confirmation not in ("TicketConfirmed", "TicketNotConfirmed"):
                return 400, {"error": "confirmation"}
            if confirmation == "TicketConfirmed" and not isinstance(body.get("answers"), dict):
                return 400, {"error": "answers"}
            if task.stage != "WaitingForAnswers":
                return 409, {}
            if confirmation == "TicketNotConfirmed":
                task.stage, task.ending = "Ended", "TicketNotConfirmed"
                return 202, {"stage": "Ended"}
            match self.seal_run:
                case SealRun.GivesResult:
                    task.stage, task.result = "Sealed", self.seal_result
                case SealRun.StaysRunning:
                    task.stage = "Sealing"
                case SealRun.FailsBeforeResult:
                    task.stage, task.ending = "Ended", "VaultRunEndedWithoutResult"
            return 202, {"stage": "Sealing"}
        if method == "POST" and parts[3:] == ["changes"]:
            if task.stage not in ("Sealed", "Judged"):
                return 409, {}
            match self.judge_run:
                case JudgeRun.GivesResult:
                    task.stage, task.result, task.last_judge_run = "Judged", self.judged(body.get("head")), "ResultRead"
                case JudgeRun.StaysRunning:
                    task.stage = "Judging"
                case JudgeRun.FailsBeforeResult:
                    task.last_judge_run = "VaultJobFailed"
            return 202, {"stage": "Judging"}
        return 404, {}

    def started(self, shape: Any) -> dict[str, Any]:
        """`start_result` for a task posted with `shape`."""
        if not shape:
            return self.start_result
        if self.shape_faults is not None:
            return {**self.start_result, "shape_faults": self.shape_faults}
        questions = self.start_result.get("questions", [])
        qid = f"q{len(questions) + 1}"
        entries = "".join(
            f"\n- {entry['change']} {entry['kind']} {entry['name']}{entry['signature']}, with no neighbour, as its module is not in the code yet"
            for entry in shape
        )
        question = {
            "id": qid,
            "kind": "Shape",
            "topic": f"{SHAPE_QUESTION}{entries}",
            "choices": [{"id": f"{qid}c1", "text": AGREE}, {"id": f"{qid}c2", "text": "No answer"}],
        }
        return {**self.start_result, "questions": [*questions, question]}

    def judged(self, head: Any) -> dict[str, Any]:
        """`judge_result` for `head`: its `head_commit` and its certificate's are `head`, as `job-judge` writes them (#370)."""
        result = {**self.judge_result, "head_commit": head}
        certificate = result.get("certificate")
        if isinstance(certificate, dict):
            result["certificate"] = {**certificate, "head_commit": head}
        return result


def _handler_for(fake: FakeBlamingo) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def _reply(self, method: str) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b""
            body = json.loads(raw) if raw else {}
            status, reply = fake.answer(method, self.path, self.headers.get("Authorization", ""), body)
            data = json.dumps(reply).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            self._reply("GET")

        def do_POST(self) -> None:
            self._reply("POST")

        def log_message(self, *args: object) -> None:
            pass

    return Handler


def git(cwd: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-c", "user.name=Made Up", "-c", "user.email=made-up@example.com", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    )
    return done.stdout.strip()


def clone_with_origin(root: Path) -> Path:
    """Makes `root/made-up/bank.git`, a bare repo whose default branch is `main`, and `root/work`, a clone of it with one commit pushed to `main`."""
    origin = root / "made-up" / "bank.git"
    origin.mkdir(parents=True)
    git(origin, "init", "--bare", "--initial-branch=main")
    work = root / "work"
    work.mkdir()
    git(work, "init", "--initial-branch=main")
    (work / "bank.py").write_text("def transfer(a, b, amount):\n    return a - amount, b + amount\n")
    git(work, "add", "bank.py")
    git(work, "commit", "-m", "base")
    git(work, "remote", "add", "origin", str(origin))
    git(work, "push", "origin", "main")
    return work
