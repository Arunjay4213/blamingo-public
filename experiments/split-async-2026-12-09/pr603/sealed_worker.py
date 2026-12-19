"""PR #603's own path for an ignored Re-run: a ReRunComment job, claimed by a thread the server's Worker starts, which
calls GitHub.post_comment. GitHub.post_comment is replaced by a function of the test, as the writer's split rule says.
The job is queued with `relay.queue_re_run_comment`, the function #603 adds, so the test reaches the worker's path
without the rest of the webhook's state; a sealed test would reach it through `webhook.receive`."""

import time

import pytest

# `import ... as`, not `from blamingo_server import store`: under the split runner a submodule taken from its package by
# a from-import is fetched again by attribute in each test's subject, where nothing has imported it yet (README).
import blamingo_server.config as config
import blamingo_server.github as github
import blamingo_server.relay as relay
import blamingo_server.store as store
import blamingo_server.worker as worker
from blamingo_server.states import IgnoredReRun

POLL_S = 5.0
REPO = "octo/hello"
HEAD = "a" * 40


def poll(condition, between=lambda: None):
    deadline = time.monotonic() + POLL_S
    while not condition() and time.monotonic() < deadline:
        between()
        time.sleep(0.05)
    return condition()


@pytest.fixture
def folder(request, tmp_path):
    """A folder the server's code can write: on the subject's side under the split runner, else the test's own."""
    try:
        return request.getfixturevalue("subject").tmp_path()
    except pytest.FixtureLookupError:
        return tmp_path


def server(folder, monkeypatch):
    comments = []
    monkeypatch.setattr(github.GitHub, "post_comment",
                        staticmethod(lambda installation_id, repo, number, body: comments.append((repo, number, body))))
    # No app key in the fixture: GitHub's own __init__ would read one.
    monkeypatch.setattr(github.GitHub, "__init__", lambda *args: None)
    settings = config.Config(
        app_id="1", private_key_file=folder / "app.pem", webhook_secret=b"s", port=1, state_dir=folder,
        runs_dir=folder / "runs", github_api="http://127.0.0.1:1", engine_dir=folder, engine_command=("true",),
        setups_dir=folder, diagnose_max_cost_usd=None, mine_days=1, workers=2, vault_repo="octo/vault",
        vault_token_file=folder / "token", vault_poll_seconds=1.0)
    jobs = store.Store(settings.database)
    stop = worker.threading.Event()
    running = worker.Worker(settings, jobs, github.GitHub("http://127.0.0.1:1", "1", folder / "app.pem"), None, stop)
    jobs.install_repo(REPO, 7)
    running.start()
    relay.queue_re_run_comment(jobs, REPO, 7, 2, HEAD, IgnoredReRun.JUDGING, "t-1", 1)
    return comments, jobs, stop, running


def stop_server(stop, running):
    stop.set()
    running.join()


def test_the_comment_with_a_poll_of_the_tests_own_list(folder, monkeypatch):
    comments, jobs, stop, running = server(folder, monkeypatch)
    try:
        assert poll(lambda: len(comments) == 1)
    finally:
        stop_server(stop, running)


def test_the_comment_with_a_poll_that_reads_the_jobs_as_the_teams_own_test_does(folder, monkeypatch):
    comments, jobs, stop, running = server(folder, monkeypatch)
    try:
        assert poll(lambda: len(comments) == 1, between=lambda: jobs.jobs(repo=REPO))
        assert "this change is being judged now" in comments[0][2]
    finally:
        stop_server(stop, running)


def test_the_comment_after_a_sleep_and_then_the_test_stops_and_joins_the_worker(folder, monkeypatch):
    comments, jobs, stop, running = server(folder, monkeypatch)
    time.sleep(POLL_S)
    stop_server(stop, running)
    assert len(comments) == 1
