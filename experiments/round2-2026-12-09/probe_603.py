"""Round 2 probe of PR #603 (#536): what an ignored Re-run press posts, when, and by which path."""

import json
import time

from test_ignored_re_run import (ACCEPTED, IGNORED, PULL_REQUEST, comment_jobs, judged_once, no_attempt_left)
from test_relay import HEAD, connector_token, judged, sealed_task, wait_for_stage
from test_sealed_check import pull_request, with_signing_key
from test_sealed_rerun import rerequest_of
from test_server import APP_ID, HELLO, INSTALLATION
from test_task_states import completed_checks_on

from blamingo_server import webhook

REPORT = []


def press_and_time(relay, press, delivery_id):
    jobs_before = len(comment_jobs(relay))
    started = time.monotonic()
    outcome = relay.deliver("check_run", press, delivery_id)
    returned = time.monotonic()
    at_return = list(relay.github.comments)
    jobs_at_return = [(j.kind.value, j.state.value) for j in comment_jobs(relay)][jobs_before:]
    deadline = returned + 30
    while not relay.github.comments and time.monotonic() < deadline:
        time.sleep(0.01)
    seen = time.monotonic()
    return {
        "outcome": outcome,
        "handler_seconds": round(returned - started, 3),
        "comments_when_handler_returned": len(at_return),
        "comment_jobs_when_handler_returned": jobs_at_return,
        "seconds_from_press_to_comment": round(seen - started, 3) if relay.github.comments else None,
        "comments": [{"number": c["number"], "body": c["body"]} for c in relay.github.comments],
        "comment_jobs_after": [(j.kind.value, j.state.value, j.data["ignored"]) for j in comment_jobs(relay)],
    }


def in_process(relay, press, delivery_id):
    """The webhook handler called in this process on the server's own database, with no worker running."""
    relay.stop()
    store = relay.store()
    body = json.dumps(press).encode()
    outcome = webhook.receive(store, 30, APP_ID, delivery_id, "check_run", body, press)
    time.sleep(2)
    return {"outcome": outcome.value, "comments_on_fake_github": len(relay.github.comments),
            "comment_jobs": [(j.kind.value, j.state.value, j.data["ignored"]) for j in comment_jobs(relay)]}


def record(name, result):
    REPORT.append({name: result})
    print("\nPROBE", json.dumps({name: result}, indent=1))


def test_ended(relay):
    relay.github.vault_results["judge"] = no_attempt_left
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    assert relay.deliver("pull_request", pull_request(f"Blamingo-Task: {task}")) == ACCEPTED
    [ended] = completed_checks_on(relay.github, HELLO, HEAD, 1)
    wait_for_stage(relay, token, task, "Ended")
    result = press_and_time(relay, rerequest_of(ended), "ended-press")
    result["task"] = task
    record("ended, server with worker", result)


def test_ended_in_process(relay):
    relay.github.vault_results["judge"] = no_attempt_left
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    assert relay.deliver("pull_request", pull_request(f"Blamingo-Task: {task}")) == ACCEPTED
    [ended] = completed_checks_on(relay.github, HELLO, HEAD, 1)
    wait_for_stage(relay, token, task, "Ended")
    record("ended, handler in process, no worker", in_process(relay, rerequest_of(ended), "ended-in-process"))


def test_judging(relay):
    token, task, _, passed = judged_once(relay)
    relay.github.vault_results["judge"] = judged("Failed", with_signing_key(relay), failed=("It rounds half up.",))
    relay.github.hold_runs = True
    press = rerequest_of(passed)
    assert relay.deliver("check_run", press, "starts-the-run") == ACCEPTED
    wait_for_stage(relay, token, task, "Judging")
    # A press on the same check while the run goes on: GitHub sends the same body.
    result = press_and_time(relay, press, "while-judging")
    result["task"] = task
    record("judging, server with worker", result)
    relay.github.release_runs()


def test_judging_in_process(relay):
    token, task, _, passed = judged_once(relay)
    relay.github.vault_results["judge"] = judged("Failed", with_signing_key(relay), failed=("It rounds half up.",))
    relay.github.hold_runs = True
    press = rerequest_of(passed)
    assert relay.deliver("check_run", press, "starts-the-run") == ACCEPTED
    wait_for_stage(relay, token, task, "Judging")
    record("judging, handler in process, no worker", in_process(relay, press, "judging-in-process"))
    relay.github.release_runs()


def test_judging_through_the_connector_without_a_pull_request_delivery(relay):
    """A head judged from the connector, never seen in a pull_request delivery, pressed with GitHub's own fixture,
    whose `pull_requests` is empty."""
    relay.github.vault_results["judge"] = judged("Passed", with_signing_key(relay))
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    relay.store().install_repo(HELLO, INSTALLATION)
    from test_relay import call
    assert call(relay, token, "POST", f"/connector/tasks/{task}/changes",
                {"head": HEAD, "agent": "claude-code", "model": "claude-opus-5-5"})[0] == 202
    [passed] = completed_checks_on(relay.github, HELLO, HEAD, 1)
    wait_for_stage(relay, token, task, "Judged")
    relay.github.hold_runs = True
    press = rerequest_of(passed)
    assert relay.deliver("check_run", press, "starts-the-run") == ACCEPTED
    wait_for_stage(relay, token, task, "Judging")
    result = press_and_time(relay, press, "while-judging-no-pr")
    record("judging, connector head, payload pull_requests empty", result)
    relay.github.release_runs()


def test_ended_through_the_connector_without_a_pull_request_delivery(relay):
    relay.github.vault_results["judge"] = no_attempt_left
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    relay.store().install_repo(HELLO, INSTALLATION)
    from test_relay import call
    assert call(relay, token, "POST", f"/connector/tasks/{task}/changes",
                {"head": HEAD, "agent": "claude-code", "model": "claude-opus-5-5"})[0] == 202
    [ended] = completed_checks_on(relay.github, HELLO, HEAD, 1)
    wait_for_stage(relay, token, task, "Ended")
    record("ended, connector head, payload pull_requests empty", press_and_time(relay, rerequest_of(ended), "ended-no-pr"))
