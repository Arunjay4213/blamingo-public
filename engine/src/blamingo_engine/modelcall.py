"""One model call with a structured answer, started like an agent, measured and capped like one; and the pool that runs
the calls of one command several at once under its cost cap."""

import json
import random
import threading
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass
from pathlib import Path

from . import apikey, proc
from .agent import (auth_not_api_key, claude_code_env, limit_end, model_details, read_claude_results,
                    reported_api_key_source, reported_fast_mode_reason, result_events, run_claude_code)
from .agentbinary import AgentBinary
from .config import expand
from .runset import LIMIT_ENDS_IN_A_ROW, LIMIT_ENDS_THAT_CLEAR
from .states import AUTH_API_KEY, FLAGS_OFF, NOT_RECORDED, CallEnd, CallsStop, CostKind, ErrorReason

# Claude Code in headless mode, the engine's own copy, flags checked against `--help` of 2.1.326 on a Linux VM. `--tools ""`
# gives the model no tool, so it reads only the text the engine hands it, and `--system-prompt` replaces Claude Code's own.
# A call with a `Reader` gets only file tools that read, and `--restricted` holds them in its working directory.
# `--output-format stream-json` (which needs `--verbose`) prints the session line by line. The first line names the
# source of the API key, which the one object of `--output-format json` does not. The last line is that object, with the
# answer under `structured_output` when `--json-schema` is set.
# A call records the version and sha256 of the copy it started.
COMMAND = [
    "{binary}", "-p",
    "--model", "{model}",
    "--output-format", "stream-json",
    "--verbose",
    "--json-schema", "{schema}",
    "--system-prompt", "{system}",
    "--tools", "{tools}",
    "--max-budget-usd", "{max_budget_usd}",
    "--safe-mode",
    "--restricted",
    "--strict-mcp-config",
    "--no-session-persistence",
    "--permission-prompts", "none",
    "--",
    "{prompt}",
]
# Each call sends a different text once, so writing it to the prompt cache is paid for and never read back.
ENV = {"DISABLE_PROMPT_CACHING": "1"}
TIMEOUT_SECONDS = 600
# The most one call may cost, and what a call that reported no cost is counted at.
MAX_CALL_COST_USD = 0.25
# Linux refuses a single argument above 128 KiB, and the prompt is one argument.
MAX_PROMPT_BYTES = 120_000
NOT_COVERED = "not started: the cost cap cannot cover another call"
NOT_STARTED_LIMITS = f"not started: {LIMIT_ENDS_IN_A_ROW} calls in a row ended on a rate limit or an overloaded API"
# Calls of one command at once unless `--calls` says otherwise. Each Foundry deployment takes 1,000 requests and
# 1,000,000 tokens a minute (read with `az` on 2026-11-18). The heaviest calls in the stored records, cluster's, used
# 143,544 tokens a minute each while they ran, cache reads counted, so 6 at once stay under the token limit.
DEFAULT_CALLS = 6
MOST_CALLS = 16
# A try that ended on a rate limit or an overloaded API is tried again after BACKOFF_SECONDS * 2^(n - 1) for the n-th
# such end, times a random factor from 1 to 2 so that calls refused together do not come back together, up to
# MAX_TRIES tries in all. Claude Code 2.1.326 has already tried the request again itself by then (10 times over
# 175 seconds for a 429, 2 times for a 529, seen against a stand-in API).
BACKOFF_SECONDS = 15.0
MAX_TRIES = 4


class AuthNotApiKey(Exception):
    """A call was not paid with the project's key of the provider. The command ends at once: every further call would
    spend the same way."""


@dataclass(frozen=True)
class ModelCall:
    end: CallEnd
    output: dict | None
    record: dict


@dataclass(frozen=True)
class Reader:
    """File tools for a call that reads a folder, its working directory. `--restricted` holds the file tools there."""

    tools: str
    max_turns: int


class Budget:
    """The model calls of one command: its cost cap, the room the running calls hold of it, and whether more may start."""

    def __init__(self, max_cost: float, max_call_cost: float = MAX_CALL_COST_USD):
        self.max_cost = max_cost
        # The most one call of this command may cost, and what a try that reported no cost is counted at.
        self.max_call_cost = max_call_cost
        self.spent = 0.0
        self.unknown_cost_calls = 0
        self.stop: CallsStop | None = None
        # Set when the command ends at once: every Claude Code process still running is killed.
        self.cancel = threading.Event()
        self._held = 0.0
        self._running = 0
        self._largest = 0.0
        self._limit_ends = 0
        self._lock = threading.Lock()

    def hold(self) -> "Reservation | CallsStop | None":
        """The room of one more call, the reason no more start, or None while the room is held by running calls.

        With no call running it is the rule of one call at a time: a call starts while what was spent plus the largest
        try seen stays below the cap, and may spend the rest of the cap up to its maximum. Beside running calls, a call
        starts only when its whole maximum fits beside what was spent and what they hold. A call's maximum is the
        `--max-budget-usd` it is started with, so the calls at once never hold more than the cap.
        """
        with self._lock:
            if self.stop:
                return self.stop
            if self._running == 0:
                if self.spent + self._largest >= self.max_cost:
                    self.stop = CallsStop.BUDGET
                    return self.stop
                usd = round(min(self.max_call_cost, self.max_cost - self.spent), 4)
            elif self.spent + self._held + self.max_call_cost <= self.max_cost + 1e-9:
                usd = self.max_call_cost
            else:
                return None
            self._running += 1
            self._held += usd
            return Reservation(self, usd)

    def halt(self, reason: CallsStop) -> None:
        """Start no more calls. The calls running end as they would."""
        with self._lock:
            self.stop = self.stop or reason

    def ended(self, limit: ErrorReason | None) -> None:
        """One call ended, after all its tries, on `limit` or on none. LIMIT_ENDS_IN_A_ROW in a row stop the calls, as
        run-set stops its attempts: such a limit is not clearing, and every further call would end the same way."""
        with self._lock:
            self._limit_ends = self._limit_ends + 1 if limit in LIMIT_ENDS_THAT_CLEAR else 0
            if self._limit_ends >= LIMIT_ENDS_IN_A_ROW and not self.stop:
                self.stop = CallsStop.RATE_LIMITS


class Reservation:
    """The room one call holds of its command's cap until it ends, less what its tries have spent."""

    def __init__(self, budget: Budget, usd: float):
        self.budget = budget
        self.left = usd
        self._open = True

    def hold(self) -> "Reservation | CallsStop":
        return self if self._open else CallsStop.BUDGET

    def charge(self, cost: dict) -> None:
        """What one try cost; a try with no cost reported is counted at the most a call may cost."""
        budget = self.budget
        with budget._lock:
            if cost["kind"] == CostKind.MEASURED:
                usd = cost["usd"]
            else:
                usd = budget.max_call_cost
                budget.unknown_cost_calls += 1
            budget.spent += usd
            budget._largest = max(budget._largest, usd)
            drawn = min(usd, self.left)
            self.left -= drawn
            budget._held -= drawn

    def release(self) -> None:
        budget = self.budget
        with budget._lock:
            if not self._open:
                return
            self._open = False
            budget._held -= self.left
            self.left = 0.0
            budget._running -= 1


def charged(record: dict, max_call_cost: float) -> float:
    """What a call record counts for against the cap, for a running total printed in task order."""
    cost = record.get("cost", {})
    if cost.get("kind") == CostKind.MEASURED:
        return cost["usd"]
    return 0.0 if cost.get("kind") == CostKind.NOT_STARTED else max_call_cost


def versions(records: list[dict]) -> str:
    """The Claude Code versions the calls ran on, for a summary line. A call stored before the engine recorded it is NotRecorded."""
    return ", ".join(sorted({r.get("claude_code_version", NOT_RECORDED) for r in records})) or "-"


def not_started(detail: str) -> bool:
    """Whether a failed call was never started, because the cost cap or limit ends in a row stopped the calls."""
    return detail in (NOT_COVERED, NOT_STARTED_LIMITS)


def stopped_by_cap(detail: str) -> bool:
    """Whether a failed call failed for the cost cap: it was not started, or Claude Code ended it at its own limit."""
    return detail == NOT_COVERED or detail.startswith("error_max_budget")


def call_command(model: str, binary: AgentBinary, system: str, prompt: str, schema: dict, cap: float,
                 reader: Reader | None = None) -> list[str]:
    cmd = expand(COMMAND, {"binary": str(binary.path), "model": model, "schema": json.dumps(schema), "system": system,
                           "max_budget_usd": f"{cap:.4f}", "prompt": prompt, "tools": reader.tools if reader else ""})
    if reader:
        at = cmd.index("--")
        cmd[at:at] = ["--max-turns", str(reader.max_turns)]
    return cmd


def call_env(reader: Reader | None = None) -> dict[str, str]:
    """The same few variables of the host as an agent under test gets, so the shell that started the engine sets nothing.
    A call with tools sends its growing text on every turn, so it keeps the prompt cache."""
    return {**claude_code_env(), **({} if reader else ENV)}


def _try(step: str, model: str, cmd: list[str], work: Path, env: dict[str, str], held: Reservation) -> tuple[dict, dict | None]:
    """One run of Claude Code for a call: the record's fields it settles, with `limit` when a limit ended it, and the
    answer. Its cost is charged to `held` however it ends."""
    out: dict = {"end": CallEnd.FAILED, "cost": {"kind": CostKind.UNKNOWN}}
    try:
        result, key_in_output = run_claude_code(cmd, work, env, TIMEOUT_SECONDS, held.budget.cancel)
        out["seconds"] = result.seconds
        out["reported_api_key_source"] = reported_api_key_source(result.stdout)
        out["reported_fast_mode_reason"] = reported_fast_mode_reason(result.stdout)
        out["api_key_redactions"] = key_in_output
        not_key = auth_not_api_key(result.stdout)
        if not_key:
            raise AuthNotApiKey(f"model call {step!r}: {not_key}")
        limit = limit_end(result.stdout)
        if limit:
            out["limit"] = limit
        try:
            data = result_events(result.stdout)[-1]
            measures = read_claude_results([data])
        except (IndexError, ValueError) as e:
            out["detail"] = f"{result.finish}, exit {result.exit_code}, no result object: {e}; {proc.tail(result.stderr, 300)}"
            return out, None
        out["cost"] = {"kind": CostKind.MEASURED, "usd": measures["cost_usd"]}
        if key_in_output:
            out["detail"] = (f"ApiKeyInOutput: the provider's key stood {key_in_output} times in the call's output "
                             f"and was replaced by {apikey.read().redacted}; the answer is not used")
            return out, None
        out["usage"] = measures["usage"]
        out["models_used"] = sorted(data.get("modelUsage", {}))
        out["model_details"] = model_details(data)
        if any(m != model for m in out["models_used"]):
            out["detail"] = f"ReportedModelDiffers: asked for {model}, the call reported {', '.join(out['models_used'])}"
            return out, None
        output = data.get("structured_output")
        if measures["is_error"] or not isinstance(output, dict):
            out["detail"] = f"{measures['subtype']}: {proc.tail(str(data.get('result')), 300)}"
            return out, None
        out["end"] = CallEnd.ANSWERED
        return out, output
    finally:
        held.charge(out["cost"])


def _total(costs: list[dict]) -> dict:
    if len(costs) == 1:
        return costs[0]
    if all(c["kind"] == CostKind.MEASURED for c in costs):
        return {"kind": CostKind.MEASURED, "usd": round(sum(c["usd"] for c in costs), 6)}
    return {"kind": CostKind.UNKNOWN}


def call(step: str, model: str, binary: AgentBinary, system: str, prompt: str, schema: dict,
         budget: Budget | Reservation, work: Path, reader: Reader | None = None) -> ModelCall:
    """Run one call inside `budget`, the command's or a room `each` holds for it. Never raises for a failed call: the
    record says how it ended and what it cost.

    A try that a rate limit or an overloaded API ended is tried again after a wait, within the call's room; the
    tries before the last are under `limit_ends`, and `limit` names the limit that ended the last one.
    It raises AuthNotApiKey for a call that was not paid with the project's key, which is no failed call but a spend
    nobody agreed to. With `reader` the model can read the files of `work` with the reader's tools.
    """
    record = {"step": step, "model": model, "claude_code_version": binary.version, "agent_binary_sha256": binary.sha256,
              "auth": AUTH_API_KEY, "provider": apikey.read().provider, "remote_flags": FLAGS_OFF, "end": CallEnd.FAILED,
              "cost": {"kind": CostKind.NOT_STARTED}}
    if reader:
        record["tools"] = reader.tools
    if len(prompt.encode()) > MAX_PROMPT_BYTES:
        record["detail"] = f"not started: the prompt is over {MAX_PROMPT_BYTES} bytes"
        return ModelCall(CallEnd.FAILED, None, record)
    held = budget.hold()
    if not isinstance(held, Reservation):
        record["detail"] = NOT_STARTED_LIMITS if held is CallsStop.RATE_LIMITS else NOT_COVERED
        return ModelCall(CallEnd.FAILED, None, record)
    record["cost"] = {"kind": CostKind.UNKNOWN}
    refused: list[dict] = []
    out: dict = {}
    try:
        work.mkdir(parents=True, exist_ok=True)
        for number in range(1, MAX_TRIES + 1):
            out, output = _try(step, model, call_command(model, binary, system, prompt, schema, held.left, reader), work,
                               call_env(reader), held)
            if out.get("limit") not in LIMIT_ENDS_THAT_CLEAR or number == MAX_TRIES or held.left <= 0:
                break
            waited = round(BACKOFF_SECONDS * 2 ** (number - 1) * (1 + random.random()), 3)
            refused.append({"limit": out["limit"], "cost": out["cost"], "seconds": out.get("seconds"),
                            "waited_seconds": waited})
            if held.budget.cancel.wait(waited):
                break
        record.update(out)
        record["cost"] = _total([r["cost"] for r in refused] + [out["cost"]])
        if refused:
            record["limit_ends"] = refused
        return ModelCall(record["end"], output if record["end"] is CallEnd.ANSWERED else None, record)
    finally:
        held.release()
        held.budget.ended(out.get("limit"))


def each(budget: Budget, calls: int, items: list, work: Callable, done: Callable) -> None:
    """`work(item, room)` for every item, up to `calls` at once, and `done(item, result)` for each in item order, on
    this thread.

    An item starts only once the room of one call is held for it, in item order, so the items the cap or the limit
    ends leave out are always the last ones; each of those runs with `budget` itself, which starts no call. An
    exception in any item, or an interrupt, kills the calls still running and is raised here.
    """
    running: dict[Future, int] = {}
    results: dict[int, object] = {}
    handed = 0

    def collect() -> None:
        nonlocal handed
        for future in wait(running, return_when=FIRST_COMPLETED).done:
            results[running.pop(future)] = future.result()
        while handed in results:
            done(items[handed], results.pop(handed))
            handed += 1

    def with_room(item, room):
        try:
            return work(item, room)
        finally:
            if isinstance(room, Reservation):
                room.release()

    pool = ThreadPoolExecutor(max_workers=calls)
    try:
        for index, item in enumerate(items):
            room = None
            while room is None:
                room = budget.hold() if len(running) < calls else None
                if room is None:
                    # Nothing running and no room would be a budget that some other caller holds; never wait on it.
                    if not running:
                        room = CallsStop.BUDGET
                    else:
                        collect()
            running[pool.submit(with_room, item, room if isinstance(room, Reservation) else budget)] = index
        while running:
            collect()
    except BaseException:
        budget.cancel.set()
        raise
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
