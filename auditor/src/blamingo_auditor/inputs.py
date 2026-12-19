"""The inputs a translation is compared with the real function on: boundary values first, then random ones.

Boundary values are never left out, because in the pilot of 2026-11-21 (issue #317) a planted mismatch at `n == a` was
found by 18 boundary inputs and by none of 5,000 random ones.

The types a function may have, to be proved in this version, are built from int, bool and str, from lists and tuples
of those, and from `T | None` of any of them but another `T | None`: a `ValueType` is a `Scalar`, a `ListOf`, a
`TupleOf` or an `OptionalOf`.
"""

import ast
import copy
import itertools
import random
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum


class Scalar(StrEnum):
    Int = "int"
    Bool = "bool"
    Str = "str"


@dataclass(frozen=True)
class ListOf:
    """`list[item]`."""

    item: "ValueType"


@dataclass(frozen=True)
class TupleOf:
    """`tuple[a, b, ...]` with a fixed number of items, each of its own type."""

    items: tuple["ValueType", ...]


@dataclass(frozen=True)
class OptionalOf:
    """`item | None`, `None | item` or `Optional[item]`, where `item` is no OptionalOf itself: None and the item's
    value would then share one encoding, `null`, as Lean's `Option (Option T)` does not."""

    item: "ValueType"


ValueType = Scalar | ListOf | TupleOf | OptionalOf

# Beyond 2**64, so a translation into a fixed-width integer, or a Python change that assumes one, is caught.
VERY_LARGE = 2**64 + 1
TEXTS = ("", "a", "a b", "ö")
RANDOM_CHARACTERS = "abcxyzABC019 _-.,:;'\"\\\n\téöü€中😀"
MAX_RANDOM_LENGTH = 6
# How often a random `T | None` is None; None is also always among the boundary values.
RANDOM_NONE_SHARE = 0.1
# How many random draws in a row may repeat an input already chosen before the space is taken to be used up.
MAX_REPEATED_DRAWS = 1000
# Python's parser, or a walk of its tree, gives up on code nested more deeply than its recursion limit, and a change
# that passed the sealed tests may hold such code (issue #670).
NESTED_TOO_DEEPLY = "nested too deeply to be read"


@dataclass(frozen=True)
class Signature:
    """The types of a function's parameters, in order, and of its result."""

    parameters: tuple[ValueType, ...]
    result: ValueType


@dataclass(eq=False)
class OutsideScope(Exception):
    """A function is outside what can be proved in this version.

    `detail` names the parameter or the result, and its annotation, or says that one is not annotated.
    """

    detail: str


def type_of(annotation: str) -> ValueType:
    """Return the type an annotation's source text names: `int`, `bool`, `str`, `list[T]`, `tuple[T1, T2, ...]`, or
    `T | None`, `None | T` and `Optional[T]` of any of those (issue #537).

    Raises OutsideScope for any other annotation, `float`, `dict`, `tuple[T, ...]`, `typing.Optional[T]` written with
    its module, `T | None` of a `T | None`, a union of two types that are not None, and a class of the repo among them.
    """
    try:
        node = ast.parse(annotation.strip(), mode="eval").body
    except SyntaxError:
        raise OutsideScope(f"the annotation {annotation!r} is not Python") from None
    return _type_of_node(node, annotation)


def _type_of_node(node: ast.expr, annotation: str) -> ValueType:
    if isinstance(node, ast.Constant) and type(node.value) is str:
        return type_of(node.value)
    if isinstance(node, ast.Name) and node.id in Scalar.__members__.values():
        return Scalar(node.id)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        sides = [side for side in (node.left, node.right) if not _is_none(side)]
        if len(sides) == 1:
            return _optional_of(_type_of_node(sides[0], annotation), annotation)
    if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
        items = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
        if node.value.id == "list" and len(items) == 1:
            return ListOf(_type_of_node(items[0], annotation))
        if node.value.id == "tuple" and not any(isinstance(item, ast.Constant) and item.value is ... for item in items):
            return TupleOf(tuple(_type_of_node(item, annotation) for item in items))
        if node.value.id == "Optional" and len(items) == 1:
            return _optional_of(_type_of_node(items[0], annotation), annotation)
    raise OutsideScope(
        f"the annotation {annotation!r} is not int, bool, str, a list or tuple of those, or one of those or None"
    )


def _is_none(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and node.value is None


def _optional_of(item: ValueType, annotation: str) -> OptionalOf:
    if isinstance(item, OptionalOf):
        raise OutsideScope(
            f"the annotation {annotation!r} allows None twice, so None and its item could not be told apart"
        )
    return OptionalOf(item)


def signature_of(function_source: str) -> Signature:
    """Return the signature of the one function defined at the top of `function_source`, read from its annotations.

    Raises OutsideScope when a parameter or the result is not annotated, has a type `type_of` refuses, or is a
    `*args`, `**kwargs` or keyword-only parameter, or when the source does not define exactly one function.
    """
    try:
        module = ast.parse(function_source)
    except SyntaxError as error:
        raise OutsideScope(f"the source is not Python: {error}") from None
    except (RecursionError, MemoryError):
        raise OutsideScope(f"the source is {NESTED_TOO_DEEPLY}") from None
    defined = [node for node in module.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]
    if len(defined) != 1 or not isinstance(defined[0], ast.FunctionDef):
        raise OutsideScope("the source does not define exactly one function that is not async")
    function = defined[0]
    arguments = function.args
    if arguments.vararg or arguments.kwarg or arguments.kwonlyargs:
        raise OutsideScope(f"{function.name} has a *args, **kwargs or keyword-only parameter")
    parameters = []
    for parameter in [*arguments.posonlyargs, *arguments.args]:
        if parameter.annotation is None:
            raise OutsideScope(f"the parameter {parameter.arg} is not annotated")
        try:
            parameters.append(type_of(ast.unparse(parameter.annotation)))
        except OutsideScope as error:
            raise OutsideScope(f"the parameter {parameter.arg}: {error.detail}") from None
        except (RecursionError, MemoryError):
            raise OutsideScope(f"the parameter {parameter.arg}: the annotation is {NESTED_TOO_DEEPLY}") from None
    if function.returns is None:
        raise OutsideScope(f"the result of {function.name} is not annotated")
    try:
        result = type_of(ast.unparse(function.returns))
    except OutsideScope as error:
        raise OutsideScope(f"the result: {error.detail}") from None
    except (RecursionError, MemoryError):
        raise OutsideScope(f"the result: the annotation is {NESTED_TOO_DEEPLY}") from None
    return Signature(tuple(parameters), result)


def constants_of(function_source: str) -> tuple[int | str, ...]:
    """Return the int and str literals that appear in a function's source, each once, in the order they first appear.

    A negative number written in the code, such as `-1`, counts as its negative value.
    True and False are not ints here, and the function's docstring is not a constant.
    """
    tree = ast.parse(function_source)
    left_out: set[int] = set()
    found: list[tuple[tuple[int, int], int | str]] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Module)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and type(first.value.value) is str:
                left_out.add(id(first.value))
        if (
            isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub) and isinstance(node.operand, ast.Constant)
            and type(node.operand.value) is int
        ):
            left_out.add(id(node.operand))
            found.append(((node.lineno, node.col_offset), -node.operand.value))
        elif isinstance(node, ast.Constant) and type(node.value) in (int, str) and id(node) not in left_out:
            found.append(((node.lineno, node.col_offset), node.value))
    constants: dict[tuple[type, int | str], int | str] = {}
    for _, value in sorted(found, key=lambda item: item[0]):
        constants.setdefault((type(value), value), value)
    return tuple(constants.values())


def generate(parameters: Sequence[ValueType], constants: Sequence[int | str], count: int, seed: int) -> list[tuple]:
    """Return the argument tuples a comparison runs, one item per parameter, each tuple once.

    The boundary inputs are always all there, also when there are more of them than `count`:
    - for an int parameter 0, 1, -1, every int constant and each of them plus and minus one, and a very large positive
      and a very large negative value (beyond 2**64);
    - for every pair of int parameters, inputs where the two are equal and where they differ by one either way;
    - for a bool parameter both values;
    - for a str parameter the empty text, one character, a text with a space, a text with a character outside ASCII, and
      every str constant;
    - for a list or a tuple the empty one (for a list), one of one element, and one whose elements repeat, its
      elements drawn from the boundary values of their own type;
    - for a `T | None` None first, then every boundary value of T.
    Each boundary value of one parameter appears in some input with the other parameters at boundary values too.
    The rest, up to `count` inputs in all, are random, drawn with `random.Random(seed)`, so the same arguments give the
    same list.
    A list is a Python list and a tuple a Python tuple.

    When every combination of the parameters' boundary values fits in `count`, all of them are inputs; otherwise each
    parameter takes each of its boundary values with the others at their first one.
    """
    choices = [boundary_values(parameter, constants) for parameter in parameters]
    chosen: dict[str, tuple] = {}

    def add(arguments: tuple) -> None:
        chosen.setdefault(repr(arguments), copy.deepcopy(arguments))

    first = tuple(values[0] for values in choices)
    add(first)
    combinations = 1
    for values in choices:
        combinations *= len(values)
    if combinations <= count:
        for arguments in itertools.product(*choices):
            add(arguments)
    else:
        for position, values in enumerate(choices):
            for value in values:
                add((*first[:position], value, *first[position + 1:]))
    integers = [position for position, parameter in enumerate(parameters) if parameter is Scalar.Int]
    for one, other in itertools.combinations(integers, 2):
        for value in choices[one]:
            for gap in (0, 1, -1):
                arguments = list(first)
                arguments[one], arguments[other] = value, value + gap
                add(tuple(arguments))

    draw = random.Random(seed)
    repeated = 0
    while len(chosen) < count and repeated < MAX_REPEATED_DRAWS:
        before = len(chosen)
        add(tuple(_random_value(parameter, constants, draw) for parameter in parameters))
        repeated = repeated + 1 if len(chosen) == before else 0
    return list(chosen.values())


def boundary_values(value_type: ValueType, constants: Sequence[int | str]) -> list:
    """The boundary values of one type, each once, as `generate` lists them for a parameter of that type."""
    if value_type is Scalar.Int:
        values = [0, 1, -1]
        for constant in constants:
            if type(constant) is int:
                values += [constant, constant - 1, constant + 1]
        values += [VERY_LARGE, -VERY_LARGE]
    elif value_type is Scalar.Bool:
        values = [False, True]
    elif value_type is Scalar.Str:
        values = [*TEXTS, *(constant for constant in constants if type(constant) is str)]
    elif isinstance(value_type, ListOf):
        items = boundary_values(value_type.item, constants)
        values = [[], *([item] for item in items), *([item, item] for item in items)]
    elif isinstance(value_type, OptionalOf):
        values = [None, *boundary_values(value_type.item, constants)]
    else:
        item_values = [boundary_values(item, constants) for item in value_type.items]
        first = tuple(values[0] for values in item_values)
        values = [first]
        for position, options in enumerate(item_values):
            values += [(*first[:position], option, *first[position + 1:]) for option in options]
    unique: dict[str, object] = {}
    for value in values:
        unique.setdefault(repr(value), value)
    return list(unique.values())


def _random_value(value_type: ValueType, constants: Sequence[int | str], draw: random.Random) -> object:
    if value_type is Scalar.Int:
        near = [constant for constant in constants if type(constant) is int] or [0]
        return draw.choice((
            lambda: draw.randint(-10, 10),
            lambda: draw.randint(-1000, 1000),
            lambda: draw.randint(-(2**40), 2**40),
            lambda: draw.randint(-(2**70), 2**70),
            lambda: draw.choice(near) + draw.randint(-3, 3),
        ))()
    if value_type is Scalar.Bool:
        return draw.random() < 0.5
    if value_type is Scalar.Str:
        texts = [constant for constant in constants if type(constant) is str]
        if texts and draw.random() < 0.2:
            return draw.choice(texts)
        return "".join(draw.choice(RANDOM_CHARACTERS) for _ in range(draw.randint(0, MAX_RANDOM_LENGTH)))
    if isinstance(value_type, ListOf):
        return [_random_value(value_type.item, constants, draw) for _ in range(draw.randint(0, MAX_RANDOM_LENGTH))]
    if isinstance(value_type, OptionalOf):
        return None if draw.random() < RANDOM_NONE_SHARE else _random_value(value_type.item, constants, draw)
    return tuple(_random_value(item, constants, draw) for item in value_type.items)

