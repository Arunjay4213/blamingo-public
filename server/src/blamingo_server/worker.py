"""Runs queued jobs. Each job is a fixed list of named steps, and every step is recorded with how it ended."""

import dataclasses
import hashlib
import logging
import math
import random
import sqlite3
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from . import relay, render, result, sealedcheck, setups, vault
from .config import Config
from .engine import (
    GATE,
    HELD_OUT_BASELINE_LABEL,
    MIN_HELD_OUT_TASKS,
    NO_FIX_EXIT,
    NO_IMAGE_BUILT_EXIT,
    PILOT_BASELINE_LABEL,
    PILOT_FIX_LABEL,
    STOP_KIND_OF_END,
    STOPPED_BY_AUTH,
    STOPPED_EXIT,
    TESTS,
    WORKING_SET_LABEL,
    CommandResult,
    Engine,
    StopRecord,
    variant_name,
    whole_cents,
)
from .github import REVIEW_CHECK_NAME, SEALED_CHECK_NAME, GitHub, GitHubError
from .states import (
    CAP_REACHED,
    ENDING_OF_FAILURE,
    JUDGE_RUN_OF_FAILURE,
    JUDGED_NOTHING,
    NOT_MEASURABLE,
    NOTICES_OF_A_JUDGE_JOB,
    TRANSITIONS,
    WAITING,
    CheckState,
    FixStageState,
    FixVerdict,
    JobKind,
    JobState,
    JudgeRunState,
    Notice,
    PilotDecision,
    ProofDecision,
    RepoState,
    RunTimeLimit,
    Step,
    StepState,
    StopKind,
    TaskStage,
    Transition,
    VaultJob,
    VaultJobFailure,
    VaultRunState,
)
from .store import NOT_INSTALLED, POST_FAILED, QUEUED_CHECK, CheckOutcome, Job, Store, Task, check_outcome

log = logging.getLogger(__name__)
IDLE_POLL_SECONDS = 0.5
# How far each step that spends money may bring a Diagnose job's total spend, as a share of the job's budget.
# The steps run in this order, so each one gets its own share plus what the steps before it left of theirs.
# The working-set run is 3 attempts per task, and the least a proof costs is 2 rounds in each of 2 arms on the other
# half of the tasks, 4 attempts per task: a working-set run above three sevenths of the budget belongs to a job that
# cannot pay for its proof, and 40% stops it there.
# Cluster and Fix run only when `gap` wrote no patch. Cluster is one or two model calls per failed working-set task at
# a few cents each, so 4% of the budget is several times what it needs. Fix is one model call of at most $0.25 per try.
# The pilot and the proof have no share to size: whether they start is decided from their planned cost
# (`_decide_proof`), and each may spend all that is left. The held-out run of a job with no fix gets all that is left.
SPEND_LIMIT_SHARE = {Step.RUN_WORKING_SET: 0.40, Step.CLUSTER: 0.44, Step.FIX: 0.45,
                     Step.RUN_HELD_OUT_BASELINE: 1.0, Step.PILOT: 1.0, Step.PROVE: 1.0}
# The pilot and the proof start only when what is left of the budget covers their planned cost times this, plus one
# attempt's limit. The plan prices every attempt at the baseline's mean, and on the stored runs a fix arm cost up to
# 24% more per attempt than its baseline (`docs/DECISIONS.md`, decision 56).
PROOF_COST_MARGIN = 1.25
# The pilot before a proof (AGENTS.md, section 3; `docs/DECISIONS.md`, decision 179): this many working-set tasks
# drawn at random with the job's id as the seed, in this many rounds per arm, so 24 attempts. Its pass condition is a
# gain of at least this share of the room `pilot-room` finds, rounded up, and at least 1, fixed before it runs. The room
# is the margin a fix that turns every baseline fail into a pass meets in 4 of 5 pilots, so a fix that does half of that
# can meet the condition.
PILOT_TASKS = 6
PILOT_ROUNDS = 2
PILOT_MARGIN_SHARE = 0.5
STOPPED_MAX_TRIES = 3
NO_BUDGET = "BLAMINGO_DIAGNOSE_MAX_COST_USD is not set, so no agent run may start"
WAIT_FOR = {StopKind.USAGE_LIMIT: Transition.WAIT_FOR_USAGE_LIMIT, StopKind.RATE_LIMITS: Transition.WAIT_FOR_RATE_LIMITS,
            StopKind.DISK: Transition.WAIT_FOR_DISK}
# How long a job that stopped at a limit of the provider's key waits before a server start queues it again.
# The engine does not record when a usage limit resets; 5 hours is the shorter of a Claude login's usage windows.
# Rate limits and an overloaded API clear by themselves within minutes. A job waiting for disk is queued at every
# server start: `validate` costs nothing and stops again at once when the disk is still short.
LIMIT_WAIT = {JobState.WAITING_FOR_USAGE_LIMIT: timedelta(hours=5), JobState.WAITING_FOR_RATE_LIMITS: timedelta(minutes=15)}
FIX_NOT_ACCEPTED = {FixVerdict.REJECTED: Transition.REJECT_FIX, FixVerdict.INCONCLUSIVE: Transition.END_INCONCLUSIVE}
# The two outcomes of the step CompareFixWithHead, kept in the job's data under `fix_compared.kind`.
APPLIES_AT_HEAD, NEEDS_REBASE = "AppliesAtHead", "NeedsRebase"
GAP_WRITTEN = "Written"
# GitHub lists a dispatched run within seconds; a run not listed after this many was not dispatched.
RUN_LISTED_WITHIN_SECONDS = 300
# Dispatches whose answer was lost and whose run never showed, before a vault job gives up.
DISPATCH_ATTEMPTS = 3
# The stage a task is in while a vault job of each kind runs for it.
RUNNING_STAGE = {VaultJob.START: TaskStage.READING, VaultJob.SEAL: TaskStage.SEALING, VaultJob.JUDGE: TaskStage.JUDGING}
SETTING_NAMES = {"max_turns": "turn limit of an attempt", "max_budget_usd": "dollar limit of an attempt",
                 "timeout_seconds": "time limit of an attempt in seconds"}


class JobStopped(Exception):
    """The job has left Running, so its worker has nothing more to do on it."""


class StepFailed(Exception):
    pass


class VaultRunFailed(StepFailed):
    """A vault job's step failed for a reason other than VaultJobFailed."""

    def __init__(self, failure: VaultJobFailure, detail: str):
        super().__init__(f"{failure}: {detail}")
        self.failure = failure


class StepInterrupted(Exception):
    pass


class StepIncomplete(Exception):
    """The step's command ended without finishing its work, and running the step again continues it."""


class StepWaits(Exception):
    """The step's command stopped at a limit that running it again now would meet again."""

    def __init__(self, kind: StopKind, detail: str):
        super().__init__(detail)
        self.kind = kind


class StepEndsJob(Exception):
    """The step found that the job must end before its command runs, in a named state."""

    def __init__(self, transition: Transition, detail: str):
        super().__init__(detail)
        self.transition = transition


class Worker:
    def __init__(self, config: Config, store: Store, github: GitHub, engine: Engine, stop: threading.Event):
        self._config = config
        self._store = store
        self._github = github
        self._engine = engine
        self._vault = vault.VaultClient(config)
        self._stop = stop
        self._threads: list[threading.Thread] = []
        # Set when a worker thread ended on an error outside a job. The process then exits with a failure.
        self.failed = threading.Event()

    def start(self) -> None:
        self._store.recover_after_restart()
        for job in self._store.jobs():
            if job.state in WAITING and datetime.now(UTC) - job.changed_at >= LIMIT_WAIT.get(job.state, timedelta(0)):
                self.resume_if_ready(job)
        for n in range(self._config.workers):
            thread = threading.Thread(target=self._loop, name=f"worker-{n}")
            thread.start()
            self._threads.append(thread)

    def join(self) -> None:
        for thread in self._threads:
            thread.join()

    def resume_if_ready(self, job: Job) -> str | None:
        """Queues a waiting job again when what it waited for is there. Otherwise returns what is still missing."""
        missing = self._still_missing(job)
        if missing is None:
            self._store.transition(job.id, Transition.RESUME_WAITING, "what the job waited for is there now")
        return missing

    def _still_missing(self, job: Job) -> str | None:
        budget = self._config.diagnose_max_cost_usd
        match job.state:
            case JobState.WAITING_FOR_REPO_CONFIG:
                return None if self._engine.has_repo_config(job.repo) else f"the engine has no config for {job.repo}"
            case JobState.WAITING_FOR_BUDGET:
                return None if budget is not None else NO_BUDGET
            case JobState.WAITING_FOR_LARGER_BUDGET:
                needed = job.data["proof"]["budget_needed_usd"]
                return None if budget is not None and budget >= needed else (
                    f"the pilot and the proof of the fix need BLAMINGO_DIAGNOSE_MAX_COST_USD at ${needed:.2f} or more, "
                    f"and it is {_budget_text(budget)}")
            case JobState.WAITING_FOR_USAGE_LIMIT | JobState.WAITING_FOR_RATE_LIMITS | JobState.WAITING_FOR_DISK:
                # Nothing on this machine says whether a limit is over, so whoever resumes the job decides that,
                # and the engine's command stops the same way again if it is not.
                return None

    def threads_alive(self) -> int:
        return sum(1 for thread in self._threads if thread.is_alive())

    def _loop(self) -> None:
        try:
            self._run_jobs()
        except Exception:
            # Nothing here can be recorded on a job: the queue could not be read, or the job's own state could not
            # be written. A thread that ended quietly would leave jobs Queued for ever, so the whole server stops.
            # The next start requeues what was Running (Store.recover_after_restart).
            log.critical("%s ended on an error outside a job; the server stops with exit code 1 so that it is started again",
                         threading.current_thread().name, exc_info=True)
            self.failed.set()
            self._stop.set()

    def _run_jobs(self) -> None:
        pipelines = {JobKind.DIAGNOSE: self._diagnose, JobKind.CHECK: self._check, JobKind.VAULT: self._vault_job,
                     JobKind.NOTICE_CHECK: self._notice_check}
        while not self._stop.is_set():
            job = self._store.claim_next()
            if job is None:
                self._stop.wait(IDLE_POLL_SECONDS)
                continue
            try:
                pipelines[job.kind](job)
            except JobStopped:
                pass
            except sqlite3.Error:
                # The database failing says nothing about the job, so the job is not failed for it.
                raise
            except Exception as e:
                # A bug outside a step must fail this job, not end the worker thread.
                log.exception("job %s", job.id)
                if self._store.job(job.id).state is JobState.RUNNING:
                    self._fail_internal_error(job, e)

    def _fail_internal_error(self, job: Job, error: Exception) -> None:
        """Fails a job that a bug outside a step stopped. When settling what depends on it raises too, the job alone is
        marked Failed, so one bad job cannot stop the server, which would meet it again at every start."""
        detail = f"InternalError: {type(error).__name__}: {error}"
        try:
            self._fail(job, detail, VaultJobFailure.VAULT_JOB_FAILED)
        except sqlite3.Error:
            raise
        except Exception as e:
            log.exception("job %s: what depends on it could not be settled; only the job is marked Failed", job.id)
            self._store.transition(job.id, Transition.FAIL, f"{detail}; settling it failed: {type(e).__name__}: {e}")

    # Diagnose

    def _diagnose(self, job: Job) -> None:
        if not self._engine.has_repo_config(job.repo):
            self._store.transition(job.id, Transition.WAIT_FOR_REPO_CONFIG, f"the engine has no config for {job.repo}")
            return
        if not self._engine.has_merge_gate(job.repo):
            self._store.transition(job.id, Transition.END_NO_MERGE_GATE, (
                f"No merge gate is configured for `{job.repo}`: the engine's config for it has no `[[gate]]` check, a check "
                "of the repo's own CI that Blamingo runs on a change. Blamingo looks for a rule agents miss by comparing what "
                "those checks pass on the repo's human changes and on the agent's, and proves a fix on them, so without "
                "one it has nothing to find or prove a fix with. No agent was run."))
            return
        self._engine_step(job, Step.MINE, lambda attempt, log_file: self._engine.mine(
            job.repo, _run_id(job, attempt), job.data["since"], job.data["until"],
            self._github.git_auth_env(job.installation_id), log_file))
        run_dir = self._run_dir(job)
        if ended := self._too_little_mined(job, run_dir):
            self._store.transition(job.id, *ended)
            return
        self._stoppable_step(job, Step.VALIDATE, run_dir, lambda _, log_file: self._engine.validate(run_dir, log_file),
                             self._engine.validate_stops(), done_exit_codes=(0, NO_IMAGE_BUILT_EXIT))
        self._engine_step(job, Step.SPLIT, lambda _, log_file: self._engine.split(run_dir, log_file))
        if ended := self._too_few_tasks(job, run_dir):
            self._store.transition(job.id, *ended)
            return
        self._agent_step(job, Step.RUN_WORKING_SET, run_dir, lambda cap, log_file: self._engine.run_working_set(run_dir, cap, log_file),
                         self._engine.run_set_stops([WORKING_SET_LABEL]))
        self._engine_step(job, Step.REPORT, lambda _, log_file: self._engine.report(run_dir, log_file))
        self._engine_step(job, Step.GATE, lambda _, log_file: self._engine.gate(run_dir, log_file))
        name = variant_name(job.repo, run_dir.name)
        self._step(job, Step.GAP, lambda attempt: self._gap(job, run_dir, name, attempt))
        gap = self._store.job(job.id).data["gap"]
        if gap["result"] == GAP_WRITTEN:
            fix = {"variant": name, "outcome": GATE, "made_by": "gap"}
        else:
            # `gap` wrote no patch, so the model path of Cluster and Fix reads the failed attempts instead.
            self._spending_step(job, Step.CLUSTER, run_dir, lambda cap, log_file: self._engine.cluster(run_dir, cap, log_file),
                                self._engine.cluster_stops())
            self._spending_step(job, Step.FIX, run_dir, lambda cap, log_file: self._engine.write_fix(run_dir, cap, log_file),
                                self._engine.fix_stops(), done_exit_codes=(0, NO_FIX_EXIT))
            fix_stage = self._engine.fix_stage(run_dir)
            if fix_stage.state is FixStageState.NO_FIX:
                self._measure_without_fix(job, run_dir, f"gap ended {gap['result']}; NoFix({fix_stage.reason}): {fix_stage.detail}")
                return
            fix = {"variant": name, "outcome": TESTS, "made_by": "fix"}
        self._store.update_data(job.id, fix=fix)
        self._step(job, Step.PLAN_PROOF, lambda attempt: self._plan_proof(job, run_dir, fix, attempt))
        if detail := self._too_few_to_prove(job):
            self._end_on_working_set(job, run_dir, Transition.END_TOO_FEW_TASKS, detail)
            return
        self._step(job, Step.PILOT_ROOM, lambda attempt: self._pilot_room(job, run_dir, fix, attempt))
        pilot = self._store.job(job.id).data["pilot"]
        if pilot["room"] == 0:
            self._end_on_working_set(job, run_dir, Transition.END_PILOT_HAS_NO_ROOM, (
                f"The fix was not tried. A pilot of {len(pilot['tasks'])} working-set tasks drawn at random (seed {pilot['seed']}) "
                f"in {pilot['rounds']} rounds leaves room for no gain on the {fix['outcome']} outcome: the working-set baseline "
                f"passed {pilot['baseline_passed']} of {pilot['baseline_graded']} attempts, so there are no fails to expect "
                f"there for a fix to turn into passes, and a pilot could not show one. No pilot or proof attempt was started. "
                f"The fix is kept as the variant {fix['variant']}."))
            return
        proof = self._decide_proof(job, run_dir)
        if proof["decision"] == ProofDecision.NEEDS_LARGER_BUDGET:
            self._end_on_working_set(job, run_dir, Transition.WAIT_FOR_LARGER_BUDGET, proof["detail"])
            return
        self._agent_step(job, Step.PILOT, run_dir, lambda cap, log_file: self._engine.pilot(
            run_dir, pilot["tasks"], fix["variant"], pilot["rounds"], cap, log_file), self._engine.run_set_stops(
            [PILOT_BASELINE_LABEL, PILOT_FIX_LABEL]))
        self._step(job, Step.JUDGE_PILOT, lambda attempt: self._judge_pilot(job, run_dir, fix, attempt))
        pilot = self._store.job(job.id).data["pilot"]
        if pilot["decision"] == PilotDecision.FAILED:
            self._end_on_working_set(job, run_dir, Transition.END_PILOT_FAILED, (
                f"The fix was not proved, because its pilot did not pass. On {len(pilot['tasks'])} working-set tasks drawn at "
                f"random (seed {pilot['seed']}), {pilot['rounds']} rounds per arm, the {fix['outcome']} outcome passed "
                f"{pilot['passed_with']} of {pilot['matched_cells']} matched attempts with the fix against {pilot['passed_without']} "
                f"without it, a gain of {pilot['gain']}, and the pass condition fixed before the pilot asked for {pilot['margin']} "
                f"(the baseline left room for {pilot['room']}). No held-out attempt was started. The fix is kept as the variant "
                f"{fix['variant']}."))
            return
        self._agent_step(job, Step.PROVE, run_dir, lambda cap, log_file: self._engine.prove(
            run_dir, proof["rounds"], fix["variant"], fix["outcome"], cap, log_file), self._engine.prove_stops())
        # Kept before the result file is recorded, so a check that shows the file shows the verdict and its power too.
        verdict = self._engine.verdict(run_dir)
        self._store.update_data(job.id, verdict=verdict.verdict, reason=verdict.reason, power=verdict.power,
                                power_rule={"min_power": verdict.min_power, "effect_tasks": verdict.effect_tasks})
        self._result_step(job, Step.RESULT, run_dir, lambda log_file: self._engine.result(run_dir, log_file))
        if verdict.verdict is not FixVerdict.ACCEPTED:
            self._store.transition(job.id, FIX_NOT_ACCEPTED[verdict.verdict],
                                   f"{render.verdict_text(verdict.verdict, verdict.reason, verdict.power)}: {verdict.explanation}")
            return
        self._step(job, Step.COMPARE_FIX_WITH_HEAD, lambda _: self._compare_fix_with_head(job, run_dir))
        compared = self._store.job(job.id).data["fix_compared"]
        if compared["kind"] == NEEDS_REBASE:
            self._store.transition(job.id, Transition.NEED_REBASE, compared["reason"])
            return
        self._step(job, Step.OPEN_FIX_PULL_REQUEST, lambda _: self._open_fix_pull_request(job, run_dir))
        pull = self._store.job(job.id).data["fix_pull_request"]
        self._store.transition(job.id, Transition.SUCCEED, f"fix pull request {pull['html_url']}")

    def _measure_without_fix(self, job: Job, run_dir: Path, no_fix: str) -> None:
        """No fix to prove: the held-out set is run without one, so the repo still gets its measured areas."""
        self._store.update_data(job.id, no_fix=no_fix)
        self._agent_step(job, Step.RUN_HELD_OUT_BASELINE, run_dir, lambda cap, log_file: self._engine.run_held_out_baseline(
            run_dir, cap, log_file), self._engine.run_set_stops([HELD_OUT_BASELINE_LABEL]))
        self._result_step(job, Step.RESULT, run_dir, lambda log_file: self._engine.result_without_fix(run_dir, log_file))
        self._store.transition(job.id, Transition.END_WITHOUT_FIX, f"{no_fix}; the held-out set was measured without a fix")

    def _end_on_working_set(self, job: Job, run_dir: Path, transition: Transition, detail: str) -> None:
        """A fix that is not proved: the repo's pull requests get the areas the working-set baseline measured, named as
        the working set's. `Result` stays free for a job resumed with a larger budget."""
        self._result_step(job, Step.BASELINE_RESULT, run_dir, lambda log_file: self._engine.working_set_result(run_dir, log_file))
        self._store.transition(job.id, transition, detail)

    def _too_little_mined(self, job: Job, run_dir: Path) -> tuple[Transition, str] | None:
        """Read after Mine. The transition that ends the job and the reason, when Mine left nothing to validate.

        The reason is shown to the repo's users in the check on their pull requests.
        """
        mined = self._engine.mined(run_dir)
        self._store.update_data(job.id, mined={"merged_pull_requests": mined.merged_pull_requests, "candidates": mined.candidates})
        window = f"between {job.data['since']} and {job.data['until']}"
        if mined.merged_pull_requests == 0:
            self._step(job, Step.LOOK_UP_FORK_PARENT, lambda _: self._look_up_fork_parent(job))
            parent = self._store.job(job.id).data["fork_parent"]
            why = (f"It is a fork of `{parent}`, and a fork does not carry the pull requests of the repo it was forked from. "
                   f"Blamingo measures a repo on its own merged pull requests and does not read those of `{parent}`."
                   if parent else "Blamingo measures a repo on its own merged pull requests.")
            return Transition.END_NO_MERGED_PULL_REQUESTS, f"`{job.repo}` has no merged pull requests {window}. {why}"
        if mined.candidates == 0:
            return Transition.END_NO_VALIDATED_TASKS, (
                f"None of the {mined.merged_pull_requests} pull requests merged in `{job.repo}` {window} can be made into a task "
                f"that Blamingo can grade ({_counts(mined.by_state)}).")
        return None

    def _look_up_fork_parent(self, job: Job) -> str:
        parent = self._github.fork_parent(job.installation_id, job.repo)
        self._store.update_data(job.id, fork_parent=parent)
        return f"a fork of {parent}" if parent else "not a fork"

    def _too_few_tasks(self, job: Job, run_dir: Path) -> tuple[Transition, str] | None:
        """Read after Split, before the first step that spends. The transition that ends the job and the reason,
        when the repo has too few Validated tasks for `prove` to give any verdict but Inconclusive(TooFewTasks)."""
        sets, mined = self._engine.split_sets(run_dir), self._store.job(job.id).data["mined"]
        working, held_out = len(sets.working), len(sets.held_out)
        self._store.update_data(job.id, split={"working": working, "held_out": held_out})
        found = (f"The {mined['merged_pull_requests']} pull requests merged in `{job.repo}` between {job.data['since']} "
                 f"and {job.data['until']} gave")
        states = self._engine.task_states(run_dir)
        not_built = states.get("Rejected(ImageBuildFailed)", 0)
        if working + held_out == 0:
            if not_built:
                return Transition.END_ENVIRONMENT_FAILED, (
                    f"{found} {mined['candidates']} candidate tasks, and none was validated: for {not_built} of them the image "
                    f"that runs the repo's tests did not build ({_counts(states)}). That is a failure of Blamingo's environment "
                    "for this repo, not a finding about its tasks: it is not known whether those tasks would validate. "
                    "No agent was run.")
            return Transition.END_NO_VALIDATED_TASKS, (
                f"{found} {mined['candidates']} candidate tasks, and none of them passed validation ({_counts(states)}), "
                "so there is no task to run an agent on.")
        if held_out < MIN_HELD_OUT_TASKS:
            # A failed build says nothing about its task, so the count is named: a fix of the environment may be all
            # the repo needs to have enough tasks.
            builds = (f" For {not_built} of the {mined['candidates']} candidate tasks the image that runs the repo's tests did "
                      "not build, a failure of Blamingo's environment for this repo, so it is not known whether those tasks "
                      f"would validate ({_counts(states)})." if not_built else "")
            return Transition.END_TOO_FEW_TASKS, (
                f"{found} {working + held_out} validated tasks, {held_out} of them held out.{builds} "
                f"A fix can be proved only on {MIN_HELD_OUT_TASKS} or more held-out tasks, so no agent was run.")
        return None

    def _gap(self, job: Job, run_dir: Path, name: str, attempt: int) -> str:
        log_file = self._log_file(job, Step.GAP, attempt)
        json_file = log_file.with_suffix(".json")
        done = self._engine.gap(run_dir, name, json_file, log_file)
        if done.interrupted:
            raise StepInterrupted
        if done.exit_code not in (0, NO_FIX_EXIT):
            raise StepFailed(_exit_detail(done))
        ended = self._engine.gap_end(json_file)
        self._store.update_data(job.id, gap={"result": ended, "file": str(json_file)})
        return f"{ended}; {json_file}"

    def _plan_proof(self, job: Job, run_dir: Path, fix: dict, attempt: int) -> str:
        log_file = self._log_file(job, Step.PLAN_PROOF, attempt)
        plan_file = log_file.with_suffix(".json")
        if fix["made_by"] == "fix":
            try:
                self._engine.store_fix_as_variant(run_dir, fix["variant"])
            except ValueError as e:
                raise StepFailed(str(e)) from None
        done = self._engine.plan_proof(run_dir, fix["variant"], fix["outcome"], log_file, plan_file)
        if done.interrupted:
            raise StepInterrupted
        if done.exit_code != 0:
            raise StepFailed(_exit_detail(done))
        try:
            plan = self._engine.proof_plan(run_dir, plan_file)
        except ValueError as e:
            raise StepFailed(f"{e}; plan {plan_file}") from None
        if plan.does_not_apply_at:
            raise StepFailed(f"the fix {fix['variant']} does not apply at {len(plan.does_not_apply_at)} held-out base commits "
                             f"({', '.join(plan.does_not_apply_at)}); plan {plan_file}")
        self._store.update_data(job.id, proof_plan=dataclasses.asdict(plan))
        can_say = ("at least {min}: a proof that shows no gain can say that the fix has none" if plan.power >= plan.min_power
                   else "below {min}: the proof can accept the fix, and cannot say that it has no gain")
        return (f"{plan.rounds} rounds, power {plan.power:.2f}, {can_say.format(min=plan.min_power)}; "
                f"{plan.attempts_to_run} attempts to run, expected ${plan.expected_cost_usd:.2f}; plan {plan_file}")

    def _too_few_to_prove(self, job: Job) -> str | None:
        """Read after PlanProof, before any pilot or proof spend. `prove` judges only held-out tasks with a result in
        both arms, and needs MIN_HELD_OUT_TASKS of them. The plan says on how many working-set tasks the baseline has a
        result on the proof's outcome; the held-out set is taken to be like them."""
        data = self._store.job(job.id).data
        plan, working = data["proof_plan"], data["split"]["working"]
        expected = plan["held_out_tasks"] * plan["tasks"] / working
        if expected >= MIN_HELD_OUT_TASKS:
            return None
        return (f"The fix was not proved. A proof is judged only on held-out tasks with a {plan['outcome']} result in both "
                f"arms, and needs {MIN_HELD_OUT_TASKS} of them. The working-set baseline has a {plan['outcome']} result on "
                f"{plan['tasks']} of its {working} tasks; at that share the {plan['held_out_tasks']} held-out tasks give about "
                f"{expected:.1f}, so the proof would end Inconclusive(TooFewTasks). No pilot or proof attempt was started.")

    def _pilot_room(self, job: Job, run_dir: Path, fix: dict, attempt: int) -> str:
        """Draws the pilot's tasks and fixes its pass condition, before any pilot attempt."""
        working = self._engine.split_sets(run_dir).working
        seed = job.id
        tasks = sorted(random.Random(seed).sample(sorted(working), min(PILOT_TASKS, len(working))))
        log_file = self._log_file(job, Step.PILOT_ROOM, attempt)
        tasks_file, room_file = log_file.with_name("pilot-tasks.txt"), log_file.with_suffix(".json")
        tasks_file.parent.mkdir(parents=True, exist_ok=True)
        tasks_file.write_text(f"# random.Random({seed}).sample of the sorted working set\n" + "".join(f"{t}\n" for t in tasks))
        done = self._engine.pilot_room(run_dir, tasks_file, PILOT_ROUNDS, fix["outcome"], log_file, room_file)
        if done.interrupted:
            raise StepInterrupted
        if done.exit_code != 0:
            raise StepFailed(_exit_detail(done))
        room = self._engine.pilot_room_read(room_file)
        margin = max(1, math.ceil(PILOT_MARGIN_SHARE * room["room"]))
        self._store.update_data(job.id, pilot={"tasks": tasks, "seed": seed, "rounds": PILOT_ROUNDS, **room, "margin": margin})
        return f"room for a gain of {room['room']}, pass margin {margin}; tasks {tasks_file}, room {room_file}"

    def _judge_pilot(self, job: Job, run_dir: Path, fix: dict, attempt: int) -> str:
        log_file = self._log_file(job, Step.JUDGE_PILOT, attempt)
        compared_file = log_file.with_suffix(".json")
        done = self._engine.compare_pilot(run_dir, fix["outcome"], log_file, compared_file)
        if done.interrupted:
            raise StepInterrupted
        if done.exit_code != 0:
            raise StepFailed(_exit_detail(done))
        judged = self._engine.pilot_judged(compared_file)
        pilot = self._store.job(job.id).data["pilot"]
        gain = judged.passed_with - judged.passed_without
        decision = PilotDecision.PASSED if gain >= pilot["margin"] else PilotDecision.FAILED
        self._store.update_data(job.id, pilot=pilot | dataclasses.asdict(judged) | {"gain": gain, "decision": decision})
        return f"{decision}: a gain of {gain} on {judged.matched_cells} matched cells, margin {pilot['margin']}; {compared_file}"

    def _decide_proof(self, job: Job, run_dir: Path) -> dict:
        """Whether the pilot and the planned proof start, kept in the job's data under `proof`.

        A proof that stops at its cost cap has spent money and has no verdict, so the two start only when their planned
        cost, with a margin, fits what is left of the budget. The engine starts the last attempt of a command only
        while the cap still covers one attempt's limit, so that amount must fit too. The proof runs the plan's rounds
        whatever their power (decision 177). `Run` is decided once, before the pilot's first attempt: a pilot or proof
        under way has spent part of its planned cost and must not be turned down for that. `NeedsLargerBudget` is
        decided again each time the job runs, so a larger budget is seen.
        """
        data = self._store.job(job.id).data
        if data.get("proof", {}).get("decision") == ProofDecision.RUN:
            return data["proof"]
        plan, pilot, fix = data["proof_plan"], data["pilot"], data["fix"]
        budget, spent = self._config.diagnose_max_cost_usd, self._spent_usd(job, run_dir)
        pilot_attempts = len(pilot["tasks"]) * pilot["rounds"] * 2
        pilot_cost = pilot_attempts * plan["cost_usd_mean"]
        with_margin = PROOF_COST_MARGIN * (plan["expected_cost_usd"] + pilot_cost)
        needed = math.ceil((spent + with_margin + plan["attempt_limit_usd"]) * 100 - 1e-6) / 100
        proof = {"decision": ProofDecision.RUN, "rounds": plan["rounds"], "budget_needed_usd": needed}
        if budget is None or needed > budget:
            proof |= {"decision": ProofDecision.NEEDS_LARGER_BUDGET, "detail": (
                f"The pilot and the proof of the fix were not started, because their planned cost does not fit the job's "
                f"budget. From the working-set baseline, the proof runs {plan['rounds']} rounds per arm on the "
                f"{plan['held_out_tasks']} held-out tasks, with a power of {plan['power']:.2f}. Its {plan['attempts_to_run']} "
                f"attempts and the pilot's {pilot_attempts} are expected to cost ${plan['expected_cost_usd'] + pilot_cost:.2f} "
                f"at the baseline's mean cost per attempt, and ${with_margin:.2f} with the margin of {PROOF_COST_MARGIN - 1:.0%}. "
                f"The engine starts an attempt only while its cap covers the ${plan['attempt_limit_usd']:.2f} one attempt may "
                f"cost. The job has spent ${spent:.2f}, and its budget is {_budget_text(budget)}. "
                f"With BLAMINGO_DIAGNOSE_MAX_COST_USD at ${needed:.2f} or more, `blamingo-server resume {job.id}` or a server "
                f"start goes on with the pilot. The fix is kept as the variant {fix['variant']}.")}
        self._store.update_data(job.id, proof=proof)
        return proof

    def _run_dir(self, job: Job) -> Path:
        mined = next(s for s in self._store.steps(job.id) if s["name"] == Step.MINE and s["state"] == StepState.SUCCEEDED)
        return self._engine.run_dir(job.repo, _run_id(job, mined["attempt"]))

    def _wait_for_budget_before(self, job: Job, step: Step) -> None:
        if self._config.diagnose_max_cost_usd is None and not self._store.step_succeeded(job.id, step):
            self._store.transition(job.id, Transition.WAIT_FOR_BUDGET, NO_BUDGET)
            raise JobStopped

    def _spent_usd(self, job: Job, run_dir: Path) -> float:
        """What the job has spent so far. Called before every command that spends, so the spend of a `fix` command
        is kept in the job's data before the next `fix` writes over the file it is in."""
        fix_commands_usd = self._store.job(job.id).data.get("fix_commands_usd", {})
        latest = self._engine.fix_command_usd(run_dir)
        if latest and latest[0] not in fix_commands_usd:
            fix_commands_usd = {**fix_commands_usd, latest[0]: latest[1]}
            self._store.update_data(job.id, fix_commands_usd=fix_commands_usd)
        return self._engine.committed_usd(run_dir, fix_commands_usd)

    def _cost_cap(self, job: Job, step: Step, run_dir: Path) -> float:
        """The `--max-cost` for a step that spends: its limit on the job's total spend, less what the job has spent.

        The engine counts each command's spend from zero, so a step that is run again must not get its cap a second time.
        """
        budget, spent = self._config.diagnose_max_cost_usd, self._spent_usd(job, run_dir)
        limit = SPEND_LIMIT_SHARE[step] * budget
        cap = whole_cents(limit - spent)
        if cap <= 0:
            raise StepFailed(f"no budget left for {step}: the job has spent ${spent:.2f}, and {step} may bring that up to "
                             f"${limit:.2f} of the job's ${budget:.2f}")
        return cap

    def _check_agent_settings(self, job: Job) -> None:
        """Before every agent command: the settings a new attempt would get must be the ones of the job's first agent
        command, which this records. Otherwise the job ends before it pays for attempts no proof could set beside the
        ones it has."""
        try:
            now = dataclasses.asdict(self._engine.agent_settings_now(job.repo))
        except ValueError as e:
            raise StepFailed(f"the settings of a new agent attempt cannot be read: {e}") from None
        recorded = self._store.job(job.id).data.get("agent_settings")
        if recorded is None:
            self._store.update_data(job.id, agent_settings=now)
            return
        # A job recorded before a setting was compared has no value for it, which counts as a change.
        changed = [f"the {SETTING_NAMES.get(name, name.replace('_', ' '))} from {recorded.get(name, 'not recorded')} to {value}"
                   for name, value in now.items() if recorded.get(name) != value]
        if changed:
            raise StepEndsJob(Transition.END_SETTINGS_CHANGED, (
                f"The job stopped before its next agent run, because since its first one the engine changed {', '.join(changed)}. "
                "The engine compares arms only when they share these settings, and the attempts this job paid for ran with "
                "the old ones. Installing the app on the repo again starts a new job with the new settings."))

    def _check_ran_with(self, job: Job, run_dir: Path, run_sets_before: int) -> None:
        """After an agent command: it ran with the settings the server read before it, or the server's reading of the
        engine (`Engine.agent_settings_now`) is out of date and its check before each command means nothing."""
        ran = self._engine.ran_with(run_dir, run_sets_before)
        expected = self._store.job(job.id).data["agent_settings"]
        if ran is not None and dataclasses.asdict(ran) != expected:
            raise StepFailed(f"the engine ran with {dataclasses.asdict(ran)}, and the server read {expected} before the "
                             "command: the server's reading of the engine's settings (`Engine.agent_settings_now`) is out of date")

    def _spending_step(self, job: Job, step: Step, run_dir: Path, command: Callable[[float, Path], CommandResult],
                       stops: StopRecord, done_exit_codes: tuple[int, ...] = (0,)) -> None:
        self._wait_for_budget_before(job, step)
        self._stoppable_step(job, step, run_dir, command, stops, done_exit_codes, spends=True)

    def _agent_step(self, job: Job, step: Step, run_dir: Path, command: Callable[[float, Path], CommandResult],
                    stops: StopRecord) -> None:
        self._wait_for_budget_before(job, step)
        self._stoppable_step(job, step, run_dir, command, stops, spends=True, agents=True)

    def _stoppable_step(self, job: Job, step: Step, run_dir: Path, command: Callable[[float | None, Path], CommandResult],
                        stops: StopRecord, done_exit_codes: tuple[int, ...] = (0,), spends: bool = False,
                        agents: bool = False) -> None:
        """Runs a step whose engine command can stop part way (STOPPED_EXIT), in which case the same command continues.
        A stopped step is run again, up to STOPPED_MAX_TRIES tries in all. Exit STOPPED_EXIT counts as a stop only with
        an end this command recorded: `uv run` and the engine's argument parser exit with it too."""
        def action(attempt: int) -> str:
            log_file = self._log_file(job, step, attempt)
            if agents:
                self._check_agent_settings(job)
            cap = self._cost_cap(job, step, run_dir) if spends else None
            mark, run_sets_before = stops.mark(run_dir), self._engine.run_sets_count(run_dir)
            done = command(cap, log_file)
            if done.interrupted:
                raise StepInterrupted
            if agents:
                self._check_ran_with(job, run_dir, run_sets_before)
            if done.exit_code in done_exit_codes:
                return f"log {log_file}"
            end = stops.end(run_dir, mark)
            if done.exit_code != STOPPED_EXIT or end is None:
                auth = agents and self._engine.run_set_end_after(run_dir, run_sets_before) == STOPPED_BY_AUTH
                raise StepFailed(_exit_detail(done, stopped_by_auth=auth, no_end=done.exit_code == STOPPED_EXIT))
            kind = STOP_KIND_OF_END.get(end, StopKind.OTHER)
            if kind in WAIT_FOR:
                raise StepWaits(kind, f"the command ended {end}; log {log_file}")
            if kind is StopKind.BUDGET:
                # Another try would get the same limit less what this one spent, so it could not get further.
                raise StepFailed(f"the command ended {end}, so the job's budget does not cover {step}; log {log_file}")
            tries = 1 + sum(1 for s in self._store.steps(job.id) if s["name"] == step and s["state"] == StepState.INCOMPLETE)
            if tries >= STOPPED_MAX_TRIES:
                raise StepFailed(f"the command did not complete in {tries} tries; the last ended {end}, log {log_file}")
            raise StepIncomplete(f"the command ended {end}; try {tries} of {STOPPED_MAX_TRIES}, log {log_file}")

        while not self._step(job, step, action):
            pass

    def _result_step(self, job: Job, step: Step, run_dir: Path, command: Callable[[Path], CommandResult]) -> None:
        """Writes the run's result file and records it in the job's data as the one this job wrote, with its sha256 and
        the set its trust map counts. The check on a pull request reads only such a file (`_complete_check_run`)."""
        def action(attempt: int) -> str:
            log_file = self._log_file(job, step, attempt)
            done = command(log_file)
            if done.interrupted:
                raise StepInterrupted
            if done.exit_code != 0:
                raise StepFailed(_exit_detail(done))
            result_file = self._engine.run_result_file(run_dir)
            result.load(result_file)
            trust_map_set = self._engine.result_set(run_dir)
            self._store.update_data(job.id, result_file={
                "path": str(result_file), "sha256": hashlib.sha256(result_file.read_bytes()).hexdigest(), "set": trust_map_set})
            return f"result file {result_file}, its trust map of the {trust_map_set}; log {log_file}"
        self._step(job, step, action)

    def _compare_fix_with_head(self, job: Job, run_dir: Path) -> str:
        """`fix.json` holds whole files as they are after the patch at a commit older than the default branch's head.

        Committing one of them at head is right only if the file did not change in between.
        """
        fix = self._engine.fix(run_dir, self._engine.verdict(run_dir))
        patch = self._engine.variant_patch(self._store.job(job.id).data["fix"]["variant"])
        if fix is None:
            reason = (f"the engine wrote no fix.json for the accepted patch, so it did not apply at the run's newest base commit; "
                      f"apply {patch} by hand")
            self._store.update_data(job.id, fix_compared={"kind": NEEDS_REBASE, "reason": reason})
            return reason
        if fix.not_in_files:
            reason = (f"the proved patch does what the files of fix.json do not carry ({'; '.join(fix.not_in_files)}), "
                      f"so a commit of those files would not be the proved fix; apply {patch} by hand")
            self._store.update_data(job.id, fix_compared={"kind": NEEDS_REBASE, "reason": reason})
            return reason
        branch, head = self._github.default_branch_head(job.installation_id, job.repo)
        changed = [path for path in sorted(fix.files) if
                   self._github.blob_sha(job.installation_id, job.repo, path, head)
                   != self._github.blob_sha(job.installation_id, job.repo, path, fix.base_commit)]
        if changed:
            reason = (f"{', '.join(changed)} changed on {branch} between {fix.base_commit}, where the fix was made, and {head}; "
                      f"apply {patch} by hand")
            self._store.update_data(job.id, fix_compared={"kind": NEEDS_REBASE, "reason": reason})
            return reason
        self._store.update_data(job.id, fix_compared={"kind": APPLIES_AT_HEAD, "branch": branch, "head": head})
        return f"{len(fix.files)} files are the same at {head} on {branch} as at {fix.base_commit}"

    def _open_fix_pull_request(self, job: Job, run_dir: Path) -> str:
        data = self._store.job(job.id).data
        compared = data["fix_compared"]
        fix = self._engine.fix(run_dir, self._engine.verdict(run_dir))
        rules = self._engine.gap_rules(Path(data["gap"]["file"])) if data["fix"]["made_by"] == "gap" else None
        title, body = render.fix_pull_request(result.load(self._engine.run_result_file(run_dir)), rules)
        # The parent is the commit the files were compared with, so a default branch that moved since is not overwritten.
        pull = self._github.open_pull_request(job.installation_id, job.repo, compared["branch"], compared["head"],
                                              f"blamingo/fix-job-{job.id}", fix.files, title, title, body)
        self._store.update_data(job.id, fix_pull_request=pull)
        return pull["html_url"]

    def _log_file(self, job: Job, step: Step, attempt: int) -> Path:
        return self._config.state_dir / "logs" / f"job-{job.id}" / f"{step}-{attempt}.log"

    def _engine_step(self, job: Job, step: Step, command: Callable[[int, Path], CommandResult]) -> None:
        def action(attempt: int) -> str:
            log_file = self._log_file(job, step, attempt)
            done = command(attempt, log_file)
            if done.interrupted:
                raise StepInterrupted
            if done.exit_code != 0:
                raise StepFailed(_exit_detail(done))
            return f"log {log_file}"
        self._step(job, step, action)

    # Check

    def _check(self, job: Job) -> None:
        try:
            self._step(job, Step.CREATE_CHECK_RUN, lambda _: self._create_check_run(job))
            self._step(job, Step.LIST_CHANGED_FILES, lambda _: self._list_changed_files(job))
            if setups.file_of(self._config.setups_dir, job.repo).is_file():
                self._step(job, Step.COMPARE_SETUPS, lambda attempt: self._compare_setups(job, attempt))
            self._step(job, Step.COMPLETE_CHECK_RUN, lambda _: self._complete_check_run(job))
        except JobStopped:
            failed = self._store.job(job.id)
            if failed.state is JobState.FAILED and "check_run_id" in failed.data:
                self._close_unfinished_check_run(failed)
            raise
        self._store.transition(job.id, Transition.SUCCEED)

    def _create_check_run(self, job: Job) -> str:
        # The external id is this job's own, so a step that is run again finds the check run it already made.
        check_run_id = self._github.create_check_run(job.installation_id, job.repo, job.data["head_sha"], f"blamingo-job-{job.id}",
                                                     REVIEW_CHECK_NAME)
        self._store.update_data(job.id, check_run_id=check_run_id)
        return f"check run {check_run_id}"

    def _list_changed_files(self, job: Job) -> str:
        paths = self._github.pull_request_files(job.installation_id, job.repo, job.data["number"])
        self._store.update_data(job.id, changed_paths=paths)
        return f"{len(paths)} files"

    def _compare_setups(self, job: Job, attempt: int) -> str:
        """The repo's two setups side by side, as the engine's `compare` prints them on the stored run its setups file
        names. Kept in the job's data, so the check shows exactly what this step read."""
        try:
            comparison = setups.load(setups.file_of(self._config.setups_dir, job.repo))
        except setups.SetupsInvalid as e:
            raise StepFailed(str(e)) from None
        labels = [s.label for s in comparison.setups]
        log_file = self._log_file(job, Step.COMPARE_SETUPS, attempt)
        compared_file = log_file.with_suffix(".json")
        done = self._engine.compare_setups(self._config.runs_dir / comparison.run, labels, log_file, compared_file)
        if done.interrupted:
            raise StepInterrupted
        if done.exit_code != 0:
            raise StepFailed(_exit_detail(done))
        compared = self._engine.setups_compared(compared_file, labels)
        if compared.matched_tasks == 0:
            raise StepFailed(f"{', '.join(labels)} of {comparison.run} have no task Graded in both; {compared_file}")
        self._store.update_data(job.id, setups={"run": comparison.run, "source": comparison.source,
                                                "names": [s.name for s in comparison.setups], **dataclasses.asdict(compared)})
        return f"{compared.matched_tasks} tasks compared; {compared_file}"

    def _complete_check_run(self, job: Job) -> str:
        """Shows only a result file that a Diagnose job of this repo wrote, as it wrote it: a file written by hand, or
        by any other run of the engine, is never shown as the repo's measurement."""
        data = self._store.job(job.id).data
        diagnosed = [j for j in self._store.jobs(repo=job.repo) if j.kind is JobKind.DIAGNOSE]
        written = [j for j in diagnosed if "result_file" in j.data]
        measured, trust_map_set, no_result, proof, shown = None, render.HELD_OUT, None, None, "no result file"
        if written:
            own = written[-1].data["result_file"]
            path = Path(own["path"])
            if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == own["sha256"]:
                measured, trust_map_set, shown = result.load(path), own["set"], f"result file {path} of job {written[-1].id}"
                if trust_map_set == render.HELD_OUT and "verdict" in written[-1].data:
                    proof = {k: written[-1].data[k] for k in ("verdict", "reason", "power", "power_rule")}
            else:
                no_result = (f"The result file that Blamingo's job {written[-1].id} wrote for this repo was changed or removed "
                             "since, so it is not shown, and no area has a pass rate.")
                shown = f"refused {path}: not the file job {written[-1].id} wrote"
        elif diagnosed and diagnosed[-1].state in NOT_MEASURABLE:
            no_result = f"Blamingo could not measure this repo, so no area has a pass rate.\n{diagnosed[-1].detail}"
        output = render.check_output(data["changed_paths"], measured, no_result, trust_map_set, proof, data.get("setups"))
        self._github.complete_check_run(job.installation_id, job.repo, data["check_run_id"], "neutral", output)
        return shown

    def _close_unfinished_check_run(self, job: Job) -> None:
        """So a failed job does not leave its check spinning on the pull request for ever."""
        try:
            self._github.complete_check_run(job.installation_id, job.repo, job.data["check_run_id"], "neutral",
                                            render.check_not_finished_output())
        except GitHubError:
            log.exception("job %s: could not close check run %s", job.id, job.data["check_run_id"])

    # Vault

    def _vault_job(self, job: Job) -> None:
        """One run of one of the vault repo's workflows for a task: Dispatch, WaitForRun, ReadResult, and for a judge
        run PostSealedCheck. The task's stage moves only when the job ends, so a judged task shows its check's fate. A
        job that fails moves its task in the transaction that fails it (`_fail`)."""
        kind = VaultJob(job.data["job"])
        while not self._step(job, Step.DISPATCH, lambda attempt: self._dispatch(job, kind, attempt)):
            pass
        self._step(job, Step.WAIT_FOR_RUN, lambda _: self._wait_for_run(job, kind))
        self._step(job, Step.READ_RESULT, lambda _: self._read_result(job, kind))
        if kind is VaultJob.JUDGE:
            self._step(job, Step.POST_SEALED_CHECK, lambda _: self._post_sealed_check(job))
        data = self._store.job(job.id).data
        with self._store.transaction():
            detail = self._record_vault_result(data, check_outcome(data["check"]) if kind is VaultJob.JUDGE else None)
            relay.take_up_waiting_head(self._store, data["task"])
            self._store.transition(job.id, Transition.SUCCEED, detail)

    def _record_vault_result(self, data: dict, check: CheckOutcome | None) -> str:
        """Moves the task by the result its vault job read, and for a judge run records `check`; returns the detail. A
        judge's CapReached judged nothing, so the task goes back as it was and keeps its last result."""
        kind, result = VaultJob(data["job"]), data["result"]
        detail = f"{kind} {result.get('state')}"
        running = frozenset({RUNNING_STAGE[kind]})
        if kind is VaultJob.JUDGE and result.get("state") == CAP_REACHED:
            self._store.move_task(data["task"], running, TaskStage(data["returns_to"]), detail)
            self._store.record_judge_run(data["task"], JudgeRunState.CAP_REACHED, check)
            return detail
        self._store.record_result(data["task"], running, vault.stage_after(kind, result), result, detail)
        if kind is VaultJob.JUDGE:
            self._store.record_judge_run(data["task"], JudgeRunState.RESULT_READ, check)
        return detail

    def _settle_failed_vault_job(self, job: Job, failure: VaultJobFailure, detail: str) -> None:
        """Called in the transaction that fails the job. A run whose ReadResult succeeded is not failed: the result
        stands, and a judge's check that was not posted is PostFailed. Otherwise a failed start or seal run ends the
        task, and a failed judge run, one whose result is a wrapper state or a state the server does not know among
        them, judged nothing: the task goes back to the stage it had, Sealed or Judged, a NoticeCheck job is queued to
        post the check that says the run failed unless the head is not its pull request's (`relay.post_refusal`), and a
        later change, or the same head again, can be judged."""
        data = self._store.job(job.id).data
        kind, task_id = VaultJob(data["job"]), data["task"]
        if self._store.step_succeeded(job.id, Step.READ_RESULT):
            check = None
            if kind is VaultJob.JUDGE:
                check = check_outcome(data["check"]) if self._store.step_succeeded(job.id, Step.POST_SEALED_CHECK) else POST_FAILED
            self._record_vault_result(data, check)
        elif kind is not VaultJob.JUDGE:
            self._store.end_task(task_id, frozenset({RUNNING_STAGE[kind]}), ENDING_OF_FAILURE[failure], f"{kind} {detail}")
        else:
            task = self._store.task(task_id)
            head = data["inputs"]["head"]
            installation_id = self._store.installation_of(task.repo)
            refusal = relay.post_refusal(self._store, task, head, data.get("pull_request"))
            if installation_id is None:
                check = NOT_INSTALLED
            elif refusal is not None:
                check = CheckOutcome(CheckState.CHECK_NOT_POSTED, None, refusal)
            else:
                judged_nothing = {"state": data["result"].get("state")} if failure in JUDGED_NOTHING else {}
                relay.queue_notice(self._store, task.repo, installation_id, head, Notice.JUDGE_RUN_FAILED, task_id,
                                   failure=failure, judge_job=job.id,
                                   run_time_limit=data.get("run_time_limit", RunTimeLimit.NOT_KNOWN), **judged_nothing)
                check = QUEUED_CHECK
            self._store.move_task(task_id, frozenset({TaskStage.JUDGING}), TaskStage(data["returns_to"]), f"{kind} {detail}")
            self._store.record_judge_run(task_id, JUDGE_RUN_OF_FAILURE[failure], check)
        relay.take_up_waiting_head(self._store, task_id)

    def _post_check(self, job: Job, repo: str, installation_id: int, head: str, shown: sealedcheck.SealedCheck) -> int:
        """Posts `shown` as the check named Blamingo on `head` of `repo` as the app; returns the check run's id. The
        check run's external id is this job's own, so a step that is run again finds the check run it already made."""
        check_run_id = self._github.create_check_run(installation_id, repo, head, f"blamingo-job-{job.id}", SEALED_CHECK_NAME)
        self._github.complete_check_run(installation_id, repo, check_run_id, shown.conclusion,
                                        {"title": shown.title, "summary": shown.summary, "text": shown.text})
        return check_run_id

    def _vault_pause(self) -> None:
        if self._stop.wait(self._config.vault_poll_seconds):
            raise StepInterrupted

    def _dispatch(self, job: Job, kind: VaultJob, attempt: int) -> str:
        """An earlier attempt may have dispatched the run before the server stopped or the answer was lost, and GitHub
        lists a new run only some time after, so a later attempt first waits for that run to show."""
        name = vault.run_name(kind, job.data["task"], job.data["request"])
        if attempt > 1:
            deadline = time.monotonic() + RUN_LISTED_WITHIN_SECONDS
            while self._earlier_run_state(kind, job) is VaultRunState.NOT_FOUND:
                if time.monotonic() >= deadline:
                    break
                self._vault_pause()
            else:
                return f"the run {name} of an earlier dispatch is listed"
            if attempt > DISPATCH_ATTEMPTS:
                raise StepFailed(f"{kind}.yml was dispatched {DISPATCH_ATTEMPTS} times and no run {name} is listed")
        try:
            self._vault.dispatch(kind, job.data["inputs"])
        except GitHubError as e:
            if e.answer_lost:
                raise StepIncomplete(f"the answer to the dispatch was lost, so it may have been carried out: {e}") from None
            raise
        return f"dispatched {kind}.yml on {vault.WORKFLOW_BRANCH} as {name}"

    def _earlier_run_state(self, kind: VaultJob, job: Job) -> VaultRunState:
        """A lost answer counts as not listed yet, so the look goes on until the deadline."""
        try:
            return self._vault.find_run(kind, job.data["task"], job.data["request"]).state
        except GitHubError as e:
            if not e.answer_lost:
                raise
            log.warning("job %s: the list of runs did not come: %s", job.id, e)
            return VaultRunState.NOT_FOUND

    def _wait_for_run(self, job: Job, kind: VaultJob) -> str:
        """Looks at the run until it completes, for as long as it takes. A run never listed is given up on, since its
        dispatch was not carried out. A lost answer while looking is looked at again."""
        name = vault.run_name(kind, job.data["task"], job.data["request"])
        listed_by = time.monotonic() + RUN_LISTED_WITHIN_SECONDS
        while True:
            try:
                run = self._vault.find_run(kind, job.data["task"], job.data["request"])
            except GitHubError as e:
                if not e.answer_lost:
                    raise
                log.warning("job %s: the list of runs did not come: %s", job.id, e)
            else:
                if run.state is VaultRunState.COMPLETED:
                    if kind is not VaultJob.JUDGE:
                        return f"{name} completed {run.conclusion}"
                    # Read now, while no transaction is open: a failed run's check says whether it hit its time limit.
                    limit = self._vault.run_time_limit(run)
                    self._store.update_data(job.id, run_time_limit=limit)
                    return f"{name} completed {run.conclusion}, time limit {limit}"
                if run.state is VaultRunState.RUNNING:
                    listed_by = math.inf
                elif time.monotonic() >= listed_by:
                    raise StepFailed(f"no run {name} is listed {RUN_LISTED_WITHIN_SECONDS} seconds after its dispatch")
            self._vault_pause()

    def _read_result(self, job: Job, kind: VaultJob) -> str:
        task, request = job.data["task"], job.data["request"]
        try:
            read = self._vault.read_result(kind, task, request)
        except vault.VaultRunEndedWithoutResult as e:
            raise VaultRunFailed(VaultJobFailure.VAULT_RUN_ENDED_WITHOUT_RESULT, str(e)) from None
        except ValueError as e:
            raise StepFailed(f"{vault.result_path(kind, task, request)} is not JSON: {e}") from None
        if not isinstance(read, dict) or read.get("task") != task:
            raise StepFailed(f"{vault.result_path(kind, task, request)} is not a JSON object of the task {task}")
        self._store.update_data(job.id, result=read)
        if kind is VaultJob.JUDGE and (failure := vault.judge_run_failure(read)) is not None:
            raise VaultRunFailed(failure, f"{kind} {read.get('state')!r}: the result is not a verdict, so nothing was judged")
        return f"{kind} {read.get('state')}"

    def _post_sealed_check(self, job: Job) -> str:
        """Posts the check named Blamingo on the judged head as the app, or records why nothing was posted. The judge's
        result stands either way, so a check GitHub refuses does not fail the job."""
        data = self._store.job(job.id).data
        check = self._post_judged(job, self._store.task(data["task"]), data, data.get("pull_request"))
        self._store.update_data(job.id, check=dataclasses.asdict(check))
        return " ".join(str(value) for value in dataclasses.astuple(check) if value is not None)

    def _post_judged(self, job: Job, task: Task, judge_data: dict, pull_request: int | None) -> CheckOutcome:
        """Posts, as `job`'s check run, the check of a judge job's result (`judge_data`) on its head, and says what
        became of it. Nothing is posted without an installation, or for a task whose pull request the head is not
        (`relay.post_refusal`); on a head that is also another task's pull request's, a failure that says so is
        posted instead of the verdict (decision 229)."""
        head, judged = judge_data["inputs"]["head"], judge_data["result"]
        installation_id = self._store.installation_of(task.repo)
        if installation_id is None:
            return NOT_INSTALLED
        if (reason := relay.post_refusal(self._store, task, head, pull_request)) is not None:
            log.info("job %s: the check of task %s on %s is not posted: %s", job.id, task.id, head, reason)
            return CheckOutcome(CheckState.CHECK_NOT_POSTED, None, reason)
        if (other := relay.task_sharing_head(self._store, task, head)) is not None:
            shown = sealedcheck.head_of_another_task_check(other.id, other.binding.number)
        else:
            # A result with no certificate by its state, such as a fault of the job, needs no key, so a key that cannot
            # be read never makes its check a rejected certificate.
            shown = sealedcheck.uncertified_check(judged)
        if shown is None:
            try:
                shown = sealedcheck.sealed_check(judged, self._vault.signing_public_key(), task.repo, head, task.id)
            except (GitHubError, vault.VaultTokenUnusable) as e:
                log.warning("job %s: the vault's public signing key could not be read: %s", job.id, e)
                shown = sealedcheck.signing_key_not_read_check(
                    judged, "the server could not read the vault's public signing key from the vault repo")
        try:
            self._post_check(job, task.repo, installation_id, head, self._about_task(shown, task.id))
        except GitHubError as e:
            log.warning("job %s: the check on %s of %s was not posted: %s", job.id, head, task.repo, e)
            return POST_FAILED
        return CheckOutcome(shown.state, shown.conclusion, None)

    def _about_task(self, shown: sealedcheck.SealedCheck, task_id: str) -> sealedcheck.SealedCheck:
        sealed = self._store.sealed_ticket(task_id)
        return sealedcheck.about_task(shown, task_id, sealed.ticket, sealed.behaviours)

    # Notices

    def _notice_check(self, job: Job) -> None:
        """Posts a NoticeCheck job's check. For a failed judge run, the task's check becomes Posted while that run is
        the task's latest (`Store.settle_notice_check`); a job that fails makes it PostFailed (`_fail`). A failed run's
        notice whose head a later judge job has is Superseded and posts nothing, so it never covers a newer verdict."""
        of_a_judge_job = job.data["notice"] in NOTICES_OF_A_JUDGE_JOB
        if of_a_judge_job and any(later.id > job.data["judge_job"] and later.data["inputs"]["head"] == job.data["head_sha"]
                                  for later in self._store.judge_jobs(job.data["task"])):
            self._store.transition(job.id, Transition.SUPERSEDE, "a later judge job has this head")
            return
        if job.data["notice"] == Notice.VERDICT:
            self._verdict_notice(job)
            return
        self._step(job, Step.POST_NOTICE_CHECK, lambda _: (
            f"check run {self._post_check(job, job.repo, job.installation_id, job.data['head_sha'], self._notice_shown(job))}"))
        with self._store.transaction():
            if of_a_judge_job:
                shown = _notice_of_job(job)
                self._store.settle_notice_check(job, CheckOutcome(shown.state, shown.conclusion, None))
            self._store.transition(job.id, Transition.SUCCEED)

    def _verdict_notice(self, job: Job) -> None:
        """Posts the check of an earlier judge job on its head, as that job would have posted it now, with no new run;
        the task's check becomes what became of it while that judge job is the task's latest."""
        judge = self._store.job(job.data["judge_job"])

        def post(_: int) -> str:
            check = self._post_judged(job, self._store.task(job.data["task"]), judge.data, None)
            self._store.update_data(job.id, check=dataclasses.asdict(check))
            return " ".join(str(value) for value in dataclasses.astuple(check) if value is not None)

        self._step(job, Step.POST_NOTICE_CHECK, post)
        with self._store.transaction():
            self._store.settle_notice_check(job, check_outcome(self._store.job(job.id).data["check"]))
            self._store.transition(job.id, Transition.SUCCEED)

    def _notice_shown(self, job: Job) -> sealedcheck.SealedCheck:
        """The check a NoticeCheck job posts; every one but TaskNotFound names its task and shows its ticket."""
        shown = _notice_of_job(job)
        return shown if job.data["notice"] == Notice.TASK_NOT_FOUND else self._about_task(shown, job.data["task"])

    # Failing a job

    def _fail(self, job: Job, detail: str, failure: VaultJobFailure, step_id: int | None = None, step_detail: str = "") -> None:
        """Marks the job Failed and, in the same transaction, settles what depends on it: a vault job's task, and the
        task's check that a NoticeCheck job for a failed judge run was to post. No call to GitHub sits between the two.
        `failure` says why a vault job failed; other jobs ignore it."""
        with self._store.transaction():
            if step_id is not None:
                self._store.end_step(step_id, StepState.FAILED, step_detail)
            self._store.transition(job.id, Transition.FAIL, detail)
            if job.kind is JobKind.VAULT:
                self._settle_failed_vault_job(job, failure, f"{failure}: {detail}" + (f": {step_detail}" if step_detail else ""))
            elif job.kind is JobKind.NOTICE_CHECK and job.data["notice"] in NOTICES_OF_A_JUDGE_JOB:
                self._store.settle_notice_check(job, POST_FAILED)

    # Steps

    def _step(self, job: Job, step: Step, action: Callable[[int], str]) -> bool:
        """Runs one step unless an earlier run of this job already finished it. `action` gets the attempt number.

        Returns False when the step ended Incomplete and is to be run again, True when it is done.
        """
        if self._store.step_succeeded(job.id, step):
            return True
        # A vault job does not act as the app, so it goes on whether or not the app is installed on the task's repo.
        if job.kind is not JobKind.VAULT and self._store.repo_state(job.repo) is RepoState.REMOVED:
            self._store.cancel_for_removal(job)
            raise JobStopped
        step_id, attempt = self._store.begin_step(job.id, step)
        try:
            detail = action(attempt)
        except StepInterrupted:
            self._store.end_step(step_id, StepState.INTERRUPTED, "the server stopped while this step ran")
            self._store.transition(job.id, Transition.REQUEUE_INTERRUPTED, f"the server stopped during {step}")
            raise JobStopped from None
        except StepIncomplete as e:
            self._store.end_step(step_id, StepState.INCOMPLETE, str(e))
            return False
        except StepWaits as e:
            self._store.end_step(step_id, StepState.STOPPED_BY_LIMIT, str(e))
            self._store.transition(job.id, WAIT_FOR[e.kind], _waiting_detail(job, step, e))
            raise JobStopped from None
        except StepEndsJob as e:
            self._store.end_step(step_id, StepState.FAILED, str(e))
            self._store.transition(job.id, e.transition, str(e))
            raise JobStopped from None
        except sqlite3.Error:
            # Not the step's failure. The step stays Running and is marked Interrupted at the next start.
            raise
        except Exception as e:
            if not isinstance(e, (StepFailed, GitHubError, result.ResultInvalid)):
                log.exception("job %s step %s", job.id, step)
            detail = str(e) if isinstance(e, StepFailed) else f"{type(e).__name__}: {e}"
            failure = e.failure if isinstance(e, VaultRunFailed) else VaultJobFailure.VAULT_JOB_FAILED
            self._fail(job, f"step {step} failed", failure, step_id, detail)
            raise JobStopped from None
        self._store.end_step(step_id, StepState.SUCCEEDED, detail)
        return True


def _notice_of_job(job: Job) -> sealedcheck.SealedCheck:
    """The check a NoticeCheck job posts, but a Verdict notice's, from its data alone, so the step and the task's
    record of it agree; before the task and ticket are added. A notice queued by a server before #468 has no
    `run_time_limit`, which is then not known."""
    named = job.data["task"]
    match Notice(job.data["notice"]):
        case Notice.TASK_NOT_FOUND:
            return sealedcheck.task_not_found_check(named)
        case Notice.TASK_ENDED:
            return sealedcheck.task_ended_check(named)
        case Notice.TASK_OF_ANOTHER_PULL_REQUEST:
            return sealedcheck.task_of_another_pull_request_check(job.data["pull_request"])
        case Notice.PULL_REQUEST_OF_ANOTHER_TASK:
            return sealedcheck.pull_request_of_another_task_check(named, job.data["named"])
        case Notice.JUDGE_RUN_FAILED:
            return sealedcheck.run_failed_check(VaultJobFailure(job.data["failure"]), job.data.get("state"),
                                                RunTimeLimit(job.data.get("run_time_limit", RunTimeLimit.NOT_KNOWN)))


def _waiting_detail(job: Job, step: Step, stopped: StepWaits) -> str:
    if stopped.kind is StopKind.DISK:
        return (f"{step} stopped because the disk where Docker keeps its data has less free space than the engine needs to "
                f"build an image: {stopped}. Free disk on the machine, then `blamingo-server resume {job.id}`; a server start "
                "queues the job again too, and the command goes on with the tasks it has not checked")
    wait = LIMIT_WAIT[TRANSITIONS[WAIT_FOR[stopped.kind]][1]]
    return (f"{step} stopped at a limit of the provider's key: {stopped}. `blamingo-server resume {job.id}` queues the job "
            f"again at once, and a server start does it once the job has waited {_duration(wait)}")


def _exit_detail(done: CommandResult, stopped_by_auth: bool = False, no_end: bool = False) -> str:
    why = ""
    if stopped_by_auth:
        why = ("the command ended StoppedByAuth: a session was not paid with the provider's key, and no repeat mends that "
               "(engine/README.md, API key); ")
    elif no_end:
        why = ("the command recorded no end of its own, so it did not stop part way: `uv run` and the engine's argument "
               "parser exit with 2 too; ")
    return f"{why}exit code {done.exit_code}, log {done.log_file}\n{done.log_tail}"


def _counts(by_state: dict[str, int]) -> str:
    return ", ".join(f"{count} {state}" for state, count in sorted(by_state.items()))


def _budget_text(budget: float | None) -> str:
    return "not set" if budget is None else f"${budget:.2f}"


def _duration(wait: timedelta) -> str:
    hours = wait // timedelta(hours=1)
    return f"{hours} hours" if hours else f"{wait // timedelta(minutes=1)} minutes"


def _run_id(job: Job, mine_attempt: int) -> str:
    # `mine` refuses a run directory that exists, so a Mine step that is run again needs a new one.
    return f"job-{job.id}-try-{mine_attempt}"
