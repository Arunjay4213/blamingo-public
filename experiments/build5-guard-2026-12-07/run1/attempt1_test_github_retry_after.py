import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from blamingo_server.github import GitHubError, api_request

DATE = "Wed, 21 Oct 2015 07:28:00 GMT"
OK = (200, [], b'{"ok": true}')


class Script:
    """Answers given in turn, the last one again once they run out; the arrival time of every request."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.times = []
        self.lock = threading.Lock()


def start(answers):
    script = Script(answers)

    class Handler(BaseHTTPRequestHandler):
        def _answer(self):
            with script.lock:
                script.times.append(time.monotonic())
                index = min(len(script.times) - 1, len(script.answers) - 1)
            status, headers, body = script.answers[index]
            self.send_response(status)
            for name, value in headers:
                self.send_header(name, value)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_GET = _answer
        do_POST = _answer
        do_PATCH = _answer

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, script, f"http://127.0.0.1:{server.server_address[1]}"


@pytest.fixture
def github():
    servers = []

    def make(answers):
        server, script, url = start(answers)
        servers.append(server)
        return script, url

    yield make
    for server in servers:
        server.shutdown()
        server.server_close()


def gaps(times):
    return [later - earlier for earlier, later in zip(times, times[1:])]


def test_429_with_retry_after_is_retried_after_the_seconds_it_gives(github):
    """A 429 with Retry-After 2 is tried again about 2 seconds later, and the answer of that try is returned.

    Checks the answer on: R1
    """
    script, url = github([(429, [("Retry-After", "2")], b'{"message": "slow down"}'), OK])
    answer = api_request(url, "GET", "/repos/o/r", "token")
    assert answer == {"ok": True}
    assert len(script.times) == 2
    assert 1.9 <= gaps(script.times)[0] < 2.8


def test_403_with_retry_after_is_retried_after_the_seconds_it_gives(github):
    """A 403 with Retry-After 3 is tried again about 3 seconds later, and the answer of that try is returned.

    Checks the answer on: R1
    """
    script, url = github([(403, [("Retry-After", "3")], b'{"message": "rate limited"}'), OK])
    answer = api_request(url, "GET", "/repos/o/r", "token")
    assert answer == {"ok": True}
    assert len(script.times) == 2
    assert 2.9 <= gaps(script.times)[0] < 3.8


def test_retry_after_longer_than_60_seconds_waits_60_seconds(github):
    """A 429 whose Retry-After asks for 120 seconds is tried again after 60 seconds, not later.

    Checks the answer on: R1
    """
    script, url = github([(429, [("Retry-After", "120")], b'{"message": "slow down"}'), OK])
    outcome = {}

    def call():
        try:
            outcome["answer"] = api_request(url, "GET", "/repos/o/r", "token")
        except GitHubError as e:
            outcome["error"] = e

    thread = threading.Thread(target=call, daemon=True)
    thread.start()
    thread.join(timeout=75)
    assert len(script.times) >= 2
    assert 58 <= gaps(script.times)[0] <= 63
    thread.join(timeout=5)
    assert outcome.get("answer") == {"ok": True}


def test_retry_after_seconds_reads_a_whole_number_of_seconds():
    """A Retry-After of a whole number of seconds gives that number.

    Checks the answer on: R1
    """
    from blamingo_server.github import retry_after_seconds

    assert retry_after_seconds("5") == 5


@pytest.mark.parametrize("value", [DATE, "", "-5"])
def test_retry_after_seconds_counts_an_unusable_value_as_absent(value):
    """An HTTP date, an empty value or a negative number in Retry-After reads as no Retry-After at all.

    Checks the answer on: R2
    """
    from blamingo_server.github import retry_after_seconds

    assert retry_after_seconds(value) is None
    assert retry_after_seconds(value) == retry_after_seconds(None)


@pytest.mark.parametrize("value", [DATE, "", "-5"])
def test_429_with_unusable_retry_after_waits_one_second(github, value):
    """A 429 whose Retry-After is an HTTP date, empty or negative is tried again after 1 second, as with none.

    Checks the answer on: R2
    """
    script, url = github([(429, [("Retry-After", value)], b'{"message": "slow down"}'), OK])
    answer = api_request(url, "GET", "/repos/o/r", "token")
    assert answer == {"ok": True}
    assert len(script.times) == 2
    assert 0.9 <= gaps(script.times)[0] < 1.8


def test_429_without_retry_after_waits_one_then_two_seconds(github):
    """A 429 with no Retry-After is tried a second time after 1 second and a third after 2 seconds.

    Checks the answer on: R3
    """
    limited = (429, [], b'{"message": "slow down"}')
    script, url = github([limited, limited, OK])
    answer = api_request(url, "GET", "/repos/o/r", "token")
    assert answer == {"ok": True}
    assert len(script.times) == 3
    first, second = gaps(script.times)
    assert 0.9 <= first < 1.8
    assert 1.9 <= second < 2.8


def test_503_waits_one_then_two_seconds(github):
    """A 503 with no Retry-After is tried a second time after 1 second and a third after 2 seconds.

    Checks the answer on: R3
    Guards existing behaviour.
    """
    unavailable = (503, [], b'{"message": "unavailable"}')
    script, url = github([unavailable, unavailable, OK])
    answer = api_request(url, "GET", "/repos/o/r", "token")
    assert answer == {"ok": True}
    assert len(script.times) == 3
    first, second = gaps(script.times)
    assert 0.9 <= first < 1.8
    assert 1.9 <= second < 2.8


def test_403_without_retry_after_is_not_retried(github):
    """A 403 with no Retry-After is not tried again and raises GitHubError with status 403.

    Checks the answer on: R4
    Guards existing behaviour.
    """
    script, url = github([(403, [], b'{"message": "forbidden"}'), OK])
    with pytest.raises(GitHubError) as raised:
        api_request(url, "GET", "/repos/o/r", "token")
    assert raised.value.status == 403
    assert len(script.times) == 1


def test_404_is_not_retried(github):
    """A 404 is not tried again and raises GitHubError with status 404.

    Checks the answer on: R4
    Guards existing behaviour.
    """
    script, url = github([(404, [], b'{"message": "not found"}'), OK])
    with pytest.raises(GitHubError) as raised:
        api_request(url, "GET", "/repos/o/r", "token")
    assert raised.value.status == 404
    assert len(script.times) == 1


def test_502_is_retried_until_it_succeeds(github):
    """A 502 is tried again after 1 second and the answer of the next try is returned.

    Checks the answer on: R4
    Guards existing behaviour.
    """
    script, url = github([(502, [], b'{"message": "bad gateway"}'), OK])
    answer = api_request(url, "GET", "/repos/o/r", "token")
    assert answer == {"ok": True}
    assert len(script.times) == 2
    assert 0.9 <= gaps(script.times)[0] < 1.8

