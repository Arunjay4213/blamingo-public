"""`tests/test_policy.py`, one file of cloud-custodian's CI test job, on the base commit, the human change and each
Graded attempt of a label, on the working set. Beside the gate, not a gate check: it holds the repo-wide rules for
every resource (metadata, permissions, ARN and config types, schema), which a hidden test file does not run unless the
human change edited it.

`uv run python ../experiments/custodian-gap-2026-11/policy_meta.py <run dir> <label> <jobs> <out.json>`, from `engine/`.
Each run is a fresh checkout of the base commit with the change applied, in the task's prepared image, with the
settings of Containers (no network), as the gate runs a check. The test file is the base commit's, so a change's edit to
it is left out, as a gate check leaves out its config_paths. Writes nothing in the run directory.
"""
import json
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from blamingo_engine import git
from blamingo_engine.config import load_repo_config
from blamingo_engine.images import PYTHON, ImageScope, ensure_image, image_key_at, write_dependency_files
from blamingo_engine.proc import tail
from blamingo_engine.sandbox import run_container
from blamingo_engine.states import ImageState
from blamingo_engine.store import RunPaths, load_tasks

TEST_FILE = "tests/test_policy.py"
COMMAND = [PYTHON, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:sugar", TEST_FILE]


def run_one(cfg, paths: RunPaths, task: dict, tag: str, who: str, patches: list[str]) -> dict:
    checkout = paths.work / f"policy-meta-{task['id']}-{who}"
    try:
        git.materialize(paths.mirror, task["base_commit"], checkout, cfg.checkout_files)
        for patch in patches:
            applied, message = git.apply_patch(checkout, patch, exclude=[TEST_FILE])
            if not applied:
                return {"who": who, "outcome": "DidNotApply", "detail": message[-300:]}
        run = run_container(cfg, tag, checkout, COMMAND, cfg.test_timeout_seconds, session="policy-meta")
        return {"who": who, "outcome": run.test_outcome().value, "seconds": run.seconds,
                "output_tail": tail(run.stdout + run.stderr, 1500)}
    finally:
        git.remove_checkout(checkout)


def main(run: str, label: str, jobs: int, out: str) -> None:
    cfg = load_repo_config("cloud-custodian/cloud-custodian")
    paths = RunPaths(Path(run))
    work = []
    for task in load_tasks(paths):
        if task["status"]["state"] != "Validated":
            continue
        latest: dict[int, dict] = {}
        for a in task.get("attempts", []):
            if a.get("label") == label and a["status"]["state"] == "Graded":
                latest[a["number"]] = a
        if latest:
            work.append((task, list(latest.values())))
    groups: dict[str, list] = {}
    for task, attempts in work:
        groups.setdefault(image_key_at(cfg, paths.mirror, task["base_commit"]), []).append((task, attempts))
    results = []
    with ImageScope(keep=False) as scope:
        for group in groups.values():
            with tempfile.TemporaryDirectory(prefix="blamingo-deps-") as tmp:
                write_dependency_files(cfg, paths.mirror, group[0][0]["base_commit"], Path(tmp))
                image = ensure_image(cfg, paths.images, Path(tmp), scope)
            if image.state is not ImageState.READY:
                print(f"image {image.tag} {image.state}: {image.detail[-300:]}", flush=True)
                continue
            jobs_here = [(task, "base", []) for task, _ in group]
            jobs_here += [(task, "human", [task["gold_patch"], task["test_patch"]]) for task, _ in group]
            jobs_here += [(task, a["id"], [a.get("diff", "")]) for task, attempts in group for a in attempts]
            with ThreadPoolExecutor(max_workers=jobs) as pool:
                futures = [(task, pool.submit(run_one, cfg, paths, task, image.tag, who, patches))
                           for task, who, patches in jobs_here]
                for task, future in futures:
                    result = {"task": task["pr"]["number"], **future.result()}
                    results.append(result)
                    print(f"{result['task']} {result['who']}: {result['outcome']} {result.get('seconds', '')}", flush=True)
            scope.release(image.tag)
    Path(out).write_text(json.dumps(results, indent=1))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4])
