"""Run suitechecks.check_literals over every suite the 30-ticket replay wrote, with the answers as the writer would now
get them (a stand-in's choice as its topic and quote only). No model call, no code run."""

import json
import sys
from pathlib import Path

from blamingo_auditor import cases, testwriter
from blamingo_auditor.questions import Decision, Question
from blamingo_auditor.suitechecks import check_literals

out = Path(sys.argv[1])
read = cases.read_cases([out / "starts" / "rest-20261203T170632Z-wTo7" / "cases.json"])
tickets = {case.task_id: case.ticket for case in read.cases}


def answers_now(suite: dict) -> list[Decision]:
    decisions = [Decision(a["name"], a["text"]) for a in suite["answers"] if a["basis"] == "Stated"]
    settled = []
    for record in suite["questions"]:
        if record["asked"] != "Settled":
            continue
        if record["said"] == "SomethingElse":
            settled.append(testwriter.SettledOtherwise(record["topic"], record["quote"]))
        else:
            settled.append(testwriter.SettledInTheirWords(record["topic"], record["quote"]))
    named = testwriter.writer_answers([], settled)
    return decisions + [answer.decision for answer in named]


def answers_then(suite: dict) -> list[Decision]:
    return [Decision(a["name"], a["text"]) for a in suite["answers"]]


for folder in sorted(path for path in out.iterdir() if (path / "case.json").exists()):
    record = json.loads((folder / "case.json").read_text())
    suite = record["suite"]
    if not suite or not suite.get("files"):
        continue
    assumptions = [Question(a["topic"], tuple(a["choices"]), {}, ()) for a in suite["assumptions"]]
    ticket = tickets[record["task_id"]]
    for label, answers in (("now", answers_now(suite)), ("then", answers_then(suite))):
        result = check_literals(suite["files"], ticket, answers, assumptions)
        print(json.dumps({
            "task": record["task_id"], "ending": suite["ending"], "answers": label, "state": result.state,
            "faults": [[f.kind, f.subject.split("::")[-1], f.detail] for f in result.faults],
        }, ensure_ascii=False))
