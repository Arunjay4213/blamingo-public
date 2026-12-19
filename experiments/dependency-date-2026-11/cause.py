"""At one base of a stored run, the prepared image built with the config's fixed date against the same image built with
the base commit's own date: the packages that differ, and the given tests in each.

Run on main's engine before the fix of issue #245, from engine/, in a machine slot:
    uv run python ../experiments/dependency-date-2026-11/cause.py <run dir> <task id> <scratch dir> <test id>...
A test id is pytest's, such as tests/session/cmd/test_show_config.py::test_show_config_exception. Reads the stored run
only; images and checkouts go to the scratch dir and are removed at the end.
"""

import dataclasses
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

from blamingo_engine import git, images
from blamingo_engine.config import load_repo_config
from blamingo_engine.sandbox import TestResult, run_tests
from blamingo_engine.store import read_json

DATE = re.compile(r"--exclude-newer[ =]\S+")


def with_date(cfg, date: str):
    return dataclasses.replace(cfg, install_command=[DATE.sub(f"--exclude-newer {date}", part)
                                                     for part in cfg.install_command])


def freeze(tag: str) -> dict[str, str]:
    out = subprocess.run(["docker", "run", "--rm", "--network", "none", "--entrypoint", "uv", tag, "pip", "freeze",
                          "--python", images.PYTHON], check=True, capture_output=True, text=True).stdout
    return dict(line.split("==", 1) for line in out.splitlines() if "==" in line)


def main() -> None:
    run_dir, task_id, scratch, tests = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]), sys.argv[4:]
    task = read_json(run_dir / "tasks" / f"{task_id}.json")
    mirror = run_dir.parent / "mirror.git"
    cfg = load_repo_config(task["repo"])
    stamp = git.git("--git-dir", mirror, "show", "-s", "--format=%ct", task["base_commit"]).strip()
    base_date = datetime.fromtimestamp(int(stamp), UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    fixed = DATE.search(" ".join(cfg.install_command))[0].split()[-1].split("=")[-1]
    print(f"{task_id}: base {task['base_commit'][:10]}, committed {base_date}; the config's fixed date {fixed}")
    checkout = scratch / f"cause-{task_id}"
    git.materialize(mirror, task["base_commit"], checkout, cfg.checkout_files)
    found = {}
    try:
        with images.ImageScope(keep=False) as scope:
            for name, date in (("fixed date", fixed), ("base date", base_date)):
                image = images.ensure_image(with_date(cfg, date), scratch / "images", checkout, scope)
                if image.state is not images.ImageState.READY:
                    sys.exit(f"{name}: image {image.state}: {image.detail[-1500:]}")
                check = run_tests(cfg, image.tag, checkout, tests, cfg.test_timeout_seconds)
                results = check.get("test_results", {})
                found[name] = freeze(image.tag)
                print(f"\n{name} ({date}), image {image.tag}: {check['counts']} in {check['seconds']:.0f} s")
                for test, result in sorted(results.items()):
                    print(f"  {result}  {test}")
                if not results or any(r in (TestResult.FAILED, TestResult.ERROR) for r in results.values()):
                    print("  output tail:\n" + "\n".join("    " + line for line in check["log_tail"].splitlines()[-25:]))
    finally:
        git.remove_checkout(checkout)
    old, new = found["fixed date"], found["base date"]
    differ = sorted(name for name in old.keys() | new.keys() if old.get(name) != new.get(name))
    print(f"\npackages that differ, of {len(old)} at the fixed date and {len(new)} at the base date: {len(differ)}")
    for name in differ:
        print(f"  {name}: {old.get(name, '-')} at the fixed date, {new.get(name, '-')} at the base date")


if __name__ == "__main__":
    main()
