"""The error lines of the given tests at one base of a stored run, in the prepared image of the engine's rule.

Run from engine/, in a machine slot:
    uv run python ../experiments/dependency-date-2026-11/why.py <run dir> <task id> <scratch dir> <test id>...
"""

import sys
from pathlib import Path

from blamingo_engine import git, images
from blamingo_engine.config import load_repo_config
from blamingo_engine.sandbox import run_container
from blamingo_engine.store import read_json


def main() -> None:
    run_dir, task_id, scratch, tests = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]), sys.argv[4:]
    task = read_json(run_dir / "tasks" / f"{task_id}.json")
    mirror = run_dir.parent / "mirror.git"
    cfg = load_repo_config(task["repo"])
    checkout = scratch / f"why-{task_id}"
    git.materialize(mirror, task["base_commit"], checkout, cfg.checkout_files)
    try:
        with images.ImageScope(keep=False) as scope:
            image = images.ensure_image(cfg, scratch / "images", checkout, scope,
                                        images.base_date(mirror, task["base_commit"]))
            run = run_container(cfg, image.tag, checkout, [images.PYTHON, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                                                          "--tb=short", "-rf", *tests], cfg.test_timeout_seconds)
    finally:
        git.remove_checkout(checkout)
    lines = (run.stdout + run.stderr).splitlines()
    print("\n".join(line for line in lines if line.startswith(("E ", "FAILED", "ERROR", "_____")) or "Error" in line)
          [-6000:])


if __name__ == "__main__":
    main()
