"""The agreed shape of a change (decision 206, B4, and decision 214; issue #352, section 7).

The coding agent proposes the outside shape of its change when it starts a task: the names its change adds or whose
signature it changes. A script checks the proposal against the base code, with no model; a proposal with no fault is
put to the person as one question beside each name's nearest existing neighbour; the writer of the sealed tests is held
to an agreed shape; and the judge checks by script that the change has it before any sealed test runs.

A proposal is a JSON list of at most MAX_ENTRIES entries, each an object of exactly these four keys:

    {"name": "<module>.<qualified name>", "kind": "function" | "method" | "class",
     "signature": "<the def line's parameters and return annotation, as Python source>", "change": "New" | "Changed"}

An empty list means the change adds or changes no outside name.

What the four keys mean:

- `name`: the dotted module, then the qualified name in it. The qualified name is the last part for a function or a
  class and the last two parts (`Class.method`) for a method, so the module is the rest. A name matches NAME_PATTERN
  (ASCII only) and has at most MAX_NAME_CHARS characters.
  The module `a.b` is the Python file `a/b.py` or `a/b/__init__.py` under one of the import roots (`DEFAULT_IMPORT_ROOTS`)
  of a tree: the modules of a tree are found by listing its Python files and naming each by its path, and a name is
  looked up among them, never turned into a path (issue #352, section 7). A symbolic link is never followed.
- `signature`: for a function or a method, its def line from the opening parenthesis to the colon, without it:
  `(self, amount: int, fee: int = 0) -> int`. A method's signature holds `self` or `cls` as written. For a class, the
  signature of its own `__init__`; for a plain `@dataclass` with no own `__init__`, the `__init__` the decorator writes
  from its fields, `self` first; `()` for a class with no base, keyword, decorator, `__init__` or `__new__`.
  Any other class without its own `__init__` (a base class, a metaclass, another decorator, a NamedTuple or an Enum)
  takes its signature from code its body does not hold, so its signature cannot be read by script.
- `change`: New for a name the base code does not have, Changed for one it has whose signature the change alters.

Two signatures are equal when, read as `def f<signature>: pass`, they have the same parameters in the same order,
each with the same name, the same kind (positional only, positional or keyword, `*args`, keyword only, `**kwargs`),
a default present or not (its value is not compared), and the same annotation as `ast.unparse` writes it, and the same
return annotation, or both none.

A tree has a name when a statement of its module, or of its class's body for a method, binds it: a `def`, `async def`
or `class` statement, an import, an assignment of any form, a `for` or `with` target, an `except ... as`, a walrus, a
`match` capture, a `type` alias or a `del`. Statements inside `if`, `try`, `with`, `for`, `while` and `match` blocks
count; statements inside a def, a class (but for its methods) or a lambda do not. A `from m import *` binds no name read.
What the name is, is the last such statement in source order: a `def` or `class` statement gives its kind and
signature, as written (a decorator is not followed), and any other statement gives a name whose signature cannot be
read. So a name defined by a def in an `except ImportError:` block is that def, and a name bound again after its def,
as `transfer = _anything`, is no longer that def.

An outside name is a module-level function or class, or a method of a module-level class, whose own name does not
start with an underscore, in a Python file of the tree that is not a test file. A method of a class whose name starts
with an underscore is not one either, since nothing outside reaches it by that class. A test file is a file named
`conftest.py`, `test_*.py` or `*_test.py`, or a file under a folder named `tests` or `test`.

The Python files of a tree are listed without entering a folder whose name starts with a dot, `__pycache__` or
`node_modules`, and without a file or folder that is a symbolic link. A file under several import roots is named by the
deepest of them, so `src/tox/config.py` is `tox.config` and never `src.tox.config`. A file whose path, read as a
dotted name, has a part that is not an ASCII identifier is no module.
"""

import ast
import difflib
import importlib.util
import json
import os
import posixpath
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path, PurePosixPath

from blamingo_auditor.questions import OpenQuestion, Question, QuestionKind

MAX_ENTRIES = 20
MAX_SIGNATURE_CHARS = 300
MAX_NAME_CHARS = 200
NAME_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*")
DEFAULT_IMPORT_ROOTS = (".", "src")
AGREE = "Agree"
NO_ANSWER = "No answer"


class ShapeKind(StrEnum):
    Function = "function"
    Method = "method"
    Class = "class"


class ShapeChange(StrEnum):
    New = "New"
    Changed = "Changed"


@dataclass(frozen=True)
class ShapeEntry:
    """One name of a proposal, with the four keys of this module's docstring."""

    name: str
    kind: ShapeKind
    signature: str
    change: ShapeChange

    def to_json(self) -> dict:
        """The entry as the object of this module's docstring, each enum by its value."""
        return {"name": self.name, "kind": self.kind.value, "signature": self.signature, "change": self.change.value}

    def module_and_qualified(self) -> tuple[str, str]:
        """The entry's module and its qualified name in it, as this module's docstring splits a name by its kind."""
        parts = self.name.split(".")
        cut = -2 if self.kind is ShapeKind.Method else -1
        return ".".join(parts[:cut]), ".".join(parts[cut:])


class ProposalNotTheForm(ValueError):
    """A proposal's text is not JSON, gives one key twice in an object, is not a list, or holds an item that is not an
    object of exactly the four keys, each a text, `kind` one of ShapeKind's values and `change` one of ShapeChange's,
    or a `name` that does not fully match NAME_PATTERN, or has more than MAX_NAME_CHARS characters, or too few parts for
    its kind (two for a function or a class, three for a method).
    The message names the first such fault and never quotes the text."""


def parse_proposal(text: str) -> tuple[ShapeEntry, ...]:
    """Read a proposal's JSON text into its entries, in the order given.

    Only the form is checked here; the number of entries and the length of a signature are faults of `check_proposal`.
    Raises ProposalNotTheForm for a text that is not the form of this module's docstring.
    """
    try:
        items = json.loads(text, object_pairs_hook=_each_key_once)
    except _KeyGivenTwice as error:
        raise ProposalNotTheForm("an object of the proposal gives one key twice") from error
    except (ValueError, RecursionError) as error:
        raise ProposalNotTheForm("the proposal is not JSON") from error
    return entries_of(items)


ENTRY_KEYS = frozenset({"name", "kind", "signature", "change"})


def entries_of(items: object) -> tuple[ShapeEntry, ...]:
    """The entries of a proposal already read from JSON, such as the key `agreed_shape` of a sealed suite's blob.
    Raises ProposalNotTheForm as `parse_proposal` does for anything but the form of this module's docstring."""
    if not isinstance(items, list):
        raise ProposalNotTheForm("the proposal is not a list")
    entries = []
    for position, item in enumerate(items):
        where = f"entry {position}"
        if not isinstance(item, dict) or set(item) != ENTRY_KEYS or not all(isinstance(v, str) for v in item.values()):
            raise ProposalNotTheForm(f"{where} is not an object of exactly the four texts {sorted(ENTRY_KEYS)}")
        if item["kind"] not in {kind.value for kind in ShapeKind}:
            raise ProposalNotTheForm(f"{where}: `kind` is not one of {[kind.value for kind in ShapeKind]}")
        if item["change"] not in {change.value for change in ShapeChange}:
            raise ProposalNotTheForm(f"{where}: `change` is not one of {[change.value for change in ShapeChange]}")
        kind, name = ShapeKind(item["kind"]), item["name"]
        if len(name) > MAX_NAME_CHARS or not NAME_PATTERN.fullmatch(name):
            raise ProposalNotTheForm(f"{where}: `name` is not a dotted ASCII Python name of at most {MAX_NAME_CHARS} "
                                     f"characters")
        if len(name.split(".")) < (3 if kind is ShapeKind.Method else 2):
            raise ProposalNotTheForm(f"{where}: `name` has too few parts to name a module and a {kind.value} in it")
        entries.append(ShapeEntry(name, kind, item["signature"], ShapeChange(item["change"])))
    return tuple(entries)


class _KeyGivenTwice(ValueError):
    pass


def _each_key_once(pairs: list[tuple[str, object]]) -> dict[str, object]:
    keys = [key for key, _ in pairs]
    if len(set(keys)) != len(keys):
        raise _KeyGivenTwice("a JSON object gives one key twice")
    return dict(pairs)


class ShapeFaultKind(StrEnum):
    """A fault of a proposal, found by script against the base code.

    NotTheForm: `parse_proposal` refused the text; the job checks nothing else.
    TooManyEntries: more than MAX_ENTRIES entries.
    NameGivenTwice: an entry whose name an earlier entry gives; the fault is the later entry's, once per such entry.
    SignatureTooLong: a signature of more than MAX_SIGNATURE_CHARS characters.
    SignatureDoesNotParse: `def f<signature>: pass` is not one Python function definition.
    ChangedNotAtBase: a Changed entry whose module, or whose name in the module, the base code does not have, or has
    by a def or class statement of another kind.
    NewAlreadyAtBase: a New entry whose name the base code already has in that module, bound by any statement.
    NotTheNamingHabit: the name's own last part, without leading underscores, does not follow the naming habit of its
    kind in the base files the read names (`naming_habits`).
    """

    NotTheForm = "NotTheForm"
    TooManyEntries = "TooManyEntries"
    NameGivenTwice = "NameGivenTwice"
    SignatureTooLong = "SignatureTooLong"
    SignatureDoesNotParse = "SignatureDoesNotParse"
    ChangedNotAtBase = "ChangedNotAtBase"
    NewAlreadyAtBase = "NewAlreadyAtBase"
    NotTheNamingHabit = "NotTheNamingHabit"


@dataclass(frozen=True)
class ShapeFault:
    """One fault of a proposal. `name` is the entry's name, or the empty text for NotTheForm and TooManyEntries, which
    are faults of the whole proposal. `detail` is one sentence for the coding agent: it names the fault and, for
    NotTheNamingHabit, the habit; it quotes no file of the base code."""

    kind: ShapeFaultKind
    name: str
    detail: str


class NamingForm(StrEnum):
    """The form of a name. SnakeCase: lower-case letters, digits and single underscores, starting with a letter.
    CapWords: an upper-case letter, then letters and digits, with no underscore. Other: anything else."""

    SnakeCase = "SnakeCase"
    CapWords = "CapWords"
    Other = "Other"


def naming_habits(base_workspace: Path, read_files: Sequence[str]) -> dict[ShapeKind, NamingForm]:
    """The naming habit of each kind, measured from the outside names of the given files of the base workspace.

    `read_files` are the paths, relative to the workspace, of the files the read names (`PreparedTicket.files`); a
    path that is not a Python file of the workspace is passed over.
    The habit of a kind is the form that most of that kind's names, without leading underscores, take; a tie or a kind
    with no name in the files gives the default: SnakeCase for functions and methods and CapWords for classes.
    """
    seen: dict[ShapeKind, Counter] = {kind: Counter() for kind in ShapeKind}
    for given in read_files:
        relative = PurePosixPath(posixpath.normpath(given))
        if relative.is_absolute() or not relative.parts or relative.parts[0] == ".." or relative.suffix != ".py" \
                or _is_test_file(relative):
            continue
        path = base_workspace.joinpath(*relative.parts)
        if any(base_workspace.joinpath(*relative.parts[:depth]).is_symlink() for depth in range(1, len(relative.parts) + 1)) \
                or not path.is_file():
            continue
        try:
            definitions = _definitions(_parsed(path))
        except _NotPython:
            continue
        for qualified, defined in definitions.items():
            if isinstance(defined, _Defined) and _is_outside(qualified):
                seen[defined.kind][naming_form(qualified.rsplit(".", 1)[-1])] += 1
    habits = {}
    for kind, counted in seen.items():
        ranked = counted.most_common(2)
        tied = len(ranked) == 2 and ranked[0][1] == ranked[1][1]
        habits[kind] = DEFAULT_HABITS[kind] if not ranked or tied else ranked[0][0]
    return habits


DEFAULT_HABITS = {ShapeKind.Function: NamingForm.SnakeCase, ShapeKind.Method: NamingForm.SnakeCase,
                  ShapeKind.Class: NamingForm.CapWords}
_SNAKE_CASE = re.compile(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*")
_CAP_WORDS = re.compile(r"[A-Z][A-Za-z0-9]*")


def naming_form(name: str) -> NamingForm:
    """The NamingForm of a name, without its leading underscores."""
    bare = name.lstrip("_")
    if _SNAKE_CASE.fullmatch(bare):
        return NamingForm.SnakeCase
    if _CAP_WORDS.fullmatch(bare):
        return NamingForm.CapWords
    return NamingForm.Other


def check_proposal(
    entries: Sequence[ShapeEntry], base_workspace: Path, read_files: Sequence[str],
    import_roots: Sequence[str] = DEFAULT_IMPORT_ROOTS,
) -> tuple[ShapeFault, ...]:
    """Check a proposal against the base code by script, with no model, and give every fault found.

    The faults are those of ShapeFaultKind except NotTheForm, in the order of the entries and, for one entry, in the
    order of ShapeFaultKind's members; TooManyEntries comes first. The naming habit is `naming_habits` of
    `read_files`. An empty proposal has no fault. The base workspace is never written to and nothing of it is run.
    """
    faults = []
    if len(entries) > MAX_ENTRIES:
        faults.append(ShapeFault(ShapeFaultKind.TooManyEntries, "",
                                 f"The proposal has {len(entries)} entries, more than the {MAX_ENTRIES} allowed."))
    habits = naming_habits(base_workspace, read_files)
    base = _Tree(base_workspace, import_roots)
    named: set[str] = set()
    for entry in entries:
        module, qualified = entry.module_and_qualified()

        def fault(kind: ShapeFaultKind, detail: str) -> None:
            faults.append(ShapeFault(kind, entry.name, detail))

        if entry.name in named:
            fault(ShapeFaultKind.NameGivenTwice, f"{entry.name} is given by an earlier entry of the proposal.")
        named.add(entry.name)
        if len(entry.signature) > MAX_SIGNATURE_CHARS:
            fault(ShapeFaultKind.SignatureTooLong,
                  f"The signature of {entry.name} is longer than {MAX_SIGNATURE_CHARS} characters.")
        try:
            parse_signature(entry.signature)
        except SignatureNotParsed:
            fault(ShapeFaultKind.SignatureDoesNotParse,
                  f"The signature of {entry.name} is not the parameters and return annotation of one Python def line.")
        at_base = base.definitions(module)
        if entry.change is ShapeChange.Changed:
            if isinstance(at_base, _Module):
                fault(ShapeFaultKind.ChangedNotAtBase,
                      f"{entry.name} is Changed and the module {module} {_MODULE_SAYS[at_base]} at base.")
            elif qualified not in at_base or (
                    isinstance(at_base[qualified], _Defined) and at_base[qualified].kind is not entry.kind):
                fault(ShapeFaultKind.ChangedNotAtBase,
                      f"{entry.name} is Changed and the base code has no {entry.kind.value} {qualified} in {module}.")
        elif not isinstance(at_base, _Module) and qualified in at_base:
            existing = at_base[qualified]
            how = f"as a {existing.kind.value}" if isinstance(existing, _Defined) else \
                "bound by an import, an assignment or another statement that is not a def or class"
            fault(ShapeFaultKind.NewAlreadyAtBase, f"{entry.name} is New and the base code already has it, {how}.")
        habit = habits[entry.kind]
        if naming_form(qualified.rsplit(".", 1)[-1]) is not habit:
            fault(ShapeFaultKind.NotTheNamingHabit,
                  f"{entry.name} does not follow the naming habit of the {entry.kind.value} names of the files read, "
                  f"which is {habit.value}.")
    return tuple(faults)


class NoNeighbour(StrEnum):
    """Why an entry has no nearest neighbour. ModuleNotAtBase: its module is not a file of the base code.
    NothingElseInModule: the module has no outside name other than the entry's own."""

    ModuleNotAtBase = "ModuleNotAtBase"
    NothingElseInModule = "NothingElseInModule"


def nearest_neighbour(
    entry: ShapeEntry, base_workspace: Path, import_roots: Sequence[str] = DEFAULT_IMPORT_ROOTS,
) -> str | NoNeighbour:
    """The outside name of the entry's module in the base code whose qualified name is closest to the entry's, as
    `<module>.<qualified name>`.

    Closest is the highest `difflib.SequenceMatcher(None, a, b).ratio()` of the two qualified names; a tie goes to the
    name first in sorted order. The entry's own name is never its neighbour.
    """
    module, qualified = entry.module_and_qualified()
    tree = _Tree(base_workspace, import_roots)
    found = tree.definitions(module)
    if found is _Module.Missing:
        return NoNeighbour.ModuleNotAtBase
    candidates = [] if found is _Module.NotPython or tree.is_test_module(module) else [
        name for name, defined in found.items()
        if isinstance(defined, _Defined) and _is_outside(name) and name != qualified
    ]
    if not candidates:
        return NoNeighbour.NothingElseInModule
    closest = min(candidates, key=lambda name: (-difflib.SequenceMatcher(None, qualified, name).ratio(), name))
    return f"{module}.{closest}"


def shape_question(
    entries: Sequence[ShapeEntry], base_workspace: Path, import_roots: Sequence[str] = DEFAULT_IMPORT_ROOTS,
) -> OpenQuestion:
    """The one question a proposal with no fault becomes: kind `QuestionKind.Shape`, the choices AGREE and NO_ANSWER in
    that order, no readers, and as source the proposal's JSON text.

    The topic asks the person to agree to the outside shape of the change, then holds one line per entry, in order,
    with the entry's change, kind, name and signature, and beside it its nearest neighbour in the base code
    (`nearest_neighbour`), or that it has none and why.
    It is asked after the ticket's own questions and does not count against their limit.
    """
    lines = [
        "Do you agree that the change gives the code this outside shape? Each name is shown beside the nearest name "
        "its module already has, so you can tell whether it fits the code around it."
    ]
    for entry in entries:
        neighbour = nearest_neighbour(entry, base_workspace, import_roots)
        beside = {
            NoNeighbour.ModuleNotAtBase: "with no neighbour, as its module is not in the code yet",
            NoNeighbour.NothingElseInModule: "with no neighbour, as its module has no other outside name",
        }.get(neighbour, f"beside {neighbour}")
        lines.append(f"- {entry.change.value} {entry.kind.value} {entry.name}{entry.signature}, {beside}")
    source = json.dumps([entry.to_json() for entry in entries], ensure_ascii=False)
    return OpenQuestion(QuestionKind.Shape, Question("\n".join(lines), (AGREE, NO_ANSWER), {}, ()), source)


class ShapeState(StrEnum):
    """What became of a proposal at `job-start`.

    NotGiven: no proposal was given. NothingProposed: the empty list, so nothing is asked and the shape agreed is empty.
    HasFaults: the proposal has at least one fault (`shape_faults`) and is not offered.
    Offered: the proposal has no fault and is asked as a question of kind Shape.
    """

    NotGiven = "NotGiven"
    NothingProposed = "NothingProposed"
    HasFaults = "HasFaults"
    Offered = "Offered"


class AgreedShapeState(StrEnum):
    """What the seal holds of the shape.

    NotProposed: no proposal was offered (NotGiven, NothingProposed or HasFaults at the start). Agreed: the person
    chose AGREE on the Shape question. NotAgreed: the person chose NO_ANSWER, answered in their own words, or gave
    `no_answer`. Only an Agreed shape reaches the writer and the sealed suite's `agreed_shape`, and only an Agreed
    shape is checked by the judge. A NotAgreed proposal is sealed in the suite's `shape_not_agreed`, with the person's
    words as its reason when they gave words (issue #606), and the coding agent is told so at Sealed.
    """

    NotProposed = "NotProposed"
    Agreed = "Agreed"
    NotAgreed = "NotAgreed"


@dataclass(frozen=True)
class ProposedShape:
    """What became of a proposal: its ShapeState, the entries read (none for NotGiven, NothingProposed and a text that
    is not the form), and every fault found (empty unless HasFaults)."""

    state: ShapeState
    entries: tuple[ShapeEntry, ...]
    faults: tuple[ShapeFault, ...]

    def fault_objects(self) -> list[dict]:
        """The faults as the open results give them: each `name`, `fault` and `detail`."""
        return [{"name": fault.name, "fault": fault.kind, "detail": fault.detail} for fault in self.faults]


NO_PROPOSAL = ProposedShape(ShapeState.NotGiven, (), ())


def proposed(
    entries: Sequence[ShapeEntry], base_workspace: Path, read_files: Sequence[str],
    import_roots: Sequence[str] = DEFAULT_IMPORT_ROOTS,
) -> ProposedShape:
    """The ProposedShape of a proposal read in the form: NothingProposed for no entry, else HasFaults or Offered by
    `check_proposal`."""
    if not entries:
        return ProposedShape(ShapeState.NothingProposed, (), ())
    faults = check_proposal(entries, base_workspace, read_files, import_roots)
    return ProposedShape(ShapeState.HasFaults if faults else ShapeState.Offered, tuple(entries), faults)


class DifferenceKind(StrEnum):
    """How a change differs from an agreed entry.

    Missing: the change's code has no name of that module and qualified name.
    KindDiffers: it has the name, as another kind.
    SignatureDiffers: it has the name and kind with a signature not equal to the agreed one.
    SignatureNotReadable: it has the name, and its signature cannot be read by script: the last statement that binds
    it is not a def or class statement, or it is a class whose call signature its own body does not show.
    """

    Missing = "Missing"
    KindDiffers = "KindDiffers"
    SignatureDiffers = "SignatureDiffers"
    SignatureNotReadable = "SignatureNotReadable"


@dataclass(frozen=True)
class ShapeDifference:
    """One agreed name the change does not have as agreed. `detail` is one sentence for the coding agent that says what
    differs: for SignatureDiffers the first parameter or annotation that differs, by name, and the agreed signature."""

    name: str
    kind: DifferenceKind
    detail: str


def check_change(
    agreed: Sequence[ShapeEntry], workspace: Path, import_roots: Sequence[str] = DEFAULT_IMPORT_ROOTS,
) -> tuple[ShapeDifference, ...]:
    """Check by `ast`, running nothing, that the change's code has each agreed name of its kind with a signature equal
    to the agreed one, as this module's docstring defines equal.

    Gives one difference per agreed entry not met, in the order agreed; the empty tuple when every entry is met or
    none is agreed. A module file that is not valid Python counts as missing every name of it. The name is read as this
    module's docstring says a tree has a name, so a decorated definition is met by its own def line, only the last
    statement that binds the name counts, and a name whose signature cannot be read is SignatureNotReadable.
    The workspace is never written to.
    """
    tree = _Tree(workspace, import_roots)
    differences = []
    for entry in agreed:
        module, qualified = entry.module_and_qualified()

        def differs(kind: DifferenceKind, detail: str) -> None:
            differences.append(ShapeDifference(entry.name, kind, detail))

        found = tree.definitions(module)
        if isinstance(found, _Module):
            differs(DifferenceKind.Missing, f"{entry.name} is not in the change's code: the module {module} "
                                            f"{_MODULE_SAYS[found]}.")
        elif qualified not in found:
            differs(DifferenceKind.Missing, f"{entry.name} is not in the change's code: the module {module} has no "
                                            f"{qualified}.")
        elif isinstance(found[qualified], _Binding):
            differs(DifferenceKind.SignatureNotReadable,
                    f"{entry.name} is bound last in the change's code by a statement that is not a def or class (an "
                    f"assignment, an import or another), so its signature cannot be read; define it last by its own "
                    f"def or class line.")
        elif found[qualified].kind is not entry.kind:
            differs(DifferenceKind.KindDiffers, f"{entry.name} is a {found[qualified].kind.value} in the change's "
                                                f"code, and the agreed shape has it as a {entry.kind.value}.")
        elif isinstance(found[qualified].signature, _SignatureUnread):
            differs(DifferenceKind.SignatureNotReadable,
                    f"{entry.name} is a class whose call signature its own body does not show (a base class, a "
                    f"metaclass, a decorator or __new__ gives it), so it cannot be read; give it its own __init__.")
        else:
            try:
                wanted = parse_signature(entry.signature)
            except SignatureNotParsed:
                differs(DifferenceKind.SignatureDiffers, f"The agreed signature of {entry.name} does not parse, so no "
                                                         f"signature of the change can equal it.")
                continue
            given = found[qualified].signature.parsed
            if given != wanted:
                differs(DifferenceKind.SignatureDiffers, f"{entry.name} {_first_difference(wanted, given)}"
                                                         f", and the agreed signature is {entry.signature}.")
    return tuple(differences)


class FailurePlace(StrEnum):
    """Where the traceback of one test that failed or errored ends, read from pytest's output (#403 reviews, #506).

    AtTheShape: in an error at the whole name of one of the differences given, as `errors_at` lists them.
    Such a failure says only that the name is missing or called with another signature, not how the code behaves.
    Elsewhere: in another error, or in no `E` line at all.
    NotTold: the output does not hold the test's traceback.
    """

    AtTheShape = "AtTheShape"
    Elsewhere = "Elsewhere"
    NotTold = "NotTold"


# pytest's header of one test's traceback, as `_____ test_name _____` or `_____ ERROR at setup of test_name _____`.
TRACEBACK_HEADER = re.compile(r"^_{3,} (.+?) _{3,}$", re.MULTILINE)
RAISED = re.compile(r"^E\s+([A-Za-z_][\w.]*): (.*)$", re.MULTILINE)


def errors_at(entry: ShapeEntry, difference: DifferenceKind) -> list[tuple[str, re.Pattern]]:
    """The errors, as (type, pattern of the message), that a test raises only because a tree has `difference` at
    `entry`.

    For Missing: `ModuleNotFoundError: No module named 'M'` with M exactly the name's module, `ImportError: cannot
    import name 'X' from 'M'` or `AttributeError: module 'M' has no attribute 'X'`, or for a method
    `AttributeError: type object 'C' has no attribute 'X'` or `AttributeError: 'C' object has no attribute 'X'` with C
    exactly the owning class.
    For SignatureDiffers: a TypeError of the call of that name, `Q() takes`, `Q() got`, `Q() missing`, with Q the
    function, `C.X` for a method, or `C.__init__` for a class.
    None for any other difference. An error on an instance of any other class (`'NoneType' object has no attribute
    ...`) is never one of them.
    """
    module, qualified = entry.module_and_qualified()
    *owner, last = qualified.split(".")
    if difference is DifferenceKind.Missing:
        # The whole module may be new and missing; `; 'pkg' is not a package` is how Python ends some of those.
        no_module = ("ModuleNotFoundError", re.compile(rf"No module named '{re.escape(module)}'(; .*)?$"))
        if owner:
            return [
                no_module,
                ("AttributeError", re.compile(rf"type object '{re.escape(owner[0])}' has no attribute '{re.escape(last)}'$")),
                ("AttributeError", re.compile(rf"'{re.escape(owner[0])}' object has no attribute '{re.escape(last)}'$")),
            ]
        return [
            no_module,
            ("ImportError", re.compile(rf"cannot import name '{re.escape(last)}' from '{re.escape(module)}'( \(.*\))?$")),
            ("AttributeError", re.compile(rf"module '{re.escape(module)}' has no attribute '{re.escape(last)}'$")),
        ]
    if difference is DifferenceKind.SignatureDiffers:
        called = f"{qualified}.__init__" if entry.kind is ShapeKind.Class else qualified
        return [("TypeError", re.compile(rf"{re.escape(called)}\(\) (takes|got|missing) "))]
    return []


def failure_places(
    test_ids: Sequence[str], output: str, errors: Sequence[tuple[str, re.Pattern]],
) -> dict[str, FailurePlace]:
    """The FailurePlace of each test id, a test that failed or errored, by the last `E` line of its traceback in
    `output` against `errors` (from `errors_at`). A test id's traceback is the one whose header is its last part, or
    ends with `.` or a space and that part, so a method of a test class and an error at setup are found."""
    headers = list(TRACEBACK_HEADER.finditer(output))
    tracebacks = {
        header.group(1): output[header.end():headers[at + 1].start() if at + 1 < len(headers) else None]
        for at, header in enumerate(headers)
    }
    places = {}
    for test_id in test_ids:
        name = test_id.split("::")[-1]
        found = [text for title, text in tracebacks.items() if title == name or title.endswith(("." + name, " " + name))]
        raised = RAISED.findall(found[0]) if found else []
        if not found:
            places[test_id] = FailurePlace.NotTold
        elif raised and any(raised[-1][0].rsplit(".", 1)[-1] == kind and pattern.match(raised[-1][1])
                            for kind, pattern in errors):
            places[test_id] = FailurePlace.AtTheShape
        else:
            places[test_id] = FailurePlace.Elsewhere
    return places


def proposal_from_change(
    base_workspace: Path, changed_workspace: Path, import_roots: Sequence[str] = DEFAULT_IMPORT_ROOTS,
) -> tuple[ShapeEntry, ...]:
    """The proposal a coding agent would make for a change, read by script from the base tree and the changed tree
    (the replay's gold tree), with `ast`, as the engine reads names (decision 200).

    Only a name whose signature the changed tree shows is read: one bound last by a def or class statement, and not
    a class whose signature cannot be read (this module's docstring). New: such a name that the base tree does not
    bind. Changed: such a name that the base tree binds by a def or class statement of the same kind with a signature
    not equal or not readable, or by another statement, whose signature cannot be compared. The signature is the
    changed tree's, as `ast.unparse` writes its parameters and return annotation. Entries are sorted by name. A file of
    either tree that is not valid Python is passed over. Neither tree is written to.
    """
    base, changed = _Tree(base_workspace, import_roots), _Tree(changed_workspace, import_roots)
    entries = []
    for module, path in changed.modules.items():
        if changed.is_test_module(module):
            continue
        base_path = base.modules.get(module)
        try:
            if base_path is not None and base_path.read_bytes() == path.read_bytes():
                continue
            after = _definitions(_parsed(path))
            before = {} if base_path is None else _definitions(_parsed(base_path))
        except (_NotPython, OSError):
            continue
        for qualified, defined in after.items():
            if not isinstance(defined, _Defined) or isinstance(defined.signature, _SignatureUnread):
                continue
            parts = qualified.split(".")
            fits = len(parts) == 1 or (len(parts) == 2 and defined.kind is ShapeKind.Method)
            if not fits or not _is_outside(qualified):
                continue
            if qualified not in before:
                entries.append(ShapeEntry(f"{module}.{qualified}", defined.kind, defined.signature.written,
                                          ShapeChange.New))
                continue
            earlier = before[qualified]
            if isinstance(earlier, _Binding):
                change = ShapeChange.Changed
            elif earlier.kind is defined.kind and (
                    isinstance(earlier.signature, _SignatureUnread) or earlier.signature.parsed != defined.signature.parsed):
                change = ShapeChange.Changed
            else:
                continue
            entries.append(ShapeEntry(f"{module}.{qualified}", defined.kind, defined.signature.written, change))
    return tuple(sorted(entries, key=lambda entry: entry.name))


class SignatureNotParsed(ValueError):
    """A signature is not the parameters and return annotation of one Python def line."""


class _ParameterKind(StrEnum):
    PositionalOnly = "positional only"
    PositionalOrKeyword = "positional or keyword"
    VarPositional = "*args"
    KeywordOnly = "keyword only"
    VarKeyword = "**kwargs"


@dataclass(frozen=True)
class _Parameter:
    name: str
    kind: _ParameterKind
    has_default: bool
    # `ast.unparse` of the annotation; None, as in `ast.arg`, when there is none.
    annotation: str | None


@dataclass(frozen=True)
class _Signature:
    parameters: tuple[_Parameter, ...]
    returns: str | None


def _unparsed(node: ast.expr | None) -> str | None:
    return None if node is None else ast.unparse(node)


def _signature_of(arguments: ast.arguments, returns: ast.expr | None) -> _Signature:
    positional = [*arguments.posonlyargs, *arguments.args]
    first_default = len(positional) - len(arguments.defaults)
    parameters = [
        _Parameter(
            arg.arg,
            _ParameterKind.PositionalOnly if place < len(arguments.posonlyargs) else _ParameterKind.PositionalOrKeyword,
            place >= first_default, _unparsed(arg.annotation),
        )
        for place, arg in enumerate(positional)
    ]
    if arguments.vararg is not None:
        parameters.append(_Parameter(arguments.vararg.arg, _ParameterKind.VarPositional, False,
                                     _unparsed(arguments.vararg.annotation)))
    parameters += [
        _Parameter(arg.arg, _ParameterKind.KeywordOnly, default is not None, _unparsed(arg.annotation))
        for arg, default in zip(arguments.kwonlyargs, arguments.kw_defaults, strict=True)
    ]
    if arguments.kwarg is not None:
        parameters.append(_Parameter(arguments.kwarg.arg, _ParameterKind.VarKeyword, False,
                                     _unparsed(arguments.kwarg.annotation)))
    return _Signature(tuple(parameters), _unparsed(returns))


def parse_signature(signature: str) -> _Signature:
    """The signature read as `def f<signature>: pass`. Raises SignatureNotParsed unless that is one function
    definition whose body is that `pass`, on one line, with no type parameters, so nothing in the signature can end
    the def line early or add a statement."""
    source = f"def f{signature}: pass"
    try:
        module = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError, MemoryError) as error:
        raise SignatureNotParsed("not Python") from error
    body = module.body
    if len(body) != 1 or not isinstance(body[0], ast.FunctionDef) or body[0].type_params \
            or len(body[0].body) != 1 or not isinstance(body[0].body[0], ast.Pass) \
            or body[0].body[0].end_lineno != 1 or body[0].body[0].end_col_offset != len(source.encode("utf-8")):
        raise SignatureNotParsed("not one def line")
    return _signature_of(body[0].args, body[0].returns)


def _first_difference(agreed: _Signature, found: _Signature) -> str:
    """What first differs between the agreed signature and the change's, as the middle of a sentence."""
    for wanted, given in zip(agreed.parameters, found.parameters):
        if wanted.name != given.name:
            return f"has the parameter `{given.name}` where the agreed signature has `{wanted.name}`"
        if wanted.kind is not given.kind:
            return f"has the parameter `{wanted.name}` as {given.kind.value} where it is agreed as {wanted.kind.value}"
        if wanted.has_default != given.has_default:
            has = "has" if given.has_default else "has no"
            return f"{has} a default for the parameter `{wanted.name}`, unlike the agreed signature"
        if wanted.annotation != given.annotation:
            return (f"annotates the parameter `{wanted.name}` as {_annotation_text(given.annotation)} where it is "
                    f"agreed as {_annotation_text(wanted.annotation)}")
    if len(found.parameters) < len(agreed.parameters):
        return f"lacks the parameter `{agreed.parameters[len(found.parameters)].name}`"
    if len(found.parameters) > len(agreed.parameters):
        return f"has the parameter `{found.parameters[len(agreed.parameters)].name}`, which is not agreed"
    return (f"has the return annotation {_annotation_text(found.returns)} where it is agreed as "
            f"{_annotation_text(agreed.returns)}")


def _annotation_text(annotation: str | None) -> str:
    return "none" if annotation is None else f"`{annotation}`"


@dataclass(frozen=True)
class _Read:
    """A signature read by script, and as `ast.unparse` writes its parameters and return annotation."""

    parsed: _Signature
    written: str


class _SignatureUnread(StrEnum):
    """ClassForm: a class whose call signature its own body does not show, as this module's docstring says."""

    ClassForm = "ClassForm"


@dataclass(frozen=True)
class _Defined:
    """One name a module binds last by a def or class statement: its kind and its signature."""

    kind: ShapeKind
    signature: _Read | _SignatureUnread


class _Binding(StrEnum):
    """ByOtherStatement: the last statement that binds the name is not a def or class statement, so the name exists
    and its signature cannot be read."""

    ByOtherStatement = "ByOtherStatement"


class _NotPython(Exception):
    pass


class _Module(StrEnum):
    Missing = "Missing"
    NotPython = "NotPython"


_MODULE_SAYS = {_Module.Missing: "is not a file of the code", _Module.NotPython: "is not valid Python"}
_EMPTY_ARGUMENTS = ast.parse("def f(): pass").body[0].args
_SKIPPED_FOLDERS = frozenset({"__pycache__", "node_modules"})


def _parsed(path: Path) -> ast.Module:
    try:
        return ast.parse(importlib.util.decode_source(path.read_bytes()), filename=str(path))
    except (OSError, SyntaxError, ValueError, UnicodeDecodeError, RecursionError, MemoryError) as error:
        raise _NotPython(str(path)) from error


def _read(arguments: ast.arguments, returns: ast.expr | None) -> _Read:
    written = f"({ast.unparse(arguments)})" + ("" if returns is None else f" -> {ast.unparse(returns)}")
    return _Read(_signature_of(arguments, returns), written)


_Statement = ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef


def _last_bindings(body: list[ast.stmt]) -> dict[str, _Statement | _Binding]:
    """The last statement, in source order, that binds each name of a module's or a class's body."""
    last: dict[str, _Statement | _Binding] = {}

    def bound_by(nodes: Sequence[ast.AST | None]) -> None:
        for node in nodes:
            for name in _names_stored(node):
                last[name] = _Binding.ByOtherStatement

    def visit(statements: list[ast.stmt]) -> None:
        for statement in statements:
            match statement:
                case ast.FunctionDef() | ast.AsyncFunctionDef() | ast.ClassDef():
                    last[statement.name] = statement
                case ast.Import() | ast.ImportFrom():
                    for alias in statement.names:
                        if alias.name != "*":
                            last[alias.asname or alias.name.split(".")[0]] = _Binding.ByOtherStatement
                case ast.If() | ast.While():
                    bound_by([statement.test])
                    visit(statement.body)
                    visit(statement.orelse)
                case ast.For() | ast.AsyncFor():
                    bound_by([statement.iter, statement.target])
                    visit(statement.body)
                    visit(statement.orelse)
                case ast.With() | ast.AsyncWith():
                    for item in statement.items:
                        bound_by([item.context_expr, item.optional_vars])
                    visit(statement.body)
                case ast.Try() | ast.TryStar():
                    visit(statement.body)
                    for handler in statement.handlers:
                        if handler.name is not None:
                            last[handler.name] = _Binding.ByOtherStatement
                        visit(handler.body)
                    visit(statement.orelse)
                    visit(statement.finalbody)
                case ast.Match():
                    bound_by([statement.subject])
                    for case in statement.cases:
                        bound_by([case.pattern, case.guard])
                        visit(case.body)
                case ast.AnnAssign(value=None):
                    pass
                case _:
                    bound_by([statement])

    visit(body)
    return last


def _names_stored(node: ast.AST | None) -> list[str]:
    """The names a statement or expression binds in the scope it is in: stored or deleted names, walrus targets and
    pattern captures. A lambda's body and a comprehension's own targets bind in a scope of their own and are left out;
    a walrus inside a comprehension binds in the enclosing scope and is kept."""
    if node is None:
        return []
    names = []
    pending: list[ast.AST] = [node]
    while pending:
        current = pending.pop()
        match current:
            case ast.Lambda():
                pending.extend([*current.args.defaults, *(d for d in current.args.kw_defaults if d is not None)])
                continue
            case ast.comprehension():
                pending.extend([current.iter, *current.ifs])
                continue
            case ast.Name(ctx=ast.Store() | ast.Del()):
                names.append(current.id)
            case ast.MatchAs(name=str()) | ast.MatchStar(name=str()):
                names.append(current.name)
            case ast.MatchMapping(rest=str()):
                names.append(current.rest)
        pending.extend(ast.iter_child_nodes(current))
    return names


def _class_signature(node: ast.ClassDef) -> _Read | _SignatureUnread:
    """The signature a class is called with, when its own body shows it: its own `__init__`, or for a plain
    `@dataclass` the `__init__` the decorator writes from its fields, or `()` for a class with no base, no keyword,
    no decorator and no `__init__` or `__new__`. Any other class takes its signature from code its body does not hold
    (a base class, a metaclass, a decorator), so it is ClassForm."""
    members = _last_bindings(node.body)
    init = members.get("__init__")
    if isinstance(init, ast.FunctionDef | ast.AsyncFunctionDef):
        return _read(init.args, init.returns)
    plain = all(isinstance(base, ast.Name) and base.id == "object" for base in node.bases) and not node.keywords
    if init is not None or "__new__" in members or not plain or len(node.decorator_list) > 1:
        return _SignatureUnread.ClassForm
    if not node.decorator_list:
        return _read(_EMPTY_ARGUMENTS, None)
    return _dataclass_signature(node)


def _is_named(node: ast.expr, name: str, module: str) -> bool:
    return (isinstance(node, ast.Name) and node.id == name) or (
        isinstance(node, ast.Attribute) and node.attr == name and isinstance(node.value, ast.Name)
        and node.value.id == module)


def _literal_options(call: ast.Call, names: Sequence[str]) -> dict[str, object] | _SignatureUnread:
    """The keywords of a call among `names`, each a literal constant, or ClassForm when one is not."""
    options = {}
    for keyword in call.keywords:
        if keyword.arg is None:
            return _SignatureUnread.ClassForm
        if keyword.arg in names:
            if not isinstance(keyword.value, ast.Constant):
                return _SignatureUnread.ClassForm
            options[keyword.arg] = keyword.value.value
    return options


def _dataclass_signature(node: ast.ClassDef) -> _Read | _SignatureUnread:
    """The `__init__` that `@dataclass` writes for a class with no base, read from the annotated names of its body
    (a ClassVar is not a field, a `KW_ONLY` marker makes the fields after it keyword only, and `field(init=False)` is
    left out). A default_factory is written as a call of the factory."""
    (decorator,) = node.decorator_list
    call = decorator if isinstance(decorator, ast.Call) else None
    if not _is_named(decorator if call is None else call.func, "dataclass", "dataclasses") \
            or (call is not None and call.args):
        return _SignatureUnread.ClassForm
    options = {} if call is None else _literal_options(call, ("init", "kw_only"))
    if isinstance(options, _SignatureUnread):
        return options
    if options.get("init", True) is False:
        return _read(_EMPTY_ARGUMENTS, None)
    keyword_only = options.get("kw_only", False) is True
    positional, defaults = [ast.arg(arg="self")], []
    keywords, keyword_defaults = [], []
    for statement in node.body:
        if not isinstance(statement, ast.AnnAssign) or not isinstance(statement.target, ast.Name):
            continue
        annotation = statement.annotation
        subscripted = annotation.value if isinstance(annotation, ast.Subscript) else annotation
        if _is_named(subscripted, "ClassVar", "typing"):
            continue
        if _is_named(annotation, "KW_ONLY", "dataclasses"):
            keyword_only = True
            continue
        default: ast.expr | None = statement.value
        field_keyword_only = keyword_only
        if isinstance(default, ast.Call) and _is_named(default.func, "field", "dataclasses"):
            field = _literal_options(default, ("init", "kw_only"))
            if isinstance(field, _SignatureUnread):
                return field
            if field.get("init", True) is False:
                continue
            field_keyword_only = field.get("kw_only", keyword_only) is True
            given = {keyword.arg: keyword.value for keyword in default.keywords}
            default = given.get("default") or (
                ast.Call(func=given["default_factory"], args=[], keywords=[]) if "default_factory" in given else None)
        parameter = ast.arg(arg=statement.target.id, annotation=annotation)
        if field_keyword_only:
            keywords.append(parameter)
            keyword_defaults.append(default)
        elif default is not None:
            positional.append(parameter)
            defaults.append(default)
        elif defaults:
            return _SignatureUnread.ClassForm
        else:
            positional.append(parameter)
    arguments = ast.arguments(posonlyargs=[], args=positional, vararg=None, kwonlyargs=keywords,
                              kw_defaults=keyword_defaults, kwarg=None, defaults=defaults)
    return _read(arguments, None)


def _definitions(module: ast.Module) -> dict[str, _Defined | _Binding]:
    """Every name the module has, as this module's docstring says a tree has one, by qualified name."""
    definitions: dict[str, _Defined | _Binding] = {}
    for name, node in _last_bindings(module.body).items():
        if isinstance(node, _Binding):
            definitions[name] = node
        elif not isinstance(node, ast.ClassDef):
            definitions[name] = _Defined(ShapeKind.Function, _read(node.args, node.returns))
        else:
            definitions[name] = _Defined(ShapeKind.Class, _class_signature(node))
            for member, child in _last_bindings(node.body).items():
                qualified = f"{name}.{member}"
                if isinstance(child, _Binding):
                    definitions[qualified] = child
                elif isinstance(child, ast.ClassDef):
                    definitions[qualified] = _Defined(ShapeKind.Class, _class_signature(child))
                else:
                    definitions[qualified] = _Defined(ShapeKind.Method, _read(child.args, child.returns))
    return definitions


def _is_outside(qualified: str) -> bool:
    return not any(part.startswith("_") for part in qualified.split("."))


def _is_test_file(relative: PurePosixPath) -> bool:
    name = relative.name
    return name == "conftest.py" or (name.startswith("test_") and name.endswith(".py")) or name.endswith("_test.py") \
        or any(folder in ("tests", "test") for folder in relative.parts[:-1])


class _Tree:
    """The modules of one tree under its import roots, as this module's docstring lists and names them."""

    def __init__(self, folder: Path, import_roots: Sequence[str]) -> None:
        self.folder = folder
        roots = []
        for root in import_roots:
            parts = PurePosixPath(posixpath.normpath(root)).parts
            if parts == (".",):
                parts = ()
            if parts and (parts[0] == ".." or PurePosixPath(root).is_absolute()):
                continue
            if all(not folder.joinpath(*parts[:depth]).is_symlink() for depth in range(1, len(parts) + 1)) \
                    and folder.joinpath(*parts).is_dir():
                roots.append(parts)
        self.modules: dict[str, Path] = {}
        self._relative: dict[str, PurePosixPath] = {}
        if not roots or not folder.is_dir():
            return
        for here, folders, files in os.walk(folder):
            folders[:] = sorted(
                name for name in folders
                if not name.startswith(".") and name not in _SKIPPED_FOLDERS and not os.path.islink(os.path.join(here, name))
            )
            for name in sorted(files):
                path = Path(here, name)
                if not name.endswith(".py") or path.is_symlink():
                    continue
                relative = PurePosixPath(path.relative_to(folder).as_posix())
                module = self._module_name(relative, roots)
                if module is not _Module.Missing and module not in self.modules:
                    self.modules[module] = path
                    self._relative[module] = relative

    @staticmethod
    def _module_name(relative: PurePosixPath, roots: Sequence[tuple[str, ...]]) -> str | _Module:
        holding = [root for root in roots if relative.parts[:len(root)] == root and len(relative.parts) > len(root)]
        if not holding:
            return _Module.Missing
        parts = list(relative.with_suffix("").parts[len(max(holding, key=len)):])
        if parts[-1] == "__init__":
            parts.pop()
        if not parts or not all(part.isascii() and part.isidentifier() for part in parts):
            return _Module.Missing
        return ".".join(parts)

    def definitions(self, module: str) -> dict[str, _Defined] | _Module:
        if module not in self.modules:
            return _Module.Missing
        try:
            return _definitions(_parsed(self.modules[module]))
        except _NotPython:
            return _Module.NotPython

    def is_test_module(self, module: str) -> bool:
        return module in self._relative and _is_test_file(self._relative[module])
