"""The jobs through the real engine: the real server process, the fake GitHub API, and behind the server's adapter the
engine's own code (`real_engine.py`), with only mine, validate, the agent and the key check stood in.

The Diagnose job runs on the tasks and attempts of a stored run of zarr-python, `REAL_ENGINE_STORED_RUN` (by default
`~/blamingo-runs/zarr-developers__zarr-python/v1`); the check on a MadHacks pull request on the stored MadHacks run,
`REAL_ENGINE_MADHACKS_RUN`. Both are copied and never written, and each test is skipped on a machine without its run.
The stub engine of the other tests is kinder than the real one in ways nobody wrote down; these tests are the check
that the server reads what the engine really writes. Nothing they print is a result of Blamingo, except where a test
compares it with the write-up that reported it.
"""

import html
import os
import shutil
import time
from pathlib import Path

import pytest
from test_server import HELLO, SERVER_DIR, TESTS, fixture, rows

from blamingo_server.states import JobKind, JobState

ENGINE = SERVER_DIR.parent / "engine"
STORED_RUN = Path(os.environ.get("REAL_ENGINE_STORED_RUN", Path.home() / "blamingo-runs" / "zarr-developers__zarr-python" / "v1"))
MADHACKS = "Arunjay4213/MadHacks"
MADHACKS_RUN = Path(os.environ.get("REAL_ENGINE_MADHACKS_RUN", Path.home() / "blamingo-runs" / "Arunjay4213__MadHacks" / "v1"))
# A whole Diagnose job runs about 30 engine commands, each a `uv run` of the engine; at a load of 12 it took 2 minutes.
JOB_SECONDS = 1500
# A Check job runs one engine command, `compare`, on a stored run.
CHECK_SECONDS = 120
UV = shutil.which("uv")

needs_zarr_run = pytest.mark.skipif(not (STORED_RUN / "tasks").is_dir() or not (STORED_RUN.parent / "mirror.git").is_dir()
                                    or UV is None, reason=f"needs the stored run {STORED_RUN} with its mirror, and uv")
needs_madhacks_run = pytest.mark.skipif(not (MADHACKS_RUN / "tasks").is_dir() or UV is None,
                                        reason=f"needs the stored run {MADHACKS_RUN}, and uv")


@pytest.fixture
def real(harness, tmp_path):
    """The harness with the real engine behind the server, on zarr-python's own engine config with its merge gate."""
    shutil.rmtree(harness.engine_dir)
    for folder in ("agents", "variants"):
        shutil.copytree(ENGINE / folder, harness.engine_dir / folder)
    shutil.copy(ENGINE / "ticket-template.md", harness.engine_dir)
    (harness.engine_dir / "repos").mkdir()
    shutil.copy(ENGINE / "repos" / "zarr-developers__zarr-python.toml", harness.engine_dir / "repos" / "Codertocat__Hello-World.toml")
    harness.env |= {"BLAMINGO_ENGINE_COMMAND": f"{UV} run --quiet --project {ENGINE} python {TESTS / 'real_engine.py'}",
                    "REAL_ENGINE_STORED_RUN": str(STORED_RUN), "REAL_ENGINE_BANK": str(tmp_path / "bank.json"),
                    "PYTHONDONTWRITEBYTECODE": "1"}
    # The server's tests run in the server's environment; the engine's `uv run` must make its own.
    harness.env.pop("VIRTUAL_ENV", None)
    return harness


def diagnose(harness, budget: str = "2000", **env) -> object:
    """Installs the app with a budget and waits until the Diagnose job leaves Queued and Running."""
    harness.env |= env
    harness.start(budget=budget)
    harness.deliver("installation", fixture("installation.created"))
    deadline = time.monotonic() + JOB_SECONDS
    while time.monotonic() < deadline:
        job = harness.job(JobKind.DIAGNOSE, HELLO)
        if job and job.state not in (JobState.QUEUED, JobState.RUNNING):
            return job
        time.sleep(0.5)
    raise AssertionError(f"the Diagnose job did not end in {JOB_SECONDS} s; steps {harness.steps(harness.job(JobKind.DIAGNOSE, HELLO).id)}")


def check_summary(harness) -> dict:
    """The output of the check on a new pull request that changes a file of zarr-python's `zarr/core` area."""
    def checks() -> list:
        return [j for j in harness.store().jobs(repo=HELLO) if j.kind is JobKind.CHECK]
    harness.github.pull_request_files[(HELLO, 2)] = ["src/zarr/core/array.py"]
    harness.deliver("pull_request", fixture("pull_request.opened"))
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if checks() and checks()[-1].state is JobState.SUCCEEDED:
            return harness.github.check_runs[checks()[-1].data["check_run_id"]]["output"]
        time.sleep(0.2)
    raise AssertionError("the Check job did not succeed")


@needs_zarr_run
def test_a_gap_fix_is_planned_at_3_rounds_piloted_proved_on_the_gate_and_opened_as_a_pull_request_that_says_so(real):
    # The fix arm's cells cost what the baseline's do, so that the replayed proof can end Accepted.
    job = diagnose(real, REAL_ENGINE_FIX_COSTS_AS_BASELINE="1")
    steps = real.steps(job.id)
    assert job.state is JobState.SUCCEEDED, (job.detail, steps)
    # Decision 177 reaches the server's plan: 3 rounds whatever their power, then the pilot and the proof.
    assert job.data["proof_plan"]["rounds"] == 3 and job.data["proof"] == {**job.data["proof"], "decision": "Run", "rounds": 3}
    assert [s for s in steps if s[0] in ("PlanProof", "PilotRoom", "Pilot", "JudgePilot", "Prove")] == [
        ("PlanProof", 1, "Succeeded"), ("PilotRoom", 1, "Succeeded"), ("Pilot", 1, "Succeeded"), ("JudgePilot", 1, "Succeeded"),
        ("Prove", 1, "Succeeded")]
    plan_detail = next(s["detail"] for s in real.store().steps(job.id) if s["name"] == "PlanProof")
    assert plan_detail.startswith("3 rounds, power ")
    assert job.data["fix"]["made_by"] == "gap" and job.data["verdict"] == "Accepted"

    [pull] = real.github.pulls
    body, table = pull["body"], rows(pull["body"])
    print(f"---- pull request: {pull['title']}\n{body}")
    # Named for what it is: the rules `gap` found, each with its counts, never "No cause named" or the hidden tests.
    assert pull["title"] == "Add the 5 rules coding agents miss in this repo"
    for forbidden in ("No cause named", "with the tests of each one hidden", "Fix 0 causes", "Held-out tasks passed"):
        assert forbidden not in body
    assert "| Rule | What it is | Human changes that follow it | Agent attempts that follow it | Tasks where the agent's miss repeats |" in table
    assert "| <code>release-note</code> | A check of the merge gate | 36 of 37 | 96 of 108 | 4 |" in table
    assert "| <code>test-function</code> | A habit no check enforces | 35 of 37 | 96 of 111 | 5 |" in table
    assert "| Held-out tasks whose every attempt passed the merge gate | 15 of 25 |" in " ".join(table)
    assert "the merge gate" in body and "the hidden tests were not judged" in body

    summary = check_summary(real)["summary"]
    print(f"---- check\n{summary}")
    assert "tasks passed" not in summary and "completed" not in summary
    assert "| Area | Files changed | Held-out merge-gate pass rate before the fix | Held-out merge-gate pass rate after the fix |" \
           in rows(summary)
    assert "merge gate" in summary and "not whether they are correct" in summary
    assert "Review rule" not in summary and "merge on its own" not in summary


@needs_madhacks_run
def test_a_madhacks_pull_request_gets_the_two_setups_of_the_stored_run_and_merging_without_review_locked(real):
    """What happens live when the app is installed on MadHacks and a teammate opens a pull request, as on a Linux VM: no
    budget, the engine's own MadHacks config, the committed setups file, and the stored run behind it."""
    repos = real.engine_dir / "repos"
    shutil.copy(ENGINE / "repos" / "Arunjay4213__MadHacks.toml", repos)
    stored = real.runs / "Arunjay4213__MadHacks" / "v1"
    stored.mkdir(parents=True)
    shutil.copy(MADHACKS_RUN / "run.json", stored)
    shutil.copytree(MADHACKS_RUN / "tasks", stored / "tasks")
    real.env["BLAMINGO_SETUPS_DIR"] = str(SERVER_DIR / "setups")
    real.start()

    installed = fixture("installation.created")
    installed["repositories"] = [{**installed["repositories"][0], "name": "MadHacks", "full_name": MADHACKS}]
    real.deliver("installation", installed)
    # MadHacks has no CI workflow at any base commit, so its config has no merge gate (decision 122), and the job ends
    # before any engine command.
    diagnosed = real.wait_for_state(JobKind.DIAGNOSE, MADHACKS, JobState.NO_MERGE_GATE)
    assert real.steps(diagnosed.id) == []

    opened = fixture("pull_request.opened")
    opened["repository"]["full_name"] = MADHACKS
    real.github.pull_request_files[(MADHACKS, 2)] = ["engine/reader.py", "engine/tests/test_reader.py", "web/src/App.tsx"]
    real.deliver("pull_request", opened)
    deadline = time.monotonic() + CHECK_SECONDS
    while (check := real.job(JobKind.CHECK, MADHACKS)) is None or check.state in (JobState.QUEUED, JobState.RUNNING):
        assert time.monotonic() < deadline, "the Check job did not end"
        time.sleep(0.2)
    assert real.steps(check.id) == [("CreateCheckRun", 1, "Succeeded"), ("ListChangedFiles", 1, "Succeeded"),
                                    ("CompareSetups", 1, "Succeeded"), ("CompleteCheckRun", 1, "Succeeded")], check.detail
    output = real.github.check_runs[check.data["check_run_id"]]["output"]
    summary, table = output["summary"], rows(output["summary"])
    print(f"---- check: {output['title']}\n{summary}")
    assert output["title"] == "2 agent setups compared on 24 past pull requests"
    # The figures of experiments/madhacks-agents-md-2026-11/README.md, "Main comparison: result", from the stored run.
    assert ("| Without the repo's AGENTS.md and CLAUDE.md <code>no-agent-files</code> | claude-opus-5-5 at medium effort, "
            "Claude Code 2.1.326 | 17 of 24 | $0.3031 |") in table
    assert ("| With the repo's AGENTS.md and CLAUDE.md <code>as-is</code> | claude-opus-5-5 at medium effort, "
            "Claude Code 2.1.326 | 18 of 24 | $0.3103 |") in table
    text = html.unescape(summary)
    assert "<code>as-is</code> against <code>no-agent-files</code>: 1 more attempt passed (permutation test over the tasks, p = 1.0000)." in text
    assert "These runs do not show that either setup passes the team's tests more often." in text
    assert "The cost per attempt was higher with <code>as-is</code> on 16 tasks and lower on 8." in text
    assert "the labels <code>no-agent-files</code> and <code>as-is</code>" in text
    assert "<code>experiments/madhacks-agents-md-2026-11/README.md</code>" in text
    # This change itself is not judged, and nothing is shown as a level without what it is compared with.
    assert "## This change\nNot judged." in summary
    assert "| Area | Files changed |" in table and "| <code>engine</code> | 1 |" in table and "| <code>web/src</code> | 1 |" in table
    assert f"Blamingo could not measure this repo, so no area has a pass rate.\n{diagnosed.detail}\n" in summary
    assert "## Merging without a person's review\nLocked." in summary
    assert "Review rule" not in summary and "merge on its own" not in summary
