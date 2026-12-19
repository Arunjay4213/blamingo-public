"""Inputs of the relay and the sealed check that are not the shape the contract names."""

import hashlib
import hmac
import json
import urllib.error
import urllib.request
import uuid

import pytest
from test_agreed_shape import ENTRY
from test_relay import (
    ANSWERS,
    BASE,
    HEAD,
    TICKET,
    call,
    connector_token,
    new_task,
    ready_for_answers,
    sealed_task,
    wait_for_stage,
)
from test_sealed_check import pull_request
from test_server import HELLO, SECRET

from blamingo_server import sealedcheck
from blamingo_server.relay import CONFIRMATION_ERROR, LONE_SURROGATE_ERROR, TOO_DEEP_ERROR
from blamingo_server.states import JobKind

# `json.dumps` writes it as the JSON escape \ud800 with no low surrogate after it: not text, and with no UTF-8 form.
LONE = "\ud800"
# Text that must never come back in an answer.
MARKER = "zz-sent-text-zz"
REFUSED = (400, {"error": LONE_SURROGATE_ERROR})
# Deeper than Python's JSON parser goes, which raises RecursionError; 200 KB, within the listener's 1 MB.
DEEP = "[" * 100_000 + "]" * 100_000
NOT_DOCUMENTED = (400, {"error": "payload does not have the documented shape"})


def answer_of(request: urllib.request.Request) -> tuple[int, dict]:
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def post_text(harness, token: str, path: str, text: str) -> tuple[int, dict]:
    """A POST to the connector whose body is `text` as it is, which `call` cannot send: it writes its body with
    `json.dumps`, which cannot write a value nested this deep."""
    return answer_of(urllib.request.Request(f"http://127.0.0.1:{harness.port}{path}", data=text.encode(), method="POST",
                                            headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"}))


def deliver_text(harness, event: str, text: str) -> tuple[int, dict]:
    """A signed delivery whose body is `text` as it is, for the same reason as `post_text`."""
    body = text.encode()
    return answer_of(urllib.request.Request(f"http://127.0.0.1:{harness.port}/webhook", data=body, method="POST", headers={
        "Content-Type": "application/json", "X-GitHub-Event": event, "X-GitHub-Delivery": str(uuid.uuid4()),
        "X-Hub-Signature-256": "sha256=" + hmac.new(SECRET, body, hashlib.sha256).hexdigest()}))


@pytest.mark.parametrize("head", ["main", HEAD[:12], HEAD.upper(), HEAD + "\n"])
def test_a_change_whose_head_is_not_a_commit_is_400_and_judges_nothing(relay, head):
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    change = {"head": head, "agent": "claude-code", "model": "claude-opus-5-5"}
    assert call(relay, token, "POST", f"/connector/tasks/{task}/changes", change)[0] == 400
    assert not relay.github.dispatched("judge")


def test_list_keys_of_another_type_still_give_a_check():
    result = {"state": "Failed", "task": "t20261203-1", "failed_behaviours": 3, "unnoticed_edits": {"a": 1}}
    shown = sealedcheck.sealed_check(result, "", HELLO, HEAD, "t20261203-1")
    assert shown.conclusion == "failure"
    assert "CertificateRejected" in shown.title + shown.summary


def test_the_lone_surrogate_error_echoes_nothing():
    assert LONE not in LONE_SURROGATE_ERROR and MARKER not in LONE_SURROGATE_ERROR


def test_a_new_task_with_a_lone_surrogate_in_any_text_is_400_and_nothing_is_stored_or_dispatched(relay):
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = {"ticket": TICKET, "repo": HELLO, "base": BASE}
    for name, body in {"ticket": task | {"ticket": TICKET + LONE + MARKER},
                       "repo": task | {"repo": HELLO + LONE},
                       "base": task | {"base": LONE + MARKER},
                       "shape": task | {"shape": [ENTRY | {"signature": f"(x='{LONE}{MARKER}')"}]},
                       "a key": task | {MARKER + LONE: "x"}}.items():
        assert call(relay, token, "POST", "/connector/tasks", body) == REFUSED, name
    assert relay.store().tasks() == [] and relay.store().jobs() == []


def test_answers_with_a_lone_surrogate_are_400_and_the_task_still_waits_for_them(relay):
    relay.github.vault_results["start"] = ready_for_answers
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = new_task(relay, token)
    wait_for_stage(relay, token, task, "WaitingForAnswers")
    for name, answers in {"a choice": ANSWERS | {"answers": [{"question": "q1", "choice": "q1c2" + LONE + MARKER}]},
                          "a key": ANSWERS | {MARKER + LONE: "x"}}.items():
        assert call(relay, token, "POST", f"/connector/tasks/{task}/answers", {"answers": answers}) == REFUSED, name
    assert relay.store().task(task).stage == "WaitingForAnswers"
    assert [job.data["job"] for job in relay.store().jobs()] == ["start"]


def test_answers_without_the_persons_confirmation_of_the_ticket_are_400_and_seal_nothing(relay):
    relay.github.vault_results["start"] = ready_for_answers
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = new_task(relay, token)
    assert wait_for_stage(relay, token, task, "WaitingForAnswers")["ticket"] == TICKET
    refused = (400, {"error": CONFIRMATION_ERROR})
    for name, body in {"no confirmation": {"answers": ANSWERS},
                       "a confirmation inside the answers": {"answers": ANSWERS | {"confirmation": "TicketConfirmed"}},
                       "another value": {"confirmation": "Yes, seal it", "answers": ANSWERS},
                       "not a text": {"confirmation": ["TicketConfirmed"], "answers": ANSWERS}}.items():
        assert call(relay, token, "POST", f"/connector/tasks/{task}/answers", body) == refused, name
    assert call(relay, token, "POST", f"/connector/tasks/{task}/answers", {"confirmation": "TicketConfirmed"})[0] == 400
    assert relay.store().task(task).stage == "WaitingForAnswers"
    assert [job.data["job"] for job in relay.store().jobs()] == ["start"]


def test_a_ticket_the_person_does_not_confirm_ends_the_task_and_seals_nothing(relay):
    relay.github.vault_results["start"] = ready_for_answers
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = new_task(relay, token)
    wait_for_stage(relay, token, task, "WaitingForAnswers")
    not_confirmed = {"confirmation": "TicketNotConfirmed"}
    assert call(relay, token, "POST", f"/connector/tasks/{task}/answers", not_confirmed) == (202, {"stage": "Ended"})
    ended = call(relay, token, "GET", f"/connector/tasks/{task}")[1]
    assert (ended["stage"], ended["ending"], ended["ticket"]) == ("Ended", "TicketNotConfirmed", TICKET)
    confirmed = {"confirmation": "TicketConfirmed", "answers": ANSWERS}
    for body in (confirmed, not_confirmed):
        assert call(relay, token, "POST", f"/connector/tasks/{task}/answers", body)[0] == 409
    assert [job.data["job"] for job in relay.store().jobs()] == ["start"]
    assert relay.github.dispatched("seal") == []


def test_a_change_with_a_lone_surrogate_in_any_text_is_400_and_judges_nothing(relay):
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    change = {"head": HEAD, "agent": "claude-code", "model": "claude-opus-5-5"}
    for name, body in {"head": change | {"head": HEAD[:39] + LONE},
                       "agent": change | {"agent": "claude-code" + LONE + MARKER},
                       "model": change | {"model": LONE + MARKER}}.items():
        assert call(relay, token, "POST", f"/connector/tasks/{task}/changes", body) == REFUSED, name
    assert relay.store().task(task).stage == "Sealed"
    assert [job.data["job"] for job in relay.store().jobs()] == ["start", "seal"]


def test_a_linked_pull_request_with_a_lone_surrogate_in_a_line_is_400_and_nothing_is_recorded(relay):
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    deliveries = len(relay.store().deliveries())
    lines = {"Blamingo-Task": task, "Blamingo-Agent": "claude-code", "Blamingo-Model": "claude-opus-5-5"}
    for key in lines:
        description = "".join(f"{k}: {v}{LONE if k == key else ''}\n" for k, v in lines.items())
        assert relay.deliver("pull_request", pull_request(description)) == (
            400, {"error": "payload does not have the documented shape"}), key
    assert len(relay.store().deliveries()) == deliveries
    assert [job.kind for job in relay.store().jobs()] == [JobKind.VAULT, JobKind.VAULT]
    assert relay.store().task(task).stage == "Sealed"


def test_the_too_deep_error_echoes_nothing():
    assert "[" not in TOO_DEEP_ERROR and MARKER not in TOO_DEEP_ERROR


def test_a_connector_body_nested_too_deep_is_400_on_every_route_and_nothing_is_stored_or_dispatched(relay):
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    fields = f'"repo": "{HELLO}", "base": "{BASE}", "ticket": "{MARKER}"'
    for path, text in [("/connector/tasks", DEEP),
                       ("/connector/tasks", f'{{{fields}, "shape": {DEEP}}}'),
                       (f"/connector/tasks/{task}/answers", f'{{"answers": {{"note": {DEEP}}}}}'),
                       (f"/connector/tasks/{task}/changes", f'{{"head": "{HEAD}", "agent": {DEEP}, "model": "m"}}')]:
        assert post_text(relay, token, path, text) == (400, {"error": TOO_DEEP_ERROR}), (path, text[:30])
    assert relay.health()[0] == 200
    assert relay.store().task(task).stage == "Sealed"
    assert [job.data["job"] for job in relay.store().jobs()] == ["start", "seal"]


def test_a_delivery_nested_too_deep_is_400_and_nothing_is_recorded(relay):
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    deliveries = len(relay.store().deliveries())
    linked = json.dumps(pull_request(f"Blamingo-Task: {task}\n"))
    assert deliver_text(relay, "pull_request", linked[:-1] + f', "deep": {DEEP}}}') == NOT_DOCUMENTED
    assert relay.health()[0] == 200
    assert len(relay.store().deliveries()) == deliveries
    assert [job.data["job"] for job in relay.store().jobs()] == ["start", "seal"]
