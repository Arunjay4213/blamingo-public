"""The review of 2026-12-12, A16: a Passed verdict whose judge found a rule of the ticket that did not hold on the
change's code is posted `action_required`, titled so, and the finding is taken only as the certificate signs it."""

import json

import pytest
from test_relay import BASE, HELLO, connector_token, sealed_task
from test_sealed_check import completed_check, pull_request, with_signing_key

from blamingo_auditor import certificate
from blamingo_auditor.prove import Level
from blamingo_auditor.verdict import VerdictCause, VerdictState
from blamingo_server import sealedcheck

RULE = "The fee is never more than 100."
NOT_HELD = [{"behaviour": "R2", "rule": RULE, "function": "fees.fee",
             "inputs": [{"arguments": [547], "answer": {"returned": 549}},
                        {"arguments": ["`</code>\n# heading"], "answer": {"raised": "ValueError"}}]}]


def result_of(signing_key: str, repo: str, head: str, task: str, *, certified: certificate.RuleOnInputs,
              told: dict) -> dict:
    record = certificate.ProofRecord("blamingo_rule", "4" * 64, certificate.LeanCheck.Rejected,
                                     certificate.RuleLevel(RULE, Level.BehaviourTested, on_inputs=certified))
    issued = certificate.issue_bound(
        signing_key, suite_sha256="5" * 64, change_sha256="6" * 64, ticket_id=task, agent="a", model="m", answers=(),
        verdict=VerdictState.Passed, proofs=(record,), issued_at="2026-12-12T12:00:00Z", repo=repo,
        base_commit=BASE, head_commit=head, workspace_sha256="7" * 64, cause=VerdictCause.Ran)
    return {"state": "Passed", "cause": "Ran", "task": task, "verdict": "Passed", "failed_behaviours": [],
            "unnoticed_edits": [], "attempts_used": 1, "attempts_left": 2,
            "proofs": [{"behaviour": "R2", "level": "BehaviourTested", "detail": "fees.fee is at BehaviourTested."}],
            "certificate": json.loads(certificate.to_json(issued))} | told


def check_of(certified: certificate.RuleOnInputs, told: dict) -> sealedcheck.SealedCheck:
    signing_key, public_key = certificate.generate_keys()
    result = result_of(signing_key, "o/r", "c" * 40, "t20261212-1", certified=certified, told=told)
    return sealedcheck.sealed_check(result, public_key, "o/r", "c" * 40, "t20261212-1")


def test_a_passed_change_with_a_rule_that_did_not_hold_is_action_required_and_names_the_rule_and_its_inputs():
    shown = check_of(certificate.RuleOnInputs.DidNotHold,
                     {"rules_on_inputs": "RuleDidNotHold", "rules_not_held": NOT_HELD})

    assert (shown.state, shown.conclusion) == ("Posted", "action_required")
    assert shown.title == "A rule of the ticket did not hold on this change: a person must look"
    assert "The sealed tests' verdict on this change: Passed." in shown.summary
    assert "    Rule: The fee is never more than 100." in shown.summary
    assert "    fees.fee(547) gave {\"returned\": 549}" in shown.summary
    # Text the change shaped stays inside an indented code block: its line break is not a line of the summary.
    assert "\n# heading" not in shown.summary
    assert "evidence, not proof" in shown.summary


@pytest.mark.parametrize("certified,told", [
    (certificate.RuleOnInputs.DidNotHold, {}),
    (certificate.RuleOnInputs.DidNotHold, {"rules_on_inputs": "NoneDidNotHold", "rules_not_held": []}),
    (certificate.RuleOnInputs.NotFoundBroken, {"rules_on_inputs": "RuleDidNotHold", "rules_not_held": NOT_HELD}),
], ids=["the key dropped", "the result says none", "the certificate records none"])
def test_a_result_that_disagrees_with_its_certificate_about_a_rule_that_did_not_hold_is_rejected(certified, told):
    shown = check_of(certified, told)

    assert (shown.state, shown.conclusion) == ("CertificateRejected", "failure")


def test_a_passed_change_whose_certificate_records_no_rule_that_did_not_hold_is_a_success():
    for told in ({}, {"rules_on_inputs": "NoneDidNotHold", "rules_not_held": []}):
        assert check_of(certificate.RuleOnInputs.NotFoundBroken, told).conclusion == "success"


def test_the_check_is_posted_on_the_pull_request_as_action_required(relay):
    signing_key = with_signing_key(relay)
    relay.github.vault_results["judge"] = lambda inputs: result_of(
        signing_key, HELLO, inputs["head"], inputs["task"], certified=certificate.RuleOnInputs.DidNotHold,
        told={"rules_on_inputs": "RuleDidNotHold", "rules_not_held": NOT_HELD})
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)

    assert relay.deliver("pull_request", pull_request(f"Blamingo-Task: {task}"))[0] == 202
    check = completed_check(relay.github)

    assert check["conclusion"] == "action_required"
    assert check["output"]["title"] == "A rule of the ticket did not hold on this change: a person must look"
    assert f"This check is for task {task}." in check["output"]["summary"]
