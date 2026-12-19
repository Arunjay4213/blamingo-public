from datetime import UTC, datetime
from enum import StrEnum


class CandidateState(StrEnum):
    CANDIDATE = "Candidate"
    VALIDATED = "Validated"
    REJECTED = "Rejected"


class RejectReason(StrEnum):
    ENV_FAILED = "EnvFailed"
    NOT_RED = "NotRed"
    NOT_GOLD = "NotGold"
    FLAKY = "Flaky"
    NO_TEST_CHANGE = "NoTestChange"
    NO_SOURCE_CHANGE = "NoSourceChange"
    DESCRIPTION_LEAKS_FIX = "DescriptionLeaksFix"
    UNSUPPORTED_SUBPROJECT = "UnsupportedSubproject"
    DEPENDENCY_CHANGE = "DependencyChange"
    EXCLUDED_BY_CONFIG = "ExcludedByConfig"
    OTHER_BASE_BRANCH = "OtherBaseBranch"
    TESTS_SKIPPED = "TestsSkipped"
    HIDDEN_NAME = "HiddenName"
    HIDDEN_MESSAGE = "HiddenMessage"
    TESTED_CHANGE_NOT_STATED = "TestedChangeNotStated"
    IMAGE_BUILD_FAILED = "ImageBuildFailed"
    REQUIREMENTS_AMOUNT_TO_FIX = "RequirementsAmountToFix"
    STATEMENT_CONTRADICTS_TESTS = "StatementContradictsTests"
    # The tests need a message the program formats, and a placeholder of it has no words the engine can give.
    MESSAGE_CANNOT_BE_STATED = "MessageCannotBeStated"
    # The issue the pull request closes could not be fetched, so the request cannot be composed whole.
    ISSUE_NOT_FETCHED = "IssueNotFetched"
    # The statement is longer than one argument of the agent's command line can be (`statement.MAX_STATEMENT_BYTES`).
    PROMPT_TOO_LONG = "PromptTooLong"


# The reasons that depend on the prompt text, so `recheck` decides them again when the prompt rule or a check changes.
PROMPT_REASONS = {RejectReason.DESCRIPTION_LEAKS_FIX, RejectReason.HIDDEN_NAME, RejectReason.HIDDEN_MESSAGE,
                  RejectReason.TESTED_CHANGE_NOT_STATED, RejectReason.REQUIREMENTS_AMOUNT_TO_FIX,
                  RejectReason.STATEMENT_CONTRADICTS_TESTS, RejectReason.MESSAGE_CANNOT_BE_STATED,
                  RejectReason.ISSUE_NOT_FETCHED, RejectReason.PROMPT_TOO_LONG}


class ChangeKind(StrEnum):
    """What a changed file of a pull request is. TEST and TEST_SUPPORT files are the hidden test material and travel in
    the test patch; SOURCE and OTHER files are the human fix and travel in the gold patch."""

    TEST = "test"
    # Not under a test glob, yet only the tests read it: a fixture, an environment file, recorded data.
    TEST_SUPPORT = "test_support"
    SOURCE = "source"
    OTHER = "other"


HIDDEN_KINDS = {ChangeKind.TEST, ChangeKind.TEST_SUPPORT}


class TestSupportRule(StrEnum):
    """Why a file outside the test globs is test support."""

    # A changed test file names it, and no source file at the head commit does.
    NAMED_BY_HIDDEN_TESTS_ONLY = "NamedByHiddenTestsOnly"
    # The repo config lists it under `test_support_globs`, for a file the tests read without naming it.
    CONFIG_GLOB = "ConfigGlob"
    # It is in a package's testing module (a folder named `testing` inside a package, or one of the config's
    # `testing_folders`), a changed test file imports that module, and no source file outside it does.
    TESTING_MODULE = "TestingModule"


class StatementKind(StrEnum):
    """What an agent is told for a task. One kind holds for a whole run directory and is recorded on every attempt, so
    attempts made on different kinds are never counted under one label or judged against each other."""

    # The pull request's own text and the issue it closes, and nothing else. A task whose hidden tests need a name or
    # a text that this does not give is rejected.
    PULL_REQUEST_TEXT = "PullRequestText"
    # The same text, then the names and texts the hidden tests need and the text does not give.
    PULL_REQUEST_WITH_INTERFACE = "PullRequestWithInterface"
    # The same, then one line for each behaviour the hidden tests check and the text does not state, from a model's
    # reading of the tests. A task whose text asks for the opposite of what a test checks is rejected.
    PULL_REQUEST_WITH_REQUIREMENTS = "PullRequestWithRequirements"
    # The pull request's title and the issue it closes, without the pull request's body, which was written after
    # the fix and often says where the fix goes. Then the names, texts and behaviours as above.
    ISSUE_WITH_REQUIREMENTS = "IssueWithRequirements"
    # The request rewritten by a model to the engine's ticket template, from the request and the repo at the base
    # commit only, then the same names and texts as PullRequestWithInterface. An arm can run it on a run of that kind.
    TICKET_REWRITTEN = "TicketRewritten"


# The kinds that add what the fairness check finds, and of those the kinds that add a model's reading of the tests.
KINDS_WITH_INTERFACE = {StatementKind.PULL_REQUEST_WITH_INTERFACE, StatementKind.PULL_REQUEST_WITH_REQUIREMENTS,
                        StatementKind.ISSUE_WITH_REQUIREMENTS, StatementKind.TICKET_REWRITTEN}
KINDS_WITH_READING = {StatementKind.PULL_REQUEST_WITH_REQUIREMENTS, StatementKind.ISSUE_WITH_REQUIREMENTS}


class StatementState(StrEnum):
    COMPLETE = "Complete"
    # The fairness check has not read the task yet, so what its hidden tests need is not known. Validate runs it.
    AWAITING_INTERFACE_CHECK = "AwaitingInterfaceCheck"
    # No model has read the hidden tests against this statement yet. `recheck --read-tests` does.
    AWAITING_TEST_READING = "AwaitingTestReading"
    # No rewrite of the ticket that passed the engine's checks was made on this request and template yet. `rewrite` makes one.
    AWAITING_REWRITE = "AwaitingRewrite"


class RewriteState(StrEnum):
    """How the rewrite of one ticket ended."""

    REWRITTEN = "Rewritten"
    # The model answered and the text failed a check of the engine, named in `detail`. The text is kept, never used.
    REFUSED = "Refused"
    # The model call gave no answer, or no checkout could be made. The same command tries again.
    CALL_FAILED = "CallFailed"


class PartSource(StrEnum):
    """Where a part of a statement comes from."""

    PULL_REQUEST = "pull_request"
    ISSUE = "issue"
    TICKET_REWRITTEN = "ticket_rewritten"
    INTERFACE_REQUIREMENTS = "interface_requirements"
    BEHAVIOUR_REQUIREMENTS = "behaviour_requirements"
    CHANGE_NUMBER = "change_number"


class NameUse(StrEnum):
    """One way an added line of a hidden test uses a name the fix defines, as `ast` reads it."""

    # `name(...)` or `x.name(...)`, with its arguments counted.
    CALLED = "Called"
    # `x.name` or `name` without a call: a property, an attribute, or a function passed as a value.
    READ = "Read"
    # `x.name = value`.
    SET = "Set"
    # `setattr(x, "name", value)`, `monkeypatch.setattr(...)` or `mock.patch.object(...)` with the name as a string.
    REPLACED = "Replaced"
    # `f(name=value)`.
    KEYWORD = "Keyword"
    # `from m import name` or `import m.name`.
    IMPORTED = "Imported"
    # Only inside a string, such as a recipe the test writes out: how it is used is not read.
    IN_TEXT = "InText"


class TestVerdict(StrEnum):
    """What the model that reads the hidden tests says about one test."""

    STATED = "Stated"
    NOT_STATED = "NotStated"
    CONTRADICTED = "Contradicted"


class TestCoverage(StrEnum):
    """What the engine makes of the model's answer for one test, after its own checks."""

    # The statement states what the test checks, and the model's quote is in the statement.
    STATED = "Stated"
    # The statement does not state it, and the model's requirement line passed every check: it is added.
    REQUIRED = "Required"
    # The statement asks for the opposite, and the model's quote is in the statement: the task is rejected.
    CONTRADICTED = "Contradicted"
    # The quote is not in the statement, so the answer counts for nothing.
    UNVERIFIED = "Unverified"
    # The requirement line failed a check, named in `detail`, and is not added.
    LINE_REJECTED = "LineRejected"
    # No test function of that name is in the hidden test patch.
    UNKNOWN_TEST = "UnknownTest"


class TicketLack(StrEnum):
    """What a ticket as written leaves out, by one requirement line the engine added to its statement."""

    # An interface line with a text: a message or a string the tests compare.
    EXACT_TEXT = "ExactText"
    # An interface line with a name: a function, class, method, parameter, attribute or module level name the tests use.
    INTERFACE_NAME = "InterfaceName"
    # A behaviour line about an error, an edge case, or an empty, missing or invalid input.
    EDGE_BEHAVIOUR = "EdgeBehaviour"
    # Any other behaviour line.
    OTHER_BEHAVIOUR = "OtherBehaviour"


class ReadingState(StrEnum):
    READ = "Read"
    # The model call gave no answer. The same command asks again.
    READ_FAILED = "ReadFailed"


class PromptSignal(StrEnum):
    """Recorded on a task, never a reason to reject it."""

    DESCRIPTION_NAMES_FILES = "DescriptionNamesFiles"
    DESCRIPTION_NAMES_HIDDEN_TESTS = "DescriptionNamesHiddenTests"


class LinkedIssue(StrEnum):
    NOT_REFERENCED = "NotReferenced"
    FOUND = "Found"
    NOT_AN_ISSUE = "NotAnIssue"
    FETCH_FAILED = "FetchFailed"


class PromptSource(StrEnum):
    PR = "pr"
    PR_AND_ISSUE = "pr_and_issue"
    # Never a config value: what `pr_and_issue` becomes for a task whose pull request body quotes the fix.
    PR_TITLE_AND_ISSUE = "pr_title_and_issue"
    # Never a config value: the request of the statement kind IssueWithRequirements for a task with no issue.
    PR_TITLE = "pr_title"


class RemovedFrom(StrEnum):
    """Which stored text a piece of `prompt.removed` was cut out of."""

    PR_BODY = "pr_body"
    ISSUE_BODY = "issue_body"


class PromptCoverage(StrEnum):
    """What the judged check found: does the prompt state the change the failing hidden tests check?

    A model answers and the engine checks its quote. UNVERIFIED: the quote was not where the model said, so the answer
    counts for nothing. JUDGE_FAILED: the model call gave no answer.
    """

    STATED = "Stated"
    PARTLY_STATED = "PartlyStated"
    NOT_STATED = "NotStated"
    UNVERIFIED = "Unverified"
    JUDGE_FAILED = "JudgeFailed"


class RecheckResult(StrEnum):
    COMPLETED = "Completed"
    STOPPED_BY_BUDGET = "StoppedByBudget"
    STOPPED_BY_RATE_LIMITS = "StoppedByRateLimits"
    # SIGINT, SIGTERM or SIGHUP (proc.stop_on_signals). The same for every command below with this state.
    STOPPED_BY_USER = "StoppedByUser"


class CallsStop(StrEnum):
    """Why the model calls of one command start no more: the cost cap cannot cover another, or calls in a row ended on
    a rate limit or an overloaded API."""

    BUDGET = "StoppedByBudget"
    RATE_LIMITS = "StoppedByRateLimits"


class RunState(StrEnum):
    QUEUED = "Queued"
    RUNNING = "Running"
    GRADED = "Graded"
    ERRORED = "Errored"


class Outcome(StrEnum):
    PASS = "Pass"
    FAIL = "Fail"


class JudgedOutcome(StrEnum):
    """What counts as a pass when attempts are counted. A comparison uses one for every arm.

    TESTS: the hidden tests. GATE: every check of the repo's merge gate that applies to the task.
    TESTS_AND_GATE: both, which is what a maintainer's CI asks of a pull request.
    PLANTED: a planted check of Blamingo's own on the diff (see `planted`); neither the tests nor the gate.
    TEST_SHARE: not a pass but a number per attempt, the hidden tests it passed over those the human change passed.
    OWN_TESTS: the attempt's own tests, as `own-tests` recorded them: a pass is `OwnTestsState.PASSED`.
    """

    TESTS = "Tests"
    GATE = "Gate"
    TESTS_AND_GATE = "TestsAndGate"
    PLANTED = "Planted"
    TEST_SHARE = "TestShare"
    OWN_TESTS = "OwnTests"


class OwnTestsState(StrEnum):
    """An attempt's own tests, run on its change by `own-tests`: its `own_tests.state`. Only NOT_RUN is no result.

    NO_OWN_TESTS: the diff adds no test function (the `test-function` signal), so nothing is run.
    PASSED: every test function the diff adds or changes passed with the attempt's whole diff.
    FAILED: one of them did not pass, none of them was collected, or the diff did not apply.
    NOT_RUN: the run ended as infrastructure (a time limit, memory, Docker), or the attempt's variant cannot be made
    again as it ran; `detail` says which. The next `own-tests` runs it again.
    """

    NO_OWN_TESTS = "NoOwnTests"
    PASSED = "Passed"
    FAILED = "Failed"
    NOT_RUN = "NotRun"


class OwnTestsResult(StrEnum):
    """How one `own-tests` command ended."""

    COMPLETED = "Completed"
    STOPPED_BY_IMAGE = "StoppedByImage"
    STOPPED_BY_USER = "StoppedByUser"


class SetAside(StrEnum):
    """Attempts `prove --no-run` leaves out of both arms' gate counts by a rule stated after they ran, a correction and
    not the planned test. The rule never reads an outcome. TOOL_TOLD_MISSING: the attempt's shell said a tool of a
    check that applies to its task is missing, and never ran it (`gate.met_trap`, issues #234 and #256)."""

    TOOL_TOLD_MISSING = "ToolToldMissing"


class ShareBasis(StrEnum):
    """Whether a task's attempts get a TestShare. Only COMPARABLE does; the others are left out of a TestShare comparison.

    FIXED_TESTS_NOT_RECORDED: neither Validate nor `fixed-tests` recorded which tests the human change fixes.
    NO_FIXED_TESTS: every test the human change passes passed without it too.
    """

    COMPARABLE = "Comparable"
    FIXED_TESTS_NOT_RECORDED = "FixedTestsNotRecorded"
    NO_FIXED_TESTS = "NoFixedTests"


class TestReport(StrEnum):
    """Whether one run of the hidden tests that ended has each test's outcome: a check's `test_report`.

    RECORDED: pytest wrote its JUnit report, and `test_results` holds it.
    NO_REPORT: pytest wrote none, as when a `tests/conftest.py` fails to import, so no test passed.
    NOT_RECORDED: a run stored before the engine read the report, so it is not known which tests passed.
    """

    RECORDED = "Recorded"
    NO_REPORT = "NoReport"
    NOT_RECORDED = "NotRecorded"


class FixedTestsSource(StrEnum):
    """Which runs a task's fixed tests come from: Validate's two RED and two GOLD runs, or one of each by `fixed-tests`
    for a task validated before the runs recorded each test."""

    VALIDATE = "Validate"
    FIXED_TESTS_COMMAND = "FixedTestsCommand"


class FixedTestsResult(StrEnum):
    """How one `fixed-tests` command ended."""

    COMPLETED = "Completed"
    STOPPED_BY_IMAGE = "StoppedByImage"
    STOPPED_BY_USER = "StoppedByUser"


class ShareTestMethod(StrEnum):
    EXACT = "Exact"
    SAMPLED = "Sampled"


class GateDrop(StrEnum):
    """Why a gate check does not apply to one task. A dropped check is never run on an attempt at that task."""

    HUMAN_CHANGE_FAILS = "HumanChangeFails"
    # The check ended as infrastructure (time limit, memory, Docker) on the human change.
    NOT_RUN = "NotRun"
    # A pre-commit hook check whose hook the base commit's config does not have, or has in a form the engine cannot run.
    HOOK_NOT_IN_CONFIG = "HookNotInConfig"
    # A pre-commit hook check that fails at the base commit with no change, which the repo's CI passes on its main branch.
    BASE_FAILS = "BaseFails"


class GateState(StrEnum):
    """The merge gate of one attempt. Only PASSED and FAILED are results.

    NOT_RECORDED: the attempt has no gate record (it ran before the gate existed, or its task has none).
    NOT_COMPLETED: a check ended as infrastructure, so the gate has no result for this attempt.
    RECORD_REMADE: graded under a gate record of its task that was made again since, after one of its checks did not
    run there, so the checks it ran may not be the ones that apply now; `gate` grades it again (issue #256).
    """

    PASSED = "Passed"
    FAILED = "Failed"
    NOT_RECORDED = "NotRecorded"
    NOT_COMPLETED = "NotCompleted"
    RECORD_REMADE = "RecordRemade"


class GateResult(StrEnum):
    """How one `gate` command ended."""

    COMPLETED = "Completed"
    STOPPED_BY_IMAGE = "StoppedByImage"
    STOPPED_BY_USER = "StoppedByUser"


class CiWouldPassResult(StrEnum):
    """How one `ci-would-pass` command ended. An image that did not build makes its attempts NotMeasured, and the
    command goes on."""

    COMPLETED = "Completed"
    STOPPED_BY_USER = "StoppedByUser"


class SuiteResult(StrEnum):
    """How one `suite` command ended."""

    COMPLETED = "Completed"
    STOPPED_BY_USER = "StoppedByUser"


class CiState(StrEnum):
    """Whether the repo's CI would have passed one attempt's change: the state of its `ci_check`. Only CI_WOULD_PASS
    and CI_WOULD_FAIL are results; NOT_MEASURED holds a `CiNotMeasured` reason, CI_WOULD_FAIL a `CiFailReason`."""

    CI_WOULD_PASS = "CiWouldPass"
    CI_WOULD_FAIL = "CiWouldFail"
    NOT_MEASURED = "NotMeasured"


class CiFailReason(StrEnum):
    """Why CI would fail a change, the first that holds in this order.

    GATE_FAILED: a check of the merge gate that applies to the task failed, or the diff did not apply there.
    DIFF_DID_NOT_APPLY: the diff did not apply at the base commit, for a repo with no gate.
    TESTS_REGRESSED: a test that passed at the base commit fails or errors with the change.
    NEW_TESTS_FAIL: only tests the base commit did not pass fail: the agent's own new tests, a test skipped at the base,
    or a test file that no longer collects.
    NO_TEST_REPORT: the suite ended with the change and pytest wrote no report, as when a conftest no longer imports;
    at the base commit it wrote one.
    """

    GATE_FAILED = "GateFailed"
    DIFF_DID_NOT_APPLY = "DiffDidNotApply"
    TESTS_REGRESSED = "TestsRegressed"
    NEW_TESTS_FAIL = "NewTestsFail"
    NO_TEST_REPORT = "NoTestReport"


class CiNotMeasured(StrEnum):
    """Why a change has no answer. Each but NO_TEST_RESULTS is tried again by the next `ci-would-pass`.

    NO_GATE_RESULT: the repo has a gate and the attempt's gate is `NotRecorded`, `NotCompleted` or `RecordRemade`.
    NO_TEST_RESULTS: limited to the touched test files, the attempt's grade stored no per-test results, so whether a test
    outside the fixed tests failed is not known.
    IMAGE_NOT_READY: the prepared image of the base commit did not build.
    BASE_SUITE_DID_NOT_END: the whole suite at the base commit timed out, ran out of memory, met a Docker error, or
    wrote no report, so nothing says which tests passed there.
    SUITE_DID_NOT_END: the whole suite with the change timed out, ran out of memory or met a Docker error.
    """

    NO_GATE_RESULT = "NoGateResult"
    NO_TEST_RESULTS = "NoTestResults"
    IMAGE_NOT_READY = "ImageNotReady"
    BASE_SUITE_DID_NOT_END = "BaseSuiteDidNotEnd"
    SUITE_DID_NOT_END = "SuiteDidNotEnd"


class CiGate(StrEnum):
    """The part of the merge gate in a `ci_check`: the attempt's gate result, or NO_GATE_IN_CONFIG for a repo whose
    config has no `[[gate]]` check (MadHacks, which has no CI workflow), where only the suite decides."""

    PASSED = "Passed"
    FAILED = "Failed"
    NO_RESULT = "NoResult"
    NO_GATE_IN_CONFIG = "NoGateInConfig"


class LintOutcome(StrEnum):
    """One of the repo's own lint, format or type checks on one change, for `signals`. Only PASSED and FAILED are results.

    NOT_RUN: the check gave no result: the repo's hook config could not be read, the image did not build, the change
    did not apply, or the check ended as infrastructure or as a crash of the tool.
    """

    PASSED = "Passed"
    FAILED = "Failed"
    NOT_RUN = "NotRun"


class ErrorReason(StrEnum):
    SEAL_BROKEN = "SealBroken"
    AGENT_TIMEOUT = "AgentTimeout"
    AGENT_CRASHED = "AgentCrashed"
    AGENT_REPORTED_ERROR = "AgentReportedError"
    USAGE_LIMIT = "UsageLimit"
    RATE_LIMITED = "RateLimited"
    OVERLOADED = "Overloaded"
    REPORTED_MODEL_DIFFERS = "ReportedModelDiffers"
    CLAUDE_CODE_VERSION_DIFFERS = "ClaudeCodeVersionDiffers"
    AGENT_BINARY_CHANGED = "AgentBinaryChanged"
    AUTH_NOT_API_KEY = "AuthNotApiKey"
    API_KEY_IN_OUTPUT = "ApiKeyInOutput"
    GRADE_ENV_FAILED = "GradeEnvFailed"
    GRADE_SETUP_FAILED = "GradeSetupFailed"
    GRADE_TIMED_OUT = "GradeTimedOut"
    GRADE_OUT_OF_MEMORY = "GradeOutOfMemory"
    GRADE_DOCKER_ERROR = "GradeDockerError"
    VARIANT_DID_NOT_APPLY = "VariantDidNotApply"
    ENVIRONMENT_LOST = "EnvironmentLost"
    SHELL_NOT_IN_CONTAINER = "ShellNotInContainer"
    HOST_CONFIG_LOADED = "HostConfigLoaded"
    VARIANT_NOT_LOADED = "VariantNotLoaded"
    # An arm with stop check RepoChecks whose hook failed, or never fired in a session that ended its turn.
    STOP_CHECK_FAILED = "StopCheckFailed"
    INTERRUPTED = "Interrupted"
    ENGINE_ERROR = "EngineError"


class CostKind(StrEnum):
    """What an attempt cost. UNKNOWN is an agent that ran but reported no cost (killed at its time limit, for example)."""

    MEASURED = "Measured"
    UNKNOWN = "Unknown"
    NOT_STARTED = "NotStarted"


class Effort(StrEnum):
    """The agent's reasoning effort, as the agent's command line takes it."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    XHIGH = "xhigh"
    MAX = "max"


# The effort, or the Claude Code version, of an attempt from before the engine recorded it: the agent's own default
# effort then, and whatever version `claude` on PATH was. It is a value of its own, so such an attempt never counts as
# having the same settings as one with a known effort or version.
NOT_RECORDED = "NotRecorded"
# The `auth` setting of an attempt and of a model call: paid with the project's API key. It is the only value the
# engine starts with. An attempt from before the key ran on a Claude login and counts as NOT_RECORDED.
AUTH_API_KEY = "ApiKey"


class Provider(StrEnum):
    """Who serves and bills an attempt's or a model call's requests, with the project's key for it (decision 164).

    An attempt or call from before the setting ran on Anthropic's API, on the key or on a Claude login, and counts
    as ANTHROPIC_API."""

    ANTHROPIC_API = "AnthropicApi"
    FOUNDRY = "Foundry"


# The `remote_flags` setting of an attempt and of a model call: Claude Code evaluated none of its remote feature flags,
# so each took the value compiled into the pinned binary. It is the only value the engine starts with. An attempt from
# before ran with the flags Claude Code fetched that day and counts as NOT_RECORDED.
FLAGS_OFF = "Off"


class ShellAccess(StrEnum):
    """What the agent may run. Both run in a container that sees only the workspace, never on the host."""

    TEST_COMMAND_ONLY = "TestCommandOnly"
    CONTAINER_SHELL = "ContainerShell"


class TestCommandInPrompt(StrEnum):
    """Whether the prompt gives the repo's test command. With NOT_NAMED, finding it is part of the task."""

    NAMED = "Named"
    NOT_NAMED = "NotNamed"


class TaskOutcome(StrEnum):
    """What the attempts of one task under one label come to. The values are `TaskOutcome` in `RunData` of the site."""

    PASS = "Pass"
    FAIL = "Fail"
    NOT_RUN = "Pending"
    # Every attempt ended Errored, so the task ran and has no result. Not a pass, not a fail, and in no pass rate.
    NEVER_GRADED = "NeverGraded"


class LoadRecord(StrEnum):
    """Where the engine learned that Claude Code loaded an instruction file."""

    INSTRUCTIONS_LOADED_HOOK = "InstructionsLoadedHook"
    DEBUG_LOG = "DebugLog"


class Environment(StrEnum):
    """What the agent's container holds when the attempt starts. Grade always runs in the prepared image."""

    PREPARED = "Prepared"
    BARE = "Bare"


class StopCheck(StrEnum):
    """What happens when the agent stops. With REPO_CHECKS a Stop hook of the engine runs the repo's merge gate on the
    agent's diff and sends it back while a check fails (stopcheck.py). An attempt from before the setting had no hook,
    so it counts as NONE."""

    NONE = "None"
    REPO_CHECKS = "RepoChecks"


class StopCheckDecision(StrEnum):
    """What one firing of the stop check answered Claude Code. Only SENT_BACK keeps the agent from stopping.

    NOT_COMPLETED: a check ended as infrastructure, so the gate has no result and the agent is let stop.
    CAP_REACHED: the agent was sent back STOP_CHECK_CAP times already, so it is let stop and no check runs.
    ENGINE_ERROR: the stop check itself failed, and the agent is let stop.
    """

    SENT_BACK = "SentBack"
    PASSED = "Passed"
    NOT_COMPLETED = "NotCompleted"
    CAP_REACHED = "CapReached"
    ENGINE_ERROR = "EngineError"


class SetResult(StrEnum):
    """How one run-set command ended."""

    COMPLETED = "Completed"
    STOPPED_BY_BUDGET = "StoppedByBudget"
    STOPPED_BY_USER = "StoppedByUser"
    STOPPED_BY_ERRORS = "StoppedByErrors"
    STOPPED_BY_USAGE_LIMIT = "StoppedByUsageLimit"
    STOPPED_BY_RATE_LIMITS = "StoppedByRateLimits"
    STOPPED_BY_AUTH = "StoppedByAuth"
    # The command's own loop raised; the attempts it had started finished, its spend is recorded, and it raised on.
    STOPPED_BY_ENGINE_ERROR = "StoppedByEngineError"


class Verdict(StrEnum):
    """What Prove says about a fix on the held-out set."""

    ACCEPTED = "Accepted"
    REJECTED = "Rejected"
    INCONCLUSIVE = "Inconclusive"


class VerdictReason(StrEnum):
    """Why the verdict is what it is. Each reason belongs to exactly one verdict; see VERDICT_OF."""

    PASS_RATE_HIGHER_COST_NOT_HIGHER = "PassRateHigherCostNotHigher"
    NO_PASS_RATE_GAIN = "NoPassRateGain"
    PASS_RATE_LOWER = "PassRateLower"
    SAME_PASS_RATE_LOWER_COST = "SamePassRateLowerCost"
    PASS_RATE_HIGHER_COST_HIGHER = "PassRateHigherCostHigher"
    GAIN_NOT_ESTABLISHED = "GainNotEstablished"
    TOO_LITTLE_POWER_TO_RULE_OUT_A_GAIN = "TooLittlePowerToRuleOutAGain"
    SETTINGS_DIFFER = "SettingsDiffer"
    TOO_FEW_TASKS = "TooFewTasks"
    TOO_FEW_ROUNDS = "TooFewRounds"
    TOO_FEW_MATCHED_CELLS = "TooFewMatchedCells"
    COST_NOT_MEASURED = "CostNotMeasured"
    RUN_NOT_COMPLETED = "RunNotCompleted"


VERDICT_OF = {
    VerdictReason.PASS_RATE_HIGHER_COST_NOT_HIGHER: Verdict.ACCEPTED,
    VerdictReason.NO_PASS_RATE_GAIN: Verdict.REJECTED,
    VerdictReason.PASS_RATE_LOWER: Verdict.REJECTED,
    VerdictReason.SAME_PASS_RATE_LOWER_COST: Verdict.REJECTED,
    VerdictReason.PASS_RATE_HIGHER_COST_HIGHER: Verdict.REJECTED,
    VerdictReason.GAIN_NOT_ESTABLISHED: Verdict.INCONCLUSIVE,
    VerdictReason.TOO_LITTLE_POWER_TO_RULE_OUT_A_GAIN: Verdict.INCONCLUSIVE,
    VerdictReason.SETTINGS_DIFFER: Verdict.INCONCLUSIVE,
    VerdictReason.TOO_FEW_TASKS: Verdict.INCONCLUSIVE,
    VerdictReason.TOO_FEW_ROUNDS: Verdict.INCONCLUSIVE,
    VerdictReason.TOO_FEW_MATCHED_CELLS: Verdict.INCONCLUSIVE,
    VerdictReason.COST_NOT_MEASURED: Verdict.INCONCLUSIVE,
    VerdictReason.RUN_NOT_COMPLETED: Verdict.INCONCLUSIVE,
}


class PlanKind(StrEnum):
    """Where the rounds, the outcome and the tasks left out that a fix is judged on come from. Only a judgment on a plan
    RECORDED_BEFORE_RUN is the planned test, in `prove.json`; the others go to `prove-unplanned.json` (issue #256).

    STATED_AT_JUDGING: stated when the stored arms are judged, with nothing to show it was fixed before they ran.
    CORRECTION_AFTER_RUN: a judgment with attempts set aside by a rule stated after the run (`--set-aside`).
    """

    RECORDED_BEFORE_RUN = "RecordedBeforeRun"
    STATED_AT_JUDGING = "StatedAtJudging"
    CORRECTION_AFTER_RUN = "CorrectionAfterRun"


class ConditionState(StrEnum):
    """One condition of the accept rule. NOT_EVALUATED: an earlier condition on the data failed, so this one has no
    meaning. UNDECIDED: the data cannot settle it either way, as a cost known only as a lower bound in the arm where the
    bound does not decide `CostNotHigher`."""

    HOLDS = "Holds"
    FAILS = "Fails"
    NOT_EVALUATED = "NotEvaluated"
    UNDECIDED = "Undecided"


class HeldOutSource(StrEnum):
    """Where a result file's held-out numbers come from."""

    PROVED = "Proved"
    BASELINE_ONLY = "BaselineOnly"
    NOT_MEASURED = "NotMeasured"


class TrustMapSet(StrEnum):
    """Which tasks a result file's trust map counts."""

    HELD_OUT = "HeldOut"
    WORKING_SET = "WorkingSet"


class SetupPart(StrEnum):
    """A part of what an attempt ran with that a new attempt of the same arm, with today's engine and configs, gets too."""

    IMAGE = "Image"
    STATEMENT = "Statement"
    TOOL_LINES = "ToolLines"
    CLAUDE_CODE = "ClaudeCode"


class SetupState(StrEnum):
    """Whether every counted attempt of an index row has every SetupPart of today."""

    CURRENT = "Current"
    OLDER = "Older"


class ClusterRead(StrEnum):
    """What an index row's main cause is read from. Only COUNTED names a cause."""

    COUNTED = "Counted"
    NO_COUNTED_CAUSE = "NoCountedCause"
    # cluster.json was made with one class per attempt, the first of a fixed order (before decision 149).
    EARLIER_RULE = "EarlierRule"
    NOT_CLUSTERED = "NotClustered"


class FixFiles(StrEnum):
    """What became of fix.json when a result file was written."""

    WRITTEN = "Written"
    NO_FIX_VARIANT = "NoFixVariant"
    DID_NOT_APPLY = "DidNotApply"


class Authorship(StrEnum):
    """Whether a pull request says an AI agent wrote it. NOT_STATED is not "a human wrote it": nothing says otherwise.
    COMMITS_NOT_READ: the body says nothing and the commits could not be read from the mirror."""

    AGENT_WRITTEN = "AgentWritten"
    NOT_STATED = "NotStated"
    COMMITS_NOT_READ = "CommitsNotRead"


class FailureClass(StrEnum):
    """Why one failed attempt failed. Only REPO_KNOWLEDGE is something a change to the repo can remove."""

    REPO_KNOWLEDGE = "RepoKnowledge"
    HIDDEN_NAME = "HiddenName"
    VAGUE_TASK = "VagueTask"
    AGENT_ERROR = "AgentError"
    RAN_OUT = "RanOut"
    INFRASTRUCTURE = "Infrastructure"


class ClusterState(StrEnum):
    """Where the Cluster stage of a run is. Only COMPLETED has a causes.json."""

    CLASSIFYING = "Classifying"
    GROUPING = "Grouping"
    COMPLETED = "Completed"
    STOPPED_BY_BUDGET = "StoppedByBudget"
    STOPPED_BY_RATE_LIMITS = "StoppedByRateLimits"
    STOPPED_BY_LIMIT = "StoppedByLimit"
    STOPPED_BY_MODEL_ERRORS = "StoppedByModelErrors"
    STOPPED_BY_USER = "StoppedByUser"


class ClassifyState(StrEnum):
    """One failed task in the Cluster stage. VERIFIED: every attempt has a verdict per class and its claim was checked."""

    PENDING = "Pending"
    VERIFIED = "Verified"
    CLASSIFY_FAILED = "ClassifyFailed"


class VerdictState(StrEnum):
    """One class for one failed attempt. DISPROVED: the model said RepoKnowledge applies and a check of its claim failed."""

    APPLIES = "Applies"
    DOES_NOT_APPLY = "DoesNotApply"
    DISPROVED = "Disproved"


class ClaimState(StrEnum):
    """A RepoKnowledge claim. The engine's checks, not the model, decide it."""

    VERIFIED = "Verified"
    DISPROVED = "Disproved"


class CauseState(StrEnum):
    COUNTED = "Counted"
    NOT_COUNTED = "NotCounted"


class WastefulBehaviour(StrEnum):
    """Counted from the attempt records alone. None of them is a cause of failure."""

    CALL_TIMED_OUT = "CallTimedOut"
    CALL_STOPPED_FOR_MEMORY = "CallStoppedForMemory"
    TEST_PATH_DOES_NOT_EXIST = "TestPathDoesNotExist"
    REPEATED_CALL_WITHOUT_EDIT = "RepeatedCallWithoutEdit"


class CallEnd(StrEnum):
    """How one model call of Cluster or Fix ended."""

    ANSWERED = "Answered"
    FAILED = "Failed"


class FixState(StrEnum):
    """How the Fix stage ended. Only WRITTEN has a fix.patch."""

    WRITTEN = "Written"
    NO_FIX = "NoFix"
    STOPPED = "Stopped"


class FixReason(StrEnum):
    """Why there is no fix.patch. Each reason belongs to one state; see FIX_STATE_OF."""

    NO_COUNTED_CAUSE = "NoCountedCause"
    DID_NOT_APPLY_AT_EVERY_BASE = "DidNotApplyAtEveryBase"
    BUDGET = "Budget"
    MODEL_ERROR = "ModelError"
    LINES_REJECTED = "LinesRejected"
    # SIGINT, SIGTERM or SIGHUP (proc.stop_on_signals), as RecheckResult.STOPPED_BY_USER.
    STOPPED_BY_USER = "StoppedByUser"


FIX_STATE_OF = {
    FixReason.NO_COUNTED_CAUSE: FixState.NO_FIX,
    FixReason.DID_NOT_APPLY_AT_EVERY_BASE: FixState.NO_FIX,
    FixReason.BUDGET: FixState.STOPPED,
    FixReason.MODEL_ERROR: FixState.STOPPED,
    FixReason.LINES_REJECTED: FixState.STOPPED,
    FixReason.STOPPED_BY_USER: FixState.STOPPED,
}


class GapKind(StrEnum):
    """What one row of `gap` compares: a check of the repo's merge gate, or a content signal of `signals`."""

    GATE_CHECK = "GateCheck"
    SIGNAL = "Signal"


class GapVerdict(StrEnum):
    """Whether one row of `gap` is a gap that counts, or the first rule it fails, in this order."""

    # No human change, or no attempt, has a value.
    NO_VALUE = "NoValue"
    HUMAN_SHARE_LOW = "HumanShareLow"
    TOO_FEW_TASKS = "TooFewTasks"
    # A content signal that counts and has no sentence form: it says what one change needs, not a rule for every change.
    NO_SENTENCE = "NoSentence"
    # A content signal that counts and whose sentence another counted signal's sentence holds.
    COVERED = "Covered"
    COUNTS = "Counts"


class GapResult(StrEnum):
    """How one `gap` command ended. Only WRITTEN writes a variant."""

    WRITTEN = "Written"
    NO_GATE_GAP = "NoGateGap"
    BEST_CASE_NOT_ACCEPTED = "BestCaseNotAccepted"
    DID_NOT_APPLY_AT_EVERY_BASE = "DidNotApplyAtEveryBase"


class CaseGrade(StrEnum):
    """An attempt's grade in the auditor's cases: whether its change passed the team's hidden tests. Not a label of
    right or wrong."""

    PASSED = "Passed"
    FAILED = "Failed"


class CaseTree(StrEnum):
    """Which tree `case-checkout` writes. Each starts from the base commit with the config's `checkout_files`. GOLD adds
    the human change and its tests, the tree Validate's GOLD checked; GOLD_WITHOUT_TESTS the human change alone; BASE
    nothing; ATTEMPT a graded attempt's diff, as Grade applies it, without the hidden tests."""

    GOLD = "Gold"
    GOLD_WITHOUT_TESTS = "GoldWithoutTests"
    BASE = "Base"
    ATTEMPT = "Attempt"


class StatementSource(StrEnum):
    """Where an exported attempt's statement comes from. RECORDED: cut from its stored prompt and equal to its recorded
    `statement_sha256`. FROM_PROMPT: cut from its stored prompt, for an attempt from before the sha was recorded."""

    RECORDED = "Recorded"
    FROM_PROMPT = "FromPrompt"


class CaseSplit(StrEnum):
    WORKING = "Working"
    HELD_OUT = "HeldOut"
    NOT_IN_SPLIT = "NotInSplit"


class HumanTextState(StrEnum):
    FETCHED = "Fetched"
    FETCH_FAILED = "FetchFailed"


class HumanTextKind(StrEnum):
    ISSUE = "Issue"
    ISSUE_COMMENT = "IssueComment"
    PULL_REQUEST = "PullRequest"
    PULL_REQUEST_COMMENT = "PullRequestComment"
    REVIEW = "Review"
    REVIEW_COMMENT = "ReviewComment"


class CodeCut(StrEnum):
    """What `cases` cuts out of a human text as code of the change."""

    # A fenced block with the info string `suggestion`: a reviewer's proposed lines, which GitHub can commit as they are.
    SUGGESTION_BLOCK = "SuggestionBlock"
    # A fenced block one of whose lines is a line the change adds.
    BLOCK_QUOTES_THE_CHANGE = "BlockQuotesTheChange"
    # Outside blocks, a line the change adds, quoted whole.
    QUOTES_THE_CHANGE = "QuotesTheChange"


class BuildRecord(StrEnum):
    KEPT = "Kept"
    NOT_KEPT = "NotKept"


class ImageState(StrEnum):
    MISSING = "Missing"
    BUILDING = "Building"
    READY = "Ready"
    BUILD_FAILED = "BuildFailed"


class BaseTag(StrEnum):
    """What the tag of a pinned base image names at its registry now, beside the digest the repo config pins."""

    SAME = "Same"
    MOVED = "Moved"
    NOT_READ = "NotRead"


class RunEnd(StrEnum):
    """How one container run ended. Only EXITED carries a test result; the others are infrastructure outcomes."""

    EXITED = "Exited"
    TIMED_OUT = "TimedOut"
    OUT_OF_MEMORY = "OutOfMemory"
    DOCKER_ERROR = "DockerError"


# The `end.kind` of an agent call that the agent's shell refused and never ran, beside the RunEnd values of the calls it ran.
CALL_REFUSED = "Refused"


class InvalidTransition(Exception):
    pass


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _log(record: dict, step: str, status: dict) -> None:
    record.setdefault("history", []).append({"at": now(), "step": step, "to": status})


def _require(record: dict, allowed: set[StrEnum], step: str) -> None:
    state = record["status"]["state"]
    if state not in allowed:
        raise InvalidTransition(f"{step}: not allowed from {state}")


def new_candidate(task: dict) -> dict:
    task["status"] = {"state": CandidateState.CANDIDATE}
    _log(task, "new_candidate", task["status"])
    return task


def reject(task: dict, reason: RejectReason, detail: str) -> None:
    _require(task, {CandidateState.CANDIDATE}, "reject")
    task["status"] = {"state": CandidateState.REJECTED, "reason": reason, "detail": detail}
    _log(task, "reject", task["status"])


def reject_validated(task: dict, reason: RejectReason, detail: str) -> None:
    """For a check added or changed after the task was Validated. Its attempts stay in the task file."""
    _require(task, {CandidateState.VALIDATED}, "reject_validated")
    task["status"] = {"state": CandidateState.REJECTED, "reason": reason, "detail": detail}
    _log(task, "reject_validated", task["status"])


def reopen(task: dict, detail: str) -> None:
    """Back to Candidate, when the reason a task was rejected for no longer holds under the current prompt rule and
    checks. Only for the reasons that depend on the prompt."""
    _require(task, {CandidateState.REJECTED}, "reopen")
    if task["status"]["reason"] not in PROMPT_REASONS:
        raise InvalidTransition(f"reopen: not allowed for {task['status']['reason']}")
    task["status"] = {"state": CandidateState.CANDIDATE, "detail": detail}
    _log(task, "reopen", task["status"])


def revalidate(task: dict, detail: str) -> None:
    """Back to Candidate, when the task's patches changed: stored BASE, RED and GOLD runs were made with other
    patches, so they prove nothing about these. From Validated, from Candidate, and from Rejected for a reason that
    depends on the prompt. Its attempts stay in the task file."""
    _require(task, set(CandidateState), "revalidate")
    if task["status"]["state"] == CandidateState.REJECTED and task["status"]["reason"] not in PROMPT_REASONS:
        raise InvalidTransition(f"revalidate: not allowed for {task['status']['reason']}")
    task["status"] = {"state": CandidateState.CANDIDATE, "detail": detail}
    _log(task, "revalidate", task["status"])


# The reasons a BASE, RED or GOLD run gives, which the environment it ran in, or a load that ends a run at its time
# limit, can cause, so the same task can be validated again in another environment or on a quieter machine.
RUN_REASONS = {RejectReason.ENV_FAILED, RejectReason.NOT_RED, RejectReason.NOT_GOLD, RejectReason.FLAKY,
               RejectReason.TESTS_SKIPPED}


def validate_again(task: dict, detail: str) -> None:
    """Back to Candidate, when the runs that decided the task say nothing now: the environment they ran in has changed
    (the image, the config's `env`), or the machine's load could have ended them. From Validated, and from Rejected for
    a reason a run gives. Its attempts stay in the task file."""
    _require(task, {CandidateState.VALIDATED, CandidateState.REJECTED}, "validate_again")
    if task["status"]["state"] == CandidateState.REJECTED and task["status"]["reason"] not in RUN_REASONS:
        raise InvalidTransition(f"validate_again: not allowed for {task['status']['reason']}")
    task["status"] = {"state": CandidateState.CANDIDATE, "detail": detail}
    _log(task, "validate_again", task["status"])


def validation_holds(task: dict) -> bool:
    """Whether the task was accepted on the patches it has now: its last `accept` is later than any `revalidate` or
    `validate_again`."""
    steps = [entry["step"] for entry in task["history"] if entry["step"] in ("accept", "revalidate", "validate_again")]
    return bool(steps) and steps[-1] == "accept"


# Never stored. What a counted attempt shows in place of `Graded` when `outdated_by` finds a step, so its grade is in no
# rate and `run-set` runs its cell again, as `GateState.RECORD_REMADE` does for the gate (review B3).
GRADE_OUTDATED = "GradeOutdated"


def outdated_by(task: dict, attempt: dict) -> dict | None:
    """For a Graded attempt, the last `revalidate` or `validate_again` step of its task at or after the attempt was
    queued, or None. Such a grade ran against hidden tests, or in an environment, that the task no longer has.

    An attempt is queued only on a Validated task, and validating it again runs containers for minutes after either
    step, so the times order them; a step in the same second as the queue is taken as after it."""
    steps = [entry for entry in task.get("history", []) if entry["step"] in ("revalidate", "validate_again")]
    if not steps or attempt["status"]["state"] != RunState.GRADED:
        return None
    queued = attempt["history"][0]["at"]
    return next((entry for entry in reversed(steps) if entry["at"] >= queued), None)


UNLABELLED = "(no label)"


def label_of(attempt: dict) -> str:
    return attempt.get("label", UNLABELLED)


def counted_attempts(task: dict, label: str) -> list[dict]:
    """Per attempt number, the latest attempt under the label. An earlier one ended Errored, or its grade was outdated,
    and it was run again. Every command that counts, compares or lists Graded attempts takes them from here, so no
    two commands count the same run differently (issue #696).

    A Graded attempt whose task was validated again since it was queued (`outdated_by`) comes as a copy whose state is
    `GradeOutdated`, so every rate, outcome and comparison leaves it out and `run-set` runs its cell again.
    The stored attempt is not changed, and a current one comes as itself."""
    latest: dict[int, dict] = {}
    for a in task.get("attempts", []):
        if label_of(a) == label:
            latest[a.get("number", 0)] = a
    return [_with_current_grade(task, latest[n]) for n in sorted(latest)]


def counted_graded(task: dict, label: str) -> list[dict]:
    """The counted attempts under the label whose grade is current."""
    return [a for a in counted_attempts(task, label) if a["status"]["state"] == RunState.GRADED]


def _with_current_grade(task: dict, attempt: dict) -> dict:
    step = outdated_by(task, attempt)
    if step is None:
        return attempt
    return {**attempt, "status": {"state": GRADE_OUTDATED, "reason": step["step"],
                                  "detail": f"graded {attempt['status']['outcome']} before the task was validated "
                                            f"again ({step['step']} at {step['at']})"}}


def retry_image_build(task: dict) -> None:
    """Back to Candidate: the image did not build, so the task was never run, and a build can fail for a passing
    reason such as the network."""
    _require(task, {CandidateState.REJECTED}, "retry_image_build")
    if task["status"]["reason"] != RejectReason.IMAGE_BUILD_FAILED:
        raise InvalidTransition(f"retry_image_build: not allowed for {task['status']['reason']}")
    task["status"] = {"state": CandidateState.CANDIDATE}
    _log(task, "retry_image_build", task["status"])


def accept(task: dict) -> None:
    _require(task, {CandidateState.CANDIDATE}, "accept")
    task["status"] = {"state": CandidateState.VALIDATED}
    _log(task, "accept", task["status"])


def queue_attempt(task: dict, fields: dict) -> dict:
    """Append a new attempt. `fields` holds what identifies it: label, number, agent, model, variant."""
    _require(task, {CandidateState.VALIDATED}, "queue_attempt")
    attempts = task.setdefault("attempts", [])
    attempt = {"id": f"attempt-{len(attempts) + 1}", **fields}
    attempt["status"] = {"state": RunState.QUEUED}
    _log(attempt, "queue_attempt", attempt["status"])
    attempts.append(attempt)
    return attempt


def start_attempt(attempt: dict) -> None:
    _require(attempt, {RunState.QUEUED}, "start_attempt")
    attempt["status"] = {"state": RunState.RUNNING}
    _log(attempt, "start_attempt", attempt["status"])


def grade_attempt(attempt: dict, outcome: Outcome, detail: str) -> None:
    _require(attempt, {RunState.RUNNING}, "grade_attempt")
    attempt["status"] = {"state": RunState.GRADED, "outcome": outcome, "detail": detail}
    _log(attempt, "grade_attempt", attempt["status"])


def error_attempt(attempt: dict, reason: ErrorReason, detail: str) -> None:
    _require(attempt, {RunState.QUEUED, RunState.RUNNING}, "error_attempt")
    attempt["status"] = {"state": RunState.ERRORED, "reason": reason, "detail": detail}
    _log(attempt, "error_attempt", attempt["status"])


def start_build(image: dict) -> None:
    _require(image, {ImageState.MISSING}, "start_build")
    image["status"] = {"state": ImageState.BUILDING}
    _log(image, "start_build", image["status"])


def finish_build(image: dict) -> None:
    _require(image, {ImageState.BUILDING}, "finish_build")
    image["status"] = {"state": ImageState.READY}
    _log(image, "finish_build", image["status"])


def fail_build(image: dict, reason: str) -> None:
    _require(image, {ImageState.BUILDING}, "fail_build")
    image["status"] = {"state": ImageState.BUILD_FAILED, "reason": reason}
    _log(image, "fail_build", image["status"])


CLUSTER_STOPPED = {ClusterState.STOPPED_BY_BUDGET, ClusterState.STOPPED_BY_RATE_LIMITS, ClusterState.STOPPED_BY_LIMIT,
                   ClusterState.STOPPED_BY_MODEL_ERRORS, ClusterState.STOPPED_BY_USER}


def start_cluster(record: dict) -> None:
    """A new stage, or the same command again: it goes back to classifying whatever is not done yet."""
    if "status" in record:
        _require(record, set(ClusterState), "start_cluster")
    record["status"] = {"state": ClusterState.CLASSIFYING}
    _log(record, "start_cluster", record["status"])


def start_grouping(record: dict) -> None:
    _require(record, {ClusterState.CLASSIFYING}, "start_grouping")
    record["status"] = {"state": ClusterState.GROUPING}
    _log(record, "start_grouping", record["status"])


def complete_cluster(record: dict) -> None:
    _require(record, {ClusterState.GROUPING}, "complete_cluster")
    record["status"] = {"state": ClusterState.COMPLETED}
    _log(record, "complete_cluster", record["status"])


def stop_cluster(record: dict, state: ClusterState, detail: str) -> None:
    _require(record, {ClusterState.CLASSIFYING, ClusterState.GROUPING}, "stop_cluster")
    if state not in CLUSTER_STOPPED:
        raise InvalidTransition(f"stop_cluster: {state} is not a stopped state")
    record["status"] = {"state": state, "detail": detail}
    _log(record, "stop_cluster", record["status"])


def new_cluster_task(fields: dict) -> dict:
    entry = {**fields, "status": {"state": ClassifyState.PENDING}}
    _log(entry, "new_cluster_task", entry["status"])
    return entry


def verify_task(entry: dict) -> None:
    _require(entry, {ClassifyState.PENDING, ClassifyState.CLASSIFY_FAILED}, "verify_task")
    entry["status"] = {"state": ClassifyState.VERIFIED}
    _log(entry, "verify_task", entry["status"])


def fail_classify(entry: dict, detail: str) -> None:
    _require(entry, {ClassifyState.PENDING, ClassifyState.CLASSIFY_FAILED}, "fail_classify")
    entry["status"] = {"state": ClassifyState.CLASSIFY_FAILED, "detail": detail}
    _log(entry, "fail_classify", entry["status"])
