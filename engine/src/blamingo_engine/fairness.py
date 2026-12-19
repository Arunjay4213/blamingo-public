"""Do the hidden tests need a name or a text that only the human fix has? A deterministic check, no container.

The agent gets the prompt and the base tree. When the hidden tests use an identifier the gold patch defines, or hold
text the gold patch adds, and neither the prompt nor the base tree has it, no change to the repo can make the task pass.

The patch reading, the base tree lookup and the prompt lookup are the same for every language. What a test file uses
and what a source file defines is read per language: the `python_*` functions here. Files in another language are
listed as unchecked.
"""

import ast
import io
import json
import re
import string
import tokenize
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path, PurePosixPath

from . import git
from .config import RepoConfig, repo_slug
from .states import ChangeKind, NameUse, RejectReason, TestSupportRule
from .variants import plus_path

MIN_NAME_CHARS = 4
# Shorter shared text is too often a coincidence (a keyword, a path piece) to throw a task away for.
MIN_TEXT_CHARS = 10
PUBLIC_LIMIT = 20
HUNK = re.compile(r"^@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
WORD = re.compile(r"[A-Za-z]{3}")
IDENTIFIER = re.compile(r"[A-Za-z_]\w*")
CODE_SPAN = re.compile(r"```.*?```|`[^`\n]+`", re.DOTALL)
SELF_NAMES = {"self", "cls"}
MODULE_LEVEL = {"function", "class", "module level name"}


@dataclass(frozen=True)
class PublicSource:
    """JSON data that defines a public API, at one tag of its repository, named by the repo config.

    A name or a text that is a whole JSON string there is fixed by the API, not by the human fix: an agent that
    implements the API has to write the same word.
    """

    label: str
    mirror: Path
    commit: str
    paths: tuple[str, ...]


def public_sources(cfg: RepoConfig, root: Path) -> list[PublicSource]:
    """The config's public sources, each fetched once into `root`. The first use of a source needs the network."""
    sources = []
    for entry in cfg.public_json_sources:
        mirror = root / f"{repo_slug(entry['repo'])}@{entry['ref']}.git"
        sources.append(PublicSource(f"{entry['repo']}@{entry['ref']}", mirror,
                                    git.ensure_single_ref(mirror, entry["repo"], entry["ref"]), tuple(entry["paths"])))
    return sources


def added_lines(patch: str) -> dict[str, dict[int, str]]:
    """Per file of a patch, its added lines keyed by their line number in the new file."""
    files: dict[str, dict[int, str]] = {}
    current: dict[int, str] | None = None
    old_left = new_left = new_number = 0
    for line in patch.splitlines():
        if old_left > 0 or new_left > 0:
            if line.startswith("+"):
                if current is not None:
                    current[new_number] = line[1:]
                new_number += 1
                new_left -= 1
            elif line.startswith("-"):
                old_left -= 1
            elif not line.startswith("\\"):
                new_number += 1
                old_left -= 1
                new_left -= 1
        elif line.startswith("diff --git "):
            current = None
        elif line.startswith("+++ "):
            path = plus_path(line)
            current = files.setdefault(path, {}) if path is not None else None
        elif m := HUNK.match(line):
            old_left = int(m[1]) if m[1] is not None else 1
            new_number = int(m[2])
            new_left = int(m[3]) if m[3] is not None else 1
    return files


def python_definitions(tree: ast.Module, added: set[int]) -> dict[str, tuple[int, str, dict]]:
    """Names the added lines make visible outside a function: name to (line, what it is, what the change says of it).

    Functions, classes, parameters, module and class level assignments, and `self.x = ...`. A local variable is not one:
    a test cannot reach it, so a test that has the same word does not need it.
    A method is a `property`, a `static method` or a `class method` by its decorator. What the change says of a name
    is `definition_facts`: the parameters and return annotation of a function, the `__init__` parameters of a class,
    the annotation or literal type of an assignment.
    """
    found: dict[str, tuple[int, str, dict]] = {}

    def note(name: str, line: int, what: str, facts: dict) -> None:
        # A module level definition wins over a method or parameter of the same name: it is the one a test imports.
        if line in added and name not in SELF_NAMES and (
                name not in found or what in MODULE_LEVEL and found[name][1] not in MODULE_LEVEL):
            found[name] = (line, what, facts)

    def visit(node: ast.AST, in_function: bool, owner: str) -> None:
        """`owner` is the class the node is in, or empty. A requirement line names it, so the reader knows where a
        method or an attribute is expected."""
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
                method = bool(owner) and not in_function
                kind = _method_kind(child) if method else "function"
                note(child.name, child.lineno, f"{kind} of {owner}" if method else kind,
                     _signature(child, bound=method and kind != "static method"))
                for arg in _parameters(child):
                    note(arg.arg, arg.lineno, f"parameter of {owner}.{child.name}" if method else f"parameter of {child.name}",
                         {"type": _annotation(arg.annotation)})
                visit(child, True, owner)
            elif isinstance(child, ast.ClassDef):
                init = next((n for n in child.body if isinstance(n, ast.FunctionDef) and n.name == "__init__"), None)
                note(child.name, child.lineno, "class", _signature(init, bound=True) if init else {})
                visit(child, False, child.name)
            else:
                if isinstance(child, ast.Assign | ast.AnnAssign | ast.AugAssign):
                    facts = {"type": _annotation(child.annotation) if isinstance(child, ast.AnnAssign)
                             else _literal_type(child.value)}
                    for target in child.targets if isinstance(child, ast.Assign) else [child.target]:
                        for n in ast.walk(target):
                            if isinstance(n, ast.Name) and not in_function:
                                note(n.id, n.lineno, f"class attribute of {owner}" if owner else "module level name", facts)
                            elif isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in SELF_NAMES:
                                note(n.attr, n.end_lineno, f"attribute of {owner}" if owner else "attribute", facts)
                visit(child, in_function, owner)

    visit(tree, False, "")
    return found


def _method_kind(function: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    names = {_dotted(d).rsplit(".", 1)[-1] for d in function.decorator_list if _dotted(d)}
    if names & {"property", "cached_property"}:
        return "property"
    if "staticmethod" in names:
        return "static method"
    if "classmethod" in names:
        return "class method"
    return "method"


def _annotation(node: ast.expr | None) -> str | None:
    if node is None:
        return None
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else ast.unparse(node)


def _literal_type(node: ast.expr | None) -> str | None:
    """The type of a literal value: `10_000` is `int`. None for anything else, whose type `ast` cannot tell."""
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub | ast.UAdd):
        node = node.operand
    if isinstance(node, ast.Constant):
        return "None" if node.value is None else type(node.value).__name__
    return {ast.List: "list", ast.Tuple: "tuple", ast.Dict: "dict", ast.Set: "set"}.get(type(node))


def _signature(function: ast.FunctionDef | ast.AsyncFunctionDef, bound: bool) -> dict:
    """The parameters a caller passes, in order, each with its annotation and whether it takes a position or a keyword,
    and the return annotation. `bound` leaves out the first parameter, which the call fills (`self`, `cls`)."""
    a = function.args
    positional = [*a.posonlyargs, *a.args][1 if bound else 0:]
    parameters = [{"name": arg.arg, "type": _annotation(arg.annotation), "positional": True,
                   "keyword": arg not in a.posonlyargs} for arg in positional]
    parameters += [{"name": arg.arg, "type": _annotation(arg.annotation), "positional": False, "keyword": True}
                   for arg in a.kwonlyargs]
    return {"parameters": parameters, "more_positional": a.vararg is not None, "more_keywords": a.kwarg is not None,
            "returns": _annotation(function.returns)}


def _parameters(function: ast.FunctionDef | ast.AsyncFunctionDef) -> list[ast.arg]:
    a = function.args
    return [arg for arg in [*a.posonlyargs, *a.args, *a.kwonlyargs, a.vararg, a.kwarg] if arg]


def python_module_names(tree: ast.Module) -> set[str] | None:
    """The names a module binds at module level, also inside `if`, `try` and `with`: definitions, assignments, imports
    and the strings of `__all__`. None when it can bind names that cannot be read: `from x import *` or a module
    level `__getattr__`."""
    names: set[str] = set()

    def visit(node: ast.AST) -> bool:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                names.add(child.name)
                continue
            if isinstance(child, ast.Lambda):
                continue
            if isinstance(child, ast.ImportFrom | ast.Import):
                if any(alias.name == "*" for alias in child.names):
                    return False
                names.update(alias.asname or alias.name.split(".")[0] for alias in child.names)
            elif isinstance(child, ast.Name) and isinstance(child.ctx, ast.Store):
                names.add(child.id)
            elif isinstance(child, ast.ExceptHandler) and child.name:
                names.add(child.name)
            elif isinstance(child, ast.Assign | ast.AugAssign | ast.AnnAssign) and isinstance(child.value, ast.List | ast.Tuple):
                targets = child.targets if isinstance(child, ast.Assign) else [child.target]
                if any(isinstance(t, ast.Name) and t.id == "__all__" for t in targets):
                    names.update(e.value for e in child.value.elts if isinstance(e, ast.Constant) and isinstance(e.value, str))
            if not visit(child):
                return False
        return True

    return names if visit(tree) and "__getattr__" not in names else None


def python_functions(tree: ast.Module) -> dict[str, tuple[str, dict[str, ast.arg]]]:
    """Qualified name of every function to (the name a call uses, parameter name to parameter). `__init__` is called
    by its class."""
    found: dict[str, tuple[str, dict[str, ast.arg]]] = {}

    def visit(node: ast.AST, prefix: str, class_name: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
                called_as = class_name if child.name == "__init__" and class_name else child.name
                found[prefix + child.name] = (called_as, {arg.arg: arg for arg in _parameters(child)})
                visit(child, f"{prefix}{child.name}.", "")
            elif isinstance(child, ast.ClassDef):
                visit(child, f"{prefix}{child.name}.", child.name)
            else:
                visit(child, prefix, class_name)

    visit(tree, "", "")
    return found


@dataclass
class TestUses:
    """What the test files of a patch use, each with its file and line."""

    names: list[tuple[str, str, int]] = field(default_factory=list)
    keywords: list[tuple[str, str, str, int]] = field(default_factory=list)
    texts: list[tuple[str, str, int]] = field(default_factory=list)
    # Names the test files define themselves. A use of one of them is not a use of the fix.
    bound: set[str] = field(default_factory=set)
    # (test file, name) to the module the file imports the name from (`from M import X`) or reads it from as an
    # attribute (`M.X` after `import M`), as the file spells it; a relative module starts with its dots.
    imported_from: dict[tuple[str, str], str] = field(default_factory=dict)


def _keyword_calls(tree: ast.AST) -> list[tuple[str, str, int]]:
    """(function name as called, keyword, line) for every keyword argument."""
    calls = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            callee = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            calls += [(callee, k.arg, k.lineno) for k in node.keywords if k.arg]
    return calls


def python_strings(source: str, tree: ast.Module) -> list[tuple[str, int, int]]:
    """Every string literal a program can read: (value, first line, lines per piece: 1 when each line of the value is
    on its own source line, 0 when the whole value is on the first line). Docstrings are left out."""
    unread: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            unread.update(range(node.lineno, node.end_lineno + 1))
    strings = []
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.STRING:
            try:
                value = ast.literal_eval(token.string)
            except (SyntaxError, ValueError):
                continue
            if isinstance(value, bytes):
                value = value.decode("utf-8", "replace")
        elif token.type == tokenize.FSTRING_MIDDLE:
            value = token.string
        else:
            continue
        first, rows = token.start[0], token.end[0] - token.start[0] + 1
        if first in unread:
            continue
        pieces = value.count("\n") + 1
        # `"""\` followed by a new line: the value starts on the next source line.
        if pieces == rows - 1 and token.line.split("\n")[0].endswith("\\"):
            first, rows = first + 1, rows - 1
        strings.append((value, first, 1 if pieces == rows else 0))
    return strings


@dataclass(frozen=True)
class Field:
    """A placeholder of a formatted message. `words` say what the program puts there, or are None when the engine
    cannot say it from the code alone; `code` is the expression, for the reader of a rejection."""

    code: str
    words: str | None


@dataclass(frozen=True)
class Message:
    """A string the program formats at run time (an f-string, `%` or `.format` on a literal), as text and fields."""

    first: int
    last: int
    parts: tuple[str | Field, ...]


PERCENT_FIELD = re.compile(r"%(?:\((\w+)\))?([-#0 +]*(?:\*|\d+)?(?:\.(?:\*|\d+))?)[hlL]?([diouxXeEfFgGcrsa%])")


def _plain(name: str) -> str:
    return name.strip("_").replace("_", " ")


def _expression_words(node: ast.expr) -> str | None:
    """What an expression of a message is, in words made from its names: `type(chunks).__name__` is `type name of
    chunks`. None for an expression the words would not tell a reader: a one-letter name, an arbitrary call."""
    if isinstance(node, ast.Name):
        return _plain(node.id) if len(node.id.strip("_")) > 1 else None
    if isinstance(node, ast.Attribute):
        if isinstance(node.value, ast.Name) and node.value.id in SELF_NAMES:
            return _plain(node.attr)
        if node.attr == "__name__" and isinstance(node.value, ast.Call) and getattr(node.value.func, "id", "") == "type" \
                and len(node.value.args) == 1:
            inner = _expression_words(node.value.args[0])
            return inner and f"type name of {inner}"
        if node.attr == "__name__" and isinstance(node.value, ast.Attribute) and node.value.attr == "__class__":
            inner = _expression_words(node.value.value)
            return inner and f"type name of {inner}"
        inner = _expression_words(node.value)
        return inner and f"{_plain(node.attr)} of {inner}"
    if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant):
        inner = _expression_words(node.value)
        return inner and f"item {node.slice.value!r} of {inner}"
    prefixes = {"type": "type of ", "len": "length of ", "repr": "repr of ", "str": ""}
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in prefixes
            and len(node.args) == 1 and not node.keywords):
        inner = _expression_words(node.args[0])
        return inner and prefixes[node.func.id] + inner
    return None


def _field(node: ast.expr | None, conversion: str, spec: str | None) -> Field:
    """`conversion` is `r`, `a`, `s` or empty; `spec` the format spec as written, None when it is not a plain text."""
    code = (ast.unparse(node) if node is not None else "?") + (f"!{conversion}" if conversion else "") + (
        f":{spec}" if spec else "")
    words = _expression_words(node) if node is not None else None
    if words is None or spec is None:
        return Field(code, None)
    words = {"r": f"repr of {words}", "a": f"ascii repr of {words}"}.get(conversion, words)
    return Field(code, f"{words}, formatted as {spec}" if spec else words)


def _fstring_parts(node: ast.JoinedStr) -> list[str | Field]:
    parts: list[str | Field] = []
    for value in node.values:
        if isinstance(value, ast.Constant):
            parts.append(value.value)
            continue
        spec = ""
        if value.format_spec is not None:
            pieces = value.format_spec.values
            spec = "".join(p.value for p in pieces) if all(isinstance(p, ast.Constant) for p in pieces) else None
        parts.append(_field(value.value, {-1: "", 115: "s", 114: "r", 97: "a"}[value.conversion], spec))
    return parts


def _percent_parts(template: str, args: ast.expr) -> list[str | Field]:
    """`template % args`. A field the engine cannot pair with its value has no words."""
    found = [m for m in PERCENT_FIELD.finditer(template) if m[3] != "%"]
    values = args.elts if isinstance(args, ast.Tuple) else [args]
    by_key = ({k.value: v for k, v in zip(args.keys, args.values) if isinstance(k, ast.Constant)}
              if isinstance(args, ast.Dict) else {})
    parts: list[str | Field] = []
    at, index = 0, 0
    for m in PERCENT_FIELD.finditer(template):
        parts.append(template[at:m.start()])
        at = m.end()
        if m[3] == "%":
            parts.append("%")
            continue
        if m[1]:
            value = by_key.get(m[1])
        elif isinstance(args, ast.Dict) or "*" in m[2] or len(values) != len(found):
            value = None
        else:
            value = values[index]
            index += 1
        conversion = {"r": "r", "a": "a"}.get(m[3], "")
        spec = m[2] + m[3] if m[2] or m[3] not in "sdira" else ""
        parts.append(_field(value, conversion, f"%{spec}" if spec else ""))
    parts.append(template[at:])
    return parts


def _format_parts(template: str, call: ast.Call) -> list[str | Field]:
    """`template.format(...)`, with positional and keyword arguments."""
    keywords = {k.arg: k.value for k in call.keywords if k.arg}
    plain_args = not any(isinstance(a, ast.Starred) for a in call.args) and all(k.arg for k in call.keywords)
    parts: list[str | Field] = []
    auto = 0
    try:
        parsed = list(string.Formatter().parse(template))
    except ValueError:
        return [Field(template, None)]
    for literal, name, spec, conversion in parsed:
        parts.append(literal)
        if name is None:
            continue
        value = None
        if plain_args and name == "":
            value = call.args[auto] if auto < len(call.args) else None
            auto += 1
        elif plain_args and name.isdigit():
            value = call.args[int(name)] if int(name) < len(call.args) else None
        elif plain_args and name.isidentifier():
            value = keywords.get(name)
        parts.append(_field(value, conversion or "", spec if "{" not in (spec or "") else None))
    return parts


def python_messages(tree: ast.Module) -> list[Message]:
    """Every string the program formats from a literal: f-strings, `"..." % args` and `"...".format(...)`."""
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            parts = _fstring_parts(node)
        elif (isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod) and isinstance(node.left, ast.Constant)
              and isinstance(node.left.value, str)):
            parts = _percent_parts(node.left.value, node.right)
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format"
              and isinstance(node.func.value, ast.Constant) and isinstance(node.func.value.value, str)):
            parts = _format_parts(node.func.value.value, node)
        else:
            continue
        if any(isinstance(part, Field) for part in parts):
            found.append(Message(node.lineno, node.end_lineno, tuple(parts)))
    return found


def message_template(messages: list[Message], line: int, shared: str, piece: str) -> dict | None:
    """The template a test string needs, when the text it shares with the fix is the literal part of a formatted
    message next to a placeholder, and the test string goes on past it: the test then checks the value the program
    puts there, so the shared text alone is cut short.

    The template is the line of the message that holds the shared text, each field shown in braces by its words.
    Returns `{"template": ...}`, or `{"unstated": [code, ...]}` when a field of that line has no words or the line
    holds a brace of its own, which would read as a field. None when the shared text is all the test needs.
    """
    start = piece.find(shared)
    before, after = bool(piece[:start].strip()), bool(piece[start + len(shared):].strip())
    for message in messages:
        if not message.first <= line <= message.last:
            continue
        lines: list[list[str | Field]] = [[]]
        for part in message.parts:
            if isinstance(part, Field):
                lines[-1].append(part)
                continue
            first, *rest = part.split("\n")
            lines[-1].append(first)
            lines += [[text] for text in rest]
        for parts in lines:
            for i, part in enumerate(parts):
                if isinstance(part, Field) or shared not in part:
                    continue
                at = part.find(shared)
                left_field = not part[:at].strip() and i > 0 and isinstance(parts[i - 1], Field)
                right_field = not part[at + len(shared):].strip() and i + 1 < len(parts) and isinstance(parts[i + 1], Field)
                if not (left_field and before or right_field and after):
                    return None
                unstated = [p.code for p in parts if isinstance(p, Field) and p.words is None]
                unstated += [repr(p) for p in parts if isinstance(p, str) and ("{" in p or "}" in p)]
                if unstated:
                    return {"unstated": unstated}
                return {"template": "".join(f"{{{p.words}}}" if isinstance(p, Field) else p for p in parts).strip()}
    return None


def _submodule(module: str, name: str) -> str:
    return f"{module}{name}" if not module or module.endswith(".") else f"{module}.{name}"


def _dotted(node: ast.expr) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute) and (value := _dotted(node.value)):
        return f"{value}.{node.attr}"
    return None


def python_test_uses(path: str, source: str, tree: ast.Module, uses: TestUses) -> None:
    # What each name a module binds may stand for. `from M import N` binds N to M.N, which is a module only when
    # the repo has a file for it, and the check decides that.
    modules: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                modules.setdefault(alias.asname or root, alias.name if alias.asname else root)
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                modules.setdefault(alias.asname or alias.name, _submodule("." * node.level + (node.module or ""), alias.name))

    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            if isinstance(node.ctx, ast.Load):
                uses.names.append((node.id, path, node.lineno))
            else:
                uses.bound.add(node.id)
        elif isinstance(node, ast.Attribute):
            # `batcher._span_number = 1` sets an attribute the fix's code reads, so it is a use and binds nothing.
            uses.names.append((node.attr, path, node.end_lineno))
            root, _, rest = (_dotted(node.value) or "").partition(".")
            if isinstance(node.ctx, ast.Load) and root in modules:
                uses.imported_from.setdefault((path, node.attr), _submodule(modules[root], rest) if rest else modules[root])
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            uses.bound.add(node.name)
            uses.bound.update(arg.arg for arg in _parameters(node))
        elif isinstance(node, ast.ClassDef) or (isinstance(node, ast.ExceptHandler) and node.name):
            uses.bound.add(node.name)
        elif isinstance(node, ast.ImportFrom | ast.Import):
            module = (node.module or "") if isinstance(node, ast.ImportFrom) else ""
            uses.names += [(part, path, node.lineno) for part in module.split(".") if part]
            for alias in node.names:
                uses.names += [(part, path, alias.lineno) for part in alias.name.split(".")]
                if isinstance(node, ast.ImportFrom) and (module or node.level):
                    uses.imported_from.setdefault((path, alias.name), "." * node.level + module)
                if alias.asname:
                    uses.bound.add(alias.asname)
    for callee, keyword, line in _keyword_calls(tree):
        uses.names.append((keyword, path, line))
        uses.keywords.append((callee, keyword, path, line))

    for value, first, step in python_strings(source, tree):
        for i, piece in enumerate(value.split("\n")):
            line = first + i * step
            uses.texts.append((piece, path, line))
            # A test often holds code as text (a recipe, a config file), so a name in a string is a use too.
            uses.names += [(name, path, line) for name in IDENTIFIER.findall(piece)]


REPLACING_CALLS = {"setattr", "object"}


def python_name_uses(tree: ast.Module, added: set[int], name: str, owner: str) -> list[dict]:
    """Each distinct way the added lines of one test file use `name`, read with `ast`: a call with its count of
    positional arguments and its keywords and whether its result is used, a read without a call, a set, a replace
    through `setattr` or `patch.object`, a keyword argument, an import. `owner` is the class the change defines the
    name on, or empty; `on_class` says the test reaches it through that class by name and not through an instance."""
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}

    def on_class(node: ast.expr) -> bool:
        return bool(owner) and (_dotted(node) or "").rsplit(".", 1)[-1] == owner

    def reference(node: ast.expr, through_class: bool) -> dict:
        parent = parents.get(node)
        if not (isinstance(parent, ast.Call) and parent.func is node):
            return {"use": NameUse.READ, "on_class": through_class}
        statement = parents.get(parent)
        if isinstance(statement, ast.Await):
            statement = parents.get(statement)
        return {"use": NameUse.CALLED, "on_class": through_class,
                "positional": sum(not isinstance(a, ast.Starred) for a in parent.args),
                "keywords": [k.arg for k in parent.keywords if k.arg],
                "unpacked": any(isinstance(a, ast.Starred) for a in parent.args) or any(not k.arg for k in parent.keywords),
                "result_used": not isinstance(statement, ast.Expr)}

    found: list[dict] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id == name and isinstance(node.ctx, ast.Load) and node.lineno in added:
            found.append(reference(node, False))
        elif isinstance(node, ast.Attribute) and node.attr == name and node.end_lineno in added:
            if isinstance(node.ctx, ast.Load):
                found.append(reference(node, on_class(node.value)))
            elif isinstance(node.ctx, ast.Store):
                parent = parents.get(node)
                value = parent.value if isinstance(parent, ast.Assign | ast.AnnAssign) else None
                found.append({"use": NameUse.SET, "on_class": on_class(node.value), "value_type": _literal_type(value)})
        elif isinstance(node, ast.Call):
            callee = _dotted(node.func) or ""
            if (callee.rsplit(".", 1)[-1] in REPLACING_CALLS and len(node.args) >= 2
                    and isinstance(node.args[1], ast.Constant) and node.args[1].value == name and node.args[1].lineno in added):
                found.append({"use": NameUse.REPLACED, "by": callee, "on_class": on_class(node.args[0]),
                              "value_type": _literal_type(node.args[2]) if len(node.args) > 2 else None})
            found += [{"use": NameUse.KEYWORD, "value_type": _literal_type(k.value)}
                      for k in node.keywords if k.arg == name and k.lineno in added]
        elif isinstance(node, ast.ImportFrom | ast.Import) and node.lineno in added and any(
                name in alias.name.split(".") for alias in node.names):
            found.append({"use": NameUse.IMPORTED})
    unique: list[dict] = []
    for use in found:
        if use not in unique:
            unique.append(use)
    return unique


class _Given:
    """Whether a name or a text is already where the agent can read it: the prompt or the base tree."""

    def __init__(self, mirror: Path, commit: str, head: str, prompt: str, sources: list[PublicSource],
                 test_patch_paths: set[str]):
        self.mirror, self.commit, self.head = mirror, commit, head
        self.prompt = prompt
        self.flat_prompt = " ".join(prompt.split())
        self.prompt_code = "\n".join(CODE_SPAN.findall(prompt))
        self.sources = sources
        self.test_patch_paths = test_patch_paths
        self.cache: dict[tuple[str, bool], bool] = {}
        self.public_cache: dict[tuple[str, bool], dict | None] = {}
        self.python_files: dict[str, set[str]] = {}
        self.module_files: dict[tuple[str, str, str], str | None] = {}
        self.module_names_cache: dict[str, set[str] | None] = {}

    def _python_files(self, commit: str) -> set[str]:
        if commit not in self.python_files:
            listed = git.git("--git-dir", self.mirror, "ls-tree", "-r", "--name-only", commit).splitlines()
            self.python_files[commit] = {path for path in listed if path.endswith(".py")}
        return self.python_files[commit]

    def module_file(self, commit: str, module: str, test_path: str) -> str | None:
        """The file of `module` at `commit`, `<path>.py` or `<path>/__init__.py`. A relative module is read from the
        test file's folder. An absolute one may sit below any folder (`zarr.core` is `src/zarr/core/__init__.py`),
        and the shortest path wins."""
        level = len(module) - len(module.lstrip("."))
        key = (commit, module, test_path if level else "")
        if key in self.module_files:
            return self.module_files[key]
        files = self._python_files(commit)
        rest = module[level:].replace(".", "/")
        if level:
            folder = PurePosixPath(test_path).parent
            for _ in range(level - 1):
                folder = folder.parent
            stem = str(folder / rest) if rest else str(folder)
            found = next((path for path in (f"{stem}.py", f"{stem}/__init__.py") if path in files), None)
        else:
            ends = (f"{rest}.py", f"{rest}/__init__.py")
            found = min((path for path in files if path in ends or path.endswith(tuple(f"/{end}" for end in ends))),
                        key=len, default=None)
        self.module_files[key] = found
        return found

    def absolute_module(self, module: str, test_path: str) -> str | None:
        """A relative module as an absolute name: the file's path from the top folder of its package down."""
        if not module.startswith("."):
            return module
        path = self.module_file(self.head, module, test_path)
        if path is None:
            return None
        files = self._python_files(self.head)
        folders = PurePosixPath(path).parent.parts
        parts = [*folders, *([] if path.endswith("/__init__.py") else [PurePosixPath(path).stem])]
        top = len(folders)
        while top > 0 and "/".join(folders[:top]) + "/__init__.py" in files:
            top -= 1
        return ".".join(parts[top:])

    def defined_in_module(self, name: str, module: str, test_path: str) -> bool | None:
        """Whether the repo module a test imports `name` from defines it at the base commit, as a module level name
        or as a submodule. False for a module the pull request adds. None when the whole-word rule decides instead: the
        module is no file of the repo (a library), the test patch changes it, or the names it binds cannot be read."""
        at_head = self.module_file(self.head, module, test_path)
        if at_head in self.test_patch_paths:
            return None
        # `pkg.policy` names the submodule `policy`, not a name `pkg` binds. A new submodule is required by the names
        # read from it, so the word itself is left to the whole-word rule.
        if self.module_file(self.commit, _submodule(module, name), test_path):
            return True
        if self.module_file(self.head, _submodule(module, name), test_path):
            return None
        at_base = self.module_file(self.commit, module, test_path)
        if at_base is None:
            return False if at_head else None
        if at_base not in self.module_names_cache:
            try:
                self.module_names_cache[at_base] = python_module_names(
                    ast.parse(git.show_file(self.mirror, self.commit, at_base).decode("utf-8")))
            except (SyntaxError, ValueError):
                self.module_names_cache[at_base] = None
        names = self.module_names_cache[at_base]
        return None if names is None else name in names

    def _in_base(self, text: str, word: bool) -> bool:
        key = (text, word)
        if key not in self.cache:
            self.cache[key] = git.tree_has_text(self.mirror, self.commit, text, word)
        return self.cache[key]

    def public(self, text: str, is_name: bool) -> dict | None:
        """Where a public source has `text` as a whole JSON string, or None.

        A name with underscores is also looked up without them and without case, because a client library names its
        methods after the API's operations that way (`create_agent_space` for `CreateAgentSpace`).
        """
        key = (text, is_name)
        if key not in self.public_cache:
            found = None
            for source in self.sources:
                forms = [(json.dumps(text, ensure_ascii=False), False, "JsonString")]
                if is_name and "_" in text:
                    forms.append((json.dumps(text.replace("_", "")), True, "JsonStringWithoutUnderscoresAndCase"))
                for pattern, ignore_case, matched in forms:
                    if found is None and git.tree_has_text(source.mirror, source.commit, pattern, False, source.paths,
                                                           ignore_case):
                        found = {"text": text, "source": source.label, "matched": matched}
            self.public_cache[key] = found
        return self.public_cache[key]

    def name(self, name: str) -> bool:
        return _has_word(self.prompt, name) or self._in_base(name, True)

    def text(self, text: str) -> bool:
        return " ".join(text.split()) in self.flat_prompt or self._in_base(text, False)

    def parameter(self, function: str, parameter: str) -> bool:
        """A parameter is often an ordinary word that the base tree and the prose of the prompt have anyway
        ("multi-config" for `config`). It is given only where the prompt shows code, or on a line that names the function."""
        return _has_word(self.prompt_code, parameter) or any(
            _has_word(line, parameter) and _has_word(line, function) for line in self.prompt.splitlines())


def _has_word(text: str, word: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(word)}(?!\w)", text) is not None


def _longest_shared(piece: str, grams: dict[str, set[str]]) -> list[tuple[str, str]]:
    """For each gold text that shares MIN_TEXT_CHARS characters in a row with the test string: (the longest shared run,
    the gold text), longest run first."""
    candidates = set()
    for i in range(len(piece) - MIN_TEXT_CHARS + 1):
        candidates |= grams.get(piece[i:i + MIN_TEXT_CHARS], set())
    shared = []
    for gold_text in sorted(candidates):
        m = SequenceMatcher(None, piece, gold_text, autojunk=False).find_longest_match()
        text = _whole_words(piece, m.a, m.a + m.size)
        if len(text) >= MIN_TEXT_CHARS and WORD.search(text):
            shared.append((text, gold_text))
    return sorted(shared, key=lambda found: -len(found[0]))


def _whole_words(piece: str, start: int, end: int) -> str:
    """`piece[start:end]` without a word the run cuts in two at either end. Two texts that only share the end of one
    word and the start of the next share no wording, and half a word is nothing a statement can ask for."""
    def in_word(i: int) -> bool:
        return piece[i].isalnum() or piece[i] == "_"

    if start > 0 and in_word(start - 1) and in_word(start):
        while start < end and in_word(start):
            start += 1
    if end < len(piece) and in_word(end) and end > start and in_word(end - 1):
        while end > start and in_word(end - 1):
            end -= 1
    return piece[start:end].strip()


def test_code_paths(task: dict) -> list[str]:
    """The files of the hidden test patch that hold test code: the test modules Validate and Grade run, and the
    testing modules of the package they import, whose tests run through them. A test that never runs cannot fail the
    task, and a data file holds no test."""
    return task["tests_to_run"] + [c["path"] for c in task["changes"] if c["kind"] == ChangeKind.TEST_SUPPORT
                                   and c["test_support"]["rule"] == TestSupportRule.TESTING_MODULE]


def check(mirror: Path, task: dict, sources: list[PublicSource]) -> dict:
    """Evidence that the hidden tests need what only the gold patch has. No evidence means the task is kept.

    HiddenName: an added test line uses, in code or inside a string, a name that an added gold line defines, and the
    name is nowhere in the base tree or the prompt. A name the test file imports from a module of the repo, or reads
    as an attribute of one, is hidden instead when that module does not define it at the base commit
    (`_Given.defined_in_module`); the entry then holds `not_defined_in`, the module. Or it passes a keyword argument
    that the gold patch adds to an existing function of that name, and the prompt does not give the parameter.
    HiddenMessage: a string on an added test line shares MIN_TEXT_CHARS or more characters in a row with a string the
    gold patch adds (any added line of a source file that is not Python), and that run is nowhere in the base tree or
    the prompt. When the gold string is a formatted message and the test string goes on into a placeholder, the
    entry also holds the message's `template`, or `unstated` when it cannot be given (`message_template`).
    A name or a text that a public source has is not evidence. It is listed under `public` with the source.
    """
    source_paths = {c["path"] for c in task["changes"] if c["kind"] == "source"}
    gold_added = {p: lines for p, lines in added_lines(task["gold_patch"]).items() if p in source_paths}
    test_code = test_code_paths(task)
    test_added = {p: lines for p, lines in added_lines(task["test_patch"]).items() if p in test_code}
    base, head = task["base_commit"], task["pr"]["head_sha"]
    given = _Given(mirror, base, head, f"{task['prompt']['title']}\n{task['prompt']['body']}", sources,
                   set(added_lines(task["test_patch"])))
    unchecked: list[dict] = []

    def parsed(commit: str, path: str) -> tuple[str, ast.Module] | None:
        try:
            source = git.show_file(mirror, commit, path).decode("utf-8")
            return source, ast.parse(source)
        except (SyntaxError, ValueError) as e:
            unchecked.append({"path": path, "reason": f"NotParsed: {type(e).__name__}"})
            return None

    uses = TestUses()
    test_trees: dict[str, ast.Module] = {}
    for path in test_added:
        if not path.endswith(".py"):
            unchecked.append({"path": path, "reason": "UnknownLanguage"})
        elif found := parsed(head, path):
            try:
                python_test_uses(path, *found, uses)
                test_trees[path] = found[1]
            except (tokenize.TokenError, SyntaxError) as e:
                unchecked.append({"path": path, "reason": f"NotParsed: {type(e).__name__}"})

    definitions: dict[str, tuple[str, int, str, dict]] = {}
    defined_in: dict[str, dict[str, tuple[int, str, dict]]] = {}
    new_parameters: dict[tuple[str, str], tuple[str, int, dict]] = {}
    gold_texts: dict[str, tuple[str, int]] = {}
    messages: dict[str, list[Message]] = {}
    for path, lines in gold_added.items():
        if not path.endswith(".py"):
            # A template or a data file: every added line is text the program may print.
            for line, text in lines.items():
                gold_texts.setdefault(text, (path, line))
            continue
        if not (found := parsed(head, path)):
            continue
        source, tree = found
        messages[path] = python_messages(tree)
        defined_in[path] = python_definitions(tree, set(lines))
        for name, (line, what, facts) in defined_in[path].items():
            definitions.setdefault(name, (path, line, what, facts))
        try:
            for value, first, step in python_strings(source, tree):
                for i, piece in enumerate(value.split("\n")):
                    if first + i * step in lines:
                        gold_texts.setdefault(piece, (path, first + i * step))
        except (tokenize.TokenError, SyntaxError) as e:
            unchecked.append({"path": path, "reason": f"NotParsed: {type(e).__name__}"})
        at_base = git.file_exists(mirror, base, path) and parsed(base, path)
        if at_base:
            old = python_functions(at_base[1])
            for qualified, (called_as, parameters) in python_functions(tree).items():
                for parameter, arg in parameters.items():
                    if qualified in old and parameter not in old[qualified][1] and arg.lineno in lines:
                        new_parameters.setdefault((called_as, parameter),
                                                  (path, arg.lineno, {"type": _annotation(arg.annotation)}))

    evidence: dict[tuple[str, str], dict] = {}
    public: dict[tuple[str, str], dict] = {}

    def add(kind: RejectReason, text: str, what: str, test: tuple[str, int], gold: tuple[str, int],
            api_word: bool = True, template: dict | None = None, module: str | None = None,
            not_defined_in: str | None = None, defined: dict | None = None) -> None:
        found = {
            "kind": kind, "text": text, "what": what,
            "test": {"path": test[0], "line": test[1], "text": test_added[test[0]][test[1]].strip(),
                     **({"imported_from": module} if module else {})},
            "gold": {"path": gold[0], "line": gold[1], "text": gold_added[gold[0]][gold[1]].strip()},
            **({"not_defined_in": not_defined_in} if not_defined_in else {}),
            **(template or {}),
            **({"defined": defined} if defined is not None else {}),
        }
        # A keyword of one of the repo's own functions is not a word of the public API, whatever it is spelled like.
        in_public = given.public(text, kind is RejectReason.HIDDEN_NAME) if api_word else None
        if in_public:
            public.setdefault((kind, text), {**found, "source": in_public["source"], "matched": in_public["matched"]})
        else:
            evidence[kind, text] = found

    for name, path, line in uses.names:
        if (line not in test_added[path] or name not in definitions or name in uses.bound or len(name) < MIN_NAME_CHARS
                or (RejectReason.HIDDEN_NAME, name) in evidence):
            continue
        module = uses.imported_from.get((path, name))
        # A name a test imports from a module of the repo is given only by that module: the same word elsewhere in
        # the base tree or the prompt (`read`, `Event`) does not say it can be imported from there.
        defined = given.defined_in_module(name, module, path) if module else None
        if defined or defined is None and given.name(name):
            continue
        gold_path, gold_line, what, facts = definitions[name]
        # A module is named only when it is a file of the repo: `np.array` does not make `array` part of numpy.
        head_file = given.module_file(head, module, path) if module else None
        if head_file and name in defined_in.get(head_file, {}):
            gold_path, (gold_line, what, facts) = head_file, defined_in[head_file][name]
        spelled = given.absolute_module(module, path) if head_file else None
        add(RejectReason.HIDDEN_NAME, name, f"new {what}", (path, line), (gold_path, gold_line), module=spelled,
            not_defined_in=spelled if defined is False else None, defined=facts)

    keyword_uses = list(uses.keywords)
    for callee, keyword in new_parameters:
        # The same call written inside a test string (a recipe the test saves), when it is on one line.
        in_text = re.compile(rf"(?<!\w){re.escape(callee)}\([^\n]*?(?<![\w.]){re.escape(keyword)}\s*=(?!=)")
        keyword_uses += [(callee, keyword, path, line) for piece, path, line in uses.texts if in_text.search(piece)]
    for callee, keyword, path, line in keyword_uses:
        if (line in test_added[path] and (callee, keyword) in new_parameters and callee not in uses.bound
                and (RejectReason.HIDDEN_NAME, keyword) not in evidence and not given.parameter(callee, keyword)):
            gold_path, gold_line, facts = new_parameters[callee, keyword]
            add(RejectReason.HIDDEN_NAME, keyword, f"new parameter of existing {callee}", (path, line),
                (gold_path, gold_line), api_word=False, defined=facts)

    grams: dict[str, set[str]] = {}
    for text in gold_texts:
        for i in range(len(text) - MIN_TEXT_CHARS + 1):
            grams.setdefault(text[i:i + MIN_TEXT_CHARS], set()).add(text)
    for piece, path, line in uses.texts:
        if line not in test_added[path]:
            continue
        # Every text of the fix that this test string holds, longest first. A run inside a longer run of the same
        # string says nothing more, so it is left out.
        taken: list[str] = []
        for text, gold_text in _longest_shared(piece, grams):
            if any(text in longer for longer in taken):
                continue
            taken.append(text)
            known = evidence.get((RejectReason.HIDDEN_MESSAGE, text))
            if known and ("template" in known or "unstated" in known) or not known and given.text(text):
                continue
            gold_path, gold_line = gold_texts[gold_text]
            template = message_template(messages.get(gold_path, []), gold_line, text, piece)
            # A later test that checks the same text with the value next to it needs the template.
            if not known or template:
                add(RejectReason.HIDDEN_MESSAGE, text, "new text", (path, line), (gold_path, gold_line),
                    template=template)

    for entry in evidence.values():
        if entry["kind"] is RejectReason.HIDDEN_NAME:
            owner = entry["what"].rsplit(" of ", 1)[1] if " of " in entry["what"] else ""
            entry["uses"] = [use for path, tree in test_trees.items()
                             for use in python_name_uses(tree, set(test_added[path]), entry["text"], owner)]
            if not entry["uses"] and any(_has_word(piece, entry["text"]) for piece, path, line in uses.texts
                                         if line in test_added[path]):
                entry["uses"] = [{"use": NameUse.IN_TEXT}]
    found = sorted(evidence.values(), key=lambda e: (e["kind"] != RejectReason.HIDDEN_NAME, e["test"]["path"], e["test"]["line"]))
    # Every entry is kept: a completed statement gives each one as a requirement line.
    return {"evidence": found, "evidence_total": len(found), "unchecked_files": unchecked,
            "public": list(public.values())[:PUBLIC_LIMIT], "public_total": len(public)}


def rejection(result: dict) -> tuple[RejectReason, str] | None:
    """The reason and the one-line detail for a check result, or None when the task is kept. A name wins over a text."""
    if not result["evidence"]:
        return None
    first = result["evidence"][0]
    more = result["evidence_total"] - 1
    not_given = (f"`{first['not_defined_in']}` does not define it at the base commit" if "not_defined_in" in first
                 else "the prompt and the base tree do not give it")
    detail = (f"tests need `{first['text']}` ({first['what']}) at {first['test']['path']}:{first['test']['line']} "
              f"(`{first['test']['text'][:160]}`), which the fix adds at {first['gold']['path']}:{first['gold']['line']} "
              f"(`{first['gold']['text'][:160]}`); {not_given}"
              + (f"; {more} more in fairness_check" if more else ""))
    return RejectReason(first["kind"]), detail
