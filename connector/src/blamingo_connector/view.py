"""What of a task the coding agent may see: only the keys issue #352, section 3, lists."""

from typing import Any

from blamingo_connector.relay import TaskStatus

WHOLE_KEYS = (
    "state",
    "verdict",
    "failed_behaviours",
    "skipped_behaviours",
    "feedback",
    "attempts_used",
    "attempts_left",
    "edits_state",
    "certificate",
    "shape_state",
    "shape_reason",
    "shape_detail",
)
"""Keys of an open result passed to the agent as they are, when the value is of the contract's kind.

`shape_state`, `shape_reason` and `shape_detail` tell the agent at `Sealed` whether the person agreed to its shape, and their reason when they did not (issue #606).

`failed_behaviours` and `skipped_behaviours` are lists of strings, `certificate` an object, `attempts_used` and `attempts_left` integers, and the rest strings.
The certificate passes whole, since its signature covers every key it holds.
"""

LIST_KEYS = {
    "requirements": ("sentence", "kind"),
    "questions": ("topic", "choices"),
    "behaviours": ("name", "basis", "text"),
    "unanswered": ("topic",),
    "unnoticed_edits": ("path", "scope_kind", "scope", "first_line", "last_line", "kind"),
    "proofs": ("behaviour", "level", "detail"),
    "shape_faults": ("name", "fault", "detail"),
    "shape_missing": ("name", "detail"),
    "agreed_shape": ("name", "kind", "signature", "change"),
}
"""Keys of an open result whose value is a list of objects, each with the keys kept in every object."""

CHOICE_KEYS = ("text",)
"""The keys kept in each choice of a question."""


def for_agent(status: TaskStatus, token: str) -> dict[str, Any]:
    """Gives `{"task", "stage"}` and the keys of `WHOLE_KEYS` and `LIST_KEYS` that the task's result holds, each list item cut down to its listed keys.

    In a list item each kept value is a string or an integer, except a question's `choices`, a list of objects cut down to `CHOICE_KEYS`.
    Any other key of the result, at any depth outside the certificate, is left out, and so is a listed key whose value is not of the contract's kind.
    A listed value that holds `token` anywhere in its text is left out too, so a server that echoes the token never passes it on.
    A list item that is not an object, or keeps no key, is left out of its list.
    """
    shown: dict[str, Any] = {"task": status.task, "stage": status.stage.value}
    result = status.result or {}
    for key in WHOLE_KEYS:
        if key in result and _of_kind(key, result[key]) and not _holds(result[key], token):
            shown[key] = result[key]
    for key, item_keys in LIST_KEYS.items():
        if isinstance(result.get(key), list):
            items = [_cut(item, item_keys, token) for item in result[key] if isinstance(item, dict)]
            shown[key] = [item for item in items if item]
    return shown


def _of_kind(key: str, value: Any) -> bool:
    match key:
        case "failed_behaviours" | "skipped_behaviours":
            return isinstance(value, list) and all(isinstance(name, str) for name in value)
        case "certificate":
            return isinstance(value, dict)
        case "attempts_used" | "attempts_left":
            return _is_integer(value)
        case _:
            return isinstance(value, str)


def _cut(item: dict[str, Any], keys: tuple[str, ...], token: str) -> dict[str, Any]:
    kept: dict[str, Any] = {}
    for key in keys:
        value = item.get(key)
        if key == "choices":
            if isinstance(value, list):
                kept[key] = [cut for cut in (_cut(c, CHOICE_KEYS, token) for c in value if isinstance(c, dict)) if cut]
        elif isinstance(value, str) and token not in value or _is_integer(value):
            kept[key] = value
    return kept


def _holds(value: Any, token: str) -> bool:
    match value:
        case str():
            return token in value
        case list():
            return any(_holds(item, token) for item in value)
        case dict():
            return any(_holds(key, token) or _holds(item, token) for key, item in value.items())
        case _:
            return False


def _is_integer(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)
