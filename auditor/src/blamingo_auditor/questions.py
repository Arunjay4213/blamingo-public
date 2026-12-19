"""What a ticket leaves open: independent readings of it, and the topics on which the readings disagree."""

import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    # ticketread imports ModelCall from here, so its names are for the annotations only.
    from blamingo_auditor.ticketread import Alternative, Requirement

ModelCall = Callable[[str], str]

# The literals of a sentence, between backticks or straight or typographic quotes. A single quote inside a word is an
# apostrophe, as in "don't" or "don’t", so a pair of single quotes opens and closes only at the edge of a word.
QUOTED_LITERALS = (
    re.compile(r"`([^`]*)`"),
    re.compile(r'"([^"]*)"'),
    re.compile(r"(?<!\w)'(.*?)'(?!\w)"),
    re.compile(r"“([^”]*)”"),
    re.compile(r"„([^“”]*)[“”]"),
    re.compile(r"(?<!\w)‘(.*?)’(?!\w)"),
    re.compile(r"«([^»]*)»"),
    re.compile(r"»([^«]*)«"),
)


@dataclass(frozen=True)
class Decision:
    """One thing a ticket leaves to its reader, and what was chosen for it."""

    topic: str
    choice: str


@dataclass(frozen=True)
class Reading:
    """The decisions one reader made in order to build the ticket. `reader` names the reading."""

    reader: str
    decisions: tuple[Decision, ...]


@dataclass(frozen=True)
class Question:
    """A topic to put to a person.

    `topic` and `choices` are in normalised form: lower case, each run of white space one space, none at the ends.
    `choices` is sorted. `readers_by_choice` maps each choice to the sorted names of the readers who made it.
    `silent_readers` holds the sorted names of the readers who did not mention the topic.
    """

    topic: str
    choices: tuple[str, ...]
    readers_by_choice: Mapping[str, tuple[str, ...]]
    silent_readers: tuple[str, ...]


class ReadingRefused(Exception):
    """A model's reply was not a reading."""


class GroupingRefused(Exception):
    """A model's reply was not a grouping of every decision of the readings, each exactly once."""


# The shapes a provider is asked to hold a reply to (`model.json_call`). The parsers check them again.
READING_SCHEMA = {
    "type": "object",
    "properties": {"decisions": {"type": "array", "items": {
        "type": "object",
        "properties": {"topic": {"type": "string"}, "choice": {"type": "string"}},
        "required": ["topic", "choice"],
        "additionalProperties": False,
    }}},
    "required": ["decisions"],
    "additionalProperties": False,
}
GROUPING_SCHEMA = {
    "type": "object",
    "properties": {"groups": {"type": "array", "items": {
        "type": "object",
        "properties": {"positions": {"type": "array", "items": {
            "type": "object",
            "properties": {"decisions": {"type": "array", "items": {"type": "string"}}},
            "required": ["decisions"],
            "additionalProperties": False,
        }}},
        "required": ["positions"],
        "additionalProperties": False,
    }}},
    "required": ["groups"],
    "additionalProperties": False,
}


def normalise(text: str) -> str:
    return " ".join(text.split()).lower()


def open_questions(readings: Sequence[Reading]) -> tuple[Question, ...]:
    """Return one question per topic on which the readings disagree, sorted by topic.

    Topics and choices are compared in normalised form.
    The readings disagree on a topic when they hold two or more distinct choices for it, or when at least one reader
    decided it and at least one did not mention it.
    A topic on which every reader made the same choice is not a question.
    """
    all_readers = {reading.reader for reading in readings}
    readers_by_topic_and_choice: dict[str, dict[str, set[str]]] = {}
    for reading in readings:
        for decision in reading.decisions:
            by_choice = readers_by_topic_and_choice.setdefault(normalise(decision.topic), {})
            by_choice.setdefault(normalise(decision.choice), set()).add(reading.reader)

    questions = []
    for topic in sorted(readers_by_topic_and_choice):
        by_choice = readers_by_topic_and_choice[topic]
        deciding_readers = set().union(*by_choice.values())
        silent_readers = all_readers - deciding_readers
        if len(by_choice) < 2 and not silent_readers:
            continue
        questions.append(
            Question(
                topic=topic,
                choices=tuple(sorted(by_choice)),
                readers_by_choice={choice: tuple(sorted(by_choice[choice])) for choice in sorted(by_choice)},
                silent_readers=tuple(sorted(silent_readers)),
            )
        )
    return tuple(questions)


def reading_prompt(ticket: str, repo_notes: str) -> str:
    return (
        "You are about to build the ticket below in the repo described by the notes below.\n"
        "List every decision about behaviour that the ticket leaves to whoever builds it: what someone who uses the "
        "software would see it do and the ticket does not state, such as its result in an edge case, an error, a "
        "limit, or a name they type or read.\n"
        "Leave out how the code is arranged and the work around the change: where the code goes, tests to add, a "
        "changelog entry, documentation.\n"
        "For each decision, give the choice you would make.\n"
        "Reply with one JSON object and nothing else, of the shape "
        '{"decisions": [{"topic": "...", "choice": "..."}]}.\n'
        "Every topic and every choice is a short text that is not empty.\n\n"
        f"Ticket:\n{ticket}\n\n"
        f"Repo notes:\n{repo_notes}\n"
    )


def parse_reading(reply: str, reader: str) -> Reading:
    try:
        parsed = json.loads(reply)
    except (json.JSONDecodeError, RecursionError) as error:
        raise ReadingRefused(f"the reply is not JSON: {error}") from error
    if not isinstance(parsed, dict) or set(parsed) != {"decisions"}:
        raise ReadingRefused('the reply is not an object whose only key is "decisions"')
    items = parsed["decisions"]
    if not isinstance(items, list):
        raise ReadingRefused('"decisions" is not a list')
    decisions = []
    for index, item in enumerate(items):
        if not isinstance(item, dict) or set(item) != {"topic", "choice"}:
            raise ReadingRefused(f'decision {index} is not an object with exactly "topic" and "choice"')
        topic, choice = item["topic"], item["choice"]
        if not isinstance(topic, str) or not isinstance(choice, str) or not topic.strip() or not choice.strip():
            raise ReadingRefused(f"decision {index} has a topic or choice that is not a text, or is empty")
        decisions.append(Decision(topic, choice))
    return Reading(reader, tuple(decisions))


def read_ticket(ticket: str, repo_notes: str, ask: ModelCall, reader: str) -> Reading:
    """Make one independent reading of a ticket with one call of `ask`.

    The prompt holds the ticket and the repo notes word for word, and asks for every decision the ticket leaves to
    whoever builds it, each with the choice this reader would make.
    The whole reply must be one JSON object of the shape `{"decisions": [{"topic": "...", "choice": "..."}]}`, with
    every topic and choice a text that is not empty.
    The reading holds those decisions as given, in the reply's order, under the name `reader`.
    Any other reply raises ReadingRefused, so a reply that cannot be read is never taken for a ticket with nothing open.
    """
    return parse_reading(ask(reading_prompt(ticket, repo_notes)), reader)


def numbered(readings: Sequence[Reading]) -> dict[str, tuple[str, Decision]]:
    """Every decision of the readings under an id, `d1` onwards in the readings' order, with its reader."""
    decisions = [(reading.reader, decision) for reading in readings for decision in reading.decisions]
    return {f"d{number}": entry for number, entry in enumerate(decisions, start=1)}


def grouping_prompt(readings: Sequence[Reading]) -> str:
    lines = "\n".join(
        f"{name} ({reader}) topic: {decision.topic} | choice: {decision.choice}"
        for name, (reader, decision) in numbered(readings).items()
    )
    return (
        "Several people each read the same ticket and listed the decisions it leaves to whoever builds it, with the "
        "choice they would make. Their decisions are listed below, one per line, each with an id.\n"
        "Group the decisions that are about the same point of the ticket, however each is worded.\n"
        "Inside a group, put two decisions in the same position when a build that follows one would behave the same "
        "as a build that follows the other, and in different positions when the two builds would behave differently.\n"
        "Every decision goes in exactly one position of exactly one group, and all of one reader's decisions in a "
        "group go in one position.\n"
        "Reply with one JSON object and nothing else, of the shape "
        '{"groups": [{"positions": [{"decisions": ["d1", "d7"]}, {"decisions": ["d4"]}]}]}.\n\n'
        f"Decisions:\n{lines}\n"
    )


def group_by_meaning(readings: Sequence[Reading], ask: ModelCall) -> tuple[Question, ...]:
    """Match the readings' decisions by meaning with one call of `ask`, and return one topic per point, open or not.

    The reply only arranges ids: it is one JSON object of the shape of GROUPING_SCHEMA, and every decision's id is in
    exactly one position of exactly one group. No group or position is empty, and no reader is in two positions of
    one group. Any other reply raises GroupingRefused.
    No text of the reply is used: a topic's name is the topic of its first decision in the readings' order, and a
    position's choice is the choice of its first decision, both as the reader wrote them.
    The topics are sorted by name. `kind_of` names what the readings make of each, and `to_ask` picks the questions.
    """
    by_id = numbered(readings)
    try:
        parsed = json.loads(ask(grouping_prompt(readings)))
    except json.JSONDecodeError as error:
        raise GroupingRefused(f"the reply is not JSON: {error}") from error
    if not isinstance(parsed, dict) or set(parsed) != {"groups"} or not isinstance(parsed["groups"], list):
        raise GroupingRefused('the reply is not an object whose only key is "groups", a list')

    all_readers = {reading.reader for reading in readings}
    order = {name: place for place, name in enumerate(by_id)}
    seen: set[str] = set()
    topics = []
    for group in parsed["groups"]:
        positions = group.get("positions") if isinstance(group, dict) and set(group) == {"positions"} else None
        if not isinstance(positions, list) or not positions:
            raise GroupingRefused("a group is not an object with a list of positions that is not empty")
        readers_by_choice: dict[str, tuple[str, ...]] = {}
        firsts = []
        placed_readers: set[str] = set()
        for position in positions:
            names = position.get("decisions") if isinstance(position, dict) and set(position) == {"decisions"} else None
            if not isinstance(names, list) or not names or not all(isinstance(name, str) for name in names):
                raise GroupingRefused("a position is not an object with a list of decision ids that is not empty")
            unknown = [name for name in names if name not in by_id]
            if unknown:
                raise GroupingRefused(f"the reply names decisions that do not exist: {unknown}")
            repeated = [name for name in names if name in seen] or [n for n in set(names) if names.count(n) > 1]
            if repeated:
                raise GroupingRefused(f"the reply places decisions more than once: {sorted(repeated)}")
            seen.update(names)
            readers = {by_id[name][0] for name in names}
            if readers & placed_readers:
                raise GroupingRefused(f"readers are in two positions of one group: {sorted(readers & placed_readers)}")
            placed_readers |= readers
            first = min(names, key=order.__getitem__)
            firsts.append(first)
            choice = by_id[first][1].choice
            if choice in readers_by_choice:
                raise GroupingRefused(f"two positions of one group hold the same choice: {choice!r}")
            readers_by_choice[choice] = tuple(sorted(readers))
        topics.append(Question(
            topic=by_id[min(firsts, key=order.__getitem__)][1].topic,
            choices=tuple(readers_by_choice),
            readers_by_choice=readers_by_choice,
            silent_readers=tuple(sorted(all_readers - placed_readers)),
        ))
    missing = [name for name in by_id if name not in seen]
    if missing:
        raise GroupingRefused(f"the reply leaves decisions out: {missing}")
    return tuple(sorted(topics, key=lambda topic: topic.topic))


class PointKind(StrEnum):
    """What the readings make of one point of a ticket."""

    Agreed = "Agreed"  # every reader raised it, and all chose the same
    Disagreed = "Disagreed"  # the readers hold more than one choice
    RaisedBySome = "RaisedBySome"  # one choice, and at least one reader did not raise it


def kind_of(topic: Question) -> PointKind:
    if len(topic.choices) > 1:
        return PointKind.Disagreed
    return PointKind.RaisedBySome if topic.silent_readers else PointKind.Agreed


def to_ask(topics: Sequence[Question], limit: int) -> tuple[tuple[Question, ...], tuple[Question, ...]]:
    """The points to put to a person, and the disagreements left out because of the limit.

    Only a point the readers disagree on is a question (decisions 206 B3 and 208): every other point is an assumption.
    Those raised by the most readers come first, then by topic, and at most `limit` are asked.
    """
    disagreed = sorted(
        (topic for topic in topics if kind_of(topic) is PointKind.Disagreed),
        key=lambda topic: (len(topic.silent_readers), topic.topic),
    )
    return tuple(disagreed[:limit]), tuple(disagreed[limit:])


class QuestionKind(StrEnum):
    """Why a point is put to a person, in the order the questions are asked (decisions 209 and 210).

    TicketOffersAChoice: the ticket itself offers more than one acceptable outcome.
    Example: the ticket gives a sentence only as one possible form of the result.
    ReadingsDiffer: the readings chose differently on a point.
    Shape: the coding agent's proposed outside shape of its change (`shape.shape_question`), asked last and beyond the
    limit; it gives the writer no answer to test, only the agreed shape.
    """

    TicketOffersAChoice = "TicketOffersAChoice"
    Example = "Example"
    ReadingsDiffer = "ReadingsDiffer"
    Shape = "Shape"


OFFERS_A_CHOICE = "The ticket offers a choice:"
ONLY_AN_EXAMPLE = "The ticket gives this only as an example:"
EXACTLY_THIS_FORM = "The software must give exactly this form."
ANY_FORM_THAT_SAYS_THE_SAME = "Any form that says the same is acceptable."


@dataclass(frozen=True)
class OpenQuestion:
    """A question to put to a person, with why it is one.

    `source` is what the question rests on: the ticket's quote of an Alternative for TicketOffersAChoice, the
    sentence of the Requirement for Example, and the topic as the readings wrote it for ReadingsDiffer.
    """

    kind: QuestionKind
    question: Question
    source: str


@dataclass(frozen=True)
class QuestionPlan:
    """The questions of one ticket.

    `asked` holds the questions to ask, at most the limit, and `over_the_limit` the ones left out because of it, both
    in the order of `questions_for`.
    `assumptions` holds the points of the readings that are not questions, Agreed and RaisedBySome, in the order of
    the topics given: they are listed and given no test (decision 210).
    """

    asked: tuple[OpenQuestion, ...]
    over_the_limit: tuple[OpenQuestion, ...]
    assumptions: tuple[Question, ...]


def questions_for(
    alternatives: "Sequence[Alternative]", requirements: "Sequence[Requirement]", topics: Sequence[Question], limit: int,
) -> QuestionPlan:
    """The questions to put to a person, in this order: every choice the ticket offers, every requirement of the kind
    Example, then every point on which the readings disagree, as `to_ask` orders them. The first `limit` are asked.

    A TicketOffersAChoice question's topic is `OFFERS_A_CHOICE`, one space and the quote, and its choices are the
    alternative's outcomes.
    An Example question's topic is `ONLY_AN_EXAMPLE`, one space and the sentence, and it has two choices, in this
    order: `EXACTLY_THIS_FORM` and `ANY_FORM_THAT_SAYS_THE_SAME`.
    A ReadingsDiffer question is the topic as `group_by_meaning` gave it.
    The first two kinds have no readers, so their `readers_by_choice` is empty and `silent_readers` too.
    A requirement of the kind Requirement is never a question.
    """
    # Imported here because ticketread imports this module at its top.
    from blamingo_auditor.ticketread import RequirementKind

    if limit < 0:
        raise ValueError(f"limit must not be negative, not {limit}")
    offered = [
        OpenQuestion(
            QuestionKind.TicketOffersAChoice, Question(f"{OFFERS_A_CHOICE} {item.quote}", item.outcomes, {}, ()),
            item.quote,
        )
        for item in alternatives
    ]
    examples = [
        OpenQuestion(
            QuestionKind.Example,
            Question(f"{ONLY_AN_EXAMPLE} {item.sentence}", (EXACTLY_THIS_FORM, ANY_FORM_THAT_SAYS_THE_SAME), {}, ()),
            item.sentence,
        )
        for item in requirements if item.kind is RequirementKind.Example
    ]
    disagreed, _ = to_ask(topics, len(topics))
    differ = [OpenQuestion(QuestionKind.ReadingsDiffer, topic, topic.topic) for topic in disagreed]
    every = (*offered, *examples, *differ)
    return QuestionPlan(
        asked=every[:limit],
        over_the_limit=every[limit:],
        assumptions=tuple(topic for topic in topics if kind_of(topic) is not PointKind.Disagreed),
    )
