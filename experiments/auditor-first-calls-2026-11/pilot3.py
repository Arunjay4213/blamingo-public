"""The fourth round of the pilot, after decision 210: a test rests on a sentence, and the readings only find questions.

Run from `auditor/` on the machine that holds the images and the trees:
`uv run python ../experiments/auditor-first-calls-2026-11/pilot3.py --cases FILE ... --tasks ID ... --trees DIR --out DIR --cap-usd N`.
For each task it writes `<out>/<task id>/result.json` and `calls.jsonl`.

The steps for one ticket:
1. `prepare` of `pilot2.py`: a link the behaviour depends on (then the ticket is not auditable), a choice the ticket
   offers, and the files to read.
2. One call lists the ticket's requirements, each a sentence of the ticket copied word for word, and says which the
   ticket gives only as an example.
3. Three readings and their matching, only to find the points on which the readings chose differently.
4. Questions, at most a limit: a choice the ticket offers, then an example, then a point of difference. A stand-in
   answers from what people wrote, every answer resting on a quote of theirs.
5. The writer gets the requirements (R1, R2, ...) and the settled questions (Q1, ...) and writes at least one test for
   each and none for anything else.
6. The checks at the seal stop a suite, and a refused suite is written once more.
7. The tests run on the code before the change and on the merged change, and when the merged change passes them all,
   `alterations.run_edits` says which parts of the change no test stands behind.
"""

import argparse
import ast
import dataclasses
import json
import sys
from collections import Counter
from enum import StrEnum
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import first_calls as fc  # noqa: E402
import pilot2 as p2  # noqa: E402
import run_tests  # noqa: E402

from blamingo_auditor import foundry, suitechecks  # noqa: E402
from blamingo_auditor.alterations import run_edits  # noqa: E402
from blamingo_auditor.model import Spend, json_call  # noqa: E402
from blamingo_auditor.questions import GROUPING_SCHEMA, READING_SCHEMA, Decision, Question, group_by_meaning, read_ticket, to_ask  # noqa: E402
from blamingo_auditor.testwriter import FILES_SCHEMA, collected_tests, listed_files_call, write_tests_with_claims  # noqa: E402
from blamingo_auditor.vault import SealedSuite  # noqa: E402

MAX_EDITS = 60
EXACTLY = "The software must give exactly this form"
ANY_FORM = "Any form that says the same is acceptable"


class RequirementKind(StrEnum):
    Requirement = "Requirement"
    Example = "Example"


class QuestionKind(StrEnum):
    TicketOffersAChoice = "TicketOffersAChoice"
    Example = "Example"
    ReadingsDiffer = "ReadingsDiffer"


class Asked(StrEnum):
    """What became of a question."""

    Settled = "Settled"
    NobodySettledIt = "NobodySettledIt"
    OverTheLimit = "OverTheLimit"


class RequirementsRefused(fc.ScriptRefused):
    """The reply lists a sentence that is not in the ticket, lists one twice, or is not the shape asked for."""


REQUIREMENTS_SCHEMA = {
    "type": "object",
    "properties": {"requirements": {"type": "array", "items": {
        "type": "object",
        "properties": {"sentence": {"type": "string"},
                       "kind": {"type": "string", "enum": [kind.value for kind in RequirementKind]}},
        "required": ["sentence", "kind"],
        "additionalProperties": False,
    }}},
    "required": ["requirements"],
    "additionalProperties": False,
}
WRITER_RULES = (
    "\n\nHow to read the answers of this ticket, and rules for its tests:\n"
    "- Each answer is a sentence copied from the ticket (R1, R2, ...) or what the people of the change decided "
    "(Q1, ...). Write at least one test for every answer and no test for anything else. A test checks what its "
    "sentence says and nothing the sentence does not say.\n"
    f"- Every test names its answer with a line `{suitechecks.CHECKS_THE_ANSWER_ON} R1` (or Q1 and so on). Never "
    f"write `{suitechecks.CHECKS_THE_TICKET}`.\n"
    "- Assert on what someone who uses the software sees when the sentence holds: the result, the output or the "
    "message, the files written, and not only that a command ended without an error or that some error of a class "
    "was raised. Where the sentence names a message, a value or a place, the test checks that. A change that only "
    "silences an error, or that handles one of the cases a sentence lists and not the others, must not pass.\n"
    "- Every test file holds at least one test marked as guarding existing behaviour that uses the same set-up as the "
    "file's other tests and passes on the code as it is today, so that a mistake in the set-up shows before the "
    "change. A guard names the answer it stands beside.\n"
    "- A test of new behaviour must reach the code under test on the code as it is today and fail there because the "
    "behaviour is missing, never because its own set-up fails.\n"
)


def requirements_of(ticket: str, ask) -> list[dict]:
    """The ticket's requirements, each a sentence found word for word in the ticket, with its kind."""
    reply = ask(
        "Below is a ticket. List what it requires of the software's behaviour, each as one sentence or one line of "
        "the ticket copied word for word, in the ticket's order.\n"
        "A requirement says what the software must do or must not do once the ticket is done: an expected result, an "
        "expected error, a rule. Take the sentence that states it most directly, and list no requirement twice.\n"
        "Do not list a description of what happens today, a step to reproduce it, background, a guess, a question, "
        "or a suggestion about how to change the code.\n"
        f"Give `kind` {RequirementKind.Example} when the ticket offers the sentence only as one possible form of the "
        "result, for instance after 'e.g.', 'such as', 'something like' or 'for example'. Otherwise give "
        f"{RequirementKind.Requirement}.\n"
        "Reply with one JSON object and nothing else.\n\n"
        f"Ticket:\n{ticket}\n"
    )
    try:
        items = [(item["sentence"], RequirementKind(item["kind"])) for item in json.loads(reply)["requirements"]]
    except (json.JSONDecodeError, KeyError, TypeError, ValueError) as error:
        raise RequirementsRefused(f"the reply is not the shape asked for: {error}") from error
    sentences = [fc.squeezed(sentence) for sentence, _ in items]
    missing = [sentence[:120] for sentence in sentences if not sentence or sentence not in fc.squeezed(ticket)]
    if missing:
        raise RequirementsRefused(f"sentences that are not in the ticket: {missing}")
    if len(set(sentences)) != len(sentences):
        raise RequirementsRefused("a sentence listed twice")
    return [{"sentence": sentence, "kind": kind} for sentence, (_, kind) in zip(sentences, items)]


def unanchored_tests(files: dict[str, str]) -> list[str]:
    """The tests that say they check the ticket itself and so name no sentence."""
    found = []
    for path, source in sorted(files.items()):
        for names, function in collected_tests(ast.parse(source)):
            checks = suitechecks.read_claim(ast.get_docstring(function) or "").checks
            if any(isinstance(check, suitechecks.ChecksTheTicket) for check in checks):
                found.append("::".join((path, *names)))
    return found


def checks_of(files: dict[str, str], ticket: str, answers: list, base: Path, runner) -> dict:
    record = p2.checks_of(files, ticket, answers, base, runner)
    record["tests_that_name_no_sentence"] = unanchored_tests(files)
    record["held"] = record["held"] and not record["tests_that_name_no_sentence"]
    return record


def refusal_text(record: dict, base_detail: str) -> str:
    more = "".join(f"- {test} names no answer: it says it checks the ticket\n" for test in record["tests_that_name_no_sentence"])
    text = p2.refusal_text(record, base_detail)
    marker = "\nThe end of pytest's output"
    return text.replace(marker, "\n" + more.rstrip("\n") + marker, 1) if more else text


def run_task(case: dict, asks: dict, spend: Spend, trees: Path, out: Path, runner_for, limit: int) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    source, ticket, others = fc.ticket_of(case)
    mirror = Path(case["gold_workspace"]["mirror"])
    outline = fc.outline_of(mirror, case["base_commit"])
    sources = p2.sources_of(mirror, case["base_commit"])
    calls: list[dict] = []
    result = {"task_id": case["task_id"], "ticket_source": source, "ticket_chars": len(ticket), "auditable": p2.Auditable.Yes}

    def finish() -> dict:
        result["usd"] = sum(call["usd"] for entry in calls for call in entry["spend"])
        (out / "calls.jsonl").write_text("".join(json.dumps(entry) + "\n" for entry in calls), encoding="utf-8")
        (out / "result.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        return result

    state, prepared, detail = fc.step(calls, spend, asks["prepare"], "prepare",
                                      lambda a: p2.prepare(ticket, case["repo"], outline, set(sources), a))
    result["prepare"] = {"state": state, "detail": detail, **(prepared or {})}
    if not prepared:
        return finish()
    if prepared["outside_documents"]:
        result["auditable"] = p2.Auditable.RestsOnAnOutsideDocument
        return finish()
    writer_notes, left_out = p2.notes_of(case["repo"], outline, sources, prepared["files"])
    reading_notes = writer_notes.split("\n\nThe source of the files this ticket is about, as they are today:\n", 1)[1]
    reading_notes = f"The repo is {case['repo']}. The source of the files this ticket is about, as they are today:\n{reading_notes}"
    result["notes"] = {"writer_chars": len(writer_notes), "reading_chars": len(reading_notes), "files_left_out_for_size": left_out}

    state, listed, detail = fc.step(calls, spend, asks["requirements"], "requirements", lambda a: requirements_of(ticket, a))
    result["requirements"] = {"state": state, "detail": detail, "listed": listed or []}
    if listed is None:
        return finish()

    readings = []
    result["readings"] = []
    for reader in fc.READERS:
        state, reading, detail = fc.step(calls, spend, asks["reading"], reader, lambda a: read_ticket(ticket, reading_notes, a, reader))
        result["readings"].append({"reader": reader, "state": state, "detail": detail, "decisions": len(reading.decisions) if reading else 0})
        if reading:
            readings.append(reading)
    state, topics, detail = (fc.step(calls, spend, asks["grouping"], "grouping", lambda a: group_by_meaning(readings, a))
                             if readings else (fc.StepState.NotTried, None, "no reading could be read"))
    result["grouping"] = {"state": state, "detail": detail, "points": len(topics or ())}
    disagreed = to_ask(topics, len(topics))[0] if topics else ()
    result["assumptions_given_no_test"] = [{"topic": topic.topic, "choice": topic.choices[0]} for topic in topics or ()
                                           if topic not in disagreed]

    wanted = [(QuestionKind.TicketOffersAChoice, Question(f"The ticket offers a choice: {fc.squeezed(item['quote'])}", tuple(item["outcomes"]), {}, ()))
              for item in prepared["alternatives"]]
    wanted += [(QuestionKind.Example, Question(f"The ticket gives this only as an example: {item['sentence']}", (EXACTLY, ANY_FORM), {}, ()))
               for item in listed if item["kind"] is RequirementKind.Example]
    wanted += [(QuestionKind.ReadingsDiffer, topic) for topic in disagreed]
    asked = [question for _, question in wanted[:limit]]
    state, said, detail = (fc.step(calls, spend, asks["stand-in"], "stand-in", lambda a: fc.stand_in_answers(asked, others, a))
                           if asked else (fc.StepState.NotTried, None, "nothing to ask"))
    result["stand_in"] = {"state": state, "detail": detail}
    said = said or {}

    answers, basis_by_topic, result["questions"] = [], {}, []
    for number, item in enumerate((item for item in listed if item["kind"] is RequirementKind.Requirement), start=1):
        item["name"] = f"R{number}"
        answers.append(Decision(item["name"], item["sentence"]))
        basis_by_topic[item["name"].lower()] = fc.TestBasis.Stated
    settled = 0
    for place, (kind, question) in enumerate(wanted):
        entry = {"kind": kind, "topic": question.topic, "choices": list(question.choices)}
        answer = said.get(question.topic)
        if place >= limit:
            entry["asked"] = Asked.OverTheLimit
        elif answer is None or answer.said is fc.Said.Nothing:
            entry["asked"] = Asked.NobodySettledIt
        else:
            settled += 1
            entry.update(asked=Asked.Settled, name=f"Q{settled}", said=answer.said, choice=answer.choice, quote=answer.quote,
                         quote_from=sorted({item["kind"] for item in others if fc.squeezed(answer.quote) in fc.squeezed(item["text"])}))
            text = f"{question.topic} The people of the change settled it: {answer.choice} In their words: \"{fc.squeezed(answer.quote)}\""
            answers.append(Decision(entry["name"], text))
            basis_by_topic[entry["name"].lower()] = fc.TestBasis.Answered
        result["questions"].append(entry)

    runner = runner_for(case)
    base, gold = trees / case["task_id"] / "base", trees / case["task_id"] / "gold"
    result["tests"] = {"answers": len(answers), "attempts": []}
    files, extra = {}, ""
    if not answers:
        result["seal"] = p2.SealState.Refused
        result["tests"]["attempts"].append({"attempt": "none", "state": fc.StepState.NotTried, "detail": "the ticket gives no requirement and no settled question"})
        return finish()
    for attempt in ("first", "rewrite"):
        state, written, detail = fc.step(calls, spend, asks["writing"], f"write-tests-{attempt}",
                                         lambda a: write_tests_with_claims(ticket, answers, writer_notes + WRITER_RULES + extra, a))
        record = {"attempt": attempt, "state": state, "detail": detail[:2000]}
        result["tests"]["attempts"].append(record)
        if not written:
            if state is not fc.StepState.ReplyRefused:
                break
            # The writer's own checks on claims and behaviour refused the reply before any run: it is told why.
            extra = ("\n\nAn earlier set of tests you wrote for this ticket was refused before it was run, for these "
                     f"faults. Write the tests again without them.\n{detail[:3000]}\n")
            continue
        files = dict(written.files)
        before = runner.run(base, files, run_tests.TIMEOUT_S)
        record["checks"] = checks_of(files, ticket, answers, base, runner)
        if record["checks"]["held"]:
            break
        extra = refusal_text(record["checks"], before.detail)
    last = result["tests"]["attempts"][-1]
    held = bool(last.get("checks", {}).get("held"))
    result["seal"] = (p2.SealState.Refused if not held else
                      p2.SealState.Sealed if len(result["tests"]["attempts"]) == 1 else p2.SealState.SealedAfterRewrite)
    result["tests"]["files"] = files
    if not files:
        return finish()
    runs = {tree: runner.run(folder, files, run_tests.TIMEOUT_S) for tree, folder in (("base", base), ("gold", gold))}
    result["runs"] = {tree: {"state": run.state, "detail": run.detail[-2500:]} for tree, run in runs.items()}
    result["tests"]["tests"] = [{**test, **{tree: run_tests.outcome_of(test["test"], runs[tree].outcomes) for tree in runs}}
                                for test in fc.tests_with_basis(files, basis_by_topic)]
    if held:
        report = run_edits(SealedSuite(case["task_id"], files, "pilot-canary"), base, gold, runner, run_tests.TIMEOUT_S, MAX_EDITS)
        result["edits"] = {"state": report.state, "verdict": report.verdict, "not_edited": list(report.not_edited),
                           "left_out": list(report.left_out), "edits": [dataclasses.asdict(edit) for edit in report.edits]}
    return finish()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", type=Path, required=True, action="append")
    parser.add_argument("--tasks", required=True, nargs="+")
    parser.add_argument("--trees", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cap-usd", type=float, required=True)
    parser.add_argument("--model", default="claude-opus-5-5")
    parser.add_argument("--effort", default="high")
    parser.add_argument("--limit", type=int, default=fc.QUESTION_LIMIT)
    arguments = parser.parse_args()
    cases = {case["task_id"]: case for path in arguments.cases for case in json.loads(path.read_text(encoding="utf-8"))}

    spend = Spend()
    post = foundry.foundry_post(foundry.read_settings(), arguments.effort)
    shared = (post, arguments.model, fc.MAX_TOKENS, foundry.OPUS_5_5, spend, arguments.cap_usd)
    asks = {"prepare": json_call(*shared, p2.PREPARE_SCHEMA), "requirements": json_call(*shared, REQUIREMENTS_SCHEMA),
            "reading": json_call(*shared, READING_SCHEMA), "grouping": json_call(*shared, GROUPING_SCHEMA),
            "stand-in": json_call(*shared, fc.STAND_IN_SCHEMA), "writing": listed_files_call(json_call(*shared, FILES_SCHEMA))}
    for task in arguments.tasks:
        result = run_task(cases[task], asks, spend, arguments.trees, arguments.out / task, p2.container_runner, arguments.limit)
        tests = result.get("tests", {}).get("tests", [])
        print(json.dumps({
            "task_id": task, "auditable": result["auditable"],
            "requirements": dict(Counter(item["kind"] for item in result.get("requirements", {}).get("listed", []))),
            "questions": dict(Counter(f"{entry['kind']} {entry['asked']}" for entry in result.get("questions", []))),
            "attempts": [attempt["state"] for attempt in result.get("tests", {}).get("attempts", [])], "seal": result.get("seal"),
            "outcomes": dict(Counter(f"{test['basis']} {test['role']} {test['base']}->{test['gold']}" for test in tests)),
            "edits": dict(Counter(edit["state"] for edit in result.get("edits", {}).get("edits", []))),
            "usd": round(result["usd"], 4)}), flush=True)
    print(f"total usd {round(spend.total_usd, 4)}")


if __name__ == "__main__":
    main()
