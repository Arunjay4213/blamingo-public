"""The form by MCP elicitation that asks the person to confirm the task's ticket (decision 230) and answer its questions (decision 206, A1), and the answers made from it."""

import re
import unicodedata
from enum import Enum
from typing import Any

from blamingo_connector.relay import Refusal, Refused

SOMETHING_ELSE = "Something else"
NO_ANSWER = "No answer"
SHAPE_KIND = "Shape"

TICKET_FIELD = "ticket"
"""The form's first field, whether the ticket the server gave is the person's; a question's id is `qN`, so never this."""
TICKET_CONFIRMED = "Yes, seal it"
TICKET_NOT_CONFIRMED = "No, it is not my ticket"
TICKET_TITLE = "Is the ticket in the chat the one you gave?"

QUESTION_ID = re.compile(r"q\d+")


class FormAction(Enum):
    Accept = "accept"
    Decline = "decline"
    Cancel = "cancel"


def questions_of(result: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Gives the questions of a `job-start` result, each with an `id` of the form `qN`, a `topic` and `choices` of `{"id", "text"}`.

    Raises `Refused` with `ServerFailed` when the result holds no such list, since the form cannot be made without it.
    The form tells a pick by its text alone, so a question whose offered choice texts (`_offered`) repeat, or take the form's own "Something else" or "No answer", is refused the same way.
    """
    questions = (result or {}).get("questions")
    if not isinstance(questions, list) or not all(_is_question(question) and _has_distinct_options(question) for question in questions):
        raise Refused(Refusal.ServerFailed, "The task waits for answers, but the server gave no questions in the contract's form.")
    return questions


LABEL_COLUMNS = 48
"""The terminal columns of a field's title, and of a choice's label, that Claude Code 2.1.326 shows whole.

It cuts a longer one to 47 columns and "…", whatever the terminal's width (issue #605).
It also shows a label as a JSON string, with a backslash before each double quote, when the label starts or ends with a
double quote, ends with "…", or holds a newline or a run of spaces; `_label` never makes such a label.
"""

CUT = " ..."


def form_schema(questions: list[dict[str, Any]]) -> dict[str, Any]:
    """Gives the elicitation's requested schema: the ticket's confirmation, then the questions of a `job-start` result.

    The first field, `TICKET_FIELD`, is a required string titled `TICKET_TITLE` whose `oneOf` offers `TICKET_CONFIRMED`
    and `TICKET_NOT_CONFIRMED`; a form with no question has this field alone.
    Question N of the list (`qN` by its id) gives a required string field `qN`, titled "N. " and its topic, whose `oneOf`
    offers its choices (`_offered`) in order, then "Something else" and "No answer".
    Each choice's value is its whole text, and its label is a letter and the start of its text (`_label`), so a label
    stays within what Claude Code shows whole.
    The field's description holds what the labels cannot: the topic whole, unless the title shows it whole, then the
    whole text of each choice its label does not show whole, on its own line after its letter.
    Claude Code shows a description whole, wrapped, in its default view, so the shape question shows each name and
    signature its topic lists.
    It also gives an optional string field `qN_words` for the person's own words.
    A question of kind `Shape` is made the same way.
    """
    properties: dict[str, Any] = {
        TICKET_FIELD: {
            "type": "string",
            "title": TICKET_TITLE,
            "description": f'The ticket is written in full in the chat above. Blamingo seals nothing unless you pick "{TICKET_CONFIRMED}".',
            "oneOf": [{"const": choice, "title": choice} for choice in (TICKET_CONFIRMED, TICKET_NOT_CONFIRMED)],
        }
    }
    for number, question in enumerate(questions, start=1):
        qid = question["id"]
        title = _label(f"{number}.", question["topic"])
        lines = [] if title == f"{number}. {question['topic']}" else [question["topic"]]
        options = []
        for index, choice in enumerate(_offered(question)):
            mark = f"{_letter(index)}."
            label = _label(mark, choice["text"])
            if label != f"{mark} {choice['text']}":
                lines.append(f"{mark} {choice['text']}")
            options.append({"const": choice["text"], "title": label})
        properties[qid] = {
            "type": "string",
            "title": title,
            "description": "\n".join(lines),
            "oneOf": options + [{"const": SOMETHING_ELSE, "title": SOMETHING_ELSE}, {"const": NO_ANSWER, "title": NO_ANSWER}],
        }
        properties[f"{qid}_words"] = {
            "type": "string",
            "title": f"{number}. Your own words",
            "description": f'Used when you pick "{SOMETHING_ELSE}".',
        }
    required = [TICKET_FIELD, *(question["id"] for question in questions)]
    return {"type": "object", "properties": properties, "required": required}


def not_asked_of(result: dict[str, Any] | None) -> list[str]:
    """Gives the topic of each open point a `job-start` result names under `over_the_limit`, which its limit left unasked; a result without that list, or an item without a text topic, adds none."""
    points = (result or {}).get("over_the_limit")
    if not isinstance(points, list):
        return []
    return [point["topic"] for point in points if isinstance(point, dict) and isinstance(point.get("topic"), str)]


NOT_ASKED = "Blamingo found more open points than it asks about. It does not ask these, and no sealed test checks them:"


def form_text(task: str, ticket: str, questions: list[dict[str, Any]], not_asked: list[str]) -> str:
    """What the agent writes in the chat before the form, so the person reads the ticket and the questions whole in any view of the editor.

    A line naming the task, then the ticket exactly as given, then what the form's first field asks, then the questions
    (`_questions_text`), or a line saying there is none, then, when the limit left open points unasked (`not_asked`),
    `NOT_ASKED` and one line `- <topic>` each (review of 2026-12-12, A9); a blank line parts each from the next.
    """
    parts = [
        f"The ticket of Blamingo task {task}, exactly as Blamingo received it:",
        ticket,
        f'The form first asks whether this is the ticket you gave: "{TICKET_CONFIRMED}" or "{TICKET_NOT_CONFIRMED}". '
        "Blamingo seals nothing from a ticket you do not confirm.",
    ]
    parts += ["Blamingo's questions about it:", _questions_text(questions)] if questions else ["Blamingo has no question about it."]
    if not_asked:
        parts += [NOT_ASKED, "\n".join(f"- {topic}" for topic in not_asked)]
    return "\n\n".join(parts)


def _questions_text(questions: list[dict[str, Any]]) -> str:
    """Each question is "N. " and its whole topic, as the form's title starts, then each choice the form offers (`_offered`)
    whole after its letter, as its label in the form starts, then "Something else" and "No answer"; a blank line parts
    the topic from its choices and one question from the next.
    """
    parts = []
    for number, question in enumerate(questions, start=1):
        choices = [f"{_letter(index)}. {choice['text']}" for index, choice in enumerate(_offered(question))]
        choices += [f"{SOMETHING_ELSE}: your own words", NO_ANSWER]
        parts.append(f"{number}. {question['topic']}\n\n" + "\n".join(choices))
    return "\n\n".join(parts)


def form_message(task: str, count: int) -> str:
    """The form's message, in at most four short lines, since Claude Code 2.1.326 shows at most four lines of it and cuts each at the terminal's width."""
    lines = [
        f"Blamingo seals tests for task {task} only from a ticket you confirm.",
        "First: is the ticket written in full in the chat above the one you gave?",
    ]
    if count:
        asked = "1 question" if count == 1 else f"{count} questions"
        lines += [
            f"Then {asked}, each written in full in the chat, by number and letter.",
            f'Pick a choice by its letter, or "{SOMETHING_ELSE}" and your own words, or "{NO_ANSWER}".',
        ]
    return "\n".join(lines)


def _label(mark: str, text: str) -> str:
    """`mark` and `text` as one line Claude Code shows whole: at most `LABEL_COLUMNS` columns, cut after a whole word
    and ended with `CUT` when longer, with each run of spaces or newlines made one space and each double quote a single
    quote, so the label neither starts nor ends with a double quote nor ends with "…".
    """
    words = text.replace('"', "'").replace("…", "...").split()
    label = " ".join([mark, *words])
    if _columns(label) <= LABEL_COLUMNS:
        return label
    kept = mark
    for word in words:
        if _columns(f"{kept} {word}{CUT}") > LABEL_COLUMNS:
            break
        kept = f"{kept} {word}"
    if kept == mark:
        kept = f"{mark} " + _cut_to_columns(words[0], LABEL_COLUMNS - _columns(f"{mark} {CUT}"))
    return kept + CUT


def _cut_to_columns(text: str, width: int) -> str:
    kept = ""
    for character in text:
        if _columns(kept + character) > width:
            break
        kept += character
    return kept


def _columns(text: str) -> int:
    """The terminal columns `text` takes, as Claude Code counts them: two for a wide character, none for a combining one."""
    return sum(
        0 if unicodedata.combining(character) else 2 if unicodedata.east_asian_width(character) in "WF" else 1
        for character in text
    )


def _letter(index: int) -> str:
    """A, B, ..., Z, AA, AB, ... for index 0, 1, ..."""
    letters = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        letters = chr(ord("A") + rest) + letters
    return letters


def ticket_confirmed(action: FormAction, content: dict[str, Any]) -> bool:
    """Whether the person accepted the form with `TICKET_CONFIRMED` picked; "No", any other value, a declined or a cancelled form is not a confirmation (decision 230)."""
    return action is FormAction.Accept and content.get(TICKET_FIELD) == TICKET_CONFIRMED


def person_answers(questions: list[dict[str, Any]], content: dict[str, Any]) -> dict[str, Any]:
    """Gives `{"answers": [...]}` from an accepted form, one item per question in order, in the form of `auditor/README.md`, "A person's answers", without `answered_by`.

    An offered choice's text gives `{"question", "choice"}` with that choice's id; "Something else" with words that are not blank gives `{"question", "words"}`; anything else gives `{"question", "no_answer": true}`.
    The ticket's confirmation is no answer, so it never reaches the test writer.
    """
    return {"answers": [_answer(question, content) for question in questions]}


def _answer(question: dict[str, Any], content: dict[str, Any]) -> dict[str, Any]:
    qid = question["id"]
    no_answer = {"question": qid, "no_answer": True}
    picked = content.get(qid)
    for choice in _offered(question):
        if picked == choice["text"]:
            return {"question": qid, "choice": choice["id"]}
    words = content.get(f"{qid}_words")
    if picked == SOMETHING_ELSE and isinstance(words, str) and words.strip():
        return {"question": qid, "words": words.strip()}
    return no_answer


def _offered(question: dict[str, Any]) -> list[dict[str, Any]]:
    """The choices the form offers as the question's own: all of them, except "No answer" in a question of kind `Shape`.

    The contract gives only a question of kind `Shape` the choice "No answer", beside "Agree" (issue #352, section 7); that one is the form's own, so a person who picks it gives `no_answer`.
    """
    if question.get("kind") != SHAPE_KIND:
        return question["choices"]
    return [choice for choice in question["choices"] if choice["text"] != NO_ANSWER]


def _has_distinct_options(question: dict[str, Any]) -> bool:
    texts = [choice["text"] for choice in _offered(question)] + [SOMETHING_ELSE, NO_ANSWER]
    return len(set(texts)) == len(texts)


def _is_question(question: Any) -> bool:
    return (
        isinstance(question, dict)
        and isinstance(question.get("id"), str)
        and QUESTION_ID.fullmatch(question["id"]) is not None
        and isinstance(question.get("topic"), str)
        and isinstance(question.get("choices"), list)
        and all(
            isinstance(choice, dict) and isinstance(choice.get("id"), str) and isinstance(choice.get("text"), str)
            for choice in question["choices"]
        )
    )
