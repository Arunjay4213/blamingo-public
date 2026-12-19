"""The engine's result file, as the server reads it.

The shape is `RunData` in `site/src/data/run.ts`. That file is the definition; this one checks a file against it.
"""

import json
from pathlib import Path
from typing import Literal, NotRequired, TypedDict

FixState = Literal["BeforeFix", "AfterFix"]
FIX_STATES: tuple[FixState, ...] = ("BeforeFix", "AfterFix")


class Stat(TypedDict, total=False):
    kind: Literal["Pending", "Measured"]
    value: float


class TextStat(TypedDict, total=False):
    kind: Literal["Pending", "Measured"]
    value: str


class Score(TypedDict):
    passed: Stat
    total: Stat


class Measurement(TypedDict, total=False):
    """`TooFewTasks` is an area with fewer tasks than the `needed` the engine requires for a rate. The engine decides
    which of `Measured` and `TooFewTasks` an area is, and the server shows what the file says."""

    kind: Literal["Pending", "Measured", "TooFewTasks", "Unmeasured"]
    passed: int
    total: int
    needed: int


class Cause(TypedDict, total=False):
    kind: Literal["Named", "Unnamed"]
    text: str
    short: list[str]


class FailureCluster(TypedDict):
    area: str
    failures: Stat
    cause: Cause


class DiffFile(TypedDict):
    path: str
    added: list[str]


class TrustRow(TypedDict):
    area: str
    measurements: dict[FixState, Measurement]


class RunData(TypedDict):
    mine: dict[str, Stat]
    outcomes: list[Literal["Pending", "Pass", "Fail", "NeverGraded"]]
    costPerTask: dict[str, Stat]
    clusters: list[FailureCluster]
    fix: dict
    prove: dict
    heldOutOutcome: NotRequired[Literal["Tests", "Gate", "TestsAndGate"]]
    trustMap: list[TrustRow]
    prCheck: dict
    indexRows: list[dict]
    causeLibrary: dict[str, Stat]


class ResultInvalid(Exception):
    pass


def _require(condition: bool, where: str, expected: str) -> None:
    if not condition:
        raise ResultInvalid(f"{where}: expected {expected}")


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _stat(value, where: str, value_ok=_is_number) -> None:
    _require(isinstance(value, dict) and value.get("kind") in ("Pending", "Measured"), where, "kind Pending or Measured")
    if value["kind"] == "Measured":
        _require(value_ok(value.get("value")), where, "a value of the right type")


def _text_stat(value, where: str) -> None:
    _stat(value, where, lambda v: isinstance(v, str))


def _stats(value, where: str, keys: tuple[str, ...]) -> None:
    _require(isinstance(value, dict), where, "an object")
    for key in keys:
        _stat(value.get(key), f"{where}.{key}")


def _score(value, where: str) -> None:
    _stats(value, where, ("passed", "total"))


def _before_after_scores(value, where: str) -> None:
    _require(isinstance(value, dict), where, "an object")
    for key in ("before", "after"):
        _score(value.get(key), f"{where}.{key}")


def _measurement(value, where: str) -> None:
    _require(isinstance(value, dict) and value.get("kind") in ("Pending", "Measured", "TooFewTasks", "Unmeasured"), where,
             "kind Pending, Measured, TooFewTasks or Unmeasured")
    if value["kind"] == "Measured":
        _require(all(_is_whole(value.get(k)) for k in ("passed", "total")), where, "whole numbers passed and total")
    if value["kind"] == "TooFewTasks":
        _require(all(_is_whole(value.get(k)) for k in ("passed", "total", "needed")), where,
                 "whole numbers passed, total and needed")
        _require(0 < value["total"] < value["needed"], where, "a total above 0 and below needed")


def _list(value, where: str) -> list:
    _require(isinstance(value, list), where, "a list")
    return value


def validate(data) -> RunData:
    _require(isinstance(data, dict), "result", "an object")
    _stats(data.get("mine"), "mine", ("scanned", "kept", "heldOut"))
    for i, outcome in enumerate(_list(data.get("outcomes"), "outcomes")):
        _require(outcome in ("Pending", "Pass", "Fail", "NeverGraded"), f"outcomes[{i}]", "Pending, Pass, Fail or NeverGraded")
    _stats(data.get("costPerTask"), "costPerTask", ("before", "after"))
    for i, cluster in enumerate(_list(data.get("clusters"), "clusters")):
        where = f"clusters[{i}]"
        _require(isinstance(cluster, dict) and isinstance(cluster.get("area"), str), where, "an area")
        _stat(cluster.get("failures"), f"{where}.failures")
        cause = cluster.get("cause")
        _require(isinstance(cause, dict) and cause.get("kind") in ("Named", "Unnamed"), f"{where}.cause", "kind Named or Unnamed")
        if cause["kind"] == "Named":
            _require(isinstance(cause.get("text"), str), f"{where}.cause.text", "text")
    fix = data.get("fix")
    _require(isinstance(fix, dict), "fix", "an object")
    _stat(fix.get("number"), "fix.number")
    for i, file in enumerate(_list(fix.get("files"), "fix.files")):
        where = f"fix.files[{i}]"
        _require(isinstance(file, dict) and isinstance(file.get("path"), str), where, "a path")
        _require(all(isinstance(line, str) for line in _list(file.get("added"), f"{where}.added")), f"{where}.added", "lines of text")
    prove = data.get("prove")
    _require(isinstance(prove, dict), "prove", "an object")
    _before_after_scores(prove.get("heldOut"), "prove.heldOut")
    _before_after_scores(prove.get("area"), "prove.area")
    _require(isinstance(prove["area"].get("name"), str), "prove.area.name", "text")
    if "heldOutOutcome" in data:
        _require(data["heldOutOutcome"] in ("Tests", "Gate", "TestsAndGate"), "heldOutOutcome", "Tests, Gate or TestsAndGate")
    for i, row in enumerate(_list(data.get("trustMap"), "trustMap")):
        where = f"trustMap[{i}]"
        _require(isinstance(row, dict) and isinstance(row.get("area"), str), where, "an area")
        _require(isinstance(row.get("measurements"), dict), f"{where}.measurements", "an object")
        for state in FIX_STATES:
            _measurement(row["measurements"].get(state), f"{where}.measurements.{state}")
    pr_check = data.get("prCheck")
    _stats(pr_check, "prCheck", ("before", "after"))
    _require(isinstance(pr_check.get("area"), str), "prCheck.area", "text")
    _index_rows(data)
    _stats(data.get("causeLibrary"), "causeLibrary", ("causes", "repositories"))
    return data


def _index_rows(data: dict) -> None:
    for i, row in enumerate(_list(data.get("indexRows"), "indexRows")):
        where = f"indexRows[{i}]"
        _require(isinstance(row, dict), where, "an object")
        _text_stat(row.get("repository"), f"{where}.repository")
        _score(row.get("attempts"), f"{where}.attempts")
        _stat(row.get("costPerAttempt"), f"{where}.costPerAttempt")
        cause = row.get("mainCause")
        _require(isinstance(cause, dict) and cause.get("kind") in ("Pending", "Counted", "NoneCounted"),
                 f"{where}.mainCause", "kind Pending, Counted or NoneCounted")
        if cause["kind"] == "Counted":
            _require(isinstance(cause.get("text"), str), f"{where}.mainCause.text", "text")
        source = row.get("source")
        _require(isinstance(source, dict) and source.get("kind") in ("Pending", "Measured"), f"{where}.source",
                 "kind Pending or Measured")
        if source["kind"] == "Measured":
            for key in ("run", "label", "lastAttemptAt", "taskFilesSha256"):
                _require(isinstance(source.get(key), str) and source[key], f"{where}.source.{key}", "text")
            for key in ("models", "efforts", "claudeCode"):
                _require(bool(source.get(key)) and all(isinstance(v, str) for v in _list(source[key], key)),
                         f"{where}.source.{key}", "a list of text, not empty")
            _require(_is_whole(source.get("attemptsPerTask")) and source["attemptsPerTask"] > 0,
                     f"{where}.source.attemptsPerTask", "a whole number above 0")
            _require(source.get("cluster") in ("Counted", "NoCountedCause", "EarlierRule", "NotClustered"),
                     f"{where}.source.cluster", "Counted, NoCountedCause, EarlierRule or NotClustered")
            setup = source.get("setup")
            _require(isinstance(setup, dict) and setup.get("kind") in ("Current", "Older"), f"{where}.source.setup",
                     "kind Current or Older")


def validate_index(data) -> dict:
    """The engine's index file, `IndexFile` in site/src/data/run.ts: only `indexRows`, and every row with its source."""
    _require(isinstance(data, dict) and set(data) == {"indexRows"}, "index", "an object with indexRows only")
    _index_rows(data)
    for i, row in enumerate(data["indexRows"]):
        _require(row["source"]["kind"] == "Measured", f"indexRows[{i}].source", "kind Measured")
    return data


def load_index(path: Path) -> dict:
    try:
        return validate_index(json.loads(path.read_text()))
    except json.JSONDecodeError as e:
        raise ResultInvalid(f"not JSON: {e}") from None


def load(path: Path) -> RunData:
    try:
        return validate(json.loads(path.read_text()))
    except json.JSONDecodeError as e:
        raise ResultInvalid(f"not JSON: {e}") from None
