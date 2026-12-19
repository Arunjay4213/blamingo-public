"""run-set: every task of a set under one or more arms, round by round, under a cost cap, resumable."""

import fcntl
import signal
import sys
import threading
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from enum import StrEnum

from . import apikey, gate, hostprograms, proc, sandbox, statement
from .agent import AttemptSpec, Limits, interrupt_unfinished, run_attempt
from .agentbinary import AgentBinary
from .config import AgentConfig, RepoConfig
from .images import ImageScope, bases_of, image_key_at, image_tag
from .report import counted_attempts
from .states import (AUTH_API_KEY, FLAGS_OFF, NOT_RECORDED, CostKind, Effort, Environment, ErrorReason, Provider, RunState,
                     SetResult, ShellAccess, StatementKind, StopCheck, TestCommandInPrompt, now)
from .stopcheck import STOP_CHECK_CAP
from .store import RunPaths, load_tasks, read_json, write_json
from .variants import NONE, Variant


class Admission(StrEnum):
    START = "Start"
    WAIT = "Wait"
    STOP = "Stop"


@dataclass(frozen=True)
class Arm:
    """One configuration under test: a label, and the variant, shell access, prompt and environment of its attempts."""

    label: str
    variant: Variant
    shell: ShellAccess
    test_command_in_prompt: TestCommandInPrompt
    environment: Environment = Environment.PREPARED
    # None until `run_set` sets the run's kind; TicketRewritten for the arm of the rewritten ticket.
    statement_kind: StatementKind | None = None
    stop_check: StopCheck = StopCheck.NONE

    def settings(self) -> dict:
        return {"variant": self.variant.record(), "shell": self.shell.value,
                "test_command_in_prompt": self.test_command_in_prompt.value, "environment": self.environment.value,
                "statement_kind": self.statement_kind.value, "stop_check": self.stop_check.value}

    def describe(self) -> str:
        text = f"{self.label} (variant {self.variant.name}"
        if self.shell is not ShellAccess.TEST_COMMAND_ONLY:
            text += f", shell {self.shell}, test command {self.test_command_in_prompt}"
        if self.environment is not Environment.PREPARED:
            text += f", environment {self.environment}"
        if self.stop_check is not StopCheck.NONE:
            text += f", stop check {self.stop_check} (cap {STOP_CHECK_CAP})"
        return text + f", statement {self.statement_kind})"


@dataclass(frozen=True)
class Planned:
    task_id: str
    arm: Arm
    number: int
    replaces: str | None


@dataclass(frozen=True)
class ErrorStop:
    """Stop when `errored` of the first `first` finished attempts ended Errored."""

    errored: int
    first: int

    def tripped(self, finished: list[dict]) -> bool:
        head = finished[: self.first]
        count = sum(1 for a in head if a["status"]["state"] == RunState.ERRORED
                    and a["status"]["reason"] != ErrorReason.INTERRUPTED)
        return count >= self.errored


# A rate-limit or overload end clears by itself, so one is left to the resume rule. This many finished attempts in a row
# is a limit that is not clearing, and every further attempt would end the same way.
LIMIT_ENDS_IN_A_ROW = 3
LIMIT_ENDS_THAT_CLEAR = {ErrorReason.RATE_LIMITED, ErrorReason.OVERLOADED}


def limit_stop(finished: list[dict]) -> SetResult | None:
    """The reason to start no more attempts after the latest finished one, when the account the attempts are paid from is it.

    A session that was not paid with the project's key stops at once: the next would spend a Claude login too.
    A usage limit stops at once: it lasts until its reset.
    """
    reasons = [a["status"].get("reason") for a in finished]
    if reasons[-1] == ErrorReason.AUTH_NOT_API_KEY:
        return SetResult.STOPPED_BY_AUTH
    if reasons[-1] == ErrorReason.USAGE_LIMIT:
        return SetResult.STOPPED_BY_USAGE_LIMIT
    if len(reasons) >= LIMIT_ENDS_IN_A_ROW and all(r in LIMIT_ENDS_THAT_CLEAR for r in reasons[-LIMIT_ENDS_IN_A_ROW:]):
        return SetResult.STOPPED_BY_RATE_LIMITS
    return None


class Budget:
    """The cost of this command so far, and whether one more attempt may start under the cap."""

    def __init__(self, cap_usd: float, max_attempt_usd: float):
        self.cap = cap_usd
        self.max_attempt = max_attempt_usd
        self.measured = 0.0
        self.unknown = 0

    @property
    def committed(self) -> float:
        """What the cap is checked against: measured cost, plus the most each attempt of unknown cost was allowed."""
        return self.measured + self.unknown * self.max_attempt

    def charge(self, attempt: dict) -> None:
        cost = attempt["cost"]
        if cost["kind"] == CostKind.MEASURED:
            self.measured += cost["usd"]
        elif cost["kind"] == CostKind.UNKNOWN:
            self.unknown += 1

    def summary(self) -> str:
        text = f"measured ${self.measured:.4f}"
        if self.unknown:
            text += f" + {self.unknown} attempts of unknown cost (counted ${self.max_attempt:.2f} each against the cap)"
        return f"{text}; cap ${self.cap}"

    def admit(self, running: int) -> Admission:
        # Every running attempt and the new one may each cost as much as one attempt is allowed. What attempts cost so
        # far says nothing sure about the next: a guess from the largest seen let a command pass its cap.
        if self.committed + (running + 1) * self.max_attempt <= self.cap:
            return Admission.START
        return Admission.WAIT if running else Admission.STOP


def counted_attempt(task: dict, label: str, number: int) -> dict | None:
    """The attempt that counts for (label, number), as `report.counted_attempts` gives it."""
    return next((a for a in counted_attempts(task, label) if a.get("number", 0) == number), None)


def plan(tasks: dict[str, dict], task_ids: list[str], arms: list[Arm], attempts: int) -> list[Planned]:
    """Round by round: attempt k of every task under every arm comes before any attempt k+1. Graded attempts are skipped.

    Inside a round each pass over the tasks gives neighbouring tasks different arms, and the arm a task starts with
    moves on by one each round, so the jobs running at any minute are spread over the arms.
    """
    out = []
    for number in range(1, attempts + 1):
        for turn in range(len(arms)):
            for position, task_id in enumerate(task_ids):
                arm = arms[(position + turn + number) % len(arms)]
                existing = counted_attempt(tasks[task_id], arm.label, number)
                if existing and existing["status"]["state"] == RunState.GRADED:
                    continue
                out.append(Planned(task_id, arm, number, existing["id"] if existing else None))
    return out


def next_to_start(pending: list[Planned], running: list[Planned]) -> Planned | None:
    """The first pending attempt of the earliest unfinished round whose task is free, or None when all must wait.

    A round ends before the next begins, so a slow round never overlaps the next one in some arms only.
    Two attempts of one task never run at once, whatever their arms: each rewrites the whole task file.
    """
    current = pending[0].number
    if any(p.number < current for p in running):
        return None
    busy = {p.task_id for p in running}
    return next((p for p in pending if p.number == current and p.task_id not in busy), None)


def balance(tasks: dict[str, dict], task_ids: list[str], arms: list[Arm], attempts: int) -> list[str]:
    """Lines that say how many cells each arm has Graded, and name every cell that is not Graded in all of them."""
    graded = {arm.label: 0 for arm in arms}
    uneven = []
    for task_id in task_ids:
        for number in range(1, attempts + 1):
            counted = {arm.label: counted_attempt(tasks[task_id], arm.label, number) for arm in arms}
            is_graded = {label: bool(a) and a["status"]["state"] == RunState.GRADED for label, a in counted.items()}
            for label in counted:
                graded[label] += is_graded[label]
            if not all(is_graded.values()):
                uneven.append(f"  not Graded in every arm: {task_id} #{number}: "
                              + ", ".join(f"{label} {_describe(a) if a else 'Missing'}" for label, a in counted.items()))
    cells = len(task_ids) * attempts
    lines = ["cells Graded per arm: " + ", ".join(f"{label} {n}/{cells}" for label, n in graded.items())
             + f"; Graded in every arm: {cells - len(uneven)}/{cells}"]
    if uneven:
        lines += uneven
        lines.append("  Repeat the same command, with every arm, to run these cells again. "
                     "compare counts the arms only on cells Graded in every arm.")
    return lines


# What an attempt from before a setting existed ran with.
LEGACY = {"variant": {"name": NONE}, "shell": ShellAccess.TEST_COMMAND_ONLY.value,
          "test_command_in_prompt": TestCommandInPrompt.NAMED.value, "effort": NOT_RECORDED,
          "claude_code_version": NOT_RECORDED, "auth": NOT_RECORDED, "provider": Provider.ANTHROPIC_API.value, "remote_flags": NOT_RECORDED, "environment": Environment.PREPARED.value,
          "statement_kind": statement.LEGACY_KIND.value, "stop_check": StopCheck.NONE.value, "limits": NOT_RECORDED}


def check_label_settings(tasks: list[dict], label: str, settings: dict) -> None:
    """A label names one configuration. Refuse to add attempts with other settings under it."""
    for task in tasks:
        for a in task.get("attempts", []):
            if a.get("label") != label:
                continue
            differ = {k: (a.get(k, LEGACY.get(k)), v) for k, v in settings.items() if a.get(k, LEGACY.get(k)) != v}
            if differ:
                sys.exit(f"label {label} already has attempts with other settings in {task['id']}: {differ}")


def told_otherwise(tasks: dict[str, dict], task_ids: list[str], label: str, kind: StatementKind | None) -> list[str]:
    """The tasks at which the label has an attempt that was told another statement than a new attempt of `kind` would be.

    A `recheck`, a `rewrite`, or an edit of the ticket template changes the statement of a task that has attempts, and
    a label is one configuration, so its attempts at a task must all have been told the same text. An attempt from
    before `statement_sha256` was recorded counts as told another.
    """
    return [task_id for task_id in task_ids
            if any(a.get("label") == label and a.get("statement_sha256") != statement.sha256(tasks[task_id], kind)
                   for a in tasks[task_id].get("attempts", []))]


def other_base_lines(made_on: dict, base_image: str) -> list[str]:
    """The lines a command prints so that a verdict or an attempt made on another base is never used without a note.

    `made_on` is `images.bases_of` for the command's tasks and labels. NotRecorded counts as another base.
    """
    def others(by_base: dict[str, int]) -> str:
        return ", ".join(f"{n} on {base}" for base, n in sorted(by_base.items()) if base != base_image)

    lines = []
    if others(made_on["validated_tasks"]):
        lines.append(f"Validate verdicts made in an image of another base: {others(made_on['validated_tasks'])}. "
                     "The verdicts are kept as stored; Grade runs in an image of the base above.")
    for label, by_base in sorted(made_on["graded_attempts"].items()):
        if others(by_base):
            lines.append(f"label {label} already has Graded attempts made in an image of another base: {others(by_base)}. "
                         "New attempts run in an image of the base above.")
    return lines


def _describe(attempt: dict) -> str:
    status = attempt["status"]
    return f"{status['state']}({status.get('outcome') or status.get('reason')})"


class Progress:
    """One line per finished attempt, printed and appended to the run's log, so a human can `tail -f` it."""

    def __init__(self, paths: RunPaths):
        self.path = paths.run_set_log
        self.lock = threading.Lock()

    def line(self, text: str) -> None:
        stamped = f"{now()} {text}"
        with self.lock:
            with open(self.path, "a") as log:
                log.write(stamped + "\n")
            try:
                print(stamped, flush=True)
            except OSError:
                # The reader of the output went away (a closed pipe). The log has the line, and the attempts already
                # paid for go on.
                pass


@contextmanager
def _run_lock(paths: RunPaths):
    """One run-set per run directory: workers rewrite whole task files, so two commands would overwrite each other."""
    with open(paths.lock_file, "w") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            sys.exit(f"another run-set holds {paths.lock_file}")
        yield


def run_set(cfg: RepoConfig, agent: AgentConfig, paths: RunPaths, task_ids: list[str], arms: list[Arm], model: str,
            effort: Effort, binary: AgentBinary, limits: Limits, attempts: int, jobs: int, max_cost: float,
            error_stop: ErrorStop, scope: ImageScope) -> SetResult:
    with _run_lock(paths):
        return _run_set(cfg, agent, paths, task_ids, arms, model, effort, binary, limits, attempts, jobs, max_cost,
                        error_stop, scope)


def _run_set(cfg: RepoConfig, agent: AgentConfig, paths: RunPaths, task_ids: list[str], arms: list[Arm], model: str,
             effort: Effort, binary: AgentBinary, limits: Limits, attempts: int, jobs: int, max_cost: float,
             error_stop: ErrorStop, scope: ImageScope) -> SetResult:
    twice = sorted({task_id for task_id in task_ids if task_ids.count(task_id) > 1})
    if twice:
        sys.exit(f"tasks named more than once: {', '.join(twice)}. A cell is one task, arm and round, and runs once.")
    progress = Progress(paths)
    provider = apikey.read().provider.value
    tasks = {t["id"]: t for t in load_tasks(paths)}
    unknown = [task_id for task_id in task_ids if task_id not in tasks]
    if unknown:
        sys.exit(f"not a task of this run: {', '.join(unknown)}. Name each task by its id, as its file in tasks/ is "
                 "named without .json")
    for task in tasks.values():
        found = interrupt_unfinished(paths, task)
        if found:
            progress.line(f"{task['id']}: marked {', '.join(found)} Errored(Interrupted), left unfinished by an earlier command")
    kind = statement.run_kind(read_json(paths.run_file))
    arms = [replace(arm, statement_kind=arm.statement_kind or kind) for arm in arms]
    # A refusal is made before any attempt, so leaving its task out of every arm depends on no outcome (decision 144).
    told_rewrite = any(arm.statement_kind is StatementKind.TICKET_REWRITTEN for arm in arms)
    refused = [{"task": task_id, "detail": detail} for task_id in task_ids
               if told_rewrite and (detail := statement.refused_rewrite(tasks[task_id]))]
    for left_out in refused:
        progress.line(f"{left_out['task']}: left out of every arm, its ticket rewrite was Refused ({left_out['detail']}) "
                      f"and an arm is told {StatementKind.TICKET_REWRITTEN}")
        task_ids = [task_id for task_id in task_ids if task_id != left_out["task"]]
    # An attempt is told its task's statement for its arm's kind, so every task must hold a whole one for every arm.
    not_ready = {f"{task_id} ({arm.label})": why for task_id in task_ids for arm in arms
                 if (why := statement.not_ready(tasks[task_id], kind, arm.statement_kind))}
    if not_ready:
        sys.exit(f"{len(not_ready)} tasks have no complete statement for an arm on the run's kind {kind} (run recheck, "
                 "then validate for the Candidates it leaves, and rewrite for an arm of kind TicketRewritten): "
                 + "; ".join(f"{t}: {why}" for t, why in list(not_ready.items())[:5]))
    # The stop check runs the checks the task's gate record says apply, so every task needs a current one.
    if any(arm.stop_check is StopCheck.REPO_CHECKS for arm in arms):
        no_gate = [task_id for task_id in task_ids if not gate.is_current(cfg, tasks[task_id])]
        if no_gate:
            sys.exit(f"an arm has stop check {StopCheck.REPO_CHECKS}, and {len(no_gate)} tasks have no current gate "
                     f"record (run `gate --run {paths.run_dir}` first): {', '.join(no_gate[:5])}")
    for arm in arms:
        check_label_settings(list(tasks.values()), arm.label,
                             {"agent": agent.name, "model": model, "effort": effort.value,
                              "claude_code_version": binary.version, "auth": AUTH_API_KEY, "provider": provider,
                              "remote_flags": FLAGS_OFF, "limits": asdict(limits), **arm.settings()})
        other = told_otherwise(tasks, task_ids, arm.label, arm.statement_kind)
        if other:
            sys.exit(f"label {arm.label} has attempts that were told another statement than a new attempt would be told, "
                     f"at {len(other)} tasks: {', '.join(other[:5])}. A recheck, a rewrite or an edit of the ticket "
                     "template changed it since, or the attempts are from before the statement was recorded; run the "
                     "arm under a new label.")
    host = hostprograms.versions()
    progress.line(f"base image {cfg.base_image}; host programs: {hostprograms.summary(host)}")
    made_on = bases_of([tasks[task_id] for task_id in task_ids], [arm.label for arm in arms])
    for line in other_base_lines(made_on, cfg.base_image):
        progress.line(line)
    todo = plan(tasks, task_ids, arms, attempts)
    # Every cell of a task needs the prepared image of its base commit, in which Grade runs, whatever its arm.
    image_of = {task_id: image_tag(cfg, image_key_at(cfg, paths.mirror, tasks[task_id]["base_commit"]))
                for task_id in {p.task_id for p in todo}}
    total = len(task_ids) * len(arms) * attempts
    names = ", ".join(arm.describe() for arm in arms)
    progress.line(f"run-set {names}: {len(task_ids)} tasks x {len(arms)} arms x {attempts} rounds, "
                  f"{total - len(todo)} already Graded, {len(todo)} to run; model {model}, effort {effort}, statement {kind}, "
                  f"Claude Code {binary.version} at {binary.path} (sha256 {binary.sha256[:12]}), auth {AUTH_API_KEY}, provider {provider}, remote flags {FLAGS_OFF}, jobs {jobs}, cap ${max_cost}, "
                  f"per attempt ${limits.max_budget_usd} / {limits.max_turns} turns / {limits.timeout_seconds}s")

    cancel = threading.Event()
    budget = Budget(max_cost, limits.max_budget_usd)
    finished: list[dict] = []
    finished_ids: list[str] = []
    # The command ends Completed unless something closes intake; the first reason to close it is the result.
    result = SetResult.COMPLETED

    def close_intake(reason: SetResult) -> None:
        nonlocal result
        if result is SetResult.COMPLETED:
            result = reason
            progress.line(f"{reason}: no new attempts start; {len(running)} running attempts finish")

    # The handler takes no lock, as cancel.set() does: a second signal can run the handler again inside the first, and
    # it would wait on the first one's lock forever. A hang-up under `uv run` brings two at once.
    signalled: list[int] = []

    def on_signal(signum, _frame) -> None:
        if signum == signal.SIGHUP:
            proc.drop_output()
        signalled.append(signum)

    def work(planned: Planned) -> dict:
        task = read_json(paths.task_file(planned.task_id))
        one = AttemptSpec(planned.arm.label, planned.number, model, effort, binary, limits, planned.arm.variant,
                          planned.arm.shell, planned.arm.test_command_in_prompt, planned.arm.environment,
                          planned.arm.statement_kind, planned.arm.stop_check)
        return run_attempt(cfg, agent, paths, task, one, scope, cancel, planned.replaces)

    pending = list(todo)
    running: dict[Future, Planned] = {}
    round_started = 0
    engine_error: str | None = None

    def count_finished(future: Future) -> None:
        planned = running.pop(future)
        try:
            attempt = future.result()
        except BaseException:
            # run_attempt itself raised, as from its last save of the task file on a full disk, or a SystemExit that is
            # no Exception (issue #256). What the attempt cost is not known, so the cap counts it at the attempt's limit.
            budget.unknown += 1
            finished_ids.append(f"{planned.task_id}/{planned.arm.label}#{planned.number} (raised)")
            raise
        budget.charge(attempt)
        finished.append(attempt)
        finished_ids.append(f"{planned.task_id}/{attempt['id']}")
        counts = {s: sum(1 for a in finished if _describe(a) == s) for s in sorted({_describe(a) for a in finished})}
        cost = f"${attempt['cost']['usd']:.4f}" if "usd" in attempt["cost"] else f"cost {attempt['cost']['kind']}"
        progress.line(f"{planned.task_id} {planned.arm.label}#{planned.number} {attempt['id']} {_describe(attempt)} "
                      f"{cost} {attempt['total_seconds']}s | {len(finished)}/{len(todo)} done {counts}; "
                      f"{budget.summary()}")
        # A command never runs a cell twice, so once no pending or running cell has a task of this image,
        # no cell of the command needs it again.
        tag = image_of[planned.task_id]
        if not any(image_of[p.task_id] == tag for p in [*pending, *running.values()]):
            scope.release(tag, progress.line)
        limit = limit_stop(finished)
        if limit:
            close_intake(limit)
        if limit is SetResult.STOPPED_BY_AUTH:
            # The attempts still running were started the same way, so they are stopped, not waited for.
            progress.line(f"{limit}: the running attempts are stopped. {attempt['status']['detail']}")
            cancel.set()
        if error_stop.tripped(finished):
            close_intake(SetResult.STOPPED_BY_ERRORS)

    def drain() -> None:
        """Wait for the running attempts after the loop failed, still counting each and still stopping them all on a
        signal. Nothing here may end the wait early: the pool would then wait for them with no signal heard."""
        while running:
            if signalled:
                cancel.set()
            done, _ = wait(running, timeout=1, return_when=FIRST_COMPLETED)
            for future in done:
                try:
                    count_finished(future)
                except BaseException:  # noqa: BLE001 - the first error is the one the command ends with
                    pass

    old_handlers = {s: signal.signal(s, on_signal) for s in proc.STOP_SIGNALS}
    try:
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            try:
                while True:
                    if signalled:
                        cancel.set()
                    if cancel.is_set():
                        close_intake(SetResult.STOPPED_BY_USER)
                    while result is SetResult.COMPLETED and pending and len(running) < jobs:
                        nxt = next_to_start(pending, list(running.values()))
                        if nxt is None:
                            break
                        admission = budget.admit(len(running))
                        if admission is Admission.STOP:
                            close_intake(SetResult.STOPPED_BY_BUDGET)
                        if admission is not Admission.START:
                            break
                        if nxt.number != round_started:
                            round_started = nxt.number
                            progress.line(f"round {round_started} of {attempts} starts")
                        pending.remove(nxt)
                        running[pool.submit(work, nxt)] = nxt
                    if not running:
                        break
                    done, _ = wait(running, timeout=1, return_when=FIRST_COMPLETED)
                    for future in done:
                        count_finished(future)
            except BaseException as e:
                engine_error = f"{type(e).__name__}: {e}"[-1500:]
                result = SetResult.STOPPED_BY_ENGINE_ERROR
                try:
                    progress.line(f"{result}: {engine_error}; no new attempts start; {len(running)} running attempts "
                                  "finish, and a signal stops them")
                except Exception:  # noqa: BLE001 - the log may be what failed; the drain must still run
                    pass
                drain()
                raise
    finally:
        for s, handler in old_handlers.items():
            signal.signal(s, handler)
        # In `finally`, so the spend of a command that failed is recorded too, and first, before any line that may fail.
        run = read_json(paths.run_file)
        run.setdefault("run_sets", []).append({
            "at": now(), "arms": [{"label": arm.label, **arm.settings()} for arm in arms],
            "agent": agent.name, "model": model, "effort": effort, "claude_code_version": binary.version,
            "statement_kind": kind, "agent_binary": binary.record(), "auth": AUTH_API_KEY, "provider": provider, "remote_flags": FLAGS_OFF,
            "base_image": cfg.base_image, "made_on_base_before": made_on, "host": host, "tasks": task_ids,
            "rewrite_refused": refused,
            "attempts": attempts, "jobs": jobs, "max_cost_usd": max_cost, "limits": asdict(limits),
            "result": result, "engine_error": engine_error, "attempts_finished": finished_ids,
            "spent_usd": round(budget.measured, 6), "unknown_cost_attempts": budget.unknown,
        })
        write_json(paths.run_file, run)
        left = sandbox.blamingo_containers()
        progress.line(f"run-set {', '.join(arm.label for arm in arms)}: {result}; {len(finished)} attempts finished, "
                      f"{len(pending)} not started; {budget.summary()}; Blamingo containers left: {len(left)}")
        for line in balance({t["id"]: t for t in load_tasks(paths)}, task_ids, arms, attempts):
            progress.line(line)
    return result
