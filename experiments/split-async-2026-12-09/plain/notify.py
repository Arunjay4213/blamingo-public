import queue
import threading
import time

LATER_S = 0.2


class GitHub:
    def post_comment(self, number, body):
        raise ConnectionError("no network in the fixture")


def post_now(post_comment, number, body):
    post_comment(number, body)


def post_later(post_comment, number, body):
    def post():
        time.sleep(LATER_S)
        post_comment(number, body)

    threading.Thread(target=post, daemon=True).start()


def ping():
    return True


class Worker:
    """Takes a job and returns; a thread of its own drains the queue and posts each comment."""

    def __init__(self, github):
        self.github = github
        self.jobs = queue.Queue()
        threading.Thread(target=self._drain, daemon=True).start()

    def submit(self, number, body):
        self.jobs.put((number, body))

    def _drain(self):
        while True:
            number, body = self.jobs.get()
            try:
                time.sleep(LATER_S)
                self.github.post_comment(number, body)
            finally:
                self.jobs.task_done()

    def wait_until_idle(self):
        self.jobs.join()
