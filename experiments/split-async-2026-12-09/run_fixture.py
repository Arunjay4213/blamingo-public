"""Runs a fixture's sealed tests under the split runner (docker, the judge in namespaces of its own, as the vault runs
it) and under the container runner, and prints each test's outcome.

    uv run --project auditor python experiments/split-async-2026-12-09/run_fixture.py plain SCRATCH
    uv run --project auditor python experiments/split-async-2026-12-09/run_fixture.py fromimport SCRATCH
    uv run --project auditor python experiments/split-async-2026-12-09/run_fixture.py pr603 SCRATCH WORKSPACE

`plain` copies `plain/notify.py` into a new workspace under SCRATCH, and `fromimport` copies `fromimport/pkg`. `pr603` runs `pr603/sealed_worker.py` on
WORKSPACE, a checkout of pull request #603's head, with the import paths of the vault's target for this repo.
`REPEAT=N` runs it N times, `SPLIT_ONLY=1` only under the split runner, and `SHOW_DETAIL=1` prints each run's output.
"""

import os
import shutil
import sys
import time
from pathlib import Path

from blamingo_auditor.runner import ContainerRunner
from blamingo_auditor.split_runner import SplitRunner, docker_transport

HERE = Path(__file__).resolve().parent
IMAGE = "blamingo-target/arunjay4213__blamingo:334ec98e0321978a00da3f014515924f"
PYTHON = "/usr/local/bin/python"
IMPORT_PATHS = ("server/src", "connector/src", "auditor/src")
TIMEOUT_S = 600


def show(name: str, runner, workspace: Path, files: dict[str, str]) -> None:
    started = time.monotonic()
    result = runner.run(workspace, files, TIMEOUT_S)
    print(f"== {name}: {result.state.value}, cause {result.cause.value}, {time.monotonic() - started:.1f} s")
    for test_id, outcome in sorted(result.outcomes.items()):
        print(f"   {outcome.value:8} {test_id.split('::', 1)[1]}")
    if os.environ.get("SHOW_DETAIL"):
        print(result.detail[-6000:])


def main() -> None:
    fixture, scratch = sys.argv[1], Path(sys.argv[2])
    if fixture == "plain":
        workspace = scratch / "plain-workspace"
        shutil.rmtree(workspace, ignore_errors=True)
        workspace.mkdir(parents=True)
        shutil.copy(HERE / "plain" / "notify.py", workspace / "notify.py")
        files = {"auditor_tests/test_async.py": (HERE / "plain" / "sealed_async.py").read_text()}
        import_paths, environment = (), ()
    elif fixture == "fromimport":
        workspace = scratch / "fromimport-workspace"
        shutil.rmtree(workspace, ignore_errors=True)
        shutil.copytree(HERE / "fromimport" / "pkg", workspace / "pkg")
        files = {"auditor_tests/test_fromimport.py": (HERE / "fromimport" / "sealed_fromimport.py").read_text()}
        import_paths, environment = (), ()
    elif fixture == "pr603":
        workspace = Path(sys.argv[3])
        files = {"auditor_tests/test_worker.py": (HERE / "pr603" / "sealed_worker.py").read_text()}
        import_paths = IMPORT_PATHS
        environment = (("PYTHONPATH", ":".join(f"/work/{path}" for path in IMPORT_PATHS)),)
    else:
        raise SystemExit(f"unknown fixture {fixture!r}")
    user = f"{os.getuid()}:{os.getgid()}"
    for _ in range(int(os.environ.get("REPEAT", "1"))):
        show("split runner", SplitRunner(docker_transport(IMAGE, PYTHON), import_paths=import_paths), workspace, files)
        if not os.environ.get("SPLIT_ONLY"):
            show("container runner", ContainerRunner(IMAGE, PYTHON, user, environment), workspace, files)


if __name__ == "__main__":
    main()
