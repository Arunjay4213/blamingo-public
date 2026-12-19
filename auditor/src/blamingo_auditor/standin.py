"""A stand-in for the person who answers the questions, for the replay of merged pull requests only.

In use a person answers. In the replay that person is gone, so one model call reads what the people of the change
wrote (its pull request, comments and reviews, never the ticket) and says what their own words settle, and another
(`requirement_changes`) says whether those words change or take back a requirement of the ticket.
Every answer that is not Nothing rests on a quote that the script finds, as whole sentences or a whole line, in one
text they wrote, an offered choice too (decision 209).
"""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from blamingo_auditor.questions import ModelCall, Question
from blamingo_auditor.testwriter import subject_of
from blamingo_auditor.ticketread import Requirement, is_a_sentence_of

NOT_SAID = "not_said"
SAID_OTHERWISE = "said_otherwise"


class HumanTextKind(StrEnum):
    """The kinds of text people wrote about a change, by the engine's names (`engine/README.md`, cases.json)."""

    Issue = "Issue"
    IssueComment = "IssueComment"
    PullRequest = "PullRequest"
    PullRequestComment = "PullRequestComment"
    Review = "Review"
    ReviewComment = "ReviewComment"


@dataclass(frozen=True)
class HumanText:
    """One text a person wrote, as an item of the engine's `human_text`."""

    kind: HumanTextKind
    author: str
    text: str


class Said(StrEnum):
    """What people's own words do with a question.

    AChoice: they settle it as one of the choices on offer.
    SomethingElse: they settle it, and as none of the choices.
    Nothing: they do not settle it.
    """

    AChoice = "AChoice"
    SomethingElse = "SomethingElse"
    Nothing = "Nothing"


@dataclass(frozen=True)
class Answer:
    """What people's words do with one question.

    `choice` is the choice on offer as the question gives it for AChoice, and the stand-in's one sentence of what they
    chose for SomethingElse, which is kept for the record and never given to the writer (`pipeline.write_suite`).
    `quote` is the words of theirs the answer rests on, as the reply gave them.
    `quote_from` holds, in the order of HumanTextKind's members, each kind of text in which the quote is found.
    `subject` is the line that says what the quote is about when the quote is an item of a list or a row of a table
    (`testwriter.subject_of`, issue #511), in the first text it is found in, and the empty text otherwise; the writer
    is given it beside the quote. A person's answer has none.
    For Nothing, `choice` and `quote` are empty and `quote_from` too.
    """

    said: Said
    choice: str
    quote: str
    quote_from: tuple[HumanTextKind, ...]
    subject: str = ""


class StandInRefused(Exception):
    """The reply does not answer every question exactly once in one of the three ways, names a choice that is not on
    offer, gives no answer for SomethingElse, or rests an answer on a quote that is not whole sentences or a whole line
    of one text people wrote."""


# The shape a provider is asked to hold the reply to (`model.json_call`). The parser checks it again.
STAND_IN_SCHEMA = {
    "type": "object",
    "properties": {"answers": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "question": {"type": "string"},
            "choice": {"type": "string"},
            "quote": {"type": "string"},
            "answer": {"type": "string"},
        },
        "required": ["question", "choice", "quote", "answer"],
        "additionalProperties": False,
    }}},
    "required": ["answers"],
    "additionalProperties": False,
}

ANSWER_FIELDS = ("question", "choice", "quote", "answer")


def squeezed(text: str) -> str:
    return " ".join(text.split())


def choice_ids(questions: Sequence[Question]) -> dict[str, dict[str, str]]:
    """Each question's id mapped to its choices by choice id."""
    return {
        f"q{q}": {f"q{q}c{c}": choice for c, choice in enumerate(question.choices, start=1)}
        for q, question in enumerate(questions, start=1)
    }


def answers_prompt(questions: Sequence[Question], written_by_people: Sequence[HumanText]) -> str:
    """The prompt of `answers`: what people wrote, each text headed by its kind and author, and each question with an
    id `q1`, `q2`, ... and its choices with ids `q1c1`, `q1c2`, ..."""
    listing = "\n".join(
        f"{question_id}: {question.topic}\n" + "\n".join(f"  {choice_id}: {choice}" for choice_id, choice in choices.items())
        for question, (question_id, choices) in zip(questions, choice_ids(questions).items(), strict=True)
    )
    written = _written(written_by_people)
    return (
        "Below is what the people of a project wrote about one change: its pull request, comments and reviews.\n"
        "The texts are in the order they were written. A pull request's opening text is often not brought up to date: "
        "where a later text changes or takes back what an earlier one says, what the later one says is what they "
        "settled, and the earlier one settles nothing.\n"
        "Below that are questions about how the change should behave, each with the choices on offer.\n"
        "For each question, say what these people's own words settle. Do not guess.\n"
        "- If they settle it as one of the choices, give that choice's id as `choice`, the sentence of theirs that "
        "settles it, copied word for word from one text, as `quote`, and leave `answer` empty.\n"
        f"- If they settle it in a way that is none of the choices, give {SAID_OTHERWISE} as `choice`, the sentence of "
        "theirs that settles it, copied word for word from one text, as `quote`, and what they chose, in one sentence, "
        "as `answer`.\n"
        f"- If they do not settle it, give {NOT_SAID} as `choice`, and leave `quote` and `answer` empty.\n"
        'Reply with one JSON object and nothing else, of the shape {"answers": [{"question": "q1", "choice": "q1c2", '
        '"quote": "", "answer": ""}]}, with every question exactly once.\n\n'
        f"What people wrote:\n{written}\n\nQuestions:\n{listing}\n"
    )


def _written(written_by_people: Sequence[HumanText]) -> str:
    return "\n\n".join(f"[{item.kind} by {item.author}]\n{item.text}" for item in written_by_people) or "(nothing)"


def parsed_items(reply: str) -> list[dict[str, str]]:
    """The reply's answers, each with exactly the four fields as texts, or StandInRefused.

    A key or field that STAND_IN_SCHEMA does not have refuses the reply, as the schema's additionalProperties does.
    """
    try:
        reply_object = json.loads(reply)
    except json.JSONDecodeError as error:
        raise StandInRefused(f"the reply is not JSON: {error}") from error
    if not isinstance(reply_object, dict) or set(reply_object) != {"answers"}:
        raise StandInRefused("the reply is not one object with the key answers and no other")
    items = reply_object["answers"]
    if not isinstance(items, list) or not all(
        isinstance(item, dict) and set(item) == set(ANSWER_FIELDS)
        and all(isinstance(item[field], str) for field in ANSWER_FIELDS)
        for item in items
    ):
        raise StandInRefused("the reply's answers are not items of exactly the four fields, each a text")
    return items


def answers(
    questions: Sequence[Question], written_by_people: Sequence[HumanText], ask: ModelCall,
) -> tuple[Answer, ...]:
    """Say what people's own words settle for each question, with one call of `ask`, in the order of the questions.

    The reply is one JSON object of the shape of STAND_IN_SCHEMA, with every question's id exactly once and no other,
    and each item's `choice` one of:
    - a choice id of that question: AChoice, with that choice; the quote must be found in what people wrote;
    - `SAID_OTHERWISE`: SomethingElse, with `answer` as the choice, which must not be empty; the quote must be found in
      what people wrote;
    - `NOT_SAID`: Nothing, whatever the other fields hold.
    A quote is found in a text when, with each run of white space made one space and none at the ends, it is not empty
    and is whole sentences or a whole line of that text (`ticketread.is_a_sentence_of`, the check a requirement's
    sentence passes), so a piece of a sentence that can say the opposite of the whole is refused. `quote_from` names
    every kind of text it is found in.
    Any other reply raises StandInRefused.
    No call is made when there is no question, and the answer is empty.
    The script checks that the quote is people's words, not that those words settle the question as the answer says.
    """
    if not questions:
        return ()
    items = parsed_items(ask(answers_prompt(questions, written_by_people)))
    ids = choice_ids(questions)
    given = {item["question"]: item for item in items}
    if len(given) != len(items) or set(given) != set(ids):
        raise StandInRefused("the reply does not answer every question exactly once")

    def found_in(question_id: str, quote: str) -> tuple[HumanTextKind, ...]:
        kinds = _kinds_found_in(quote, written_by_people)
        if not kinds:
            raise StandInRefused(
                f"{question_id}: the quote is not whole sentences or a whole line of one text people wrote: {quote!r}"
            )
        return kinds

    result = []
    for question_id, choices in ids.items():
        item = given[question_id]
        if item["choice"] == NOT_SAID:
            result.append(Answer(Said.Nothing, "", "", ()))
        elif item["choice"] == SAID_OTHERWISE:
            if not item["answer"].strip():
                raise StandInRefused(f"{question_id}: something else is said, and no answer is given")
            result.append(Answer(
                Said.SomethingElse, item["answer"].strip(), item["quote"], found_in(question_id, item["quote"]),
                _subject_in(item["quote"], written_by_people),
            ))
        elif item["choice"] in choices:
            result.append(Answer(
                Said.AChoice, choices[item["choice"]], item["quote"], found_in(question_id, item["quote"]),
                _subject_in(item["quote"], written_by_people),
            ))
        else:
            raise StandInRefused(f"{question_id}: {item['choice']!r} is not a choice on offer")
    return tuple(result)


class RequirementFate(StrEnum):
    """What the people of the change did, in their own words, with one requirement of the ticket (issue #419).

    Unchanged: their words do not change it, or do not speak of it.
    Changed: their words settle it otherwise than the ticket's sentence says.
    Dropped: their words take it back, so the change need not do it.
    """

    Unchanged = "Unchanged"
    Changed = "Changed"
    Dropped = "Dropped"


@dataclass(frozen=True)
class RequirementChange:
    """What the people of the change did with one requirement.

    `sentence` is the requirement's sentence as `ticketread.requirements` gave it. `quote` is the words of theirs that
    change or drop it, as the reply gave them, and `quote_from` holds, in the order of HumanTextKind's members, each
    kind of text in which the quote is found. For Unchanged, `quote` is empty and `quote_from` too. `subject` is as
    `Answer.subject`, found in the first text that is not the issue.
    """

    sentence: str
    fate: RequirementFate
    quote: str
    quote_from: tuple[HumanTextKind, ...]
    subject: str = ""


class NoRequirementReview(StrEnum):
    """Why the replay was given no call to ask the stand-in whether the people changed a requirement. NotGiven: the
    caller has none, such as `replay-cases --replies` with a replies file without the kind `stand_in_requirements`;
    no requirement is reviewed and each reaches the writer as the ticket says it."""

    NotGiven = "NotGiven"


# The shape a provider is asked to hold the reply of `requirement_changes` to (`model.json_call`). The parser checks
# it again.
REQUIREMENT_CHANGES_SCHEMA = {
    "type": "object",
    "properties": {"requirements": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "requirement": {"type": "string"},
            "fate": {"type": "string", "enum": [fate.value for fate in RequirementFate]},
            "quote": {"type": "string"},
        },
        "required": ["requirement", "fate", "quote"],
        "additionalProperties": False,
    }}},
    "required": ["requirements"],
    "additionalProperties": False,
}


def requirement_changes_prompt(requirements: Sequence[Requirement], written_by_people: Sequence[HumanText]) -> str:
    """The prompt of `requirement_changes`: what people wrote, each text headed by its kind and author as in
    `answers_prompt`, and each requirement's sentence with an id `r1`, `r2`, ... in the order given.

    It asks, for each requirement, whether the people's own words, in the pull request, its comments and its reviews,
    change it or take it back, with the rule of `answers_prompt` that a later text wins over an earlier one; and it
    asks for the sentence of theirs that does so, copied word for word from one text, and never a guess.
    """
    listing = "\n".join(f"r{number}: {item.sentence}" for number, item in enumerate(requirements, start=1))
    return (
        "Below is what the people of a project wrote about one change: its issue, pull request, comments and reviews.\n"
        "The texts are in the order they were written. A pull request's opening text is often not brought up to date: "
        "where a later text changes or takes back what an earlier one says, what the later one says is what they "
        "settled, and the earlier one settles nothing.\n"
        "Below that are the requirements of the change, each a sentence of the issue.\n"
        "For each requirement, say whether these people's own words in the pull request, its comments or its reviews "
        "change it or take it back. Do not guess: a requirement their words do not speak of is unchanged.\n"
        f"- If their words settle it otherwise than its sentence says, give {RequirementFate.Changed.value} as `fate` "
        "and the sentence of theirs that does so, copied word for word from one text that is not the issue, as "
        "`quote`.\n"
        f"- If their words take it back, so the change need not do it, give {RequirementFate.Dropped.value} as `fate` "
        "and the sentence of theirs that does so, copied word for word from one text that is not the issue, as "
        "`quote`.\n"
        f"- Otherwise give {RequirementFate.Unchanged.value} as `fate` and leave `quote` empty.\n"
        'Reply with one JSON object and nothing else, of the shape {"requirements": [{"requirement": "r1", '
        f'"fate": "{RequirementFate.Unchanged.value}", "quote": ""}}]}}, with every requirement exactly once.\n\n'
        f"What people wrote:\n{_written(written_by_people)}\n\nRequirements:\n{listing}\n"
    )


REQUIREMENT_FIELDS = ("requirement", "fate", "quote")


def requirement_changes(
    requirements: Sequence[Requirement], written_by_people: Sequence[HumanText], ask: ModelCall,
) -> tuple[RequirementChange, ...]:
    """Ask the stand-in, with one call of `ask`, whether the people of the change changed or dropped any requirement of
    the ticket, and give one RequirementChange per requirement, in the order given. Replay only: in use a person answers
    (issue #419).

    The reply is one JSON object of the shape of REQUIREMENT_CHANGES_SCHEMA, with every requirement's id (`r1`, `r2`,
    ...) exactly once and no other, and each `fate` a RequirementFate's value.
    For Changed and Dropped the quote must be whole sentences or a whole line (`ticketread.is_a_sentence_of`) of one
    text people wrote that is not of the kind Issue, since the issue is the ticket the requirement comes from; the
    checks on a quote of `answers` apply, and `quote_from` names every kind of text it is found in. A quote that is
    also whole sentences or a whole line of the issue, or the requirement's own sentence, is refused: words the
    pull request copies from the issue change nothing the ticket says.
    For Unchanged the quote and `quote_from` are empty, whatever the reply's quote holds.
    Any other reply raises StandInRefused.
    No call is made when there is no requirement, and the result is empty.
    The script checks that the quote is people's words, not that those words change the requirement as the reply says.
    """
    if not requirements:
        return ()
    try:
        reply_object = json.loads(ask(requirement_changes_prompt(requirements, written_by_people)))
    except json.JSONDecodeError as error:
        raise StandInRefused(f"the reply is not JSON: {error}") from error
    if not isinstance(reply_object, dict) or set(reply_object) != {"requirements"}:
        raise StandInRefused("the reply is not one object with the key requirements and no other")
    items = reply_object["requirements"]
    if not isinstance(items, list) or not all(
        isinstance(item, dict) and set(item) == set(REQUIREMENT_FIELDS)
        and all(isinstance(item[field], str) for field in REQUIREMENT_FIELDS)
        for item in items
    ):
        raise StandInRefused("the reply's requirements are not items of exactly the three fields, each a text")
    ids = [f"r{number}" for number in range(1, len(requirements) + 1)]
    given = {item["requirement"]: item for item in items}
    if len(given) != len(items) or set(given) != set(ids):
        raise StandInRefused("the reply does not give every requirement exactly once")
    not_the_ticket = [item for item in written_by_people if item.kind is not HumanTextKind.Issue]
    the_ticket = [item for item in written_by_people if item.kind is HumanTextKind.Issue]

    result = []
    for requirement_id, requirement in zip(ids, requirements, strict=True):
        item = given[requirement_id]
        if item["fate"] not in RequirementFate.__members__:
            raise StandInRefused(f"{requirement_id}: {item['fate']!r} is not a fate")
        fate = RequirementFate(item["fate"])
        if fate is RequirementFate.Unchanged:
            result.append(RequirementChange(requirement.sentence, fate, "", ()))
            continue
        if not _kinds_found_in(item["quote"], not_the_ticket):
            raise StandInRefused(
                f"{requirement_id}: the quote is not whole sentences or a whole line of one text people wrote that is "
                f"not the issue: {item['quote']!r}"
            )
        if _kinds_found_in(item["quote"], the_ticket) or is_a_sentence_of(squeezed(item["quote"]), requirement.sentence):
            raise StandInRefused(
                f"{requirement_id}: the quote repeats the issue, so it changes nothing the ticket says: "
                f"{item['quote']!r}"
            )
        result.append(RequirementChange(
            requirement.sentence, fate, item["quote"], _kinds_found_in(item["quote"], written_by_people),
            _subject_in(item["quote"], not_the_ticket),
        ))
    return tuple(result)


def _subject_in(quote: str, written_by_people: Sequence[HumanText]) -> str:
    """`testwriter.subject_of` the quote in the first text, in the order given, of which it is whole sentences or a
    whole line; the empty text when it has none there."""
    wanted = squeezed(quote)
    holding = next((item.text for item in written_by_people if wanted and is_a_sentence_of(wanted, item.text)), "")
    return subject_of(quote, holding)


def _kinds_found_in(quote: str, written_by_people: Sequence[HumanText]) -> tuple[HumanTextKind, ...]:
    """Each kind of text, in the order of HumanTextKind's members, of which the quote, squeezed and not empty, is whole
    sentences or a whole line of one text."""
    wanted = squeezed(quote)
    kinds = {item.kind for item in written_by_people if wanted and is_a_sentence_of(wanted, item.text)}
    return tuple(kind for kind in HumanTextKind if kind in kinds)

