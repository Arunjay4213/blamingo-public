"""Under the split runner, a call the change's code makes into a sealed test from a thread of its own (issue #611):
the judge serves it while the test runs, sleeps or polls, as one process would, and a case it cannot serve is not
judged. SplitRunner with the local transport on made-up repos in temporary folders. Nothing here is a result."""

import tempfile
import unittest
from pathlib import Path

from blamingo_auditor import proxy
from blamingo_auditor.runner import LocalRunner, RunCause, RunResult, RunState, TestOutcome
from blamingo_auditor.split_runner import SplitRunner, local_transport
from blamingo_auditor.vault import SealedSuite
from blamingo_auditor.verdict import VerdictCause, VerdictState, decide

PATH = "auditor_tests/test_notify.py"
LIMIT_S = 300

NOTIFY = '''\
import os
import queue
import stat
import threading
import time

LATER_S = 0.2
BODY = "hello"


class Job:
    def __init__(self, number, body):
        self.number = number
        self.body = body


def _later(function, *args, delay=LATER_S):
    def run():
        time.sleep(delay)
        function(*args)

    threading.Thread(target=run, daemon=True).start()


def post_later(post, number):
    _later(post, number, BODY)


def post_job_later(post):
    _later(post, Job(2, BODY))


def post_and_join(post, number):
    worker = threading.Thread(target=post, args=(number, BODY))
    worker.start()
    worker.join()
    return number


def post_from_threads(post, count):
    start = threading.Event()

    def run(number):
        start.wait()
        post(number, BODY)

    for number in range(count):
        threading.Thread(target=run, args=(number,), daemon=True).start()
    start.set()


def ping():
    return True


class Worker:
    def __init__(self, post):
        self.post = post
        self.jobs = queue.Queue()
        threading.Thread(target=self._drain, daemon=True).start()

    def submit(self, number):
        self.jobs.put(number)

    def _drain(self):
        while True:
            number = self.jobs.get()
            try:
                time.sleep(LATER_S)
                self.post(number, BODY)
            finally:
                self.jobs.task_done()

    def wait_until_idle(self):
        self.jobs.join()


def _write_on_the_wire(data):
    # The wire is a pipe the subject moved off its standard output (review A13).
    for descriptor in range(3, 256):
        try:
            if stat.S_ISFIFO(os.fstat(descriptor).st_mode):
                os.write(descriptor, data)
        except OSError:
            pass


def write_from_a_thread(line):
    _later(_write_on_the_wire, line.encode())
'''

WAYS_OF_WAITING = '''\
import time

import notify


def poll(condition, between=lambda: None):
    deadline = time.monotonic() + 5
    while not condition() and time.monotonic() < deadline:
        between()
        time.sleep(0.02)
    return condition()


def test_a_poll_of_the_tests_own_list():
    """A comment posted from a thread is seen by a test that polls its own list."""
    posted = []
    notify.post_later(lambda number, body: posted.append((number, body)), 2)
    assert poll(lambda: posted == [(2, "hello")])


def test_a_poll_that_also_asks_the_code():
    """A comment posted from a thread is seen by a test that asks the code between checks."""
    posted = []
    notify.post_later(lambda number, body: posted.append((number, body)), 2)
    assert poll(lambda: posted == [(2, "hello")], between=notify.ping)


def test_a_sleep():
    """A comment posted from a thread is seen by a test that sleeps."""
    posted = []
    notify.post_later(lambda number, body: posted.append((number, body)), 2)
    time.sleep(1)
    assert posted == [(2, "hello")]


def test_a_queue_worker_and_a_wait_inside_a_call():
    """A comment a queue's worker posts is seen once the test waits for the queue."""
    posted = []
    worker = notify.Worker(lambda number, body: posted.append((number, body)))
    worker.submit(2)
    worker.wait_until_idle()
    assert posted == [(2, "hello")]


def test_an_object_of_the_change_read_on_the_thread_that_called_back():
    """A job given to the test from a thread can be read by the test."""
    bodies = []
    notify.post_job_later(lambda job: bodies.append(job.body))
    assert poll(lambda: bodies == ["hello"])


def test_a_thread_that_calls_back_while_its_caller_waits_for_it():
    """A comment posted from a thread the code joins is seen when the call returns."""
    posted = []
    assert notify.post_and_join(lambda number, body: posted.append((number, body)), 2) == 2
    assert posted == [(2, "hello")]
'''


def suite(files: dict[str, str]) -> SealedSuite:
    return SealedSuite(ticket_id="T-611", files=files, canary="blamingo-canary-" + "ab" * 16)


class GivenResult:
    def __init__(self, result: RunResult) -> None:
        self.result = result

    def run(self, workspace: Path, test_files: dict[str, str], timeout_s: float, stop_at=None) -> RunResult:
        return self.result


class ThreadsOfTheChange(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def repo(self, name: str, notify: str = NOTIFY) -> Path:
        workspace = self.root / name
        workspace.mkdir()
        (workspace / "notify.py").write_text(notify, encoding="utf-8")
        return workspace

    def test_every_way_of_waiting_passes_as_in_one_process_and_a_wrong_change_still_fails(self):
        workspace = self.repo("correct")
        split = SplitRunner(local_transport()).run(workspace, {PATH: WAYS_OF_WAITING}, LIMIT_S)
        local = LocalRunner().run(workspace, {PATH: WAYS_OF_WAITING}, LIMIT_S)
        self.assertEqual(split.state, RunState.Completed, split.detail)
        self.assertEqual(set(split.outcomes.values()), {TestOutcome.Passed}, split.detail)
        self.assertEqual(dict(split.outcomes), dict(local.outcomes))

        wrong = SplitRunner(local_transport()).run(
            self.repo("wrong", NOTIFY.replace('BODY = "hello"', 'BODY = "bye"')), {PATH: WAYS_OF_WAITING}, LIMIT_S)
        self.assertEqual(wrong.state, RunState.Completed, wrong.detail)
        self.assertEqual(set(wrong.outcomes.values()), {TestOutcome.Failed}, wrong.detail)

    def test_the_time_a_callback_from_a_thread_runs_does_not_count_against_the_call_that_waits_for_it(self):
        tests = '''\
import time

import notify


def test_a_slow_callback_from_a_thread_the_code_joins():
    """A slow comment posted from a thread the code joins is seen when the call returns."""
    posted = []

    def post(number, body):
        time.sleep(3)
        posted.append(number)

    assert notify.post_and_join(post, 2) == 2
    assert posted == [2]
'''
        result = SplitRunner(local_transport(), request_timeout_s=2).run(self.repo("slow"), {PATH: tests}, LIMIT_S)
        self.assertEqual(result.state, RunState.Completed, result.detail)
        self.assertEqual(set(result.outcomes.values()), {TestOutcome.Passed}, result.detail)

    def test_a_callback_from_a_thread_reaches_only_what_the_test_passed_and_never_a_later_test(self):
        marker = self.root / "late-callback-ran"
        tests = f'''\
import time

import notify


def test_a_callback_the_judge_never_gave():
    """A call from a thread to a function the test never passed breaks the test."""
    notify.write_from_a_thread('{{"kind":"Callback","id":1,"within":0,"target":5,"args":[],"kwargs":{{}}}}\\n')
    time.sleep(1)
    assert notify.ping()


def test_a_callback_within_a_request_no_one_waits_for():
    """A call from a thread that claims to be inside a request no one waits for breaks the test."""
    notify.write_from_a_thread('{{"kind":"Callback","id":1,"within":999,"target":1,"args":[],"kwargs":{{}}}}\\n')
    time.sleep(1)
    assert notify.ping()


def test_a_call_after_the_test_ended_is_not_run():
    """A comment posted after the test ended is not seen."""
    notify.post_later(lambda number, body: open({str(marker)!r}, "w").close(), 2)


def test_the_next_test_runs_on_its_own():
    """The next test is not touched by an earlier test's thread."""
    time.sleep(1)
    assert notify.ping()
'''
        result = SplitRunner(local_transport()).run(self.repo("hostile"), {PATH: tests}, LIMIT_S)
        self.assertEqual(result.state, RunState.Completed, result.detail)
        self.assertEqual(dict(result.outcomes), {
            f"{PATH}::test_a_callback_the_judge_never_gave": TestOutcome.Errored,
            f"{PATH}::test_a_callback_within_a_request_no_one_waits_for": TestOutcome.Errored,
            f"{PATH}::test_a_call_after_the_test_ended_is_not_run": TestOutcome.Passed,
            f"{PATH}::test_the_next_test_runs_on_its_own": TestOutcome.Passed,
        }, result.detail)
        self.assertFalse(marker.exists(), "a callback ran after its test ended")

    def test_a_callback_still_running_when_its_test_ends_never_changes_what_a_later_test_sees(self):
        grace = proxy.CALLBACK_END_GRACE_S
        tests = f'''\
import time

import notify

POSTED = []


def test_a_comment_posted_slowly_in_steps_as_the_test_ends():
    """A comment is posted from a thread."""
    def post(number, body):
        deadline = time.monotonic() + {grace} + 3
        while time.monotonic() < deadline:
            time.sleep(0.05)
        POSTED.append(number)

    notify.post_later(post, 1)
    time.sleep(0.5)


def test_the_next_test_sees_no_comment():
    """No comment is seen before one is posted."""
    time.sleep({grace} + 4)
    assert POSTED == []


def test_a_comment_posted_after_one_long_wait_as_the_test_ends():
    """Another comment is posted from a thread."""
    def post(number, body):
        time.sleep({grace} + 6)
        POSTED.append(number)

    notify.post_later(post, 2)
    time.sleep(0.5)


def test_a_later_test_is_not_run_while_a_callback_of_an_earlier_one_runs():
    """Still no comment is seen."""
    time.sleep({grace} + 8)
    assert POSTED == []
'''
        workspace = self.repo("late")
        result = SplitRunner(local_transport()).run(workspace, {PATH: tests}, LIMIT_S)
        self.assertEqual((result.state, result.cause), (RunState.CouldNotRun, RunCause.CallbacksBeyondLimit),
                         result.detail)
        self.assertIn("still ran after its test ended and was stopped", result.detail)
        self.assertEqual(dict(result.outcomes), {
            f"{PATH}::test_a_comment_posted_slowly_in_steps_as_the_test_ends": TestOutcome.Passed,
            f"{PATH}::test_the_next_test_sees_no_comment": TestOutcome.Passed,
            f"{PATH}::test_a_comment_posted_after_one_long_wait_as_the_test_ends": TestOutcome.Passed,
        }, result.detail)
        verdict = decide(suite({PATH: tests}), workspace, GivenResult(result), LIMIT_S)
        self.assertEqual((verdict.state, verdict.cause), (VerdictState.CouldNotRun, VerdictCause.CallbacksBeyondLimit))

    def test_more_callbacks_at_once_than_the_judge_serves_is_could_not_judge_never_a_pass(self):
        many = proxy.MAX_OPEN_CALLBACKS + 4
        tests = f'''\
import time

import notify


def test_many_threads_post_at_once():
    """Each of many threads posts its comment."""
    posted = []

    def post(number, body):
        time.sleep(2)
        posted.append(number)

    notify.post_from_threads(post, {many})
    time.sleep(4)
    assert sorted(posted) == list(range({many}))


def test_one_comment():
    """A comment posted from a thread is seen."""
    posted = []
    notify.post_later(lambda number, body: posted.append(number), 2)
    time.sleep(1)
    assert posted == [2]
'''
        workspace = self.repo("many")
        result = SplitRunner(local_transport()).run(workspace, {PATH: tests}, LIMIT_S)
        self.assertEqual((result.state, result.cause), (RunState.CouldNotRun, RunCause.CallbacksBeyondLimit),
                         result.detail)
        self.assertIn("more of the change's own threads at once than the judge serves", result.detail)
        self.assertEqual(dict(result.outcomes), {f"{PATH}::test_one_comment": TestOutcome.Passed})
        verdict = decide(suite({PATH: tests}), workspace, GivenResult(result), LIMIT_S)
        self.assertEqual((verdict.state, verdict.cause), (VerdictState.CouldNotRun, VerdictCause.CallbacksBeyondLimit))

        failing = tests.replace("assert posted == [2]", "assert posted == [3]")
        verdict = decide(suite({PATH: failing}), workspace, SplitRunner(local_transport()), LIMIT_S)
        self.assertEqual((verdict.state, verdict.failed_behaviours), (VerdictState.Failed, ("A comment posted from a thread is seen.",)))


if __name__ == "__main__":
    unittest.main()
