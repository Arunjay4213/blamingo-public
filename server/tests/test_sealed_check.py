"""The check named Blamingo on a pull request that a `Blamingo-Task:` line links to a sealed task."""

import pytest
from test_relay import HEAD, REQUIREMENT, VAULT, call, connector_token, judged, sealed_task, wait_for_stage
from test_server import HELLO, SPACE, fixture, wait_for

from blamingo_auditor import certificate
from blamingo_server.states import JobKind, JobState


def pull_request(description: str) -> dict:
    opened = fixture("pull_request.opened")
    opened["pull_request"]["body"] = description
    assert opened["pull_request"]["head"]["sha"] == HEAD
    return opened


def blamingo_checks(github) -> list[dict]:
    return [run for run in github.check_runs.values() if (run["repo"], run["head_sha"], run["name"]) == (HELLO, HEAD, "Blamingo")]


def completed_check(github) -> dict:
    def done():
        runs = [run for run in blamingo_checks(github) if run.get("status") == "completed"]
        return runs[0] if runs else None
    return wait_for(done, "the Blamingo check to complete")


def with_signing_key(harness) -> str:
    """Puts the vault's public signing key on its `main`, and gives the private half."""
    signing_key, public_key = certificate.generate_keys()
    harness.github.files[(VAULT, "main", "keys/signing.public.pem")] = public_key
    return signing_key


def test_a_linked_pull_request_gets_the_judge_on_its_head_and_a_success_check_posted_as_the_app(relay):
    relay.github.vault_results["judge"] = judged("Passed", with_signing_key(relay))
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)

    relay.github.hold_runs = True
    description = f"Adds deposits.\n\nBlamingo-Task: {task}\nBlamingo-Agent: claude-code\nBlamingo-Model: claude-opus-5-5\n"
    assert relay.deliver("pull_request", pull_request(description)) == (202, {"result": "Accepted"})
    wait_for(lambda: relay.github.dispatched("judge"), "the judge run")
    # The description edited while the judge runs: the task is Judging, so nothing more is dispatched.
    assert relay.deliver("pull_request", pull_request(description) | {"action": "edited"})[0] < 300
    relay.github.release_runs()
    check = completed_check(relay.github)
    judged_answer = wait_for_stage(relay, token, task, "Judged")
    [judge] = relay.github.dispatched("judge")
    assert {k: judge[k] for k in ("task", "head", "agent", "model")} == {
        "task": task, "head": HEAD, "agent": "claude-code", "model": "claude-opus-5-5"}
    assert check["conclusion"] == "success"
    assert judged_answer["result"]["certificate"]["signature"] in check["output"]["text"]
    assert len(blamingo_checks(relay.github)) == 1


def test_a_failed_change_gets_a_failure_check_naming_the_failed_behaviour_and_an_unnamed_agent_is_unknown(relay):
    relay.github.vault_results["judge"] = judged("Failed", with_signing_key(relay), failed=(REQUIREMENT,))
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)

    assert relay.deliver("pull_request", pull_request(f"Blamingo-Task: {task}"))[0] == 202
    check = completed_check(relay.github)
    [judge] = relay.github.dispatched("judge")
    assert (judge["agent"], judge["model"]) == ("unknown", "unknown")
    assert check["conclusion"] == "failure"
    assert REQUIREMENT in check["output"]["summary"]


@pytest.mark.parametrize("certified", [
    {"signed_by": "another key"}, {"head_commit": "c" * 40}, {"ticket_id": "t20260101-1"}, {"repo": SPACE},
    {"verdict": "Failed"},
], ids=["another key", "another head", "another task", "another repo", "another verdict"])
def test_a_certificate_that_does_not_verify_is_posted_as_a_failure_named_certificate_rejected(relay, certified):
    signing_key = with_signing_key(relay)
    if certified.pop("signed_by", None):
        signing_key, _ = certificate.generate_keys()
    # Each certificate is well signed, by the vault's key unless said otherwise, and is not the one of this run.
    relay.github.vault_results["judge"] = judged("Passed", signing_key, **certified)
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)

    assert relay.deliver("pull_request", pull_request(f"Blamingo-Task: {task}"))[0] == 202
    check = completed_check(relay.github)
    assert check["conclusion"] == "failure"
    assert "CertificateRejected" in check["output"]["title"] + check["output"]["summary"]
    wait_for_stage(relay, token, task, "Judged")
    [line] = [line for line in relay.cli("tasks").stdout.splitlines() if task in line]
    assert "CertificateRejected" in line


def test_without_an_installation_on_the_repo_nothing_is_posted_and_the_task_records_why(relay):
    relay.github.vault_results["judge"] = judged("Passed", with_signing_key(relay))
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)

    change = {"head": HEAD, "agent": "claude-code", "model": "claude-opus-5-5"}
    assert call(relay, token, "POST", f"/connector/tasks/{task}/changes", change)[0] == 202
    wait_for_stage(relay, token, task, "Judged")
    listed = relay.cli("tasks")
    assert listed.returncode == 0, listed.stderr
    [line] = [line for line in listed.stdout.splitlines() if task in line]
    assert "CheckNotPosted" in line and "NotInstalled" in line
    assert relay.github.check_runs == {}


def test_a_pull_request_without_the_task_line_keeps_the_earlier_review_check_and_another_repo_cannot_link(relay):
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)

    # A pull request of another repo cannot link to this repo's task.
    elsewhere = pull_request(f"Blamingo-Task: {task}")
    elsewhere["repository"]["full_name"] = SPACE
    assert relay.deliver("pull_request", elsewhere)[0] < 300
    unlinked = pull_request("A change with no line for Blamingo.")
    assert relay.deliver("pull_request", unlinked) == (202, {"result": "Accepted"})
    job = relay.wait_for_state(JobKind.CHECK, HELLO, JobState.SUCCEEDED)
    check = relay.github.check_runs[job.data["check_run_id"]]
    assert (check["name"], check["head_sha"], check["conclusion"]) == ("Blamingo review", HEAD, "neutral")
    assert blamingo_checks(relay.github) == []
    assert relay.github.dispatched("judge") == []
