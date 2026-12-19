"""Independent probes of the relay and the sealed check, with inputs the frozen tests do not use."""

import json
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import pytest
from test_relay import (
    BASE,
    HEAD,
    TICKET,
    VAULT_TOKEN,
    call,
    connector_token,
    judged,
    new_task,
    ready_for_answers,
    sealed_task,
    wait_for_stage,
)
from test_sealed_check import blamingo_checks, completed_check, pull_request, with_signing_key
from test_server import HELLO, updated_at, wait_for

from blamingo_auditor import certificate
from blamingo_auditor.verdict import VerdictState

CHANGE = {"head": HEAD, "agent": "claude-code", "model": "claude-opus-5-5"}
OTHER_HEAD = "d" * 40


def judged_with_verdicts(state: str, certified_verdict: str, signing_key: str):
    """A judge result whose `state` is `state` and whose well-signed, bound certificate says `certified_verdict`."""
    def result(inputs: dict) -> dict:
        issued = certificate.issue_bound(
            signing_key, suite_sha256="5" * 64, change_sha256="6" * 64, ticket_id=inputs["task"], agent=inputs["agent"],
            model=inputs["model"], answers=(), verdict=VerdictState(certified_verdict), proofs=(),
            issued_at="2026-12-03T12:00:00Z", repo=HELLO, base_commit=BASE, head_commit=inputs["head"],
            workspace_sha256="7" * 64)
        return {"state": state, "task": inputs["task"], "verdict": state, "failed_behaviours": [], "attempts_used": 1,
                "attempts_left": 2, "proofs": [], "certificate": json.loads(certificate.to_json(issued))}
    return result


def raw_get(harness, token: str, raw_path: str) -> int:
    request = urllib.request.Request(f"http://127.0.0.1:{harness.port}{raw_path}", headers={"Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            status, text = response.status, response.read()
    except urllib.error.HTTPError as e:
        status, text = e.code, e.read()
    assert VAULT_TOKEN.encode() not in text
    return status


@pytest.mark.parametrize(("state", "certified"), [("Passed", "Failed"), ("Failed", "Passed")])
def test_probe_a_result_whose_state_is_not_the_certificates_verdict_is_rejected(relay, state, certified):
    # The frozen "another verdict" case cannot run: `judged("Passed", key, verdict=...)` is a TypeError in the test.
    relay.github.vault_results["judge"] = judged_with_verdicts(state, certified, with_signing_key(relay))
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    assert relay.deliver("pull_request", pull_request(f"Blamingo-Task: {task}"))[0] == 202
    check = completed_check(relay.github)
    assert check["conclusion"] == "failure"
    assert "CertificateRejected" in check["output"]["title"] + check["output"]["summary"]


def test_probe_changes_and_a_linked_pull_request_at_once_dispatch_one_judge(relay):
    relay.github.vault_results["judge"] = judged("Passed", with_signing_key(relay))
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    relay.github.hold_runs = True
    opened = pull_request(f"Blamingo-Task: {task}")
    with ThreadPoolExecutor(6) as pool:
        sent = [pool.submit(call, relay, token, "POST", f"/connector/tasks/{task}/changes", CHANGE) for _ in range(3)]
        sent += [pool.submit(relay.deliver, "pull_request", updated_at(opened, second)) for second in range(3)]
        [future.result() for future in sent]
    wait_for(lambda: relay.github.dispatched("judge"), "the judge run")
    relay.github.release_runs()
    wait_for_stage(relay, token, task, "Judged")
    completed_check(relay.github)
    # Redeliveries and edits of the same head after the verdict spend no attempt.
    for second, action in enumerate(("opened", "reopened", "edited"), start=3):
        assert relay.deliver("pull_request", updated_at(opened, second) | {"action": action})[0] < 300
    assert len(relay.github.dispatched("judge")) == 1
    assert len(blamingo_checks(relay.github)) == 1


def test_probe_a_pull_request_from_a_fork_does_not_spend_the_tasks_attempts(relay):
    """Anyone can open a pull request from a fork and copy a guessable `Blamingo-Task: t<yyyymmdd>-<n>` line."""
    relay.github.vault_results["judge"] = judged("Passed", with_signing_key(relay))
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    from_fork = pull_request(f"Blamingo-Task: {task}")
    from_fork["pull_request"]["head"]["repo"] = {"full_name": "mallory/Hello-World", "fork": True}
    from_fork["pull_request"]["base"] = {"repo": {"full_name": HELLO, "fork": False}}
    relay.deliver("pull_request", from_fork)
    status, answer = call(relay, token, "GET", f"/connector/tasks/{task}")
    assert (status, answer["stage"]) == (200, "Sealed")
    assert relay.github.dispatched("judge") == []


def test_probe_odd_task_paths_never_reach_a_task_or_the_vault(relay):
    relay.github.vault_results["start"] = ready_for_answers
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = new_task(relay, token)
    wait_for_stage(relay, token, task, "WaitingForAnswers")
    odd = ["%252E%252E%252Fvault", "%2e%2e%2fvault%2fsuite", "vault%2Fsealed", f"{task}%2F..%2F..%2Fvault",
           f"{task}%0A", f"{task}%20", f"{task}%00", "t%C4%B11", "a" * 129, f"{task}/..", f"{task}/answers/..",
           f"{task.upper()}", f"%2F{task}"]
    for path in odd:
        assert raw_get(relay, token, f"/connector/tasks/{path}") in (400, 404, 405), path
    assert raw_get(relay, token, f"/connector/tasks/{task}?x=../vault") == 200
    assert not [read for read in relay.github.content_reads if read[2].startswith("vault/")]


def test_probe_a_missing_vault_token_file_ends_the_task_and_the_next_task_goes_on_once_it_is_back(relay):
    relay.github.vault_results["start"] = ready_for_answers
    token_file = relay.key_file.parent / "vault-token"
    token_file.unlink()
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    first = new_task(relay, token)
    assert wait_for_stage(relay, token, first, "Ended")["result"] is None
    token_file.write_text(VAULT_TOKEN + "\n")
    second = new_task(relay, token)
    wait_for_stage(relay, token, second, "WaitingForAnswers")
    [line] = [line for line in relay.cli("tasks").stdout.splitlines() if first in line]
    assert VAULT_TOKEN not in line


def test_probe_tasks_made_at_once_get_distinct_ids(relay):
    relay.github.vault_results["start"] = ready_for_answers
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    with ThreadPoolExecutor(8) as pool:
        made = list(pool.map(lambda _: call(relay, token, "POST", "/connector/tasks",
                                            {"ticket": TICKET, "repo": HELLO, "base": BASE}), range(8)))
    assert [status for status, _ in made] == [202] * 8
    assert len({answer["task"] for _, answer in made}) == 8


def test_probe_a_judge_result_of_another_task_is_never_posted_as_a_success(relay):
    signing_key = with_signing_key(relay)
    other = judged("Passed", signing_key, ticket_id="t20260101-1")
    relay.github.vault_results["judge"] = lambda inputs: other(inputs | {"task": "t20260101-1"})
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    assert relay.deliver("pull_request", pull_request(f"Blamingo-Task: {task}"))[0] == 202
    # The vault job fails on a result of another task, so the task is given back as it was.
    answer = wait_for_stage(relay, token, task, "Sealed")
    assert not [run for run in blamingo_checks(relay.github) if run.get("conclusion") == "success"]
    assert answer["result"]["task"] == task


def test_probe_a_new_head_pushed_while_the_judge_runs_is_judged_once_it_ends(relay):
    relay.github.vault_results["judge"] = judged("Passed", with_signing_key(relay))
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    relay.github.hold_runs = True
    opened = pull_request(f"Blamingo-Task: {task}")
    assert relay.deliver("pull_request", opened)[0] == 202
    wait_for(lambda: relay.github.dispatched("judge"), "the first judge run")
    pushed = opened | {"action": "synchronize"}
    pushed["pull_request"] = opened["pull_request"] | {"head": opened["pull_request"]["head"] | {"sha": OTHER_HEAD}}
    relay.deliver("pull_request", pushed)
    relay.github.release_runs()
    wait_for_stage(relay, token, task, "Judged")
    wait_for(lambda: [j for j in relay.github.dispatched("judge") if j["head"] == OTHER_HEAD],
             "the pull request's latest head to be judged")
