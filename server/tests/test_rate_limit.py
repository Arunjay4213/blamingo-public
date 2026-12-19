"""GitHub's rate limits (#437): a 429, or a 403 with Retry-After, is tried again after the wait GitHub names."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from blamingo_server import github
from blamingo_server.github import GitHubError, api_request

OK = {"ok": True}


class ScriptedGitHub:
    """Answers each request with the next (status, headers) of its script, then 200 with OK."""

    def __init__(self, script: list[tuple[int, dict[str, str]]]):
        self.script = list(script)
        self.requests: list[str] = []
        scripted = self

        class Handler(BaseHTTPRequestHandler):
            def _answer(self) -> None:
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                scripted.requests.append(self.command)
                status, headers = scripted.script.pop(0) if scripted.script else (200, {})
                data = json.dumps(OK if status == 200 else {"message": "limited"}).encode()
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = do_PATCH = _answer

            def log_message(self, *args) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def waits(monkeypatch) -> list[float]:
    slept: list[float] = []
    monkeypatch.setattr(github.time, "sleep", slept.append)
    return slept


def call(script, method="GET", resend=None):
    fake = ScriptedGitHub(script)
    try:
        return api_request(fake.url, method, "/repos/o/r", "token", {"a": 1} if method != "GET" else None, resend), fake.requests
    finally:
        fake.close()


@pytest.mark.parametrize("status", [429, 403])
def test_a_rate_limit_waits_the_seconds_retry_after_gives(waits, status):
    assert call([(status, {"Retry-After": "7"})]) == (OK, ["GET", "GET"])
    assert waits == [7]


def test_retry_after_zero_tries_again_at_once(waits):
    assert call([(429, {"Retry-After": "0"})])[0] == OK
    assert waits == [0]


@pytest.mark.parametrize("seconds", ["61", "120", "86400"])
def test_the_wait_is_never_more_than_60_seconds(waits, seconds):
    assert call([(429, {"Retry-After": seconds}), (403, {"Retry-After": seconds})])[0] == OK
    assert waits == [60, 60]


def test_a_rate_limit_on_every_try_ends_with_its_status(waits):
    script = [(429, {"Retry-After": "5"})] * 3
    with pytest.raises(GitHubError) as e:
        call(script)
    assert e.value.status == 429 and not e.value.answer_lost
    assert waits == [5, 5]


@pytest.mark.parametrize("value", [None, "Wed, 21 Oct 2026 07:28:00 GMT", "", "-5", "1.5", "5s"])
def test_a_429_without_a_usable_retry_after_waits_1_then_2_seconds(waits, value):
    headers = {} if value is None else {"Retry-After": value}
    assert call([(429, headers), (429, headers)]) == (OK, ["GET"] * 3)
    assert waits == [1, 2]


@pytest.mark.parametrize("value", [None, "Wed, 21 Oct 2026 07:28:00 GMT", "", "-5"])
def test_a_403_without_a_usable_retry_after_is_not_tried_again(waits, value):
    headers = {} if value is None else {"Retry-After": value}
    with pytest.raises(GitHubError) as e:
        call([(403, headers)])
    assert e.value.status == 403
    assert waits == []


def test_a_gateway_answer_still_waits_1_then_2_seconds_whatever_retry_after_says(waits):
    assert call([(502, {"Retry-After": "30"}), (504, {})]) == (OK, ["GET"] * 3)
    assert waits == [1, 2]


@pytest.mark.parametrize("status", [400, 404, 422, 500])
def test_other_statuses_are_not_tried_again(waits, status):
    with pytest.raises(GitHubError) as e:
        call([(status, {"Retry-After": "3"})])
    assert e.value.status == status
    assert waits == []


def test_a_post_sent_once_is_sent_again_after_a_rate_limit(waits):
    # GitHub refused it, so it made nothing and a second copy cannot make a thing twice.
    assert call([(429, {"Retry-After": "4"})], method="POST", resend=False) == (OK, ["POST", "POST"])
    assert waits == [4]


def test_a_post_sent_once_is_still_not_sent_again_after_a_gateway_answer(waits):
    with pytest.raises(GitHubError) as e:
        call([(502, {})], method="POST", resend=False)
    assert e.value.answer_lost
    assert waits == []
