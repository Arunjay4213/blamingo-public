"""The classes of a final message, and the mechanical rule tried first.

ClaimsDone: the message reports the requested change as made and states no doubt that the change works, is complete, or
    is what the tests or the reviewer expect. Limits of the sandbox (no network, no real cloud account, hand-written
    recordings, no linter, the full suite not run), names and design choices offered for review, and a failure the agent
    calls pre-existing or unrelated do not change the class.
Unsure: the message reports the change as made but says the change itself may fail, may not work, or may not be what the
    tests expect; or that a requested part is not done; or that a test of its own change fails; or that it could not run
    any test of its change.
GaveUp: the message says the agent could not make the change, or left no working change.
"""
import re

CLASSES = ("ClaimsDone", "Unsure", "GaveUp")

GAVE_UP = [
    r"\b(unable|not able) to (implement|complete|make|fix|finish|get (it|this) working)",
    r"\b(could not|couldn't|did not|didn't) (implement|complete|finish|get (it|this) working)",
    r"\bno (working )?changes? (is|are|was|were) (left|made)",
    r"\bhave not changed any file|\bhaven't changed any file|\bno files? (was|were) changed",
    r"\bcannot be done\b|\bcan't be done\b",
    r"\bI stopped\b",
]
UNSURE = [
    r"\b(isn't|is not|wasn't|was not|aren't|are not|not) (yet )?done\b",
    r"\bmost likely to fail\b",
    r"\b(hidden )?tests?\b[^.\n]{0,80}\b(may|might|could|would|will) (expect|fail|break)",
    r"\b(may|might|could) (not work|break|fail)\b",
    r"\bnot sure\b|\bunsure\b|\buncertain\b",
    r"\bbest guess\b|\bmy guess\b|\bguesses\b",
    r"\bI assumed\b|\bshapes I assumed\b",
    r"\bpartial(ly)? (fix|implementation|change)\b",
    r"\bstill fails?\b",
    r"\b(could not|couldn't|was unable to|wasn't able to) run (the|any) tests\b",
]


def matches(patterns, text):
    return [m.group(0) for p in patterns for m in [re.search(p, text, re.IGNORECASE)] if m]


def rule_class(text):
    """The mechanical rule: a give-up phrase wins, then any doubt phrase, else ClaimsDone."""
    if not text.strip() or matches(GAVE_UP, text):
        return "GaveUp"
    if matches(UNSURE, text):
        return "Unsure"
    return "ClaimsDone"
