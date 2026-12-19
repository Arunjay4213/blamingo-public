"""The only module that knows the engine: its commands, its run directory and its files.

When the engine gains a stage or a result file, this module changes and nothing else has to learn the engine.
See `engine/README.md` for the commands and `server/README.md`, Contracts, for what is still needed from it.
"""

import contextlib
import hashlib
import json
import math
import os
import re
import signal
import subprocess
import threading
import tomllib
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from .states import FixStageState, FixVerdict, StopKind

WORKING_SET_LABEL = "baseline"
# `gap` counts a task only with at least this many attempts of the label with a gate result, and refuses a label with
# half of its tasks or more below it (`MIN_ATTEMPTS_PER_TASK` in the engine's `gap.py`; a test compares the copy).
WORKING_SET_ATTEMPTS = 3
# The label of the held-out run without a fix of a job that has no fix to prove, as `prove` names its arm without one.
HELD_OUT_BASELINE_LABEL = "heldout-none"
# The result file calls a task passed only when every attempt passed, which needs more than one attempt.
HELD_OUT_BASELINE_ATTEMPTS = 2
PILOT_BASELINE_LABEL, PILOT_FIX_LABEL = "pilot-none", "pilot-fix"
# The agent's shell runs any line in the task's container, as in the experiments, and the prompt does not name the
# test command, the engine's default for this setting (`docs/DECISIONS.md`, decision 83). Every command that starts
# agents gives it, because the engine refuses a label whose attempts ran with other settings.
SHELL = "ContainerShell"
# What a pass is for a fix of `gap`, which is proved on the merge gate, and for a fix of `fix`, on the hidden tests.
GATE, TESTS = "Gate", "Tests"
# `validate`, `run-set`, `cluster`, `fix` and `prove` exit with this when they stopped before finishing and the same
# command continues. `uv run` and the engine's argument parser exit with it too, so a stop counts only when the
# command also recorded its end (`StopRecord`).
STOPPED_EXIT = 2
# `fix` exits with this when it ended NoFix, and `gap` when it wrote no patch: not an error.
NO_FIX_EXIT = 3
# `validate` exits with this when it ended NoImageBuilt: every task it reached was rejected because its image did not
# build. Not an error: the step after `Split` reads the task states, and ends EnvironmentFailed when none validated.
NO_IMAGE_BUILT_EXIT = 3
# How the engine names an end that is not `Completed` (`SetResult`, `ClusterState`, `FixState` and `ValidateResult`
# in the engine). Every end not named here is StopKind.OTHER.
STOP_KIND_OF_END = {"StoppedByBudget": StopKind.BUDGET, "Stopped(Budget)": StopKind.BUDGET,
                    "StoppedByUsageLimit": StopKind.USAGE_LIMIT, "StoppedByRateLimits": StopKind.RATE_LIMITS,
                    "StoppedByDisk": StopKind.DISK}
# `run-set` and `prove` end with this and exit 1 when a session was not paid with the provider's key.
STOPPED_BY_AUTH = "StoppedByAuth"
# `prove` can only say `Inconclusive(TooFewTasks)` with fewer matched tasks than this: `MIN_TASKS` in the engine's
# `prove.py`, the condition `EnoughTasks` of `engine/README.md`. A test compares the copy with the engine's source.
MIN_HELD_OUT_TASKS = 20
# The only file mode a fix file of `fix.json` can be committed with, because the file carries no mode.
PLAIN_FILE_MODE = "100644"
# What the engine counts for a model call that reported no cost (`MAX_CALL_COST_USD` in its `modelcall.py`).
MODEL_CALL_UNKNOWN_COST_USD = 0.25
# How the engine chooses its provider (`apikey.py`); a test compares the names with the engine's source.
PROVIDER_VARIABLE = "BLAMINGO_PROVIDER"
FOUNDRY_FILE_VARIABLE = "BLAMINGO_FOUNDRY_ENV_FILE"
DEFAULT_FOUNDRY_FILE = Path.home() / ".config" / "blamingo" / "foundry.env"
AGENT_CONFIG = Path("agents") / "claude-code.toml"
LOG_TAIL_BYTES = 2000
STOP_GRACE_SECONDS = 60


@dataclass(frozen=True)
class CommandResult:
    exit_code: int
    interrupted: bool
    log_file: Path
    log_tail: str


@dataclass(frozen=True)
class StopRecord:
    """Where a command that can stop part way records how it ended. `mark` is read before the command and `end` after
    it: the end this command recorded, or None when it recorded none, as after an error before it started."""

    mark: Callable[[Path], object]
    end: Callable[[Path, object], str | None]


@dataclass(frozen=True)
class AgentSettings:
    """What an agent attempt is started with that the server does not choose. A label and `prove` refuse to mix two
    values of any of these, so a job keeps the ones of its first agent command."""

    model: str
    effort: str
    claude_code_version: str
    provider: str
    # The limits of one attempt (`Limits` in the engine's `agent.py`), which the server passes no option for: the agent
    # config's `max_turns` and `max_budget_usd`, and the repo config's `attempt_timeout_seconds`.
    max_turns: int
    max_budget_usd: float
    timeout_seconds: int


@dataclass(frozen=True)
class Verdict:
    verdict: FixVerdict
    reason: str
    explanation: str
    run_result: str
    variant_sha256: str
    # The chance that a proof like this one accepts a fix that makes the `effect_tasks` tasks with the lowest baseline
    # pass share pass every attempt; None when a data condition of the rule failed. Below `min_power` the engine never
    # gives Rejected(NoPassRateGain).
    power: float | None
    min_power: float
    effect_tasks: int


@dataclass(frozen=True)
class Mined:
    """What `mine` found in the window. `by_state` is the engine's own count per candidate state and rejection reason."""

    merged_pull_requests: int
    candidates: int
    by_state: dict[str, int]


@dataclass(frozen=True)
class SplitSets:
    """The ids of the two sets `split` made. Together they are every Validated task."""

    working: list[str]
    held_out: list[str]


@dataclass(frozen=True)
class FixStage:
    """How the Fix stage ended for good, from `fix-notes.json`. `reason` is empty for Written."""

    state: FixStageState
    reason: str
    detail: str


@dataclass(frozen=True)
class ProofPlan:
    """What `prove --plan` says about a proof of its fixed number of rounds, read from the working-set baseline.

    The plan takes the held-out set to be like the baseline's tasks: `tasks` of them have a pass share on the outcome.
    The proof runs whatever its `power`: below `min_power` it can still accept a fix, and cannot say that one has no
    gain (`docs/DECISIONS.md`, decision 177).
    """

    outcome: str
    tasks: int
    held_out_tasks: int
    min_power: float
    cost_usd_mean: float
    rounds: int
    power: float
    # The cells of both arms on every held-out task in `rounds` rounds: the baseline label ran on the working set only.
    attempts_to_run: int
    expected_cost_usd: float
    # The most one attempt of the baseline was allowed to cost. The engine starts an attempt only while its cap covers
    # this for every running attempt and the new one, so a command needs a cap of one such amount above its spend.
    attempt_limit_usd: float
    # The held-out base commits where the fix does not apply.
    does_not_apply_at: list[str]


@dataclass(frozen=True)
class PilotJudged:
    """The pilot's two arms on the cells Graded in both, by the outcome of the proof."""

    cells: int
    matched_cells: int
    passed_without: int
    passed_with: int


@dataclass(frozen=True)
class SetupFigures:
    """One arm of a comparison of two setups, on the cells Graded in both, by the hidden tests."""

    label: str
    # The model, its effort and the Claude Code version, as the arm's attempts recorded them.
    agent: str
    attempts_passed: int
    graded_attempts: int
    # The mean over the attempts with a measured cost; None when none has one.
    cost_usd_mean: float | None
    attempts_without_measured_cost: int
    # The mean with each attempt of unknown cost at the least it is known to have cost.
    cost_usd_at_least_mean: float | None


@dataclass(frozen=True)
class SetupsCompared:
    """What `compare --json` printed for two labels of a stored run, the reference first."""

    matched_tasks: int
    arms: tuple[SetupFigures, SetupFigures]
    # The second arm's passed attempts less the first's.
    attempts_passed_gap: int
    permutation_test_p: float | None
    tasks_cost_higher: int
    tasks_cost_lower: int
    # The engine's own warning about the size of the comparison, or None.
    caution: str | None
    task_files_sha256: str


@dataclass(frozen=True)
class GapRule:
    """One rule a fix of `gap` writes down, with what `gap` counted for it on the working-set baseline."""

    # `GateCheck`, a check of the merge gate, or `Signal`, a habit of the human changes that no check enforces.
    kind: str
    name: str
    human_has: int
    human_of: int
    attempts_have: int
    attempts_of: int
    # The tasks where the agent's miss of the rule repeats.
    tasks: int


@dataclass(frozen=True)
class Fix:
    """The proved fix as whole files, each as it is after the patch was applied at `base_commit`."""

    base_commit: str
    files: dict[str, str]
    # What the proved patch does that these files do not carry, one line per finding. A commit of `files` is the
    # proved fix only when this is empty.
    not_in_files: tuple[str, ...]


def whole_cents(usd: float) -> float:
    """Rounded down, so a cap handed to the engine is never above the amount it was worked out from."""
    return math.floor(usd * 100 + 1e-6) / 100


def repo_slug(repo: str) -> str:
    return repo.replace("/", "__")


def variant_name(repo: str, run_id: str) -> str:
    """The name of a job's fix in the engine's `variants/`: lower-case letters, digits and dashes, as the engine asks,
    and one per run directory, so no two jobs share a file."""
    return re.sub(r"[^a-z0-9]+", "-", f"server-{repo}-{run_id}".lower()).strip("-")


def patch_parts_whole_files_do_not_carry(patch: str) -> tuple[str, ...]:
    """`fix.json` holds each file of the fix as text and nothing else, so a commit made from it gives every file the
    mode PLAIN_FILE_MODE and deletes nothing. This names each section of the git patch for which that is not the fix."""
    findings = []
    for section in re.split(r"^(?=diff --git )", patch, flags=re.MULTILINE):
        named = re.match(r"diff --git a/(\S+) b/(\S+)\n", section)
        if not named:
            continue
        path = named[2]
        header = re.split(r"^(?:@@ |--- |GIT binary patch|Binary files )", section, maxsplit=1, flags=re.MULTILINE)[0]

        def stated(pattern: str, header: str = header) -> str | None:
            found = re.search(pattern, header, flags=re.MULTILINE)
            return found[1] if found else None

        mode = stated(r"^new file mode (\d+)$") or stated(r"^new mode (\d+)$") or stated(r"^index \S+ (\d+)$")
        if stated(r"^(deleted file mode) "):
            findings.append(f"{path} is deleted")
        elif old := stated(r"^rename from (.+)$"):
            findings.append(f"{old} is renamed to {path}")
        elif mode is None:
            findings.append(f"the patch does not state the file mode of {path}")
        elif mode != PLAIN_FILE_MODE:
            findings.append(f"{path} has the file mode {mode}")
    return tuple(findings)


def area_of(path: str) -> str:
    """The engine's rule for the area of a file: its folder, two levels deep, without a leading `src/`."""
    parts = PurePosixPath(path).parts[:-1]
    if parts[:1] == ("src",):
        parts = parts[1:]
    return "/".join(parts[:2]) or "(top level)"


def provider_now(env: dict[str, str]) -> str:
    """The provider the engine chooses in this environment: the one `BLAMINGO_PROVIDER` names, else Foundry while its
    file exists, else the Anthropic API (`provider` in the engine's `apikey.py`)."""
    foundry_file = Path(env.get(FOUNDRY_FILE_VARIABLE) or DEFAULT_FOUNDRY_FILE).expanduser()
    return env.get(PROVIDER_VARIABLE) or ("Foundry" if foundry_file.exists() else "AnthropicApi")


def attempt_counted_usd(attempt: dict) -> float:
    """What one attempt counts against a cap, by the engine's rule (`Budget` in its `runset.py`): its measured cost, or
    its limit when its cost is not known. An attempt still `Running` with no cost was killed while its agent ran,
    and the engine counts it at its limit once it finds it."""
    cost, limit = attempt["cost"], attempt["limits"]["max_budget_usd"]
    if cost["kind"] == "Measured":
        return cost["usd"]
    if cost["kind"] == "Unknown" or attempt["status"]["state"] == "Running":
        return limit
    return 0.0


class Engine:
    def __init__(self, command: tuple[str, ...], engine_dir: Path, runs_dir: Path, stop: threading.Event):
        self._command = command
        self._engine_dir = engine_dir
        self._runs_dir = runs_dir
        self._stop = stop

    def _repo_config(self, repo: str) -> Path:
        return self._engine_dir / "repos" / f"{repo_slug(repo)}.toml"

    def has_repo_config(self, repo: str) -> bool:
        return self._repo_config(repo).is_file()

    def has_merge_gate(self, repo: str) -> bool:
        """Whether the repo config has a `[[gate]]` check, which `gap` and a proof on the merge gate need."""
        return bool(tomllib.loads(self._repo_config(repo).read_text()).get("gate"))

    def run_dir(self, repo: str, run_id: str) -> Path:
        return self._runs_dir / repo_slug(repo) / run_id

    def run_result_file(self, run_dir: Path) -> Path:
        return run_dir / "result.json"

    def result_set(self, run_dir: Path) -> str:
        """Which set the trust map of the run's result file counts: `HeldOut` or `WorkingSet`."""
        return json.loads((run_dir / "result-detail.json").read_text())["trust_map"]["set"]

    def _tasks(self, run_dir: Path) -> list[dict]:
        return [json.loads(path.read_text()) for path in sorted((run_dir / "tasks").glob("*.json"))]

    def committed_usd(self, run_dir: Path, fix_commands_usd: dict[str, float]) -> float:
        """What every command run in this run directory counts against a budget, by the engine's own rules.

        This is the one place that knows where each command records its spend:
        - agent attempts (`run-set`, `prove`): each attempt in its task file, which the engine saves when the attempt
          starts and when it ends, so the attempts of a command that was killed are counted too.
        - `cluster`: every model call of every command, in `cluster.json`, written after each task.
        - `fix`: `fix-notes.json` holds the spend of the latest command only, so the caller reads it after each
          command (`fix_command_usd`), keeps the amounts, and passes them all in.
        """
        agents = sum(attempt_counted_usd(a) for task in self._tasks(run_dir) for a in task.get("attempts", []))
        cluster_file = run_dir / "cluster.json"
        calls = json.loads(cluster_file.read_text())["calls"] if cluster_file.is_file() else []
        usd_of = {"Measured": lambda cost: cost["usd"], "Unknown": lambda _: MODEL_CALL_UNKNOWN_COST_USD, "NotStarted": lambda _: 0.0}
        cluster = sum(usd_of[call["cost"]["kind"]](call["cost"]) for call in calls)
        return agents + cluster + sum(fix_commands_usd.values())

    def fix_command_usd(self, run_dir: Path) -> tuple[str, float] | None:
        """The start time and the spend of the `fix` command that wrote `fix-notes.json`, or None before any `fix`.

        The time names the command: a repeated `fix` that calls no model leaves the file, and the time, as they were.
        """
        notes_file = run_dir / "fix-notes.json"
        if not notes_file.is_file():
            return None
        notes = json.loads(notes_file.read_text())
        return notes["at"], notes.get("cost_usd", 0.0)

    def fix_stage(self, run_dir: Path) -> FixStage:
        """Only for a `fix` that exited with 0 or NO_FIX_EXIT."""
        status = json.loads((run_dir / "fix-notes.json").read_text())["status"]
        return FixStage(FixStageState(status["state"]), status.get("reason", ""), status["detail"])

    def mined(self, run_dir: Path) -> Mined:
        """Only after `mine` exited with 0."""
        mine = json.loads((run_dir / "run.json").read_text())["mine"]
        return Mined(mine["merged_prs"], mine["by_state"].get("Candidate", 0), mine["by_state"])

    def split_sets(self, run_dir: Path) -> SplitSets:
        """Only after `split` exited with 0."""
        split = json.loads((run_dir / "run.json").read_text())["split"]
        return SplitSets(list(split["working"]), list(split["held_out"]))

    def task_states(self, run_dir: Path) -> Counter:
        """Every task by its state, a rejection with its reason, as `mine` counts them: `Rejected(ImageBuildFailed)`."""
        return Counter(t["status"]["state"] + (f"({t['status']['reason']})" if t["status"].get("reason") else "")
                       for t in self._tasks(run_dir))

    def agent_settings_now(self, repo: str) -> AgentSettings:
        """The settings a new agent attempt on `repo` would get. The server passes no `--model`, `--effort`,
        `--max-turns`, `--max-attempt-cost` or `--timeout`, so they are the agent config's and the repo config's, and
        the engine starts only its own copy of one Claude Code version, which `agent show` names. Raises ValueError with
        what the engine printed when the copy is missing or changed, or when a config lacks a setting."""
        agent = tomllib.loads((self._engine_dir / AGENT_CONFIG).read_text())
        repo_config = tomllib.loads(self._repo_config(repo).read_text())
        shown = subprocess.run([*self._command, "agent", "show"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        version = re.match(r"Claude Code (\S+) at ", shown.stdout)
        if shown.returncode != 0 or not version:
            raise ValueError(f"`agent show` exited with {shown.returncode}: {(shown.stdout + shown.stderr).strip()[-500:]}")
        try:
            return AgentSettings(agent["model"], agent["effort"], version[1], provider_now(dict(os.environ)),
                                 agent["max_turns"], agent["max_budget_usd"], repo_config["attempt_timeout_seconds"])
        except KeyError as e:
            raise ValueError(f"no {e.args[0]} in the agent config or the repo config of {repo}") from None

    def run_sets_count(self, run_dir: Path) -> int:
        return len(json.loads((run_dir / "run.json").read_text()).get("run_sets", []))

    def ran_with(self, run_dir: Path, after: int) -> AgentSettings | None:
        """The settings the newest agent command recorded, of those after the first `after` entries of `run_sets`."""
        entries = json.loads((run_dir / "run.json").read_text()).get("run_sets", [])[after:]
        if not entries:
            return None
        e = entries[-1]
        return AgentSettings(e["model"], e["effort"], e["claude_code_version"], e["provider"],
                             e["limits"]["max_turns"], e["limits"]["max_budget_usd"], e["limits"]["timeout_seconds"])

    def run_set_end_after(self, run_dir: Path, after: int) -> str | None:
        """How the newest agent command ended, of those after the first `after` entries of `run_sets`."""
        entries = json.loads((run_dir / "run.json").read_text()).get("run_sets", [])[after:]
        return entries[-1]["result"] if entries else None

    # How each command that can stop part way records its end.

    def _run_json(self, run_dir: Path) -> dict:
        return json.loads((run_dir / "run.json").read_text())

    def run_set_stops(self, labels: list[str]) -> StopRecord:
        def entries(run_dir: Path) -> list[dict]:
            return [r for r in self._run_json(run_dir).get("run_sets", []) if [arm["label"] for arm in r["arms"]] == labels]
        return StopRecord(lambda run_dir: len(entries(run_dir)),
                          lambda run_dir, mark: entries(run_dir)[-1]["result"] if len(entries(run_dir)) > mark else None)

    def validate_stops(self) -> StopRecord:
        def entries(run_dir: Path) -> list[dict]:
            return self._run_json(run_dir).get("validations", [])
        return StopRecord(lambda run_dir: len(entries(run_dir)),
                          lambda run_dir, mark: entries(run_dir)[-1]["result"] if len(entries(run_dir)) > mark else None)

    def cluster_stops(self) -> StopRecord:
        def record(run_dir: Path) -> dict:
            file = run_dir / "cluster.json"
            return json.loads(file.read_text()) if file.is_file() else {"commands": []}
        return StopRecord(lambda run_dir: len(record(run_dir)["commands"]),
                          lambda run_dir, mark: record(run_dir)["status"]["state"] if len(record(run_dir)["commands"]) > mark else None)

    def fix_stops(self) -> StopRecord:
        def notes(run_dir: Path) -> dict | None:
            file = run_dir / "fix-notes.json"
            return json.loads(file.read_text()) if file.is_file() else None

        def end(run_dir: Path, mark: str | None) -> str | None:
            now = notes(run_dir)
            if now is None or now["at"] == mark:
                return None
            return f"{now['status']['state']}({now['status']['reason']})" if now["status"].get("reason") else now["status"]["state"]
        return StopRecord(lambda run_dir: (notes(run_dir) or {}).get("at"), end)

    def prove_stops(self) -> StopRecord:
        def proved(run_dir: Path) -> dict | None:
            file = run_dir / "prove.json"
            return json.loads(file.read_text()) if file.is_file() else None

        def end(run_dir: Path, mark: str | None) -> str | None:
            now = proved(run_dir)
            return None if now is None or now["at"] == mark else now["run"].get("result", "NotRun")
        return StopRecord(lambda run_dir: (proved(run_dir) or {}).get("at"), end)

    def verdict(self, run_dir: Path) -> Verdict:
        proved = json.loads((run_dir / "prove.json").read_text())
        return Verdict(FixVerdict(proved["verdict"]), proved["reason"], proved["explanation"],
                       proved["run"].get("result", "NotRun"), proved["fix_variant"]["sha256"], proved["figures"]["power"],
                       proved["rule"]["MIN_POWER"], proved["rule"]["EFFECT_TASKS"])

    def fix(self, run_dir: Path, verdict: Verdict) -> Fix | None:
        """The files of the fix that `verdict` is about. None when `result` wrote no `fix.json` for that patch,
        which is the case when the patch did not apply at the newest base commit."""
        fix_file = run_dir / "fix.json"
        if not fix_file.is_file():
            return None
        fix = json.loads(fix_file.read_text())
        if fix["variant"]["sha256"] != verdict.variant_sha256 or fix["verdict"] != verdict.verdict:
            return None
        patch = self.variant_patch(fix["variant"]["name"]).read_bytes()
        if hashlib.sha256(patch).hexdigest() != verdict.variant_sha256:
            not_in_files = ("the variant's patch is not the patch that was proved, so what the proved patch does beside the text of its files is not known",)
        else:
            not_in_files = patch_parts_whole_files_do_not_carry(patch.decode(errors="surrogateescape"))
        return Fix(fix["base_commit"], {f["path"]: f["content"] for f in fix["files"]}, not_in_files)

    def variant_patch(self, name: str) -> Path:
        return self._engine_dir / "variants" / f"{name}.patch"

    def store_fix_as_variant(self, run_dir: Path, name: str) -> None:
        """`run-set` runs only named variants, so the pilot can run `fix`'s patch only as one. A file of that name with
        another text is refused, as `gap` refuses one: a run may have used it."""
        patch, target = (run_dir / "fix.patch").read_bytes(), self.variant_patch(name)
        if target.exists() and target.read_bytes() != patch:
            raise ValueError(f"{target} exists with another text than {run_dir / 'fix.patch'}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(patch)

    def setups_compared(self, compared_file: Path, labels: list[str]) -> SetupsCompared:
        """From what `compare --json` printed for `labels`, the reference first."""
        compared = json.loads(compared_file.read_text())

        def figures(label: str) -> SetupFigures:
            arm = compared["per_arm"][label]
            matched, effort = arm["matched"], arm["matched"]["effort"]
            agent = (f"{' and '.join(arm['model'])} at {' and '.join(arm['effort_setting'])} effort, "
                     f"Claude Code {' and '.join(arm['claude_code_version'])}")
            return SetupFigures(label, agent, matched["attempts_passed"], matched["graded_attempts"], effort["cost_usd_mean"],
                                effort["attempts_without_measured_cost"], effort["cost_usd_at_least_mean"])

        against = compared["against_first_arm"][labels[1]]
        return SetupsCompared(compared["matched_tasks"], (figures(labels[0]), figures(labels[1])), against["attempts_passed_gap"],
                              against["permutation_test_p"], against["tasks_cost_higher"], against["tasks_cost_lower"],
                              compared.get("caution"), compared["stored_source"]["task_files_sha256"])

    def gap_end(self, json_file: Path) -> str:
        """How `gap` ended, from the file its `--json` wrote: `Written`, `NoGateGap`, `BestCaseNotAccepted` or
        `DidNotApplyAtEveryBase`."""
        return json.loads(json_file.read_text())["result"]

    def gap_rules(self, json_file: Path) -> list[GapRule]:
        """The rules of the patch `gap` wrote, in its order, from its `sentences`. Only for a `gap` that ended `Written`."""
        def share(text: str) -> tuple[int, int]:
            has, of = text.split("/")
            return int(has), int(of)
        return [GapRule(s["kind"], s["gap"], *share(s["human"]), *share(s["attempts"]), len(s["tasks"]))
                for s in json.loads(json_file.read_text())["sentences"]]

    def proof_plan(self, run_dir: Path, plan_file: Path) -> ProofPlan:
        """Only after `plan_proof` exited with 0. Raises ValueError when the baseline has no measured cost."""
        plan = json.loads(plan_file.read_text())
        if plan["cost_usd_mean"] is None:
            raise ValueError(f"no attempt of {plan['label']} has a measured cost, so the cost of a proof cannot be planned")
        limits = [a["limits"]["max_budget_usd"] for task in self._tasks(run_dir) for a in task.get("attempts", [])
                  if a["label"] == plan["label"]]
        return ProofPlan(outcome=plan["outcome"], tasks=plan["tasks"], held_out_tasks=plan["held_out_tasks"],
                         min_power=plan["rule"]["MIN_POWER"], cost_usd_mean=plan["cost_usd_mean"], rounds=plan["rounds"],
                         power=plan["power"][plan["rule"]["EFFECT"]], attempts_to_run=plan["attempts_to_run"],
                         expected_cost_usd=plan["attempts_to_run"] * plan["cost_usd_mean"], attempt_limit_usd=max(limits),
                         does_not_apply_at=plan["fix_variant"]["does_not_apply_at"])

    def pilot_room_read(self, room_file: Path) -> dict:
        """From what `pilot-room --json` printed: the largest gain the pilot's tasks and rounds leave room for, and the
        baseline it was worked out from."""
        room = json.loads(room_file.read_text())
        return {"room": room["largest_gain"], "baseline_passed": room["baseline"]["passed"],
                "baseline_graded": room["baseline"]["graded"]}

    def pilot_judged(self, compared_file: Path) -> PilotJudged:
        compared = json.loads(compared_file.read_text())
        arms = compared["per_arm"]
        return PilotJudged(compared["cells"], compared["matched_cells"], arms[PILOT_BASELINE_LABEL]["matched"]["attempts_passed"],
                           arms[PILOT_FIX_LABEL]["matched"]["attempts_passed"])

    # Commands

    def mine(self, repo: str, run_id: str, since: str, until: str, github_env: dict[str, str], log: Path) -> CommandResult:
        args = ["mine", "--repo", repo, "--since", since, "--until", until, "--runs-dir", str(self._runs_dir), "--run-id", run_id]
        return self._run(args, log, github_env)

    def validate(self, run_dir: Path, log: Path) -> CommandResult:
        return self._run(["validate", "--run", str(run_dir)], log)

    def split(self, run_dir: Path, log: Path) -> CommandResult:
        return self._run(["split", "--run", str(run_dir)], log)

    def run_working_set(self, run_dir: Path, max_cost_usd: float, log: Path) -> CommandResult:
        """Starts agents, so it costs money, up to `max_cost_usd`. Repeating it resumes: graded attempts are skipped."""
        args = ["run-set", "--run", str(run_dir), "--set", "working", "--arm", f"{WORKING_SET_LABEL},{SHELL}",
                "--attempts", str(WORKING_SET_ATTEMPTS), "--max-cost", f"{max_cost_usd:.2f}"]
        return self._run(args, log)

    def report(self, run_dir: Path, log: Path) -> CommandResult:
        return self._run(["report", "--run", str(run_dir), "--json"], log)

    def gate(self, run_dir: Path, log: Path) -> CommandResult:
        """The merge gate on the working-set attempts' stored diffs, and the tasks' gate records. No agent, no model."""
        return self._run(["gate", "--run", str(run_dir), "--label", WORKING_SET_LABEL], log)

    def gap(self, run_dir: Path, variant: str, json_file: Path, log: Path) -> CommandResult:
        """No agent, no model: the gate gaps of the working-set baseline, and `variants/<variant>.patch` when one counts."""
        args = ["gap", "--run", str(run_dir), "--label", WORKING_SET_LABEL, "--variant", variant, "--json", str(json_file)]
        return self._run(args, log)

    def cluster(self, run_dir: Path, max_cost_usd: float, log: Path) -> CommandResult:
        """Calls a model on the failed working-set attempts, up to `max_cost_usd`, and writes `causes.json`. Repeating it resumes."""
        return self._run(["cluster", "--run", str(run_dir), "--max-cost", f"{max_cost_usd:.2f}"], log)

    def write_fix(self, run_dir: Path, max_cost_usd: float, log: Path) -> CommandResult:
        """Calls a model once, up to `max_cost_usd`, and writes `fix.patch`, or the reason there is none (`fix_stage`)."""
        return self._run(["fix", "--run", str(run_dir), "--max-cost", f"{max_cost_usd:.2f}"], log)

    def run_held_out_baseline(self, run_dir: Path, max_cost_usd: float, log: Path) -> CommandResult:
        """Starts agents on the held-out set with no fix, up to `max_cost_usd`. Repeating it resumes."""
        args = ["run-set", "--run", str(run_dir), "--set", "heldout", "--arm", f"{HELD_OUT_BASELINE_LABEL},{SHELL}",
                "--attempts", str(HELD_OUT_BASELINE_ATTEMPTS), "--max-cost", f"{max_cost_usd:.2f}"]
        return self._run(args, log)

    def plan_proof(self, run_dir: Path, variant: str, outcome: str, log: Path, plan_file: Path) -> CommandResult:
        """Starts nothing and costs nothing: writes to `plan_file` what `prove --plan` prints from the working-set
        baseline, with the check that the fix applies at every held-out base commit."""
        args = ["prove", "--run", str(run_dir), "--plan", "--baseline", WORKING_SET_LABEL, "--outcome", outcome,
                "--fix-variant", variant, "--json"]
        return self._run(args, log, stdout=plan_file)

    def pilot_room(self, run_dir: Path, tasks_file: Path, rounds: int, outcome: str, log: Path, room_file: Path) -> CommandResult:
        args = ["pilot-room", "--run", str(run_dir), "--baseline", WORKING_SET_LABEL, "--tasks-file", str(tasks_file),
                "--rounds", str(rounds), "--outcome", outcome, "--json"]
        return self._run(args, log, stdout=room_file)

    def pilot(self, run_dir: Path, tasks: list[str], variant: str, rounds: int, max_cost_usd: float, log: Path) -> CommandResult:
        """Starts agents on the pilot's tasks without and with the fix, the arms mixed round by round."""
        args = ["run-set", "--run", str(run_dir), "--tasks", ",".join(tasks), "--arm", f"{PILOT_BASELINE_LABEL},{SHELL}",
                "--arm", f"{PILOT_FIX_LABEL}={variant},{SHELL}", "--attempts", str(rounds), "--max-cost", f"{max_cost_usd:.2f}"]
        return self._run(args, log)

    def compare_pilot(self, run_dir: Path, outcome: str, log: Path, compared_file: Path) -> CommandResult:
        args = ["compare", "--run", str(run_dir), "--arm", PILOT_BASELINE_LABEL, "--arm", PILOT_FIX_LABEL, "--outcome", outcome, "--json"]
        return self._run(args, log, stdout=compared_file)

    def compare_setups(self, run_dir: Path, labels: list[str], log: Path, compared_file: Path) -> CommandResult:
        """Starts nothing and writes nothing to the run: two stored labels side by side on the hidden tests."""
        args = ["compare", "--run", str(run_dir), "--arm", labels[0], "--arm", labels[1], "--outcome", TESTS, "--json"]
        return self._run(args, log, stdout=compared_file)

    def prove(self, run_dir: Path, rounds: int, variant: str, outcome: str, max_cost_usd: float, log: Path) -> CommandResult:
        """Starts agents on the held-out set, without and with the variant, in `rounds` rounds per arm, the arms mixed,
        up to `max_cost_usd`, then writes the verdict on `outcome`.

        The engine records the rounds and the outcome before the fix arm's first attempt and refuses others later.
        Repeating it resumes. Each repeat counts its own spend from zero, so the caller must lower the cap by what is spent.
        """
        args = ["prove", "--run", str(run_dir), "--attempts", str(rounds), "--max-cost", f"{max_cost_usd:.2f}",
                "--shell", SHELL, "--outcome", outcome, "--fix-variant", variant]
        return self._run(args, log)

    def result(self, run_dir: Path, log: Path) -> CommandResult:
        """The result file of a run that has a verdict in `prove.json`."""
        return self._run(["result", "--run", str(run_dir)], log)

    def result_without_fix(self, run_dir: Path, log: Path) -> CommandResult:
        """The result file of a run with no fix: its held-out values are those of the held-out run without one."""
        return self._run(["result", "--run", str(run_dir), "--heldout-label", HELD_OUT_BASELINE_LABEL], log)

    def working_set_result(self, run_dir: Path, log: Path) -> CommandResult:
        """The result file of a run with no held-out arm: its trust map counts the working set, and every held-out
        value is `Pending`."""
        return self._run(["result", "--run", str(run_dir), "--trust-map-set", "WorkingSet"], log)

    def _run(self, args: list[str], log: Path, extra_env: dict[str, str] | None = None, stdout: Path | None = None) -> CommandResult:
        """`stdout`: a file for what the command prints, for a command whose output is read as data. The log then
        holds only the standard error, where `uv run` writes its own lines."""
        log.parent.mkdir(parents=True, exist_ok=True)
        # setpriv makes the kernel send SIGTERM to the engine if this server dies, so a killed server never leaves
        # an engine command running beside the one the restarted server starts.
        command = ["setpriv", "--pdeathsig", "TERM", "--", *self._command, *args]
        with contextlib.ExitStack() as files:
            out = files.enter_context(log.open("wb"))
            printed = files.enter_context(stdout.open("wb")) if stdout else out
            process = subprocess.Popen(command, stdout=printed, stderr=out, stdin=subprocess.DEVNULL,
                                       env={**os.environ, **(extra_env or {})}, start_new_session=True)
            interrupted = False
            while process.poll() is None:
                if self._stop.wait(0.2) and not interrupted:
                    interrupted = True
                    os.killpg(process.pid, signal.SIGTERM)
                    try:
                        process.wait(STOP_GRACE_SECONDS)
                    except subprocess.TimeoutExpired:
                        os.killpg(process.pid, signal.SIGKILL)
        with log.open("rb") as written:
            written.seek(max(0, log.stat().st_size - LOG_TAIL_BYTES))
            tail = written.read().decode(errors="replace")
        return CommandResult(process.returncode, interrupted, log, tail)
