from blamingo_server import github

import pytest

HTTP_DATE = "Wed, 21 Oct 2015 07:28:00 GMT"


def answer(status, reason, headers=(), body=b""):
    lines = [f"HTTP/1.1 {status} {reason}"]
    lines += [f"{name}: {value}" for name, value in headers]
    lines += [f"Content-Length: {len(body)}", "Connection: close", "", ""]
    return "\r\n".join(lines).encode() + body


OK = answer(200, "OK", body=b"{}")


def exchange(responses, accept_timeout=10.0):
    """Serves `responses` in turn to one api_request run in the code's own process; returns when each connection came."""
    listener = github.http.client.socket.socket()
    try:
        listener.bind(("127.0.0.1", 0))
        listener.listen(8)
        listener.settimeout(accept_timeout)
        port = listener.getsockname()[1]
        caller = github.threading.Thread(
            target=github.api_request,
            args=(f"http://127.0.0.1:{port}", "GET", "/repos/owner/repo", "token"),
            daemon=True)
        caller.start()
        times = []
        for response in responses:
            try:
                connection, _ = listener.accept()
            except Exception:
                break
            times.append(github.time.monotonic())
            try:
                received = b""
                while b"\r\n\r\n" not in received:
                    chunk = connection.recv(65536)
                    if not chunk:
                        break
                    received += chunk
                connection.sendall(response)
            finally:
                connection.close()
        return times
    finally:
        listener.close()


def gaps_of(times):
    return [later - earlier for earlier, later in zip(times, times[1:])]


def test_retry_after_seconds_reads_a_whole_number_of_seconds():
    """A Retry-After of a whole number of seconds gives that number of seconds.

    Checks the answer on: R1
    """
    assert github.retry_after_seconds("7") == 7


@pytest.mark.parametrize("value", [HTTP_DATE, "", "-5", None])
def test_retry_after_seconds_counts_an_unusable_value_as_absent(value):
    """A Retry-After that is an HTTP date, empty, negative or missing gives no number of seconds.

    Checks the answer on: R2
    """
    assert github.retry_after_seconds(value) is None


def test_a_429_is_retried_after_the_seconds_retry_after_gives():
    """After a 429 with Retry-After of 3, the request is sent again about 3 seconds later.

    Checks the answer on: R1
    """
    times = exchange([answer(429, "Too Many Requests", [("Retry-After", "3")]), OK])
    assert len(times) == 2
    gap = gaps_of(times)[0]
    assert 2.8 <= gap <= 4.2


def test_a_403_with_retry_after_is_retried_after_the_seconds_it_gives():
    """After a 403 with Retry-After of 3, the request is sent again about 3 seconds later.

    Checks the answer on: R1
    """
    times = exchange([answer(403, "Forbidden", [("Retry-After", "3")]), OK])
    assert len(times) == 2
    gap = gaps_of(times)[0]
    assert 2.8 <= gap <= 4.2


def test_a_long_retry_after_is_waited_for_no_more_than_60_seconds():
    """After a 429 whose Retry-After asks for an hour, the request is sent again within 60 seconds.

    Checks the answer on: R1
    """
    times = exchange([answer(429, "Too Many Requests", [("Retry-After", "3600")]), OK], accept_timeout=75.0)
    assert len(times) == 2
    assert gaps_of(times)[0] <= 61.5


@pytest.mark.parametrize("value", [HTTP_DATE, "", "-5"])
def test_a_429_with_an_unusable_retry_after_waits_as_without_one(value):
    """A 429 whose Retry-After is an HTTP date, empty or negative is retried after 1 then 2 seconds.

    Checks the answer on: R2
    """
    limited = answer(429, "Too Many Requests", [("Retry-After", value)])
    times = exchange([limited, limited, OK])
    assert len(times) == 3
    first, second = gaps_of(times)
    assert 0.85 <= first <= 1.8
    assert 1.85 <= second <= 2.8


def test_a_429_without_retry_after_waits_1_then_2_seconds():
    """A 429 with no Retry-After is retried 1 second later and then 2 seconds later.

    Checks the answer on: R3
    """
    limited = answer(429, "Too Many Requests")
    times = exchange([limited, limited, OK])
    assert len(times) == 3
    first, second = gaps_of(times)
    assert 0.85 <= first <= 1.8
    assert 1.85 <= second <= 2.8


def test_a_503_is_still_retried_after_1_then_2_seconds():
    """A 503 is retried 1 second later and then 2 seconds later, as today.

    Checks the answer on: R4
    Guards existing behaviour.
    """
    unavailable = answer(503, "Service Unavailable")
    times = exchange([unavailable, unavailable, OK])
    assert len(times) == 3
    first, second = gaps_of(times)
    assert 0.85 <= first <= 1.8
    assert 1.85 <= second <= 2.8


def test_a_403_without_retry_after_is_not_retried():
    """A 403 with no Retry-After is not sent again.

    Checks the answer on: R4
    Guards existing behaviour.
    """
    times = exchange([answer(403, "Forbidden"), OK], accept_timeout=4.0)
    assert len(times) == 1


def test_a_404_is_not_retried():
    """A 404 is not sent again.

    Checks the answer on: R4
    Guards existing behaviour.
    """
    times = exchange([answer(404, "Not Found"), OK], accept_timeout=4.0)
    assert len(times) == 1

