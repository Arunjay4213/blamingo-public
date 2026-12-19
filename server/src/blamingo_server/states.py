"""Every state and every named transition of the server."""

from enum import StrEnum


class JobKind(StrEnum):
    DIAGNOSE = "Diagnose"
    CHECK = "Check"
    # One run of one of the vault repo's workflows for a task: Dispatch, WaitForRun, ReadResult, and for a judge run
    # PostSealedCheck. At most one runs at a time.
    VAULT = "Vault"
    # A check named Blamingo that says why no verdict is posted on a head (Notice).
    NOTICE_CHECK = "NoticeCheck"
    # A row whose kind this server does not know, such as one another version of the server wrote. It is never run.
    UNKNOWN = "Unknown"


class TaskStage(StrEnum):
    """Where a task of the connector stands, as `GET /connector/tasks/<task>` names it.

    Reading: `start.yml` is queued or running. WaitingForAnswers: its result is `ReadyForAnswers`. Sealing: `seal.yml`
    is queued or running. Sealed: its result is `Sealed`. Judging: `judge.yml` is queued or running. Judged: its
    result is a verdict, and another change may be judged. Ended: every other ending, which cannot go on.
    """

    READING = "Reading"
    WAITING_FOR_ANSWERS = "WaitingForAnswers"
    SEALING = "Sealing"
    SEALED = "Sealed"
    JUDGING = "Judging"
    JUDGED = "Judged"
    ENDED = "Ended"


class VaultJob(StrEnum):
    """A workflow of the vault repo, `<value>.yml`, and the `<job>` of its run-name and result file."""

    START = "start"
    SEAL = "seal"
    JUDGE = "judge"


class VaultRunState(StrEnum):
    """What the vault repo's list of runs says of the run whose run-name holds a request id."""

    NOT_FOUND = "NotFound"
    RUNNING = "Running"
    COMPLETED = "Completed"


# The state of the open result a start or seal run writes, with no auditor run, when the task's spend cap
# (`cap_usd_per_task` in the vault's `vault.toml`) is used up (`docs/DECISIONS.md`, decision 213). A judge run always
# runs, so a judge's CapReached is not expected; it is handled as a run that judged nothing.
CAP_REACHED = "CapReached"
# The judge's verdict state when the change lacks a name of the agreed shape, or has it with another signature (#352,
# section 7): the sealed tests did not run and the vault counted no attempt. The task is Judged and the check a failure.
AGREED_SHAPE_MISSING = "AgreedShapeMissing"

# The judge's state when the sealed tests' verdict would show part of the seal: its `verdict` key holds the verdict,
# which its certificate binds.
FEEDBACK_WITHHELD = "FeedbackWithheld"
# The judge's state when its copy of the workspace changed during the run, so it issued no certificate. The vault's
# runners run the change's code on a copy, so the judge's host changed it: a fault of the job, and the check is could
# not judge (#596). The vault counted the attempt.
WORKSPACE_CHANGED_DURING_RUN = "WorkspaceChangedDuringRun"
# The judge's `attempt` when it gave the run's attempt back, for a fault of the setup the change cannot cause (the
# auditor's `jobs.ATTEMPT_GIVEN_BACK`, #670); a result without the key counted it.
ATTEMPT_GIVEN_BACK = "GivenBack"

# Every state a judge's open result can have that the server knows, each named, so that taking a new one is a deliberate
# change: a test holds JUDGE_VERDICTS and JUDGE_ENDINGS to the auditor's `jobs.JudgeState`.
# The auditor's results on a change after which the task is Judged, and another change may be judged: its verdicts,
# AgreedShapeMissing, and WorkspaceChangedDuringRun.
JUDGE_VERDICTS = frozenset({"Passed", "Failed", "CouldNotRun", "TimedOut", FEEDBACK_WITHHELD, WORKSPACE_CHANGED_DURING_RUN,
                            AGREED_SHAPE_MISSING})
# The auditor's states in which no change of the task can be judged: the task is Ended. TaskNotStarted is also a wrapper
# state of the vault, with the same meaning, that the vault holds no record of the task.
JUDGE_ENDINGS = frozenset({"NoAttemptLeft", "TaskNotStarted", "TaskNotSealed", "TaskCannotBeRead", "SuiteCannotBeOpened",
                           "SuiteOfAnotherTask", "VaultUnusable"})
# The judge's results that are a fault of the job, not of the change (vault-repo/README.md, A run's colour, red): its
# check is could not judge, `cancelled` (#596). All but WorkspaceChangedDuringRun are JUDGE_ENDINGS: the vault's records
# do not open with its keys, name another task, or cannot be read or written.
JUDGE_JOB_FAULTS = frozenset({WORKSPACE_CHANGED_DURING_RUN, "TaskCannotBeRead", "SuiteCannotBeOpened", "SuiteOfAnotherTask",
                              "VaultUnusable"})
# The vault repo's wrapper states (vault-repo/README.md), written with no auditor run when the job must not run or its
# image step stopped: nothing was judged, so the run is a failed run and the task is kept (`docs/DECISIONS.md`, decision
# 213). CapReached has its own handling (CAP_REACHED). The placeholder RunStarted is never read as a result (`vault.py`).
JUDGE_WRAPPER_STATES = frozenset({"RepoNotAllowed", "BaseNotFound", "HeadNotFound", "TicketTooLong", "ShapeTooLong",
                                  "FixtureNotFound", CAP_REACHED, "ImageNotBuilt"})


class VaultJobFailure(StrEnum):
    """Why a vault job ended before it had a result."""

    # The run of the vault's workflow completed and `open/<task>/<job>-<request>.json` is not on `vault-data`.
    VAULT_RUN_ENDED_WITHOUT_RESULT = "VaultRunEndedWithoutResult"
    # GitHub refused the dispatch, the run never showed in the list of runs, the vault token could not be read, or the
    # result was not a JSON object of this task. The job's steps say which.
    VAULT_JOB_FAILED = "VaultJobFailed"
    # A judge's only: its result's state is in JUDGE_WRAPPER_STATES, but CapReached, so nothing was judged.
    WRAPPER_STATE = "WrapperState"
    # A judge's only: its result's state is none the server knows, or not a text, so it is not taken as a verdict.
    UNKNOWN_STATE = "UnknownState"


class TaskEnding(StrEnum):
    """Why a task is Ended, kept in the task's own column. Ended and only Ended has an ending other than NotEnded."""

    NOT_ENDED = "NotEnded"
    # The last open result's `state` ends it, such as RepoNotAllowed or a start's or seal's CapReached; the result
    # says why.
    RESULT = "Result"
    # A start or seal run failed before it had a result: ENDING_OF_FAILURE.
    VAULT_RUN_ENDED_WITHOUT_RESULT = "VaultRunEndedWithoutResult"
    VAULT_JOB_FAILED = "VaultJobFailed"
    # The person did not confirm that the ticket the server received is theirs, so nothing was sealed (decision 230).
    TICKET_NOT_CONFIRMED = "TicketNotConfirmed"
    # The pull request the task is bound to was merged, or closed without a merge (decision 229). Reopening it does not
    # bring the task back: a task whose change is on the base keeps attempts, and its suite passes on later changes.
    PULL_REQUEST_MERGED = "PullRequestMerged"
    PULL_REQUEST_CLOSED = "PullRequestClosed"


class TaskBinding(StrEnum):
    """Whether a task belongs to a pull request (decision 229). A task is bound to the first pull request of its repo
    whose description names it while it is Sealed or Judged, and stays bound to it."""

    UNBOUND = "Unbound"
    BOUND = "Bound"


class JudgeRunState(StrEnum):
    """How the task's latest judge run ended. A failed one gives the task back as it was before, Sealed or Judged."""

    NOT_RUN = "NotRun"
    RESULT_READ = "ResultRead"
    # Its result is CapReached, which the vault writes for start and seal only: nothing was judged. The task keeps its
    # stage, Sealed or Judged.
    CAP_REACHED = "CapReached"
    # It failed before it had a result, or its result judged nothing: JUDGE_RUN_OF_FAILURE.
    VAULT_RUN_ENDED_WITHOUT_RESULT = "VaultRunEndedWithoutResult"
    VAULT_JOB_FAILED = "VaultJobFailed"
    WRAPPER_STATE = "WrapperState"
    UNKNOWN_STATE = "UnknownState"


# The failures of a judge run whose result was read and judged nothing; its NoticeCheck job keeps the result's `state`.
JUDGED_NOTHING = frozenset({VaultJobFailure.WRAPPER_STATE, VaultJobFailure.UNKNOWN_STATE})
# A start or seal run never fails with WRAPPER_STATE or UNKNOWN_STATE: any state of theirs is a result.
ENDING_OF_FAILURE = {VaultJobFailure.VAULT_RUN_ENDED_WITHOUT_RESULT: TaskEnding.VAULT_RUN_ENDED_WITHOUT_RESULT,
                     VaultJobFailure.VAULT_JOB_FAILED: TaskEnding.VAULT_JOB_FAILED}
JUDGE_RUN_OF_FAILURE = {VaultJobFailure.VAULT_RUN_ENDED_WITHOUT_RESULT: JudgeRunState.VAULT_RUN_ENDED_WITHOUT_RESULT,
                        VaultJobFailure.VAULT_JOB_FAILED: JudgeRunState.VAULT_JOB_FAILED,
                        VaultJobFailure.WRAPPER_STATE: JudgeRunState.WRAPPER_STATE,
                        VaultJobFailure.UNKNOWN_STATE: JudgeRunState.UNKNOWN_STATE}


class CheckState(StrEnum):
    """What became of the check named Blamingo for the task's latest judge run."""

    # No judge run of the task has ended.
    NO_CHECK = "NoCheck"
    # The check that says the judge run failed waits in its NoticeCheck job.
    QUEUED = "Queued"
    # Posted: `success` for a Passed verdict whose certificate verifies, `action_required` for one that also records a
    # rule of the ticket that did not hold, `failure` for a verdict on the code, and `timed_out` or `cancelled` for a
    # run that ended without one (`sealedcheck.could_not_judge_check`).
    POSTED = "Posted"
    # The certificate did not verify; the check is posted as a `failure` that says so.
    CERTIFICATE_REJECTED = "CertificateRejected"
    # The server could not read the vault's public signing key, so it checked no certificate: the check is posted as
    # could not judge, `cancelled`, and an edit of the description posts the result's check again (#670).
    SIGNING_KEY_NOT_READ = "SigningKeyNotRead"
    # The judged head is also the head of the pull request of another task that has not ended, so a `failure` that
    # says so is posted instead of the verdict: a check on a commit counts for every pull request of that commit.
    HEAD_OF_ANOTHER_TASK = "HeadOfAnotherTask"
    # Nothing was posted; `CheckNotPostedReason` says why.
    CHECK_NOT_POSTED = "CheckNotPosted"


class CheckConclusion(StrEnum):
    """A check run's `conclusion` as the check named Blamingo for a linked pull request posts it. It is never
    `neutral`, which GitHub counts as passing for a required check (`docs/DECISIONS.md`, decision 213); `cancelled`,
    `timed_out` and `action_required` block a required check as `failure` does, since GitHub passes only `success`,
    `neutral` and `skipped`."""

    SUCCESS = "success"
    # Every verdict of the judge but Passed, CouldNotRun and TimedOut among them (`sealedcheck.FAILURE_TITLES`), a
    # certificate that does not verify, and a Blamingo-Task line that names no task of the repo or an ended one.
    FAILURE = "failure"
    # A judge run with no verdict at all, not stopped at its time limit (`sealedcheck.could_not_judge_check`).
    CANCELLED = "cancelled"
    # A judge run with no verdict at all because the vault's run hit its time limit.
    TIMED_OUT = "timed_out"
    # A Passed verdict whose certificate records a rule of the ticket that did not hold on the change's code at the
    # judge's generated inputs (`sealedcheck.rule_did_not_hold_check`): a person must look. It blocks a required check.
    ACTION_REQUIRED = "action_required"
    # Only ever read: a server before decision 213 posted it for verdicts such as CouldNotRun and kept it in its
    # judge jobs' data. Nothing posts it now.
    NEUTRAL = "neutral"


class RunTimeLimit(StrEnum):
    """Whether a completed judge run of the vault was stopped at its time limit (`vault.JUDGE_RUN_TIME_LIMIT`). GitHub
    gives a run whose job hit `timeout-minutes` the conclusion `cancelled`, as it does a run a person cancelled, so
    the run's job tells the two apart by how long it ran."""

    HIT = "Hit"
    NOT_HIT = "NotHit"
    # The run was cancelled and the list of its jobs could not be read, or holds no time a job ran.
    NOT_KNOWN = "NotKnown"


class Notice(StrEnum):
    """What a NoticeCheck job's check named Blamingo says, on a head no verdict is posted for."""

    # The `Blamingo-Task:` line names no task of the pull request's repo.
    TASK_NOT_FOUND = "TaskNotFound"
    # It names a task of the repo that is Ended.
    TASK_ENDED = "TaskEnded"
    # The judge run for the head failed before it had a result, or its result judged nothing: Blamingo could not judge.
    JUDGE_RUN_FAILED = "JudgeRunFailed"
    # The line names a task bound to another pull request of the repo (decision 229).
    TASK_OF_ANOTHER_PULL_REQUEST = "TaskOfAnotherPullRequest"
    # The pull request is bound to a task that has not ended, and its line names another (decision 229).
    PULL_REQUEST_OF_ANOTHER_TASK = "PullRequestOfAnotherTask"
    # The verdict an earlier judge run of the task gave on this head, posted with no new run: the run was not posted,
    # because no pull request was bound to the task then, or another check was posted on the head since.
    VERDICT = "Verdict"


# The notices that post for one judge job, named in their `judge_job`.
NOTICES_OF_A_JUDGE_JOB = frozenset({Notice.JUDGE_RUN_FAILED, Notice.VERDICT})


class CheckNotPostedReason(StrEnum):
    # The app has no installation on the task's repo, so it cannot post as the app.
    NOT_INSTALLED = "NotInstalled"
    # GitHub refused the check run, or did not answer; the judge's result is kept on the task all the same.
    POST_FAILED = "PostFailed"
    # The task is bound to no pull request yet, as for a judge run the connector's check_change started first. The
    # verdict is posted when a pull request binds the task with this head (decision 229).
    NO_PULL_REQUEST = "NoPullRequest"
    # The judged head is not the head of the task's pull request, and the run was not started by that pull request.
    NOT_HEAD_OF_PULL_REQUEST = "NotHeadOfPullRequest"


class JobState(StrEnum):
    QUEUED = "Queued"
    RUNNING = "Running"
    WAITING_FOR_REPO_CONFIG = "WaitingForRepoConfig"
    WAITING_FOR_BUDGET = "WaitingForBudget"
    WAITING_FOR_USAGE_LIMIT = "WaitingForUsageLimit"
    WAITING_FOR_RATE_LIMITS = "WaitingForRateLimits"
    WAITING_FOR_LARGER_BUDGET = "WaitingForLargerBudget"
    WAITING_FOR_DISK = "WaitingForDisk"
    SUCCEEDED = "Succeeded"
    FIX_REJECTED = "FixRejected"
    FIX_INCONCLUSIVE = "FixInconclusive"
    FIX_NEEDS_REBASE = "FixNeedsRebase"
    PILOT_HAS_NO_ROOM = "PilotHasNoRoom"
    PILOT_FAILED = "PilotFailed"
    MEASURED_NO_FIX = "MeasuredNoFix"
    NO_MERGE_GATE = "NoMergeGate"
    NO_MERGED_PULL_REQUESTS = "NoMergedPullRequests"
    NO_VALIDATED_TASKS = "NoValidatedTasks"
    ENVIRONMENT_FAILED = "EnvironmentFailed"
    TOO_FEW_TASKS = "TooFewTasks"
    SETTINGS_CHANGED = "SettingsChanged"
    FAILED = "Failed"
    CANCELLED = "Cancelled"
    # A NoticeCheck job for a failed judge run whose head a later judge job has: its check would cover a newer verdict.
    SUPERSEDED = "Superseded"


class FixVerdict(StrEnum):
    """The engine's verdict on a fix, as `prove.json` names it."""

    ACCEPTED = "Accepted"
    REJECTED = "Rejected"
    INCONCLUSIVE = "Inconclusive"


class FixStageState(StrEnum):
    """How the engine's Fix stage ended for good, as `fix-notes.json` names it."""

    WRITTEN = "Written"
    NO_FIX = "NoFix"


class ProofDecision(StrEnum):
    """What a Diagnose job does with the planned proof of a fix. Decided before the proof's first attempt and kept in
    the job's data under `proof.decision`."""

    RUN = "Run"
    NEEDS_LARGER_BUDGET = "NeedsLargerBudget"


class Transition(StrEnum):
    START = "start"
    SUCCEED = "succeed"
    FAIL = "fail"
    WAIT_FOR_REPO_CONFIG = "wait_for_repo_config"
    WAIT_FOR_BUDGET = "wait_for_budget"
    WAIT_FOR_USAGE_LIMIT = "wait_for_usage_limit"
    WAIT_FOR_RATE_LIMITS = "wait_for_rate_limits"
    WAIT_FOR_LARGER_BUDGET = "wait_for_larger_budget"
    WAIT_FOR_DISK = "wait_for_disk"
    END_PILOT_HAS_NO_ROOM = "end_pilot_has_no_room"
    END_PILOT_FAILED = "end_pilot_failed"
    REJECT_FIX = "reject_fix"
    END_INCONCLUSIVE = "end_inconclusive"
    NEED_REBASE = "need_rebase"
    END_WITHOUT_FIX = "end_without_fix"
    END_NO_MERGE_GATE = "end_no_merge_gate"
    END_NO_MERGED_PULL_REQUESTS = "end_no_merged_pull_requests"
    END_NO_VALIDATED_TASKS = "end_no_validated_tasks"
    END_ENVIRONMENT_FAILED = "end_environment_failed"
    END_TOO_FEW_TASKS = "end_too_few_tasks"
    END_SETTINGS_CHANGED = "end_settings_changed"
    REQUEUE_INTERRUPTED = "requeue_interrupted"
    RESUME_WAITING = "resume_waiting"
    CANCEL = "cancel"
    SUPERSEDE = "supersede"


_S = JobState
# A job the worker holds (Running) is only ever moved by that worker, so two threads never race on one job.
WAITING = frozenset({_S.WAITING_FOR_REPO_CONFIG, _S.WAITING_FOR_BUDGET, _S.WAITING_FOR_USAGE_LIMIT, _S.WAITING_FOR_RATE_LIMITS,
                     _S.WAITING_FOR_LARGER_BUDGET, _S.WAITING_FOR_DISK})
CANCELLABLE_WITHOUT_WORKER = WAITING | {_S.QUEUED}
UNFINISHED = CANCELLABLE_WITHOUT_WORKER | {_S.RUNNING}
# A Diagnose job that ended in one of these ran no agent and wrote no result file, and its detail says why the repo
# has no measurement. The check on the repo's pull requests shows that detail.
NOT_MEASURABLE = frozenset({_S.NO_MERGE_GATE, _S.NO_MERGED_PULL_REQUESTS, _S.NO_VALIDATED_TASKS, _S.ENVIRONMENT_FAILED,
                            _S.TOO_FEW_TASKS})

TRANSITIONS: dict[Transition, tuple[frozenset[JobState], JobState]] = {
    Transition.START: (frozenset({_S.QUEUED}), _S.RUNNING),
    Transition.SUCCEED: (frozenset({_S.RUNNING}), _S.SUCCEEDED),
    Transition.FAIL: (frozenset({_S.RUNNING}), _S.FAILED),
    Transition.WAIT_FOR_REPO_CONFIG: (frozenset({_S.RUNNING}), _S.WAITING_FOR_REPO_CONFIG),
    Transition.WAIT_FOR_BUDGET: (frozenset({_S.RUNNING}), _S.WAITING_FOR_BUDGET),
    Transition.WAIT_FOR_USAGE_LIMIT: (frozenset({_S.RUNNING}), _S.WAITING_FOR_USAGE_LIMIT),
    Transition.WAIT_FOR_RATE_LIMITS: (frozenset({_S.RUNNING}), _S.WAITING_FOR_RATE_LIMITS),
    Transition.WAIT_FOR_LARGER_BUDGET: (frozenset({_S.RUNNING}), _S.WAITING_FOR_LARGER_BUDGET),
    Transition.WAIT_FOR_DISK: (frozenset({_S.RUNNING}), _S.WAITING_FOR_DISK),
    Transition.END_PILOT_HAS_NO_ROOM: (frozenset({_S.RUNNING}), _S.PILOT_HAS_NO_ROOM),
    Transition.END_PILOT_FAILED: (frozenset({_S.RUNNING}), _S.PILOT_FAILED),
    Transition.REJECT_FIX: (frozenset({_S.RUNNING}), _S.FIX_REJECTED),
    Transition.END_INCONCLUSIVE: (frozenset({_S.RUNNING}), _S.FIX_INCONCLUSIVE),
    Transition.NEED_REBASE: (frozenset({_S.RUNNING}), _S.FIX_NEEDS_REBASE),
    Transition.END_WITHOUT_FIX: (frozenset({_S.RUNNING}), _S.MEASURED_NO_FIX),
    Transition.END_NO_MERGE_GATE: (frozenset({_S.RUNNING}), _S.NO_MERGE_GATE),
    Transition.END_NO_MERGED_PULL_REQUESTS: (frozenset({_S.RUNNING}), _S.NO_MERGED_PULL_REQUESTS),
    Transition.END_NO_VALIDATED_TASKS: (frozenset({_S.RUNNING}), _S.NO_VALIDATED_TASKS),
    Transition.END_ENVIRONMENT_FAILED: (frozenset({_S.RUNNING}), _S.ENVIRONMENT_FAILED),
    Transition.END_TOO_FEW_TASKS: (frozenset({_S.RUNNING}), _S.TOO_FEW_TASKS),
    Transition.END_SETTINGS_CHANGED: (frozenset({_S.RUNNING}), _S.SETTINGS_CHANGED),
    Transition.REQUEUE_INTERRUPTED: (frozenset({_S.RUNNING}), _S.QUEUED),
    Transition.RESUME_WAITING: (WAITING, _S.QUEUED),
    Transition.CANCEL: (UNFINISHED, _S.CANCELLED),
    Transition.SUPERSEDE: (frozenset({_S.RUNNING}), _S.SUPERSEDED),
}


class Step(StrEnum):
    MINE = "Mine"
    LOOK_UP_FORK_PARENT = "LookUpForkParent"
    VALIDATE = "Validate"
    SPLIT = "Split"
    RUN_WORKING_SET = "RunWorkingSet"
    REPORT = "Report"
    GATE = "Gate"
    GAP = "Gap"
    CLUSTER = "Cluster"
    FIX = "Fix"
    RUN_HELD_OUT_BASELINE = "RunHeldOutBaseline"
    PLAN_PROOF = "PlanProof"
    PILOT_ROOM = "PilotRoom"
    PILOT = "Pilot"
    JUDGE_PILOT = "JudgePilot"
    BASELINE_RESULT = "BaselineResult"
    PROVE = "Prove"
    RESULT = "Result"
    COMPARE_FIX_WITH_HEAD = "CompareFixWithHead"
    OPEN_FIX_PULL_REQUEST = "OpenFixPullRequest"
    CREATE_CHECK_RUN = "CreateCheckRun"
    LIST_CHANGED_FILES = "ListChangedFiles"
    COMPARE_SETUPS = "CompareSetups"
    COMPLETE_CHECK_RUN = "CompleteCheckRun"
    DISPATCH = "Dispatch"
    WAIT_FOR_RUN = "WaitForRun"
    READ_RESULT = "ReadResult"
    POST_SEALED_CHECK = "PostSealedCheck"
    POST_NOTICE_CHECK = "PostNoticeCheck"


class StepState(StrEnum):
    RUNNING = "Running"
    SUCCEEDED = "Succeeded"
    FAILED = "Failed"
    INTERRUPTED = "Interrupted"
    # The step's command stopped before finishing its work and continues when repeated; the step is run again.
    INCOMPLETE = "Incomplete"
    # The step's command stopped at a limit that running it again at once would meet again: of the provider's key, or
    # of free disk. The job waits, and the step is run again when it resumes.
    STOPPED_BY_LIMIT = "StoppedByLimit"


class StopKind(StrEnum):
    """Why an engine command stopped before finishing its work. It decides what the job does next."""

    BUDGET = "Budget"
    USAGE_LIMIT = "UsageLimit"
    RATE_LIMITS = "RateLimits"
    DISK = "Disk"
    OTHER = "Other"


class PilotDecision(StrEnum):
    """How the pilot before a proof ended, kept in the job's data under `pilot.decision`."""

    PASSED = "Passed"
    FAILED = "Failed"


class RepoState(StrEnum):
    INSTALLED = "Installed"
    REMOVED = "Removed"


class Health(StrEnum):
    """What `GET /healthz` reports. The server is healthy only while every worker thread is alive."""

    OK = "ok"
    WORKERS_STOPPED = "workers_stopped"


class DeliveryOutcome(StrEnum):
    ACCEPTED = "Accepted"
    IGNORED = "Ignored"
    PONG = "Pong"
    DUPLICATE = "Duplicate"
    # A body recorded before under another delivery id; nothing is recorded (see webhook.REPEATABLE_BODY_EVENTS).
    REPLAYED_BODY = "ReplayedBody"
