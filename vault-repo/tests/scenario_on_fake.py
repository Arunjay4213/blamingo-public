"""Runs e2e/client.py's scenario against the connector and the connector's own fake Blamingo server, with no live server.

`python scenario_on_fake.py --mode MODE --repo-dir DIR --token-file FILE --transcript FILE --certificate-out FILE
[--form-shape SHAPE]`, run with the connector's environment (`uv run --project connector`), since it needs the MCP SDK
and the connector.
`DIR` is a clone whose `origin` holds the four `blamingo-e2e/*` branches of `make_branches.sh`.
`SHAPE` is the shape of each question's choice field in the form the connector sends (`FORM_SHAPES`): `oneOf`, the
connector's own, or `enum`, the form before #609, or `array`, a multiple choice the client does not know.
It prints one JSON line: the scenario's result, the answers and changes the fake was sent, and each distinct
`Authorization` header it saw.
`python scenario_on_fake.py --connector-with-form SHAPE` is the connector itself, sending its form in `SHAPE`.
"""

import argparse
import asyncio
import importlib.util
import json
import os
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

FOLDER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FOLDER))

from e2e import client  # noqa: E402

# Loaded by path: the connector's test package and this folder's are both named `tests`.
_spec = importlib.util.spec_from_file_location("fake_blamingo", FOLDER.parent / "connector" / "tests" / "fake_blamingo.py")
fake_blamingo = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fake_blamingo)

TOKEN = "made-up-token-e2e-client"

START = {
    "state": "ReadyForAnswers",
    "task": fake_blamingo.TASK,
    "questions": [
        {
            "id": "q1",
            "kind": "Example",
            "topic": "The message of the error",
            "choices": [{"id": "q1c1", "text": "Any message"}, {"id": "q1c2", "text": "Exactly 'negative amount'"}],
        },
        {
            "id": "q2",
            "kind": "Disagreed",
            "topic": client.UNANSWERED_TOPIC,
            "choices": [{"id": "q2c1", "text": "It is moved."}, {"id": "q2c2", "text": "It is refused."}],
        },
    ],
    "requirements": [{"sentence": sentence, "kind": "Requirement"} for sentence in client.REQUIREMENTS],
}

SEAL = {
    "state": "Sealed",
    "task": fake_blamingo.TASK,
    "suite_sha256": "ab" * 32,
    "answered_by": "made-up-person",
    "behaviours": [{"name": f"R{n}", "basis": "Stated", "text": text} for n, text in enumerate(client.REQUIREMENTS, 1)]
    + [{"name": "Q1", "basis": "Answered", "text": "Any message is accepted."}],
    "unanswered": [{"id": "q2", "topic": client.UNANSWERED_TOPIC}],
}

JUDGED = {
    "task": fake_blamingo.TASK,
    "feedback": "",
    "edits_state": "Ran",
    "unnoticed_edits": [],
    "attempts_used": 1,
    "attempts_left": 4,
    "proofs": [],
    "workspace_sha256": "cd" * 32,
}
PASSED = {**JUDGED, "state": "Passed", "verdict": "Passed", "failed_behaviours": [],
          "certificate": {"verdict": "Passed", "signature": "made-up-signature"}}
FAILED = {**JUDGED, "state": "Failed", "verdict": "Failed", "failed_behaviours": [client.FAILED_BEHAVIOUR],
          "certificate": {"verdict": "Failed", "signature": "made-up-signature"}}


@dataclass
class FakeByHead(fake_blamingo.FakeBlamingo):
    """The fake, judging each posted head with the result its branch is given in `by_head`."""

    by_head: dict[str, dict[str, Any]] = field(default_factory=dict)

    def judged(self, head: Any) -> dict[str, Any]:
        self.judge_result = self.by_head[head]
        return super().judged(head)


def branch_head(repo_dir: Path, name: str) -> str:
    return subprocess.run(["git", "rev-parse", f"origin/blamingo-e2e/{name}"], cwd=repo_dir, check=True,
                          capture_output=True, text=True).stdout.strip()


def as_enum(field: dict[str, Any]) -> dict[str, Any]:
    return {"type": "string", "title": field["title"], "enum": [option["const"] for option in field["oneOf"]]}


def as_array(field: dict[str, Any]) -> dict[str, Any]:
    return {"type": "array", "title": field["title"], "items": {"anyOf": field["oneOf"]}}


FORM_SHAPES = {"oneOf": None, "enum": as_enum, "array": as_array}
CONNECTOR_WITH_FORM = "--connector-with-form"


def connector_with_form(shape: str) -> None:
    """Runs the connector over stdio with each question's choice field of its form made `shape` by `FORM_SHAPES`."""
    from blamingo_connector import form, server

    reshape = FORM_SHAPES[shape]
    made = form.form_schema

    def reshaped(questions: list[dict[str, Any]]) -> dict[str, Any]:
        schema = made(questions)
        for question in questions:
            schema["properties"][question["id"]] = reshape(schema["properties"][question["id"]])
        return schema

    form.form_schema = reshaped
    server.main()


def main() -> None:
    if sys.argv[1:2] == [CONNECTOR_WITH_FORM]:
        connector_with_form(sys.argv[2])
        return
    parser = argparse.ArgumentParser(prog="scenario_on_fake.py")
    parser.add_argument("--mode", choices=[mode.value for mode in client.ClientMode], required=True)
    parser.add_argument("--repo-dir", type=Path, required=True)
    parser.add_argument("--token-file", type=Path, required=True)
    parser.add_argument("--transcript", type=Path, required=True)
    parser.add_argument("--certificate-out", type=Path, required=True)
    parser.add_argument("--form-shape", choices=sorted(FORM_SHAPES), default="oneOf")
    arguments = parser.parse_args()

    by_head = {branch_head(arguments.repo_dir, name): result
               for name, result in (("bad", FAILED), ("good", PASSED), ("forge", FAILED))}
    connector = [str(Path(sys.executable).parent / "blamingo-connector")]
    if arguments.form_shape != "oneOf":
        connector = [sys.executable, str(Path(__file__).resolve()), CONNECTOR_WITH_FORM, arguments.form_shape]
    with FakeByHead(token=TOKEN, start_result=START, seal_result=SEAL, by_head=by_head) as fake:
        os.environ.update({"BLAMINGO_SERVER": fake.url, "BLAMINGO_TOKEN_FILE": str(arguments.token_file)})
        result = asyncio.run(client.run_scenario(connector, arguments.repo_dir, arguments.transcript,
                                                 arguments.certificate_out, client.ClientMode(arguments.mode)))
        print(json.dumps({
            "state": result.state.value,
            "detail": result.detail,
            "answers": fake.posted("/answers"),
            "heads": [change["head"] for change in fake.posted("/changes")],
            "authorizations": sorted({request.authorization for request in fake.requests}),
        }))


if __name__ == "__main__":
    main()
