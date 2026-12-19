"""Reading a ticket before any reading of it: what the repo holds, what the ticket rests on, and what it requires.

Every text a model returns here is checked by script against the ticket or the repo before it is used.
A quote counts as found in the ticket when, with each run of white space made one space and none left at the ends
(`squeezed`), it is not empty and occurs in the ticket so squeezed.
A requirement's sentence and an alternative's quote must also be whole sentences or a whole line of the ticket
(`is_a_sentence_of`); a requirement that starts a sentence and stops before its end is given with the rest of that
sentence (`completed_sentence`).
"""

import ast
import json
import os
import re
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from urllib.parse import urlsplit

from blamingo_auditor.questions import ModelCall

DEFAULT_MAX_FILES = 12
# A link ends at white space, or at a bracket or a quote, straight or typographic, that closes the text around it.
LINK = re.compile(r"https?://[^\s)>\]\"'“”‘’«»]+")
# A link at the end of a sentence carries the sentence's punctuation, which a model copying the link leaves off.
LINK_TRAILING_PUNCTUATION = ".,;:!?"
# The hosts that serve a GitHub repo's own files under the path `/<owner>/<name>/...`.
GITHUB_REPO_HOSTS = frozenset({
    "github.com", "www.github.com", "raw.githubusercontent.com", "raw.github.com", "codeload.github.com",
    "media.githubusercontent.com",
})
GITHUB_API_HOST = "api.github.com"
GITHUB_PAGES_SUFFIX = ".github.io"
DEFAULT_MAX_SOURCE_CHARS = 90_000
# Above every outline of the two replays' trees but moto's (zarr's is the largest, 126,315 characters), and a case
# whose outline is at the limit is estimated at about $1.90 with one rewrite, under the vault's $3.00 a task (#480).
DEFAULT_MAX_OUTLINE_CHARS = 150_000
# A folder of tests, or of git's or GitHub's own files, at any depth.
NOT_CODE_FOLDERS = frozenset({"tests", "test", ".git", ".github"})
# At the top of a workspace these names hold documentation, examples or chores; a package of the same name, or a
# folder of that name inside a package, is code.
NOT_CODE_TOP_FOLDERS = frozenset({"docs", "doc", "tasks", "examples"})
COULD_NOT_BE_READ = "could not be read"
# On conan 20305 prepare listed the reporter's reproduction repository, though the ticket writes its expected result
# in full (issue #505).
REPRODUCTION_IS_EVIDENCE = (
    "A link to a reproduction of the fault, such as a repository, a gist, a script or a log that shows it, is evidence "
    "and not one, even when the steps to reproduce the fault are only there, unless what the right result is can be "
    "learnt only from that link."
)


class Auditable(StrEnum):
    """Yes: nothing outside the repo decides the expected behaviour.
    RestsOnAnOutsideDocument: the ticket's behaviour depends on a document outside the repo, which nothing fetches yet
    (decision 209)."""

    Yes = "Yes"
    RestsOnAnOutsideDocument = "RestsOnAnOutsideDocument"


class OutlineState(StrEnum):
    """How much of the outline the prompts are given, each state shorter than the one before (issue #480).

    Whole: every line of `outline`, which fits the limit.
    WithoutMethods: the method lines under each class are left out.
    ModulePaths: only each module's line is listed: its path, or its path and that it could not be read, and each
    folder that could not be read.
    NearestModulePaths: only the module lines whose paths and public names share the most words with the ticket, as
    many as fit."""

    Whole = "Whole"
    WithoutMethods = "WithoutMethods"
    ModulePaths = "ModulePaths"
    NearestModulePaths = "NearestModulePaths"


@dataclass(frozen=True)
class Outline:
    """The outline given to the prompts, and how much of the whole outline it holds."""

    text: str
    state: OutlineState


class RequirementKind(StrEnum):
    """Requirement: what the software must or must not do once the ticket is done.
    Example: what the ticket gives only as one possible form of the result, such as after "e.g." (decision 210)."""

    Requirement = "Requirement"
    Example = "Example"


@dataclass(frozen=True)
class Alternative:
    """A place where the ticket itself offers more than one acceptable outcome.

    `quote` is whole sentences or a whole line of the ticket, squeezed. `outcomes` holds at least two outcomes, each a
    text that is not empty, in the reply's order.
    """

    quote: str
    outcomes: tuple[str, ...]


@dataclass(frozen=True)
class PreparedTicket:
    """What the first call on a ticket gave, after the script's checks.

    `outside_documents` holds each link of the ticket to a document outside the repo that the behaviour depends on.
    `files` holds the paths to read, each a path of the repo, at most the limit, in the reply's order.
    `files_not_in_the_repo` holds each path the reply named that the repo does not have, left out.
    `files_over_the_limit` holds each path of the repo the reply named after the limit was reached, left out.
    """

    outside_documents: tuple[str, ...]
    alternatives: tuple[Alternative, ...]
    files: tuple[str, ...]
    files_not_in_the_repo: tuple[str, ...]
    files_over_the_limit: tuple[str, ...]

    @property
    def auditable(self) -> Auditable:
        """RestsOnAnOutsideDocument when `outside_documents` holds a link, and Yes otherwise."""
        return Auditable.RestsOnAnOutsideDocument if self.outside_documents else Auditable.Yes


@dataclass(frozen=True)
class Requirement:
    """One requirement of a ticket: `sentence` is found word for word in the ticket, squeezed."""

    sentence: str
    kind: RequirementKind


@dataclass(frozen=True)
class RepoNotes:
    """The notes on the repo that a model is given beside the ticket.

    `for_reading` holds the repo's name and the source of the files shown; `for_writer` holds the repo's name, the
    outline, and the same sources.
    `shown` holds the paths whose whole source is in the notes, in the order given.
    `shown_in_part` holds the paths whose whole source would take the sources over the size, of which a part is in the
    notes (`notes`, issue #483).
    `left_out_for_size` holds the paths of which nothing is in the notes, because the whole source would take the
    sources over the size and no part of it fits or has anything to show.
    """

    for_reading: str
    for_writer: str
    shown: tuple[str, ...]
    shown_in_part: tuple[str, ...]
    left_out_for_size: tuple[str, ...]


class PrepareRefused(Exception):
    """The reply of `prepare` is not the shape asked for, names a link the ticket does not have, or gives a quote that
    is not whole sentences or a whole line of the ticket."""


class RequirementsRefused(Exception):
    """The reply of `requirements` is not the shape asked for, lists a sentence the ticket does not have, or lists one
    sentence twice."""


# The shapes a provider is asked to hold a reply to (`model.json_call`). The parsers check them again.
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
REQUIREMENTS_SCHEMA = {
    "type": "object",
    "properties": {"requirements": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "sentence": {"type": "string"},
            "kind": {"type": "string", "enum": [kind.value for kind in RequirementKind]},
        },
        "required": ["sentence", "kind"],
        "additionalProperties": False,
    }}},
    "required": ["requirements"],
    "additionalProperties": False,
}


def squeezed(text: str) -> str:
    """The text with each run of white space made one space and none left at the ends."""
    return " ".join(text.split())


def _modules(workspace: Path) -> tuple[list[tuple[str, Path]], list[str]]:
    """Every `.py` file under the workspace that `outline` lists, by its relative path, sorted by that path, and every
    folder it would look into that cannot be listed, as its relative path and `/`, sorted."""
    found = []
    unlisted = []

    def note(error: OSError) -> None:
        unlisted.append(Path(error.filename).relative_to(workspace).as_posix() + "/")

    # os.walk does not descend into a symbolic link to a folder; a link to a file is left out below.
    for folder, folders, names in os.walk(workspace, onerror=note):
        at_top = folder == os.fspath(workspace)
        folders[:] = [
            name for name in folders
            if name not in NOT_CODE_FOLDERS
            and not (at_top and name in NOT_CODE_TOP_FOLDERS and not (Path(folder) / name / "__init__.py").is_file())
        ]
        for name in names:
            path = Path(folder) / name
            is_test = name.startswith("test_") or name.endswith("_test.py") or name == "conftest.py"
            if name.endswith(".py") and not is_test and not path.is_symlink() and path.is_file():
                found.append((path.relative_to(workspace).as_posix(), path))
    return sorted(found), sorted(unlisted)


def _public_signatures(body: Sequence[ast.stmt]) -> list[str]:
    """`def name(arguments)` of each public function of the body, in order."""
    return [
        f"def {node.name}({ast.unparse(node.args)})" for node in body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith("_")
    ]


@dataclass(frozen=True)
class _OutlinedModule:
    """One module of the outline: `line` is its path, or a path with the words that it could not be read; `names`
    holds each line of a public top-level name with the method lines under it."""

    path: str
    line: str
    names: tuple[tuple[str, tuple[str, ...]], ...]


def _outlined_modules(workspace: Path) -> list[_OutlinedModule]:
    """The modules of `outline` in its order, then each folder that cannot be listed as a module with no names."""
    outlined = []
    modules, unlisted = _modules(workspace)
    for relative, path in modules:
        try:
            content = path.read_bytes()
        except OSError:
            outlined.append(_OutlinedModule(relative, f"{relative}: {COULD_NOT_BE_READ}", ()))
            continue
        try:
            # A byte order mark is valid UTF-8 that ast.parse refuses in a text.
            tree = ast.parse(content.decode("utf-8").removeprefix("﻿"))
        except (UnicodeDecodeError, SyntaxError, ValueError):
            outlined.append(_OutlinedModule(relative, f"{relative}: {COULD_NOT_BE_READ} as Python", ()))
            continue
        outlined.append(_OutlinedModule(relative, relative, _public_names(tree.body)))
    outlined.extend(_OutlinedModule(folder, f"{folder}: {COULD_NOT_BE_READ}", ()) for folder in unlisted)
    return outlined


def _public_names(body: Sequence[ast.stmt]) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """The outline's lines of a module's body: each public top-level function, and each public class with the lines
    of its public methods."""
    names = []
    for node in body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            names.extend((f"  {signature}", ()) for signature in _public_signatures([node]))
        elif isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
            bases = ", ".join(ast.unparse(base) for base in node.bases)
            methods = tuple(f"    {signature}" for signature in _public_signatures(node.body))
            names.append((f"  class {node.name}({bases})" if bases else f"  class {node.name}", methods))
    return tuple(names)


def _outline_lines(modules: Sequence[_OutlinedModule], state: OutlineState) -> list[str]:
    """The lines of the modules at Whole, WithoutMethods or ModulePaths."""
    lines = []
    for module in modules:
        lines.append(module.line)
        if state is OutlineState.ModulePaths:
            continue
        for name, methods in module.names:
            lines.append(name)
            if state is OutlineState.Whole:
                lines.extend(methods)
    return lines


def _words(text: str) -> set[str]:
    """The words of a text, lower case: each run of letters and digits, and each part of one written in camel case."""
    found = set()
    for run in re.findall(r"[A-Za-z0-9]+", text):
        found.add(run.lower())
        found.update(part.lower() for part in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|[0-9]+", run))
    return found


_PUBLIC_NAME = re.compile(r"(?:def|class) (\w+)")


def _module_words(module: _OutlinedModule) -> set[str]:
    """The words of the module's path, the `py` of its file's name left out, and of the names of its public functions,
    classes and methods, not their arguments or bases."""
    lines = [line for name, methods in module.names for line in (name, *methods)]
    names = " ".join(found.group(1) for line in lines if (found := _PUBLIC_NAME.search(line)))
    return (_words(module.path) - {"py"}) | _words(names)


def outline_within(workspace: Path, ticket: str, max_chars: int = DEFAULT_MAX_OUTLINE_CHARS) -> Outline:
    """The outline of the workspace in at most `max_chars` characters, shortened in the steps of OutlineState.

    When `outline` holds at most `max_chars` characters it is given word for word, Whole. Otherwise the first of
    WithoutMethods and ModulePaths that fits is given, and else NearestModulePaths: the module lines ranked by how
    many words of the ticket are words of their path or of their public names (`_module_words`), so a ticket that
    names a method but not its folder still ranks its module, ties in the outline's order, taken in that rank while
    they fit and listed in the outline's order.
    A shortened outline ends with one line that says to what limit it was shortened and what was left out, with its
    count; that line counts towards `max_chars`, and only at NearestModulePaths can it take the outline over a limit
    too small to hold it.
    A module left out stays one `prepare` may choose, since `prepare` checks a path against the sources, not the
    outline; the last line says so at NearestModulePaths.
    A negative `max_chars` raises ValueError.
    """
    if max_chars < 0:
        raise ValueError(f"max_chars must not be negative, not {max_chars}")
    modules = _outlined_modules(workspace)
    whole = "\n".join(_outline_lines(modules, OutlineState.Whole))
    if len(whole) <= max_chars:
        return Outline(whole, OutlineState.Whole)
    method_lines = sum(len(methods) for module in modules for _, methods in module.names)
    name_lines = sum(1 + len(methods) for module in modules for _, methods in module.names)
    said = {
        OutlineState.WithoutMethods:
            f"(This outline is shortened to fit {max_chars:,} characters: the {method_lines:,} method lines under its "
            "classes are left out.)",
        OutlineState.ModulePaths:
            f"(This outline is shortened to fit {max_chars:,} characters: only module paths are listed, and the "
            f"{name_lines:,} lines of their public functions, classes and methods are left out.)",
    }
    for state in (OutlineState.WithoutMethods, OutlineState.ModulePaths):
        text = "\n".join([*_outline_lines(modules, state), said[state]])
        if len(text) <= max_chars:
            return Outline(text, state)

    def nearest_said(listed: int) -> str:
        return (
            f"(This outline is shortened to fit {max_chars:,} characters: only the {listed:,} of the {len(modules):,} "
            "module paths whose paths and public names share the most words with the ticket are listed, and the other "
            f"{len(modules) - listed:,} and every public name are left out. A module not listed may still be named by "
            "its path.)"
        )

    ticket_words = _words(ticket)
    nearness = [len(_module_words(module) & ticket_words) for module in modules]
    ranked = sorted(range(len(modules)), key=lambda index: -nearness[index])
    # The count in the last line has at most as many digits as the count of modules.
    room = max_chars - len(nearest_said(len(modules)))
    kept: list[int] = []
    for index in ranked:
        room -= len(modules[index].line) + 1
        if room < 0:
            break
        kept.append(index)
    lines = [modules[index].line for index in sorted(kept)]
    return Outline("\n".join([*lines, nearest_said(len(kept))]), OutlineState.NearestModulePaths)


def outline(workspace: Path) -> str:
    """Every Python module of the workspace folder that is not a test, with its public functions and classes.

    A module is a `.py` file under the folder, by its path relative to the folder with `/` between its parts, sorted.
    A test is a file whose name starts with `test_` or ends with `_test.py`, or `conftest.py`; a file under a folder
    of NOT_CODE_FOLDERS at any depth is left out too, and so is a file under a folder of NOT_CODE_TOP_FOLDERS at the
    top of the workspace that has no `__init__.py`.
    Under each module's path, one line per public function (`def name(arguments)`) and per public class
    (`class Name(bases)`) of its top level, and under a class one line per public method in the form of a function;
    the arguments are `ast.unparse` of the function's arguments, `self` included, and a class without bases is
    `class Name`. A name that starts with an underscore is not public.
    A module that is not UTF-8 or does not parse is listed with the words "could not be read as Python", and one its
    user cannot read with the words "could not be read"; after the modules, each folder that cannot be listed is named,
    as its path and `/`, with the words "could not be read". Nothing is left out in silence.
    A symbolic link is not followed. Nothing is run and nothing is written.
    It has no limit of length; the prompts are given `outline_within`.
    """
    return "\n".join(_outline_lines(_outlined_modules(workspace), OutlineState.Whole))


def sources(workspace: Path) -> dict[str, str]:
    """The text of every module `outline` lists, by the same path, for the modules that can be read as UTF-8 text.

    A module `outline` lists as "could not be read", or as "could not be read as Python" because it is not UTF-8, is
    not here; one that is UTF-8 and does not parse is here.
    """
    found = {}
    for relative, path in _modules(workspace)[0]:
        try:
            found[relative] = path.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            continue
    return found


def prepare_prompt(ticket: str, repo: str, outline: str, max_files: int) -> str:
    """The prompt of `prepare`: the ticket, the repo's name and the outline word for word, and the three questions.

    When the ticket holds a link that does not lead into the repo (`_leads_into`), the first question also says
    REPRODUCTION_IS_EVIDENCE (issue #505); a ticket with no such link cannot rest on an outside document, and its
    prompt is as it was before that issue.
    """
    links_outside = any(not _leads_into(link, repo) for link in LINK.findall(ticket))
    return (
        "Below is a ticket and an outline of the repo it is for. Answer three things about the ticket.\n"
        "1. `outside_documents`: every link in the ticket to a document outside this repo on which the expected "
        "behaviour depends, so that the ticket cannot be built correctly without opening it, such as a specification "
        "or a design document. Copy each link exactly as the ticket writes it. A link given only as background, "
        "evidence or reference is not one, and neither is a link into this repo."
        f"{' ' + REPRODUCTION_IS_EVIDENCE if links_outside else ''}\n"
        "2. `alternatives`: every place where the ticket itself offers more than one acceptable outcome and leaves the "
        "choice to whoever builds it. For each give `quote`, the ticket's own sentence copied word for word, and "
        "`outcomes`, each acceptable outcome in a few words, at least two. A ticket that offers no such choice gets "
        "an empty list.\n"
        "3. `files`: the paths, as written in the outline, of the source files someone must read to build this "
        f"ticket, the most important first, at most {max_files}.\n"
        "Reply with one JSON object and nothing else, of the shape "
        '{"outside_documents": ["..."], "alternatives": [{"quote": "...", "outcomes": ["...", "..."]}], '
        '"files": ["..."]}.\n\n'
        f"Ticket:\n{ticket}\n\nThe repo is {repo}. Outline:\n{outline}\n"
    )


def _is_list_of_texts(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _leads_into(link: str, repo: str) -> bool:
    """Whether the link is to the repo `owner/name` on GitHub, which GitHub matches without regard to case.

    It is when a host of GITHUB_REPO_HOSTS serves it under `/<owner>/<name>`, the API under `/repos/<owner>/<name>`,
    or GitHub Pages at `<owner>.github.io/<name>` (or at `<owner>.github.io` for the repo named so).
    """
    parts = urlsplit(link)
    host = (parts.hostname or "").lower()
    segments = [segment for segment in parts.path.lower().split("/") if segment]
    owner, _, name = repo.lower().partition("/")
    if host == GITHUB_API_HOST and segments[:1] == ["repos"]:
        segments = segments[1:]
    elif host == owner + GITHUB_PAGES_SUFFIX:
        return name == host or segments[:1] == [name]
    elif host not in GITHUB_REPO_HOSTS:
        return False
    return len(segments) >= 2 and segments[0] == owner and segments[1].removesuffix(".git") == name


def _json_object(reply: str, keys: set[str], refused: type[Exception]) -> dict:
    """The reply as a JSON object whose keys are exactly `keys`; any other reply raises `refused`."""
    try:
        parsed = json.loads(reply)
    except (json.JSONDecodeError, RecursionError) as error:
        raise refused(f"the reply is not JSON: {error}") from error
    if not isinstance(parsed, dict) or set(parsed) != keys:
        raise refused(f"the reply is not an object whose keys are exactly {sorted(keys)}")
    return parsed


def prepare(
    ticket: str, repo: str, outline: str, paths: Collection[str], ask: ModelCall, max_files: int = DEFAULT_MAX_FILES,
) -> PreparedTicket:
    """Ask one call of `ask` for three things about the ticket, and check each by script.

    `paths` are the paths of the repo, as `sources` gives them.
    The reply is one JSON object of the shape of PREPARE_SCHEMA.
    - `outside_documents`: each must be a link (`http://` or `https://`) found in the ticket, and must not lead into the
      repo on any of GitHub's hosts for it (`_leads_into`).
    - `alternatives`: each quote must be whole sentences or a whole line of the ticket (`is_a_sentence_of`), since a
      piece of a sentence can say the opposite of the whole; and have at least two different outcomes, each a text
      that is not empty. Unlike a requirement, a quote that stops before its sentence's end is not completed: the
      frozen `tests/test_fixes_v041.py` and `probes/test_probe_fixes_v041.py` (fix 6 of #339) require such a quote
      to refuse the reply.
    - `files`: a path not in `paths` is named in `files_not_in_the_repo` and left out; of the rest, the first
      `max_files` are kept and the others named in `files_over_the_limit`. A path named twice is kept once.
    A reply that is not that shape, or a link or a quote that fails its check, raises PrepareRefused.
    A ticket with an outside document is not auditable, which `PreparedTicket.auditable` names.
    No script can check that a link is one the behaviour depends on, or that an alternative is one the ticket leaves
    to whoever builds it; the prompt asks for those only.
    """
    if max_files < 0:
        raise ValueError(f"max_files must not be negative, not {max_files}")
    parsed = _json_object(
        ask(prepare_prompt(ticket, repo, outline, max_files)), {"outside_documents", "alternatives", "files"},
        PrepareRefused,
    )
    links, offered, files = parsed["outside_documents"], parsed["alternatives"], parsed["files"]
    if not _is_list_of_texts(links) or not _is_list_of_texts(files) or not isinstance(offered, list):
        raise PrepareRefused('"outside_documents" or "files" is not a list of texts, or "alternatives" is not a list')

    in_ticket = {found for link in LINK.findall(ticket) for found in (link, link.rstrip(LINK_TRAILING_PUNCTUATION))}
    wrong_links = [link for link in links if link not in in_ticket or _leads_into(link, repo)]
    if wrong_links:
        raise PrepareRefused(f"links that are not in the ticket, or lead into the repo: {wrong_links}")

    alternatives = []
    for index, item in enumerate(offered):
        if not isinstance(item, dict) or set(item) != {"quote", "outcomes"} or not isinstance(item["quote"], str) \
                or not _is_list_of_texts(item["outcomes"]):
            raise PrepareRefused(f'alternative {index} is not an object with a text "quote" and a list of texts "outcomes"')
        quote = squeezed(item["quote"])
        if not quote or not is_a_sentence_of(quote, ticket):
            raise PrepareRefused(
                f"alternative {index} is not a whole sentence or line of the ticket: {item['quote'][:120]!r}"
            )
        outcomes = tuple(item["outcomes"])
        if any(not outcome.strip() for outcome in outcomes) or len({squeezed(o) for o in outcomes}) < 2:
            raise PrepareRefused(f"alternative {index} does not hold at least two different outcomes that are not empty")
        alternatives.append(Alternative(quote, outcomes))

    named = list(dict.fromkeys(files))
    in_the_repo = [path for path in named if path in paths]
    return PreparedTicket(
        outside_documents=tuple(dict.fromkeys(links)),
        alternatives=tuple(alternatives),
        files=tuple(in_the_repo[:max_files]),
        files_not_in_the_repo=tuple(path for path in named if path not in paths),
        files_over_the_limit=tuple(in_the_repo[max_files:]),
    )


# What may stand on a line before a sentence that starts it: list, quote, heading, table and check box marks.
_LINE_MARKS = re.compile(r"(?:[\s>#*+\-|]|\d+[.)]|\[[ xX]\])*")
# A sentence ends with one of these, and one starts after one, or after `|` between the cells of a table.
_SENTENCE_ENDS = ".!?:;"
# Marks that open or close a text around a sentence: quotes, brackets and markdown's emphasis and code.
_AROUND = "\"'`*_()[]“”‘’«»"


def _starts_a_sentence(before: str) -> bool:
    """Whether a text that follows `before` on its line starts a sentence of it."""
    kept = before.rstrip(_AROUND + " \t")
    return (
        _LINE_MARKS.fullmatch(before) is not None or _LINE_MARKS.fullmatch(kept) is not None
        or kept[-1] in _SENTENCE_ENDS + "|"
    )


def _ends_a_sentence(text: str, after: str) -> bool:
    """Whether `text`, followed by `after` on its line, ends a sentence of it."""
    rest = after.lstrip(_AROUND)
    if text.rstrip(_AROUND)[-1:] in tuple(_SENTENCE_ENDS):
        return rest == "" or rest[0].isspace() or rest[0] == "|"
    rest = rest.strip()
    return rest == "" or (rest[0] in _SENTENCE_ENDS + "|" and (len(rest) == 1 or rest[1] in _AROUND + " \t|"))


def is_a_sentence_of(sentence: str, ticket: str) -> bool:
    """Whether the sentence, squeezed, is one or more whole sentences or a whole line of the ticket.

    It is when its words occur in the ticket in order with white space between them, at a place that starts a sentence
    and ends one. A place starts a sentence when what is before it on its line is nothing but list, quote, heading,
    table or check box marks, or ends with one of `.!?:;|`. It ends one when its last mark is one of `.!?:;` and what
    follows on the line starts with white space or `|`, or is nothing; or when what follows is nothing, or one of
    `.!?:;|` alone or before a quote, a bracket or white space. Quotes, brackets and markdown's emphasis and code
    marks around a sentence are passed over at both ends. A piece of a sentence that starts or ends inside it is not
    one, since it can say the opposite of the whole.
    No script can tell an abbreviation such as "e.g." from the end of a sentence, so a text that starts after one,
    or ends with one, is taken as a sentence.
    """
    return any(_ends_a_sentence(found.group(), after) for found, after in _places_starting_a_sentence(sentence, ticket))


def _places_starting_a_sentence(sentence: str, ticket: str) -> Iterator[tuple[re.Match[str], str]]:
    """Each place, in the ticket's order, where the sentence's words occur in order with white space between them and
    that starts a sentence, with the rest of its line after it."""
    pattern = re.compile(r"\s+".join(re.escape(word) for word in sentence.split()))
    position = 0
    while (found := pattern.search(ticket, position)) is not None:
        line_start = ticket.rfind("\n", 0, found.start()) + 1
        line_end = ticket.find("\n", found.end())
        if _starts_a_sentence(ticket[line_start:found.start()]):
            yield found, ticket[found.end():] if line_end == -1 else ticket[found.end():line_end]
        position = found.start() + 1


def completed_sentence(quote: str, ticket: str) -> str | None:
    """The quote as whole sentences or a whole line of the ticket, squeezed, or None when it is not one.

    It is the quote squeezed when that is one (`is_a_sentence_of`). Otherwise, at the first place where the quote's
    words start a sentence of the ticket, it is the quote with the rest of that sentence, up to the first point after
    it on its line that ends a sentence, squeezed: a model often leaves off a sentence's last part, such as a link in
    brackets before its full stop (zarr-python 4480, issue #509). The text given is the ticket's own whole sentence,
    so it cannot say the opposite of the whole as a piece can.
    A quote that is empty, starts inside a sentence, joins sentences that are not next to each other, or has a word
    the ticket does not have at that place gives None.
    """
    sentence = squeezed(quote)
    if not sentence:
        return None
    if is_a_sentence_of(sentence, ticket):
        return sentence
    for found, after in _places_starting_a_sentence(sentence, ticket):
        # The end of the line ends a sentence, so the last word of the line is always found.
        for word in re.finditer(r"\S+", after):
            if _ends_a_sentence(found.group() + after[:word.end()], after[word.end():]):
                return squeezed(found.group() + after[:word.end()])
    return None


def requirements_prompt(ticket: str) -> str:
    """The prompt of `requirements`: the ticket word for word, and what to list and what to leave out.

    A bug report with no sentence of expected result once got no requirement, since every sentence it has is of a
    kind the prompt leaves out (zarr-python 4316, issue #508), or a different sentence in each run, one of them a step
    that says what works today (conan 20208, issue #497); the exception names the one sentence to list for it. Conan
    20208 then got one requirement for the second of its two failing calls, the same error with and without folders
    in the path (issue #522), so two calls that differ are two failures.
    """
    return (
        "Below is a ticket. List what it requires of the software's behaviour, each as one sentence or one line of "
        "the ticket copied word for word, in the ticket's order.\n"
        "A requirement says what the software must do or must not do once the ticket is done: an expected result, an "
        "expected error, a rule. Take the sentence that states it most directly, and list no requirement twice.\n"
        "Do not list the ticket's title when it only names the fault, a description of what happens today, a step to "
        "reproduce it, background, a reason, a guess, a question, or a suggestion about how to change the code.\n"
        "One exception to that: a bug report that states no expected result in a sentence of its own, but shows a "
        "call or an input that fails today (an error, a crash or a wrong result), requires that this failure no "
        "longer happens. For such a ticket list, for each failure it shows, the one sentence or line that names the "
        "failing call or input and its failure most fully, the title when nothing else does. Two calls or inputs "
        "that differ are two failures, also when they fail the same way or one of them is a step to reproduce it: "
        "list one sentence or line for each. Never list for it a step "
        "that says what works today or what fails as expected. A report that something is slow, with a right result, "
        "is not such a failure.\n"
        f"Give `kind` {RequirementKind.Example} when the ticket offers the sentence only as one possible form of the "
        "result, for instance after 'e.g.', 'such as', 'something like' or 'for example'. Otherwise give "
        f"{RequirementKind.Requirement}.\n"
        "Reply with one JSON object and nothing else, of the shape "
        '{"requirements": [{"sentence": "...", "kind": "Requirement"}]}.\n\n'
        f"Ticket:\n{ticket}\n"
    )


def requirements(ticket: str, ask: ModelCall) -> tuple[Requirement, ...]:
    """Ask one call of `ask` for the ticket's requirements, each a sentence or a line of the ticket copied word for word,
    with its kind, and check each by script.

    The reply is one JSON object of the shape of REQUIREMENTS_SCHEMA.
    Every sentence must be whole sentences or a whole line of the ticket, or start a sentence of it and stop before
    its end, and is given whole (`completed_sentence`, issue #509); no two sentences may be the same once given so.
    Any other reply raises RequirementsRefused, so one sentence the ticket does not have, or a piece of one that starts
    inside it such as "move a negative amount." of "A transfer must never move a negative amount.", refuses the whole
    reply.
    The requirements are given squeezed, in the reply's order.
    The prompt tells the model to leave out the ticket's title when it only names the fault, a description of what
    happens today, a step to reproduce it, background, a reason, a guess and a question (finding 32 of
    `experiments/auditor-first-calls-2026-11`), but for a bug report that states no expected result to list, for each
    call or input it shows failing, the one sentence that names it and its failure (issues #508, #497 and #522), so no
    script checks that every failing call got one; and to give Example for a sentence
    the ticket offers only as one possible form. No script can check these: a sentence found in the ticket is accepted
    whatever it says, and its kind is the model's judgment.
    """
    items = _json_object(ask(requirements_prompt(ticket)), {"requirements"}, RequirementsRefused)["requirements"]
    if not isinstance(items, list):
        raise RequirementsRefused('"requirements" is not a list')
    listed: list[Requirement] = []
    for index, item in enumerate(items):
        if not isinstance(item, dict) or set(item) != {"sentence", "kind"} or not isinstance(item["sentence"], str) \
                or item["kind"] not in [kind.value for kind in RequirementKind]:
            raise RequirementsRefused(f'requirement {index} is not an object with a text "sentence" and a known "kind"')
        sentence = completed_sentence(item["sentence"], ticket)
        if sentence is None:
            raise RequirementsRefused(
                f"requirement {index} is not a whole sentence or line of the ticket: {item['sentence'][:120]!r}"
            )
        if any(earlier.sentence == sentence for earlier in listed):
            raise RequirementsRefused(f"requirement {index} lists a sentence twice: {sentence[:120]!r}")
        listed.append(Requirement(sentence, RequirementKind(item["kind"])))
    return tuple(listed)


def notes(
    repo: str, outline: str, sources: Mapping[str, str], files: Sequence[str],
    max_chars: int = DEFAULT_MAX_SOURCE_CHARS, ticket: str = "",
) -> RepoNotes:
    """Build the repo notes for a reading and for the writer from the chosen files, up to a size.

    The files are taken in the order given, and a file's whole source is shown when the sources shown so far and it
    hold at most `max_chars` characters between them, counting the sources' own text only and not their headings;
    otherwise the next file is tried. Then each file not shown whole, in the order given, is shown in part when
    `_part_of` gives a part of it for the room left, and named in `shown_in_part`; the part's text counts towards
    `max_chars` too. A file with no such part is named in `left_out_for_size` (issue #483: on moto 10070 the file the
    ticket is about was over the size alone, and nothing of it was shown).
    Whole files are chosen before any part, so every file shown whole before #483 still is, and notes in which every
    file fits are as they were. Each file shown, whole or in part, is headed by its path, in the order given.
    Each source shown is in both notes word for word.
    A path that is not a key of `sources` raises KeyError, because `prepare` keeps only paths of the repo.
    """
    ordered = list(dict.fromkeys(files))
    blocks: dict[str, str] = {}
    over: list[str] = []
    used = 0
    for path in ordered:
        source = sources[path]
        if used + len(source) <= max_chars:
            used += len(source)
            blocks[path] = f"=== {path} ===\n{source}"
        else:
            over.append(path)
    shown = [path for path in ordered if path in blocks]
    in_part: list[str] = []
    left_out: list[str] = []
    for path in over:
        part = _part_of(sources[path], ticket, max_chars - used, max_chars)
        if not part:
            left_out.append(path)
            continue
        used += len(part)
        in_part.append(path)
        blocks[path] = f"=== {path}, only in part ===\n{part}"
    shown_sources = "\n\n".join(blocks[path] for path in ordered if path in blocks) or "(none)"
    sources_part = f"The source of the files this ticket is about, as they are today:\n{shown_sources}\n"
    if left_out:
        sources_part += f"\nLeft out for size, and not shown: {', '.join(left_out)}\n"
    return RepoNotes(
        for_reading=f"The repo is {repo}.\n\n{sources_part}",
        for_writer=f"The repo is {repo}. Its modules and their public names:\n{outline}\n\n{sources_part}",
        shown=tuple(shown),
        shown_in_part=tuple(in_part),
        left_out_for_size=tuple(left_out),
    )


def _name_key(name: str) -> str:
    """A name as the ticket may write it: lower case and without `_`, so `RunTask`, `runTask` and `run_task` agree."""
    return name.replace("_", "").lower()


def _part_of(source: str, ticket: str, room: int, max_chars: int) -> str:
    """The part of a module's source shown in the notes when the whole would take them over `max_chars`, in at most
    `room` characters, or the empty text when nothing fits or there is nothing to show.

    Its first line says that only part is shown, the file's length and `max_chars`, what is shown, and each name the
    ticket writes whose source did not fit. Then come, as far as they fit, in this order of choice:
    1. the source of each top-level function and class, and of each method of a top-level class, whose name the ticket
       writes (`_name_key` of a word of the ticket), in the file's order, each word for word with its decorators and
       headed by its line numbers and name; a method is shown by itself only when its class is not shown whole;
    2. the file's public functions, classes and methods in the form of the outline (`_public_names`), shown before the
       sources.
    A text that does not parse as Python has nothing to show.
    """
    try:
        tree = ast.parse(source.removeprefix("﻿"))
    except (SyntaxError, ValueError):
        return ""
    lines = source.splitlines()
    written = {key for word in re.findall(r"\w+", ticket) if (key := _name_key(word))}

    definitions = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)

    def block(node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef, name: str) -> tuple[str, str]:
        first = min([node.lineno, *(decorator.lineno for decorator in node.decorator_list)])
        return name, f"Lines {first} to {node.end_lineno}, {name}:\n" + "\n".join(lines[first - 1:node.end_lineno])

    # Each name the ticket writes, with the methods it names inside it, which stand in for a class too long to show.
    named: list[tuple[tuple[str, str], list[tuple[str, str]]]] = []
    for node in tree.body:
        if not isinstance(node, definitions):
            continue
        methods = [
            block(child, f"{node.name}.{child.name}") for child in node.body
            if isinstance(node, ast.ClassDef) and isinstance(child, definitions[:2]) and _name_key(child.name) in written
        ]
        if _name_key(node.name) in written:
            named.append((block(node, node.name), methods))
        else:
            named.extend((method, []) for method in methods)
    public = "\n".join(line for name, methods in _public_names(tree.body) for line in (name, *methods))

    def composed(chosen: list[tuple[str, str]], with_public: bool, left: list[str]) -> str:
        what = []
        if with_public:
            what.append("its public functions, classes and methods in the form of the outline")
        if chosen:
            what.append(
                "the source of each function, class or method whose name the ticket writes: "
                + ", ".join(name for name, _ in chosen)
            )
        if not what:
            return ""
        said = (
            f"(Only part of this file is shown, since its {len(source):,} characters would take the source shown "
            f"over {max_chars:,}. Shown are {'; then '.join(what)}. Every other line is left out"
            + (f", the source of {', '.join(left)} too, though the ticket writes its name" if left else "") + ".)"
        )
        heading = [f"Its public functions, classes and methods:\n{public}"] if with_public else []
        return "\n".join([said, *heading, *(text for _, text in chosen)])

    def fits(more: tuple[str, str]) -> bool:
        return len(composed([*chosen, more], False, left)) <= room

    chosen: list[tuple[str, str]] = []
    left: list[str] = []
    for whole, methods in named:
        if fits(whole):
            chosen.append(whole)
            continue
        left.append(whole[0])
        for method in methods:
            if fits(method):
                chosen.append(method)
            else:
                left.append(method[0])
    # Each name left out lengthens the first line, which can take a part chosen earlier over the room.
    while chosen and len(composed(chosen, False, left)) > room:
        left.append(chosen.pop()[0])
    with_public = bool(public) and len(composed(chosen, True, left)) <= room
    part = composed(chosen, with_public, left)
    return part if len(part) <= room else ""
