"""The auditor's first real model calls: readings of real tickets, the questions they give, and the tests written.

Run from `auditor/` with `uv run python ../experiments/auditor-first-calls-2026-11/first_calls.py ...`.
It reads the engine's `cases.json` files (`engine/README.md`, cases.json) and writes one folder per task: every prompt
and reply in `calls.jsonl`, and what each step gave in `result.json`. It runs no test and starts no container.
Step 0 of the README ran an earlier form of this file, which read the task files (commit b2e8f88).
"""

import argparse
import ast
import dataclasses
import io
import json
import random
import subprocess
import tarfile
import tempfile
from collections import Counter
from enum import StrEnum
from pathlib import Path

import anthropic

from blamingo_auditor import foundry
from blamingo_auditor.model import BudgetSpent, ModelReplyUnusable, Spend, json_call, messages_call
from blamingo_auditor.questions import (GROUPING_SCHEMA, READING_SCHEMA, Decision, GroupingRefused, ReadingRefused,
                                        group_by_meaning, kind_of, normalise, read_ticket, to_ask)
from blamingo_auditor import suitechecks
from blamingo_auditor.testwriter import (FILES_SCHEMA, TestsRefused, collected_tests, listed_files_call, write_tests,
                                         write_tests_with_claims)

READERS = ("reader-1", "reader-2", "reader-3")
MAX_TOKENS = 32000
QUESTION_LIMIT = 3
NOT_CODE_FOLDERS = frozenset({"tests", "test", "docs", "doc", "tasks", "examples", ".github"})


class StepState(StrEnum):
    Done = "Done"
    ReplyRefused = "ReplyRefused"
    ReplyUnusable = "ReplyUnusable"
    CallFailed = "CallFailed"
    BudgetSpent = "BudgetSpent"
    NotTried = "NotTried"


class AnswerBasis(StrEnum):
    """Decision 208. Answered: the stand-in found it in what people wrote. Assumed: nobody said, so most readers' choice."""

    Answered = "Answered"
    Assumed = "Assumed"


class AskState(StrEnum):
    Asked = "Asked"
    NotAskedOverLimit = "NotAskedOverLimit"
    NotAQuestion = "NotAQuestion"


class TicketSource(StrEnum):
    """The issue was written before the work. A pull request's own text was written after it, by whoever did it."""

    Issue = "Issue"
    PullRequestText = "PullRequestText"


class ScriptRefused(Exception):
    """A reply the pilot's own scripts checked and did not accept."""


class StandInRefused(ScriptRefused):
    """The stand-in's reply did not answer every question once in one of the three ways, or its quote is not theirs."""


class Said(StrEnum):
    """What people's own words do with a question."""

    AChoice = "AChoice"  # they settle it as one of the choices on offer
    SomethingElse = "SomethingElse"  # they settle it, and as none of the choices
    Nothing = "Nothing"  # they do not settle it


NOT_SAID = "not_said"
SAID_OTHERWISE = "said_otherwise"
STAND_IN_SCHEMA = {
    "type": "object",
    "properties": {"answers": {"type": "array", "items": {
        "type": "object",
        "properties": {"question": {"type": "string"}, "choice": {"type": "string"},
                       "quote": {"type": "string"}, "answer": {"type": "string"}},
        "required": ["question", "choice", "quote", "answer"],
        "additionalProperties": False,
    }}},
    "required": ["answers"],
    "additionalProperties": False,
}


@dataclasses.dataclass(frozen=True)
class StandInAnswer:
    """`choice` is the choice people's words settle, in a reading's words or, for SomethingElse, in the stand-in's.
    `quote` is the words of theirs the answer rests on, found word for word in what they wrote."""

    said: Said
    choice: str
    quote: str


def ticket_of(case: dict) -> tuple[TicketSource, str, list[dict]]:
    """The ticket, and the other things people wrote, which only the stand-in for the person reads.

    Never the engine's statement: its interface lines are made from the team's hidden tests.
    """
    items = case["human_text"]["items"]
    source = TicketSource.Issue if any(item["kind"] == "Issue" for item in items) else TicketSource.PullRequestText
    kind = "Issue" if source is TicketSource.Issue else "PullRequest"
    ticket = "\n\n".join(item["text"] for item in items if item["kind"] == kind)
    return source, ticket, [item for item in items if item["kind"] != kind]


def squeezed(text: str) -> str:
    return " ".join(text.split())


def stand_in_answers(questions, others: list[dict], ask) -> dict[str, StandInAnswer]:
    """Each question's topic mapped to what people's own words do with it. One call of `ask`."""
    choice_ids = {f"q{q}": {f"q{q}c{c}": choice for c, choice in enumerate(question.choices, start=1)}
                  for q, question in enumerate(questions, start=1)}
    listing = "\n".join(
        f"q{q}: {question.topic}\n" + "\n".join(f"  {name}: {choice}" for name, choice in choice_ids[f"q{q}"].items())
        for q, question in enumerate(questions, start=1)
    )
    written = "\n\n".join(f"[{item['kind']} by {item['author']}]\n{item['text']}" for item in others) or "(nothing)"
    reply = ask(
        "Below is what the people of a project wrote about one change: its pull request, comments and reviews.\n"
        "Below that are questions about how the change should behave, each with the choices on offer.\n"
        "For each question, say what these people's own words settle. Do not guess.\n"
        "- If they settle it as one of the choices, give that choice's id as `choice`, the sentence of theirs that "
        "settles it, copied word for word, as `quote`, and leave `answer` empty.\n"
        f"- If they settle it in a way that is none of the choices, give {SAID_OTHERWISE} as `choice`, the sentence of "
        "theirs that settles it, copied word for word, as `quote`, and what they chose, in one sentence, as `answer`.\n"
        f"- If they do not settle it, give {NOT_SAID} as `choice`, and leave `quote` and `answer` empty.\n"
        'Reply with one JSON object and nothing else, of the shape {"answers": [{"question": "q1", "choice": "q1c2", '
        '"quote": "", "answer": ""}]}, with every question exactly once.\n\n'
        f"What people wrote:\n{written}\n\nQuestions:\n{listing}\n"
    )
    try:
        answers = json.loads(reply)["answers"]
        given = {answer["question"]: answer for answer in answers}
        fields = [(answer["choice"], answer["quote"], answer["answer"]) for answer in answers]
    except (json.JSONDecodeError, KeyError, TypeError) as error:
        raise StandInRefused(f"the reply is not the shape asked for: {error}") from error
    if len(answers) != len(given) or set(given) != set(choice_ids) or not all(isinstance(f, str) for row in fields for f in row):
        raise StandInRefused("the reply does not answer every question exactly once, in texts")
    result = {}
    for q, question in enumerate(questions, start=1):
        answer = given[f"q{q}"]
        if answer["choice"] == NOT_SAID:
            result[question.topic] = StandInAnswer(Said.Nothing, "", "")
        elif answer["choice"] == SAID_OTHERWISE:
            if not answer["answer"].strip() or not squeezed(answer["quote"]) or squeezed(answer["quote"]) not in squeezed(written):
                raise StandInRefused(f"q{q}: no answer, or a quote that is not in what people wrote")
            result[question.topic] = StandInAnswer(Said.SomethingElse, answer["answer"].strip(), answer["quote"])
        elif answer["choice"] in choice_ids[f"q{q}"]:
            if not squeezed(answer["quote"]) or squeezed(answer["quote"]) not in squeezed(written):
                raise StandInRefused(f"q{q}: a choice with a quote that is not in what people wrote")
            result[question.topic] = StandInAnswer(Said.AChoice, choice_ids[f"q{q}"][answer["choice"]], answer["quote"])
        else:
            raise StandInRefused(f"q{q}: {answer['choice']!r} is not a choice on offer")
    return result


def outline_of(mirror: Path, commit: str) -> str:
    """Every module of the repo at the commit that is not a test, with its public functions and classes."""
    archive = subprocess.run(["git", f"--git-dir={mirror}", "archive", commit], check=True, capture_output=True).stdout
    lines = []
    with tempfile.TemporaryDirectory() as scratch, tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(scratch, filter="data")
        for path in sorted(Path(scratch).rglob("*.py")):
            relative = path.relative_to(scratch)
            if NOT_CODE_FOLDERS & set(relative.parts) or relative.name.startswith("test_"):
                continue
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except (SyntaxError, UnicodeDecodeError):
                lines.append(f"{relative}: could not be read as Python")
                continue
            lines.append(str(relative))
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith("_"):
                    lines.append(f"  def {node.name}({ast.unparse(node.args)})")
                elif isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
                    bases = ", ".join(ast.unparse(base) for base in node.bases)
                    lines.append(f"  class {node.name}({bases})")
                    for member in node.body:
                        if isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef)) and not member.name.startswith("_"):
                            lines.append(f"    def {member.name}({ast.unparse(member.args)})")
    return "\n".join(lines)


def recorded(ask, spend: Spend, calls: list[dict], step: str):
    """`ask`, with the prompt, the reply or the error, and the tokens of each call added to `calls`."""

    def recording(prompt: str) -> str:
        before = len(spend.calls)
        entry = {"step": step, "prompt": prompt}
        calls.append(entry)
        try:
            entry["reply"] = ask(prompt)
        except Exception as error:
            entry["error"] = f"{type(error).__name__}: {error}"
            raise
        finally:
            entry["spend"] = [dataclasses.asdict(call) for call in spend.calls[before:]]
        return entry["reply"]

    return recording


def step(calls: list[dict], spend: Spend, ask, name: str, work):
    """Run one step and give its named state, its value and a detail a person can read."""
    try:
        return StepState.Done, work(recorded(ask, spend, calls, name)), ""
    except (ReadingRefused, GroupingRefused, ScriptRefused, TestsRefused) as error:
        detail = repr(error) if isinstance(error, TestsRefused) else str(error)
        return StepState.ReplyRefused, None, detail
    except ModelReplyUnusable as error:
        return StepState.ReplyUnusable, None, f"stop_reason {error.stop_reason}"
    except BudgetSpent as error:
        return StepState.BudgetSpent, None, f"spent {error.spent_usd:.2f} of {error.cap_usd:.2f}"
    except (anthropic.APIStatusError, anthropic.APIConnectionError) as error:
        return StepState.CallFailed, None, f"{type(error).__name__}: {error}"


def most_chosen(question) -> Decision:
    counts = Counter({choice: len(readers) for choice, readers in question.readers_by_choice.items()})
    return Decision(question.topic, max(sorted(counts), key=counts.__getitem__))


def point_of(topic, ask_state: AskState, said: StandInAnswer) -> dict:
    """One point as it is stored: what the readings made of it, whether it was asked, and the choice with its basis."""
    answered = said.said is not Said.Nothing
    return {**dataclasses.asdict(topic), "kind": kind_of(topic), "ask": ask_state, "said": said.said, "quote": said.quote,
            "choice": said.choice if answered else most_chosen(topic).choice,
            "basis": AnswerBasis.Answered if answered else AnswerBasis.Assumed}


def stand_in_again(folder: Path, cases: dict, ask, spend: Spend) -> None:
    """Ask the stand-in again about the questions a stored run asked, and store its answers beside the first ones."""
    from blamingo_auditor.questions import Question

    for stored in sorted(folder.glob("*/result.json")):
        result = json.loads(stored.read_text(encoding="utf-8"))
        asked = [Question(point["topic"], tuple(point["choices"]), {k: tuple(v) for k, v in point["readers_by_choice"].items()},
                          tuple(point["silent_readers"])) for point in result["points"] if point["ask"] == AskState.Asked]
        _, _, others = ticket_of(cases[result["task_id"]])
        calls: list[dict] = []
        state, said, detail = step(calls, spend, ask, "stand-in-again", lambda a: stand_in_answers(asked, others, a))
        again = {"state": state, "detail": detail,
                 "points": [point_of(topic, AskState.Asked, said[topic.topic]) for topic in asked] if said else []}
        (stored.parent / "stand_in_again.json").write_text(json.dumps(again, indent=2) + "\n", encoding="utf-8")
        with (stored.parent / "calls.jsonl").open("a", encoding="utf-8") as sink:
            sink.writelines(json.dumps(entry) + "\n" for entry in calls)
        print(json.dumps({"task_id": result["task_id"], "state": state, "detail": detail,
                          "said": [point["said"] for point in again["points"]]}), flush=True)


class TestBasis(StrEnum):
    """Decision 208. Stated: the test checks the ticket itself. Otherwise the basis of the answer it checks."""

    Stated = "Stated"
    Answered = "Answered"
    Assumed = "Assumed"


def tests_with_basis(files: dict, basis_by_topic: dict) -> list[dict]:
    """Every test of the files with its behaviour sentence, what it says it checks, its role and its basis."""
    tests = []
    for path, source in sorted(files.items()):
        for names, function in collected_tests(ast.parse(source)):
            claim = suitechecks.read_claim(ast.get_docstring(function) or "")
            checks = claim.checks[0]
            on_ticket = isinstance(checks, suitechecks.ChecksTheTicket)
            topic = "" if on_ticket else checks.topic
            basis = TestBasis.Stated if on_ticket else TestBasis(basis_by_topic[normalise(topic)])
            tests.append({"test": "::".join((path, *names)), "behaviour": claim.behaviour, "topic": topic,
                          "role": claim.role, "basis": basis})
    return tests


def write_tests_for(folder: Path, cases: dict, ask, spend: Spend) -> None:
    """Write the tests of each ticket of a stored run from its stored points, and store them with each test's basis.

    Every point is given to the writer as an answer, since decision 208 tells the coding agent the assumptions too.
    """
    for stored in sorted(folder.glob("*/result.json")):
        result = json.loads(stored.read_text(encoding="utf-8"))
        again = stored.parent / "stand_in_again.json"
        points = {point["topic"]: point for point in result["points"]}
        if again.is_file():
            points.update({point["topic"]: point for point in json.loads(again.read_text(encoding="utf-8"))["points"]})
        case = cases[result["task_id"]]
        _, ticket, _ = ticket_of(case)
        outline = outline_of(Path(case["gold_workspace"]["mirror"]), case["base_commit"])
        notes = f"The repo is {case['repo']}. Its modules and their public names:\n{outline}"
        answers = [Decision(point["topic"], point["choice"]) for point in points.values()]
        basis_by_topic = {normalise(point["topic"]): point["basis"] for point in points.values()}
        calls: list[dict] = []
        state, written, detail = step(calls, spend, ask, "write-tests-with-claims",
                                      lambda a: write_tests_with_claims(ticket, answers, notes, a))
        tests = tests_with_basis(dict(written.files), basis_by_topic) if written else []
        record = {"state": state, "detail": detail, "answers": len(answers), "files": dict(written.files) if written else {},
                  "tests": tests, "usd": sum(call["usd"] for entry in calls for call in entry["spend"])}
        (stored.parent / "tests.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        with (stored.parent / "calls.jsonl").open("a", encoding="utf-8") as sink:
            sink.writelines(json.dumps(entry) + "\n" for entry in calls)
        print(json.dumps({"task_id": result["task_id"], "state": state, "detail": detail[:300], "answers": len(answers),
                          "tests": dict(Counter(test["basis"] for test in tests)), "usd": round(record["usd"], 4)}), flush=True)


def run_task(case: dict, asks: dict, spend: Spend, out: Path, tests_wanted: bool) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    source, ticket, others = ticket_of(case)
    outline = outline_of(Path(case["gold_workspace"]["mirror"]), case["base_commit"])
    notes = f"The repo is {case['repo']}. Its modules and their public names:\n{outline}"
    calls: list[dict] = []
    result = {"task_id": case["task_id"], "merged_at": case["merged_at"], "authorship": case["authorship"]["state"],
              "ticket_source": source, "ticket_chars": len(ticket), "other_items": len(others),
              "repo_notes_chars": len(notes), "readings": []}

    readings = []
    for reader in READERS:
        state, reading, detail = step(calls, spend, asks["reading"], reader, lambda a: read_ticket(ticket, notes, a, reader))
        result["readings"].append({"reader": reader, "state": state, "detail": detail,
                                   "decisions": [dataclasses.asdict(d) for d in reading.decisions] if reading else []})
        if reading:
            readings.append(reading)

    if readings:
        state, topics, detail = step(calls, spend, asks["grouping"], "grouping", lambda a: group_by_meaning(readings, a))
    else:
        state, topics, detail = StepState.NotTried, None, "no reading could be read"
    result["grouping"] = {"state": state, "detail": detail}
    topics = topics or ()
    asked, over_limit = to_ask(topics, QUESTION_LIMIT)
    if asked:
        state, said, detail = step(calls, spend, asks["stand-in"], "stand-in", lambda a: stand_in_answers(asked, others, a))
    else:
        state, said, detail = StepState.NotTried, None, "the readings disagree on no point"
    result["stand_in"] = {"state": state, "detail": detail}
    said = said or {}
    answers, result["points"] = [], []
    for topic in topics:
        ask_state = AskState.Asked if topic in asked else AskState.NotAskedOverLimit if topic in over_limit else AskState.NotAQuestion
        result["points"].append(point_of(topic, ask_state, said.get(topic.topic, StandInAnswer(Said.Nothing, "", ""))))
        answers.append(Decision(topic.topic, result["points"][-1]["choice"]))

    if not tests_wanted:
        state, written, detail = StepState.NotTried, None, "tests were not asked for in this run"
    elif topics:
        state, written, detail = step(calls, spend, asks["writing"], "write-tests", lambda a: write_tests(ticket, answers, notes, a))
    else:
        state, written, detail = StepState.NotTried, None, "the readings were not grouped"
    result["tests"] = {"state": state, "detail": detail,
                       "files": dict(written.files) if written else {},
                       "behaviours": dict(written.behaviours) if written else {}}
    result["usd"] = sum(call["usd"] for entry in calls for call in entry["spend"])

    (out / "calls.jsonl").write_text("".join(json.dumps(entry) + "\n" for entry in calls), encoding="utf-8")
    (out / "result.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", type=Path, required=True, action="append", help="a cases.json of the engine; repeat it")
    parser.add_argument("--write-tests", action="store_true")
    parser.add_argument("--with-issue", action="store_true", help="only tasks whose pull request closes an issue")
    parser.add_argument("--stand-in-again", type=Path, help="a stored run's folder: only ask the stand-in again")
    parser.add_argument("--write-tests-for", type=Path, help="a stored run's folder: only write the tests of its tickets")
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--count", type=int, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cap-usd", type=float, required=True)
    parser.add_argument("--model", default="claude-opus-5-5")
    parser.add_argument("--effort", default="high")
    arguments = parser.parse_args()

    cases = [case for path in arguments.cases for case in json.loads(path.read_text(encoding="utf-8"))]
    validated = sorted((case for case in cases if case["status"]["state"] == "Validated"
                        and case["human_text"]["state"] == "Fetched"
                        and (not arguments.with_issue or any(item["kind"] == "Issue" for item in case["human_text"]["items"]))),
                       key=lambda case: case["task_id"])
    chosen = random.Random(arguments.seed).sample(validated, arguments.count)

    spend = Spend()
    post = foundry.foundry_post(foundry.read_settings(), arguments.effort)
    shared = (post, arguments.model, MAX_TOKENS, foundry.OPUS_5_5, spend, arguments.cap_usd)
    asks = {"reading": json_call(*shared, READING_SCHEMA), "grouping": json_call(*shared, GROUPING_SCHEMA),
            "stand-in": json_call(*shared, STAND_IN_SCHEMA), "writing": messages_call(*shared)}
    if arguments.write_tests_for:
        writer = listed_files_call(json_call(*shared, FILES_SCHEMA))
        write_tests_for(arguments.write_tests_for, {case["task_id"]: case for case in cases}, writer, spend)
        print(f"total usd {round(spend.total_usd, 4)}")
        return
    if arguments.stand_in_again:
        stand_in_again(arguments.stand_in_again, {case["task_id"]: case for case in cases}, asks["stand-in"], spend)
        print(f"total usd {round(spend.total_usd, 4)}")
        return
    summary = {"cases": [str(path) for path in arguments.cases], "seed": arguments.seed, "model": arguments.model,
               "effort": arguments.effort, "validated_tasks": len(validated), "tasks": []}
    for case in chosen:
        result = run_task(case, asks, spend, arguments.out / case["task_id"], arguments.write_tests)
        summary["tasks"].append({"task_id": result["task_id"], "ticket": result["ticket_source"],
                                 "readings": [r["state"] for r in result["readings"]],
                                 "grouping": result["grouping"]["state"],
                                 "points": dict(Counter(point["kind"] for point in result["points"])),
                                 "asked": sum(point["ask"] == "Asked" for point in result["points"]),
                                 "stand_in": result["stand_in"]["state"],
                                 "answered": sum(point["basis"] == "Answered" for point in result["points"]),
                                 "tests": result["tests"]["state"],
                                 "usd": round(result["usd"], 4)})
        print(json.dumps(summary["tasks"][-1]), flush=True)
    summary["usd"] = round(spend.total_usd, 4)
    (arguments.out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"total usd {summary['usd']}")


if __name__ == "__main__":
    main()
