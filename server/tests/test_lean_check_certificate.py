"""Issue #600: the check named Blamingo takes a judge's certificate whose proof records carry `lean_check`, and one
issued before, whose records carry `state`. The older one is the real certificate of the paid judge-again of PR #461
(`experiments/lean-check-461-2026-12-08`), signed again here with a key made in the test, as its run's key was not
kept."""

import base64
import json
from pathlib import Path

from cryptography.hazmat.primitives import serialization

from blamingo_auditor import certificate
from blamingo_auditor.prove import Level
from blamingo_auditor.vault import canonical_json
from blamingo_auditor.verdict import VerdictCause, VerdictState
from blamingo_server import sealedcheck

OLD_RESULT = Path(__file__).resolve().parents[2] / "experiments/lean-check-461-2026-12-08/judge-again/judge-again-judge.json"


def signed(unsigned: dict, private_pem: str) -> dict:
    key = serialization.load_pem_private_key(private_pem.encode("ascii"), password=None)
    return unsigned | {"signature": base64.b64encode(key.sign(canonical_json(unsigned))).decode("ascii")}


def check_of(stored: dict, public_pem: str) -> sealedcheck.SealedCheck:
    result = {"state": stored["verdict"], "cause": stored["cause"], "task": stored["ticket_id"], "verdict": stored["verdict"],
              "failed_behaviours": [], "unnoticed_edits": [], "attempts_used": 1, "attempts_left": 2, "proofs": [],
              "certificate": stored}
    return sealedcheck.sealed_check(result, public_pem, stored["repo"], stored["head_commit"], stored["ticket_id"])


def test_a_passed_change_whose_certificate_has_lean_check_gets_a_success_check():
    private_pem, public_pem = certificate.generate_keys()
    record = certificate.ProofRecord("blamingo_rule", "4" * 64, certificate.LeanCheck.Accepted,
                                     certificate.RuleLevel("A rule.", Level.Proved))
    issued = certificate.issue_bound(
        private_pem, suite_sha256="5" * 64, change_sha256="6" * 64, ticket_id="t20261209-1", agent="a", model="m",
        answers=(), verdict=VerdictState.Passed, proofs=(record,), issued_at="2026-12-09T12:00:00Z", repo="o/r",
        base_commit="b" * 40, head_commit="c" * 40, workspace_sha256="7" * 64, cause=VerdictCause.Ran)
    stored = json.loads(certificate.to_json(issued))
    assert stored["proofs"][0]["lean_check"] == "Accepted"

    shown = check_of(stored, public_pem)

    assert (shown.state, shown.conclusion) == ("Posted", "success")


def test_a_passed_change_whose_certificate_was_issued_with_state_gets_a_success_check_and_a_renamed_key_is_rejected():
    private_pem, public_pem = certificate.generate_keys()
    issued = json.loads(OLD_RESULT.read_text(encoding="utf-8"))["certificate"]
    stored = signed({key: value for key, value in issued.items() if key != "signature"}, private_pem)
    assert stored["proofs"][0]["state"] == "Proved"

    shown = check_of(stored, public_pem)

    assert (shown.state, shown.conclusion) == ("Posted", "success")
    renamed = json.loads(json.dumps(stored))
    renamed["proofs"][0]["lean_check"] = "Accepted"
    del renamed["proofs"][0]["state"]
    rejected = check_of(renamed, public_pem)
    assert (rejected.state, rejected.conclusion) == ("CertificateRejected", "failure")
