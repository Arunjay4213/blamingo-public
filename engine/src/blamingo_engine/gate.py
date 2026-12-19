"""The repo's merge gate: checks its own CI runs on a pull request, run on a change in the prepared image.

`fairness` proves per task which checks the human change passes, `grade` runs those on an agent's diff, and
`gate_stored` does both for a stored run from its stored diffs, with no agent.
"""

import hashlib
import json
import re
import tempfile
import threading
from dataclasses import asdict
from functools import partial
from pathlib import Path

from . import git, hooks, proc, states
from .config import GateCheck, RepoConfig, expand
from .images import (PYTHON, ImageScope, base_date, ensure_image, ensure_lint_image, image_key_at, image_tag,
                     prepared_recipe, write_dependency_files)
from .sandbox import INFRA_OUTCOMES, TestOutcome, run_container
from .states import CandidateState, GateDrop, GateResult, GateState, ImageState, LintOutcome, RunState, counted_graded
from .store import RunPaths, load_tasks, record_end, save_task
from .variants import NONE, load_variant, patch_paths

OUTPUT_TAIL = 1500


class ChangeDidNotApply(Exception):
    pass


def definition_sha256(cfg: RepoConfig) -> str:
    """Names the gate a record was made with: its checks and the environment they run in (`environment`), so a record
    made before either changed is not current by its name (issue #275). `source`, `rule_file`, `rule_section` and
    `signal` are left out: they say where a check comes from, where its rule is written and which signal it enforces,
    not what it does."""
    checks = [{k: v for k, v in asdict(check).items() if k not in ("source", "rule_file", "rule_section", "signal")}
              for check in cfg.gate]
    definition = {"checks": checks, "environment": environment(cfg)}
    return hashlib.sha256(json.dumps(definition, sort_keys=True).encode()).hexdigest()[:16]


# Two made-up base commits that between them make `hooks.lint_layer` write every kind of line it has: one whose
# pre-commit config pins ruff, whose Justfile pins just and whose pyproject.toml has a command, and one with none.
LINT_LAYER_PROBES = (
    ("repos:\n- repo: https://github.com/astral-sh/ruff-pre-commit\n  rev: v0.0.0\n", "rust-just==0.0.0\n",
     '[project.scripts]\nprobe = "probe:main"\n'),
    ("", "", ""),
)


def environment(cfg: RepoConfig) -> dict:
    """What the gate's checks run in, as the repo config and the engine make it at any base commit: the prepared
    image's recipe, the CI lint layer where the checks run in the CI lint image (`lint_install_command` and the
    engine's recipe of the layer, as it writes the layer for the probes), the container's variables, and the files
    written into each checkout. What a base commit gives (its lock file, its date, the ruff its pre-commit config pins)
    is its task's, the same for every attempt there."""
    return {"prepared_image": prepared_recipe(cfg),
            "lint_layer": [hooks.lint_layer(cfg, *probe) for probe in LINT_LAYER_PROBES] if agent_uses_lint_image(cfg) else [],
            "container_env": cfg.env, "checkout_files": cfg.checkout_files}


class HookNotInConfig(Exception):
    """The base commit's pre-commit config does not have the hook, or has it in a form the engine cannot run."""


def agent_uses_lint_image(cfg: RepoConfig) -> bool:
    """Whether a `Prepared` agent's shell runs in the CI lint image, so that it can run each tool the gate judges it
    with: the repo's CI type-check environment, or the ruff a hook check pins, which the prepared image may lack."""
    return bool(cfg.lint_install_command) or any(check.hook for check in cfg.gate)


def lint_image(cfg: RepoConfig, paths: RunPaths, base_commit: str, prepared_tag: str, scope: ImageScope):
    """The CI lint image of a base commit, on top of its prepared image: the gate's hooks and the agent's shell run in it."""
    text = hooks.pre_commit_config(paths.mirror, base_commit)
    return ensure_lint_image(cfg, paths.images, prepared_tag,
                             hooks.lint_layer(cfg, text, hooks.justfile(paths.mirror, base_commit),
                                              hooks.root_file(paths.mirror, base_commit, "pyproject.toml")), scope)


def _run_hook(cfg: RepoConfig, paths: RunPaths, task: dict, tag: str, check: GateCheck, checkout: Path,
              changed: list[str], scope: ImageScope, session: str, whole_tree: bool = False) -> dict:
    """A pre-commit hook as the repo's CI runs it, in the CI lint image: the base commit's hook definition and pinned
    ruff, check only, on the changed files of its types, and a hook with `always_run` (zarr-python's mypy) on every
    change, whatever it changes, failing on an error in any file. `whole_tree`: on every file of its types in the
    checkout, as `pre-commit run --all-files` runs it on the main branch, which is the base check."""
    # The config is read before the files, so a task whose base cannot run the hook drops it in fairness, whatever
    # files the human change has.
    text = hooks.pre_commit_config(paths.mirror, task["base_commit"])
    if whole_tree:
        changed = git.git("--git-dir", paths.mirror, "ls-tree", "-r", "-z", "--name-only", task["base_commit"]).split("\0")[:-1]
    files = hooks.lint_files(changed, checkout)
    # Each command with its own paths, which reach it through a file of the checkout (hooks.with_file_list).
    checks = hooks.lint_runs(text, files, bool(cfg.lint_install_command))[check.hook]
    if isinstance(checks, str):
        raise HookNotInConfig(checks)
    if not checks or (not files and not hooks.always_run(text, check.hook)):
        why = "no Python file changed" if not files else "no changed file is one the hook's entries name"
        return {"outcome": TestOutcome.PASSED, "files": [], "seconds": 0.0, "output_tail": why}
    built = lint_image(cfg, paths, task["base_commit"], tag, scope)
    if built.state is not ImageState.READY:
        return {"outcome": TestOutcome.DOCKER_ERROR, "files": files, "seconds": 0.0,
                "output_tail": f"image {built.tag} is {built.state}: {built.detail[-600:]}"}
    image = built.tag
    # Where the repo's CI pushes the hooks' own fixes (pre-commit.ci), the pull request is judged after them, as the
    # repo judges it: the fixes run first on the same checkout, their exit codes unread, then the check-only commands,
    # each fix and each check a container of its own, so each entry runs on its own paths.
    fixes = hooks.fix_runs(text, files, hooks.pre_commit_ci_runs(paths.mirror, task["base_commit"], text))
    fixed = [run_container(cfg, image, checkout, hooks.with_file_list(checkout, f".blamingo-fix-{i}", fix, paths_),
                           cfg.test_timeout_seconds, session=session) for i, (fix, paths_) in enumerate(fixes)]
    runs = [run_container(cfg, image, checkout,
                          hooks.with_file_list(checkout, f".blamingo-check-{i}", command, paths_)
                          if check.hook in hooks.RUFF_HOOKS else command, cfg.test_timeout_seconds, session=session)
            for i, (command, paths_) in enumerate(checks)]
    judged = hooks.judge_all(check.hook, runs)
    infra = next((r for r in (*fixed, *runs) if r.test_outcome() in INFRA_OUTCOMES), None)
    if infra is not None:
        outcome, shown = infra.test_outcome(), infra
    else:
        # A hook that does not pass fails the check, a crash of the tool included, as pre-commit fails it.
        outcome = TestOutcome.PASSED if judged["outcome"] == LintOutcome.PASSED else TestOutcome.FAILED
        shown = next((r for r in runs if r.exit_code != 0), runs[-1])
    return {"outcome": outcome, "run": shown.summary(), "seconds": sum(r.seconds for r in (*fixed, *runs)),
            "image": image, "files": files, "bot_fixes": bool(fixes), "output_tail": judged["detail"]}


def _run_check(cfg: RepoConfig, paths: RunPaths, task: dict, tag: str, check: GateCheck, patches: list[str],
               left_out: list[str], label: str, scope: ImageScope, session: str = "engine") -> dict:
    """One check in its own fresh checkout of the base commit with `patches` applied, as Validate and Grade run tests.

    The paths of `left_out` are not taken from the patches. `{changed_files}` in the command is every other path the
    patches touch. With no patch it is the base check, and a hook runs over the whole tree.
    """
    checkout = paths.work / f"gate-{task['id']}-{label}-{check.name}"
    left_out = [*check.config_paths, *left_out]
    try:
        git.materialize(paths.mirror, task["base_commit"], checkout, cfg.checkout_files)
        for patch in patches:
            applied, message = git.apply_patch(checkout, patch, exclude=left_out)
            if not applied:
                raise ChangeDidNotApply(message)
        changed = sorted({p for patch in patches for p in patch_paths(patch)} - set(left_out))
        if check.hook:
            return _run_hook(cfg, paths, task, tag, check, checkout, changed, scope, session, whole_tree=not patches)
        command = expand(check.command, {"python": PYTHON, "pr_number": str(task["pr"]["number"])},
                         {"changed_files": changed})
        image = tag
        if cfg.lint_install_command:
            # Where the repo has a CI lint environment, its tools are in the lint image only, and the agent works there.
            built = lint_image(cfg, paths, task["base_commit"], tag, scope)
            if built.state is not ImageState.READY:
                return {"outcome": TestOutcome.DOCKER_ERROR, "seconds": 0.0,
                        "output_tail": f"image {built.tag} is {built.state}: {built.detail[-600:]}"}
            image = built.tag
        run = run_container(cfg, image, checkout, command, cfg.test_timeout_seconds, session=session)
        return {"outcome": run.test_outcome(), "run": run.summary(), "seconds": run.seconds,
                "output_tail": proc.tail(run.stdout + run.stderr, OUTPUT_TAIL)}
    finally:
        git.remove_checkout(checkout)


def fairness(cfg: RepoConfig, paths: RunPaths, task: dict, tag: str, scope: ImageScope) -> dict:
    """Which gate checks apply to a task, with the evidence: the task's `gate` record.

    A check applies when the human change passes it at the task's commit. The human change is the gold patch and the
    test patch, which together are every file of the pull request, its release note included. A hook check, and a
    command check with `base_must_pass`, must also pass at the base commit, as the repo's CI does on its main branch;
    where it does not, a result on a change says nothing about the change. What any other command check gives at the
    base commit is recorded beside it and decides nothing.
    """
    human = [task["gold_patch"], task["test_patch"]]
    checks = []
    for check in cfg.gate:
        entry: dict = {"name": check.name}
        base_must_pass = bool(check.hook) or check.base_must_pass
        try:
            entry["human"] = _run_check(cfg, paths, task, tag, check, human, [], "human", scope)
            entry["base"] = _run_check(cfg, paths, task, tag, check, [], [], "base", scope)
            if entry["human"]["outcome"] in INFRA_OUTCOMES:
                entry.update(dropped=GateDrop.NOT_RUN,
                             detail=f"on the human change: {entry['human'].get('run', entry['human']['output_tail'])}")
            elif entry["human"]["outcome"] is not TestOutcome.PASSED:
                entry.update(dropped=GateDrop.HUMAN_CHANGE_FAILS,
                             detail=f"exit {entry['human']['run'].get('code')} on the human change")
            elif base_must_pass and entry["base"]["outcome"] in INFRA_OUTCOMES:
                entry.update(dropped=GateDrop.NOT_RUN,
                             detail=f"at the base commit: {entry['base'].get('run', entry['base']['output_tail'])}")
            elif base_must_pass and entry["base"]["outcome"] is not TestOutcome.PASSED:
                entry.update(dropped=GateDrop.BASE_FAILS,
                             detail=f"exit {entry['base']['run'].get('code')} at the base commit with no change")
        except ChangeDidNotApply as e:
            entry.update(dropped=GateDrop.NOT_RUN, detail=f"the human change did not apply without {check.config_paths}: {e}")
        except HookNotInConfig as e:
            entry.update(dropped=GateDrop.HOOK_NOT_IN_CONFIG, detail=str(e))
        entry["applies"] = "dropped" not in entry
        checks.append(entry)
    return {"at": states.now(), "definition_sha256": definition_sha256(cfg), "image": tag, "checks": checks}


def is_current(cfg: RepoConfig, task: dict) -> bool:
    """Whether the task has a `gate` record made with the gate the repo config has now, with every check run.

    A record with a check that ended as infrastructure says nothing about that check, so `gate` makes it again.
    """
    record = task.get("gate", {})
    return (bool(cfg.gate) and record.get("definition_sha256") == definition_sha256(cfg)
            and not any(c.get("dropped") == GateDrop.NOT_RUN for c in record["checks"]))


def grade(cfg: RepoConfig, paths: RunPaths, task: dict, diff: str, label: str, tag: str, variant_paths: list[str],
          scope: ImageScope, session: str = "engine") -> dict:
    """The gate of one diff, an attempt's `gate_check`: every check that applies to the task, each on a fresh base
    checkout with the whole diff.

    The diff is taken whole, the agent's own tests included, because that is the pull request the agent would open.
    The variant's paths are left out, as in Grade: they are the arm's and not the agent's. The task must have a current
    `gate` record. `session` labels the containers, so the engine can remove those of an attempt that was stopped.
    """
    record = task["gate"]
    by_name = {check.name: check for check in cfg.gate}
    out: dict = {"at": states.now(), "definition_sha256": record["definition_sha256"], "image": tag,
                 "variant_paths_left_out": variant_paths, "checks": [],
                 "not_applicable": [{"name": c["name"], "dropped": c["dropped"]} for c in record["checks"] if not c["applies"]]}
    try:
        for entry in record["checks"]:
            if entry["applies"]:
                out["checks"].append({"name": entry["name"], **_run_check(cfg, paths, task, tag, by_name[entry["name"]],
                                                                          [diff], variant_paths, label, scope, session)})
    except (ChangeDidNotApply, ValueError) as e:
        # A diff that cannot be applied is no pull request, so it does not pass a gate, as it does not pass Grade.
        return {**out, "checks": [], "state": GateState.FAILED, "detail": f"diff did not apply: {e}"}
    outcomes = [c["outcome"] for c in out["checks"]]
    if any(o in INFRA_OUTCOMES for o in outcomes):
        out["state"] = GateState.NOT_COMPLETED
    else:
        out["state"] = GateState.PASSED if all(o is TestOutcome.PASSED for o in outcomes) else GateState.FAILED
    return out


def diff_did_not_apply(record: dict) -> bool:
    """Whether an attempt's gate result is that its diff did not apply: `Failed` with no check run (`grade`). Every
    other `Failed` has a failed check, and a task where no check applies is `Passed`. Such a result has no value of any
    check, so it says nothing of whether the agent follows one rule (issue #256)."""
    return record.get("state") == GateState.FAILED and not record.get("checks")


def graded_under_remade_record(task: dict, attempt: dict) -> bool:
    """Whether the attempt was graded under a gate record of its task with the definition of now that `gate` has made
    again since, after a check of it did not run (`is_current`). The checks it ran may not be the ones that apply now,
    so two arms under one definition could be graded on different checks (issue #256). A record is made after its
    checks ran, and a grade starts after the record it reads, so the times order them."""
    record, check = task.get("gate", {}), attempt.get("gate_check", {})
    return ("at" in record and "at" in check and check.get("definition_sha256") == record.get("definition_sha256")
            and check["at"] < record["at"])


def state_of(task: dict, attempt: dict) -> GateState:
    if "gate_check" not in attempt:
        return GateState.NOT_RECORDED
    return GateState.RECORD_REMADE if graded_under_remade_record(task, attempt) else GateState(attempt["gate_check"]["state"])


# The rule of #234 for an attempt the CI lint image's missing tool trapped (decision 176): its shell said a gated tool is
# not there, and no call that named the tool printed a result of it. The patterns are the audit's (part 4, item 1).
TOLD_MISSING = {"mypy": re.compile(r"No module named '?mypy"), "ruff": re.compile(r"No module named '?ruff")}
TOOL_RAN = {
    "mypy": re.compile(r"Success: no issues found|Found \d+ errors? in \d+ files?|: error: .*\[[a-z-]+\]"),
    "ruff": re.compile(r"All checks passed!|Found \d+ errors?|files? (left unchanged|reformatted|already formatted)"
                       r"|Would reformat|would be reformatted"),
}


def trapped_tools(attempt: dict) -> set[str]:
    """The gated tools the attempt's shell said were not there and never ran for it."""
    calls = attempt.get("shell_calls") or attempt.get("test_calls") or []
    return {tool for tool, said in TOLD_MISSING.items()
            if any(said.search(c.get("output_tail", "")) for c in calls)
            and not any(TOOL_RAN[tool].search(c.get("output_tail", "")) and re.search(rf"\b{tool}\b", c.get("line", ""))
                        for c in calls)}


def met_trap(task: dict, attempt: dict) -> set[str]:
    """The tools the attempt was told are missing and never ran, of those with a check that applies to its task by the
    task's gate record: `mypy` for the check `mypy`, `ruff` for `ruff-check` and `ruff-format`. It reads no outcome,
    so a rule built on it sets aside a pass and a fail alike (issue #256)."""
    gated = {tool for tool in TOLD_MISSING for c in task.get("gate", {}).get("checks", [])
             if c.get("applies") and c["name"].startswith(tool)}
    return trapped_tools(attempt) & gated


def variant_paths(attempt: dict) -> list[str]:
    """The paths of the variant a stored attempt ran with, which its diff may edit and Grade left out."""
    if "variant_paths_left_out" in attempt.get("grade_check", {}):
        return attempt["grade_check"]["variant_paths_left_out"]
    name = attempt.get("variant", {}).get("name", NONE)
    return load_variant(name).paths if name != NONE else []


def gate_stored(cfg: RepoConfig, paths: RunPaths, labels: list[str], scope: ImageScope, jobs: int) -> GateResult:
    """Bring a stored run to the current gate, with no agent: each Validated task gets its `gate` record when it has none
    that is current, and each Graded attempt under `labels` gets a `gate_check` from its stored diff.

    Tasks are taken image by image. An image is built once, used by every task that needs it, then released.
    A task is saved when all of its work is done, so the same command again goes on where a stopped one ended.
    When a task's record is made again, every Graded attempt there that has a gate result is graded again, whatever
    its label, because it was graded under the old record (issue #256).
    At a stop signal the checks in progress are killed (proc.STOP) and their tasks are not saved.
    """
    current = definition_sha256(cfg)
    done = [0, 0]
    try:
        result = _gate_stored(cfg, paths, labels, scope, jobs, current, done)
    except KeyboardInterrupt:
        result = GateResult.STOPPED_BY_USER
    print(f"gate: {result}; {done[0]} tasks, {done[1]} attempts graded against the gate", flush=True)
    record_end(paths, "gate_commands", {"definition_sha256": current, "labels": labels, "result": result,
                                        "tasks": done[0], "attempts": done[1]})
    return result


def _gate_stored(cfg: RepoConfig, paths: RunPaths, labels: list[str], scope: ImageScope, jobs: int, current: str,
                 done: list[int]) -> GateResult:
    tasks = [t for t in load_tasks(paths) if t["status"]["state"] == CandidateState.VALIDATED]

    def wanted(attempt: dict) -> bool:
        return attempt.get("label") in labels and attempt["status"]["state"] == RunState.GRADED

    def stale(task: dict, attempt: dict) -> bool:
        record = attempt.get("gate_check", {})
        return wanted(attempt) and (record.get("definition_sha256") != current
                                    or state_of(task, attempt) in (GateState.NOT_COMPLETED, GateState.RECORD_REMADE))

    todo = [t for t in tasks if not is_current(cfg, t) or any(stale(t, a) for a in t.get("attempts", []))]
    groups: dict[str, list[dict]] = {}
    for task in todo:
        groups.setdefault(image_key_at(cfg, paths.mirror, task["base_commit"]), []).append(task)
    print(f"gate {current}: {len(todo)} of {len(tasks)} Validated tasks need work, in {len(groups)} images; jobs {jobs}",
          flush=True)
    printing = threading.Lock()

    def one(task: dict, tag: str) -> None:
        remade = not is_current(cfg, task)
        if remade:
            task["gate"] = fairness(cfg, paths, task, tag, scope)
        attempts = [a for a in task.get("attempts", []) if stale(task, a)
                    or (remade and "gate_check" in a and a["status"]["state"] == RunState.GRADED)]
        for attempt in attempts:
            attempt["gate_check"] = grade(cfg, paths, task, attempt.get("diff", ""), attempt["id"], tag,
                                          variant_paths(attempt), scope)
        save_task(paths, task)
        with printing:
            done[0] += 1
            done[1] += len(attempts)
            dropped = [f"{c['name']} {c['dropped']}" for c in task["gate"]["checks"] if not c["applies"]]
            print(f"{task['id']}: {len(attempts)} attempts graded against the gate"
                  + (f"; dropped for this task: {', '.join(dropped)}" if dropped else "") + f" | {done[0]}/{len(todo)}",
                  flush=True)

    for key, group in groups.items():
        with tempfile.TemporaryDirectory(prefix="blamingo-deps-") as tmp:
            write_dependency_files(cfg, paths.mirror, group[0]["base_commit"], Path(tmp))
            image = ensure_image(cfg, paths.images, Path(tmp), scope, base_date(paths.mirror, group[0]["base_commit"]))
        if image.state is not ImageState.READY:
            print(f"{GateResult.STOPPED_BY_IMAGE}: image {image_tag(cfg, key)} is {image.state}: {image.detail[-600:]}",
                  flush=True)
            return GateResult.STOPPED_BY_IMAGE
        proc.in_threads(jobs, partial(one, tag=image.tag), group)
        scope.release(image.tag)
    return GateResult.COMPLETED


def _share(k: int, n: int) -> str:
    return f"{k}/{n} ({k / n:.0%})" if n else "-"


def summary(cfg: RepoConfig, tasks: list[dict], added_under: str | None) -> str:
    """What the human changes pass and what the attempts of each label pass, per check, from the stored records.

    With `added_under`, a folder such as `changes/`, also how many human changes and attempts add or change a file
    there, and the attempts split by whether the task's prompt has that folder's name. Reads the tasks, runs nothing.
    """
    validated = [t for t in tasks if t["status"]["state"] == CandidateState.VALIDATED]
    recorded = [t for t in validated if is_current(cfg, t)]
    names = [check.name for check in cfg.gate]

    def touches(patch: str) -> bool:
        return any(path.startswith(added_under) for path in patch_paths(patch))

    lines = [f"gate {definition_sha256(cfg)}: {len(recorded)} of {len(validated)} Validated tasks have a current gate record"]
    for name in names:
        entries = [(t["id"], c) for t in recorded for c in t["gate"]["checks"] if c["name"] == name]
        dropped = [f"{task_id.rsplit('-', 1)[-1]} ({c['dropped']})" for task_id, c in entries if not c["applies"]]
        base = sum(1 for _, c in entries if c.get("base", {}).get("outcome") == TestOutcome.PASSED)
        lines.append(f"  {name}: the human change passes in {_share(sum(1 for _, c in entries if c['applies']), len(entries))} "
                     f"tasks; the base commit with no change passes in {_share(base, len(entries))}")
        if dropped:
            lines.append(f"    dropped for these tasks, by pull request number: {', '.join(dropped)}")
    if added_under:
        lines.append(f"  human changes that touch a file under {added_under}: "
                     f"{_share(sum(1 for t in validated if touches(t['gold_patch'])), len(validated))}")
    labels = sorted({a["label"] for t in validated for a in t.get("attempts", []) if "label" in a})
    for label in labels:
        graded = [(t, a) for t in validated for a in counted_graded(t, label)]
        with_gate = [(t, a) for t, a in graded if "gate_check" in a]
        lines.append(f"label {label}: {len(graded)} Graded attempts, {len(with_gate)} with a gate record")
        if with_gate:
            lines.append("    gate (every check that applies): "
                         + _share(sum(1 for t, a in with_gate if state_of(t, a) is GateState.PASSED), len(with_gate)))
        for name in names:
            ran = [c for _, a in with_gate for c in a["gate_check"]["checks"] if c["name"] == name]
            if ran:
                lines.append(f"    {name}: passed in {_share(sum(1 for c in ran if c['outcome'] == TestOutcome.PASSED), len(ran))}")
        if added_under:
            for said, word in ((True, "has"), (False, "does not have")):
                part = [a for t, a in graded if (added_under in f"{t['prompt']['title']}\n{t['prompt']['body']}") is said]
                lines.append(f"    attempts that touch a file under {added_under}, where the prompt {word} `{added_under}`: "
                             + _share(sum(1 for a in part if touches(a.get('diff', ''))), len(part)))
    return "\n".join(lines)
