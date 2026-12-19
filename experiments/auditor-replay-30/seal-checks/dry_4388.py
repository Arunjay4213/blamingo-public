"""Dry run of the #419 requirement review on tox 4388's recorded texts, with a prepared reply. No model call."""

import json
import sys
from pathlib import Path

from blamingo_auditor import standin, testwriter
from blamingo_auditor.standin import HumanText, HumanTextKind, StandInRefused
from blamingo_auditor.ticketread import Requirement, RequirementKind

out = Path(sys.argv[1])
record = json.loads((out / "tox-dev__tox-4388" / "case.json").read_text())
cases = json.loads((out / "starts" / "rest-20261203T170632Z-wTo7" / "cases.json").read_text())
case = next(item for item in cases if item["task_id"] == "tox-dev__tox-4388")
texts = [HumanText(HumanTextKind(item["kind"]), item["author"], item["text"]) for item in case["human_text"]["items"]]
requirements = [
    Requirement(answer["text"], RequirementKind.Requirement)
    for answer in record["suite"]["answers"] if answer["basis"] == "Stated"
]
quote = next(line for line in texts[1].text.splitlines() if "keeps its existing rule" in line)
quote = quote[quote.index("A `;` keeps"):]


def reply(r2_quote: str) -> str:
    return json.dumps({"requirements": [
        {"requirement": "r1", "fate": "Unchanged", "quote": ""},
        {"requirement": "r2", "fate": "Changed", "quote": r2_quote},
    ]})


for label, r2_quote in (("PR quote", quote), ("issue's own R2", requirements[1].sentence)):
    try:
        changes = standin.requirement_changes(requirements, texts, lambda prompt, given=reply(r2_quote): given)
    except StandInRefused as refused:
        print(f"{label}: StandInRefused: {refused}")
        continue
    print(f"{label}: " + json.dumps([[c.fate, c.quote_from] for c in changes]))
    changed = [testwriter.ChangedRequirement(c.sentence, c.quote) for c in changes if c.fate == "Changed"]
    for answer in testwriter.writer_answers([], changed):
        print("  to the writer:", answer.decision.topic, "|", answer.decision.choice)
