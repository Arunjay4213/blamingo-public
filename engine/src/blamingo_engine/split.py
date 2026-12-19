import hashlib
from enum import StrEnum

from .runset import _run_lock
from .states import CandidateState
from .store import RunPaths, load_tasks, read_json, write_json


class TaskSet(StrEnum):
    WORKING = "working"
    HELD_OUT = "held_out"


class SplitRefused(Exception):
    """The stored split has attempts behind it and the command asked for another one, so nothing was written."""


def set_by_hash(seed: int, task_id: str, held_out_fraction: float) -> TaskSet:
    """A task's set depends on the seed and its own id only, so adding or removing a task never moves another."""
    digest = hashlib.sha256(f"{seed}:{task_id}".encode()).digest()
    return TaskSet.HELD_OUT if int.from_bytes(digest[:8], "big") / 2**64 < held_out_fraction else TaskSet.WORKING


def assigned_sets(stored: dict) -> dict[str, TaskSet]:
    """Every task a split ever put in a set, the ones `recheck` rejected since included.

    A split written before `assigned` existed has only its two lists.
    """
    if "assigned" in stored:
        return {task_id: TaskSet(name) for task_id, name in stored["assigned"].items()}
    return {task_id: name for name in TaskSet for task_id in stored[name]}


def split(paths: RunPaths, seed: int, held_out_fraction: float) -> dict:
    """Put every Validated task in the working or the held-out set, and record it in run.json.

    A task that already has a set keeps it for good, also after a rejection and a later return, so no held-out task
    is ever read for diagnosis and no diagnosed task is ever held out. Only a task with no set yet gets one.
    """
    with _run_lock(paths):
        tasks = load_tasks(paths)
        run = read_json(paths.run_file)
        stored = run.get("split")
        assigned: dict[str, TaskSet] = {}
        if stored:
            same = stored["seed"] == seed and stored["held_out_fraction"] == held_out_fraction
            with_attempts = sum(1 for t in tasks if t.get("attempts"))
            if not same and with_attempts:
                raise SplitRefused(
                    f"this run has a split with seed {stored['seed']} and held-out fraction {stored['held_out_fraction']}, "
                    f"and {with_attempts} tasks have attempts; a new split would move tasks between the sets. "
                    f"Run split with --seed {stored['seed']} --held-out {stored['held_out_fraction']} to add new tasks only.")
            if same:
                assigned = assigned_sets(stored)
        for task in tasks:
            if task["status"]["state"] == CandidateState.VALIDATED and task["id"] not in assigned:
                assigned[task["id"]] = set_by_hash(seed, task["id"], held_out_fraction)
        validated = {t["id"] for t in tasks if t["status"]["state"] == CandidateState.VALIDATED}
        result = {"seed": seed, "held_out_fraction": held_out_fraction,
                  **{name: [task_id for task_id, in_set in assigned.items() if in_set is name and task_id in validated]
                     for name in TaskSet},
                  "assigned": assigned}
        run["split"] = result
        write_json(paths.run_file, run)
        return result
