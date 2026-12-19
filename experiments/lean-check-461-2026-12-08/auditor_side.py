"""The parts of run.py that run inside the auditor's own environment (`uv run --project auditor`).

Usage: python auditor_side.py shape   (stdin: {"workspace", "import_paths", "shape"})
       python auditor_side.py keys
       python auditor_side.py prove   (stdin: {"workspace", "import_paths", "image", "python", "environment",
                                               "rule", "replies"})
       python auditor_side.py attempts        (stdin: {"vault", "task", "private_key"})
       python auditor_side.py proof-records   (stdin: {"vault", "task", "private_key"})
Each prints one JSON object. A private key comes on standard input and is never printed.
"""

import json
import sys
from pathlib import Path

from blamingo_auditor import certificate, jobs, prove, sealedvault, shape
from blamingo_auditor.split_runner import docker_transport


def shape_check(given: dict) -> dict:
    entries = shape.entries_of(given["shape"])
    roots = jobs.import_roots(given["import_paths"])
    differences = shape.check_change(entries, Path(given["workspace"]), roots)
    return {"differences": [{"name": item.name, "kind": item.kind, "detail": item.detail} for item in differences]}


def proof(given: dict) -> dict:
    replies = {step: list(texts) for step, texts in given["replies"].items()}

    def model(prompt: str) -> str:
        step = prompt.split("\n", 1)[0].removeprefix(prove.PROMPT_STEP_PREFIX)
        return replies[step].pop(0)

    roots = jobs.import_roots(given["import_paths"])
    function = prove.RepoFunction(Path(given["workspace"]), "blamingo_server.github", "_retry_after_seconds", roots)
    transport = docker_transport(given["image"], given["python"], tuple(given["environment"].items()))
    attempt = prove.prove_rule(model, function, given["rule"], lean=prove.find_lean(), transport=transport)
    return {
        "level": attempt.level,
        "translation": attempt.translation.state,
        "statement": attempt.statement.state,
        "search": attempt.search.state,
        "comparison": attempt.comparison.state,
        "inputs_compared": attempt.comparison.inputs_compared,
        "differences": [repr(difference) for difference in attempt.comparison.differences],
        "strength": {"state": attempt.strength.state, "refused": attempt.strength.refused,
                     "counted": attempt.strength.counted},
        "property_check": attempt.property_check.state,
        "details": {"translation": attempt.translation.detail[-2000:], "comparison": attempt.comparison.detail[-2000:]},
    }


def attempts(given: dict) -> dict:
    """The attempts the task's Sealed record has used, read with the vault's private key, which is never printed."""
    record = json.loads(sealedvault.take(Path(given["vault"]), given["task"], given["private_key"]))
    if record.get("stage") != "Sealed":
        raise SystemExit(f"the task's record is at {record.get('stage')}, not Sealed")
    return {"attempts_used": record["attempts_used"]}


def proof_records(given: dict) -> dict:
    """Every private record of the task's proofs, as `proof-records` prints them."""
    try:
        taken = sealedvault.take_proofs(Path(given["vault"]), given["task"], given["private_key"])
    except sealedvault.TakeRefused as refused:
        return {"state": str(refused.failure), "records": []}
    return {"state": "Read", "records": [{"attempt": attempt, "record": json.loads(text)} for attempt, text in taken]}


if sys.argv[1] == "keys":
    print(json.dumps({"vault": sealedvault.new_keys(), "signing": certificate.generate_keys()}))
elif sys.argv[1] == "shape":
    print(json.dumps(shape_check(json.load(sys.stdin))))
elif sys.argv[1] == "prove":
    print(json.dumps(proof(json.load(sys.stdin))))
elif sys.argv[1] == "attempts":
    print(json.dumps(attempts(json.load(sys.stdin))))
elif sys.argv[1] == "proof-records":
    print(json.dumps(proof_records(json.load(sys.stdin))))
else:
    sys.exit(f"unknown command {sys.argv[1]}")
