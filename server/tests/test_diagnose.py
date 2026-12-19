"""End-to-end tests of the Diagnose job: the real server process, the fake GitHub API and the stub engine.

Each test lists, where it uses a stub outcome of an engine command, the outcomes the real engine has for that command
(`engine/README.md`), so the stub is never kinder than the engine. The table is in `server/README.md`, Verify.
"""

import json
import re
import signal
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fake_github import BASE_COMMIT, BASE_TREE
from test_server import (FIX_BASE, FIX_FILES, FIX_PATCH, HELLO, SERVER_DIR, fixture, result_without_after_values, rows,
                         updated_at, wait_for)

from blamingo_server import engine as engine_module
from blamingo_server.engine import variant_name
from blamingo_server.states import JobKind, JobState

ENGINE = SERVER_DIR.parent / "engine" / "src" / "blamingo_engine"
# The stub's spend: 60 working-set attempts (20 tasks, 3 rounds), one of unknown cost counted at its $0.05 limit and 59
# at $0.01, $0.64; a pilot of 24 attempts at $0.025, $0.60; a proof of 120 attempts at $0.005, $0.60; a held-out run of
# 40 at $0.015, $0.60; a cluster command $0.65. The shares of a $10 budget: working set $4.00, cluster $4.40, fix $4.50.


def diagnose(harness, state: JobState, budget: str = "10", **script):
    """Installs the app on a repo with a budget and waits for its Diagnose job to end in `state`."""
    harness.script(**script)
    harness.start(budget=budget)
    harness.deliver("installation", fixture("installation.created"))
    job = harness.wait_for_state(JobKind.DIAGNOSE, HELLO, state)
    return job, harness.runs / "Codertocat__Hello-World" / f"job-{job.id}-try-1"


def variant(job) -> str:
    return variant_name(HELLO, f"job-{job.id}-try-1")


def check_summary(harness) -> str:
    """The summary of the check on a new pull request of the repo."""
    def checks() -> list:
        return [j for j in harness.store().jobs(repo=HELLO) if j.kind is JobKind.CHECK]
    before = len(checks())
    harness.github.pull_request_files[(HELLO, 2)] = ["src/payments/ledger/post.py"]
    harness.deliver("pull_request", updated_at(fixture("pull_request.opened"), before))
    check_job = wait_for(lambda: len(checks()) > before and checks()[-1].state is JobState.SUCCEEDED and checks()[-1], "the check job")
    return harness.github.check_runs[check_job.data["check_run_id"]]["output"]["summary"]


def test_a_counted_gate_gap_is_piloted_proved_on_the_gate_and_opened_as_a_pull_request(harness):
    # One fix file is the same at the head as where the fix was made, and the other exists at neither.
    harness.github.blobs = {(BASE_COMMIT, "AGENTS.md"): "a1", (FIX_BASE, "AGENTS.md"): "a1"}
    job, run_dir = diagnose(harness, JobState.SUCCEEDED)
    name = variant(job)
    assert harness.steps(job.id)[3:] == [
        ("RunWorkingSet", 1, "Succeeded"), ("Report", 1, "Succeeded"), ("Gate", 1, "Succeeded"), ("Gap", 1, "Succeeded"),
        ("PlanProof", 1, "Succeeded"), ("PilotRoom", 1, "Succeeded"), ("Pilot", 1, "Succeeded"), ("JudgePilot", 1, "Succeeded"),
        ("Prove", 1, "Succeeded"), ("Result", 1, "Succeeded"), ("CompareFixWithHead", 1, "Succeeded"), ("OpenFixPullRequest", 1, "Succeeded")]
    assert [e["transition"] for e in harness.store().events(job.id)] == ["start", "succeed"]
    logs = harness.state / "logs" / f"job-{job.id}"
    pilot_tasks = job.data["pilot"]["tasks"]
    r = str(run_dir)
    # What the experiments run (decisions 167, 176 and 178): a working-set baseline of 3 rounds, the gate on it, gap, the
    # plan of a proof on the merge gate, the pilot's room, a pilot, and the proof with gap's variant on the gate.
    assert [c["args"] for c in harness.engine_calls()[3:]] == [
        ["run-set", "--run", r, "--set", "working", "--arm", "baseline,ContainerShell", "--attempts", "3", "--max-cost", "4.00"],
        ["report", "--run", r, "--json"],
        ["gate", "--run", r, "--label", "baseline"],
        ["gap", "--run", r, "--label", "baseline", "--variant", name, "--json", str(logs / "Gap-1.json")],
        ["prove", "--run", r, "--plan", "--baseline", "baseline", "--outcome", "Gate", "--fix-variant", name, "--json"],
        ["pilot-room", "--run", r, "--baseline", "baseline", "--tasks-file", str(logs / "pilot-tasks.txt"), "--rounds", "2",
         "--outcome", "Gate", "--json"],
        ["run-set", "--run", r, "--tasks", ",".join(pilot_tasks), "--arm", "pilot-none,ContainerShell",
         "--arm", f"pilot-fix={name},ContainerShell", "--attempts", "2", "--max-cost", "9.36"],
        ["compare", "--run", r, "--arm", "pilot-none", "--arm", "pilot-fix", "--outcome", "Gate", "--json"],
        ["prove", "--run", r, "--attempts", "3", "--max-cost", "8.76", "--shell", "ContainerShell", "--outcome", "Gate", "--fix-variant", name],
        ["result", "--run", r]]
    assert job.data["gap"]["result"] == "Written" and job.data["fix"] == {"variant": name, "outcome": "Gate", "made_by": "gap"}
    plan = job.data["proof_plan"]
    # A proof runs 3 rounds, capped by cost, with its power beside it (decision 177).
    assert plan == {"outcome": "Gate", "tasks": 20, "held_out_tasks": 20, "min_power": 0.8, "cost_usd_mean": 0.02,
                    "rounds": 3, "power": 0.85, "attempts_to_run": 120, "expected_cost_usd": pytest.approx(2.4),
                    "attempt_limit_usd": 0.05, "does_not_apply_at": []}
    # Spent $0.64; the proof's 120 attempts and the pilot's 24 at $0.02 are $2.88, $3.60 with the margin; with the
    # $0.05 one attempt may cost the job needs $4.29.
    assert job.data["proof"] == {"decision": "Run", "rounds": 3, "budget_needed_usd": 4.29}
    # Six working-set tasks at random, the job's id the seed, and a pass margin of half the room of 3, rounded up.
    assert len(pilot_tasks) == 6 and set(pilot_tasks) <= {f"working-{n}" for n in range(20)}
    assert (logs / "pilot-tasks.txt").read_text().splitlines()[1:] == pilot_tasks
    assert {k: job.data["pilot"][k] for k in ("seed", "rounds", "room", "margin", "passed_without", "passed_with", "gain", "decision")} == {
        "seed": job.id, "rounds": 2, "room": 3, "margin": 2, "passed_without": 7, "passed_with": 11, "gain": 4, "decision": "Passed"}
    assert (logs / "PlanProof-1.log").read_text() == "Installed 1 package in 2ms\n"
    assert job.data["agent_settings"] == {"model": "claude-opus-5-5", "effort": "medium", "claude_code_version": "2.1.326",
                                          "provider": "AnthropicApi", "max_turns": 30, "max_budget_usd": 1.0, "timeout_seconds": 1200}

    (tree,), (commit_sha,) = harness.github.trees.values(), harness.github.commits
    assert tree == {"base_tree": BASE_TREE, "tree": [{"path": f["path"], "mode": "100644", "type": "blob", "content": f["content"]} for f in FIX_FILES]}
    assert harness.github.refs == {f"refs/heads/blamingo/fix-job-{job.id}": commit_sha}
    (pull,) = harness.github.pulls
    assert (pull["repo"], pull["title"], pull["head"], pull["base"]) == (
        HELLO, "Add the 2 rules coding agents miss in this repo", f"blamingo/fix-job-{job.id}", "master")
    # A fix of `gap` names its rules and is proved on the merge gate, so the pull request says both (audit part 3, item A).
    assert "| <code>lint</code> | A check of the merge gate | 20 of 20 | 51 of 60 | 3 |" in rows(pull["body"])
    assert "| <code>test-function</code> | A habit no check enforces | 19 of 20 | 50 of 60 | 2 |" in rows(pull["body"])
    assert "| Held-out tasks whose every attempt passed the merge gate | 3 of 8 | 7 of 8 |" in rows(pull["body"])
    assert "No cause named" not in pull["body"] and "with the tests of each one hidden" not in pull["body"]
    assert (job.data["verdict"], job.data["power"], job.detail) == ("Accepted", 0.85, f"fix pull request https://github.com/{HELLO}/pull/1")
    assert job.data["result_file"]["set"] == "HeldOut"
    summary = check_summary(harness)
    assert ("The proof of Blamingo's fix on the held-out tasks, judged on the merge gate: Accepted (PassRateHigherCostNotHigher), "
            "power 0.85.\n" in summary)
    assert rows(summary)[0] == "| Area | Files changed | Held-out merge-gate pass rate before the fix | Held-out merge-gate pass rate after the fix |"
    assert "The hidden tests were not judged." in summary
    assert "## Merging without a person's review\nLocked." in summary and "merge on its own" not in summary


def test_a_config_without_a_merge_gate_ends_before_any_engine_command(harness):
    (Path(harness.env["BLAMINGO_ENGINE_DIR"]) / "repos" / "Codertocat__Hello-World.toml").write_text('name = "no gate"\n')
    job, _ = diagnose(harness, JobState.NO_MERGE_GATE)
    assert job.detail.startswith(f"No merge gate is configured for `{HELLO}`: the engine's config for it has no `[[gate]]` check")
    assert job.detail.endswith("No agent was run.")
    assert harness.steps(job.id) == [] and harness.engine_calls() == []
    assert f"Blamingo could not measure this repo, so no area has a pass rate.\n{job.detail}\n" in check_summary(harness)


@pytest.mark.parametrize("gap_end", ["NoGateGap", "BestCaseNotAccepted", "DidNotApplyAtEveryBase"])
def test_a_gap_with_no_patch_falls_back_to_cluster_and_fix_and_with_no_fix_measures_the_held_out_set(harness, gap_end):
    job, run_dir = diagnose(harness, JobState.MEASURED_NO_FIX, gap_end=gap_end, fix_ends=["NoFix(NoCountedCause)"],
                            result=result_without_after_values())
    assert job.detail == (f"gap ended {gap_end}; NoFix(NoCountedCause): stub detail of NoFix(NoCountedCause); "
                          "the held-out set was measured without a fix")
    assert harness.steps(job.id)[3:] == [
        ("RunWorkingSet", 1, "Succeeded"), ("Report", 1, "Succeeded"), ("Gate", 1, "Succeeded"), ("Gap", 1, "Succeeded"),
        ("Cluster", 1, "Succeeded"), ("Fix", 1, "Succeeded"), ("RunHeldOutBaseline", 1, "Succeeded"), ("Result", 1, "Succeeded")]
    r = str(run_dir)
    # Of the $10: cluster may bring the spend to $4.40 and gets it less the working set's $0.64; fix to $4.50 less
    # $1.29; the held-out run gets all that is left.
    assert [c["args"] for c in harness.engine_calls()[7:]] == [
        ["cluster", "--run", r, "--max-cost", "3.76"], ["fix", "--run", r, "--max-cost", "3.21"],
        ["run-set", "--run", r, "--set", "heldout", "--arm", "heldout-none,ContainerShell", "--attempts", "2", "--max-cost", "8.71"],
        ["result", "--run", r, "--heldout-label", "heldout-none"]]
    assert (harness.github.pulls, harness.github.refs) == ([], {})
    summary = check_summary(harness)
    assert "on its held-out tasks in one setup only and proved no fix there" in summary
    assert "| <code>payments/ledger</code> | 1 |" in rows(summary) and "28%" not in summary


def test_a_fix_of_the_model_path_is_stored_as_a_variant_and_proved_on_the_hidden_tests(harness):
    job, run_dir = diagnose(harness, JobState.SUCCEEDED, gap_end="NoGateGap")
    name = variant(job)
    assert job.data["fix"] == {"variant": name, "outcome": "Tests", "made_by": "fix"}
    # `run-set` runs only named variants, so the pilot can run fix.patch only as one.
    assert (Path(harness.env["BLAMINGO_ENGINE_DIR"]) / "variants" / f"{name}.patch").read_text() == FIX_PATCH
    proving = [c["args"] for c in harness.engine_calls() if c["args"][0] in ("prove", "compare", "pilot-room")]
    assert all(args[args.index("--outcome") + 1] == "Tests" for args in proving)
    assert proving[-1][-2:] == ["--fix-variant", name]


@pytest.mark.parametrize(("script", "budget", "state", "steps", "caps", "last_step_detail"), [
    ({"cluster_ends": ["StoppedByModelErrors", "Completed"], "fix_ends": ["Stopped(LinesRejected)", "Written"]}, "10", JobState.SUCCEEDED,
     [("Cluster", 1, "Incomplete"), ("Cluster", 2, "Succeeded"), ("Fix", 1, "Incomplete"), ("Fix", 2, "Succeeded")],
     {"cluster": ["3.76", "3.11"], "fix": ["2.56", "2.51"]}, f"https://github.com/{HELLO}/pull/1"),
    ({"cluster_ends": ["StoppedByModelErrors"] * 3}, "10", JobState.FAILED,
     [("Cluster", 1, "Incomplete"), ("Cluster", 2, "Incomplete"), ("Cluster", 3, "Failed")],
     {"cluster": ["3.76", "3.11", "2.46"], "fix": []}, "the command did not complete in 3 tries; the last ended StoppedByModelErrors, log "),
    ({"fix_ends": ["Stopped(Budget)"]}, "10", JobState.FAILED, [("Cluster", 1, "Succeeded"), ("Fix", 1, "Failed")],
     {"cluster": ["3.76"], "fix": ["3.21"]}, "the command ended Stopped(Budget), so the job's budget does not cover Fix; log "),
    ({"fix_ends": ["Stopped(ModelError)", "Written"]}, "10", JobState.SUCCEEDED, [("Cluster", 1, "Succeeded"), ("Fix", 1, "Incomplete"), ("Fix", 2, "Succeeded")],
     {"cluster": ["3.76"], "fix": ["3.21", "3.16"]}, f"https://github.com/{HELLO}/pull/1"),
    ({"fix_ends": ["Stopped(StoppedByUser)", "Written"]}, "10", JobState.SUCCEEDED, [("Cluster", 1, "Succeeded"), ("Fix", 1, "Incomplete"), ("Fix", 2, "Succeeded")],
     {"cluster": ["3.76"], "fix": ["3.21", "3.16"]}, f"https://github.com/{HELLO}/pull/1"),
    ({"cluster_ends": ["StoppedByBudget"]}, "10", JobState.FAILED, [("Cluster", 1, "Failed")],
     {"cluster": ["3.76"], "fix": []}, "the command ended StoppedByBudget, so the job's budget does not cover Cluster; log "),
    # The working-set run counted $0.64, which is above the $0.352 that Cluster may bring the spend of a $0.80 job to.
    ({}, "0.8", JobState.FAILED, [("Cluster", 1, "Failed")], {"cluster": [], "fix": []},
     "no budget left for Cluster: the job has spent $0.64, and Cluster may bring that up to $0.35 of the job's $0.80"),
])
def test_cluster_and_fix_are_repeated_when_stopped_and_every_spend_counts_against_the_budget(
        harness, script, budget, state, steps, caps, last_step_detail):
    """The real ends of `cluster`: Completed (0); StoppedByBudget, StoppedByRateLimits, StoppedByLimit, StoppedByModelErrors
    (2); a refusal (1). Of `fix`: Written (0); NoFix (3); Stopped(Budget), Stopped(ModelError), Stopped(LinesRejected),
    Stopped(StoppedByUser) (2); a refusal (1). StoppedByRateLimits and the exits without a record are in the tests below."""
    job, _ = diagnose(harness, state, budget=budget, gap_end="NoGateGap", **script)
    assert harness.steps(job.id)[7:7 + len(steps)] == steps
    # Each command gets its step's limit less everything the commands before it recorded, a stopped try included:
    # $0.64 for the working-set run, $0.65 per cluster command, $0.05 per fix command that called the model.
    assert {command: harness.caps(command) for command in caps} == caps
    failed_or_last = next((s for s in harness.store().steps(job.id) if s["state"] == "Failed"), harness.store().steps(job.id)[-1])
    assert failed_or_last["detail"].startswith(last_step_detail)


def test_the_check_shows_only_the_result_file_the_repos_own_job_wrote(harness):
    # A result file written by hand beside the run directories, as `result` writes one for any run of the repo.
    hand = harness.runs / "Codertocat__Hello-World" / "result.json"
    hand.parent.mkdir(parents=True)
    hand.write_text(json.dumps(result_without_after_values()))
    harness.start()
    assert "Blamingo has not measured this repo yet, so no area has a pass rate." in check_summary(harness)
    harness.stop()

    job, run_dir = diagnose(harness, JobState.SUCCEEDED)
    summary = check_summary(harness)
    assert rows(summary)[0] == "| Area | Files changed | Held-out merge-gate pass rate before the fix | Held-out merge-gate pass rate after the fix |"
    assert rows(summary)[1] == "| <code>payments/ledger</code> | 1 | 28% (2 of 7) | 85% (6 of 7) |"

    # The run's file written again by hand, after the job: it is not the file the job wrote, so it is not shown.
    (run_dir / "result.json").write_text(json.dumps(result_without_after_values()))
    summary = check_summary(harness)
    assert f"The result file that Blamingo's job {job.id} wrote for this repo was changed or removed since" in summary
    assert rows(summary)[:2] == ["| Area | Files changed |", "| <code>payments/ledger</code> | 1 |"]


def test_a_proof_that_does_not_fit_the_budget_is_not_started_and_the_check_shows_the_working_set_as_such(harness):
    harness.github.blobs = {(BASE_COMMIT, "AGENTS.md"): "a1", (FIX_BASE, "AGENTS.md"): "a1"}
    job, run_dir = diagnose(harness, JobState.WAITING_FOR_LARGER_BUDGET, budget="4", result=result_without_after_values())
    name = variant(job)
    assert harness.steps(job.id)[7:] == [("PlanProof", 1, "Succeeded"), ("PilotRoom", 1, "Succeeded"), ("BaselineResult", 1, "Succeeded")]
    assert job.detail == (
        "The pilot and the proof of the fix were not started, because their planned cost does not fit the job's budget. "
        "From the working-set baseline, the proof runs 3 rounds per arm on the 20 held-out tasks, with a power of 0.85. "
        "Its 120 attempts and the pilot's 24 are expected to cost $2.88 at the baseline's mean cost per attempt, and $3.60 "
        "with the margin of 25%. The engine starts an attempt only while its cap covers the $0.05 one attempt may cost. The "
        "job has spent $0.64, and its budget is $4.00. With "
        f"BLAMINGO_DIAGNOSE_MAX_COST_USD at $4.29 or more, `blamingo-server resume {job.id}` or a server start goes on with the "
        f"pilot. The fix is kept as the variant {name}.")
    assert harness.engine_calls()[-1]["args"] == ["result", "--run", str(run_dir), "--trust-map-set", "WorkingSet"]
    assert not any(c["args"][0] == "run-set" and "--tasks" in c["args"] for c in harness.engine_calls())

    # One setup on the working set and no fix proved: the check names it and shows no rate, which would be a level.
    summary = check_summary(harness)
    assert "on its working-set tasks in one setup only and proved no fix there, so this check shows no pass rate" in summary
    assert "| <code>payments/ledger</code> | 1 |" in rows(summary) and "28%" not in summary

    not_yet = harness.cli("resume", str(job.id))
    assert (not_yet.returncode, not_yet.stderr) == (1, (
        f"job {job.id} stays WaitingForLargerBudget: the pilot and the proof of the fix need BLAMINGO_DIAGNOSE_MAX_COST_USD at "
        "$4.29 or more, and it is $4.00\n"))
    harness.stop()
    harness.start(budget="4.28")
    assert harness.job(JobKind.DIAGNOSE, HELLO).state is JobState.WAITING_FOR_LARGER_BUDGET

    harness.script()
    harness.stop()
    calls_before = len(harness.engine_calls())
    harness.start(budget="4.29")
    job = harness.wait_for_state(JobKind.DIAGNOSE, HELLO, JobState.SUCCEEDED)
    assert [c["args"][0] for c in harness.engine_calls()[calls_before:]] == ["run-set", "compare", "prove", "result"]
    assert harness.caps("run-set")[-1] == "3.65" and harness.caps("prove") == ["3.05"]
    assert harness.steps(job.id)[9:] == [("BaselineResult", 1, "Succeeded"), ("Pilot", 1, "Succeeded"), ("JudgePilot", 1, "Succeeded"),
                                         ("Prove", 1, "Succeeded"), ("Result", 1, "Succeeded"), ("CompareFixWithHead", 1, "Succeeded"),
                                         ("OpenFixPullRequest", 1, "Succeeded")]
    assert job.data["result_file"]["set"] == "HeldOut"


def test_a_proof_with_too_little_power_to_rule_out_a_gain_still_runs_and_the_check_shows_its_power(harness):
    """Arunjay, 2026-11-19 (decision 177): a proof runs 3 rounds whatever its power, since it can still accept a fix.
    Before, a plan below a power of 0.8 ended the job ProofCannotConclude with no pilot and no proof."""
    job, _ = diagnose(harness, JobState.FIX_INCONCLUSIVE, plan={"power": 0.16, "cost_usd_mean": 0.02}, power=0.16,
                      verdict="Inconclusive", reason="TooLittlePowerToRuleOutAGain", result=result_without_after_values())
    plan_step = next(s for s in harness.store().steps(job.id) if s["name"] == "PlanProof")
    assert plan_step["detail"].startswith("3 rounds, power 0.16, below 0.8: the proof can accept the fix, and cannot say that "
                                          "it has no gain; 120 attempts to run, expected $2.40; plan ")
    assert harness.caps("prove") == ["8.76"] and harness.steps(job.id)[-2:] == [("Prove", 1, "Succeeded"), ("Result", 1, "Succeeded")]
    assert job.detail == "Inconclusive (TooLittlePowerToRuleOutAGain), power 0.16: stub explanation of TooLittlePowerToRuleOutAGain"
    assert ("The proof of Blamingo's fix on the held-out tasks, judged on the merge gate: Inconclusive "
            "(TooLittlePowerToRuleOutAGain), power 0.16.\n" in check_summary(harness))


def test_a_proof_whose_held_out_set_would_have_too_few_matched_tasks_is_not_started(harness):
    # 21 held-out tasks pass the count after Split. The baseline has a gate result on 18 of its 20 working-set tasks, so
    # the held-out set gives about 18.9 tasks with a result, and `prove` needs 20 (audit part 3, item 7).
    job, _ = diagnose(harness, JobState.TOO_FEW_TASKS, split={"working": 20, "held_out": 21},
                      plan={"power": 0.85, "cost_usd_mean": 0.02, "tasks_without_result": 2}, result=result_without_after_values())
    assert job.detail == (
        "The fix was not proved. A proof is judged only on held-out tasks with a Gate result in both arms, and needs 20 of "
        "them. The working-set baseline has a Gate result on 18 of its 20 tasks; at that share the 21 held-out tasks give "
        "about 18.9, so the proof would end Inconclusive(TooFewTasks). No pilot or proof attempt was started.")
    assert [c["args"][0] for c in harness.engine_calls()][-2:] == ["prove", "result"] and harness.caps("prove") == []


def test_a_pilot_whose_baseline_leaves_no_room_is_not_run(harness):
    """`pilot-room` exits 0 with the room, or 1 on a refusal; the server gives no `--margin`, so never 3."""
    job, _ = diagnose(harness, JobState.PILOT_HAS_NO_ROOM, pilot_room=0, result=result_without_after_values())
    assert job.detail.startswith(f"The fix was not tried. A pilot of 6 working-set tasks drawn at random (seed {job.id}) in 2 rounds "
                                 "leaves room for no gain on the Gate outcome")
    assert not any("--tasks" in c["args"] or c["args"][0] == "compare" for c in harness.engine_calls()) and harness.caps("prove") == []
    assert harness.steps(job.id)[-2:] == [("PilotRoom", 1, "Succeeded"), ("BaselineResult", 1, "Succeeded")]


def test_a_pilot_that_does_not_meet_its_condition_stops_the_job_before_the_proof(harness):
    job, _ = diagnose(harness, JobState.PILOT_FAILED, pilot={"without": 10, "with": 11}, result=result_without_after_values())
    # The room of 3 asked for a gain of 2, fixed before the pilot ran; it gained 1.
    assert ("passed 11 of 12 matched attempts with the fix against 10 without it, a gain of 1, and the pass condition fixed "
            "before the pilot asked for 2 (the baseline left room for 3). No held-out attempt was started.") in job.detail
    assert harness.caps("prove") == [] and harness.steps(job.id)[-3:] == [
        ("Pilot", 1, "Succeeded"), ("JudgePilot", 1, "Succeeded"), ("BaselineResult", 1, "Succeeded")]


def test_a_baseline_without_a_measured_cost_fails_the_plan_before_any_attempt(harness):
    job, _ = diagnose(harness, JobState.FAILED, plan={"power": 0.85, "cost_usd_mean": None})
    failed = harness.store().steps(job.id)[-1]
    assert (failed["name"], failed["state"]) == ("PlanProof", "Failed")
    assert failed["detail"].startswith("no attempt of baseline has a measured cost, so the cost of a proof cannot be planned; plan ")


def test_a_fix_that_does_not_apply_at_every_held_out_base_fails_the_plan(harness):
    job, _ = diagnose(harness, JobState.FAILED, plan={"power": 0.85, "cost_usd_mean": 0.02, "does_not_apply_at": ["abc123"]})
    assert harness.store().steps(job.id)[-1]["detail"].startswith(f"the fix {variant(job)} does not apply at 1 held-out base commits (abc123)")


@pytest.mark.parametrize(("prove_runs", "state", "steps", "caps", "last_step_detail"), [
    (["StoppedByErrors", "StoppedByUser", "Completed"], JobState.FIX_INCONCLUSIVE,
     [("Prove", 1, "Incomplete"), ("Prove", 2, "Incomplete"), ("Prove", 3, "Succeeded"), ("Result", 1, "Succeeded")],
     ["8.76", "8.16", "7.56"], "result file "),
    (["StoppedByErrors"] * 3, JobState.FAILED,
     [("Prove", 1, "Incomplete"), ("Prove", 2, "Incomplete"), ("Prove", 3, "Failed")],
     ["8.76", "8.16", "7.56"], "the command did not complete in 3 tries; the last ended StoppedByErrors, log "),
    (["StoppedByBudget"], JobState.FAILED, [("Prove", 1, "Failed")],
     ["8.76"], "the command ended StoppedByBudget, so the job's budget does not cover Prove; log "),
    (["StoppedByAuth"], JobState.FAILED, [("Prove", 1, "Failed")],
     ["8.76"], "the command ended StoppedByAuth: a session was not paid with the provider's key, and no repeat mends that"),
])
def test_a_prove_run_that_did_not_complete_is_repeated_a_bounded_number_of_times(harness, prove_runs, state, steps, caps, last_step_detail):
    """The real ends of `prove`: a verdict (0); a run that ended StoppedByBudget, StoppedByUser, StoppedByErrors,
    StoppedByUsageLimit or StoppedByRateLimits (2); StoppedByAuth (1, no verdict); a refusal (1)."""
    job, _ = diagnose(harness, state, prove_runs=prove_runs, verdict="Inconclusive", reason="TooFewTasks")
    assert harness.steps(job.id)[11:] == steps
    # Each try may spend only what the tries before it left, $0.60 a try, and each runs the planned 3 rounds.
    assert harness.caps("prove") == caps
    assert all(c["args"][3:5] == ["--attempts", "3"] for c in harness.engine_calls() if c["args"][0] == "prove" and "--plan" not in c["args"])
    assert harness.store().steps(job.id)[-1]["detail"].startswith(last_step_detail)


@pytest.mark.parametrize(("script", "state", "step", "command", "caps"), [
    ({"prove_runs": ["StoppedByUsageLimit", "Completed"]}, JobState.WAITING_FOR_USAGE_LIMIT, "Prove", "prove", ["8.76", "8.16"]),
    ({"working_runs": ["StoppedByRateLimits", "Completed"]}, JobState.WAITING_FOR_RATE_LIMITS, "RunWorkingSet", "run-set", ["4.00", "3.36"]),
    ({"gap_end": "NoGateGap", "cluster_ends": ["StoppedByRateLimits", "Completed"]}, JobState.WAITING_FOR_RATE_LIMITS, "Cluster", "cluster", ["3.76", "3.11"]),
])
def test_a_command_stopped_at_a_limit_of_the_key_is_run_again_only_when_the_job_is_resumed(harness, script, state, step, command, caps):
    job, _ = diagnose(harness, state, **script)
    assert harness.steps(job.id)[-1] == (step, 1, "StoppedByLimit")
    assert job.detail.startswith(f"{step} stopped at a limit of the provider's key: the command ended ")
    harness.stop()
    harness.start()
    assert harness.job(JobKind.DIAGNOSE, HELLO).state is state
    assert harness.caps(command) == caps[:1]
    if state is JobState.WAITING_FOR_RATE_LIMITS:
        resumed = harness.cli("resume", str(job.id))
        assert (resumed.returncode, resumed.stdout) == (0, f"job {job.id} is Queued again; it was {state}\n")
    else:
        harness.stop()
        waited = (datetime.now(UTC) - timedelta(hours=5, minutes=1)).isoformat(timespec="seconds")
        with sqlite3.connect(harness.state / "server.sqlite3") as db:
            db.execute("UPDATE jobs SET changed_at = ? WHERE id = ?", (waited, job.id))
        harness.start()
    job = harness.wait_for_state(JobKind.DIAGNOSE, HELLO, JobState.SUCCEEDED)
    assert (step, 2, "Succeeded") in harness.steps(job.id)
    assert harness.caps(command)[:2] == caps


@pytest.mark.parametrize(("changes", "changed"), [
    ({"model": "claude-sonnet-5-5"}, "the model from claude-opus-5-5 to claude-sonnet-5-5"),
    ({"claude_code_version": "2.1.400"}, "the claude code version from 2.1.326 to 2.1.400"),
    ({"provider": "Foundry"}, "the provider from AnthropicApi to Foundry"),
    # The limits of an attempt are settings of a label too (issue #232): the engine refuses a label whose attempts ran
    # with other ones, so the job must end here, not fail its step on the engine's refusal (audit part 3, item D).
    ({"max_turns": 40}, "the turn limit of an attempt from 30 to 40"),
    ({"attempt_timeout_seconds": 1560}, "the time limit of an attempt in seconds from 1200 to 1560"),
])
def test_a_job_resumed_after_the_agent_settings_changed_stops_before_it_pays_more(harness, changes, changed):
    job, _ = diagnose(harness, JobState.WAITING_FOR_RATE_LIMITS, prove_runs=["StoppedByRateLimits", "Completed"])
    harness.stop()
    if "model" in changes:
        harness.agent_config(model=changes["model"])
    if "max_turns" in changes:
        harness.agent_config(max_turns=changes["max_turns"])
    if "attempt_timeout_seconds" in changes:
        config = harness.engine_dir / "repos" / "Codertocat__Hello-World.toml"
        config.write_text(config.read_text().replace("attempt_timeout_seconds = 1200", "attempt_timeout_seconds = 1560"))
    if "claude_code_version" in changes:
        harness.script(prove_runs=["StoppedByRateLimits", "Completed"], claude_code_version=changes["claude_code_version"])
    if "provider" in changes:
        harness.env["BLAMINGO_PROVIDER"] = changes["provider"]
    harness.start(budget="10")
    assert harness.cli("resume", str(job.id)).returncode == 0
    job = harness.wait_for_state(JobKind.DIAGNOSE, HELLO, JobState.SETTINGS_CHANGED)
    assert job.detail == (
        f"The job stopped before its next agent run, because since its first one the engine changed {changed}. The engine "
        "compares arms only when they share these settings, and the attempts this job paid for ran with the old ones. "
        "Installing the app on the repo again starts a new job with the new settings.")
    assert harness.caps("prove") == ["8.76"] and harness.steps(job.id)[-1] == ("Prove", 2, "Failed")


def test_a_run_set_killed_with_the_server_counts_the_attempts_it_saved(harness):
    """The engine saves each attempt in its task file as it starts and ends, and writes its `run_sets` entry only as
    its last act, so a command killed mid-run has spent what its attempts say (audit part 3, item 1)."""
    harness.run_set_hold.touch()
    harness.script(working_runs=["Hold", "Completed"])
    harness.start(budget="10")
    harness.deliver("installation", fixture("installation.created"))
    job = wait_for(lambda: harness.job(JobKind.DIAGNOSE, HELLO), "the job")
    wait_for(lambda: ("RunWorkingSet", 1, "Running") in harness.steps(job.id) and harness.engine_calls()[-1]["args"][0] == "run-set",
             "the working-set run to start")
    run_dir = harness.runs / "Codertocat__Hello-World" / f"job-{job.id}-try-1"
    wait_for(lambda: any(a["status"]["state"] == "Running" for t in (run_dir / "tasks").glob("*.json")
                         for a in json.loads(t.read_text()).get("attempts", [])), "an attempt to be Running")
    harness.stop(signal.SIGKILL)
    harness.run_set_hold.unlink()
    harness.start(budget="10")
    harness.wait_for_state(JobKind.DIAGNOSE, HELLO, JobState.SUCCEEDED)
    # One attempt Graded at $0.01, and one Running with no cost yet, counted at its $0.05 limit.
    assert harness.caps("run-set")[:2] == ["4.00", "3.94"]


def test_validate_stopped_for_disk_waits_and_goes_on_when_resumed(harness):
    """The real ends of `validate`: Completed (0), StoppedByDisk and StoppedByUser (2), NoImageBuilt (3), a refusal and
    StoppedByEngineError (1)."""
    job, _ = diagnose(harness, JobState.WAITING_FOR_DISK, validate_ends=["StoppedByDisk", "Completed"])
    assert harness.steps(job.id) == [("Mine", 1, "Succeeded"), ("Validate", 1, "StoppedByLimit")]
    assert job.detail.startswith("Validate stopped because the disk where Docker keeps its data has less free space than "
                                 "the engine needs to build an image: the command ended StoppedByDisk")
    assert harness.cli("resume", str(job.id)).returncode == 0
    job = harness.wait_for_state(JobKind.DIAGNOSE, HELLO, JobState.SUCCEEDED)
    assert harness.steps(job.id)[2] == ("Validate", 2, "Succeeded")


def test_validate_stopped_by_a_signal_of_its_own_is_run_again(harness):
    """A SIGTERM or SIGHUP the server did not send, as a tmux kill-session: StoppedByUser (2) is a stop, not a failure."""
    job, _ = diagnose(harness, JobState.SUCCEEDED, validate_ends=["StoppedByUser", "Completed"])
    assert harness.steps(job.id)[1:3] == [("Validate", 1, "Incomplete"), ("Validate", 2, "Succeeded")]


@pytest.mark.parametrize(("script", "step"), [
    ({"validate_ends": ["UsageError"]}, "Validate"),
    ({"working_runs": ["UsageError"]}, "RunWorkingSet"),
    ({"gap_end": "NoGateGap", "cluster_ends": ["UsageError"]}, "Cluster"),
    ({"gap_end": "NoGateGap", "cluster_ends": ["StoppedByModelErrors", "UsageError"]}, "Cluster"),
    ({"gap_end": "NoGateGap", "fix_ends": ["UsageError"]}, "Fix"),
    ({"pilot_runs": ["UsageError"]}, "Pilot"),
    ({"prove_runs": ["UsageError"]}, "Prove"),
])
def test_exit_code_2_without_an_end_the_command_recorded_is_an_error_and_not_a_stop(harness, script, step):
    """`uv run` and the engine's argument parser exit with 2 too. An end left by an earlier command, as cluster.json
    after a stopped `cluster`, is not this command's (audit part 3, item 8)."""
    job, _ = diagnose(harness, JobState.FAILED, **script)
    failed = harness.store().steps(job.id)[-1]
    assert (failed["name"], failed["state"]) == (step, "Failed")
    assert failed["detail"].startswith("the command recorded no end of its own, so it did not stop part way: `uv run` and "
                                       "the engine's argument parser exit with 2 too; exit code 2, log ")
    assert "error: unrecognized arguments" in failed["detail"]


@pytest.mark.parametrize(("script", "step", "detail"), [
    ({"gate_end": "StoppedByImage"}, "Gate", "exit code 2, log "),
    ({"gap_end": "Refused"}, "Gap", "exit code 1, log "),
    ({"working_runs": ["StoppedByAuth"]}, "RunWorkingSet", "the command ended StoppedByAuth"),
])
def test_the_other_ends_of_gate_gap_and_run_set_fail_the_job(harness, script, step, detail):
    """The real ends of `gate`: Completed (0), StoppedByImage (2, an image that did not build, which a repeat does not
    build). Of `gap`: Written (0), NoGateGap, BestCaseNotAccepted, DidNotApplyAtEveryBase (3), a refusal (1). Of
    `run-set`: Completed (0), StoppedByBudget, StoppedByUser, StoppedByErrors, StoppedByUsageLimit, StoppedByRateLimits
    (2), StoppedByAuth (1)."""
    job, _ = diagnose(harness, JobState.FAILED, **script)
    failed = harness.store().steps(job.id)[-1]
    assert (failed["name"], failed["state"]) == (step, "Failed") and failed["detail"].startswith(detail)


@pytest.mark.parametrize(("rejected", "validate_end", "state", "detail"), [
    ({"ImageBuildFailed": 55, "NotRed": 5}, "Completed", JobState.ENVIRONMENT_FAILED,
     "candidate tasks, and none was validated: for 55 of them the image that runs the repo's tests did not build "
     "(55 Rejected(ImageBuildFailed), 5 Rejected(NotRed)). That is a failure of Blamingo's environment for this repo, not "
     "a finding about its tasks: it is not known whether those tasks would validate. No agent was run."),
    ({"ImageBuildFailed": 60}, "NoImageBuilt", JobState.ENVIRONMENT_FAILED,
     "candidate tasks, and none was validated: for 60 of them the image that runs the repo's tests did not build "
     "(60 Rejected(ImageBuildFailed)). That is a failure of Blamingo's environment for this repo, not "
     "a finding about its tasks: it is not known whether those tasks would validate. No agent was run."),
    ({"NotRed": 40, "Flaky": 20}, "Completed", JobState.NO_VALIDATED_TASKS,
     "candidate tasks, and none of them passed validation (20 Rejected(Flaky), 40 Rejected(NotRed)), so there is no task to run an agent on."),
])
def test_no_validated_task_says_whether_the_environment_failed(harness, rejected, validate_end, state, detail):
    """`validate` ends NoImageBuilt, exit 3, when every task it reached was rejected because its image did not build."""
    job, _ = diagnose(harness, state, split={"working": 0, "held_out": 0}, validate_rejected=rejected,
                      validate_ends=[validate_end])
    assert job.detail.endswith(detail) and harness.caps("run-set") == []
    assert f"Blamingo could not measure this repo, so no area has a pass rate.\n{job.detail}\n" in check_summary(harness)


def test_too_few_tasks_names_the_image_builds_that_failed(harness):
    """The review's case (audit part 3, item C): 40 of 59 candidates fail their image build and 19 validate, which is
    too few to prove a fix on, and that may be the environment's doing alone."""
    job, _ = diagnose(harness, JobState.TOO_FEW_TASKS, split={"working": 10, "held_out": 9},
                      mine={"merged_prs": 103, "by_state": {"Candidate": 59, "Rejected(NoTestChange)": 44}},
                      validate_rejected={"ImageBuildFailed": 40})
    assert job.detail == (
        f"The 103 pull requests merged in `Codertocat/Hello-World` between {job.data['since']} and {job.data['until']} gave 19 validated tasks, "
        "9 of them held out. For 40 of the 59 candidate tasks the image that runs the repo's tests did not build, a failure "
        "of Blamingo's environment for this repo, so it is not known whether those tasks would validate (40 "
        "Rejected(ImageBuildFailed), 19 Validated). A fix can be proved only on 20 or more held-out tasks, so no agent was run.")
    assert harness.caps("run-set") == []


def test_the_copies_of_engine_rules_are_the_engines():
    gap = (ENGINE / "gap.py").read_text()
    assert re.search(r"^MIN_ATTEMPTS_PER_TASK = (\d+)", gap, re.MULTILINE)[1] == str(engine_module.WORKING_SET_ATTEMPTS)
    apikey = (ENGINE / "apikey.py").read_text()
    assert f'PROVIDER_VARIABLE = "{engine_module.PROVIDER_VARIABLE}"' in apikey
    assert f'FOUNDRY_FILE_VARIABLE = "{engine_module.FOUNDRY_FILE_VARIABLE}"' in apikey
    assert 'DEFAULT_FOUNDRY_FILE = Path.home() / ".config" / "blamingo" / "foundry.env"' in apikey
    assert (SERVER_DIR.parent / "engine" / engine_module.AGENT_CONFIG).is_file()


def test_the_provider_is_chosen_as_the_engine_chooses_it(tmp_path):
    foundry = tmp_path / "foundry.env"
    env = {engine_module.FOUNDRY_FILE_VARIABLE: str(foundry)}
    assert engine_module.provider_now(env) == "AnthropicApi"
    foundry.write_text("")
    assert engine_module.provider_now(env) == "Foundry"
    assert engine_module.provider_now(env | {engine_module.PROVIDER_VARIABLE: "AnthropicApi"}) == "AnthropicApi"


def test_spend_is_counted_per_attempt_by_the_engines_rule():
    count = engine_module.attempt_counted_usd
    limits = {"max_budget_usd": 1.0}
    assert count({"cost": {"kind": "Measured", "usd": 0.3}, "limits": limits, "status": {"state": "Graded"}}) == 0.3
    assert count({"cost": {"kind": "Unknown", "at_least_usd": 0.2}, "limits": limits, "status": {"state": "Graded"}}) == 1.0
    assert count({"cost": {"kind": "NotStarted"}, "limits": limits, "status": {"state": "Running"}}) == 1.0
    assert count({"cost": {"kind": "NotStarted"}, "limits": limits, "status": {"state": "Queued"}}) == 0.0
    assert count({"cost": {"kind": "NotStarted"}, "limits": limits, "status": {"state": "Errored"}}) == 0.0


@pytest.mark.parametrize(("verdict", "reason", "power", "shown", "state"), [
    ("Rejected", "NoPassRateGain", 0.85, "0.85", JobState.FIX_REJECTED),
    # A data condition failed, so the engine has no power for the run.
    ("Inconclusive", "TooFewTasks", None, "-", JobState.FIX_INCONCLUSIVE)])
def test_a_fix_that_is_not_accepted_opens_no_pull_request(harness, verdict, reason, power, shown, state):
    job, _ = diagnose(harness, state, verdict=verdict, reason=reason, power=power, result=result_without_after_values())
    assert job.detail == f"{verdict} ({reason}), power {shown}: stub explanation of {reason}"
    assert harness.steps(job.id)[11:] == [("Prove", 1, "Succeeded"), ("Result", 1, "Succeeded")]
    assert (harness.github.pulls, harness.github.refs, harness.github.trees) == ([], {}, {})
    # The engine writes no "after" for a fix it did not accept, so the area shows no rate beside the verdict.
    summary = check_summary(harness)
    assert f"judged on the merge gate: {verdict} ({reason}), power {shown}.\n" in summary
    assert "| <code>payments/ledger</code> | 1 | - | - |" in rows(summary)


def test_a_fix_file_that_changed_on_the_default_branch_is_not_overwritten(harness):
    harness.github.blobs = {(BASE_COMMIT, "AGENTS.md"): "b2", (FIX_BASE, "AGENTS.md"): "a1"}
    job, _ = diagnose(harness, JobState.FIX_NEEDS_REBASE)
    patch = Path(harness.env["BLAMINGO_ENGINE_DIR"]) / "variants" / f"{variant(job)}.patch"
    assert job.detail == (f"AGENTS.md changed on master between {FIX_BASE}, where the fix was made, and {BASE_COMMIT}; "
                          f"apply {patch} by hand")
    assert harness.steps(job.id)[11:] == [("Prove", 1, "Succeeded"), ("Result", 1, "Succeeded"), ("CompareFixWithHead", 1, "Succeeded")]
    assert (harness.github.pulls, harness.github.refs, harness.github.trees) == ([], {}, {})


def test_a_fix_whose_patch_does_what_its_files_do_not_carry_is_not_opened_as_a_pull_request(harness):
    script = "diff --git a/tools/seed.sh b/tools/seed.sh\nnew file mode 100755\nindex 0000000..5d3c1aa\n--- /dev/null\n+++ b/tools/seed.sh\n@@ -0,0 +1 @@\n+make seed\n"
    removal = "diff --git a/docs/old.md b/docs/old.md\ndeleted file mode 100644\nindex 7c1e0b2..0000000\n--- a/docs/old.md\n+++ /dev/null\n@@ -1 +0,0 @@\n-Old.\n"
    job, _ = diagnose(harness, JobState.FIX_NEEDS_REBASE, gap_patch=FIX_PATCH + script + removal, fix={
        "base_commit": FIX_BASE, "files": [*FIX_FILES, {"path": "tools/seed.sh", "content": "make seed\n"}]})
    patch = Path(harness.env["BLAMINGO_ENGINE_DIR"]) / "variants" / f"{variant(job)}.patch"
    # fix.json has no file mode and no entry for a deleted file, so its files alone would make the script
    # not executable and keep docs/old.md.
    assert job.detail == ("the proved patch does what the files of fix.json do not carry (tools/seed.sh has the file mode 100755; "
                          f"docs/old.md is deleted), so a commit of those files would not be the proved fix; apply {patch} by hand")
    assert (harness.github.pulls, harness.github.refs, harness.github.trees) == ([], {}, {})
