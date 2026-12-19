"""Check the stored suites of out/ again with the auditor's current code, with no model call.

For each task with a record, it prints whether each recorded case is still a whole quote of the ticket's code, and the
`cases` check's result on the sealed files, replaying the case call's recorded replies in their order.
A test that needs a call the record does not hold makes the result CouldNotBeChecked: the rule changed what reaches a call.
Run: uv run --project ../../../auditor python recheck.py
"""

import json
import sys
from pathlib import Path

from blamingo_auditor.suitechecks import check_cases
from blamingo_auditor.ticketread import (
    CaseNamed, Requirement, RequirementCase, RequirementKind, is_a_whole_quote_of_its_code,
)

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"


class RecordedReplies:
    def __init__(self, replies: list[str]) -> None:
        self.replies = list(replies)
        self.asked = 0

    def __call__(self, prompt: str) -> str:
        self.asked += 1
        # An empty reply is unusable, so check_cases ends CouldNotBeChecked.
        return self.replies.pop(0) if self.replies else ""


def named_requirements(suite: dict) -> dict[str, Requirement]:
    stated = [answer["name"] for answer in suite["answers"] if answer["basis"] == "Stated"]
    given = [item for item in suite["requirements"] if item["kind"] == RequirementKind.Requirement]
    return {
        name: Requirement(
            item["sentence"], RequirementKind(item["kind"]),
            RequirementCase(CaseNamed(item["case_named"]), item["case"]),
        )
        for name, item in zip(stated, given, strict=True)
    }


def main() -> int:
    tickets = {}
    for cases_file in sorted(OUT.glob("starts/*/cases.json")):
        tickets.update({case["task_id"]: case["ticket"]["text"] for case in json.loads(cases_file.read_text())})
    for record in sorted(OUT.glob("*/case.json")):
        case = json.loads(record.read_text())
        suite = case["suite"]
        calls = [json.loads(line) for line in (record.parent / "calls.jsonl").read_text().splitlines()]
        replies = RecordedReplies([call["reply"] for call in calls if call["call"] == "cases"])
        named = named_requirements(suite)
        quotes = {
            name: is_a_whole_quote_of_its_code(requirement.case.quote, tickets[case["task_id"]])
            for name, requirement in named.items() if requirement.case.named == CaseNamed.ACase
        }
        result = check_cases(suite["files"], named, replies)
        print(json.dumps({
            "task": case["task_id"], "ending": suite["ending"],
            "cases": {name: requirement.case.named for name, requirement in named.items()},
            "case_is_ticket_code": quotes, "check": result.state, "refused": len(result.faults),
            "calls": replies.asked, "recorded_calls_left": len(replies.replies),
        }))
    return 0


if __name__ == "__main__":
    sys.exit(main())
