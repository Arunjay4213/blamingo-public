"""Proofs of exact rules about one function of a repo (`docs/DECISIONS.md`, decision 205).

A rule is proved in Lean about a translation of the function, and the translation is compared with the real function
on generated inputs. The level Proved is reached only when translating, stating, proving and comparing all pass.

What can be tried in this version: a rule about one pure function of a repo whose parameters and result are built from
int, bool, str, lists and tuples of those, and `T | None` of any of them (`inputs.signature_of`). Anything else is
not tried, and the attempt says so with `TranslationState.NotTried`.

How a file is put together. The model writes the definitions only; the auditor puts every file Lean checks or runs
together itself, so the file that is proved and the file that is run hold the same definitions:
- the model's `import` lines, then the auditor's;
- the rest of the model's text inside `namespace BlamingoTranslation`, so a `main` the model wrote is never run;
- the auditor's runner, whose `main` calls `BlamingoTranslation.<function>` (see below);
- for a proof, the statement and the proof under `open BlamingoTranslation`, with `autoImplicit` off, and a check that
  runs in Lean and fails the file unless `blamingo_rule` is a theorem whose type names `BlamingoTranslation.<function>`
  and which rests on no axiom outside STANDARD_AXIOMS (or `sorryAx`, which `check_lean` reports as LeftOpen).
The model's text, the statement and the proof may hold nothing of FORBIDDEN_IN_LEAN: nothing that makes the code that
runs differ from the definition that is proved, rests on an axiom, runs code while Lean checks the file, or changes
what a later statement means (an instance, a notation, a hypothesis added by `variable`, an option, an attribute).

The encoding of the comparison, which the auditor's runner follows:
- Standard input and output are UTF-8 text. Each input line is one argument tuple, in the order of the parameters, as
  the JSON array Python's `json.dumps(arguments, ensure_ascii=False)` writes: an int as a JSON integer of any size, a
  negative one with a leading `-`; a bool as `true` or `false`; a str as a JSON string, so the empty text is `""`, a
  space is itself, and a newline, a tab, a quote or a backslash is escaped, so no line ever holds a raw newline; a list
  or a tuple as a JSON array, nested as deep as its type, so `[[1, []], [2, [3]]]` is a list of pairs of an int and a
  list; None as `null`. A character outside ASCII is written as itself, and a reader also accepts the `\\uXXXX`
  escapes of JSON.
- For each input line, `main` prints one line, in the same order and in the same form: `{"returned": <value>}` with
  the result encoded as the arguments are, or `{"raised": "<name>"}` when the function refuses the input. The name is
  that of the first class in the method resolution order of what the real function raised that is a built-in
  exception, such as `ValueError` for a class of the repo derived from it. `main` ends when standard input ends.
  In Lean, Python's int is Int, bool Bool, str String, `list[T]` List T, `tuple[A, B]` A × B and `T | None`
  Option T, with None as `none`; a function that refuses inputs returns `Except String T`, with the exception's name
  as the error.
- Answers are compared as the JSON values they decode to: a tuple and a list of the same items are the same, and a bool
  equals only a bool and an int only an int, so `true` and `1` differ although Python's `True == 1` holds.

The real function is called twice on every input, in one subject, the second time in the reverse order. A function
that answers one input in two ways keeps state between calls, so it is not pure: the comparison is Impure.

The translation defines the function under its Python name. The statement is one theorem named `THEOREM`.

Every prompt starts with the line `blamingo-step: <PromptStep value>`, so a stand-in for the model can tell the steps
apart without reading the rest. prove_rule asks the model in this order: at most `attempts` Translate, one State
(when the translation is Translated), at most `attempts` Prove (when the statement is Accepted), and one Predicate
(when the level is not Proved). A later Translate is asked only when Lean refused the translation before, and its
prompt holds that text and Lean's output; a text the auditor refuses on its own reading, before Lean runs, is not
tried again (issue #544). No later Translate or Prove starts once the `deadline` given to prove_rule has passed. Every
prompt of the three Lean steps names the Lean version (`lean_release`) and says core Lean only, no Mathlib.
"""

import ast
import builtins
import copy
import importlib.util
import io
import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path, PurePosixPath

from blamingo_auditor import proxy, split_runner
from blamingo_auditor.inputs import (
    ListOf, OptionalOf, OutsideScope, Scalar, Signature, ValueType, boundary_values, constants_of, generate,
    signature_of,
)
from blamingo_auditor.lean_container import LEAN_VARIABLES, ContainedLean, LeanNotIsolated, contained_lean
from blamingo_auditor.questions import ModelCall
from blamingo_auditor.runner import copy_without_compiled, plain_environment
from blamingo_auditor.split_runner import DockerTransport, Transport
from blamingo_auditor.subject import Kind
from blamingo_auditor.workspacefiles import FileOutsideWorkspace, read_inside

THEOREM = "blamingo_rule"
DEFAULT_ATTEMPTS = 3
DEFAULT_INPUT_COUNT = 1000
DEFAULT_LEAN_TIMEOUT_S = 120.0
# Lean's own axioms, which every proof by `simp`, `omega` or `decide` may rest on. Any other axiom is a proof of
# nothing, the one `native_decide` adds, which trusts the compiler, among them.
STANDARD_AXIOMS = frozenset({"propext", "Classical.choice", "Quot.sound"})
PROMPT_STEP_PREFIX = "blamingo-step: "

SORRY_AXIOM = "sorryAx"
LEFT_OPEN_REPORT = re.compile(r"declaration uses [`']sorry[`']")
NAMESPACE = "BlamingoTranslation"
# Forbidden in the model's text, the statement and the proof. Matched on the text as written, comments and strings
# among it, so a translation that only mentions one of these is refused too: never a proof that should not be one.
FORBIDDEN_IN_LEAN = re.compile(
    # The code that runs differs from the definition that is proved, or the proof rests on a new axiom.
    r"(?<![\w.'])(?:axiom|implemented_by|extern|unsafe|"
    # Code that runs while Lean checks the file, and can read the file, start programs or end Lean.
    r"(?:\w+_)?(?:macro|syntax|elab|simproc)(?:_\w+)?|dsimproc|initialize|builtin_\w+|run_\w+|by_elab|register_\w+|"
    r"declare_\w+|debug\.\w+|"
    # What changes the meaning of a later statement: a hypothesis added to every theorem, an instance, a notation, an
    # option, or a name that reaches outside the auditor's namespace.
    r"variable|include|omit|instance|notation|infix|infixl|infixr|prefix|postfix|attribute|set_option|export|"
    r"namespace|section|local|scoped|unif_hint|_root_|" + NAMESPACE + r")(?![\w'!?])"
    # Attributes, `@[csimp]` and `@[init]` among them, and every command that starts with `#`, `#eval` among them.
    r"|@\[|#[A-Za-z_]"
)
# A proof is a term or a tactic block: it declares nothing and opens or ends nothing, so it cannot add a command
# after the theorem.
FORBIDDEN_IN_PROOF = re.compile(
    r"(?<![\w.'])(?:theorem|lemma|def|abbrev|example|opaque|structure|inductive|class|mutual|open|end)(?![\w'!?])"
)
DECLARATION = re.compile(
    r"(?<![\w.'])(theorem|lemma|def|abbrev|instance|example|opaque|structure|inductive|class|notation|infix|infixl|"
    r"infixr|prefix|postfix|attribute|namespace|section|variable|set_option|open|end|#[a-z_]+)(?![\w'])"
)
MAX_REPORTED = 10
# Every boundary value is an input, so a module-level table the function reads, such as a dict of 5,000 codes, would
# make tens of thousands of inputs, each run twice on the change's code.
MAX_MODULE_CONSTANTS = 100
# The Lean that checks and runs a model's text: a program run on this machine as the auditor's user, or one run only
# in containers, which raises LeanNotIsolated when a container cannot be started (`lean_container`).
LeanProgram = str | ContainedLean
SCALAR_READERS = {Scalar.Int: "getInt?", Scalar.Bool: "getBool?", Scalar.Str: "getStr?"}
AUDITOR_IMPORTS = ("import Lean.Data.Json", "import Lean.CoreM", "import Lean.Util.CollectAxioms")
RUNNER_PRELUDE = """\
class BlamingoOutcome (α : Type) (γ : Type) where
  answer : (α → Lean.Json) → γ → Lean.Json

instance {α : Type} : BlamingoOutcome α (Except String α) where
  answer encode outcome := match outcome with
    | .ok value => Lean.Json.mkObj [("returned", encode value)]
    | .error name => Lean.Json.mkObj [("raised", Lean.toJson name)]

instance {α : Type} : BlamingoOutcome α α where
  answer encode value := Lean.Json.mkObj [("returned", encode value)]

def blamingoList {α : Type} (item : Lean.Json → Except String α) (value : Lean.Json) : Except String (List α) := do
  (← value.getArr?).toList.mapM item
"""
RUNNER_MAIN = """\
partial def blamingoLoop (stdin stdout : IO.FS.Stream) : IO Unit := do
  let line ← stdin.getLine
  if line.isEmpty then return
  match blamingoAnswer line.trimAsciiEnd.toString with
  | .ok answer => stdout.putStrLn answer
  | .error problem => stdout.putStrLn s!"unreadable: {problem}"
  stdout.flush
  blamingoLoop stdin stdout

def main : IO Unit := do
  blamingoLoop (← IO.getStdin) (← IO.getStdout)
"""
PREDICATE_RUNNER = """\
import json, os, sys

report_to = sys.stdout
sys.stdout = sys.stderr


def finish(outcome, broken=(), detail=""):
    report_to.write(json.dumps({"outcome": outcome, "broken": list(broken), "detail": detail}) + "\\n")
    report_to.flush()
    os._exit(0)


data = json.loads(sys.stdin.read())
namespace = {"__name__": "blamingo_predicate"}
try:
    exec(compile(data["source"], "<predicate>", "exec"), namespace)
except BaseException as error:
    finish("PredicateUnusable", detail=f"The predicate is not Python that runs: {type(error).__name__}: {error}")
holds = namespace.get("holds")
if not callable(holds):
    finish("PredicateUnusable", detail="The predicate defines no function holds.")
broken = []
accepted = 0
for index, (arguments, answer) in enumerate(data["cases"]):
    try:
        result = holds(arguments, answer)
    except BaseException as error:
        finish("PredicateUnusable", detail=f"holds raised {type(error).__name__}: {error} on {arguments!r}")
    if type(result) is not bool:
        finish("PredicateUnusable", detail=f"holds returned a {type(result).__name__}, not a bool, on {arguments!r}")
    if result:
        accepted += 1
    else:
        broken.append(index)
rejected_altered = 0
for arguments, answer in data["altered"]:
    try:
        result = holds(arguments, answer)
    except BaseException:
        continue
    if result is True:
        accepted += 1
    elif result is False:
        rejected_altered += 1
if not accepted or not (broken or rejected_altered):
    finish("PredicateSaysNothing", detail=(
        f"holds returned True on {accepted} and False on {len(broken) + rejected_altered} of "
        f"{len(data['cases'])} answers of the function and {len(data['altered'])} answers altered on purpose, so it "
        "tells no answer from another."
    ))
finish("Broke" if broken else "Held", broken)
"""


class PromptStep(StrEnum):
    Translate = "translate"
    State = "state"
    Prove = "prove"
    Predicate = "predicate"


class Level(StrEnum):
    """How far a rule was checked.

    Proved: translate, state, find_proof and compare all passed.
    PropertyTested: not Proved, and the rule, as a Python predicate, held on the real function for every generated input.
    BehaviourTested: neither; the rule is covered by the sealed tests only.
    """

    Proved = "Proved"
    PropertyTested = "PropertyTested"
    BehaviourTested = "BehaviourTested"


class RuleKind(StrEnum):
    """Exact: Lean accepted a statement of the rule about the translated function. Behaviour: it did not, or no
    statement could be checked, so the rule goes to the sealed tests only."""

    Exact = "Exact"
    Behaviour = "Behaviour"


class LeanVerdict(StrEnum):
    """What Lean found in one file.

    Accepted: Lean exits with 0, nothing is left open, and the theorem rests on no axiom outside STANDARD_AXIOMS.
    Refused: Lean reports an error.
    LeftOpen: Lean accepts it with `sorry` (or another way of leaving a proof open) somewhere in it.
    UsesAxiom: the theorem rests on an axiom outside STANDARD_AXIOMS.
    CheckerMissing: the Lean program cannot be run.
    TimedOut: Lean was stopped at its time limit.
    """

    Accepted = "Accepted"
    Refused = "Refused"
    LeftOpen = "LeftOpen"
    UsesAxiom = "UsesAxiom"
    CheckerMissing = "CheckerMissing"
    TimedOut = "TimedOut"


@dataclass(frozen=True)
class LeanCheck:
    """A LeanVerdict and what Lean printed, for a person and for the next model call."""

    verdict: LeanVerdict
    output: str


class LeanMissing(Exception):
    """No Lean program was found: not at BLAMINGO_LEAN, not as `lean` on the PATH, and not at ~/.elan/bin/lean."""


@dataclass(frozen=True)
class RepoFunction:
    """One function of a repo: the repo's folder, the dotted name its module is imported by, its name in the module,
    and the folders the repo's modules are imported from, each relative to the repo's folder, in the order Python
    searches them (issue #459), such as `(".", "src", "server/src")`, where `server/src/blamingo_server/github.py` is
    `blamingo_server.github`. A root is used only when it is the repo's folder or a folder inside it once links are
    resolved."""

    workspace: Path
    module: str
    name: str
    import_roots: tuple[str, ...] = (".",)


@dataclass(frozen=True)
class Definition:
    """A def `read_function` read, and a name the code it read looks that def up by when it runs: the attribute
    `name` of the module `module`. `file` is the path of the def's module file in the workspace, and `line` the first
    line of its source, its first decorator's when it has one, as Python records it in the def's code."""

    module: str
    name: str
    file: str
    def_name: str
    line: int


@dataclass(frozen=True)
class FunctionSources:
    """The source of a function, and the sources of the functions of the same repo it calls, by name.
    `definitions` holds the function's own name first, then every name by which the code read reaches a callee.
    `boundary_constants` are the int and str constants the generated inputs take their boundary values from
    (`inputs.constants_of`, each once): the function's own first, then each callee's in the order of `callees`, then
    the first MAX_MODULE_CONSTANTS of those of every module-level constant of the repo the function or a callee reads
    by name (`LIMIT`, or `m.LIMIT` and `from m import LIMIT` for a module of the workspace), in the order
    `read_function` first meets them. A threshold in a
    helper or in such a constant is a boundary of the code as much as one in the function (review of 2026-12-12,
    A17)."""

    source: str
    callees: Mapping[str, str]
    definitions: tuple[Definition, ...]
    boundary_constants: tuple[int | str, ...]


class FunctionNotFound(LookupError):
    """The module is not in the repo, or defines no function of that name at its top level."""


class ModuleOutsideWorkspace(FunctionNotFound):
    """A module the function's reading needs, its own or one it imports, is a file that resolves outside the workspace
    once links and `..` are resolved, so it is not read (issue #464)."""


class TranslationState(StrEnum):
    """Translated: Lean accepts the file the comparison runs: the model's text, which defines the function, with the
    auditor's runner.
    Refused: Lean does not accept it, or the model's text holds anything of FORBIDDEN_IN_LEAN.
    NotTried: the function is outside what can be proved, by its signature or because it or a function it calls
    declares `global` or `nonlocal`; no model was asked.
    CheckerMissing: the Lean program cannot be run."""

    Translated = "Translated"
    Refused = "Refused"
    NotTried = "NotTried"
    CheckerMissing = "CheckerMissing"


@dataclass(frozen=True)
class StepTry:
    """One model call of `translate` or `state`: the text the model wrote, and what Lean printed about it or why the
    auditor refused it before Lean ran."""

    text: str
    detail: str


@dataclass(frozen=True)
class Translation:
    """The outcome of `translate`. `lean_source` is the file the model wrote last, empty when NotTried since no model
    was asked; `detail` is what Lean printed about it, or why the function was not tried; `function_name` is the
    Python name of the function the translation defines, which every file put together from it calls or states a
    theorem about. `tries` holds every model call in order, the last one being `lean_source` and `detail`."""

    state: TranslationState
    lean_source: str
    detail: str
    function_name: str
    tries: tuple[StepTry, ...] = ()


class StatementState(StrEnum):
    """Accepted: Lean accepts the translation with the statement and its proof left open, and the statement is one
    theorem named THEOREM that names the translated function, checked with `autoImplicit` off so a misspelt name is an
    error and not a new variable.
    Refused: anything else; the rule is then of the kind Behaviour.
    NotReached: the translation was not Translated, so nothing was stated.
    CheckerMissing: the Lean program cannot be run."""

    Accepted = "Accepted"
    Refused = "Refused"
    NotReached = "NotReached"
    CheckerMissing = "CheckerMissing"


@dataclass(frozen=True)
class Statement:
    """The outcome of `state`. `text` is the statement the model wrote last, without a proof; `detail` is what Lean
    printed about it. `tries` holds every model call in order, the last one being `text` and `detail`."""

    state: StatementState
    text: str
    detail: str
    tries: tuple[StepTry, ...] = ()

    @property
    def kind(self) -> RuleKind:
        """Exact when the state is Accepted, Behaviour otherwise."""
        return RuleKind.Exact if self.state is StatementState.Accepted else RuleKind.Behaviour


class SearchState(StrEnum):
    """Found: Lean accepted a proof (LeanVerdict Accepted). NoneFound: none of the attempts was accepted.
    NotReached: the statement was not Accepted, so no proof was asked for. CheckerMissing: Lean cannot be run."""

    Found = "Found"
    NoneFound = "NoneFound"
    NotReached = "NotReached"
    CheckerMissing = "CheckerMissing"


@dataclass(frozen=True)
class ProofSearch:
    """The outcome of `find_proof`.

    `lean_file` is the translation, the statement and the proof as Lean checked them: the accepted one when Found, the
    last one tried when NoneFound, and the translation with the statement left open when NotReached.
    `attempts_made` counts the model calls, `lean_outputs` holds what Lean printed for each attempt, in order, and
    `proofs` the proof the model wrote in each.
    """

    state: SearchState
    lean_file: str
    attempts_made: int
    lean_outputs: tuple[str, ...]
    proofs: tuple[str, ...] = ()


@dataclass(frozen=True)
class Returned:
    """The function returned this value, in the decoded form of the encoding: ints, bools, strs and lists."""

    value: object


@dataclass(frozen=True)
class Raised:
    """The function refused the input: `base` is the name of the nearest built-in exception class of what it raised."""

    base: str


@dataclass(frozen=True)
class Unencodable:
    """A value the real function returned that the encoding cannot hold, such as a float or an object of the change.

    It is the `value` of a Returned answer, and it is never the same as an answer of the translation.
    """

    type_name: str


Answer = Returned | Raised


@dataclass(frozen=True)
class Difference:
    """One input on which the two sides answered differently."""

    arguments: tuple
    real: Answer
    translation: Answer


class CompareState(StrEnum):
    """Same: both sides gave the same answer to every input. Differs: they did not.
    LeanSideFailed: the Lean side could not be run, or printed a line that is not an answer, or too few lines.
    LeanSideTimedOut: `lean --run` was stopped at its time limit, so whether the two answer alike is not known.
    RealSideFailed: the subject that runs the real function could not be started or broke the wire.
    Impure: the real function answered one input in two ways, so it keeps state between calls and is not a pure
    function; nothing about it is proved.
    NotReached: there was no translation to compare."""

    Same = "Same"
    Differs = "Differs"
    Impure = "Impure"
    LeanSideFailed = "LeanSideFailed"
    LeanSideTimedOut = "LeanSideTimedOut"
    RealSideFailed = "RealSideFailed"
    NotReached = "NotReached"


@dataclass(frozen=True)
class Comparison:
    """The outcome of `compare`. `differences` holds the first differing inputs, in the order they were run, and is
    empty unless the state is Differs. `detail` says why a side failed."""

    state: CompareState
    inputs_compared: int
    differences: tuple[Difference, ...]
    detail: str


class PropertyState(StrEnum):
    """What `check_property` found. A predicate says something when, over the answers of the real function and the
    answers altered on purpose together, it returned True for at least one and False for at least one; an altered
    answer on which `holds` raises or gives no bool counts as neither (review of 2026-12-12, A25).

    Held: the predicate held for every answer of the real function to the generated inputs, and says something.
    Broke: it did not hold for at least one answer of the real function, and says something. It is evidence, not
    proof, that the code breaks the rule, since the predicate is a model's reading of the rule's sentence.
    PredicateSaysNothing: it does not say something, such as a predicate that always returns True, or always False.
    OutsideEncoding: it held on every answer it was given and says something, and at least one answer of the real
    function is a value the encoding cannot hold (Unencodable), so the predicate was not asked about it.
    PredicateUnusable: the model's reply is not Python that defines `holds`, or `holds` raised or did not return a bool
    on an answer of the real function.
    RealSideFailed: the real function could not be run. NotReached: the level was Proved, so nothing was asked."""

    Held = "Held"
    Broke = "Broke"
    PredicateSaysNothing = "PredicateSaysNothing"
    OutsideEncoding = "OutsideEncoding"
    PredicateUnusable = "PredicateUnusable"
    RealSideFailed = "RealSideFailed"
    NotReached = "NotReached"


REPORTED_BY_THE_PREDICATE = frozenset({
    PropertyState.Held, PropertyState.Broke, PropertyState.PredicateSaysNothing, PropertyState.PredicateUnusable,
})
# The answers altered on purpose that a predicate is given at most, so a slow one still ends within its time limit.
MAX_ALTERED_ANSWERS = 20_000
# What an altered answer raises when the real function returned, or raised something else.
ALTERED_RAISE = "ValueError"


@dataclass(frozen=True)
class Broken:
    """An input on which the predicate did not hold, and what the real function answered."""

    arguments: tuple
    answer: Answer


@dataclass(frozen=True)
class PropertyCheck:
    """The outcome of `check_property`. `predicate` is the Python source the model wrote; `broken` holds the first
    inputs on which it did not hold when the state is Broke, the first inputs whose answer is outside the encoding when
    it is OutsideEncoding, and is empty otherwise."""

    state: PropertyState
    predicate: str
    inputs_checked: int
    broken: tuple[Broken, ...]
    detail: str


class StrengthState(StrEnum):
    """Whether a proof says something of its function, measured by altering the translation (`measure_strength`).

    SaysSomething: the proof was refused on at least one counted alteration.
    SaysNothing: it was accepted on every counted alteration, and at least one was counted.
    NotMeasured: no alteration was counted, so nothing is known either way.
    TimedOut: the proof was refused on no counted alteration, and a Lean run on at least one alteration was stopped at
    its time limit, so nothing is known either way: that alteration might have counted and been refused.
    NotReached: no proof was found, or the comparison was not Same, so nothing was altered.
    """

    SaysSomething = "SaysSomething"
    SaysNothing = "SaysNothing"
    NotMeasured = "NotMeasured"
    TimedOut = "TimedOut"
    NotReached = "NotReached"


class StrengthOrigin(StrEnum):
    """Measured: the outcome of `measure_strength`, or NotReached from `prove_rule`. StoredBeforeThisCheck: an entry of
    `proofs.json` or a proof record of a certificate written by version 0.2, which had no such step; its state is
    NotMeasured and every count is 0."""

    Measured = "Measured"
    StoredBeforeThisCheck = "StoredBeforeThisCheck"


@dataclass(frozen=True)
class Strength:
    """The outcome of altering the translation and running the same proof on each counted alteration.

    `counted` is the alterations that counted: Lean accepts them as definitions, and the altered function answers
    differently from the real function on at least one generated input.
    `refused` is how many of those the proof was refused on.
    `dropped` is the alterations that were tried and did not count, and the edits the statement reaches, which are
    never tried and do not use up the limit.
    `not_tried` is the alterations left over when the limit was reached.
    So `counted + dropped + not_tried` is every alteration, and every count is 0 when the state is NotReached.
    """

    state: StrengthState
    refused: int
    counted: int
    dropped: int
    not_tried: int
    origin: StrengthOrigin


STORED_BEFORE_THIS_CHECK = Strength(StrengthState.NotMeasured, 0, 0, 0, 0, StrengthOrigin.StoredBeforeThisCheck)
STRENGTH_NOT_REACHED = Strength(StrengthState.NotReached, 0, 0, 0, 0, StrengthOrigin.Measured)
DEFAULT_MAX_ALTERATIONS = 40


@dataclass(frozen=True)
class ProofAttempt:
    """One attempt to prove one rule about one function, with the outcome of every step.

    `lean_file` is the search's `lean_file`, or the translation's source when nothing was stated, and empty when the
    function was not tried. The steps' states keep "no proof found" (SearchState.NoneFound), "the translation differs
    from the code" (CompareState.Differs) and "not tried" (TranslationState.NotTried) apart.
    `strength` is the outcome of `measure_strength` when a proof was found and the comparison was Same, and
    STRENGTH_NOT_REACHED otherwise.
    """

    function: RepoFunction
    rule: str
    kind: RuleKind
    level: Level
    translation: Translation
    statement: Statement
    search: ProofSearch
    comparison: Comparison
    property_check: PropertyCheck
    lean_file: str
    strength: Strength


def find_lean() -> str:
    """Return the Lean program to run: the environment variable BLAMINGO_LEAN when it is set, else `lean` on the PATH,
    else ~/.elan/bin/lean. Raises LeanMissing when none of them is a program that can be run."""
    for candidate in (os.environ.get("BLAMINGO_LEAN"), "lean", str(Path.home() / ".elan" / "bin" / "lean")):
        program = shutil.which(candidate) if candidate else None
        if program is not None:
            return program
    raise LeanMissing(
        "No Lean program at $BLAMINGO_LEAN, as lean on the PATH, or at ~/.elan/bin/lean. Install it with: curl -sSf "
        "https://raw.githubusercontent.com/leanprover/elan/master/elan-init.sh | sh -s -- -y --default-toolchain "
        "leanprover/lean4:v4.36.0"
    )


def lean_for(transport: Transport, program: str, version: str, lean_image: str | None) -> LeanProgram:
    """The Lean of `find_lean`, whose `lean_version` is `version`, for text of a model that is proved beside code
    started through `transport`: under `docker_transport`, which keeps the change's code from the host and so must keep
    the model's text from it too (issue #636), only in containers of `lean_image`, never of the transport's image,
    whose files the base's lock files chose (review A19); otherwise `program` itself.
    Raises LeanNotIsolated when `lean_image` is None or Lean cannot run in a container of it."""
    if isinstance(transport, DockerTransport):
        if lean_image is None:
            raise LeanNotIsolated("no image for Lean was named (--lean-image)")
        return contained_lean(program, version, lean_image, _lean_environment())
    return program


def lean_version(lean: LeanProgram) -> str:
    """Return the first line `lean --version` prints on this machine, such as `Lean (version 4.36.0, ...)`.

    Raises LeanMissing when the program cannot be run.
    """
    try:
        finished = subprocess.run(
            [str(lean), "--version"], stdin=subprocess.DEVNULL, env=_lean_environment(), capture_output=True, text=True,
            errors="replace", timeout=DEFAULT_LEAN_TIMEOUT_S,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise LeanMissing(f"{lean} --version could not be run: {error}") from None
    lines = finished.stdout.splitlines()
    if finished.returncode != 0 or not lines:
        raise LeanMissing(f"{lean} --version exited with {finished.returncode} and printed no version")
    return lines[0].strip()


def lean_release(lean: LeanProgram) -> str:
    """The Lean the prompts name, such as `Lean 4.36.0`, read from `lean_version`, or its whole line when it names no
    version number. A model taught on an earlier Lean writes functions this one no longer has, such as `String.trim`
    (issue #544). Raises LeanMissing when the program cannot be run."""
    line = lean_version(lean)
    number = re.search(r"version ([0-9][^,\s)]*)", line)
    return f"Lean {number.group(1)}" if number else line


def _lean_named(release: str) -> str:
    return f"The checker is {release}, core only, no Mathlib: use only what that version of core Lean has."


def check_lean(
    text: str, lean: LeanProgram, theorem: str = THEOREM, timeout_s: float = DEFAULT_LEAN_TIMEOUT_S,
) -> LeanCheck:
    """Run Lean on `text`, written to a file of its own, and say what it found about `theorem`.

    The axioms are read by adding `#print axioms <theorem>` at the end of the file.
    Accepted only when Lean exits with 0, its output reports nothing left open, and the theorem rests on no axiom
    outside STANDARD_AXIOMS.
    """
    # Printed just before the axioms, so a file that prints a report of its own, or stops before the end, is not read
    # as Lean's report about the theorem.
    marker = f"blamingo-axioms-{secrets.token_hex(16)}"
    checked = f'{text}\n\n#eval IO.println "{marker}"\n#print axioms {theorem}\n'
    try:
        finished = _run_lean(checked, lean, timeout_s)
    except subprocess.TimeoutExpired:
        return LeanCheck(LeanVerdict.TimedOut, f"Lean was stopped after {timeout_s} seconds.")
    except OSError as error:
        return LeanCheck(LeanVerdict.CheckerMissing, f"{lean} could not be run: {error}")
    output = finished.stdout + finished.stderr
    if finished.returncode != 0:
        return LeanCheck(LeanVerdict.Refused, output)
    report = output.rpartition(marker)[2]
    name = re.escape(theorem)
    depends = re.search(rf"'{name}' depends on axioms: \[([^\]]*)\]", report)
    if depends is None and re.search(rf"'{name}' does not depend on any axioms", report) is None:
        return LeanCheck(LeanVerdict.Refused, output + f"\nLean reported no axioms of {theorem}.")
    axioms = {axiom.strip() for axiom in depends.group(1).split(",")} if depends else set()
    if SORRY_AXIOM in axioms or LEFT_OPEN_REPORT.search(output):
        return LeanCheck(LeanVerdict.LeftOpen, output)
    if axioms - STANDARD_AXIOMS:
        return LeanCheck(LeanVerdict.UsesAxiom, output)
    return LeanCheck(LeanVerdict.Accepted, output)


def read_function(function: RepoFunction) -> FunctionSources:
    """Return the source of the function, as it is written in its module's file, and the sources of the top-level
    functions of the repo it calls, and of those they call in turn.

    A function it calls is one of its own module named in it, or one of another module of the workspace that it names
    through an import: `from m import f`, `from . import f` or `import m` with `m.f`. A function of its own module is
    keyed by its name, one of another module by `module.name`. A module that is not in the workspace, such as one of
    the standard library, is not followed.
    Every module, the function's own and those it imports, is read by its dotted name from the first of the
    function's import roots that holds it, as `a/b.py` or `a/b/__init__.py` under that root for `a.b`.
    Raises FunctionNotFound when the module's file is not in the workspace or defines no such function, and its kind
    ModuleOutsideWorkspace, with nothing of the file read, when the file of any module it reads, its own or one it
    imports, resolves outside the workspace once links and `..` are resolved.
    """
    modules: dict[str, _Module | None] = {}
    roots = _roots_read(function.workspace, function.import_roots)

    def module_of(name: str) -> "_Module | None":
        if name not in modules:
            try:
                modules[name] = _read_module(function.workspace, roots, name)
            except FileOutsideWorkspace as outside:
                raise ModuleOutsideWorkspace(
                    f"The module {name}, which reading {function.module}.{function.name} needs, is the file "
                    f"{outside.path.relative_to(function.workspace).as_posix()}, which resolves outside the workspace "
                    f"{function.workspace}, so it is not read."
                ) from None
        return modules[name]

    home = module_of(function.module)
    if home is None:
        raise FunctionNotFound(f"The module {function.module} is not in {function.workspace}, or is not Python.")
    if function.name not in home.functions:
        raise FunctionNotFound(f"The module {function.module} defines no function {function.name} at its top level.")
    callees: dict[str, str] = {}
    constants_read: dict[tuple[str, str], str] = {}
    definitions = {(function.module, function.name): home.definition(function.module, function.name, function.name)}
    waiting = [(function.module, function.name)]
    seen = {(function.module, function.name)}
    while waiting:
        module_name, name = waiting.pop()
        module = module_of(module_name)
        for used in ast.walk(module.functions[name]):
            target = None
            if isinstance(used, ast.Name) and isinstance(used.ctx, ast.Load):
                looked_up = (module_name, used.id)
                if used.id in module.functions or used.id in module.constants:
                    target = (module_name, used.id)
                elif used.id in module.imported_names:
                    target = module.imported_names[used.id]
            elif (
                isinstance(used, ast.Attribute) and isinstance(used.value, ast.Name)
                and used.value.id in module.imported_modules
            ):
                target = (module.imported_modules[used.value.id], used.attr)
                looked_up = target
            if target is None:
                continue
            found = module_of(target[0])
            if found is not None and target[1] in found.constants and target[1] not in found.functions:
                constants_read.setdefault(target, found.constants[target[1]])
                continue
            if found is None or target[1] not in found.functions:
                continue
            definitions.setdefault(looked_up, found.definition(*looked_up, target[1]))
            if target in seen:
                continue
            seen.add(target)
            key = target[1] if target[0] == function.module else f"{target[0]}.{target[1]}"
            callees[key] = found.source_of(target[1])
            waiting.append(target)
    source, callees = home.source_of(function.name), dict(sorted(callees.items()))
    boundary_constants: dict[tuple[type, int | str], int | str] = {}
    for text in (source, *callees.values()):
        for constant in constants_of(text):
            boundary_constants.setdefault((type(constant), constant), constant)
    from_modules = [constant for text in constants_read.values() for constant in constants_of(text)]
    for constant in from_modules[:MAX_MODULE_CONSTANTS]:
        boundary_constants.setdefault((type(constant), constant), constant)
    return FunctionSources(source, callees, tuple(definitions.values()), tuple(boundary_constants.values()))


@dataclass(frozen=True)
class _Module:
    """A module of the workspace: its file in the workspace, its lines, its top-level functions, what its imports
    name, and each name a top-level assignment binds with the assignments' text, such as `LIMIT = 7919`."""

    file: str
    lines: list[str]
    functions: dict[str, ast.FunctionDef | ast.AsyncFunctionDef]
    imported_names: dict[str, tuple[str, str]]
    imported_modules: dict[str, str]
    constants: dict[str, str]

    def first_line(self, name: str) -> int:
        node = self.functions[name]
        return min([node.lineno, *(decorator.lineno for decorator in node.decorator_list)])

    def source_of(self, name: str) -> str:
        return "".join(self.lines[self.first_line(name) - 1:self.functions[name].end_lineno])

    def definition(self, module: str, name: str, def_name: str) -> Definition:
        return Definition(module, name, self.file, def_name, self.first_line(def_name))


def module_name(workspace: Path, path: str, import_roots: Sequence[str]) -> str | None:
    """The dotted name `read_function` reads the module file `path`, relative to the workspace, by: its path below
    the deepest of the import roots read that holds it, without `.py` and without a last part `__init__`. None when no
    such root holds it or a part of the name is not an identifier."""
    parts = PurePosixPath(path).with_suffix("").parts
    holding = [
        root.parts for root in (folder.relative_to(workspace) for folder in _roots_read(workspace, import_roots))
        if parts[:len(root.parts)] == root.parts and len(parts) > len(root.parts)
    ]
    if not holding:
        return None
    names = list(parts[len(max(holding, key=len)):])
    if names[-1] == "__init__":
        names.pop()
    if not names or not all(name.isidentifier() for name in names):
        return None
    return ".".join(names)


def _roots_read(workspace: Path, import_roots: Sequence[str]) -> list[Path]:
    """The folders of the import roots that are the workspace or a folder inside it once links are resolved, in
    order, each as the workspace joined with the root, so a file read under it keeps its path in the workspace."""
    top = workspace.resolve()
    folders = []
    for root in import_roots:
        folder = workspace / root
        try:
            resolved = folder.resolve()
            inside = resolved == top or (resolved.is_relative_to(top) and resolved.is_dir())
        except (OSError, RuntimeError):
            continue
        if inside and folder not in folders:
            folders.append(folder)
    return folders


def _subject_import_paths(import_roots: Sequence[str]) -> tuple[str, ...]:
    """The import roots below the top of the workspace, as a subject takes them; the top is on its path already."""
    paths = []
    for root in import_roots:
        try:
            paths.append(split_runner.check_import_path(root))
        except split_runner.ImportPathRefused:
            continue
    return tuple(paths)


def _read_module(workspace: Path, roots: Sequence[Path], dotted: str) -> _Module | None:
    """The module, None when no root holds it or it is not Python. Raises FileOutsideWorkspace for a file that
    resolves outside the workspace."""
    relative = Path(*dotted.split("."))
    candidates = [
        candidate for root in roots for candidate in (root / relative.with_suffix(".py"), root / relative / "__init__.py")
    ]
    try:
        # is_file raises for a folder that cannot be read, which a change under --runner local can make of its copy.
        module_file = next((candidate for candidate in candidates if candidate.is_file()), None)
        if module_file is None:
            return None
        # As Python reads a module: in the encoding its first lines declare, UTF-8 when they declare none.
        text = importlib.util.decode_source(read_inside(workspace, module_file))
        tree = ast.parse(text)
    except (OSError, SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    package = dotted if module_file.name == "__init__.py" else dotted.rpartition(".")[0]
    imported_names: dict[str, tuple[str, str]] = {}
    imported_modules: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            base = package.split(".") if package else []
            if node.level > 1:
                base = base[:len(base) - (node.level - 1)]
            source = node.module if not node.level else ".".join([*base, node.module] if node.module else base)
            for alias in node.names:
                if source:
                    imported_names[alias.asname or alias.name] = (source, alias.name)
                    imported_modules[alias.asname or alias.name] = f"{source}.{alias.name}"
                else:
                    imported_modules[alias.asname or alias.name] = alias.name
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    imported_modules[alias.asname] = alias.name
                else:
                    top = alias.name.partition(".")[0]
                    imported_modules[top] = top
    functions = {node.name: node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    constants: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        else:
            continue
        for target in targets:
            if isinstance(target, ast.Name):
                # An assignment, not a bare expression, so `constants_of` never reads a str value as a docstring.
                assigned = f"{target.id} = {ast.unparse(value)}\n"
                constants[target.id] = constants.get(target.id, "") + assigned
    return _Module(
        # Split at "\n" only, the one line break left after decoding, as the parser numbers lines: `str.splitlines`
        # also splits at U+2028 and form feeds, so a comment holding one would shift the lines `source_of` reads.
        module_file.relative_to(workspace).as_posix(), io.StringIO(text).readlines(), functions, imported_names,
        imported_modules, constants,
    )


def translate(
    model: ModelCall, function_source: str, callee_sources: Mapping[str, str], lean: LeanProgram,
    timeout_s: float = DEFAULT_LEAN_TIMEOUT_S, attempts: int = DEFAULT_ATTEMPTS, deadline: float | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> Translation:
    """Ask the model for a Lean file that defines the function and the functions it calls, then check with Lean the
    file the comparison runs: the model's text put together with the auditor's runner and its `main`.

    The prompt holds the function's source, the callees' sources and the Lean version (`lean_release`).
    Each try is Translated when the model's text holds nothing of FORBIDDEN_IN_LEAN, defines the function, and Lean
    accepts the file with nothing left open; Refused otherwise, with what Lean printed or what the text holds.
    The model is asked at most `attempts` times: again only when Lean refused or stopped on the try before, with that
    try's text and Lean's output in the prompt, and never once `clock()` has reached `deadline` (None for none). A text
    refused before Lean runs, for what it holds or for defining no such function, ends the step at once.
    NotTried, with no model call, when `inputs.signature_of` refuses the function. CheckerMissing, with no model call,
    when `lean --version` cannot be run, and after a call when Lean cannot be run on the file.
    """
    name = next(node.name for node in ast.parse(function_source).body if isinstance(node, ast.FunctionDef))
    try:
        signature = signature_of(function_source)
    except OutsideScope as outside:
        return Translation(TranslationState.NotTried, "", outside.detail, name)
    try:
        release = lean_release(lean)
    except LeanMissing as missing:
        return Translation(TranslationState.CheckerMissing, "", str(missing), name)
    callees = "".join(f"\n```python\n{source}```\n" for source in callee_sources.values()) or "\nNone.\n"
    tries: list[StepTry] = []
    while True:
        earlier = (
            f"Your last translation was:\n```lean\n{tries[-1].text}\n```\nLean refused it and said:\n"
            f"{tries[-1].detail}\nWrite the whole translation again.",
        ) if tries else ()
        reply = _unfenced(model(_prompt(
            PromptStep.Translate,
            "Translate this Python function into one Lean 4 file, core Lean only, no Mathlib. Define "
            f"`{name}`, and each function of the repo it calls, under its Python name, as total functions about which "
            "theorems can be proved. Python's int is Int, bool is Bool, str is String, `list[T]` is `List T` and "
            "`tuple[A, B]` is `A × B`, and `T | None` or `Optional[T]` is `Option T`, with None as `none`. Where the "
            "Python function raises an exception, return `Except String _` with the "
            "name of the nearest built-in exception class as the error. Write definitions only: no `main` is needed, "
            "and no command, attribute, instance, notation, `variable`, `namespace`, `section`, `set_option`, `axiom`, "
            "`implemented_by`, `extern`, `unsafe` or `sorry`.\nReply with the Lean file only.",
            _lean_named(release),
            f"The function:\n```python\n{function_source}```",
            f"The functions it calls:{callees}",
            *earlier,
        )))
        held = _forbidden(reply, FORBIDDEN_IN_LEAN)
        if held:
            refusal = f"The translation holds {held}."
        elif not re.search(rf"(?m)^\s*(?:(?:private|protected|noncomputable|partial)\s+)*def\s+«?{re.escape(name)}»?(?![\w'!?])", reply):
            refusal = f"The translation defines no `{name}`."
        else:
            refusal = ""
        if refusal:
            tries.append(StepTry(reply, refusal))
            return Translation(TranslationState.Refused, reply, refusal, name, tuple(tries))
        try:
            finished = _run_lean(_run_file(Translation(TranslationState.Translated, reply, "", name), signature), lean,
                                 timeout_s)
        except subprocess.TimeoutExpired:
            outcome, output = TranslationState.Refused, f"Lean was stopped after {timeout_s} seconds."
        except OSError as error:
            outcome, output = TranslationState.CheckerMissing, f"{lean} could not be run: {error}"
        else:
            output = finished.stdout + finished.stderr
            refused = finished.returncode != 0 or LEFT_OPEN_REPORT.search(output)
            outcome = TranslationState.Refused if refused else TranslationState.Translated
        tries.append(StepTry(reply, output))
        out_of_time = deadline is not None and clock() >= deadline
        if outcome is not TranslationState.Refused or len(tries) >= attempts or out_of_time:
            return Translation(outcome, reply, output, name, tuple(tries))


def state(
    model: ModelCall, rule: str, translation: Translation, lean: LeanProgram,
    timeout_s: float = DEFAULT_LEAN_TIMEOUT_S,
) -> Statement:
    """Ask the model, once, for a Lean theorem statement of the rule about the translated function, and check its form.

    One try only: the frozen test `test_a_rule_lean_cannot_state_about_the_function_is_of_the_kind_behaviour` of
    `tests/test_prove.py` prepares one reply for a statement Lean refuses (issue #544).
    The statement is checked by running Lean on the proof file (see the module's docstring) with the proof
    `by sorry`. `autoImplicit` is off: Lean's default is on, under which a misspelt name such as `limt` is a new
    variable and the statement says nothing about the function.
    Accepted when the statement is one theorem named THEOREM without a proof and holds nothing of FORBIDDEN_IN_LEAN,
    and Lean reports only that the proof is left open, which includes the check in Lean that the theorem's type names
    the translated function; Refused otherwise. `tries` holds the one try.
    NotReached, with no model call, when the translation is not Translated. CheckerMissing, with no model call, when
    `lean --version` cannot be run, and after the call when Lean cannot be run on the file.
    """
    if translation.state is not TranslationState.Translated:
        return Statement(StatementState.NotReached, "", f"The translation is {translation.state}.")
    try:
        release = lean_release(lean)
    except LeanMissing as missing:
        return Statement(StatementState.CheckerMissing, "", str(missing))
    text = _unfenced(model(_prompt(
        PromptStep.State,
        f"Write the rule below as one Lean 4 theorem statement named `{THEOREM}` about the functions the Lean file "
        "defines, without `:=` and without a proof. Every name in it must be bound: `autoImplicit` is off. Reply with "
        "the statement only.",
        _lean_named(release),
        f"The rule: {rule}",
        f"The Lean file:\n```lean\n{translation.lean_source}\n```",
    )))
    declarations = DECLARATION.findall(text)
    held = _forbidden(text, FORBIDDEN_IN_LEAN)
    if not re.match(rf"\s*theorem\s+{THEOREM}(?![\w'!?])", text) or len(declarations) != 1 or ":=" in text:
        refusal = f"The statement is not one theorem named {THEOREM} without a proof."
        return Statement(StatementState.Refused, text, refusal, (StepTry(text, refusal),))
    if held:
        refusal = f"The statement holds {held}."
        return Statement(StatementState.Refused, text, refusal, (StepTry(text, refusal),))
    checked = check_lean(_proof_file(translation, text, "by sorry"), lean, THEOREM, timeout_s)
    tries = (StepTry(text, checked.output),)
    if checked.verdict is LeanVerdict.CheckerMissing:
        return Statement(StatementState.CheckerMissing, text, checked.output, tries)
    if checked.verdict is not LeanVerdict.LeftOpen:
        return Statement(StatementState.Refused, text, checked.output, tries)
    return Statement(StatementState.Accepted, text, checked.output, tries)


def find_proof(
    model: ModelCall, translation: Translation, statement: Statement, attempts: int, lean: LeanProgram,
    timeout_s: float = DEFAULT_LEAN_TIMEOUT_S, deadline: float | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> ProofSearch:
    """Ask the model for a proof of the statement, at most `attempts` times, and return the first one Lean accepts.

    Each reply is the text that follows `:=` in the theorem. A reply that holds anything of FORBIDDEN_IN_LEAN or
    FORBIDDEN_IN_PROOF is not given to Lean. The others are checked with `check_lean` on the proof file (see the
    module's docstring); only LeanVerdict Accepted is a proof, so a proof left open or one that rests on another
    axiom is not.
    Each failed attempt's Lean output is in the prompt of the next call, and no attempt after the first starts once
    `clock()` has reached `deadline`. The prompt names the Lean version (`lean_release`).
    NoneFound when no attempt was accepted; NotReached, with no model call, when the statement is not Accepted;
    CheckerMissing, with no model call, when `lean --version` cannot be run.
    """
    if statement.state is not StatementState.Accepted:
        left_open = _proof_file(translation, statement.text, "by sorry") if statement.text else translation.lean_source
        return ProofSearch(SearchState.NotReached, left_open, 0, ())
    try:
        release = lean_release(lean)
    except LeanMissing:
        return ProofSearch(SearchState.CheckerMissing, _proof_file(translation, statement.text, "by sorry"), 0, ())
    outputs: list[str] = []
    proofs: list[str] = []
    lean_file = ""
    for _ in range(attempts):
        if outputs and deadline is not None and clock() >= deadline:
            break
        earlier = (
            f"The last attempt was:\n```lean\n{lean_file}\n```\nLean said:\n{outputs[-1]}" if outputs
            else "This is the first attempt."
        )
        proof = _unfenced(model(_prompt(
            PromptStep.Prove,
            f"Prove the theorem `{THEOREM}` about the Lean file below. Reply with the text that follows `:=` only, "
            "such as `by ...`. It may rest on Lean's own axioms only: no `sorry`, no `native_decide`, no new axiom, "
            "no `set_option`, no declaration and no command.",
            _lean_named(release),
            f"The Lean file:\n```lean\n{translation.lean_source}\n```",
            f"The theorem:\n```lean\n{statement.text}\n```",
            earlier,
        ))).removeprefix(":=").strip()
        proofs.append(proof)
        lean_file = _proof_file(translation, statement.text, proof)
        held = ", ".join(part for part in (_forbidden(proof, FORBIDDEN_IN_LEAN), _forbidden(proof, FORBIDDEN_IN_PROOF)) if part)
        if held:
            outputs.append(f"The proof was not given to Lean: it holds {held}.")
            continue
        checked = check_lean(lean_file, lean, THEOREM, timeout_s)
        outputs.append(checked.output)
        if checked.verdict is LeanVerdict.Accepted:
            return ProofSearch(SearchState.Found, lean_file, len(outputs), tuple(outputs), tuple(proofs))
        if checked.verdict is LeanVerdict.CheckerMissing:
            return ProofSearch(SearchState.CheckerMissing, lean_file, len(outputs), tuple(outputs), tuple(proofs))
    return ProofSearch(SearchState.NoneFound, lean_file, len(outputs), tuple(outputs), tuple(proofs))


def compare(
    lean_file: str, function: RepoFunction, inputs: Sequence[tuple], transport: Transport, lean: LeanProgram,
    timeout_s: float = DEFAULT_LEAN_TIMEOUT_S,
) -> Comparison:
    """Run the translation and the real function on every input and say whether they answered alike.

    `lean_file` is the model's translation. The Lean side is `lean --run` on it put together with the auditor's runner
    (see the module's docstring), whose `main` calls the translated function itself, given the inputs on standard
    input in the encoding of this module; a `main` the model wrote is never run. A translation that holds anything of
    FORBIDDEN_IN_LEAN is not run, and the Lean side failed.
    The real function is code of the change, so it never runs in the auditor's own process: it runs in a subject process
    started through `transport` on a copy of the workspace, over the wire of `subject.py`, twice on every input.
    Impure when it answered one input in two ways, with those inputs and both answers in `detail`; the Lean side is
    then not run.
    An exception the real function raises is an answer too, Raised with the name of its nearest built-in base, so the
    translation must refuse the same inputs.
    """
    translation = Translation(TranslationState.Translated, lean_file, "", function.name)
    held = _forbidden(lean_file, FORBIDDEN_IN_LEAN)
    if held:
        return Comparison(CompareState.LeanSideFailed, 0, (), f"The translation holds {held}, so it is not run.")
    try:
        sources = read_function(function)
        signature = signature_of(sources.source)
    except (OutsideScope, FunctionNotFound) as error:
        return Comparison(CompareState.LeanSideFailed, 0, (), f"No runner can be written for {function.name}: {error}")
    try:
        first, second = _real_answers(function, sources.definitions, inputs, transport, timeout_s)
    except _RealSideBroke as broke:
        return Comparison(CompareState.RealSideFailed, 0, (), broke.detail)
    twice = [
        f"{arguments!r}: first {one}, then {other}"
        for arguments, one, other in zip(inputs, first, second) if not _same(one, other)
    ]
    if twice:
        return Comparison(
            CompareState.Impure, 0, (),
            f"{function.module}.{function.name} answered {len(twice)} inputs in two ways, so it is not a pure function:\n"
            + "\n".join(twice[:MAX_REPORTED]),
        )
    encoded = "".join(json.dumps(list(arguments), ensure_ascii=False) + "\n" for arguments in inputs)
    try:
        finished = _run_lean(_run_file(translation, signature), lean, timeout_s, run_with_input=encoded)
    except subprocess.TimeoutExpired:
        return Comparison(CompareState.LeanSideTimedOut, 0, (), f"lean --run was stopped after {timeout_s} seconds.")
    except OSError as error:
        return Comparison(CompareState.LeanSideFailed, 0, (), f"{lean} could not be run: {error}")
    if finished.returncode != 0:
        return Comparison(
            CompareState.LeanSideFailed, 0, (), f"lean --run exited with {finished.returncode}:\n{finished.stdout}{finished.stderr}"
        )
    printed = finished.stdout.split("\n")
    if printed and printed[-1] == "":
        printed.pop()
    # Lean prints its messages about the file, warnings among them, before `main` runs, so the answers are the last lines.
    if len(printed) < len(inputs):
        return Comparison(
            CompareState.LeanSideFailed, 0, (), f"lean --run printed {len(printed)} lines for {len(inputs)} inputs."
        )
    answers = printed[len(printed) - len(inputs):]
    differences = []
    for arguments, real_answer, line in zip(inputs, first, answers):
        try:
            translated = _answer_of_line(line)
        except ValueError:
            return Comparison(CompareState.LeanSideFailed, 0, (), f"lean --run printed a line that is not an answer: {line[:500]!r}")
        if not _same(real_answer, translated) and len(differences) < MAX_REPORTED:
            differences.append(Difference(tuple(arguments), real_answer, translated))
    state = CompareState.Differs if differences else CompareState.Same
    return Comparison(state, len(inputs), tuple(differences), "")


def check_property(
    model: ModelCall, rule: str, sources: FunctionSources, function: RepoFunction, inputs: Sequence[tuple],
    transport: Transport, timeout_s: float = DEFAULT_LEAN_TIMEOUT_S,
) -> PropertyCheck:
    """Ask the model, once, for the rule as a Python predicate, and check it on the real function for every input.

    The reply is Python source that defines `holds(arguments, answer)`, where `arguments` is the list of the arguments
    and `answer` is `{"returned": value}` or `{"raised": name}`, as in the encoding, and which returns a bool.
    The prompt gives the rule and the function's signature (`_signature_text`), and none of the change's code: the
    code could tell the model what to write, and a predicate written from the code tends to restate it, so it checks
    the code against itself (review of 2026-12-12, A25).
    The real function runs in a subject started through `transport`, twice on every input as in `compare`, and the
    predicate must hold for both answers. The predicate is also given answers altered on purpose (`_altered_answers`),
    and must say something, as PropertyState defines it. The predicate runs in a process of
    its own, given the arguments and the answers as data: never in the auditor's process and never in the process of
    the change's code. That process is started through `transport` as a subject is, in a folder of its own, because
    the model's text is not trusted: under `docker_transport` it runs in a container that sees no process, file or
    variable of the host.
    The state is Broke when the predicate rejected an answer of the real function and says something, then
    PredicateSaysNothing, then OutsideEncoding when an answer is outside the encoding, and Held otherwise.
    """
    signature = signature_of(sources.source)
    predicate = _unfenced(model(_prompt(
        PromptStep.Predicate,
        "Write the rule below as Python source that defines `holds(arguments, answer)`, which returns True when the "
        "rule holds for one call of the function and False when it does not. `arguments` is the list of the "
        'arguments, and `answer` is `{"returned": value}` with lists for lists and tuples, or `{"raised": name}` with '
        "the name of the nearest built-in exception class of what the function raised. Use the standard library only, "
        "and reply with the Python source only.",
        f"The rule: {rule}",
        f"The function's signature:\n```python\n{_signature_text(sources.source)}\n```",
    )))
    try:
        first, second = _real_answers(function, sources.definitions, inputs, transport, timeout_s)
    except _RealSideBroke as broke:
        return PropertyCheck(PropertyState.RealSideFailed, predicate, 0, (), broke.detail)
    # Both calls of every input, so a function that keeps to the rule only the first time is caught.
    called, real = [*inputs, *inputs], [*first, *second]
    cases = []
    unencodable = []
    for position, (arguments, answer) in enumerate(zip(called, real)):
        if isinstance(answer, Returned) and isinstance(answer.value, Unencodable):
            unencodable.append(position)
        else:
            cases.append((position, [list(arguments), _form(answer)]))
    altered = _altered_answers(signature.result, sources.boundary_constants, inputs, first)
    given = json.dumps(
        {"source": predicate, "cases": [case for _, case in cases], "altered": altered}, ensure_ascii=False
    )
    try:
        finished = _run_predicate(given, transport, timeout_s)
    except subprocess.TimeoutExpired:
        return PropertyCheck(PropertyState.PredicateUnusable, predicate, 0, (), f"holds ran past {timeout_s} seconds.")
    except OSError as error:
        return PropertyCheck(PropertyState.PredicateUnusable, predicate, 0, (), f"holds could not be started: {error}")
    try:
        report = json.loads(finished.stdout.strip().rsplit("\n", 1)[-1])
        outcome, failed, detail = PropertyState(report["outcome"]), list(report["broken"]), str(report["detail"])
        if outcome not in REPORTED_BY_THE_PREDICATE:
            raise ValueError(outcome)
    except (ValueError, KeyError, TypeError, IndexError):
        return PropertyCheck(
            PropertyState.PredicateUnusable, predicate, 0, (), f"The predicate's process ended without a report:\n{finished.stderr[-2000:]}"
        )
    if outcome is PropertyState.PredicateUnusable:
        return PropertyCheck(PropertyState.PredicateUnusable, predicate, 0, (), detail)
    outside = (f"{len(unencodable)} answers of the real function are outside the encoding, so the predicate was not "
               "asked about them." if unencodable else "")
    if outcome is PropertyState.Broke:
        positions = [cases[index][0] for index in failed]
        state, detail = PropertyState.Broke, outside
    elif outcome is PropertyState.PredicateSaysNothing:
        positions, state = [], PropertyState.PredicateSaysNothing
    elif unencodable:
        positions, state, detail = unencodable, PropertyState.OutsideEncoding, outside
    else:
        positions, state = [], PropertyState.Held
    broken = tuple(Broken(tuple(called[position]), real[position]) for position in sorted(positions)[:MAX_REPORTED])
    return PropertyCheck(state, predicate, len(inputs), broken, detail)


def measure_strength(
    translation: Translation, statement: Statement, search: ProofSearch, function: RepoFunction,
    inputs: Sequence[tuple], transport: Transport, lean: LeanProgram, max_alterations: int = DEFAULT_MAX_ALTERATIONS,
    timeout_s: float = DEFAULT_LEAN_TIMEOUT_S,
) -> Strength:
    """Alter the translated function by small edits to its text, and run the found proof, unchanged, on each alteration
    that counts. It asks no model.

    `search` is Found and the comparison of `translation` with the real function was Same.
    What is edited is the text of the definition of the translated function and of the definitions of the
    translation it calls, directly or through others; nothing else of the model's text is.
    Within a definition only the text after its signature is edited (after its first `:=`, or from its first `|` for
    a definition by cases), never inside a comment or a string literal.
    Operators are read longest first, so `:=`, `=>`, `->`, `<-`, `<|>`, `++` and `--` are no comparison and no `+` or
    `-`, and `<=` is one comparison.
    The listed edits, each on one place of that text:
    - an integer literal k becomes k + 1, then k - 1 when k > 0;
    - a binary `+` becomes `-`, and a binary `-` becomes `+`;
    - a comparison `<`, `≤`, `>`, `≥`, `=` or `≠` becomes each of the others in that order, skipping itself;
      a comparison written `<=`, `>=`, `==` or `!=` becomes each of `<`, `<=`, `>`, `>=`, `==` and `!=` in that order,
      skipping itself; so `<` and `>` are always replaced by the first list;
    - `true` becomes `false` and `false` becomes `true`;
    - `&&` becomes `||`, `||` becomes `&&`, `∧` becomes `∨` and `∨` becomes `∧`.
    Every listed edit is tried before any other: in the order of the place it edits in the text, first character first
    (the definitions in the order they stand in the model's text), and for one place in the order above.
    After them come any other edits of one place that Lean accepts, in an order fixed by the text, so the same inputs
    give the same counts.
    An alteration counts only when Lean accepts the altered translation as definitions, as `translate` checks it, and
    `compare` of it with the real function on `inputs` gives Differs. The others are dropped.
    An edit to a definition the statement names, or reaches through definitions other than the function, is dropped
    as well, without Lean: it changes what the statement says and not only the function, so a refusal on it would not
    show that the statement says something of the function.
    The proof is then checked with `check_lean` on the proof file of the altered translation, the statement and the
    proof; anything but LeanVerdict Accepted or TimedOut is a refusal.
    A Lean run stopped at its time limit, on the definitions, on `lean --run` or on the proof, is neither a refusal
    nor an acceptance (issue #693): that alteration is dropped, or counted and not refused, and with no refusal the
    state is TimedOut, since how long Lean takes depends on how loaded the machine is.
    The edits the statement reaches are left out before the limit, so they never use it up (issue #550): a helper the
    statement names, placed before the function, can hold more edits than the limit. Of the others at most
    `max_alterations` are tried, counted or dropped, and the rest are counted as not tried.
    SaysSomething, SaysNothing, NotMeasured or TimedOut, as StrengthState defines them, with the origin Measured.
    Known limits: a real theorem can be refused on none of a small set of alterations and is then reported lower than
    it deserves; a statement that says nothing can be refused on an alteration that breaks its proof for another
    reason.
    """
    signature = signature_of(read_function(function).source)
    proof = _proof_in(search.lean_file, translation, statement.text)
    alterations = _alterations(translation.lean_source, translation.function_name, statement.text)
    runnable = [alteration for alteration in alterations if alteration.reach is _EditReach.FunctionOnly]
    tried = runnable[:max(max_alterations, 0)]
    refused = counted = timed_out = 0
    dropped = len(alterations) - len(runnable)
    for alteration in tried:
        altered = Translation(TranslationState.Translated, alteration.source, "", translation.function_name)
        definitions = _definitions_verdict(altered, signature, lean, timeout_s)
        compared = (
            compare(alteration.source, function, inputs, transport, lean, timeout_s).state
            if definitions is LeanVerdict.Accepted else CompareState.NotReached
        )
        if compared is not CompareState.Differs:
            dropped += 1
            timed_out += definitions is LeanVerdict.TimedOut or compared is CompareState.LeanSideTimedOut
            continue
        counted += 1
        checked = check_lean(_proof_file(altered, statement.text, proof), lean, THEOREM, timeout_s)
        if checked.verdict is LeanVerdict.TimedOut:
            timed_out += 1
        elif checked.verdict is not LeanVerdict.Accepted:
            refused += 1
    if refused:
        outcome = StrengthState.SaysSomething
    elif timed_out:
        outcome = StrengthState.TimedOut
    elif counted == 0:
        outcome = StrengthState.NotMeasured
    else:
        outcome = StrengthState.SaysNothing
    return Strength(outcome, refused, counted, dropped, len(runnable) - len(tried), StrengthOrigin.Measured)


def prove_rule(
    model: ModelCall, function: RepoFunction, rule: str, *, lean: LeanProgram, transport: Transport,
    attempts: int = DEFAULT_ATTEMPTS, count: int = DEFAULT_INPUT_COUNT, seed: int = 0,
    timeout_s: float = DEFAULT_LEAN_TIMEOUT_S, max_alterations: int = DEFAULT_MAX_ALTERATIONS,
    deadline: float | None = None, clock: Callable[[], float] = time.monotonic,
) -> ProofAttempt:
    """Run translate, state, find_proof and compare in that order for one rule about one function, and give the attempt.

    translate and find_proof each ask the model at most `attempts` times, and state once; neither starts a try after
    its first once `clock()` has reached `deadline` (None for none); the first try of a step always runs, since the
    rule was started.

    After a proof is Found and the comparison is Same, `measure_strength` runs with `max_alterations`, and the
    attempt carries its outcome as `strength`. The level Proved needs SaysSomething as well: with SaysNothing,
    NotMeasured or TimedOut the rule goes on to `check_property`, as when no proof is found, and `strength` tells the
    two apart.

    The function's sources come from `read_function`; FunctionNotFound, and its kind ModuleOutsideWorkspace, is raised
    from there before any model is asked. LeanNotIsolated from any step ends the attempt: were it a result of the step,
    a check of `measure_strength` that never ran would count as a refusal.
    When `inputs.signature_of` raises OutsideScope, or the function or one it calls declares `global` or `nonlocal`,
    the function is not tried: the translation is NotTried, every later
    step is NotReached, no model is asked, the kind is Behaviour and the level BehaviourTested.
    The inputs are `inputs.generate` of the signature's parameters, the sources' `boundary_constants` (those of the
    function, its callees and the module-level constants they read), `count` and `seed`. compare runs whenever the translation is Translated, so a translation that differs is named even when the
    statement was refused.
    The level is Proved only when the translation is Translated, the statement Accepted, the search Found, the
    comparison Same and the strength SaysSomething. Otherwise `check_property` runs, and the level is PropertyTested when it Held and BehaviourTested
    when it did not.
    """
    sources = read_function(function)
    try:
        signature = signature_in_scope(sources)
    except OutsideScope as outside:
        return not_tried(function, rule, outside.detail)
    inputs = generate(signature.parameters, sources.boundary_constants, count, seed)
    translation = translate(model, sources.source, sources.callees, lean, timeout_s, attempts, deadline, clock)
    statement = state(model, rule, translation, lean, timeout_s)
    search = find_proof(model, translation, statement, attempts, lean, timeout_s, deadline, clock)
    if translation.state is TranslationState.Translated:
        comparison = compare(translation.lean_source, function, inputs, transport, lean, timeout_s)
    else:
        comparison = Comparison(CompareState.NotReached, 0, (), f"The translation is {translation.state}.")
    if search.state is SearchState.Found and comparison.state is CompareState.Same:
        strength = measure_strength(
            translation, statement, search, function, inputs, transport, lean, max_alterations, timeout_s
        )
    else:
        strength = STRENGTH_NOT_REACHED
    if strength.state is StrengthState.SaysSomething:
        property_check = PropertyCheck(PropertyState.NotReached, "", 0, (), "")
        level = Level.Proved
    else:
        property_check = check_property(model, rule, sources, function, inputs, transport, timeout_s)
        level = Level.PropertyTested if property_check.state is PropertyState.Held else Level.BehaviourTested
    lean_file = search.lean_file if statement.state is not StatementState.NotReached else translation.lean_source
    return ProofAttempt(
        function, rule, statement.kind, level, translation, statement, search, comparison, property_check, lean_file,
        strength,
    )


class _Token(StrEnum):
    Word = "Word"
    Number = "Number"
    Symbols = "Symbols"
    Literal = "Literal"
    Other = "Other"


# Read as one run, so `:=`, `=>`, `->`, `<|>` or `++` is never taken for a comparison, a `+` or a `-`.
OPERATOR_CHARACTERS = frozenset("<>=!&|+-*/%^$:.?@~#")
UNICODE_OPERATORS = frozenset("≤≥≠∧∨¬")
UNICODE_COMPARISONS = ("<", "≤", ">", "≥", "=", "≠")
ASCII_COMPARISONS = ("<", "<=", ">", ">=", "==", "!=")
ASCII_ONLY_COMPARISONS = frozenset({"<=", ">=", "==", "!="})
LISTED_SWAPS = {"+": "-", "-": "+", "&&": "||", "||": "&&", "∧": "∨", "∨": "∧"}
LISTED_WORD_SWAPS = {"true": "false", "false": "true"}
OTHER_SWAPS = {"*": "/", "/": "*", "%": "/"}
OTHER_WORD_SWAPS = {"min": "max", "max": "min"}
# After these a `-` is a sign and not a subtraction. Any other word is a name, and Lean reads `f -1` as `f - 1`.
WORDS_BEFORE_A_TERM = frozenset({
    "if", "then", "else", "return", "do", "fun", "λ", "match", "with", "in", "let", "have", "show", "from", "by",
})
COMMAND_START = re.compile(
    r"(?m)^(?:@\[|/--|#|(?:def|theorem|lemma|abbrev|instance|example|opaque|structure|inductive|class|mutual|end|"
    r"open|private|protected|noncomputable|partial|nonrec|unsafe|axiom|namespace|section|variable|universe|"
    r"set_option|attribute|deriving|import|macro|syntax|notation)(?![\w'!?]))"
)
DEFINITION_NAME = re.compile(
    r"(?:(?:private|protected|noncomputable|partial|nonrec)\s+)*(?:def|abbrev)\s+(?:«([^»]*)»|([^\s(){}\[\]:]+))"
)


class _EditReach(StrEnum):
    """What an edit of the translation changes besides the function's answers.

    FunctionOnly: the edited definition is the function, or one only the function reaches.
    AlsoTheStatement: the statement names the edited definition, or reaches it through definitions other than the
    function, so the edit changes what the statement says as well.
    """

    FunctionOnly = "FunctionOnly"
    AlsoTheStatement = "AlsoTheStatement"


@dataclass(frozen=True)
class _Alteration:
    source: str
    reach: _EditReach


def _alterations(source: str, function_name: str, statement: str) -> list[_Alteration]:
    """Every alteration `measure_strength` may try, in its order: the translation with one place edited."""
    hidden = _hidden_spans(source)
    definitions = _definitions(source, hidden)
    reached = _reached(source, hidden, definitions, {function_name} & definitions.keys(), frozenset())
    statement_hidden = _hidden_spans(statement)
    named = {
        statement[start:end] for kind, start, end in _tokens(statement, 0, len(statement), statement_hidden)
        if kind is _Token.Word
    }
    statement_reached = _reached(
        source, hidden, definitions, (named & definitions.keys()) - {function_name}, frozenset({function_name}),
    )
    listed: list[tuple[int, int, str, _EditReach]] = []
    others: list[tuple[int, int, str, _EditReach]] = []
    for name, (start, end) in definitions.items():
        if name in reached:
            reach = _EditReach.AlsoTheStatement if name in statement_reached else _EditReach.FunctionOnly
            _edits_of(source, start, end, hidden, reach, listed, others)
    return [
        _Alteration(source[:start] + replacement + source[end:], reach)
        for start, end, replacement, reach in listed + others
    ]


def _reached(
    source: str, hidden: dict[int, tuple[int, _Token]], definitions: dict[str, tuple[int, int]], roots: set[str],
    never_entered: frozenset[str],
) -> set[str]:
    """The definitions `roots` name, directly or through others, `roots` among them; a definition of `never_entered`
    is not followed."""
    reached = set(roots)
    waiting = list(reached)
    while waiting:
        start, end = definitions[waiting.pop()]
        for kind, word_start, word_end in _tokens(source, start, end, hidden):
            name = source[word_start:word_end]
            if kind is _Token.Word and name in definitions and name not in reached and name not in never_entered:
                reached.add(name)
                waiting.append(name)
    return reached


def _hidden_spans(text: str) -> dict[int, tuple[int, _Token]]:
    """The comments and the string and character literals of a Lean text, by start: their end, and Literal for a
    literal or Other for a comment."""
    spans: dict[int, tuple[int, _Token]] = {}
    position = 0
    while position < len(text):
        if text.startswith("--", position):
            end = text.find("\n", position)
            end = len(text) if end < 0 else end
            spans[position] = (end, _Token.Other)
        elif text.startswith("/-", position):
            depth, end = 1, position + 2
            while end < len(text) and depth:
                if text.startswith("/-", end):
                    depth, end = depth + 1, end + 2
                elif text.startswith("-/", end):
                    depth, end = depth - 1, end + 2
                else:
                    end += 1
            spans[position] = (end, _Token.Other)
        elif text[position] == '"':
            end = position + 1
            while end < len(text) and text[end] != '"':
                end += 2 if text[end] == "\\" else 1
            spans[position] = (min(end + 1, len(text)), _Token.Literal)
        elif text[position] == "'" and not (position and _in_name(text[position - 1])):
            character = re.compile(r"'(?:\\[^']*|[^'\\])'").match(text, position)
            if character is None:
                position += 1
                continue
            spans[position] = (character.end(), _Token.Literal)
        else:
            position += 1
            continue
        position = spans[position][0]
    return spans


def _in_name(character: str) -> bool:
    return character.isalnum() or character in "_'!?."


def _definitions(source: str, hidden: dict[int, tuple[int, _Token]]) -> dict[str, tuple[int, int]]:
    """Each top-level `def` or `abbrev` of the text by name, in the order they stand, with the span of the text after
    its signature: after its first `:=`, or from its first `|` for a definition by cases."""
    inside = bytearray(len(source))
    for start, (end, _) in hidden.items():
        inside[start + 1:end] = b"\1" * (end - start - 1)
    commands = [match.start() for match in COMMAND_START.finditer(source) if not inside[match.start()]]
    definitions: dict[str, tuple[int, int]] = {}
    for position, start in enumerate(commands):
        end = commands[position + 1] if position + 1 < len(commands) else len(source)
        named = DEFINITION_NAME.match(source, start)
        if named is None:
            continue
        for kind, token_start, token_end in _tokens(source, named.end(), end, hidden):
            symbols = source[token_start:token_end]
            if kind is _Token.Symbols and symbols in (":=", "|"):
                definitions.setdefault(named.group(1) or named.group(2), (token_end if symbols == ":=" else token_start, end))
                break
    return definitions


def _tokens(source: str, start: int, end: int, hidden: dict[int, tuple[int, _Token]]):
    """The tokens of `source[start:end]` as (kind, start, end), comments left out and literals as one token each."""
    position = start
    while position < end:
        character = source[position]
        if position in hidden:
            span_end, kind = hidden[position]
            if kind is _Token.Literal:
                yield _Token.Literal, position, span_end
            position = span_end
            continue
        if character.isspace():
            position += 1
            continue
        token_end = position + 1
        if character == "«":
            closing = source.find("»", position)
            token_end, kind = (len(source) if closing < 0 else closing + 1), _Token.Word
        elif character.isdigit():
            while token_end < end and (source[token_end].isalnum() or source[token_end] in "_."):
                token_end += 1
            kind = _Token.Number
        elif character.isalpha() or character == "_":
            while token_end < end and _in_name(source[token_end]):
                token_end += 1
            kind = _Token.Word
        elif character in OPERATOR_CHARACTERS:
            while token_end < end and source[token_end] in OPERATOR_CHARACTERS and token_end not in hidden:
                token_end += 1
            kind = _Token.Symbols
        elif character in UNICODE_OPERATORS:
            kind = _Token.Symbols
        else:
            kind = _Token.Other
        yield kind, position, min(token_end, end)
        position = token_end


def _edits_of(
    source: str, start: int, end: int, hidden: dict[int, tuple[int, _Token]], reach: _EditReach,
    listed: list[tuple[int, int, str, _EditReach]], others: list[tuple[int, int, str, _EditReach]],
) -> None:
    """Add the edits of one definition's text: the listed ones of `measure_strength` to `listed`, the others to
    `others`, each as the span it replaces, its replacement and `reach`, in the order of the text."""
    after_operand = False
    for kind, token_start, token_end in _tokens(source, start, end, hidden):
        token = source[token_start:token_end]
        if kind is _Token.Number:
            if token.isdigit():
                listed.append((token_start, token_end, str(int(token) + 1), reach))
                if int(token) > 0:
                    listed.append((token_start, token_end, str(int(token) - 1), reach))
            after_operand = True
        elif kind is _Token.Word:
            last = token.rpartition(".")[2]
            if last in LISTED_WORD_SWAPS:
                listed.append((token_end - len(last), token_end, LISTED_WORD_SWAPS[last], reach))
            elif last in OTHER_WORD_SWAPS:
                others.append((token_end - len(last), token_end, OTHER_WORD_SWAPS[last], reach))
            after_operand = token not in WORDS_BEFORE_A_TERM
        elif kind is _Token.Symbols:
            comparisons = ASCII_COMPARISONS if token in ASCII_ONLY_COMPARISONS else UNICODE_COMPARISONS
            if token in comparisons:
                listed.extend((token_start, token_end, other, reach) for other in comparisons if other != token)
            elif token in ("+", "-"):
                if after_operand:
                    listed.append((token_start, token_end, LISTED_SWAPS[token], reach))
            elif token in LISTED_SWAPS:
                listed.append((token_start, token_end, LISTED_SWAPS[token], reach))
            elif token in OTHER_SWAPS and after_operand:
                others.append((token_start, token_end, OTHER_SWAPS[token], reach))
            elif token in ("!", "¬") and not after_operand:
                others.append((token_start, token_end, "", reach))
            after_operand = False
        elif kind is _Token.Literal:
            after_operand = True
        else:
            after_operand = token in ")]}·"


def _definitions_verdict(
    translation: Translation, signature: Signature, lean: LeanProgram, timeout_s: float,
) -> LeanVerdict:
    """Accepted when Lean accepts the file the comparison runs, with nothing left open, as `translate` checks it;
    TimedOut when Lean was stopped at its time limit, CheckerMissing when it could not be run, and Refused otherwise."""
    try:
        finished = _run_lean(_run_file(translation, signature), lean, timeout_s)
    except subprocess.TimeoutExpired:
        return LeanVerdict.TimedOut
    except OSError:
        return LeanVerdict.CheckerMissing
    accepted = finished.returncode == 0 and not LEFT_OPEN_REPORT.search(finished.stdout + finished.stderr)
    return LeanVerdict.Accepted if accepted else LeanVerdict.Refused


def _proof_in(lean_file: str, translation: Translation, statement: str) -> str:
    """The proof in a proof file of this translation and statement: the text that follows `:=` in the theorem."""
    marker = f"blamingo-proof-{secrets.token_hex(16)}"
    head, _, tail = _proof_file(translation, statement, marker).partition(marker)
    if not (lean_file.startswith(head) and lean_file.endswith(tail) and len(lean_file) >= len(head) + len(tail)):
        raise ValueError("The search's Lean file is not the proof file of this translation and statement.")
    return lean_file[len(head):len(lean_file) - len(tail)]


def signature_in_scope(sources: FunctionSources) -> Signature:
    """The signature of a function `prove_rule` would try: `inputs.signature_of` of its source. Raises OutsideScope
    when that refuses it, or when it or a function it calls declares `global` or `nonlocal`."""
    signature = signature_of(sources.source)
    _refuse_declared_state(sources)
    return signature


def not_tried(function: RepoFunction, rule: str, detail: str) -> ProofAttempt:
    """The attempt at a rule whose function was not tried: the translation NotTried with `detail`, every later step
    NotReached, the kind Behaviour and the level BehaviourTested."""
    return ProofAttempt(
        function, rule, RuleKind.Behaviour, Level.BehaviourTested,
        Translation(TranslationState.NotTried, "", detail, function.name),
        Statement(StatementState.NotReached, "", ""),
        ProofSearch(SearchState.NotReached, "", 0, ()),
        Comparison(CompareState.NotReached, 0, (), ""),
        PropertyCheck(PropertyState.NotReached, "", 0, (), ""),
        "",
        STRENGTH_NOT_REACHED,
    )


def answer_fields(answer: Answer) -> dict:
    """An answer as JSON: `{"returned": value}` or `{"raised": name}`, as in the encoding of this module, or
    `{"outside_the_encoding": type name}` for a value of the real function the encoding cannot hold."""
    if isinstance(answer, Raised):
        return {"raised": answer.base}
    if isinstance(answer.value, Unencodable):
        return {"outside_the_encoding": answer.value.type_name}
    return {"returned": answer.value}


def _form(answer: Answer) -> dict:
    """An encodable answer as the predicate is given it: `{"returned": value}` or `{"raised": name}`."""
    return {"returned": answer.value} if isinstance(answer, Returned) else {"raised": answer.base}


def _altered_answers(
    result: ValueType, constants: Sequence[int | str], inputs: Sequence[tuple], answers: Sequence[Answer],
) -> list[list]:
    """`[arguments, answer]` pairs, each an input with an answer the real function did not give to it: every boundary
    value of the result's type (`inputs.boundary_values` with `constants`) returned, and ALTERED_RAISE raised, each
    left out where it is the real answer; inputs in order, at most MAX_ALTERED_ANSWERS in all."""
    alternatives = [Returned(_plain(value)) for value in boundary_values(result, constants)] + [Raised(ALTERED_RAISE)]
    altered = []
    for arguments, answer in zip(inputs, answers):
        for alternative in alternatives:
            if len(altered) == MAX_ALTERED_ANSWERS:
                return altered
            if not _same(alternative, answer):
                altered.append([list(arguments), _form(alternative)])
    return altered


def _signature_text(function_source: str) -> str:
    """The function's def line as `inputs.signature_of` reads it, `def name(a: int, b: list[str] | None) -> int: ...`:
    its name, its parameters' names and its types written again from what was read, with no default, decorator,
    docstring or body, so nothing the change wrote but names and types reaches the predicate's prompt."""
    signature = signature_of(function_source)
    [defined] = [node for node in ast.parse(function_source).body if isinstance(node, ast.FunctionDef)]
    names = [parameter.arg for parameter in [*defined.args.posonlyargs, *defined.args.args]]
    parameters = ", ".join(f"{name}: {_type_text(value_type)}" for name, value_type in zip(names, signature.parameters))
    return f"def {defined.name}({parameters}) -> {_type_text(signature.result)}: ..."


def _type_text(value_type: ValueType) -> str:
    if isinstance(value_type, Scalar):
        return value_type.value
    if isinstance(value_type, ListOf):
        return f"list[{_type_text(value_type.item)}]"
    if isinstance(value_type, OptionalOf):
        return f"{_type_text(value_type.item)} | None"
    return f"tuple[{', '.join(_type_text(item) for item in value_type.items)}]"


class _RealSideBroke(Exception):
    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


def _refuse_declared_state(sources: FunctionSources) -> None:
    for source in (sources.source, *sources.callees.values()):
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, (ast.Global, ast.Nonlocal)):
                raise OutsideScope(
                    f"the code declares {type(node).__name__.lower()} {', '.join(node.names)}, so it keeps state between "
                    "calls and is not a pure function"
                )


def _real_answers(
    function: RepoFunction, definitions: Sequence[Definition], inputs: Sequence[tuple], transport: Transport,
    timeout_s: float,
) -> tuple[list[Answer], list[Answer]]:
    """The answers of the real function to every input, called in order, and then again in the reverse order, in one
    subject.

    Before any call, each of `definitions` must be bound in the subject to a function whose code is the def that was
    read, by its name, file and first line; otherwise the real side broke. A name bound again after its def, by the
    module or by any code it imports, or a def a decorator replaced, is so caught, because what runs is not what the
    translation and the rule were written from."""
    with tempfile.TemporaryDirectory(prefix="blamingo-real-") as folder:
        copy, temporary = Path(folder, "workspace"), Path(folder, "tmp")
        try:
            copy_without_compiled(function.workspace, copy)
        except OSError as error:
            raise _RealSideBroke(f"The workspace {function.workspace} cannot be copied: {error}") from None
        temporary.mkdir()
        launch = transport.launch(copy, split_runner.SUBJECT_SOURCE, _subject_import_paths(function.import_roots))
        environment = {**plain_environment(), "TMPDIR": str(temporary), "PYTHONDONTWRITEBYTECODE": "1"}
        with Path(folder, "stderr.txt").open("wb") as errors:
            try:
                process = subprocess.Popen(
                    list(launch.argv), cwd=launch.cwd, env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                    stderr=errors, bufsize=0, start_new_session=True,
                )
            except OSError as error:
                raise _RealSideBroke(f"The subject could not be started: {error}") from None
            connection = proxy.Connection(process.stdin, process.stdout, process=proxy.GroupLeader(process),
                                          request_timeout_s=timeout_s)
            proxy.enter_phase(proxy.Phase.Testing, connection)
            try:
                for definition in definitions:
                    _check_runs_the_def(connection, definition)
                target = connection.handle_of_name((function.module, function.name))
                first = [_call(connection, target, arguments) for arguments in inputs]
                second = [_call(connection, target, arguments) for arguments in reversed(inputs)][::-1]
            except proxy.SubjectBroken as broken:
                raise _RealSideBroke(
                    f"The subject broke the wire ({broken.reason}):\n{Path(folder, 'stderr.txt').read_text(errors='replace')[-2000:]}"
                ) from None
            except (proxy.RemoteError, TypeError) as error:
                raise _RealSideBroke(f"{function.module}.{function.name} could not be fetched: {error}") from None
            finally:
                proxy.enter_phase(proxy.Phase.Idle, None)
                connection.end()
                for command in transport.stop_commands(launch):
                    try:
                        subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout_s)
                    except (OSError, subprocess.TimeoutExpired):
                        pass
    return first, second


def _check_runs_the_def(connection: proxy.Connection, definition: Definition) -> None:
    not_the_def = _RealSideBroke(
        f"{definition.module}.{definition.name} does not run the def of {definition.def_name} at line {definition.line} "
        f"of {definition.file} that was read: the name is bound again, or a decorator replaced the def, so nothing "
        "found about the source read holds for the code that runs."
    )
    try:
        code = connection.handle_of_name((definition.module, definition.name, "__code__"))
        name, filename, line = (connection.request(Kind.GetAttr, {"target": code, "name": attribute})
                                for attribute in ("co_name", "co_filename", "co_firstlineno"))
    except (proxy.RemoteError, TypeError):
        raise not_the_def from None
    file_parts = PurePosixPath(definition.file).parts
    if not (
        name == definition.def_name and type(line) is int and line == definition.line
        and type(filename) is str and PurePosixPath(filename).parts[-len(file_parts):] == file_parts
    ):
        raise not_the_def


def _run_predicate(given: str, transport: Transport, timeout_s: float) -> subprocess.CompletedProcess:
    """PREDICATE_RUNNER on `given`, started through `transport` in an empty folder of its own."""
    with tempfile.TemporaryDirectory(prefix="blamingo-predicate-") as folder:
        empty = Path(folder, "workspace")
        empty.mkdir()
        launch = transport.launch(empty, PREDICATE_RUNNER)
        try:
            return subprocess.run(
                list(launch.argv), cwd=launch.cwd, env=plain_environment(), capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=timeout_s, input=given, start_new_session=True,
            )
        finally:
            for command in transport.stop_commands(launch):
                try:
                    subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout_s)
                except (OSError, subprocess.TimeoutExpired):
                    pass


def _call(connection: proxy.Connection, target: int, arguments: tuple) -> Answer:
    sent: list = []
    # A copy, so a function that changes a list it was given leaves the inputs as the Lean side got them.
    encoded = [connection.encode(argument, sent) for argument in copy.deepcopy(arguments)]
    try:
        value = connection.request(Kind.Call, {"target": target, "args": encoded, "kwargs": {}}, sent)
    except proxy.RemoteError as error:
        for name in error.remote_mro:
            module, _, attribute = name.rpartition(".")
            built_in = getattr(builtins, attribute, None) if module == "builtins" else None
            if isinstance(built_in, type) and issubclass(built_in, BaseException):
                return Raised(attribute)
        return Raised(BaseException.__name__)
    return Returned(_plain(value))


def _plain(value: object) -> object:
    """The value in the decoded form of the encoding, or Unencodable when any part of it is outside it."""
    if value is None or type(value) in (int, bool, str):
        return value
    if type(value) in (list, tuple):
        items = [_plain(item) for item in value]
        unencodable = next((item for item in items if isinstance(item, Unencodable)), None)
        return items if unencodable is None else unencodable
    return Unencodable(type(value).__name__)


def _run_lean(
    text: str, lean: LeanProgram, timeout_s: float, run_with_input: str | None = None,
) -> subprocess.CompletedProcess:
    """Lean on `text` as a file of its own; with `run_with_input`, `lean --run` with that text on standard input."""
    with tempfile.TemporaryDirectory(prefix="blamingo-lean-") as folder:
        path = Path(folder, "Blamingo.lean")
        path.write_text(text, encoding="utf-8")
        arguments = [str(path)] if run_with_input is None else ["--run", str(path)]
        if isinstance(lean, ContainedLean):
            return lean.run(arguments, timeout_s, _lean_environment(), path, run_with_input or "")
        return subprocess.run(
            [lean, *arguments], cwd=folder, env=_lean_environment(), input=run_with_input or "", capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=timeout_s,
        )


def _lean_environment() -> dict[str, str]:
    # elan's `lean` finds its toolchain through ELAN_HOME, which holds no secret.
    return {**plain_environment(), **{name: os.environ[name] for name in ("ELAN_HOME",) if name in os.environ},
            **LEAN_VARIABLES}


def _answer_of_line(line: str) -> Answer:
    answer = json.loads(line)
    if type(answer) is dict and list(answer) == ["returned"]:
        return Returned(answer["returned"])
    if type(answer) is dict and list(answer) == ["raised"] and type(answer["raised"]) is str:
        return Raised(answer["raised"])
    raise ValueError(line)


def _same(one: object, other: object) -> bool:
    """Equal as JSON values: a bool equals only a bool and an int only an int, unlike Python's `True == 1`."""
    if type(one) is not type(other):
        return False
    if isinstance(one, Returned):
        return _same(one.value, other.value)
    if type(one) is list:
        return len(one) == len(other) and all(_same(a, b) for a, b in zip(one, other))
    if type(one) is dict:
        return one.keys() == other.keys() and all(_same(one[key], other[key]) for key in one)
    return one == other


def _unfenced(reply: str) -> str:
    """The reply without the Markdown code fence a model may put around it."""
    text = reply.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else ""
        text = text.removesuffix("```").rstrip()
    return text


def _prompt(step: PromptStep, *sections: str) -> str:
    return "\n\n".join([f"{PROMPT_STEP_PREFIX}{step}", *sections])


def _forbidden(text: str, pattern: re.Pattern) -> str:
    """What of `pattern` the text holds, named once each, or the empty text when it holds nothing of it."""
    return ", ".join(sorted({match.group(0) for match in pattern.finditer(text)}))


def _header_and_body(translation: Translation) -> str:
    """The model's imports and the auditor's, then the rest of the model's text inside the auditor's namespace."""
    lines = translation.lean_source.split("\n")
    leading = 0
    while leading < len(lines) and (lines[leading].startswith("import ") or not lines[leading].strip()):
        leading += 1
    body = "\n".join(lines[leading:])
    imports = [line.strip() for line in lines[:leading] if line.strip()]
    header = "\n".join(dict.fromkeys([*imports, *AUDITOR_IMPORTS]))
    return f"{header}\n\nnamespace {NAMESPACE}\n\n{body}\n\nend {NAMESPACE}\n"


def _translated(function_name: str) -> str:
    return f"{NAMESPACE}.«{function_name}»"


def _proof_file(translation: Translation, statement: str, proof: str) -> str:
    """The file a statement and its proof are checked in: the model's text as in every file, then the theorem, then a
    check in Lean that the theorem is about the translated function and rests on no axiom it may not rest on."""
    allowed = ", ".join(f"`{axiom}" for axiom in sorted(STANDARD_AXIOMS | {SORRY_AXIOM}))
    return f"""{_header_and_body(translation)}
set_option autoImplicit false in
open {NAMESPACE} in
{statement} :=
{proof}

#eval show Lean.CoreM Unit from do
  let info ← Lean.getConstInfo `{THEOREM}
  unless info matches .thmInfo _ do
    throwError "blamingo: {THEOREM} is not a theorem"
  unless info.type.getUsedConstants.contains `{_translated(translation.function_name)} do
    throwError "blamingo: the type of {THEOREM} does not name {_translated(translation.function_name)}"
  for used in (← Lean.collectAxioms `{THEOREM}) do
    unless [{allowed}].contains used do
      throwError m!"blamingo: {THEOREM} rests on the axiom {{used}}"
"""


def _run_file(translation: Translation, signature: Signature) -> str:
    """The file `lean --run` runs: the model's text as in every file, then the auditor's runner, whose `main` answers
    each line of standard input by calling the translated function, in the encoding of this module."""
    helpers: list[str] = []
    decoders = [_decoder(parameter, helpers) for parameter in signature.parameters]
    result_encoder = _encoder(signature.result, helpers)
    names = [f"x{position}" for position in range(len(decoders))]
    lines = [
        "def blamingoAnswer (line : String) : Except String String := do",
        "  let arguments ← (← Lean.Json.parse line).getArr?",
        f"  if arguments.size != {len(decoders)} then throw s!\"{{arguments.size}} arguments, not {len(decoders)}\"",
        *(
            f"  let {name} : {_lean_type(parameter)} ← {decoder} arguments[{position}]!"
            for position, (name, parameter, decoder) in enumerate(zip(names, signature.parameters, decoders))
        ),
        f"  let outcome := {_translated(translation.function_name)} {' '.join(names)}",
        f"  pure (BlamingoOutcome.answer (α := {_lean_type(signature.result)}) {result_encoder} outcome).compress",
    ]
    return "\n".join([_header_and_body(translation), RUNNER_PRELUDE, *helpers, "\n".join(lines) + "\n", RUNNER_MAIN])


def _lean_type(value_type: ValueType) -> str:
    if value_type is Scalar.Int:
        return "Int"
    if value_type is Scalar.Bool:
        return "Bool"
    if value_type is Scalar.Str:
        return "String"
    if isinstance(value_type, ListOf):
        return f"(List {_lean_type(value_type.item)})"
    if isinstance(value_type, OptionalOf):
        return f"(Option {_lean_type(value_type.item)})"
    if not value_type.items:
        return "Unit"
    if len(value_type.items) == 1:
        return _lean_type(value_type.items[0])
    return "(" + " × ".join(_lean_type(item) for item in value_type.items) + ")"


def _decoder(value_type: ValueType, helpers: list[str]) -> str:
    """A Lean term of the type `Lean.Json → Except String T` for the value type, adding the definitions it needs."""
    if isinstance(value_type, Scalar):
        return f"(fun (value : Lean.Json) => value.{SCALAR_READERS[value_type]})"
    if isinstance(value_type, ListOf):
        return f"(blamingoList {_decoder(value_type.item, helpers)})"
    if isinstance(value_type, OptionalOf):
        item = _decoder(value_type.item, helpers)
        name = f"blamingoDecode{len(helpers)}"
        helpers.append("\n".join([
            f"def {name} (value : Lean.Json) : Except String {_lean_type(value_type)} :=",
            "  match value with",
            "  | Lean.Json.null => pure none",
            f"  | other => Option.some <$> {item} other",
            "",
        ]))
        return name
    if len(value_type.items) == 1:
        return _decoder(value_type.items[0], helpers)
    items = [_decoder(item, helpers) for item in value_type.items]
    name = f"blamingoDecode{len(helpers)}"
    names = [f"y{position}" for position in range(len(items))]
    helpers.append("\n".join([
        f"def {name} (value : Lean.Json) : Except String {_lean_type(value_type)} := do",
        "  let items ← value.getArr?",
        f"  if items.size != {len(items)} then throw s!\"a tuple of {{items.size}} items, not {len(items)}\"",
        *(f"  let {item_name} ← {decoder} items[{position}]!" for position, (item_name, decoder) in enumerate(zip(names, items))),
        f"  pure ({', '.join(names)})" if names else "  pure ()",
        "",
    ]))
    return name


def _encoder(value_type: ValueType, helpers: list[str]) -> str:
    """A Lean term of the type `T → Lean.Json` for the value type, adding the definitions it needs."""
    if isinstance(value_type, Scalar):
        return f"(fun (value : {_lean_type(value_type)}) => Lean.toJson value)"
    if isinstance(value_type, ListOf):
        item = _encoder(value_type.item, helpers)
        return f"(fun (value : {_lean_type(value_type)}) => Lean.Json.arr (value.map {item}).toArray)"
    if isinstance(value_type, OptionalOf):
        item = _encoder(value_type.item, helpers)
        name = f"blamingoEncode{len(helpers)}"
        helpers.append("\n".join([
            f"def {name} (value : {_lean_type(value_type)}) : Lean.Json :=",
            "  match value with",
            "  | none => Lean.Json.null",
            f"  | some item => {item} item",
            "",
        ]))
        return name
    if len(value_type.items) == 1:
        return _encoder(value_type.items[0], helpers)
    items = [_encoder(item, helpers) for item in value_type.items]
    name = f"blamingoEncode{len(helpers)}"
    names = [f"y{position}" for position in range(len(items))]
    pattern = f"({', '.join(names)})" if names else "()"
    encoded = ", ".join(f"{encoder} {item_name}" for encoder, item_name in zip(items, names))
    helpers.append("\n".join([
        f"def {name} (value : {_lean_type(value_type)}) : Lean.Json :=",
        "  match value with",
        f"  | {pattern} => Lean.Json.arr #[{encoded}]",
        "",
    ]))
    return name
