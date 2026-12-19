"""How the server waits before trying GitHub again when GitHub limits the rate of its requests.

The stand-in for GitHub is a socket opened in the server's own process, through the modules the server's GitHub
code already imports, so the request and its answers meet on the same machine as the server's code.
"""

import time

import pytest

from blamingo_server import github

PATH = "/repos/o/r"
SHORT_WAIT_S = 8.0


@pytest.fixture
def stand_in():
    sockets = github.http.client.socket
    listening = sockets.socket()
    listening.bind(("127.0.0.1", 0))
    listening.listen(8)
    port = listening.getsockname()[1]
    try:
        yield listening, f"http://127.0.0.1:{port}"
    finally:
        listening.close()


def start_request(url):
    thread = github.threading.Thread(target=github.api_request, args=(url, "GET", PATH, "token"), daemon=True)
    thread.start()
    return thread


def reply(status_line, headers=(), body=b"{}"):
    lines = [f"HTTP/1.1 {status_line}", *headers, f"Content-Length: {len(body)}", "Content-Type: application/json",
             "Connection: close", "", ""]
    return "\r\n".join(lines).encode() + body


OK = reply("200 OK", body=b'{"ok": true}')


def answer_next(listening, answer, timeout_s):
    """Answers the next request with `answer`; returns when it was accepted and when it was answered, or None when
    no request came within `timeout_s`."""
    listening.settimeout(timeout_s)
    try:
        connection, address = listening.accept()
    except Exception:
        return None
    accepted = time.monotonic()
    connection.settimeout(10)
    received = b""
    while b"\r\n\r\n" not in received:
        chunk = connection.recv(65536)
        if not chunk:
            break
        received = received + chunk
    connection.sendall(answer)
    connection.close()
    return accepted, time.monotonic()


def assert_finished(thread):
    thread.join(10)
    assert not thread.is_alive()


def test_429_with_retry_after_is_retried_after_the_seconds_it_gives(stand_in):
    """A 429 answer with Retry-After 3 is tried again about 3 seconds later, and the request then succeeds.

    Checks the answer on: R1
    """
    listening, url = stand_in
    thread = start_request(url)
    first = answer_next(listening, reply("429 Too Many Requests", ["Retry-After: 3"]), SHORT_WAIT_S)
    assert first is not None
    second = answer_next(listening, OK, SHORT_WAIT_S)
    assert second is not None, "the request was not tried again after a 429 with Retry-After"
    waited = second[0] - first[1]
    assert 2.8 <= waited <= 3.9
    assert_finished(thread)


def test_403_with_retry_after_is_retried_after_the_seconds_it_gives(stand_in):
    """A 403 answer with Retry-After 3 is tried again about 3 seconds later, and the request then succeeds.

    Checks the answer on: R1
    """
    listening, url = stand_in
    thread = start_request(url)
    first = answer_next(listening, reply("403 Forbidden", ["Retry-After: 3"]), SHORT_WAIT_S)
    assert first is not None
    second = answer_next(listening, OK, SHORT_WAIT_S)
    assert second is not None, "the request was not tried again after a 403 with Retry-After"
    waited = second[0] - first[1]
    assert 2.8 <= waited <= 3.9
    assert_finished(thread)


def test_retry_after_longer_than_60_seconds_waits_60_seconds(stand_in):
    """A 429 answer with Retry-After 75 is tried again after 60 seconds, not 75.

    Checks the answer on: R1
    """
    listening, url = stand_in
    thread = start_request(url)
    first = answer_next(listening, reply("429 Too Many Requests", ["Retry-After: 75"]), SHORT_WAIT_S)
    assert first is not None
    second = answer_next(listening, OK, 66.0)
    assert second is not None, "the request was not tried again within 66 seconds"
    waited = second[0] - first[1]
    assert 59.5 <= waited <= 61.5
    assert_finished(thread)


def test_retry_after_seconds_reads_a_whole_number_of_seconds():
    """A Retry-After that is a whole number of seconds gives that number of seconds.

    Checks the answer on: R1
    """
    from blamingo_server.github import retry_after_seconds

    assert retry_after_seconds("3") == 3
    assert retry_after_seconds("45") == 45


@pytest.mark.parametrize("value", ["Wed, 21 Oct 2015 07:28:00 GMT", "", "-5"])
def test_retry_after_seconds_counts_an_unusable_value_as_absent(value):
    """An HTTP date, an empty value and a negative number of seconds each give no number, as when Retry-After is absent.

    Checks the answer on: R2
    """
    from blamingo_server.github import retry_after_seconds

    assert retry_after_seconds(value) is None
    assert retry_after_seconds(None) is None


@pytest.mark.parametrize("value", ["Wed, 21 Oct 2015 07:28:00 GMT", "", "-5"])
def test_429_with_unusable_retry_after_waits_one_second(stand_in, value):
    """A 429 answer whose Retry-After is not a whole number of seconds is tried again after 1 second, as if it had none.

    Checks the answer on: R2
    """
    listening, url = stand_in
    thread = start_request(url)
    first = answer_next(listening, reply("429 Too Many Requests", [f"Retry-After: {value}"]), SHORT_WAIT_S)
    assert first is not None
    second = answer_next(listening, OK, SHORT_WAIT_S)
    assert second is not None, "the request was not tried again after a 429"
    waited = second[0] - first[1]
    assert 0.8 <= waited <= 1.8
    assert_finished(thread)


def test_429_without_retry_after_waits_one_then_two_seconds(stand_in):
    """Two 429 answers with no Retry-After are tried again after 1 second and then after 2 seconds.

    Checks the answer on: R3
    """
    listening, url = stand_in
    thread = start_request(url)
    first = answer_next(listening, reply("429 Too Many Requests"), SHORT_WAIT_S)
    assert first is not None
    second = answer_next(listening, reply("429 Too Many Requests"), SHORT_WAIT_S)
    assert second is not None, "the request was not tried a second time after a 429"
    third = answer_next(listening, OK, SHORT_WAIT_S)
    assert third is not None, "the request was not tried a third time after a 429"
    assert 0.8 <= second[0] - first[1] <= 1.8
    assert 1.8 <= third[0] - second[1] <= 2.8
    assert_finished(thread)


def test_503_waits_one_then_two_seconds(stand_in):
    """Two 503 answers are tried again after 1 second and then after 2 seconds, and the third try succeeds.

    Checks the answer on: R3
    Guards existing behaviour.
    """
    listening, url = stand_in
    thread = start_request(url)
    first = answer_next(listening, reply("503 Service Unavailable"), SHORT_WAIT_S)
    assert first is not None
    second = answer_next(listening, reply("503 Service Unavailable"), SHORT_WAIT_S)
    assert second is not None
    third = answer_next(listening, OK, SHORT_WAIT_S)
    assert third is not None
    assert 0.8 <= second[0] - first[1] <= 1.8
    assert 1.8 <= third[0] - second[1] <= 2.8
    assert_finished(thread)


def test_502_is_retried_until_it_succeeds(stand_in):
    """A 502 answer is tried again after 1 second, and the request then succeeds.

    Checks the answer on: R4
    Guards existing behaviour.
    """
    listening, url = stand_in
    thread = start_request(url)
    first = answer_next(listening, reply("502 Bad Gateway"), SHORT_WAIT_S)
    assert first is not None
    second = answer_next(listening, OK, SHORT_WAIT_S)
    assert second is not None
    assert 0.8 <= second[0] - first[1] <= 1.8
    assert_finished(thread)


def test_404_is_not_retried(stand_in):
    """A 404 answer ends the request at once and is not tried again.

    Checks the answer on: R4
    Guards existing behaviour.
    """
    listening, url = stand_in
    thread = start_request(url)
    first = answer_next(listening, reply("404 Not Found"), SHORT_WAIT_S)
    assert first is not None
    assert_finished(thread)
    assert answer_next(listening, OK, 3.0) is None


def test_403_without_retry_after_is_not_retried(stand_in):
    """A 403 answer with no Retry-After ends the request at once and is not tried again.

    Checks the answer on: R4
    Guards existing behaviour.
    """
    listening, url = stand_in
    thread = start_request(url)
    first = answer_next(listening, reply("403 Forbidden"), SHORT_WAIT_S)
    assert first is not None
    assert_finished(thread)
    assert answer_next(listening, OK, 3.0) is None

