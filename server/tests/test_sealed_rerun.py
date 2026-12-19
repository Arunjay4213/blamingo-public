"""GitHub's Re-run on the check named Blamingo, and Re-run all checks, of a head a task's judge had: the judge runs for
that head again, as the connector's `.../changes` would, and a Re-run of the review check keeps its own behaviour (#475)."""

from test_relay import HEAD, connector_token, judged, sealed_task, wait_for_stage
from test_sealed_check import pull_request, with_signing_key
from test_server import APP_ID, HELLO, fixture, wait_for
from test_task_states import COULD_NOT_JUDGE, OTHER_HEAD, completed_checks_on, pushed

from blamingo_server import sealedcheck
from blamingo_server.states import JobKind, JobState

AGENT_LINES = "Blamingo-Agent: claude-code\nBlamingo-Model: claude-opus-5-5\n"
RE_RUN = "press Re-run on this check"
SPENDS = "spends one of the task's attempts"


def rerequest_of(check: dict, name: str | None = None, app_id: str = APP_ID) -> dict:
    """GitHub's `check_run` `rerequested` for a check run the fake holds, as GitHub sends it for Re-run on that check,
    with the app that made it."""
    payload = fixture("check_run.rerequested")
    payload["check_run"] |= {"id": check["id"], "name": name or check["name"], "external_id": check["external_id"],
                             "head_sha": check["head_sha"], "conclusion": check["conclusion"],
                             "app": {"id": int(app_id), "slug": "blamingoapp"}}
    payload["check_run"]["check_suite"]["head_sha"] = check["head_sha"]
    return payload


def suite_rerequest(app_id: str = APP_ID) -> dict:
    payload = fixture("check_suite.rerequested")
    payload["check_suite"]["app"] = {"id": int(app_id), "slug": "blamingoapp"}
    return payload


def judges_of(github) -> list[tuple[str, str, str, str]]:
    return [(judge["task"], judge["head"], judge["agent"], judge["model"]) for judge in github.dispatched("judge")]


def test_re_run_on_a_could_not_judge_check_judges_the_head_again_and_its_body_sent_again_is_a_replay(relay):
    signing_key = with_signing_key(relay)
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    # The judge run ends red with no result file: the fake has no result for `judge` yet.
    assert relay.deliver("pull_request", pull_request(f"Blamingo-Task: {task}\n{AGENT_LINES}"))[0] == 202
    [could_not_judge] = completed_checks_on(relay.github, HELLO, HEAD, 1)
    assert could_not_judge["output"]["title"].startswith(COULD_NOT_JUDGE)
    assert RE_RUN in could_not_judge["output"]["summary"] and SPENDS in could_not_judge["output"]["summary"]
    wait_for_stage(relay, token, task, "Sealed")

    relay.github.vault_results["judge"] = judged("Passed", signing_key)
    rerun = rerequest_of(could_not_judge)
    assert relay.deliver("check_run", rerun, "rerun-1") == (202, {"result": "Accepted"})
    passed = completed_checks_on(relay.github, HELLO, HEAD, 2)[-1]
    assert passed["conclusion"] == "success"
    assert SPENDS in passed["output"]["summary"]
    assert wait_for_stage(relay, token, task, "Judged")["result"]["state"] == "Passed"
    assert judges_of(relay.github) == [(task, HEAD, "claude-code", "claude-opus-5-5")] * 2

    # Each judge run can spend an attempt, so the same body under a new delivery id is a replay, as for a pull request.
    assert relay.deliver("check_run", rerun, "rerun-2") == (409, {"result": "ReplayedBody"})
    assert relay.deliver("check_run", rerun, "rerun-1") == (200, {"result": "Duplicate"})
    assert len(relay.github.dispatched("judge")) == 2
    assert not [job for job in relay.store().jobs(repo=HELLO) if job.kind is JobKind.CHECK]


def test_re_run_all_checks_judges_a_linked_head_again_and_neither_a_re_run_while_judging_nor_of_the_review_check_does(relay):
    relay.github.vault_results["judge"] = judged("Passed", with_signing_key(relay))
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    assert relay.deliver("pull_request", pull_request(f"Blamingo-Task: {task}"))[0] == 202
    [passed] = completed_checks_on(relay.github, HELLO, HEAD, 1)
    wait_for_stage(relay, token, task, "Judged")

    # The review check's Re-run looks only for earlier review Check jobs, and a linked pull request has none.
    assert relay.deliver("check_run", rerequest_of(passed, "Blamingo review")) == (200, {"result": "Ignored"})
    assert len(relay.github.dispatched("judge")) == 1

    relay.github.hold_runs = True
    assert relay.deliver("check_suite", suite_rerequest()) == (202, {"result": "Accepted"})
    wait_for(lambda: len(relay.github.dispatched("judge")) == 2, "the judge run of Re-run all checks")
    # The task is Judging, where the connector's `.../changes` is 409, so a Re-run now dispatches nothing.
    assert relay.deliver("check_run", rerequest_of(passed)) == (200, {"result": "Ignored"})
    relay.github.release_runs()
    assert completed_checks_on(relay.github, HELLO, HEAD, 2)[-1]["conclusion"] == "success"
    wait_for_stage(relay, token, task, "Judged")
    assert judges_of(relay.github) == [(task, HEAD, "unknown", "unknown")] * 2
    assert not [job for job in relay.store().jobs(repo=HELLO) if job.kind is JobKind.CHECK]


def test_a_re_run_ignored_while_the_task_is_judging_does_not_block_the_same_press_once_the_run_has_ended(relay):
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    # The judge runs end red with no result file, so each gives the task back as Sealed.
    opened = pull_request(f"Blamingo-Task: {task}")
    assert relay.deliver("pull_request", opened)[0] == 202
    [could_not_judge] = completed_checks_on(relay.github, HELLO, HEAD, 1)
    wait_for_stage(relay, token, task, "Sealed")

    relay.github.hold_runs = True
    assert relay.deliver("pull_request", opened | {"action": "edited"})[0] == 202
    wait_for(lambda: len(relay.github.dispatched("judge")) == 2, "the judge run of the edit")
    rerun = rerequest_of(could_not_judge)
    assert relay.deliver("check_run", rerun, "while-judging") == (200, {"result": "Ignored"})
    relay.github.release_runs()
    completed_checks_on(relay.github, HELLO, HEAD, 2)
    wait_for_stage(relay, token, task, "Sealed")

    # GitHub sends the same body for a second press on the same check run; the first started nothing, so it is taken.
    assert relay.deliver("check_run", rerun, "after-the-run") == (202, {"result": "Accepted"})
    wait_for(lambda: len(relay.github.dispatched("judge")) == 3, "the judge run of the second press")
    completed_checks_on(relay.github, HELLO, HEAD, 3)
    wait_for_stage(relay, token, task, "Sealed")
    assert relay.deliver("check_run", rerun, "replayed") == (409, {"result": "ReplayedBody"})
    assert judges_of(relay.github) == [(task, HEAD, "unknown", "unknown")] * 3


def test_re_run_on_the_check_of_an_older_head_or_of_a_check_run_another_app_made_judges_nothing(relay):
    relay.github.vault_results["judge"] = judged("Passed", with_signing_key(relay))
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    opened = pull_request(f"Blamingo-Task: {task}")
    assert relay.deliver("pull_request", opened)[0] == 202
    [first] = completed_checks_on(relay.github, HELLO, HEAD, 1)
    wait_for_stage(relay, token, task, "Judged")

    # Only the app's own check runs: one another app made, whatever its name, keeps the review check's Re-run.
    assert relay.deliver("check_run", rerequest_of(first, app_id="1")) == (200, {"result": "Ignored"})
    assert relay.deliver("check_suite", suite_rerequest(app_id="1")) == (200, {"result": "Ignored"})
    assert len(relay.github.dispatched("judge")) == 1

    assert relay.deliver("pull_request", pushed(opened, OTHER_HEAD))[0] == 202
    completed_checks_on(relay.github, HELLO, OTHER_HEAD, 1)
    wait_for(lambda: relay.store().task(task).stage.value == "Judged" and len(relay.github.dispatched("judge")) == 2,
             "the newer head to be judged")
    # The task's verdict is the newer head's; a Re-run on the older head's check would replace it and spend an attempt.
    assert relay.deliver("check_run", rerequest_of(first)) == (200, {"result": "Ignored"})
    assert relay.deliver("check_suite", suite_rerequest()) == (200, {"result": "Ignored"})
    assert [judge[1] for judge in judges_of(relay.github)] == [HEAD, OTHER_HEAD]


def test_re_run_on_the_blamingo_check_of_an_ended_task_or_of_a_task_not_found_judges_nothing(relay):
    relay.github.vault_results["judge"] = lambda inputs: {"state": "NoAttemptLeft", "task": inputs["task"],
                                                          "head_commit": inputs["head"], "attempts_used": 3, "attempts_left": 0}
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    opened = pull_request(f"Blamingo-Task: {task}")
    assert relay.deliver("pull_request", opened)[0] == 202
    [ended_check] = completed_checks_on(relay.github, HELLO, HEAD, 1)
    wait_for_stage(relay, token, task, "Ended")
    assert relay.deliver("check_run", rerequest_of(ended_check)) == (200, {"result": "Ignored"})

    assert relay.deliver("pull_request", pushed(pull_request("Blamingo-Task: t-none"), OTHER_HEAD))[0] == 202
    [not_found] = completed_checks_on(relay.github, HELLO, OTHER_HEAD, 1)
    assert not_found["output"]["title"] == "Blamingo task not found"
    assert relay.deliver("check_run", rerequest_of(not_found)) == (200, {"result": "Ignored"})
    assert judges_of(relay.github) == [(task, HEAD, "unknown", "unknown")]


def test_re_run_on_a_review_check_that_a_server_before_decision_213_named_blamingo_queues_a_check_job(harness):
    harness.github.pull_request_files[(HELLO, 2)] = ["README.md"]
    harness.start()
    harness.deliver("pull_request", fixture("pull_request.opened"))
    first = harness.wait_for_state(JobKind.CHECK, HELLO, JobState.SUCCEEDED)
    # No judge job had this head, so the check is not the sealed check whatever its name.
    old_review = rerequest_of(harness.github.check_runs[first.data["check_run_id"]], "Blamingo")
    assert harness.deliver("check_run", old_review) == (202, {"result": "Accepted"})
    checks = wait_for(lambda: [job for job in harness.store().jobs(repo=HELLO) if job.kind is JobKind.CHECK][1:],
                      "the Check job of the Re-run")
    assert [(job.data["number"], job.data["head_sha"]) for job in checks] == [(2, HEAD)]


def test_every_could_not_judge_check_says_the_check_can_be_run_again_and_what_that_spends():
    assert RE_RUN in sealedcheck.cap_reached_check().summary and SPENDS in sealedcheck.cap_reached_check().summary
