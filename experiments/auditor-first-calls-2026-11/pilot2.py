"""The second round of the pilot, after decision 209.

Run from `auditor/` on the machine that holds the images and the trees:
`uv run python ../experiments/auditor-first-calls-2026-11/pilot2.py --cases FILE ... --tasks ID ... --trees DIR --out DIR --cap-usd N`.
For each task it writes `<out>/<task id>/result.json` and `calls.jsonl`.

What is new against `first_calls.py`:
- one call first reads the ticket and the repo's outline: links the behaviour depends on (then the ticket is not
  auditable), choices the ticket itself offers, and the files to read;
- the readings and the test writer see the source of those files;
- a choice the ticket offers is a question, before the points on which the readings differ;
- an assumption is given to the test writer only when a sentence of the ticket, found word for word, supports it;
- the suite goes through the checks at the seal on the code before the change, which stop it: a refused suite is
  written once more with the faults in front of the writer, and each test file needs a guard that shares its set-up;
- a choice is cut down to what its quoted sentence supports, and a second call that sees only the sentence and the
  claim must agree that the claim follows from it;
- the tests run in the task's own image on the code before the change and on the merged change.
"""

import argparse
import dataclasses
import io
import json
import re
import subprocess
import sys
import tarfile
from collections import Counter
from enum import StrEnum
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import first_calls as fc  # noqa: E402
import run_tests  # noqa: E402

from blamingo_auditor import foundry, suitechecks  # noqa: E402
from blamingo_auditor.model import Spend, json_call  # noqa: E402
from blamingo_auditor.questions import (  # noqa: E402
    GROUPING_SCHEMA, READING_SCHEMA, Decision, PointKind, Question, group_by_meaning, kind_of, normalise, read_ticket,
    to_ask,
)
from blamingo_auditor.runner import ContainerRunner  # noqa: E402
from blamingo_auditor.testwriter import FILES_SCHEMA, listed_files_call, write_tests_with_claims  # noqa: E402

MAX_SOURCE_CHARS = 90_000
MAX_FILES = 12
SEAL_RUNS = 2
URL = re.compile(r"https?://[^\s)>\]\"']+")


class Auditable(StrEnum):
    Yes = "Yes"
    RestsOnAnOutsideDocument = "RestsOnAnOutsideDocument"


class NotSealed(StrEnum):
    """Why a point of the readings, or a choice the ticket offers, is given to no test."""

    NoSentenceOfTheTicketSupportsIt = "NoSentenceOfTheTicketSupportsIt"
    ReadingsDifferAndNobodySettledIt = "ReadingsDifferAndNobodySettledIt"
    TicketOffersAChoiceAndNobodySettledIt = "TicketOffersAChoiceAndNobodySettledIt"
    OverTheLimitOfQuestions = "OverTheLimitOfQuestions"
    QuoteDoesNotSupportTheChoice = "QuoteDoesNotSupportTheChoice"


class SealState(StrEnum):
    """Whether the suite the writer gave passed the checks at the seal, at once or after its one rewrite."""

    Sealed = "Sealed"
    SealedAfterRewrite = "SealedAfterRewrite"
    Refused = "Refused"


class NarrowRefused(fc.ScriptRefused):
    """A reply of the narrowing or of the check on it does not cover every pair exactly once."""


class PrepareRefused(fc.ScriptRefused):
    """The first call's reply names a link or a sentence that is not in the ticket, or is not the shape asked for."""


class SupportRefused(fc.ScriptRefused):
    """The support call's reply does not cover every point once, or quotes a sentence that is not in the ticket."""


PREPARE_SCHEMA = {
    "type": "object",
    "properties": {
        "outside_documents": {"type": "array", "items": {"type": "string"}},
        "alternatives": {"type": "array", "items": {
            "type": "object",
            "properties": {"quote": {"type": "string"}, "outcomes": {"type": "array", "items": {"type": "string"}}},
            "required": ["quote", "outcomes"],
            "additionalProperties": False,
        }},
        "files": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["outside_documents", "alternatives", "files"],
    "additionalProperties": False,
}
SUPPORT_SCHEMA = {
    "type": "object",
    "properties": {"support": {"type": "array", "items": {
        "type": "object",
        "properties": {"point": {"type": "string"}, "quote": {"type": "string"}},
        "required": ["point", "quote"],
        "additionalProperties": False,
    }}},
    "required": ["support"],
    "additionalProperties": False,
}


def sources_of(mirror: Path, commit: str) -> dict[str, str]:
    """The text of every Python file of the repo at the commit that is not a test, by path."""
    archive = subprocess.run(["git", f"--git-dir={mirror}", "archive", commit], check=True, capture_output=True).stdout
    sources = {}
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        for member in tar.getmembers():
            path = Path(member.name)
            if not member.isfile() or path.suffix != ".py" or fc.NOT_CODE_FOLDERS & set(path.parts) or path.name.startswith("test_"):
                continue
            try:
                sources[member.name] = tar.extractfile(member).read().decode("utf-8")
            except UnicodeDecodeError:
                continue
    return sources


def prepare(ticket: str, repo: str, outline: str, paths: set[str], ask) -> dict:
    """One call on the ticket and the outline; every link, sentence and path of the reply is checked against them."""
    reply = ask(
        "Below is a ticket and an outline of the repo it is for. Answer three things about the ticket.\n"
        "1. `outside_documents`: every link in the ticket to a document outside this repo on which the expected "
        "behaviour depends, so that the ticket cannot be built correctly without opening it, such as a specification "
        "or a design document. Copy each link exactly. A link given only as background, evidence or reference is "
        "not one, and neither is a link into this repo.\n"
        "2. `alternatives`: every place where the ticket itself offers more than one acceptable outcome and leaves the "
        "choice to whoever builds it. For each give `quote`, the ticket's own sentence copied word for word, and "
        "`outcomes`, each acceptable outcome in a few words. A ticket that offers no such choice gets an empty list.\n"
        f"3. `files`: the paths, as written in the outline, of the source files someone must read to build this "
        f"ticket, the most important first, at most {MAX_FILES}.\n"
        "Reply with one JSON object and nothing else.\n\n"
        f"Ticket:\n{ticket}\n\nThe repo is {repo}. Outline:\n{outline}\n"
    )
    try:
        parsed = json.loads(reply)
        links, alternatives, files = parsed["outside_documents"], parsed["alternatives"], parsed["files"]
        outcomes = [(item["quote"], [outcome for outcome in item["outcomes"]]) for item in alternatives]
    except (json.JSONDecodeError, KeyError, TypeError) as error:
        raise PrepareRefused(f"the reply is not the shape asked for: {error}") from error
    in_ticket = set(URL.findall(ticket))
    not_links = [link for link in links if link not in in_ticket or link.startswith(f"https://github.com/{repo}")]
    if not_links:
        raise PrepareRefused(f"links that are not in the ticket, or are into the repo: {not_links}")
    for quote, named in outcomes:
        if not fc.squeezed(quote) or fc.squeezed(quote) not in fc.squeezed(ticket):
            raise PrepareRefused(f"a quote that is not in the ticket: {quote[:120]!r}")
        if len(named) < 2 or not all(isinstance(outcome, str) and outcome.strip() for outcome in named):
            raise PrepareRefused("a choice with fewer than two outcomes")
    return {"outside_documents": links, "alternatives": [{"quote": quote, "outcomes": named} for quote, named in outcomes],
            "files": [path for path in files if path in paths][:MAX_FILES],
            "files_not_in_the_repo": [path for path in files if path not in paths]}


def notes_of(repo: str, outline: str, sources: dict[str, str], files: list[str]) -> tuple[str, list[str]]:
    """The repo notes: the outline, then the source of the chosen files up to a size; the files left out are named."""
    shown, left_out, used = [], [], 0
    for path in files:
        if used + len(sources[path]) > MAX_SOURCE_CHARS:
            left_out.append(path)
            continue
        used += len(sources[path])
        shown.append(f"=== {path} ===\n{sources[path]}")
    notes = (f"The repo is {repo}. Its modules and their public names:\n{outline}\n\n"
             "The source of the files this ticket is about, as they are today:\n" + "\n\n".join(shown))
    return notes, left_out


def support_of(ticket: str, points: list[Question], ask) -> dict[str, str]:
    """Each point's topic mapped to the ticket's sentence that supports its choice, or to the empty text."""
    listing = "\n".join(f"p{n}: {point.topic} -> {point.choices[0]}" for n, point in enumerate(points, start=1))
    reply = ask(
        "Below is a ticket, and points with the choice someone made for each when reading it.\n"
        "For each point, give as `quote` the sentence of the ticket, copied word for word, that states this choice or "
        "from which it follows directly. If no sentence of the ticket does, give an empty quote.\n"
        "Do not stretch: a sentence that only concerns the same subject, or that the choice merely does not "
        "contradict, is not support.\n"
        'Reply with one JSON object and nothing else, of the shape {"support": [{"point": "p1", "quote": "..."}]}, '
        "with every point exactly once.\n\n"
        f"Ticket:\n{ticket}\n\nPoints:\n{listing}\n"
    )
    try:
        items = json.loads(reply)["support"]
        given = {item["point"]: item["quote"] for item in items}
    except (json.JSONDecodeError, KeyError, TypeError) as error:
        raise SupportRefused(f"the reply is not the shape asked for: {error}") from error
    if len(items) != len(given) or set(given) != {f"p{n}" for n in range(1, len(points) + 1)}:
        raise SupportRefused("the reply does not cover every point exactly once")
    stretched = {name: quote[:120] for name, quote in given.items()
                 if not isinstance(quote, str) or (fc.squeezed(quote) and fc.squeezed(quote) not in fc.squeezed(ticket))}
    if stretched:
        raise SupportRefused(f"quotes that are not in the ticket: {stretched}")
    return {point.topic: fc.squeezed(given[f"p{n}"]) for n, point in enumerate(points, start=1)}


NARROW_SCHEMA = {
    "type": "object",
    "properties": {"claims": {"type": "array", "items": {
        "type": "object",
        "properties": {"pair": {"type": "string"}, "claim": {"type": "string"}},
        "required": ["pair", "claim"],
        "additionalProperties": False,
    }}},
    "required": ["claims"],
    "additionalProperties": False,
}
FOLLOWS_SCHEMA = {
    "type": "object",
    "properties": {"verdicts": {"type": "array", "items": {
        "type": "object",
        "properties": {"pair": {"type": "string"}, "follows": {"type": "boolean"}},
        "required": ["pair", "follows"],
        "additionalProperties": False,
    }}},
    "required": ["verdicts"],
    "additionalProperties": False,
}
WRITER_RULES = (
    "\n\nTwo more rules for the tests:\n"
    "- Every test file holds at least one test marked as guarding existing behaviour that uses the same set-up as the "
    "file's other tests (the same fixtures, files and helpers) and passes on the code as it is today, so that a "
    "mistake in the set-up shows before the change and is not taken for the missing behaviour.\n"
    "- A test of new behaviour must reach the code under test on the code as it is today and fail there because the "
    "behaviour is missing, never because its own set-up fails.\n"
)


def by_pair(reply: str, key: str, value: str, count: int) -> list:
    try:
        items = json.loads(reply)[key]
        given = {item["pair"]: item[value] for item in items}
    except (json.JSONDecodeError, KeyError, TypeError) as error:
        raise NarrowRefused(f"the reply is not the shape asked for: {error}") from error
    if len(items) != len(given) or set(given) != {f"c{n}" for n in range(1, count + 1)}:
        raise NarrowRefused("the reply does not cover every pair exactly once")
    return [given[f"c{n}"] for n in range(1, count + 1)]


def narrowed(pairs: list[tuple[str, str]], ask) -> list[str]:
    """For each quoted sentence and choice: the part of the choice the sentence supports, or the empty text."""
    listing = "\n".join(f"c{n}\n  sentence: {quote}\n  choice: {choice}" for n, (quote, choice) in enumerate(pairs, start=1))
    reply = ask(
        "Each pair below is a sentence someone wrote and a choice that is said to rest on it.\n"
        "For each pair, write as `claim` only the part of the choice that the sentence itself states or that follows "
        "from it directly, as one plain sentence about how the software behaves. Leave out every part of the choice "
        "the sentence does not settle: a type, a name, a number, a case, a condition it does not mention.\n"
        "A sentence that is a guess, a question or a hope settles nothing. If the sentence settles no part of the "
        "choice, give an empty claim.\n"
        'Reply with one JSON object and nothing else, of the shape {"claims": [{"pair": "c1", "claim": "..."}]}, with '
        "every pair exactly once.\n\n" + listing + "\n"
    )
    claims = by_pair(reply, "claims", "claim", len(pairs))
    if not all(isinstance(claim, str) for claim in claims):
        raise NarrowRefused("a claim that is not a text")
    return [" ".join(claim.split()) for claim in claims]


def follows(pairs: list[tuple[str, str]], ask) -> list[bool]:
    """For each sentence and claim, whether the sentence alone states or directly implies the claim. This call sees
    nothing but the pairs, so it cannot lean on the ticket or on the choice the claim was cut from."""
    listing = "\n".join(f"c{n}\n  sentence: {quote}\n  claim: {claim}" for n, (quote, claim) in enumerate(pairs, start=1))
    reply = ask(
        "For each pair below, decide whether the sentence, read alone, states the claim or the claim follows from it "
        "directly. Answer false when the claim says anything the sentence does not, when the sentence is a guess, a "
        "question or a hope, and when you would need to know more than the sentence to be sure.\n"
        'Reply with one JSON object and nothing else, of the shape {"verdicts": [{"pair": "c1", "follows": true}]}, '
        "with every pair exactly once.\n\n" + listing + "\n"
    )
    verdicts = by_pair(reply, "verdicts", "follows", len(pairs))
    if not all(isinstance(verdict, bool) for verdict in verdicts):
        raise NarrowRefused("a verdict that is not true or false")
    return verdicts


def files_without_a_guard(files: dict[str, str]) -> list[str]:
    import ast

    from blamingo_auditor.testwriter import collected_tests

    lacking = []
    for path, source in sorted(files.items()):
        roles = [suitechecks.read_claim(ast.get_docstring(function) or "").role for _, function in collected_tests(ast.parse(source))]
        if roles and suitechecks.Role.Guard not in roles:
            lacking.append(path)
    return lacking


def checks_of(files: dict[str, str], ticket: str, answers: list, base: Path, runner) -> dict:
    """The checks at the seal as this pilot applies them, with `held` true only when every one of them held."""
    report = suitechecks.check_suite(files, ticket, answers, base, runner, run_tests.TIMEOUT_S, SEAL_RUNS)
    import_root = base / "src" if (base / "src").is_dir() else base
    names = suitechecks.check_names(files, ticket, answers, import_root)
    record = faults_of(report)
    record["names_from_the_top_of_the_workspace"] = record.pop("names")
    record["names"] = {"root": str(import_root.relative_to(base)), "state": names.state, "reason": names.reason[:500],
                       "faults": [{"kind": fault.kind, "subject": fault.subject, "detail": fault.detail[:300]} for fault in names.faults]}
    record["files_without_a_guard"] = files_without_a_guard(files)
    gate = [record[name]["state"] for name in ("claims", "names", "checks_something", "steady")]
    record["held"] = all(state == suitechecks.CheckState.Held for state in gate) and not record["files_without_a_guard"]
    return record


def refusal_text(record: dict, base_detail: str) -> str:
    """What the writer is told when its tests are refused: every fault, and the end of the run on the code as it is."""
    lines = [f"- {name}: {fault['kind']} on {fault['subject']}: {fault['detail']}"
             for name in ("claims", "names", "checks_something", "steady") for fault in record[name]["faults"]]
    lines += [f"- {name}: could not be checked: {record[name]['reason']}" for name in ("claims", "names", "checks_something", "steady")
              if record[name]["state"] == suitechecks.CheckState.CouldNotBeChecked]
    lines += [f"- {path} holds no test marked as guarding existing behaviour" for path in record["files_without_a_guard"]]
    return ("\n\nAn earlier set of tests you wrote for this ticket was refused by these checks, run on the code as it is "
            "today. Write the tests again so that every check holds.\n" + "\n".join(lines)
            + "\nThe end of pytest's output for that set on the code as it is today:\n" + base_detail[-3000:] + "\n")


def faults_of(report) -> dict:
    return {name: {"state": check.state, "reason": check.reason[:500],
                   "faults": [{"kind": fault.kind, "subject": fault.subject, "detail": fault.detail[:300]} for fault in check.faults]}
            for name, check in (("claims", report.claims), ("names", report.names),
                                ("checks_something", report.checks_something), ("steady", report.steady))}


def run_task(case: dict, asks: dict, spend: Spend, trees: Path, out: Path, runner_for, limit: int) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    source, ticket, others = fc.ticket_of(case)
    mirror = Path(case["gold_workspace"]["mirror"])
    outline = fc.outline_of(mirror, case["base_commit"])
    sources = sources_of(mirror, case["base_commit"])
    calls: list[dict] = []
    result = {"task_id": case["task_id"], "ticket_source": source, "ticket_chars": len(ticket), "auditable": Auditable.Yes}

    def finish() -> dict:
        result["usd"] = sum(call["usd"] for entry in calls for call in entry["spend"])
        (out / "calls.jsonl").write_text("".join(json.dumps(entry) + "\n" for entry in calls), encoding="utf-8")
        (out / "result.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        return result

    state, prepared, detail = fc.step(calls, spend, asks["prepare"], "prepare",
                                      lambda a: prepare(ticket, case["repo"], outline, set(sources), a))
    result["prepare"] = {"state": state, "detail": detail, **(prepared or {})}
    if not prepared:
        return finish()
    if prepared["outside_documents"]:
        result["auditable"] = Auditable.RestsOnAnOutsideDocument
        return finish()
    notes, left_out = notes_of(case["repo"], outline, sources, prepared["files"])
    result["notes"] = {"chars": len(notes), "files_left_out_for_size": left_out}

    readings = []
    result["readings"] = []
    for reader in fc.READERS:
        state, reading, detail = fc.step(calls, spend, asks["reading"], reader, lambda a: read_ticket(ticket, notes, a, reader))
        result["readings"].append({"reader": reader, "state": state, "detail": detail, "decisions": len(reading.decisions) if reading else 0})
        if reading:
            readings.append(reading)
    state, topics, detail = (fc.step(calls, spend, asks["grouping"], "grouping", lambda a: group_by_meaning(readings, a))
                             if readings else (fc.StepState.NotTried, None, "no reading could be read"))
    result["grouping"] = {"state": state, "detail": detail}
    if topics is None:
        return finish()

    offered = [Question(f"The ticket offers a choice: {fc.squeezed(item['quote'])}", tuple(item["outcomes"]), {}, ())
               for item in prepared["alternatives"]]
    disagreed, _ = to_ask(topics, len(topics))
    wanted = [*offered, *disagreed]
    asked, over_limit = wanted[:limit], wanted[limit:]
    state, said, detail = (fc.step(calls, spend, asks["stand-in"], "stand-in", lambda a: fc.stand_in_answers(asked, others, a))
                           if asked else (fc.StepState.NotTried, None, "nothing to ask"))
    result["stand_in"] = {"state": state, "detail": detail}
    said = said or {}

    single = [topic for topic in topics if kind_of(topic) is not PointKind.Disagreed]
    state, support, detail = (fc.step(calls, spend, asks["support"], "support", lambda a: support_of(ticket, single, a))
                              if single else (fc.StepState.NotTried, None, "no point with one choice"))
    result["support"] = {"state": state, "detail": detail}
    support = support or {}

    candidates = []
    for topic in [*offered, *topics]:
        answer = said.get(topic.topic)
        if answer is not None and answer.said is not fc.Said.Nothing:
            candidates.append((topic, fc.TestBasis.Answered, answer.quote, answer.choice))
        elif topic not in offered and kind_of(topic) is not PointKind.Disagreed and support.get(topic.topic):
            candidates.append((topic, fc.TestBasis.Assumed, support[topic.topic], topic.choices[0]))
    claims, verdicts = [""] * len(candidates), [False] * len(candidates)
    if candidates:
        state, given, detail = fc.step(calls, spend, asks["narrow"], "narrow",
                                       lambda a: narrowed([(quote, choice) for _, _, quote, choice in candidates], a))
        result["narrow"] = {"state": state, "detail": detail}
        claims = given or claims
        kept = [n for n, claim in enumerate(claims) if claim]
        if kept:
            state, given, detail = fc.step(calls, spend, asks["follows"], "follows",
                                           lambda a: follows([(candidates[n][2], claims[n]) for n in kept], a))
            result["follows"] = {"state": state, "detail": detail}
            for n, verdict in zip(kept, given or [False] * len(kept)):
                verdicts[n] = verdict
    settled = {id(topic): (basis, quote, choice, claims[n], verdicts[n]) for n, (topic, basis, quote, choice) in enumerate(candidates)}

    answers, basis_by_topic, result["points"] = [], {}, []
    for topic in [*offered, *topics]:
        is_offer = topic in offered
        entry = {"topic": topic.topic, "kind": "TicketOffersAChoice" if is_offer else kind_of(topic), "choices": list(topic.choices)}
        if id(topic) in settled:
            basis, quote, choice, claim, verdict = settled[id(topic)]
            entry.update(basis=basis, quote=quote, choice_before_narrowing=choice, choice=claim, sealed=bool(claim) and verdict)
            if basis is fc.TestBasis.Answered:
                entry["quote_from"] = sorted({item["kind"] for item in others if fc.squeezed(quote) in fc.squeezed(item["text"])})
            if not entry["sealed"]:
                entry["why"] = NotSealed.QuoteDoesNotSupportTheChoice
        elif topic in over_limit:
            entry.update(sealed=False, why=NotSealed.OverTheLimitOfQuestions)
        elif is_offer:
            entry.update(sealed=False, why=NotSealed.TicketOffersAChoiceAndNobodySettledIt)
        elif kind_of(topic) is PointKind.Disagreed:
            entry.update(sealed=False, why=NotSealed.ReadingsDifferAndNobodySettledIt)
        else:
            entry.update(sealed=False, why=NotSealed.NoSentenceOfTheTicketSupportsIt)
        if entry["sealed"]:
            answers.append(Decision(topic.topic, entry["choice"]))
            basis_by_topic[normalise(topic.topic)] = entry["basis"]
        result["points"].append(entry)

    runner = runner_for(case)
    base, gold = trees / case["task_id"] / "base", trees / case["task_id"] / "gold"
    result["tests"] = {"answers": len(answers), "attempts": []}
    files, extra = {}, ""
    for attempt in ("first", "rewrite"):
        state, written, detail = fc.step(calls, spend, asks["writing"], f"write-tests-{attempt}",
                                         lambda a: write_tests_with_claims(ticket, answers, notes + WRITER_RULES + extra, a))
        record = {"attempt": attempt, "state": state, "detail": detail[:2000]}
        result["tests"]["attempts"].append(record)
        if not written:
            break
        files = dict(written.files)
        before = runner.run(base, files, run_tests.TIMEOUT_S)
        record["checks"] = checks_of(files, ticket, answers, base, runner)
        if record["checks"]["held"]:
            break
        extra = refusal_text(record["checks"], before.detail)
    last = result["tests"]["attempts"][-1]
    held = bool(last.get("checks", {}).get("held"))
    result["seal"] = (SealState.Refused if not held else
                      SealState.Sealed if len(result["tests"]["attempts"]) == 1 else SealState.SealedAfterRewrite)
    result["tests"]["files"] = files
    if not files:
        return finish()
    runs = {tree: runner.run(folder, files, run_tests.TIMEOUT_S) for tree, folder in (("base", base), ("gold", gold))}
    result["runs"] = {tree: {"state": run.state, "detail": run.detail[-2500:]} for tree, run in runs.items()}
    result["tests"]["tests"] = [{**test, **{tree: run_tests.outcome_of(test["test"], runs[tree].outcomes) for tree in runs}}
                                for test in fc.tests_with_basis(files, basis_by_topic)]
    return finish()


def container_runner(case: dict) -> ContainerRunner:
    return ContainerRunner(case["image"]["now"]["tag"], run_tests.PYTHON, run_tests.USER, run_tests.ENVIRONMENT[case["repo"]])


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
    asks = {"prepare": json_call(*shared, PREPARE_SCHEMA), "reading": json_call(*shared, READING_SCHEMA),
            "grouping": json_call(*shared, GROUPING_SCHEMA), "stand-in": json_call(*shared, fc.STAND_IN_SCHEMA),
            "support": json_call(*shared, SUPPORT_SCHEMA), "narrow": json_call(*shared, NARROW_SCHEMA),
            "follows": json_call(*shared, FOLLOWS_SCHEMA), "writing": listed_files_call(json_call(*shared, FILES_SCHEMA))}
    for task in arguments.tasks:
        result = run_task(cases[task], asks, spend, arguments.trees, arguments.out / task, container_runner, arguments.limit)
        tests = result.get("tests", {}).get("tests", [])
        print(json.dumps({
            "task_id": task, "auditable": result["auditable"],
            "points": dict(Counter(("sealed " + point["basis"]) if point["sealed"] else point["why"] for point in result.get("points", []))),
            "attempts": [attempt["state"] for attempt in result.get("tests", {}).get("attempts", [])], "seal": result.get("seal"),
            "outcomes": dict(Counter(f"{test['basis']} {test['role']} {test['base']}->{test['gold']}" for test in tests)),
            "usd": round(result["usd"], 4)}), flush=True)
    print(f"total usd {round(spend.total_usd, 4)}")


if __name__ == "__main__":
    main()
