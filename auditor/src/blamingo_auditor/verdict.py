"""The verdict of a sealed suite on a change, and what the coding agent is told about it."""

import ast
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path

from blamingo_auditor.canary import leaks, quoted_test_lines
from blamingo_auditor.runner import RunCause, Runner, RunResult, RunState, TestOutcome
from blamingo_auditor.testwriter import behaviour_of, collected_tests
from blamingo_auditor.vault import SealedSuite


class VerdictState(StrEnum):
    Passed = "Passed"
    Failed = "Failed"
    CouldNotRun = "CouldNotRun"
    TimedOut = "TimedOut"


class VerdictCause(StrEnum):
    """Why the verdict is what it is, by name and with nothing of a test, so a reader of the open result can tell the
    change's doing from the setup's without the run's detail (issue #472). The certificate binds it.

    Ran: the run completed (Passed, and Failed).
    The change's doing, since the seal ran the same suite on the base with the same runner:
    CollectionFailedOnChange (CouldNotRun): a sealed file could not be collected, or no test was, with the run's
    program started (under the split runner, the collection subject answered its first request and its wire held).
    The seal checks the suite collects on the base. A syntax error, a removed name, a missing import, and an import of
    a third-party module the image lacks (a dependency the change adds: the image is built from the base's lock
    files) all end here.
    CollectionTimeLimit (CouldNotRun): while the sealed files were collected, the change's code, an import of it,
    did not answer within the time limit of one request, the subject having answered its first request. It is told
    apart from TestsTimeLimit, which is the whole run's limit and a TimedOut.
    TestSkippedOnChange (CouldNotRun): the run completed with a sealed test skipped and none failed; a test skipped on
    the base is the seal's fault NeverRunsHere.
    TestsTimeLimit (TimedOut): the run was stopped at the sealed tests' own time limit while they ran.
    The setup's:
    CallbacksBeyondLimit (CouldNotRun, split runner): the judge could not serve the change: it called a function of a
    sealed test from more of its own threads at once than the judge serves, or such a call still ran after its test
    ended and could not be stopped, so the later tests were not run. A correct worker pool can do it, and one process
    would serve it, so it is never the change's (issue #625); a test that already failed keeps the verdict Failed.
    SubjectDidNotStart (CouldNotRun, TimedOut): the program that runs the change's code did not start, or did not
    answer its first request, which runs none of the change's code; as TimedOut, the run was stopped while it started.
    WireBroken (CouldNotRun): the collection subject started and then broke the wire: it exited, closed its output or
    wrote a line that is not the wire's. A container that is killed does it, and so does a change that exits or
    writes on the wire while it is imported; the judge cannot tell these apart.
    WorkspaceUnusable (CouldNotRun): the workspace is not a folder or cannot be copied.
    TestFilePathRefused (CouldNotRun): a sealed file's path is refused; the seal ran the same paths.
    RunnerFault (CouldNotRun): the runner failed in any other way: its program ended in a way that is not pytest's,
    wrote no results or no outcome for a test, or a runner that names no cause could not run.
    NotGiven: no cause is named, as in a certificate issued before this check.
    """

    Ran = "Ran"
    CollectionFailedOnChange = "CollectionFailedOnChange"
    CollectionTimeLimit = "CollectionTimeLimit"
    TestSkippedOnChange = "TestSkippedOnChange"
    TestsTimeLimit = "TestsTimeLimit"
    CallbacksBeyondLimit = "CallbacksBeyondLimit"
    SubjectDidNotStart = "SubjectDidNotStart"
    WireBroken = "WireBroken"
    WorkspaceUnusable = "WorkspaceUnusable"
    TestFilePathRefused = "TestFilePathRefused"
    RunnerFault = "RunnerFault"
    NotGiven = "NotGiven"


# The cause of a CouldNotRun run by its RunCause; any other is RunnerFault.
COULD_NOT_RUN_CAUSES = {
    RunCause.TestsNotCollected: VerdictCause.CollectionFailedOnChange,
    RunCause.CollectionTimeLimit: VerdictCause.CollectionTimeLimit,
    RunCause.CallbacksBeyondLimit: VerdictCause.CallbacksBeyondLimit,
    RunCause.SubjectDidNotStart: VerdictCause.SubjectDidNotStart,
    RunCause.WireBroken: VerdictCause.WireBroken,
    RunCause.WorkspaceUnusable: VerdictCause.WorkspaceUnusable,
    RunCause.TestFilePathRefused: VerdictCause.TestFilePathRefused,
}
# The cause of a TimedOut run by its RunCause; any other is TestsTimeLimit, since a runner stops a run at the time
# limit it was given (`runner.Runner.run`).
TIMED_OUT_CAUSES = {RunCause.SubjectDidNotStart: VerdictCause.SubjectDidNotStart}


@dataclass(frozen=True)
class Verdict:
    """What the sealed tests say of one change.

    `failed_behaviours` holds the behaviour (see `testwriter`) of every test that is Failed or Errored, in the order
    of their test ids, and is empty unless the state is Failed.
    `outcomes` is the run's outcome per test id.
    `detail` is the run's `detail`, as `decide` received it, so a person can tell why a run could not run.
    It may quote the sealed tests, so it is never shown to a coding agent, and `feedback` never includes it.
    `skipped_behaviours` holds the behaviour of every test with a case that is Skipped, in the order of their test ids,
    each once, in every state where the run completed (decision 214).
    `files_opened` is the run's `RunResult.files_opened` when the state is Passed, which the deliberate edits read
    (issue #467), and None otherwise.
    `cause` says why the state is what it is (issue #472); `decide` always names one.
    `run_cause` is the run's own `RunResult.cause` for a CouldNotRun or TimedOut that the run itself ended, which
    `gives_the_attempt_back` reads, since `cause` folds several of them into RunnerFault; NotGiven otherwise.
    """

    state: VerdictState
    failed_behaviours: tuple[str, ...]
    outcomes: Mapping[str, TestOutcome]
    detail: str = ""
    skipped_behaviours: tuple[str, ...] = ()
    files_opened: frozenset[str] | None = None
    cause: VerdictCause = VerdictCause.NotGiven
    run_cause: RunCause = RunCause.NotGiven


# The endings of a run after which the judge gives the task's attempt back (issue #670). The change cannot bring any
# of them about, so the ending tells it nothing of the sealed tests, and a change that ends runs so on purpose gets only
# runs that judged nothing, as AgreedShapeMissing gives (decision 214):
# JudgeSideNotIsolated ends the run before anything of it runs.
# WorkspaceUnusable is a copy of the workspace that failed, made before any code of the change runs, or under the split
# runner from a folder that no process of the run can write.
# SubjectDidNotStart, as CouldNotRun, is a subject whose program did not start or did not answer its first request,
# which runs none of the change's code; the limits of each subject's container keep an earlier one from causing it
# (`split_runner.DockerTransport`).
# Every other ending spends the attempt: the change can steer it by what a sealed test gives it, so a free one would
# tell it about the tests. It breaks the wire or holds callbacks open (WireBroken, CallbacksBeyondLimit); it makes a
# link on a sealed file's path (TestFilePathRefused); its code in the judge's process ends it under the container
# runner (RunnerFailed); it makes the run long until a subject that starts meets the run's limit (SubjectDidNotStart
# as TimedOut).
ATTEMPT_GIVEN_BACK_CAUSES = frozenset({RunCause.JudgeSideNotIsolated, RunCause.WorkspaceUnusable, RunCause.SubjectDidNotStart})


def gives_the_attempt_back(verdict: Verdict) -> bool:
    """Whether the run ended for a fault of the setup that the change cannot bring about (ATTEMPT_GIVEN_BACK_CAUSES)."""
    return verdict.state is VerdictState.CouldNotRun and verdict.run_cause in ATTEMPT_GIVEN_BACK_CAUSES


@dataclass(eq=False)
class FeedbackLeak(Exception):
    """The feedback would have shown the agent part of the seal. `leaked` holds each such part."""

    leaked: tuple[str, ...]


def decide(suite: SealedSuite, workspace: Path, runner: Runner, timeout_s: float) -> Verdict:
    """Run the suite's files on the workspace with one call of `runner.run`, every test to the last, and decide with
    `decide_run`. A verdict never comes from a run stopped at its first failing test (issue #601)."""
    return decide_run(suite, runner.run(workspace, suite.files, timeout_s))


def decide_run(suite: SealedSuite, result: RunResult) -> Verdict:
    """Decide from one run of the suite's files.

    Passed: the run is Completed and every test Passed.
    Failed: the run is Completed and at least one test is Failed or Errored.
    A Skipped test is neither a pass nor a failure (decision 214): it is named in `skipped_behaviours` and never in
    `failed_behaviours`. A completed run with no test Failed or Errored and at least one Skipped is CouldNotRun, since
    a sealed test did not run; with one Failed or Errored too it is Failed.
    A test function of the suite that the run did not report did not show its behaviour, so it counts as Errored and
    is added to the verdict's outcomes as such: a change cannot pass by keeping a sealed test out of the run.
    CouldNotRun and TimedOut: the run ended in that state. A run that did not complete is never Failed, but for one
    that could not go on after a test of the suite had already Failed or Errored in it (the split runner keeps those
    outcomes when a later test's subject does not start): that verdict is Failed with those tests' behaviours.
    CouldNotRun also when a completed run reports no test, or a test that is not Passed and is not one of the suite's
    test functions, because then no behaviour can be told for it.
    Every test function of the suite is expected to carry a docstring, as `write_tests` and the `seal` command ensure.
    The cause (VerdictCause) is Ran for Passed and Failed; for a run that did not complete, the one of
    COULD_NOT_RUN_CAUSES or TIMED_OUT_CAUSES for the run's cause; TestSkippedOnChange for a skipped test; and
    RunnerFault for a completed run that reports no test or a test not of the suite.
    """
    match result.state:
        case RunState.CouldNotRun:
            # Read only when tests ran: a run that could not run may be of a suite that does not even parse.
            if result.outcomes:
                behaviours = _behaviours(suite)
                ran = {test_id: outcome for test_id, outcome in result.outcomes.items()
                       if _function_id(test_id) in behaviours}
                failed = _behaviours_of(ran, behaviours, (TestOutcome.Failed, TestOutcome.Errored))
                if failed:
                    skipped = _behaviours_of(ran, behaviours, (TestOutcome.Skipped,))
                    return Verdict(VerdictState.Failed, failed, result.outcomes, result.detail, skipped,
                                   cause=VerdictCause.Ran)
            cause = COULD_NOT_RUN_CAUSES.get(result.cause, VerdictCause.RunnerFault)
            return Verdict(VerdictState.CouldNotRun, (), result.outcomes, result.detail, cause=cause,
                           run_cause=result.cause)
        case RunState.TimedOut:
            cause = TIMED_OUT_CAUSES.get(result.cause, VerdictCause.TestsTimeLimit)
            return Verdict(VerdictState.TimedOut, (), result.outcomes, result.detail, cause=cause, run_cause=result.cause)
    if not result.outcomes:
        # A completed run with no test in it has shown nothing, so it may not pass the change.
        return Verdict(VerdictState.CouldNotRun, (), result.outcomes, result.detail, cause=VerdictCause.RunnerFault)
    behaviours = _behaviours(suite)
    unknown = [
        test_id for test_id, outcome in result.outcomes.items()
        if outcome != TestOutcome.Passed and _function_id(test_id) not in behaviours
    ]
    if unknown:
        return Verdict(VerdictState.CouldNotRun, (), result.outcomes, result.detail, cause=VerdictCause.RunnerFault)
    reported = {_function_id(test_id) for test_id in result.outcomes}
    outcomes = {
        **result.outcomes,
        **{test_id: TestOutcome.Errored for test_id in behaviours if test_id not in reported},
    }
    # The cases of one parametrised test share its docstring, so the sentence is told once.
    failed = _behaviours_of(outcomes, behaviours, (TestOutcome.Failed, TestOutcome.Errored))
    skipped = _behaviours_of(outcomes, behaviours, (TestOutcome.Skipped,))
    if failed:
        return Verdict(VerdictState.Failed, failed, outcomes, result.detail, skipped, cause=VerdictCause.Ran)
    if skipped:
        return Verdict(VerdictState.CouldNotRun, (), outcomes, result.detail, skipped, cause=VerdictCause.TestSkippedOnChange)
    return Verdict(VerdictState.Passed, (), outcomes, result.detail, files_opened=result.files_opened, cause=VerdictCause.Ran)


def _behaviours_of(
    outcomes: Mapping[str, TestOutcome], behaviours: Mapping[str, str], wanted: tuple[TestOutcome, ...],
) -> tuple[str, ...]:
    test_ids = sorted(test_id for test_id, outcome in outcomes.items() if outcome in wanted)
    return tuple(dict.fromkeys(behaviours[_function_id(test_id)] for test_id in test_ids))


def feedback(verdict: Verdict, suite: SealedSuite) -> str:
    """Return what the coding agent is told: the verdict's failed behaviours, one per line, and nothing else.

    A verdict with no failed behaviour gives the empty text.
    Raises FeedbackLeak when the text would contain the name of one of the suite's test functions, the path of one
    of its files, its canary, or a line of its files that lies outside a docstring (as `canary.quoted_test_lines`
    compares lines).
    """
    text = "\n".join(verdict.failed_behaviours)
    if not text:
        return ""
    leaked = _leaked(text, suite)
    if leaked:
        raise FeedbackLeak(leaked)
    return text


def seal_faults(suite: SealedSuite) -> tuple[str, ...]:
    """Return the parts of the seal that the behaviour sentences of the suite's test functions would show.

    These are the parts `feedback` would refuse for a verdict that failed every test of the suite: a test function's
    name, a file's path, the canary, or a line of a file outside a docstring, each once, in the order `feedback` lists
    them in `FeedbackLeak.leaked`.
    A suite whose sentences show nothing gives the empty tuple.
    """
    behaviours = _behaviours(suite)
    text = "\n".join(dict.fromkeys(behaviours[test_id] for test_id in sorted(behaviours)))
    if not text:
        return ()
    return _leaked(text, suite)


def _leaked(text: str, suite: SealedSuite) -> tuple[str, ...]:
    names = sorted({node.name for _, _, node in _test_functions(suite)})
    leaked = [
        *(name for name in names if name in text),
        *(path for path in sorted(suite.files) if path in text),
        *leaks(text, [suite.canary]),
        *quoted_test_lines(text, _without_docstrings(suite)),
    ]
    return tuple(dict.fromkeys(leaked))


_PARAMETERS = re.compile(r"\[.*\]$")


def _function_id(test_id: str) -> str:
    """The test id of the function a reported case belongs to, without a parametrised case's parameters."""
    return _PARAMETERS.sub("", test_id)


def _test_functions(suite: SealedSuite) -> Iterator[tuple[str, tuple[str, ...], ast.FunctionDef | ast.AsyncFunctionDef]]:
    for path in sorted(suite.files):
        for names, node in collected_tests(ast.parse(suite.files[path])):
            yield path, names, node


def _behaviours(suite: SealedSuite) -> dict[str, str]:
    return {"::".join((path, *names)): behaviour_of(node) for path, names, node in _test_functions(suite)}


def _without_docstrings(suite: SealedSuite) -> SealedSuite:
    """The suite with every docstring line blanked, so the behaviour sentences are not taken for quoted test lines."""
    files = {}
    for path, source in suite.files.items():
        lines = source.splitlines()
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef) and ast.get_docstring(node) is not None:
                docstring = node.body[0]
                for number in range(docstring.lineno - 1, docstring.end_lineno):
                    lines[number] = ""
        files[path] = "\n".join(lines)
    return replace(suite, files=files)
