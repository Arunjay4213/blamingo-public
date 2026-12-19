"""The subject: the process that runs the change's code for one sealed test, and the wire it answers the judge on.

This file uses only the standard library, because the subject runs it with the audited repo's own Python.
It is started with this file's source passed as an argument (`python -c <source>`), so standard input stays free for
the wire, and its working folder is a copy of the workspace.
It holds no test file and is told no test's name, source or docstring.

The wire is one JSON object per line, UTF-8, on the subject's standard input (from the judge) and its standard output
(to the judge).
Every message has the key `kind`, a member of `Kind` by its value, and the key `id`, a whole number.
Each side numbers its own requests from 1 upwards, in the order it writes them; an answer (`Returned` or `Raised`)
carries the id of the request it answers.

Several threads of either side may talk at once (issue #611), so every request says where it is made: `within` is the
id of the other side's request whose answer is being worked out on the thread that makes it (a nested request), or 0
for a request made outside any request of the other side.
- The judge's requests with `within` 0, those of a sealed test outside any callback, are served one at a time, in
  order, on the subject's main thread.
  One with `within` c is served on the thread of the subject that waits for the answer to its Callback c, as a call
  the judge's callable makes runs on the caller's thread in one process.
- The subject's Callback with `within` r comes from the thread serving the judge's request r and is answered on the
  judge's thread that waits for r. One with `within` 0 comes from a thread of the change's own, such as a queue's
  worker, at any time, and the judge answers it on a thread of its own while the sealed test runs, sleeps or polls.
A request whose `within` names no request of the other side still waiting for its answer, and an answer to no request
still waiting, are not valid.
The subject has one reader of its input, which hands each message to the thread it is for.
No message says how a test ended: the judge alone decides that.
Whatever the change's code prints, through `print`, `sys.stdout`, `sys.stderr` or file descriptor 1, and whatever a
child process it starts prints, goes to the subject's standard error: the wire is moved off descriptors 0 and 1 before
any code of the change runs (`_move_the_wire`).

The fields of each kind besides `kind` and `id`, each value in the form of `encode_value`:

| Kind | Fields |
|---|---|
| Import | `within`; `module`: the dotted name |
| GetAttr | `within`; `target`: a handle number; `name` |
| SetAttr | `within`; `target`; `name`; `value` |
| Call | `within`; `target`; `args`: a list of values; `kwargs`: an object of name to value |
| Operate | `within`; `operation`: a member of `Operation` by its value; `operands`: a list of values |
| IsInstance, IsSubclass | `within`; `value`: the object or class asked about; `classes`: the class, or a tuple of classes |
| RunCommand | `within`; `argv`: a list of texts; `input`: a text or null; `timeout_s`: a number |
| MakeTempDir | `within` |
| Release | `within`; `target` |
| Callback | `within`; `target`: a callback number; `args`; `kwargs` |
| Returned | `value`; `written`. RunCommand's value is a dict of `exit_code`, `output` and `error`; MakeTempDir's a path. |
| Raised | `class`, `qualname`, `mro`, `message`, `args`, `instance` (see below); `written` |

Every request of the judge, all but Callback above, also has `environment`: null, or `{"set": {name: text},
"unset": [name]}`, the variables the sealed test set, changed or removed in the judge's environment since the last
request that carried one, which the subject sets and removes before it serves the request (review A15).
No other key is allowed in a message.

Exit's operands are the object and three None when the with body ended without an exception; when it raised, they are
the object, the exception's class, its args, and None, and the subject calls `__exit__` with that class, an instance
made from the args, and None. When the exception came from this subject, the class is the `exception_class` form of the
remote class and the args are the ones it crossed with; otherwise the class is `{"builtin": name}` of its nearest
built-in exception class and the args are empty, because the judge's exception, a failed assertion of a sealed test
among them, would tell the subject the test's text. Its answer is whether `__exit__` returned a true value.

The JSON forms of `encode_value`: None, bool, int and str as themselves, and every other value as an object with one
key: `{"float": repr}`, `{"bytes": base64}`, `{"list": [...]}`, `{"tuple": [...]}`, `{"set": [...]}`,
`{"frozenset": [...]}`, `{"dict": [[key, value], ...]}`, `{"path": posix text}`, `{"handle": n}` (an object kept by the
subject), `{"callback": n}` (a callable kept by the judge), `{"exception_class": [n, qualname, mro, bases]}` (a class
of the subject that derives from BaseException, with its handle, and `bases` the `exception_class` forms of its direct
bases that are not built-in, at most `MAX_DEPTH` levels deep, so the judge's mirror of a class derives from the mirrors
of its bases; the judge sends a mirror's form with no bases, since the subject reads only the handle),
`{"builtin": name}` (a built-in exception class), and
`{"sent": k}` (in an answer only: the k-th list, dict or set of the request it answers, see below).
A value crosses by value when it is plain data: None, bool, int, float, str, bytes, list, tuple, dict, set, frozenset
and pathlib paths, of exactly those types, nested to at most `MAX_DEPTH` levels and `MAX_ITEMS` items in all.
A container may hold handles, except in a dict's keys and a set's items, which must be plain all the way down.
A value beyond the bounds, or with a handle where it must be plain, crosses whole as a handle.
A path arrives in the subject as a `pathlib.Path` and in the judge as a `pathlib.PurePosixPath`.
Values of the standard library (Decimal, Fraction, datetime, date, time, timedelta, UUID, complex, range), enum members
whose value is plain, named tuples, and instances of subclasses of int, str, float and bytes cross by value too, in the
forms of `StandardForm`, so an honest change is not failed for returning them.
Everything else crosses as a handle, a number that names an object kept by the side that owns it.
The Operate PlainValue asks for the plain value of an object of the subject (`plain_value_of`), so the judge can compare
it with its own data without asking the object's comparison methods.

By value means copied in and copied out, so a call behaves as it does in one process.
The lists, dicts and sets a request sends by value are numbered from 0 in the order the encoder meets them, each
container before what it holds.
The answer's `written` is a list with one entry per such container, in that order: the container's form (`{"list":
[...]}`, `{"dict": [...]}` or `{"set": [...]}`) holding what the receiving side's copy holds after the request, and the
sending side makes its own container hold the same, in place.
In `value` and in `written`, one of those copies crosses as `{"sent": k}`, so a call that returns or stores the
container it was given gives the sender its own container back.
A `Raised` answer whose copies could not cross back has `written` null; a `Returned` answer never has.

A callable the judge passes in crosses as a callback handle, which the subject calls with a `Callback` request.
An exception raised by the change's code crosses in a `Raised` answer as the handle of its class (`class`, an
`exception_class` form), its class's qualified name with its module (`qualname`), the names of the classes in its
class's method resolution order (`mro`), its message (`message`, `str` of it), its args when they are all plain
data (`args`, a list, else null), and the exception itself as a handle (`instance`, `{"handle": n}`), so the judge can
read an attribute the change set on it, such as `error.needed` (review A14).
A `Raised` answer of the judge to a Callback says only the nearest built-in exception class of the judge's exception:
`class` `{"builtin": name}`, that class's `qualname` and `mro`, an empty `message`, empty `args` and a null
`instance`, so the subject raises that class with no args and learns nothing of the sealed test's text.
"""

import sys

# Run as the subject by `python -c`, the working folder is first on the path, so a module of the change named like one
# of the standard library's below would replace it here; the folder goes back on the path once they are imported.
WORKING_FOLDER_ENTRY = ""
_path_held_back = __name__ == "__main__" and sys.path[:1] == [WORKING_FOLDER_ENTRY]
if _path_held_back:
    del sys.path[0]

import base64
import binascii
import builtins
import collections
import datetime
import decimal
import enum
import fractions
import functools
import importlib
import json
import keyword
import math
import operator
import os
import pathlib
import queue
import shutil
import signal
import subprocess
import tempfile
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import BinaryIO

MAX_LINE_BYTES = 16 * 1024 * 1024
MAX_DEPTH = 32
MAX_ITEMS = 100_000
# One level of a value is up to three levels of JSON (a dict's form, its list of pairs, a pair), and a message adds
# three more around its values (the message, a list of operands, an object of keyword arguments).
MAX_JSON_DEPTH = 3 * MAX_DEPTH + 3


class Kind(StrEnum):
    """The kinds of message on the wire.

    Sent by the judge: Import, GetAttr, SetAttr, Call, Operate, IsInstance, IsSubclass, RunCommand, MakeTempDir and
    Release, each answered by the subject.
    Sent by the subject while a request of the judge is pending: Callback, answered by the judge.
    Answers, sent by either side: Returned and Raised.
    """

    Import = "Import"
    GetAttr = "GetAttr"
    SetAttr = "SetAttr"
    Call = "Call"
    Operate = "Operate"
    IsInstance = "IsInstance"
    IsSubclass = "IsSubclass"
    RunCommand = "RunCommand"
    MakeTempDir = "MakeTempDir"
    Release = "Release"
    Callback = "Callback"
    Returned = "Returned"
    Raised = "Raised"


JUDGE_REQUESTS = frozenset(Kind) - {Kind.Callback, Kind.Returned, Kind.Raised}
ANSWERS = frozenset({Kind.Returned, Kind.Raised})


class Operation(StrEnum):
    """The special methods an Operate request applies to its operands, the first operand being the object asked.

    An operand may be a handle or a plain value, so `1 + remote` and `remote + 1` are both an Add.
    """

    Len = "Len"
    Iter = "Iter"
    Next = "Next"
    GetItem = "GetItem"
    SetItem = "SetItem"
    DelItem = "DelItem"
    Contains = "Contains"
    Eq = "Eq"
    Ne = "Ne"
    Lt = "Lt"
    Le = "Le"
    Gt = "Gt"
    Ge = "Ge"
    Hash = "Hash"
    Bool = "Bool"
    Repr = "Repr"
    Str = "Str"
    Enter = "Enter"
    Exit = "Exit"
    Add = "Add"
    Sub = "Sub"
    Mul = "Mul"
    TrueDiv = "TrueDiv"
    FloorDiv = "FloorDiv"
    Mod = "Mod"
    Pow = "Pow"
    Neg = "Neg"
    Pos = "Pos"
    Abs = "Abs"
    PlainValue = "PlainValue"


class WireError(Exception):
    """A line is not a valid message: not JSON, longer than MAX_LINE_BYTES, deeper than MAX_DEPTH, a wrong shape, or
    an unknown kind. The message says which."""


def _whole(value: object) -> bool:
    return type(value) is int


def _text(value: object) -> bool:
    return type(value) is str


def _anything(value: object) -> bool:
    return True


def _texts(value: object) -> bool:
    return type(value) is list and all(type(item) is str for item in value)


def _within(value: object) -> bool:
    return type(value) is int and value >= 0


def _variable_name(value: object) -> bool:
    return type(value) is str and value != "" and "=" not in value and "\0" not in value


def _environment(value: object) -> bool:
    if value is None:
        return True
    if type(value) is not dict or set(value) != {"set", "unset"}:
        return False
    variables, unset = value["set"], value["unset"]
    return (
        type(variables) is dict
        and all(_variable_name(name) and type(text) is str and "\0" not in text for name, text in variables.items())
        and type(unset) is list and all(_variable_name(name) for name in unset)
    )


FIELDS: dict[Kind, dict[str, Callable[[object], bool]]] = {
    Kind.Import: {"within": _within, "module": _text, "environment": _environment},
    Kind.GetAttr: {"within": _within, "target": _whole, "name": _text, "environment": _environment},
    Kind.SetAttr: {"within": _within, "target": _whole, "name": _text, "value": _anything, "environment": _environment},
    Kind.Call: {
        "within": _within, "target": _whole, "args": lambda value: type(value) is list,
        "kwargs": lambda value: type(value) is dict, "environment": _environment,
    },
    Kind.Operate: {
        "within": _within,
        "operation": lambda value: type(value) is str and value in Operation._value2member_map_,
        "operands": lambda value: type(value) is list, "environment": _environment,
    },
    Kind.IsInstance: {"within": _within, "value": _anything, "classes": _anything, "environment": _environment},
    Kind.IsSubclass: {"within": _within, "value": _anything, "classes": _anything, "environment": _environment},
    Kind.RunCommand: {
        "within": _within,
        "argv": lambda value: _texts(value) and len(value) > 0,
        "input": lambda value: value is None or type(value) is str,
        "timeout_s": lambda value: type(value) in (int, float) and math.isfinite(value) and value > 0,
        "environment": _environment,
    },
    Kind.MakeTempDir: {"within": _within, "environment": _environment},
    Kind.Release: {"within": _within, "target": _whole, "environment": _environment},
    Kind.Callback: {
        "within": _within, "target": _whole, "args": lambda value: type(value) is list,
        "kwargs": lambda value: type(value) is dict,
    },
    Kind.Returned: {"value": _anything, "written": lambda value: type(value) is list},
    Kind.Raised: {
        "class": lambda value: type(value) is dict,
        "qualname": _text,
        "mro": _texts,
        "message": _text,
        "args": lambda value: value is None or type(value) is list,
        "instance": lambda value: value is None or type(value) is dict,
        "written": lambda value: value is None or type(value) is list,
    },
}


def _json_depth(value: object) -> int:
    deepest, pending = 0, [(value, 1)]
    while pending:
        item, depth = pending.pop()
        if type(item) in (dict, list):
            deepest = max(deepest, depth)
            if deepest > MAX_JSON_DEPTH:
                return deepest
            pending.extend((child, depth + 1) for child in (item.values() if type(item) is dict else item))
    return deepest


def _refuse_constant(name: str) -> object:
    raise WireError(f"The line holds {name}, which is not JSON.")


def encode_line(message: dict) -> bytes:
    """Return the message as one line of the wire: compact JSON, UTF-8, ending in a newline.

    Raises WireError when the line would be longer than MAX_LINE_BYTES or the message deeper than MAX_DEPTH.
    """
    if _json_depth(message) > MAX_JSON_DEPTH:
        raise WireError("The message is too deep to cross.")
    try:
        line = json.dumps(message, separators=(",", ":"), allow_nan=False).encode("utf-8") + b"\n"
    except (TypeError, ValueError) as error:
        raise WireError(f"The message cannot be written as JSON: {error}") from None
    if len(line) > MAX_LINE_BYTES:
        raise WireError(f"The message is {len(line)} bytes, more than the {MAX_LINE_BYTES} a line may hold.")
    return line


def decode_line(line: bytes) -> dict:
    """Return the message one line of the wire holds, after checking its shape.

    Raises WireError when the line is longer than MAX_LINE_BYTES, is not one JSON object, is deeper than MAX_DEPTH,
    lacks a whole number `id`, has a `kind` that is not a member of Kind, or lacks a field its kind needs.
    It never evaluates or unpickles anything.
    """
    if len(line) > MAX_LINE_BYTES:
        raise WireError(f"The line is {len(line)} bytes, more than {MAX_LINE_BYTES}.")
    try:
        message = json.loads(line.decode("utf-8"), parse_constant=_refuse_constant)
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        raise WireError(f"The line is not JSON: {type(error).__name__}.") from None
    if type(message) is not dict:
        raise WireError("The line is not one JSON object.")
    if _json_depth(message) > MAX_JSON_DEPTH:
        raise WireError("The line is too deep.")
    kind = message.get("kind")
    if type(kind) is not str or kind not in Kind._value2member_map_:
        raise WireError(f"The line's kind {kind!r} is not a kind of message.")
    number = message.get("id")
    if type(number) is not int or number < 1:
        raise WireError("The line has no whole number id.")
    fields = FIELDS[Kind(kind)]
    if set(message) != {"kind", "id", *fields}:
        raise WireError(f"A {kind} message has the keys kind, id and {', '.join(fields) or 'no other'}.")
    for name, fits in fields.items():
        if not fits(message[name]):
            raise WireError(f"The field {name} of a {kind} message has the wrong shape.")
    message["kind"] = Kind(kind)
    return message


class StandardForm(StrEnum):
    """The forms in which a value of the standard library crosses by value, each the one key of its JSON object.

    decimal: `str` of the Decimal. fraction: `[numerator, denominator]`. datetime, date, time: the `isoformat()` text,
    with its UTC offset when it has one. timedelta: `[days, seconds, microseconds]`. uuid: the 32 hex digits.
    complex: `[repr of the real part, repr of the imaginary part]`. range: `[start, stop, step]`.
    enum: `[the enum class's qualified name with its module, the member's name, the member's value in its own form]`,
    for a member whose value is plain data. named_tuple: `[the class's qualified name with its module, [field names],
    [items in their own forms]]`.
    An instance of a subclass of int, str, float or bytes crosses in the form of its plain value, built by the base
    type's own methods, so it arrives as an exact int, str, float or bytes.
    """

    Decimal = "decimal"
    Fraction = "fraction"
    DateTime = "datetime"
    Date = "date"
    Time = "time"
    TimeDelta = "timedelta"
    Uuid = "uuid"
    Complex = "complex"
    Range = "range"
    Enum = "enum"
    NamedTuple = "named_tuple"


STANDARD_TYPES = (
    decimal.Decimal, fractions.Fraction, datetime.datetime, datetime.date, datetime.time, datetime.timedelta,
    uuid.UUID, complex, range,
)
PLAIN_BASES = (int, str, float, bytes)


@dataclass(frozen=True, eq=False)
class EnumMember:
    """An enum member that crossed by value: its class's qualified name with its module, its name and its value.

    It is equal to another EnumMember of the same three, and to any `enum.Enum` member of the same name and value,
    whatever its class, so a sealed test can compare what the change returns with a member of its own enum.
    Its `name` and `value` can be read as a member's can.
    """

    enum_qualname: str
    name: str
    value: object

    def __eq__(self, other: object) -> bool:
        if isinstance(other, EnumMember):
            return (self.enum_qualname, self.name, self.value) == (other.enum_qualname, other.name, other.value)
        if issubclass(type(other), enum.Enum):
            return self.name == other.name and self.value == other.value
        return NotImplemented

    def __hash__(self) -> int:
        # The hash of an enum member is the hash of its name, so both find each other in a set or a dict.
        return hash(self.name)

    def __repr__(self) -> str:
        return f"<{self.enum_qualname.rpartition('.')[2]}.{self.name}: {self.value!r}>"


# Every type test of a value that is to cross uses its real type, `type(value)`: `isinstance` believes an object's
# own `__class__`, which any class can make name int, str, a tuple or an enum it is not an instance of.
def _crosses_in_standard_form(value: object) -> bool:
    kind = type(value)
    if kind in STANDARD_TYPES or kind is EnumMember or issubclass(kind, enum.Enum):
        return True
    if issubclass(kind, tuple) and hasattr(kind, "_fields"):
        return True
    return issubclass(kind, PLAIN_BASES)


# Each base type's own conversion, which gives an exact instance of the base and never calls the subclass's methods.
PLAIN_VALUE_OF_BASE = {int: int.__int__, str: str.__str__, float: float.__float__, bytes: bytes.__bytes__}
NAMED_TUPLE_FALLBACK_NAME = "NamedTuple"


def _named_tuple_fields_valid(fields: object) -> bool:
    """Whether `collections.namedtuple` accepts these field names."""
    return (
        type(fields) is tuple
        and all(
            type(name) is str and name.isidentifier() and not keyword.iskeyword(name) and not name.startswith("_")
            for name in fields
        )
        and len(set(fields)) == len(fields)
    )


def encode_standard(value: object, encode_item: Callable[[object], object]) -> object:
    """The JSON form of a value of the standard library, of a named tuple, of an enum member, or of an instance of a
    subclass of int, str, float or bytes, as `StandardForm` gives them; `encode_item` gives the form of a value they
    hold, such as an enum member's value or a named tuple's items.

    An enum member whose value is not plain data, and a named tuple that holds what cannot cross by value, are not in a
    standard form: they cross as a handle, as any other object of their side does.
    """
    kind = type(value)
    if kind is decimal.Decimal:
        return {StandardForm.Decimal: str(value)}
    if kind is fractions.Fraction:
        return {StandardForm.Fraction: [value.numerator, value.denominator]}
    if kind is datetime.datetime:
        return {StandardForm.DateTime: value.isoformat()}
    if kind is datetime.date:
        return {StandardForm.Date: value.isoformat()}
    if kind is datetime.time:
        return {StandardForm.Time: value.isoformat()}
    if kind is datetime.timedelta:
        return {StandardForm.TimeDelta: [value.days, value.seconds, value.microseconds]}
    if kind is uuid.UUID:
        return {StandardForm.Uuid: value.hex}
    if kind is complex:
        return {StandardForm.Complex: [repr(value.real), repr(value.imag)]}
    if kind is range:
        return {StandardForm.Range: [value.start, value.stop, value.step]}
    if kind is EnumMember:
        return {StandardForm.Enum: [value.enum_qualname, value.name, encode_item(value.value)]}
    if issubclass(kind, enum.Enum):
        if type(value.name) is not str:
            raise _NotPlain
        return {StandardForm.Enum: [_qualname(kind), value.name, encode_item(value.value)]}
    if issubclass(kind, tuple):
        fields = kind._fields
        if not _named_tuple_fields_valid(fields) or len(fields) != len(value):
            raise _NotPlain
        items = [encode_item(item) for item in tuple.__iter__(value)]
        return {StandardForm.NamedTuple: [_qualname(kind), list(fields), items]}
    base = next(base for base in PLAIN_BASES if issubclass(kind, base))
    return encode_item(PLAIN_VALUE_OF_BASE[base](value))


@functools.lru_cache(maxsize=256)
def _named_tuple_class(type_name: str, fields: tuple[str, ...]) -> type:
    # One class per name and fields, so two named tuples of one class of the other side are of one class here too.
    return collections.namedtuple(type_name, fields)


def _is_whole(value: object) -> bool:
    return type(value) is int


def decode_standard(form: StandardForm, body: object, decode_item: Callable[[object], object]) -> object:
    """The value a standard form names: a Decimal, Fraction, datetime, date, time, timedelta, UUID, complex or range of
    the standard library; an `EnumMember` for an enum member; and a tuple of a class made by `collections.namedtuple`
    with the same type name and field names for a named tuple, so `isinstance(value, tuple)` holds and its fields can be
    read. Raises WireError for a body that is not of its form."""
    texts = (StandardForm.Decimal, StandardForm.DateTime, StandardForm.Date, StandardForm.Time, StandardForm.Uuid)
    wholes = {StandardForm.Fraction: 2, StandardForm.TimeDelta: 3, StandardForm.Range: 3}
    if form in texts and type(body) is not str:
        raise WireError(f"A {form} is given as text.")
    if form in wholes and not (type(body) is list and len(body) == wholes[form] and all(map(_is_whole, body))):
        raise WireError(f"A {form} is given as {wholes[form]} whole numbers.")
    try:
        if form is StandardForm.Decimal:
            return decimal.Decimal(body)
        if form is StandardForm.Fraction:
            return fractions.Fraction(*body)
        if form is StandardForm.DateTime:
            return datetime.datetime.fromisoformat(body)
        if form is StandardForm.Date:
            return datetime.date.fromisoformat(body)
        if form is StandardForm.Time:
            return datetime.time.fromisoformat(body)
        if form is StandardForm.TimeDelta:
            return datetime.timedelta(days=body[0], seconds=body[1], microseconds=body[2])
        if form is StandardForm.Range:
            return range(*body)
        if form is StandardForm.Uuid:
            value = uuid.UUID(hex=body)
            if value.hex != body:
                raise ValueError("not 32 hex digits")
            return value
        if form is StandardForm.Complex:
            if not (type(body) is list and len(body) == 2 and all(map(_text, body))):
                raise WireError("A complex is given as two texts.")
            return complex(float(body[0]), float(body[1]))
        if form is StandardForm.Enum:
            if not (type(body) is list and len(body) == 3 and _text(body[0]) and _text(body[1])):
                raise WireError("An enum member is given as its class's name, its name and its value.")
            return EnumMember(body[0], body[1], decode_item(body[2]))
        if not (type(body) is list and len(body) == 3 and _text(body[0]) and _texts(body[1]) and type(body[2]) is list):
            raise WireError("A named tuple is given as its class's name, its field names and its items.")
        fields = tuple(body[1])
        if not _named_tuple_fields_valid(fields) or len(fields) != len(body[2]):
            raise WireError("A named tuple's field names are not valid, or not one for each item.")
        type_name = body[0].rpartition(".")[2]
        if not type_name.isidentifier() or keyword.iskeyword(type_name):
            type_name = NAMED_TUPLE_FALLBACK_NAME
        return _named_tuple_class(type_name, fields)(*[decode_item(item) for item in body[2]])
    except (ValueError, TypeError, ArithmeticError):
        raise WireError(f"A {form} is not in its form.") from None


def plain_value_of(value: object) -> object:
    """The answer to PlainValue: the plain value of an object of the subject whose type derives from list, tuple, dict,
    set or frozenset, built by the base type's own methods and never by the object's, so the judge can compare it with
    its own data. An object of any other type has no plain value, and TypeError is raised."""
    kind = type(value)
    if issubclass(kind, dict):
        return dict(dict.items(value))
    if issubclass(kind, list):
        return list(list.__iter__(value))
    if issubclass(kind, tuple):
        return tuple(tuple.__iter__(value))
    if issubclass(kind, set):
        return set(set.__iter__(value))
    if issubclass(kind, frozenset):
        return frozenset(frozenset.__iter__(value))
    raise TypeError(f"A {_qualname(type(value))} has no plain value.")


class _NotPlain(Exception):
    """A value is beyond the bounds, or holds a handle where it must be plain."""


PATH_TYPES = (
    pathlib.PurePath, pathlib.PurePosixPath, pathlib.PureWindowsPath, pathlib.Path, pathlib.PosixPath,
    pathlib.WindowsPath,
)
CONTAINERS = {list: "list", tuple: "tuple", set: "set", frozenset: "frozenset"}
BUILDERS = {"list": list, "tuple": tuple, "set": set, "frozenset": frozenset}
# The containers a request sends that are copied back into the sender after it is answered.
WRITTEN_BACK = (list, dict, set)


def _is_builtin_exception_class(value: object) -> bool:
    return (
        issubclass(type(value), type) and issubclass(value, BaseException)
        and getattr(builtins, value.__name__, None) is value
    )


def _qualname(cls: type) -> str:
    try:
        return f"{cls.__module__}.{cls.__qualname__}"
    except Exception:
        return type.__repr__(cls)


def _handle_form(handle: int | dict) -> dict:
    if type(handle) is dict:
        return handle
    if type(handle) is not int:
        raise TypeError("A handle is a whole number.")
    return {"handle": handle}


def _encode(value: object, walk: tuple, depth: int, budget: list[int], plain_only: bool) -> object:
    handle_of, sent, refs = walk
    budget[0] -= 1
    if budget[0] < 0:
        raise _NotPlain
    kind = type(value)
    if value is None or kind in (bool, int, str):
        return value
    if kind is float:
        return {"float": repr(value)}
    if kind is bytes:
        return {"bytes": base64.b64encode(value).decode("ascii")}
    if kind in PATH_TYPES:
        return {"path": value.as_posix()}
    if kind in WRITTEN_BACK and id(value) in refs:
        return {"sent": refs[id(value)]}
    if kind is dict or kind in CONTAINERS:
        if depth > MAX_DEPTH:
            raise _NotPlain
        if sent is not None and kind in WRITTEN_BACK:
            sent.append(value)
        return _contents(value, walk, depth, budget, plain_only)
    if _is_builtin_exception_class(value):
        return {"builtin": value.__name__}
    if _crosses_in_standard_form(value) and depth <= MAX_DEPTH:
        mark = 0 if sent is None else len(sent)
        try:
            return encode_standard(value, lambda item: _encode(item, walk, depth + 1, budget, True))
        except _NotPlain:
            if sent is not None:
                del sent[mark:]
    if plain_only:
        raise _NotPlain
    if issubclass(kind, type) and issubclass(value, BaseException):
        return exception_class_form(value, handle_of)
    return _handle_form(handle_of(value))


def _is_own_exception_class(value: object) -> bool:
    return isinstance(value, type) and issubclass(value, BaseException) and not _is_builtin_exception_class(value)


def exception_class_form(
    cls: type, handle_of: Callable[[object], int | dict], level: int = 1, seen: set[int] | None = None,
) -> dict:
    """The `exception_class` form of a class of this side that derives from BaseException, with its bases.

    A class met again within one form, as in a diamond, is given with no bases, since its first form comes before it
    in the order the judge reads; so the form stays as small as the hierarchy.
    """
    handle = handle_of(cls)
    if type(handle) is dict:
        return handle
    seen = set() if seen is None else seen
    bases = []
    if id(cls) not in seen and level < MAX_DEPTH:
        seen.add(id(cls))
        bases = [
            exception_class_form(base, handle_of, level + 1, seen)
            for base in cls.__bases__ if _is_own_exception_class(base)
        ]
    return {"exception_class": [handle, _qualname(cls), [_qualname(base) for base in cls.__mro__], bases]}


def _contents(value: object, walk: tuple, depth: int, budget: list[int], plain_only: bool) -> dict:
    if type(value) is dict:
        return {"dict": [
            [_encode(key, walk, depth + 1, budget, True), _encode(item, walk, depth + 1, budget, plain_only)]
            for key, item in value.items()
        ]}
    items_plain = plain_only or type(value) in (set, frozenset)
    return {CONTAINERS[type(value)]: [_encode(item, walk, depth + 1, budget, items_plain) for item in value]}


def encode_value(
    value: object, handle_of: Callable[[object], int | dict], *, sent: list | None = None,
    refers_to: list | tuple = (),
) -> object:
    """Return the JSON form of a value: plain data by value within the bounds, and anything else as the handle
    `handle_of` gives for it. Each container's kind (list, tuple, set, frozenset, dict, path) survives the crossing.

    `handle_of` gives a handle number, or a whole JSON form such as `{"callback": n}` for a value its side keeps in
    another way.
    In a request, `sent` collects each list, dict and set sent by value, in the order of the wire.
    In an answer, `refers_to` are the containers of the request answered, each of which crosses as `{"sent": k}`.
    """
    mark = 0 if sent is None else len(sent)
    walk = (handle_of, sent, {id(container): number for number, container in enumerate(refers_to)})
    try:
        return _encode(value, walk, 1, [MAX_ITEMS], False)
    except _NotPlain:
        if sent is not None:
            del sent[mark:]
        return _handle_form(handle_of(value))


def encode_written(containers: list | tuple, handle_of: Callable[[object], int | dict]) -> list | None:
    """The `written` of an answer: what each container of the request holds now, or None when any of them holds what
    cannot cross."""
    walk = (handle_of, None, {id(container): number for number, container in enumerate(containers)})
    try:
        return [_contents(container, walk, 1, [MAX_ITEMS], False) for container in containers]
    except _NotPlain:
        return None


def apply_written(written: object, containers: list | tuple, decode: Callable[[object], object]) -> None:
    """Make each container a request sent hold what its copy on the other side holds, in place.

    `decode` turns one entry of `written` into a new container, with `{"sent": k}` as the sender's own container k.
    Raises WireError when `written` does not have one entry of the same kind for each container, before any is changed.
    """
    if type(written) is not list or len(written) != len(containers):
        raise WireError("An answer writes back one entry for each list, dict and set its request sent.")
    contents = [decode(entry) for entry in written]
    if any(type(new) is not type(old) for new, old in zip(contents, containers)):
        raise WireError("An entry written back is not of the kind of the container it is for.")
    for container, new in zip(containers, contents):
        if type(container) is list:
            container[:] = new
        else:
            container.clear()
            container.update(new)


def _refuse_handle(value: object) -> int:
    raise _NotPlain


def plain_args_form(args: tuple) -> list | None:
    """The JSON forms of an exception's args when they are all plain data, else None."""
    try:
        return [_encode(arg, (_refuse_handle, None, {}), 1, [MAX_ITEMS], False) for arg in args]
    except _NotPlain:
        return None


def _decode(encoded: object, hooks: tuple, depth: int, budget: list[int], plain_only: bool) -> object:
    object_of, callback_of, exception_class_of, path_type, sent, refers_to, member_of = hooks
    budget[0] -= 1
    if budget[0] < 0:
        raise WireError(f"The value has more than {MAX_ITEMS} items.")
    if encoded is None or type(encoded) in (bool, int, str):
        return encoded
    if type(encoded) is not dict or len(encoded) != 1:
        raise WireError("A value is not in a form of the wire.")
    ((form, body),) = encoded.items()
    if form in ("float", "bytes", "path", "builtin") and type(body) is not str:
        raise WireError(f"A {form} is given as text.")
    if form == "float":
        try:
            return float(body)
        except ValueError:
            raise WireError("A float is not a number.") from None
    if form == "bytes":
        try:
            return base64.b64decode(body, validate=True)
        except (binascii.Error, ValueError):
            raise WireError("Bytes are not base64.") from None
    if form == "path":
        return path_type(body)
    if form == "builtin":
        cls = getattr(builtins, body, None)
        if not (isinstance(cls, type) and issubclass(cls, BaseException)):
            raise WireError(f"{body!r} is not a built-in exception class.")
        return cls
    if form == "sent":
        if plain_only or type(body) is not int or not 0 <= body < len(refers_to):
            raise WireError("A container sent back names no container of the request.")
        return refers_to[body]
    if form in BUILDERS or form == "dict":
        if depth > MAX_DEPTH:
            raise WireError(f"The value is nested deeper than {MAX_DEPTH} levels.")
        if type(body) is not list:
            raise WireError(f"A {form} is given as a list.")
        try:
            if form == "dict":
                if not all(type(pair) is list and len(pair) == 2 for pair in body):
                    raise WireError("A dict is given as a list of pairs.")
                mapping = _noted({}, sent)
                for key, item in body:
                    plain_key = _decode(key, hooks, depth + 1, budget, True)
                    mapping[plain_key] = _decode(item, hooks, depth + 1, budget, plain_only)
                return mapping
            items_plain = plain_only or form in ("set", "frozenset")
            if form == "list":
                items = _noted([], sent)
                for item in body:
                    items.append(_decode(item, hooks, depth + 1, budget, items_plain))
                return items
            if form == "set":
                members = _noted(set(), sent)
                for item in body:
                    members.add(_decode(item, hooks, depth + 1, budget, items_plain))
                return members
            return BUILDERS[form](_decode(item, hooks, depth + 1, budget, items_plain) for item in body)
        except TypeError:
            raise WireError(f"A {form} holds an item that cannot be hashed.") from None
    if form in StandardForm._value2member_map_:
        if depth > MAX_DEPTH:
            raise WireError(f"The value is nested deeper than {MAX_DEPTH} levels.")
        value = decode_standard(StandardForm(form), body, lambda item: _decode(item, hooks, depth + 1, budget, True))
        return member_of(value) if type(value) is EnumMember else value
    if form not in ("handle", "callback", "exception_class"):
        raise WireError(f"{form!r} is not a form of the wire.")
    if plain_only:
        raise WireError("A dict key or a set item holds a handle.")
    if form == "exception_class":
        return _decode_exception_class(body, exception_class_of, 1, budget)
    if type(body) is not int:
        raise WireError(f"A {form} is a whole number.")
    if form == "callback":
        if callback_of is None:
            raise WireError("Only the judge's values hold callbacks.")
        return callback_of(body)
    return object_of(body)


def _decode_exception_class(body: object, exception_class_of: Callable, level: int, budget: list[int]) -> object:
    if not (
        type(body) is list and len(body) == 4 and type(body[0]) is int and type(body[1]) is str and _texts(body[2])
        and type(body[3]) is list
    ):
        raise WireError("An exception class is given as its handle, its qualified name, its classes and its bases.")
    if body[3] and level >= MAX_DEPTH:
        raise WireError(f"An exception class's bases are nested deeper than {MAX_DEPTH} levels.")
    bases = []
    for base in body[3]:
        budget[0] -= 1
        if budget[0] < 0:
            raise WireError(f"The value has more than {MAX_ITEMS} items.")
        if type(base) is not dict or list(base) != ["exception_class"]:
            raise WireError("A base of an exception class is given in the exception_class form.")
        bases.append(_decode_exception_class(base["exception_class"], exception_class_of, level + 1, budget))
    return exception_class_of(body[0], body[1], tuple(body[2]), tuple(bases))


def _noted(container: object, sent: list | None) -> object:
    if sent is not None:
        sent.append(container)
    return container


def decode_value(
    encoded: object,
    object_of: Callable[[int], object],
    *,
    callback_of: Callable[[int], object] | None = None,
    exception_class_of: Callable[[int, str, tuple[str, ...], tuple], object] | None = None,
    path_type: type = pathlib.Path,
    sent: list | None = None,
    refers_to: list | tuple = (),
    member_of: Callable[[EnumMember], object] = lambda member: member,
) -> object:
    """Return the value a JSON form names: plain data rebuilt, and a handle as what `object_of` gives for it.

    A callback is what `callback_of` gives (a WireError when there is none), an exception class what
    `exception_class_of` gives for its handle, qualified name, classes and its bases already decoded (`object_of` of
    the handle when there is none), a path a `path_type`, and an enum member what `member_of` gives for its `EnumMember`.
    In a request, `sent` collects each list, dict and set rebuilt, in the order of the wire, so they can be written back.
    In an answer, `{"sent": k}` is `refers_to[k]`.
    Raises WireError when the form is not one `encode_value` gives or is beyond the bounds.
    """
    if exception_class_of is None:
        exception_class_of = lambda handle, qualname, mro, bases: object_of(handle)  # noqa: E731
    hooks = (object_of, callback_of, exception_class_of, path_type, sent, refers_to, member_of)
    return _decode(encoded, hooks, 1, [MAX_ITEMS], False)


def make_exception(cls: type[BaseException], args: list) -> BaseException:
    """An instance of an exception class with these args, also when its constructor wants other arguments."""
    try:
        return cls(*args)
    except Exception:
        error = cls.__new__(cls)
        error.args = tuple(args)
        return error


def _member_in_subject(member: EnumMember) -> object:
    """The member of the subject's own enum class that `member` names, so the change's `is` and `isinstance` hold for
    a member it gave out earlier; the `EnumMember` itself when no imported module has such a class and member.

    Only modules already imported are searched, so a name the judge sends never makes the subject import anything.
    """
    parts = member.enum_qualname.split(".")
    for cut in range(len(parts) - 1, 0, -1):
        found = sys.modules.get(".".join(parts[:cut]))
        if found is None:
            continue
        try:
            for name in parts[cut:]:
                found = getattr(found, name)
            if not (issubclass(type(found), enum.EnumMeta) and member.name in found.__members__):
                return member
            real = found.__members__[member.name]
            return real if real.value == member.value else member
        except Exception:
            return member
    return member


class _WireEnded(BaseException):
    """The judge closed the wire, or sent a line that is not valid, while the subject waited for it."""


class WireState(StrEnum):
    """Open: the reader hands each line of the judge to its thread. Ended: the judge closed the wire or sent a line
    that is not valid, so every thread that waits for the judge is told, and no new Callback is sent."""

    Open = "Open"
    Ended = "Ended"


# What the reader puts in every inbox once the wire has ended.
_WIRE_ENDED = None


class _JudgeCallable:
    """A callable of the judge, which the change's code calls through a Callback request."""

    def __init__(self, server: "_Server", number: int) -> None:
        self.server = server
        self.number = number

    def __call__(self, *args: object, **kwargs: object) -> object:
        return self.server.call_back(self.number, args, kwargs)


def _exit(context: object, cls: type | None, args: list | None, traceback: None) -> bool:
    if cls is None:
        return bool(type(context).__exit__(context, None, None, None))
    return bool(type(context).__exit__(context, cls, make_exception(cls, list(args or [])), None))


OPERATIONS: dict[Operation, Callable[..., object]] = {
    Operation.Len: len,
    Operation.Iter: iter,
    Operation.Next: next,
    Operation.GetItem: operator.getitem,
    Operation.SetItem: operator.setitem,
    Operation.DelItem: operator.delitem,
    Operation.Contains: lambda container, item: item in container,
    Operation.Eq: operator.eq,
    Operation.Ne: operator.ne,
    Operation.Lt: operator.lt,
    Operation.Le: operator.le,
    Operation.Gt: operator.gt,
    Operation.Ge: operator.ge,
    Operation.Hash: hash,
    Operation.Bool: bool,
    Operation.Repr: repr,
    Operation.Str: str,
    Operation.Enter: lambda context: type(context).__enter__(context),
    Operation.Exit: _exit,
    Operation.Add: operator.add,
    Operation.Sub: operator.sub,
    Operation.Mul: operator.mul,
    Operation.TrueDiv: operator.truediv,
    Operation.FloorDiv: operator.floordiv,
    Operation.Mod: operator.mod,
    Operation.Pow: operator.pow,
    Operation.Neg: operator.neg,
    Operation.Pos: operator.pos,
    Operation.Abs: abs,
    Operation.PlainValue: plain_value_of,
}


def _run_command(argv: list[str], input: str | None, timeout_s: float) -> dict:
    # A session of its own, so a command past its time limit is killed with whatever it started.
    process = subprocess.Popen(
        argv, cwd=os.getcwd(), stdin=subprocess.DEVNULL if input is None else subprocess.PIPE,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True,
    )
    try:
        output, error = process.communicate(None if input is None else input.encode("utf-8"), timeout=timeout_s)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait()
        try:
            output, error = process.communicate(timeout=1)
        except (subprocess.TimeoutExpired, ValueError, OSError):
            output, error = b"", b""
    return {
        "exit_code": process.returncode,
        "output": (output or b"").decode("utf-8", errors="replace"),
        "error": (error or b"").decode("utf-8", errors="replace"),
    }


class _Server:
    """The subject's end of the wire.

    One reader thread (`read_all`) reads every line of the judge and hands it on: a request made outside any callback
    to `requests`, which the main thread serves in order; a request nested in a Callback, and the answer to a
    Callback, to the inbox of the thread that waits for that Callback's answer.
    """

    def __init__(self, wire_in: BinaryIO, wire_out: BinaryIO) -> None:
        self.wire_in = wire_in
        self.wire_out = wire_out
        # Guards the handles, the inboxes, the judge's request number and the state.
        self.lock = threading.Lock()
        # Held while a line is numbered and written, so the lines of several threads never mix and the subject's own
        # requests reach the judge in the order of their ids.
        self.write_lock = threading.Lock()
        self.state = WireState.Open
        self.objects: dict[int, object] = {}
        self.handles: dict[int, int] = {}
        self.last_handle = 0
        self.last_judge_request = 0
        self.last_own_request = 0
        self.requests: queue.SimpleQueue = queue.SimpleQueue()
        self.waiting: dict[int, queue.SimpleQueue] = {}
        self.local = threading.local()
        self.temporary_folders: list[str] = []

    def read(self) -> dict:
        line = self.wire_in.readline(MAX_LINE_BYTES + 1)
        if not line.endswith(b"\n"):
            raise _WireEnded
        try:
            return decode_line(line)
        except WireError:
            raise _WireEnded from None

    def read_all(self) -> None:
        """Hand each line of the judge to the thread it is for, until the wire ends; then tell every thread that waits."""
        try:
            while True:
                self.route(self.read())
        except (_WireEnded, OSError, ValueError):
            pass
        finally:
            with self.lock:
                self.state = WireState.Ended
                inboxes = [self.requests, *self.waiting.values()]
            for inbox in inboxes:
                inbox.put(_WIRE_ENDED)

    def route(self, message: dict) -> None:
        kind = message["kind"]
        with self.lock:
            if kind in JUDGE_REQUESTS:
                if message["id"] != self.last_judge_request + 1:
                    raise _WireEnded
                self.last_judge_request = message["id"]
                within = message["within"]
                inbox = self.requests if within == 0 else self.waiting.get(within)
            elif kind in ANSWERS:
                inbox = self.waiting.pop(message["id"], None)
            else:
                inbox = None
            if inbox is None:
                raise _WireEnded
            inbox.put(message)

    def serving(self) -> list[int]:
        """The ids of the judge's requests this thread is serving, the innermost last."""
        if not hasattr(self.local, "serving"):
            self.local.serving = []
        return self.local.serving

    def write(self, line: bytes) -> None:
        with self.write_lock:
            self.wire_out.write(line)
            self.wire_out.flush()

    def handle_of(self, value: object) -> int | dict:
        if isinstance(value, _JudgeCallable) and value.server is self:
            return {"callback": value.number}
        with self.lock:
            handle = self.handles.get(id(value))
            if handle is None:
                self.last_handle += 1
                handle = self.last_handle
                self.objects[handle] = value
                self.handles[id(value)] = handle
        return handle

    def object_of(self, handle: int) -> object:
        with self.lock:
            if handle not in self.objects:
                raise LookupError(f"No object of the subject has the handle {handle}.")
            return self.objects[handle]

    def value(self, encoded: object, sent: list | None = None, refers_to: list | tuple = ()) -> object:
        return decode_value(
            encoded, self.object_of, callback_of=lambda number: _JudgeCallable(self, number), sent=sent,
            refers_to=refers_to, member_of=_member_in_subject,
        )

    def raised(self, number: int, error: BaseException, written: list | None) -> dict:
        cls = type(error)
        try:
            message = str(error)
        except Exception:
            message = f"<the message of a {_qualname(cls)} could not be read>"
        return {
            "kind": Kind.Raised, "id": number,
            "class": exception_class_form(cls, self.handle_of),
            "qualname": _qualname(cls), "mro": [_qualname(base) for base in cls.__mro__],
            "message": message, "args": plain_args_form(error.args), "instance": {"handle": self.handle_of(error)},
            "written": written,
        }

    def act(self, message: dict, sent: list) -> object:
        kind = message["kind"]
        if kind is Kind.Import:
            return importlib.import_module(message["module"])
        if kind is Kind.GetAttr:
            return getattr(self.object_of(message["target"]), message["name"])
        if kind is Kind.SetAttr:
            setattr(self.object_of(message["target"]), message["name"], self.value(message["value"], sent))
            return None
        if kind is Kind.Call:
            args = [self.value(arg, sent) for arg in message["args"]]
            kwargs = {name: self.value(arg, sent) for name, arg in message["kwargs"].items()}
            return self.object_of(message["target"])(*args, **kwargs)
        if kind is Kind.Operate:
            operands = [self.value(operand, sent) for operand in message["operands"]]
            return OPERATIONS[Operation(message["operation"])](*operands)
        if kind is Kind.IsInstance:
            return isinstance(self.value(message["value"], sent), self.value(message["classes"], sent))
        if kind is Kind.IsSubclass:
            return issubclass(self.value(message["value"], sent), self.value(message["classes"], sent))
        if kind is Kind.RunCommand:
            return _run_command(message["argv"], message["input"], message["timeout_s"])
        if kind is Kind.MakeTempDir:
            folder = tempfile.mkdtemp(prefix="blamingo-subject-")
            self.temporary_folders.append(folder)
            return pathlib.Path(folder)
        if kind is not Kind.Release:
            raise ValueError(f"{kind} is not a request of the judge.")
        with self.lock:
            released = self.objects.pop(message["target"], None)
            self.handles.pop(id(released), None)
        return None

    def answer(self, message: dict) -> None:
        """Serve one request of the judge on this thread and write its answer, after setting and removing the
        variables its `environment` names."""
        serving = self.serving()
        serving.append(message["id"])
        sent: list = []
        try:
            change = message["environment"]
            if change is not None:
                os.environ.update(change["set"])
                for name in change["unset"]:
                    os.environ.pop(name, None)
            value = encode_value(self.act(message, sent), self.handle_of, refers_to=sent)
            written = encode_written(sent, self.handle_of)
            if written is None:
                raise TypeError("A list, dict or set the judge sent now holds what cannot cross back to it.")
            line = encode_line({"kind": Kind.Returned, "id": message["id"], "value": value, "written": written})
        except _WireEnded:
            raise
        except BaseException as error:
            try:
                line = encode_line(self.raised(message["id"], error, encode_written(sent, self.handle_of)))
            except WireError as unwritable:
                line = encode_line(self.raised(message["id"], unwritable, None))
        finally:
            serving.pop()
        self.write(line)

    def call_back(self, number: int, args: tuple, kwargs: dict) -> object:
        """Call the judge's callable `number` from this thread, serve on this thread the judge's requests nested in it,
        and give its answer. Raises _WireEnded once the wire has ended."""
        serving = self.serving()
        within = serving[-1] if serving else 0
        sent: list = []
        fields = {
            "within": within, "target": number,
            "args": [encode_value(arg, self.handle_of, sent=sent) for arg in args],
            "kwargs": {name: encode_value(arg, self.handle_of, sent=sent) for name, arg in kwargs.items()},
        }
        inbox: queue.SimpleQueue = queue.SimpleQueue()
        with self.write_lock:
            own = self.last_own_request + 1
            line = encode_line({"kind": Kind.Callback, "id": own, **fields})
            with self.lock:
                if self.state is WireState.Ended:
                    raise _WireEnded
                self.waiting[own] = inbox
            self.last_own_request = own
            self.wire_out.write(line)
            self.wire_out.flush()
        try:
            return self.answer_of(inbox, sent)
        finally:
            with self.lock:
                self.waiting.pop(own, None)

    def answer_of(self, inbox: queue.SimpleQueue, sent: list) -> object:
        while True:
            message = inbox.get()
            if message is _WIRE_ENDED:
                raise _WireEnded
            if message["kind"] in JUDGE_REQUESTS:
                self.answer(message)
                continue
            try:
                if message["kind"] is Kind.Returned:
                    value = self.value(message["value"], refers_to=sent)
                    apply_written(message["written"], sent, lambda entry: self.value(entry, refers_to=sent))
                    return value
                if message["instance"] is not None:
                    raise _WireEnded
                if message["written"] is not None:
                    apply_written(message["written"], sent, lambda entry: self.value(entry, refers_to=sent))
                cls = self.value(message["class"])
                args = [message["message"]] if message["args"] is None else [self.value(arg) for arg in message["args"]]
            except WireError:
                raise _WireEnded from None
            if not _is_builtin_exception_class(cls):
                raise _WireEnded
            raise make_exception(cls, args)


def serve(wire_in: BinaryIO, wire_out: BinaryIO) -> None:
    """Answer the judge's requests made outside any callback, one at a time and in order, on this thread, until
    `wire_in` ends; a reader thread hands every other line to the thread that waits for it.

    This thread is the process's main thread, so the change's code it runs may set signal handlers, as under pytest.
    An Import imports a module of the working folder or of the subject's Python and answers its handle.
    Every other request acts on the objects its handles name, and answers what came back, or the exception raised.
    RunCommand runs its argv in the working folder with its input text and time limit, and answers the exit code, the
    output text and the error text. MakeTempDir makes a new empty folder on the subject's side and answers its path.
    Release forgets a handle.
    A line from the judge that is not valid ends the wire, and the loop.
    """
    server = _Server(wire_in, wire_out)
    threading.Thread(target=server.read_all, name="blamingo-wire-reader", daemon=True).start()
    try:
        while (message := server.requests.get()) is not _WIRE_ENDED:
            server.answer(message)
    except (_WireEnded, OSError):
        return
    finally:
        for folder in server.temporary_folders:
            shutil.rmtree(folder, ignore_errors=True)


def _import_folders(import_paths: list[str]) -> list[str]:
    """The absolute folders of `import_paths`, relative to the working folder, that are folders inside it once links
    are resolved, in the order given; the others add nothing."""
    top = os.path.realpath(os.getcwd())
    folders = []
    for path in import_paths:
        folder = os.path.realpath(os.path.join(top, path))
        if folder.startswith(top + os.sep) and os.path.isdir(folder):
            folders.append(folder)
    return folders


def _move_the_wire() -> tuple[BinaryIO, BinaryIO]:
    """The wire's two ends, moved off file descriptors 0 and 1 to descriptors no child process inherits, before any
    code of the change runs; descriptor 0 then reads the null device and descriptor 1 writes to standard error.

    So a child the change starts, through `subprocess` or `os.system`, without capturing its output or input, writes
    to standard error and reads end-of-file, as under a CI job, and never writes or reads on the wire (review A13).
    """
    wire_in = os.fdopen(os.dup(0), "rb")
    wire_out = os.fdopen(os.dup(1), "wb")
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    os.close(null)
    os.dup2(2, 1)
    return wire_in, wire_out


def main() -> None:
    """The subject's entry: move the wire off standard input and output (`_move_the_wire`), point `sys.stdin` at the
    null device and `sys.stdout` at standard error, and serve. Run when this file's source is the program, whose
    arguments are the import paths of the repo's packages, relative to the working folder; each that is a folder
    inside it is put on the import path after the working folder, in the order given."""
    wire_in, wire_out = _move_the_wire()
    sys.stdin = open(os.devnull)
    sys.stdout = sys.stderr
    # Also when the environment asked for a safe path, the change's modules are imported from the working folder.
    if _path_held_back or os.getcwd() not in sys.path:
        sys.path.insert(0, WORKING_FOLDER_ENTRY if _path_held_back else os.getcwd())
    top = sys.path.index(WORKING_FOLDER_ENTRY if _path_held_back else os.getcwd())
    sys.path[top + 1:top + 1] = _import_folders(sys.argv[1:])
    serve(wire_in, wire_out)
    sys.stderr.flush()
    # Neither threads nor exit handlers of the change's code may write to the wire after the judge closed it.
    os._exit(0)


if __name__ == "__main__":
    main()
