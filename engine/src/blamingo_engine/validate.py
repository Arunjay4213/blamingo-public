import copy
import hashlib
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from . import fairness, gate, git, grade, hostprograms, proc, statement, states
from .config import RepoConfig
from .images import (
    ImageScope,
    base_date,
    ensure_image,
    forget_failed_build,
    image_key_at,
    image_tag,
    size_bytes,
    write_dependency_files,
)
from .sandbox import INFRA_OUTCOMES, PYTEST_NO_TESTS, TestOutcome, run_tests
from .states import CandidateState, FixedTestsSource, ImageState, RejectReason
from .store import RunPaths, load_tasks, read_json, record_end, save_task, write_json

DISK_FLOOR_GB = 4


class PatchDidNotApply(Exception):
    pass


def run_check(cfg: RepoConfig, paths: RunPaths, task: dict, tag: str, name: str, files: list[str],
           patches: list[tuple[str, str]]) -> dict:
    """One check, run as Grade runs its one: a fresh checkout of the base commit, the patches, then the tests once.

    A checkout that an earlier run used can hold files that run wrote, and a later run could then pass or fail
    because of them. Grade never has such files, so a task must be accepted without them.
    """
    checkout = paths.work / f"{task['id']}-{name}"
    try:
        git.materialize(paths.mirror, task["base_commit"], checkout, cfg.checkout_files)
        for which, patch in patches:
            applied, message = git.apply_patch(checkout, patch)
            if not applied:
                raise PatchDidNotApply(f"{which} patch did not apply: {message}")
        return {"name": name, **run_tests(cfg, tag, checkout, files, cfg.validate_timeout_seconds)}
    finally:
        git.remove_checkout(checkout)


def _repeat(cfg, paths, task, tag, name: str, patches: list[tuple[str, str]], checks: list[dict]) -> list[TestOutcome]:
    """Two runs, or one when the first already ended as infrastructure (a second timeout would only cost time)."""
    outcomes = []
    for i in (1, 2):
        check = run_check(cfg, paths, task, tag, f"{name}{i}", task["tests_to_run"], patches)
        checks.append(check)
        outcomes.append(check["outcome"])
        if check["outcome"] in INFRA_OUTCOMES:
            break
    return outcomes


def validate_task(cfg: RepoConfig, paths: RunPaths, task: dict, scope: ImageScope) -> None:
    """BASE, then RED twice, then GOLD twice, stopping at the first check that rejects the candidate."""
    started = time.monotonic()
    checkout = paths.work / task["id"]
    checks: list[dict] = []
    task["validation"] = {"checks": checks}
    try:
        git.materialize(paths.mirror, task["base_commit"], checkout, cfg.checkout_files)
        image_started = time.monotonic()
        image = ensure_image(cfg, paths.images, checkout, scope, base_date(paths.mirror, task["base_commit"]))
        task["validation"]["image"] = {"tag": image.tag, "key": image.key, "state": image.state,
                                       "image_id": image.image_id, "base_image": cfg.base_image,
                                       "seconds": round(time.monotonic() - image_started, 1),
                                       "size_bytes": size_bytes(image.tag)}
        git.remove_checkout(checkout)
        try:
            _decide(cfg, paths, task, image, checks, scope)
        except PatchDidNotApply as e:
            states.reject(task, RejectReason.ENV_FAILED, str(e))
    finally:
        task["validation"]["seconds"] = round(time.monotonic() - started, 1)
        git.remove_checkout(checkout)


def _infra(task, check: dict) -> bool:
    """A container that timed out, ran out of memory or failed to start says nothing about the tests."""
    if check["outcome"] in INFRA_OUTCOMES:
        states.reject(task, RejectReason.ENV_FAILED, f"{check['name']} {check['outcome']}: {check['run']}")
        return True
    return False


def _tests_skipped(cfg: RepoConfig, check: dict) -> str:
    """A GOLD run that ran no test, or skipped touched tests where the config allows no skips, proves nothing."""
    counts = check.get("counts", {})
    if check["run"].get("code") == PYTEST_NO_TESTS:
        return f"{check['name']} collected no test (pytest exit {PYTEST_NO_TESTS})"
    if check["outcome"] is TestOutcome.PASSED and not counts.get("passed"):
        return f"{check['name']} passed with no test run: {counts or 'no pytest summary'}"
    if not cfg.skipped_tests_allowed and counts.get("skipped"):
        return f"{check['name']} skipped {counts['skipped']} touched tests: {counts}"
    return ""


def _needs_network(check: dict) -> str:
    """A failed run whose output shows network errors says nothing about the code: containers have no network."""
    if not check.get("network_evidence"):
        return ""
    return f"NeedsNetwork: {check['name']} failed with network errors: " + " | ".join(check["network_evidence"])


def _decide(cfg, paths, task, image, checks, scope: ImageScope) -> None:
    if image.state is not ImageState.READY:
        # Not EnvFailed: the task was never run, and `validate --retry-image-builds` can find it by this reason.
        states.reject(task, RejectReason.IMAGE_BUILD_FAILED, f"image {image.state}:\n" + image.detail[-800:])
        return
    tag = image.tag
    test, gold = ("test", task["test_patch"]), ("gold", task["gold_patch"])

    existing = [f for f in task["tests_to_run"] if git.file_exists(paths.mirror, task["base_commit"], f)]
    if existing:
        check = {"files": existing, **run_check(cfg, paths, task, tag, "BASE", existing, [])}
        checks.append(check)
        if _infra(task, check):
            return
        if check["outcome"] is not TestOutcome.PASSED:
            states.reject(task, RejectReason.ENV_FAILED, _needs_network(check)
                          or f"BASE {check['outcome']}: touched tests fail on old code")
            return
    else:
        checks.append({"name": "BASE", "outcome": "Skipped", "detail": "every touched test file is new"})

    red = _repeat(cfg, paths, task, tag, "RED", [test], checks)
    if any(_infra(task, c) for c in checks[-len(red):]):
        return
    if red[0] != red[1]:
        states.reject(task, RejectReason.FLAKY, f"RED gave {red[0]} then {red[1]}")
        return
    if red[0] is TestOutcome.PASSED:
        states.reject(task, RejectReason.NOT_RED, "new tests pass on old code")
        return

    gold_runs = _repeat(cfg, paths, task, tag, "GOLD", [test, gold], checks)
    if any(_infra(task, c) for c in checks[-len(gold_runs):]):
        return
    skipped = _tests_skipped(cfg, checks[-1])
    if skipped:
        states.reject(task, RejectReason.TESTS_SKIPPED, skipped)
        return
    if gold_runs[0] != gold_runs[1]:
        states.reject(task, RejectReason.FLAKY, f"GOLD gave {gold_runs[0]} then {gold_runs[1]}")
        return
    if gold_runs[0] is not TestOutcome.PASSED:
        needs_network = _needs_network(checks[-1])
        if needs_network:
            states.reject(task, RejectReason.ENV_FAILED, needs_network)
        else:
            states.reject(task, RejectReason.NOT_GOLD, "new tests fail with the human fix")
        return
    states.accept(task)
    task["validation"]["fixed_tests"] = grade.fixed_tests([c for c in checks if c["name"] == "BASE" and "run" in c],
                                                          [c for c in checks if c["name"].startswith("RED")],
                                                          [c for c in checks if c["name"].startswith("GOLD")],
                                                          FixedTestsSource.VALIDATE)
    if cfg.gate:
        # Never a reason to reject: a check the human change fails is dropped for this task, by name.
        task["gate"] = gate.fairness(cfg, paths, task, tag, scope)


class GroupState(StrEnum):
    WAITING = "Waiting"
    BUILDING = "Building"
    READY = "Ready"
    DONE = "Done"


class ValidateResult(StrEnum):
    COMPLETED = "Completed"
    # Every task that reached the image step was rejected ImageBuildFailed, so none was checked. A repeat builds
    # nothing either: a failed build is kept until `--retry-image-builds`.
    NO_IMAGE_BUILT = "NoImageBuilt"
    STOPPED_BY_DISK = "StoppedByDisk"
    # SIGINT, SIGTERM or SIGHUP. The checks and the build that were running are killed, and their tasks stay Candidate.
    STOPPED_BY_USER = "StoppedByUser"
    # The command's own loop raised; the running work was killed, the end recorded, and it raised on (exit 1).
    STOPPED_BY_ENGINE_ERROR = "StoppedByEngineError"


# 2: the same command continues where it stopped. 3: it ended, and a repeat would end the same way.
EXIT_CODES = {ValidateResult.COMPLETED: 0, ValidateResult.NO_IMAGE_BUILT: 3,
              ValidateResult.STOPPED_BY_DISK: 2, ValidateResult.STOPPED_BY_USER: 2}


@dataclass
class Group:
    """The candidates that need one image. Its image is built once, used by all of them, then removed."""

    key: str
    tag: str
    queued: list[dict]
    running: int = 0
    state: GroupState = GroupState.WAITING


def free_disk_gb() -> float:
    root = subprocess.run(["docker", "info", "--format", "{{.DockerRootDir}}"],
                          capture_output=True, text=True, check=False).stdout.strip() or "/"
    return shutil.disk_usage(root).free / 1e9


def validate_again(paths: RunPaths, task_ids: list[str], detail: str) -> list[str]:
    """Make the named tasks Candidates again (`states.validate_again`), or none of them when one may not be."""
    tasks = [read_json(paths.task_file(task_id)) for task_id in task_ids]
    for task in tasks:
        states.validate_again(copy.deepcopy(task), detail)
    for task in tasks:
        states.validate_again(task, detail)
        save_task(paths, task)
    return [task["id"] for task in tasks]


def retry_image_builds(paths: RunPaths) -> list[str]:
    """Make every task that was rejected because its image did not build a Candidate again, and forget those builds."""
    retried = []
    for task in load_tasks(paths):
        if task["status"].get("reason") == RejectReason.IMAGE_BUILD_FAILED:
            forget_failed_build(paths.images, task["validation"]["image"]["key"])
            states.retry_image_build(task)
            save_task(paths, task)
            retried.append(task["id"])
    return retried


class SampleRefused(Exception):
    pass


# The split hashes `<seed>:<task id>`. A sample key starts with a letter, so it never equals a split key, and a sample
# and a split drawn with one seed are independent; with the split's key the sample was the tasks the split holds out
# (issue #271).
SAMPLE_KEY = "sample:{seed}:{task_id}"


def sample(paths: RunPaths, size: int, seed: int) -> list[str]:
    """The ids of the run's Validate sample: the `size` Candidates with the lowest sha256 of `sample:<seed>:<task id>`,
    drawn once and recorded in run.json (`validate_sample`), so that a second run checks the same tasks after some of
    them are done. The rank depends on the seed and the id alone, never on the order of the tasks, and the
    lowest-numbered tasks are not favoured (AGENTS.md, section 3). Another size or seed than the recorded one is
    refused."""
    run = read_json(paths.run_file)
    stored = run.get("validate_sample")
    if stored:
        if (stored["size"], stored["seed"]) != (size, seed):
            raise SampleRefused(f"this run's Validate sample is {stored['size']} tasks drawn with seed {stored['seed']}; "
                                f"run validate with --sample {stored['size']} --seed {stored['seed']} to go on with it")
        return stored["tasks"]
    pool = [t["id"] for t in load_tasks(paths) if t["status"]["state"] == CandidateState.CANDIDATE]
    ranked = sorted(pool, key=lambda i: hashlib.sha256(SAMPLE_KEY.format(seed=seed, task_id=i).encode()).hexdigest())
    drawn = sorted(ranked[:size])
    run["validate_sample"] = {"at": states.now(), "size": size, "seed": seed, "key": SAMPLE_KEY, "drawn_from": len(pool),
                              "tasks": drawn}
    write_json(paths.run_file, run)
    return drawn


def validate(cfg: RepoConfig, paths: RunPaths, limit: int | None, scope: ImageScope, jobs: int,
             sample_ids: list[str] | None = None) -> ValidateResult:
    """Every Candidate, or every Candidate of `sample_ids`, `jobs` at a time, grouped by the image it needs, and an
    entry in `run.json` `validations` with how the command ended, also when it was stopped or raised.

    One image builds at a time, and only when free disk is at least DISK_FLOOR_GB. Each image is removed once its
    group is done. A task is saved only when its checks are over, so a stopped run leaves it a Candidate, and a
    second run picks up exactly the Candidates left. A signal sets proc.STOP, which kills every running container
    and build at once; from the main thread only, because Python runs signal handlers there.
    """
    signalled: list[int] = []

    # It takes no lock: a second signal can run it again inside the first, and a hang-up under `uv run` brings two.
    def on_signal(signum, _frame) -> None:
        if signum == signal.SIGHUP:
            proc.drop_output()
        signalled.append(signum)

    old_handlers = {s: signal.signal(s, on_signal) for s in proc.STOP_SIGNALS}
    ended = {"result": ValidateResult.COMPLETED, "checked": 0, "image_build_failed": 0, "engine_error": None}
    try:
        _validate(cfg, paths, limit, scope, jobs, sample_ids, signalled, ended)
    except BaseException as e:
        ended["result"], ended["engine_error"] = ValidateResult.STOPPED_BY_ENGINE_ERROR, f"{type(e).__name__}: {e}"[-1500:]
        raise
    finally:
        for s, handler in old_handlers.items():
            signal.signal(s, handler)
        proc.STOP.clear()
        record_end(paths, "validations", {"base_image": cfg.base_image, "host": hostprograms.versions(), **ended})
    return ended["result"]


def _validate(cfg: RepoConfig, paths: RunPaths, limit: int | None, scope: ImageScope, jobs: int,
              sample_ids: list[str] | None, signalled: list[int], ended: dict) -> None:
    candidates = [t for t in load_tasks(paths) if t["status"]["state"] == CandidateState.CANDIDATE
                  and (sample_ids is None or t["id"] in sample_ids)][:limit]
    pending = []
    sources = fairness.public_sources(cfg, paths.public_sources)
    kind = statement.run_kind(read_json(paths.run_file))
    for task in candidates:
        if signalled:
            ended["result"] = ValidateResult.STOPPED_BY_USER
            print(f"validate: {ended['result']} before any image; the tasks not yet read stay Candidate", flush=True)
            return
        # Before any image: the statement's checks need no container, and a task they reject is not worth a build.
        unfair = statement.settle(cfg, paths.mirror, task, kind, sources) or statement.too_long(task)
        if unfair:
            states.reject(task, *unfair)
            save_task(paths, task)
            print(f"{task['id']}: Rejected {unfair[0]} | {unfair[1]}", flush=True)
        else:
            pending.append(task)
    groups: dict[str, Group] = {}
    for task in pending:
        key = image_key_at(cfg, paths.mirror, task["base_commit"])
        groups.setdefault(key, Group(key, image_tag(cfg, key), [])).queued.append(task)
    order = list(groups.values())
    print(f"validate: {len(candidates) - len(pending)} of {len(candidates)} candidates rejected by the statement's checks; "
          f"{len(pending)} need {len(order)} images; jobs {jobs}", flush=True)
    printing = threading.Lock()

    def say(text: str) -> None:
        with printing:
            print(text, flush=True)

    def build(group: Group) -> None:
        with tempfile.TemporaryDirectory(prefix="blamingo-deps-") as tmp:
            write_dependency_files(cfg, paths.mirror, group.queued[0]["base_commit"], Path(tmp))
            ensure_image(cfg, paths.images, Path(tmp), scope, base_date(paths.mirror, group.queued[0]["base_commit"]))

    def check(task: dict) -> dict:
        validate_task(cfg, paths, task, scope)
        save_task(paths, task)
        return task

    def stop(reason: ValidateResult) -> None:
        """The first reason to stop is the command's end."""
        if ended["result"] is ValidateResult.COMPLETED:
            ended["result"] = reason

    with ThreadPoolExecutor(max_workers=jobs) as pool, ThreadPoolExecutor(max_workers=1) as builder:
        running: dict[Future, Group] = {}
        building: dict[Future, Group] = {}
        try:
            while True:
                if signalled and not proc.STOP.is_set():
                    proc.STOP.set()
                    stop(ValidateResult.STOPPED_BY_USER)
                    say(f"validate: stopped by a signal; {len(running)} checks and {len(building)} image builds running "
                        "are killed, and their tasks stay Candidate")
                queued_ready = sum(len(g.queued) for g in order if g.state is GroupState.READY)
                waiting = [g for g in order if g.state is GroupState.WAITING]
                if ended["result"] is ValidateResult.COMPLETED and not building and waiting and queued_ready < jobs:
                    free = free_disk_gb()
                    if free >= DISK_FLOOR_GB:
                        waiting[0].state = GroupState.BUILDING
                        building[builder.submit(build, waiting[0])] = waiting[0]
                    elif not running:
                        stop(ValidateResult.STOPPED_BY_DISK)
                        say(f"{ended['result']}: {free:.1f} GB free, below the {DISK_FLOOR_GB} GB floor, and no image to "
                            f"release; {sum(len(g.queued) for g in waiting)} candidates stay Candidate (run validate again "
                            "to resume)")
                for group in order:
                    while not signalled and group.state is GroupState.READY and group.queued and len(running) < jobs:
                        group.running += 1
                        running[pool.submit(check, group.queued.pop(0))] = group
                if not running and not building:
                    break
                # One second, so a signal is acted on within it.
                finished, _ = wait([*running, *building], timeout=1, return_when=FIRST_COMPLETED)
                for future in finished:
                    if future in building:
                        group = building.pop(future)
                        try:
                            future.result()
                        except proc.Stopped:
                            group.state = GroupState.WAITING
                            continue
                        group.state = GroupState.READY
                        continue
                    group = running.pop(future)
                    group.running -= 1
                    try:
                        task = future.result()
                    except proc.Stopped:
                        continue
                    ended["checked"] += 1
                    status, v = task["status"], task["validation"]
                    if status.get("reason") == RejectReason.IMAGE_BUILD_FAILED:
                        ended["image_build_failed"] += 1
                    say(f"{task['id']}: {status['state']} {status.get('reason', '')} ({v['seconds']}s, of which image "
                        f"{v.get('image', {}).get('seconds', 0)}s) | {ended['checked']}/{len(pending)}")
                    if not group.queued and not group.running:
                        group.state = GroupState.DONE
                        scope.release(group.tag)
        except BaseException:
            # Kill what runs, or leaving the pools would wait for every running container to end by itself.
            proc.STOP.set()
            raise
    if ended["result"] is ValidateResult.COMPLETED and ended["checked"] and ended["image_build_failed"] == ended["checked"]:
        ended["result"] = ValidateResult.NO_IMAGE_BUILT
    say(f"validate: {ended['result']}; {ended['checked']} of {len(pending)} candidates checked, "
        f"{ended['image_build_failed']} of them rejected because their image did not build; {free_disk_gb():.1f} GB free")
