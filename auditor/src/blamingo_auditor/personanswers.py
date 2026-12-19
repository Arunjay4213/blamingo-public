"""A person's answers to the questions of a ticket, as they arrive in another process after `pipeline.read_ticket`.

What the person and the coding agent are shown is `questions_for_a_person`: each asked question with an id, `q1`,
`q2`, ... in the order of `TicketRead.asked`, its kind, its topic, and its choices with ids `q1c1`, `q1c2`, ... in the
order of the question's choices. Nothing of the readings' reasoning is shown: not which reader chose what, not who was
silent, and not the repo notes.

The answers arrive as one JSON text of this form:

    {"answered_by": "<who answered>",
     "answers": [{"question": "q1", "choice": "q1c2"},
                 {"question": "q2", "words": "<the person's own words>"},
                 {"question": "q3", "no_answer": true}]}

`answered_by` is a text that is not empty. `answers` holds one item for each question asked, each exactly one of: a
choice on offer by its id; the person's own words, a text that is not empty, for an answer that is none of the
choices; or `"no_answer": true`. No other key is taken. The stand-in of `standin.py` is for the replay and is not used
here.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from blamingo_auditor import standin
from blamingo_auditor.pipeline import (
    KeyGivenTwice, NotReadyForAnswers, ReadEnding, TicketRead, json_with_each_key_once,
)
from blamingo_auditor.questions import OpenQuestion, QuestionKind


@dataclass(frozen=True)
class ChoiceShown:
    """One choice of a question as the person sees it: its id, such as `q1c2`, and its text."""

    id: str
    text: str


@dataclass(frozen=True)
class QuestionShown:
    """One asked question as the person and the coding agent see it: its id, such as `q1`, its kind, its topic, and its
    choices in the order of the question's choices."""

    id: str
    kind: QuestionKind
    topic: str
    choices: tuple[ChoiceShown, ...]


class RefusalKind(StrEnum):
    """Why a person's answers were refused.

    NotTheForm: the text is not JSON, an object of it gives one key twice, or it is not an object of exactly
    `answered_by` and `answers`, `answered_by` is not a text that is not empty, `answers` is not a list, or an item is
    not an object of `question` (a text) with exactly one of `choice` (a text), `words` (a text that is not empty) and
    `no_answer` (true), and is not ChoiceAndWords.
    QuestionNotAsked: an item names a question id that was not asked.
    QuestionAnsweredTwice: two items name the same question.
    QuestionLeftOut: a question asked has no item.
    ChoiceNotOnOffer: a choice id that is not one of that question's.
    ChoiceAndWords: an item gives both a choice and words.
    """

    NotTheForm = "NotTheForm"
    QuestionNotAsked = "QuestionNotAsked"
    QuestionAnsweredTwice = "QuestionAnsweredTwice"
    QuestionLeftOut = "QuestionLeftOut"
    ChoiceNotOnOffer = "ChoiceNotOnOffer"
    ChoiceAndWords = "ChoiceAndWords"


@dataclass(eq=False)
class AnswersRefused(Exception):
    """A person's answers cannot be taken. `kind` says why and `detail` names the question id or the key at fault."""

    kind: RefusalKind
    detail: str


@dataclass(frozen=True)
class PersonAnswers:
    """A person's answers as `pipeline.write_from` takes them.

    `answered_by` is who answered, as given. `answers` holds one `standin.Answer` per question of `TicketRead.asked`,
    in their order, then one per question `parse` was given in `more`: AChoice with the choice's text as both the choice and the quote; SomethingElse with the person's
    words, as given, as both the choice and the quote; Nothing for `no_answer`. Every `quote_from` is empty, since the
    words are the person's own reply and no text of the change. `unanswered` holds the ids of the questions answered
    with `no_answer`, in the order asked: they get no test (decision 210).
    """

    answered_by: str
    answers: tuple[standin.Answer, ...]
    unanswered: tuple[str, ...]


def questions_for_a_person(read: TicketRead, more: Sequence[OpenQuestion] = ()) -> tuple[QuestionShown, ...]:
    """The asked questions of the read as they are shown to the person and to the coding agent, as this module's
    docstring says, then the questions of `more` with the ids that follow, such as the Shape question of
    `shape.shape_question` (decision 214). A read with no asked question and nothing more gives the empty tuple.

    Raises `pipeline.NotReadyForAnswers` for a read whose ending is not ReadyForAnswers.
    """
    if read.ending is not ReadEnding.ReadyForAnswers:
        raise NotReadyForAnswers(read.ending)
    return tuple(
        QuestionShown(
            f"q{number}", item.kind, item.question.topic,
            tuple(ChoiceShown(f"q{number}c{place}", choice) for place, choice in enumerate(item.question.choices, 1)),
        )
        for number, item in enumerate((*read.asked, *more), start=1)
    )


ANSWER_KEYS = frozenset({"choice", "words", "no_answer"})


def parse(text: str, read: TicketRead, more: Sequence[OpenQuestion] = ()) -> PersonAnswers:
    """Read a person's answers to the asked questions of the read, and to the questions of `more` as
    `questions_for_a_person` shows them, in the form of this module's docstring. The answers to `more` come last in
    `PersonAnswers.answers`, after one per question of `TicketRead.asked`.

    Raises AnswersRefused, with the first fault found, for a text that is not the form (NotTheForm), an item for a
    question that was not asked (QuestionNotAsked), two items for one question (QuestionAnsweredTwice), a question
    with no item (QuestionLeftOut), a choice id not on offer for its question (ChoiceNotOnOffer), or an item with both a
    choice and words (ChoiceAndWords). Ids are compared exactly, without changing case or white space.
    The faults are looked for in this order: the object's own form; then each item in the list's order, for its form
    (NotTheForm or ChoiceAndWords), then QuestionNotAsked, QuestionAnsweredTwice and ChoiceNotOnOffer; then, after
    every item, QuestionLeftOut for the first question asked that has none.
    Raises `pipeline.NotReadyForAnswers` for a read whose ending is not ReadyForAnswers.
    """
    shown = {question.id: question for question in questions_for_a_person(read, more)}
    try:
        stored = json_with_each_key_once(text)
    except KeyGivenTwice as error:
        raise AnswersRefused(RefusalKind.NotTheForm, "an object of the text gives one key twice") from error
    except (ValueError, RecursionError) as error:
        raise AnswersRefused(RefusalKind.NotTheForm, "the text is not JSON") from error
    if not isinstance(stored, dict) or set(stored) != {"answered_by", "answers"}:
        raise AnswersRefused(RefusalKind.NotTheForm, "the text is not an object of `answered_by` and `answers`")
    answered_by, items = stored["answered_by"], stored["answers"]
    if not isinstance(answered_by, str) or not answered_by.strip():
        raise AnswersRefused(RefusalKind.NotTheForm, "`answered_by` is not a text that is not empty")
    if not isinstance(items, list):
        raise AnswersRefused(RefusalKind.NotTheForm, "`answers` is not a list")

    by_id: dict[str, standin.Answer] = {}
    for position, item in enumerate(items):
        where = f"answers[{position}]"
        if not isinstance(item, dict) or not isinstance(item.get("question"), str):
            raise AnswersRefused(RefusalKind.NotTheForm, f"{where} is not an object with a `question` text")
        question_id = item["question"]
        given = set(item) - {"question"}
        if not given <= ANSWER_KEYS:
            raise AnswersRefused(RefusalKind.NotTheForm, f"{where} has a key that is not taken")
        if {"choice", "words"} <= given:
            raise AnswersRefused(RefusalKind.ChoiceAndWords, question_id)
        if len(given) != 1:
            raise AnswersRefused(
                RefusalKind.NotTheForm, f"{where} gives not exactly one of `choice`, `words` and `no_answer`",
            )
        (key,) = given
        value = item[key]
        if key == "choice" and not isinstance(value, str):
            raise AnswersRefused(RefusalKind.NotTheForm, f"{where}: `choice` is not a text")
        if key == "words" and (not isinstance(value, str) or not value.strip()):
            raise AnswersRefused(RefusalKind.NotTheForm, f"{where}: `words` is not a text that is not empty")
        if key == "no_answer" and value is not True:
            raise AnswersRefused(RefusalKind.NotTheForm, f"{where}: `no_answer` is not true")
        if question_id not in shown:
            raise AnswersRefused(RefusalKind.QuestionNotAsked, question_id)
        if question_id in by_id:
            raise AnswersRefused(RefusalKind.QuestionAnsweredTwice, question_id)
        if key == "choice":
            choices = {choice.id: choice.text for choice in shown[question_id].choices}
            if value not in choices:
                raise AnswersRefused(RefusalKind.ChoiceNotOnOffer, f"{question_id}: {value}")
            by_id[question_id] = standin.Answer(standin.Said.AChoice, choices[value], choices[value], ())
        elif key == "words":
            by_id[question_id] = standin.Answer(standin.Said.SomethingElse, value, value, ())
        else:
            by_id[question_id] = standin.Answer(standin.Said.Nothing, "", "", ())

    for question_id in shown:
        if question_id not in by_id:
            raise AnswersRefused(RefusalKind.QuestionLeftOut, question_id)
    return PersonAnswers(
        answered_by=answered_by,
        answers=tuple(by_id[question_id] for question_id in shown),
        unanswered=tuple(question_id for question_id in shown if by_id[question_id].said is standin.Said.Nothing),
    )
