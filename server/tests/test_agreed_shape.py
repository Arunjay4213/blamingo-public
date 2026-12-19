"""The agreed shape (#352, section 7): `POST /connector/tasks` takes an optional `shape` and `start.yml` gets its JSON
text; a judge's AgreedShapeMissing is a verdict on the change and a `failure` check; the new open-result keys pass on
untouched."""

import json

import pytest
from test_relay import (
    BASE,
    CONFIRMED,
    HEAD,
    TICKET,
    call,
    connector_token,
    judged,
    new_task,
    ready_for_answers,
    sealed,
    sealed_task,
    wait_for_stage,
)
from test_sealed_check import pull_request, with_signing_key
from test_server import HELLO
from test_task_states import POSTED_FAILURE, check_becomes, completed_checks_on

from blamingo_server import sealedcheck
from blamingo_server.relay import SHAPE_FORM_ERROR, SHAPE_TOO_LONG_ERROR, SIGNATURE_MAX_CHARS
from blamingo_server.states import JudgeRunState, TaskEnding

SHAPE = [{"name": "bank.Account.deposit", "kind": "method", "signature": "(self, amount: int) -> None", "change": "New"},
         {"name": "bank.round_cents", "kind": "function", "signature": "(value, mode='bank')", "change": "Changed"},
         {"name": "bank.Ledger", "kind": "class", "signature": "", "change": "New"}]
ENTRY = SHAPE[0]
# Text that must never come back in an answer: a 400 says what the form is, never what was sent.
MARKER = "zz-sent-text-zz"
BAD_SHAPES = {
    "a text": MARKER,
    "an object": {"name": MARKER},
    "a number": 3,
    "21 entries": [ENTRY | {"name": f"bank.f{i}{MARKER}"} for i in range(21)],
    "an entry not an object": [MARKER],
    "a key missing": [{k: v for k, v in ENTRY.items() if k != "change"} | {"name": MARKER}],
    "a key more": [ENTRY | {"note": MARKER}],
    "an empty name": [ENTRY | {"name": " ", "signature": MARKER}],
    "a name not a text": [ENTRY | {"name": [MARKER]}],
    "a path for a name": [ENTRY | {"name": "../../vault/x", "signature": MARKER}],
    "a name with an empty part": [ENTRY | {"name": "bank..deposit", "signature": MARKER}],
    "a name with a space": [ENTRY | {"name": "bank.de posit", "signature": MARKER}],
    "a name not ASCII": [ENTRY | {"name": "bank.dépôt", "signature": MARKER}],
    "a name ending in a dot": [ENTRY | {"name": "bank.", "signature": MARKER}],
    "a name with a line break at its end": [ENTRY | {"name": "bank.deposit\n", "signature": MARKER}],
    "a name of 201 characters": [ENTRY | {"name": "bank." + "d" * 196, "signature": MARKER}],
    "another kind": [ENTRY | {"kind": MARKER}],
    "a kind in other case": [ENTRY | {"kind": "Function", "name": MARKER}],
    "a kind not a text": [ENTRY | {"kind": [MARKER]}],
    "another change": [ENTRY | {"change": MARKER}],
    "a change not a text": [ENTRY | {"change": {"New": MARKER}}],
    "a signature of 301 characters": [ENTRY | {"signature": "(" + MARKER + "x" * (299 - len(MARKER)) + ")"}],
    "a signature not a text": [ENTRY | {"signature": {"text": MARKER}}],
}


def shape_missing(inputs: dict) -> dict:
    """What `judge.yml` writes for a change that lacks the agreed shape: the sealed tests did not run."""
    return {"state": "AgreedShapeMissing", "task": inputs["task"], "head_commit": inputs["head"], "spend_usd": 0,
            "shape_missing": [{"name": "bank.Account.deposit", "difference": "NameMissing", "detail": "The change has no such name."},
                              {"name": "bank.round_cents", "difference": "SignatureDiffers",
                               "detail": "Its parameters are (value) where (value, mode='bank') was agreed."}]}


def post_task(relay, token: str, **more) -> tuple[int, dict]:
    return call(relay, token, "POST", "/connector/tasks", {"ticket": TICKET, "repo": HELLO, "base": BASE} | more)


def test_a_task_with_a_shape_dispatches_start_with_its_json_text_and_keeps_it_with_the_task(relay):
    relay.github.vault_results["start"] = ready_for_answers
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    longest = [ENTRY | {"name": f"bank.f{i:02}" + "n" * 192, "signature": "(" + "a" * 298 + ")"} for i in range(20)]
    assert {len(entry["name"]) for entry in longest} == {200}
    proposals = {"no key": ({}, ""), "null": ({"shape": None}, ""), "an empty list": ({"shape": []}, []),
                 "three entries": ({"shape": SHAPE}, SHAPE), "20 entries of 300 characters": ({"shape": longest}, longest)}
    tasks = {}
    for name, (more, _) in proposals.items():
        status, made = post_task(relay, token, **more)
        assert (status, made["stage"]) == (202, "Reading"), (name, made)
        tasks[name] = made["task"]
    for task in tasks.values():
        wait_for_stage(relay, token, task, "WaitingForAnswers")

    sent = {start["task"]: start["shape"] for start in relay.github.dispatched("start")}
    for name, (_, expected) in proposals.items():
        text = sent[tasks[name]]
        assert (text if expected == "" else json.loads(text)) == expected, name
        assert relay.store().task(tasks[name]).shape == text, name


def test_a_shape_not_of_the_contracts_form_is_400_with_a_fixed_message_and_starts_nothing(relay):
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    for name, shape in BAD_SHAPES.items():
        assert post_task(relay, token, shape=shape) == (400, {"error": SHAPE_FORM_ERROR}), name
    assert MARKER not in SHAPE_FORM_ERROR
    assert relay.store().tasks() == [] and relay.github.dispatches == []


def shape_of_bytes(size: int) -> list[dict]:
    """20 entries of names of 200 characters and signatures of at most 300 characters, mostly of 4-byte characters,
    whose JSON text as the server sends it is `size` bytes."""
    shape = [ENTRY | {"name": f"bank.f{i:02}" + "n" * 192, "signature": ""} for i in range(20)]
    left = size - len(json.dumps(shape, ensure_ascii=False).encode())
    for entry in shape:
        wide = min(SIGNATURE_MAX_CHARS, left // 4)
        narrow = min(SIGNATURE_MAX_CHARS - wide, left - 4 * wide)
        entry["signature"] = "\N{GRINNING FACE}" * wide + "a" * narrow
        left -= 4 * wide + narrow
    assert len(json.dumps(shape, ensure_ascii=False).encode()) == size
    return shape


def test_a_shape_whose_json_text_is_over_20000_bytes_is_400_and_one_of_20000_is_dispatched(relay):
    relay.github.vault_results["start"] = ready_for_answers
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    assert post_task(relay, token, shape=shape_of_bytes(20001)) == (400, {"error": SHAPE_TOO_LONG_ERROR})
    assert relay.github.dispatches == [] and relay.store().tasks() == []

    status, made = post_task(relay, token, shape=shape_of_bytes(20000))
    assert status == 202, made
    wait_for_stage(relay, token, made["task"], "WaitingForAnswers")
    [start] = relay.github.dispatched("start")
    assert len(start["shape"].encode()) == 20000
    assert json.loads(start["shape"]) == shape_of_bytes(20000)


def test_a_change_that_lacks_the_agreed_shape_is_judged_and_gets_a_failure_check_naming_each_name(relay):
    signing_key = with_signing_key(relay)
    relay.github.vault_results["judge"] = shape_missing
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    assert relay.deliver("pull_request", pull_request(f"Blamingo-Task: {task}"))[0] == 202

    [check] = completed_checks_on(relay.github, HELLO, HEAD, 1)
    answer = wait_for_stage(relay, token, task, "Judged")
    assert answer["result"] == shape_missing({"task": task, "head": HEAD})
    assert check["conclusion"] == "failure"
    assert check["output"]["title"] == "AgreedShapeMissing: the change lacks the agreed shape"
    summary = check["output"]["summary"]
    assert "\n    bank.Account.deposit (NameMissing): The change has no such name.\n" in summary
    assert "\n    bank.round_cents (SignatureDiffers): Its parameters are (value) where (value, mode='bank') was agreed.\n" in summary
    assert "CertificateRejected" not in summary
    check_becomes(relay, task, POSTED_FAILURE)
    kept = relay.store().task(task)
    assert (kept.ending, kept.last_judge_run) == (TaskEnding.NOT_ENDED, JudgeRunState.RESULT_READ)

    # The task is Judged, so another change can be judged.
    relay.github.vault_results["judge"] = judged("Passed", signing_key)
    assert call(relay, token, "POST", f"/connector/tasks/{task}/changes",
                {"head": "d" * 40, "agent": "claude-code", "model": "claude-opus-5-5"}) == (202, {"stage": "Judging"})
    assert wait_for_stage(relay, token, task, "Judged")["result"]["state"] == "Passed"


def test_names_the_change_lacks_are_shown_inert_whatever_they_hold():
    hostile = "@octocat closes #1 <b>x</b>\n```\n[a](https://example.com)"
    result = {"state": "AgreedShapeMissing", "task": "t20261203-1",
              "shape_missing": [{"name": hostile, "difference": "NameMissing", "detail": "Missing."}, "bank.plain", 7]}
    shown = sealedcheck.sealed_check(result, "", HELLO, HEAD, "t20261203-1")
    assert (shown.state, shown.conclusion, shown.text) == ("Posted", "failure", "")
    code = [line for line in shown.summary.splitlines() if line.startswith("    ")]
    assert code == ["    @octocat closes #1 <b>x</b> ``` [a](https://example.com) (NameMissing): Missing.", "    bank.plain", "    7"]
    assert all(line.startswith("    ") for line in shown.summary.splitlines() if "octocat" in line)


@pytest.mark.parametrize("listed", [None, "bank.f", {"name": "bank.f"}, []], ids=["missing", "a text", "an object", "empty"])
def test_a_shape_missing_result_with_no_list_of_names_is_still_a_failure_check(listed):
    result = {"state": "AgreedShapeMissing", "task": "t20261203-1"} | ({} if listed is None else {"shape_missing": listed})
    shown = sealedcheck.sealed_check(result, "", HELLO, HEAD, "t20261203-1")
    assert (shown.state, shown.conclusion) == ("Posted", "failure")
    assert "The judge's result names none." in shown.summary


def test_shape_faults_and_skipped_behaviours_pass_on_untouched(relay):
    faults = [{"name": "bank.Deposit", "fault": "NotTheNamingHabit", "detail": "Classes here are CapWords; this is a method."},
              {"name": "bank.gone", "fault": "ChangedNameNotAtBase", "detail": "The base code has no bank.gone."}]
    skipped = ["A deposit of a negative amount is refused."]
    signing_key = with_signing_key(relay)
    relay.github.vault_results |= {
        "start": lambda inputs: ready_for_answers(inputs) | {"shape_faults": faults},
        "seal": lambda inputs: sealed(inputs) | {"shape_faults": faults},
        "judge": lambda inputs: judged("Failed", signing_key)(inputs) | {"skipped_behaviours": skipped}}
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = new_task(relay, token)
    assert wait_for_stage(relay, token, task, "WaitingForAnswers")["result"]["shape_faults"] == faults
    assert call(relay, token, "POST", f"/connector/tasks/{task}/answers", CONFIRMED) ==(202, {"stage": "Sealing"})
    assert wait_for_stage(relay, token, task, "Sealed")["result"]["shape_faults"] == faults

    assert relay.deliver("pull_request", pull_request(f"Blamingo-Task: {task}"))[0] == 202
    [check] = completed_checks_on(relay.github, HELLO, HEAD, 1)
    assert wait_for_stage(relay, token, task, "Judged")["result"]["skipped_behaviours"] == skipped
    assert check["conclusion"] == "failure"
    assert check["output"]["title"] == "Failed: the sealed tests did not pass this change"
