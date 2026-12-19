"""The connector's API and the vault jobs behind it: the real server process, the fake GitHub as the vault repo."""

import hashlib
import json
import re
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from fake_github import RUN_LIST_DELAY
from test_server import HELLO, SPACE, wait_for

from blamingo_auditor import certificate
from blamingo_auditor.verdict import VerdictState

VAULT = "Arunjay4213/blamingo-vault"
VAULT_TOKEN = "gho_fake_vault_token"
BASE = "b" * 40
HEAD = "ec26c3e57ca3a959ca5aad62de7213c562f8c821"
TICKET = "Add deposit(amount) to the account. A deposit adds to the balance. Round cents as the bank does."
REQUIREMENT = "A deposit adds to the balance."
# A person's answers as the connector sends them. `answered_by` is the server's to set, so this one is overwritten.
ANSWERS = {"answered_by": "someone-else", "answers": [{"question": "q1", "choice": "q1c2"}]}
# The body the connector posts once the person confirmed the ticket (decision 230).
CONFIRMED = {"confirmation": "TicketConfirmed", "answers": ANSWERS}


def connector_token(harness, person: str, repo: str, *more: str) -> str:
    made = harness.cli("connector-token", "--person", person, "--repo", repo, *more)
    assert made.returncode == 0, made.stderr
    return made.stdout.strip()


def call(harness, token: str | None, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    headers = {"Content-Type": "application/json"} | ({"Authorization": f"Bearer {token}"} if token else {})
    request = urllib.request.Request(f"http://127.0.0.1:{harness.port}{path}", method=method, headers=headers,
                                     data=json.dumps(body).encode() if body is not None else b"" if method == "POST" else None)
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            status, text = response.status, response.read()
    except urllib.error.HTTPError as e:
        status, text = e.code, e.read()
    assert VAULT_TOKEN.encode() not in text
    return status, json.loads(text or b"null")


def wait_for_stage(harness, token: str, task: str, stage: str) -> dict:
    def reached():
        status, answer = call(harness, token, "GET", f"/connector/tasks/{task}")
        assert status == 200, answer
        return answer if answer["stage"] == stage else None
    return wait_for(reached, f"task {task} to be {stage}")


def ready_for_answers(inputs: dict) -> dict:
    return {"state": "ReadyForAnswers", "task": inputs["task"],
            "questions": [{"id": "q1", "kind": "Choice", "topic": "rounding",
                           "choices": [{"id": "q1c1", "text": "Round half up"}, {"id": "q1c2", "text": "Round half to even"}]}],
            "requirements": [{"sentence": REQUIREMENT, "kind": "Behaviour"}],
            # A key the auditor may add later: the server passes it on as it is.
            "a_key_added_later": {"kept": True}}


def sealed(inputs: dict) -> dict:
    return {"state": "Sealed", "task": inputs["task"], "suite_sha256": "5" * 64,
            "answered_by": json.loads(inputs["answers"])["answered_by"],
            "behaviours": [{"name": "r1", "basis": "Stated", "text": REQUIREMENT}], "unanswered": []}


def judged(state: str, signing_key: str, failed: tuple[str, ...] = (), **certified):
    """What `judge.yml` writes for a change: the verdict `state` and a bound certificate signed with `signing_key`.

    `certified` sets a field of the certificate to other than the run's own: `repo`, `head_commit`, `ticket_id` or
    `verdict`."""
    verdict = state

    def result(inputs: dict) -> dict:
        fields = {"repo": HELLO, "head_commit": inputs["head"], "ticket_id": inputs["task"], "verdict": verdict} | certified
        issued = certificate.issue_bound(
            signing_key, suite_sha256="5" * 64, change_sha256="6" * 64, ticket_id=fields["ticket_id"], agent=inputs["agent"],
            model=inputs["model"], answers=(), verdict=VerdictState(fields["verdict"]), proofs=(),
            issued_at="2026-12-03T12:00:00Z", repo=fields["repo"], base_commit=BASE, head_commit=fields["head_commit"],
            workspace_sha256="7" * 64)
        return {"state": verdict, "task": inputs["task"], "verdict": verdict,
                "feedback": [f"This behaviour failed: {sentence}" for sentence in failed], "failed_behaviours": list(failed),
                "edits_state": "Ran", "unnoticed_edits": [], "attempts_used": 1, "attempts_left": 2, "proofs": [],
                "certificate": json.loads(certificate.to_json(issued))}
    return result


def new_task(harness, token: str, repo: str = HELLO) -> str:
    status, made = call(harness, token, "POST", "/connector/tasks", {"ticket": TICKET, "repo": repo, "base": BASE})
    assert (status, made["stage"]) == (202, "Reading"), made
    return made["task"]


def sealed_task(harness, token: str) -> str:
    """A task of the token's repo, taken through the start and seal runs to Sealed."""
    harness.github.vault_results |= {"start": ready_for_answers, "seal": sealed}
    task = new_task(harness, token)
    wait_for_stage(harness, token, task, "WaitingForAnswers")
    assert call(harness, token, "POST", f"/connector/tasks/{task}/answers", CONFIRMED) == (202, {"stage": "Sealing"})
    wait_for_stage(harness, token, task, "Sealed")
    return task


def test_a_connector_token_is_printed_once_and_only_its_hash_is_kept(relay):
    relay.github.vault_results["start"] = ready_for_answers
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    assert token and token != connector_token(relay, "ann", HELLO)
    assert new_task(relay, token)
    kept = b"".join(path.read_bytes() for path in relay.state.rglob("*") if path.is_file())
    assert token.encode() not in kept and VAULT_TOKEN.encode() not in kept
    assert hashlib.sha256(token.encode()).hexdigest().encode() in kept


def test_a_task_goes_from_reading_to_judged_and_each_result_is_passed_on_as_the_job_wrote_it(relay):
    signing_key, public_key = certificate.generate_keys()
    relay.github.vault_results |= {"start": ready_for_answers, "seal": sealed, "judge": judged("Failed", signing_key, failed=(REQUIREMENT,))}
    relay.github.files[(VAULT, "main", "keys/signing.public.pem")] = public_key
    relay.start()
    token = connector_token(relay, "ann", HELLO, "--replies-fixture", "bank-replies.json")

    task = new_task(relay, token)
    assert re.fullmatch(r"t\d{8}-\d+", task)
    waiting = wait_for_stage(relay, token, task, "WaitingForAnswers")
    [start] = relay.github.dispatched("start")
    assert {k: start[k] for k in ("task", "repo", "base", "ticket", "requested_by", "replies_fixture")} == {
        "task": task, "repo": HELLO, "base": BASE, "ticket": TICKET, "requested_by": "ann", "replies_fixture": "bank-replies.json"}
    assert waiting == {"task": task, "stage": "WaitingForAnswers", "ticket": TICKET, "result": ready_for_answers(start),
                       "ending": "NotEnded", "last_judge_run": "NotRun"}

    assert call(relay, token, "POST", f"/connector/tasks/{task}/answers", CONFIRMED) == (202, {"stage": "Sealing"})
    sealed_answer = wait_for_stage(relay, token, task, "Sealed")
    [seal] = relay.github.dispatched("seal")
    assert (seal["task"], seal["replies_fixture"]) == (task, "bank-replies.json")
    assert json.loads(seal["answers"]) == ANSWERS | {"answered_by": "ann"}
    assert sealed_answer["result"] == sealed(seal)

    change = {"head": HEAD, "agent": "claude-code", "model": "claude-opus-5-5"}
    assert call(relay, token, "POST", f"/connector/tasks/{task}/changes", change) == (202, {"stage": "Judging"})
    judged_answer = wait_for_stage(relay, token, task, "Judged")
    [judge] = relay.github.dispatched("judge")
    assert {k: judge[k] for k in ("task", "head", "agent", "model")} == {"task": task, **change}
    assert judged_answer["result"]["failed_behaviours"] == [REQUIREMENT]
    assert (judged_answer["ending"], judged_answer["last_judge_run"]) == ("NotEnded", "ResultRead")
    assert judged_answer["result"]["certificate"]["head_commit"] == HEAD
    assert {(d["repo"], d["ref"]) for d in relay.github.dispatches} == {(VAULT, "main")}
    assert not [read for read in relay.github.content_reads if read[2].startswith("vault/")]


def test_answers_and_changes_are_refused_with_409_outside_their_stage(relay):
    relay.github.vault_results |= {"start": ready_for_answers, "seal": sealed}
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = new_task(relay, token)
    wait_for_stage(relay, token, task, "WaitingForAnswers")
    change = {"head": HEAD, "agent": "claude-code", "model": "claude-opus-5-5"}
    assert call(relay, token, "POST", f"/connector/tasks/{task}/changes", change)[0] == 409

    # The same answers sent twice at once: the stage is checked and moved in one step, so one of them is refused.
    with ThreadPoolExecutor(2) as pool:
        both = pool.map(lambda _: call(relay, token, "POST", f"/connector/tasks/{task}/answers", CONFIRMED)[0], range(2))
        assert sorted(both) == [202, 409]
    wait_for_stage(relay, token, task, "Sealed")
    assert call(relay, token, "POST", f"/connector/tasks/{task}/answers", CONFIRMED)[0] == 409
    assert relay.github.dispatched("judge") == [] and len(relay.github.dispatched("seal")) == 1


def test_a_token_reaches_only_tasks_of_its_own_repo_and_a_task_id_must_be_a_name(relay):
    relay.github.vault_results["start"] = ready_for_answers
    relay.start()
    hello, space = connector_token(relay, "ann", HELLO), connector_token(relay, "bo", SPACE)
    task = new_task(relay, hello)

    assert call(relay, space, "GET", f"/connector/tasks/{task}")[0] == 404
    assert call(relay, space, "POST", f"/connector/tasks/{task}/answers", {"answers": ANSWERS})[0] == 404
    change = {"head": HEAD, "agent": "claude-code", "model": "claude-opus-5-5"}
    assert call(relay, space, "POST", f"/connector/tasks/{task}/changes", change)[0] == 404
    assert call(relay, space, "POST", "/connector/tasks", {"ticket": TICKET, "repo": HELLO, "base": BASE})[0] == 404
    assert call(relay, hello, "POST", "/connector/tasks", {"ticket": TICKET, "repo": HELLO})[0] == 400
    assert call(relay, hello, "GET", "/connector/tasks/t20260101-999")[0] == 404
    for odd in ("..%2Fvault", "%2E%2E", ".hidden", "t1%00"):
        assert call(relay, hello, "GET", f"/connector/tasks/{odd}")[0] == 400, odd
    assert call(relay, None, "GET", f"/connector/tasks/{task}")[0] == 401
    assert call(relay, "not-a-token", "GET", f"/connector/tasks/{task}")[0] == 401
    wait_for_stage(relay, hello, task, "WaitingForAnswers")
    assert [d["workflow"] for d in relay.github.dispatches] == ["start.yml"]


def test_a_vault_run_that_ends_without_its_result_file_ends_the_task(relay):
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = new_task(relay, token)
    assert wait_for_stage(relay, token, task, "Ended") == {"task": task, "stage": "Ended", "ticket": TICKET, "result": None,
                                                           "ending": "VaultRunEndedWithoutResult", "last_judge_run": "NotRun"}
    listed = relay.cli("tasks")
    assert listed.returncode == 0, listed.stderr
    assert any(task in line and "VaultRunEndedWithoutResult" in line for line in listed.stdout.splitlines())


def test_one_vault_job_runs_at_a_time(relay):
    relay.github.vault_results["start"] = ready_for_answers
    relay.github.hold_runs = True
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    first, second = new_task(relay, token), new_task(relay, token)
    wait_for(lambda: relay.github.dispatches, "the first dispatch")
    lists_at_first = relay.github.run_list_requests
    # The first job is now looking for its run again and again; the second must not be dispatched meanwhile.
    wait_for(lambda: relay.github.run_list_requests >= lists_at_first + RUN_LIST_DELAY + 1, "the first job to look for its run")
    assert len(relay.github.dispatches) == 1

    relay.github.release_runs()
    for task in (first, second):
        wait_for_stage(relay, token, task, "WaitingForAnswers")
    assert [d["runs_in_progress"] for d in relay.github.dispatches] == [0, 0]


def test_a_server_stopped_while_its_run_goes_on_finds_that_run_and_does_not_dispatch_again(relay):
    relay.github.vault_results["start"] = ready_for_answers
    relay.github.hold_runs = True
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = new_task(relay, token)
    wait_for(lambda: relay.github.dispatches, "the dispatch")
    lists_at_dispatch = relay.github.run_list_requests
    # By then the run shows in the list, and the job has seen it in progress.
    wait_for(lambda: relay.github.run_list_requests >= lists_at_dispatch + RUN_LIST_DELAY + 1, "the job to look for its run")
    relay.stop()
    relay.github.release_runs()

    relay.start()
    wait_for_stage(relay, token, task, "WaitingForAnswers")
    assert len(relay.github.dispatched("start")) == 1
