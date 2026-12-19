"""A fault of Blamingo's setup is "could not judge", never a failure, and costs the person nothing it need not: a
signing key the server cannot read, and what a could-not-judge check says judges the change again (review of
2026-12-12, A18, A20, A27, B2, B19; issue #670)."""

import pytest
from test_relay import HEAD, VAULT, connector_token, judged, sealed_task, wait_for_stage
from test_sealed_check import pull_request, with_signing_key
from test_server import HELLO
from test_task_binding import done, idle, with_line
from test_task_states import COULD_NOT_JUDGE, POSTED_CANCELLED, check_becomes, judged_with_cause

from blamingo_auditor import jobs
from blamingo_server import sealedcheck
from blamingo_server.states import ATTEMPT_GIVEN_BACK, CheckState, RunTimeLimit, VaultJobFailure
from blamingo_server.store import CheckOutcome

KEY_FILE = (VAULT, "main", "keys/signing.public.pem")
EDIT_JUDGES = "edit this pull request's description"


def test_a_passed_change_whose_signing_key_cannot_be_read_is_could_not_judge_and_an_edit_posts_its_verdict(relay):
    signing_key = with_signing_key(relay)
    public_key = relay.github.files.pop(KEY_FILE)
    relay.github.vault_results["judge"] = judged("Passed", signing_key)
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    opened = pull_request(f"Blamingo-Task: {task}")

    assert relay.deliver("pull_request", opened)[0] == 202
    [check] = done(relay, HEAD, 1)
    output = check["output"]
    assert (check["conclusion"], output["title"]) == ("cancelled", COULD_NOT_JUDGE + "SigningKeyNotRead")
    assert "CertificateRejected" not in output["title"] + output["summary"]
    assert "is not one the vault's signing key issued" not in output["summary"]
    assert "not of the change" in output["summary"] and EDIT_JUDGES in output["summary"]
    wait_for_stage(relay, token, task, "Judged")
    check_becomes(relay, task, CheckOutcome(CheckState.SIGNING_KEY_NOT_READ, "cancelled", None))

    # Still not readable: the edit posts the same could-not-judge check again, and runs nothing.
    assert relay.deliver("pull_request", with_line(opened, f"More.\n\nBlamingo-Task: {task}", "edited", 1)) == (
        202, {"result": "Accepted"})
    assert done(relay, HEAD, 2)[-1]["output"]["title"] == COULD_NOT_JUDGE + "SigningKeyNotRead"

    relay.github.files[KEY_FILE] = public_key
    assert relay.deliver("pull_request", with_line(opened, f"Again.\n\nBlamingo-Task: {task}", "edited", 2)) == (
        202, {"result": "Accepted"})
    newest = done(relay, HEAD, 3)[-1]
    assert (newest["conclusion"], newest["output"]["title"]) == ("success", "Passed: the sealed tests pass")
    check_becomes(relay, task, CheckOutcome(CheckState.POSTED, "success", None))
    idle(relay)
    assert len(relay.github.dispatched("judge")) == 1

    # The verdict is posted: a further edit posts nothing.
    assert relay.deliver("pull_request", with_line(opened, f"Done.\n\nBlamingo-Task: {task}", "edited", 3)) == (
        200, {"result": "Ignored"})


def test_a_signing_key_that_does_not_parse_is_could_not_judge(relay):
    signing_key = with_signing_key(relay)
    relay.github.files[KEY_FILE] = "not a key"
    relay.github.vault_results["judge"] = judged("Failed", signing_key)
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    assert relay.deliver("pull_request", pull_request(f"Blamingo-Task: {task}"))[0] == 202
    [check] = done(relay, HEAD, 1)
    assert (check["conclusion"], check["output"]["title"]) == ("cancelled", COULD_NOT_JUDGE + "SigningKeyNotRead")


@pytest.mark.parametrize("result", [
    lambda key: lambda inputs: {"state": "WorkspaceChangedDuringRun", "task": inputs["task"], "head_commit": inputs["head"],
                                "attempts_used": 1, "attempts_left": 2},
    lambda key: judged_with_cause("CouldNotRun", key, "SubjectDidNotStart"),
], ids=["job fault", "setup cause"])
def test_a_could_not_judge_check_of_a_run_with_a_result_names_only_ways_that_judge_again(relay, result):
    """The judge job has a result, so its head is the task's last judged head, and an edit of the description posts
    the check that is already there (decision 229): the check does not offer it as a way to judge again."""
    relay.github.vault_results["judge"] = result(with_signing_key(relay))
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    opened = pull_request(f"Blamingo-Task: {task}")
    assert relay.deliver("pull_request", opened)[0] == 202
    [check] = done(relay, HEAD, 1)
    summary = check["output"]["summary"]
    assert check["conclusion"] == "cancelled" and "can be judged again" in summary, summary
    assert EDIT_JUDGES not in summary and "push a commit" in summary and "press Re-run on this check" in summary
    check_becomes(relay, task, POSTED_CANCELLED)
    assert relay.deliver("pull_request", with_line(opened, f"More.\n\nBlamingo-Task: {task}", "edited", 1)) == (
        200, {"result": "Ignored"})


def test_a_setup_cause_check_says_whether_the_vault_gave_the_attempt_back():
    given_back = {"state": "CouldNotRun", "verdict": "CouldNotRun", "cause": "SubjectDidNotStart", "attempts_used": 1,
                  "attempts_left": 4, "attempt": "GivenBack"}
    counted = given_back | {"cause": "WireBroken", "attempts_used": 2, "attempts_left": 3}
    counted.pop("attempt")
    said_given_back = sealedcheck.setup_cause_check(given_back, "").summary
    said_counted = sealedcheck.setup_cause_check(counted, "").summary
    assert "gave this run's attempt back, so it spent none. Attempts used: 1. Attempts left: 4." in said_given_back
    assert "counted this run as one of the task's attempts. Attempts used: 2. Attempts left: 3." in said_counted
    for summary in (said_given_back, said_counted):
        assert "like every judge run it spends one" not in summary
    assert ATTEMPT_GIVEN_BACK == jobs.ATTEMPT_GIVEN_BACK


def test_a_failed_run_check_says_when_the_run_may_have_used_an_attempt():
    """The judge counts the attempt before it runs anything, so a run stopped at its time limit may have used one; a
    wrapper state is written with no judge run."""
    stopped = sealedcheck.run_failed_check(VaultJobFailure.VAULT_RUN_ENDED_WITHOUT_RESULT, None, RunTimeLimit.HIT).summary
    wrapper = sealedcheck.run_failed_check(VaultJobFailure.WRAPPER_STATE, "ImageNotBuilt", RunTimeLimit.NOT_HIT).summary
    assert "If the vault's judge had begun before the run ended, it counted one of the task's attempts." in stopped
    assert "The vault's judge did not start, so the run spent no attempt." in wrapper
    for summary in (stopped, wrapper):
        assert "as it was before the run" not in summary and EDIT_JUDGES in summary
