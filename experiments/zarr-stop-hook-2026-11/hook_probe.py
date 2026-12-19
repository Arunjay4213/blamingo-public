"""The free probe of issue #192: the engine's Stop hook on a real zarr-python task, with the real five-check gate in the
CI lint image, and no model. It runs the hook's own program, as Claude Code would, on workspace states whose answer is
known, and checks each answer:

  1. the base commit as it is: SentBack, with release-note failing (no base has a note) and the other four passing
  2. the human change (gold and test patch): Passed, and nothing printed, so the agent may stop
  3. a new file in src/ with a type error and bad formatting: SentBack, with mypy, ruff-format and release-note failing
  4. the base again: SentBack, the third sending back
  5. any state: CapReached, no check run, nothing printed

and that the hook's environment holds no API key, and that its program and spec cannot be written.
It works in a folder of its own beside the stored run (for the gate's checkouts), never in the stored run, and removes
it and the images it built at the end.
Run from the engine folder: uv run python ../experiments/zarr-stop-hook-2026-11/hook_probe.py <stored run dir> <task id>
"""

import json
import shutil
import subprocess
import sys
from pathlib import Path

from blamingo_engine import gate, sandbox, stopcheck
from blamingo_engine.config import load_repo_config
from blamingo_engine.images import ImageScope, ImageState, ensure_image
from blamingo_engine.store import RunPaths
from blamingo_engine.variants import NONE, load_variant
from blamingo_engine.workspace import build_sealed

BAD_FILE = "src/zarr/_stop192_probe.py"
BAD_TEXT = 'def f(x: int)->str:\n    return x\n'
SESSION = "stop192-probe"


def git_apply(workspace: Path, patch: str, reverse: bool = False) -> None:
    subprocess.run(["git", "apply", *(["-R"] if reverse else []), "-"], cwd=workspace, input=patch, text=True, check=True)


def fire(workspace: Path, log: Path, active: bool) -> tuple[dict, str]:
    out = subprocess.run([str(stopcheck.program(workspace))], input=json.dumps({"stop_hook_active": active}),
                         capture_output=True, text=True, timeout=1500)
    return [json.loads(line) for line in log.read_text().splitlines() if line.strip()][-1], out.stdout


def main() -> None:
    stored, task_id = Path(sys.argv[1]), sys.argv[2]
    task = json.loads((stored / "tasks" / f"{task_id}.json").read_text())
    cfg = load_repo_config(task["repo"])
    probe = stored.parent / "stop192-probe"
    if probe.exists():
        sys.exit(f"{probe} exists; remove it first")
    paths = RunPaths(probe)
    paths.work.mkdir(parents=True)
    # Where agents' workspaces are (engine/README.md), since the home folder holds a CLAUDE.md that breaks the seal.
    outside = Path("/var/tmp/blamingo-work/stop192-probe")
    if outside.exists():
        sys.exit(f"{outside} exists; remove it first")
    workspace, session_dir = outside / "ws", probe / "session"
    session_dir.mkdir()
    failures = []

    def expect(what: str, holds: bool) -> None:
        print(f"  {'as expected' if holds else 'NOT EXPECTED'}: {what}", flush=True)
        if not holds:
            failures.append(what)

    try:
        with ImageScope(keep=False) as scope:
            problems = build_sealed(paths.mirror, task, workspace, cfg.checkout_files, load_variant(NONE))
            expect(f"the workspace is sealed ({problems or 'no problems'})", not problems)
            image = ensure_image(cfg, paths.images, workspace, scope)
            lint = gate.lint_image(cfg, paths, task["base_commit"], image.tag, scope)
            expect(f"prepared image {image.tag} and CI lint image {lint.tag} are ready",
                   image.state is ImageState.READY and lint.state is ImageState.READY)
            log, spec_file = session_dir / "stop-checks.jsonl", session_dir / "stop-check.json"
            stopcheck.write_spec(spec_file, cfg, paths, task, "probe", image.tag, SESSION, workspace, [], log,
                                 probe / "stop-scratch")
            program = stopcheck.program(workspace)
            expect(f"program mode {oct(program.stat().st_mode & 0o777)} and spec mode "
                   f"{oct(spec_file.stat().st_mode & 0o777)} give no one write access",
                   program.stat().st_mode & 0o222 == 0 and spec_file.stat().st_mode & 0o222 == 0)

            def step(name: str, active: bool, decision: str, failing: set[str] | None, prints: bool) -> None:
                entry, stdout = fire(workspace, log, active)
                checks = entry.get("gate", {}).get("checks", [])
                failed = {c["name"] for c in checks if c["outcome"] != "Passed"}
                print(f"{name}: firing {entry['number']}, decision {entry['decision']}, {entry['seconds']} s, "
                      f"gate image {entry.get('gate', {}).get('image')}, checks "
                      + ", ".join(f"{c['name']} {c['outcome']} ({c['seconds']} s)" for c in checks), flush=True)
                expect(f"decision {decision}", entry["decision"] == decision)
                if failing is not None:
                    expect(f"failing checks {sorted(failing)} (got {sorted(failed)})", failed == failing)
                    expect("five checks ran", len(checks) == 5)
                expect("printed a block decision" if prints else "printed nothing",
                       (json.loads(stdout)["decision"] == "block") if prints else stdout.strip() == "")
                if prints:
                    reason = json.loads(stdout)["reason"]
                    expect("the reason starts with the fixed line and names each failing check",
                           reason.startswith(stopcheck.SENT_BACK_TEXT) and all(f"`{n}`" in reason for n in failed))
                    print("  reason, first 600 characters:\n    " + reason[:600].replace("\n", "\n    "))
                expect(f"the hook's environment is {entry['environment']}, with no API key",
                       not any("KEY" in v or "ANTHROPIC" in v for v in entry["environment"]))

            step("1 base", False, "SentBack", {"release-note"}, True)
            git_apply(workspace, task["gold_patch"])
            git_apply(workspace, task["test_patch"])
            step("2 human change", True, "Passed", set(), False)
            git_apply(workspace, task["test_patch"], reverse=True)
            git_apply(workspace, task["gold_patch"], reverse=True)
            (workspace / BAD_FILE).write_text(BAD_TEXT)
            step("3 type error, bad format", False, "SentBack", {"mypy", "ruff-format", "release-note"}, True)
            (workspace / BAD_FILE).unlink()
            step("4 base again", True, "SentBack", {"release-note"}, True)
            step("5 after three sendings back", True, "CapReached", None, False)
            left = sandbox.kill_session(SESSION)
            expect(f"no container of the session left ({left})", not left)
    finally:
        shutil.rmtree(probe, ignore_errors=True)
        shutil.rmtree(outside, ignore_errors=True)
    print(f"\nPROBE {'PASSES' if not failures else 'FAILS: ' + '; '.join(failures)}")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
