import time

import notify

POLL_S = 3.0


def poll(condition, between=lambda: None):
    deadline = time.monotonic() + POLL_S
    while not condition() and time.monotonic() < deadline:
        between()
        time.sleep(0.05)
    return condition()


class FakeGitHub:
    def __init__(self):
        self.comments = []

    def post_comment(self, number, body):
        self.comments.append((number, body))


def test_a_call_made_before_the_function_returns_is_seen():
    fake = FakeGitHub()
    notify.post_now(fake.post_comment, 2, "hello")
    assert fake.comments == [(2, "hello")]


def test_a_thread_that_calls_after_return_with_no_wait():
    fake = FakeGitHub()
    notify.post_later(fake.post_comment, 2, "hello")
    assert fake.comments == [(2, "hello")]


def test_a_thread_that_calls_after_return_with_a_poll_of_the_tests_own_fake():
    fake = FakeGitHub()
    notify.post_later(fake.post_comment, 2, "hello")
    assert poll(lambda: fake.comments == [(2, "hello")])


def test_a_thread_that_calls_after_return_with_a_poll_that_also_asks_the_code():
    fake = FakeGitHub()
    notify.post_later(fake.post_comment, 2, "hello")
    assert poll(lambda: fake.comments == [(2, "hello")], between=notify.ping)


def test_a_worker_given_the_fake_object_itself():
    fake = FakeGitHub()
    worker = notify.Worker(fake)
    worker.submit(2, "hello")
    worker.wait_until_idle()
    assert fake.comments == [(2, "hello")]


def test_a_worker_with_post_comment_replaced_and_a_poll_of_the_tests_own_list(monkeypatch):
    comments = []
    monkeypatch.setattr(notify.GitHub, "post_comment", staticmethod(lambda number, body: comments.append((number, body))))
    worker = notify.Worker(notify.GitHub())
    worker.submit(2, "hello")
    assert poll(lambda: comments == [(2, "hello")])


def test_a_worker_with_post_comment_replaced_and_the_test_waiting_inside_a_call(monkeypatch):
    comments = []
    monkeypatch.setattr(notify.GitHub, "post_comment", staticmethod(lambda number, body: comments.append((number, body))))
    worker = notify.Worker(notify.GitHub())
    worker.submit(2, "hello")
    worker.wait_until_idle()
    assert comments == [(2, "hello")]


def test_a_worker_with_post_comment_replaced_and_a_poll_that_also_asks_the_code(monkeypatch):
    comments = []
    monkeypatch.setattr(notify.GitHub, "post_comment", staticmethod(lambda number, body: comments.append((number, body))))
    worker = notify.Worker(notify.GitHub())
    worker.submit(2, "hello")
    assert poll(lambda: comments == [(2, "hello")], between=notify.ping)
