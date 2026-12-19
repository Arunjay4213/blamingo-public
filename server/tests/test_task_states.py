"""A task's ending, its latest judge run and its check as named states in their own columns; a failed judge run that
gives the task back; and the checks for a `Blamingo-Task:` line that names no task of the repo, or an ended one."""

import dataclasses
import json
import os
import re
import sqlite3
import subprocess
from datetime import timedelta
from pathlib import Path

import pytest
from blamingo_auditor import certificate, proxy, runner
from blamingo_auditor.jobs import JudgeState
from blamingo_auditor.split_runner import SplitRunner, local_transport
from blamingo_auditor.vault import SealedSuite
from blamingo_auditor.verdict import VerdictCause, VerdictState, decide
from test_relay import (
    HEAD,
    REQUIREMENT,
    VAULT,
    VAULT_TOKEN,
    call,
    connector_token,
    judged,
    new_task,
    ready_for_answers,
    sealed_task,
    wait_for_stage,
)
from test_sealed_check import pull_request, with_signing_key
from test_server import HELLO, SPACE, wait_for

from blamingo_server import sealedcheck, vault
from blamingo_server.states import (
    CAP_REACHED,
    JUDGE_ENDINGS,
    JUDGE_JOB_FAULTS,
    JUDGE_VERDICTS,
    JUDGE_WRAPPER_STATES,
    CheckNotPostedReason,
    CheckState,
    JobKind,
    JobState,
    JudgeRunState,
    RunTimeLimit,
    TaskEnding,
    TaskStage,
    Transition,
    VaultJob,
    VaultJobFailure,
)
from blamingo_server.store import SCHEMA as STORE_SCHEMA
from blamingo_server.store import CheckOutcome, Store

OTHER_HEAD = "d" * 40
LAST_HEAD = "e" * 40
POSTED_FAILURE = CheckOutcome(CheckState.POSTED, "failure", None)
POSTED_CANCELLED = CheckOutcome(CheckState.POSTED, "cancelled", None)
POST_FAILED = CheckOutcome(CheckState.CHECK_NOT_POSTED, None, CheckNotPostedReason.POST_FAILED)
COULD_NOT_JUDGE = "Blamingo could not judge this change: "


def says_not_judged(check: dict) -> None:
    """The summary of a check for a run that ended without a verdict says the code was not judged and can be."""
    summary = check["output"]["summary"]
    assert "did not judge this change" in summary and "can be judged again" in summary


def checks_on(github, repo: str, head: str) -> list[dict]:
    return [run for run in github.check_runs.values() if (run["repo"], run["head_sha"], run["name"]) == (repo, head, "Blamingo")]


def completed_checks_on(github, repo: str, head: str, count: int) -> list[dict]:
    def done():
        runs = [run for run in checks_on(github, repo, head) if run.get("status") == "completed"]
        return runs if len(runs) >= count else None
    return wait_for(done, f"{count} completed Blamingo checks on {head}")


def pushed(opened: dict, head: str) -> dict:
    moved = opened | {"action": "synchronize"}
    moved["pull_request"] = opened["pull_request"] | {"head": opened["pull_request"]["head"] | {"sha": head}}
    return moved


def check_becomes(relay, task: str, check: CheckOutcome) -> None:
    wait_for(lambda: relay.store().task(task).check == check, f"the check of {task} to be {check}")


def judged_with_cause(verdict: str, signing_key: str, cause: str, certified_cause: str | None = None):
    """`judged`, as the auditor of #472 writes it: `cause` in the result, and `certified_cause` (`cause` unless given)
    in its certificate, signed with `signing_key`."""
    def result(inputs: dict) -> dict:
        made = judged(verdict, signing_key)(inputs)
        issued = certificate.from_json(json.dumps(made["certificate"]))
        kept = {field.name: getattr(issued, field.name) for field in dataclasses.fields(issued)
                if field.name not in ("signature", "cause")}
        recertified = certificate.issue_bound(signing_key, **kept, cause=VerdictCause(certified_cause or cause))
        return made | {"cause": cause, "certificate": json.loads(certificate.to_json(recertified))}
    return result


def test_a_judge_run_that_ends_without_its_result_gives_the_task_back_as_sealed_and_the_head_can_be_judged_again(relay):
    signing_key = with_signing_key(relay)
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    # The judge run ends red with no result file: the fake has no result for `judge` yet.
    task = sealed_task(relay, token)
    opened = pull_request(f"Blamingo-Task: {task}")
    assert relay.deliver("pull_request", opened)[0] == 202

    [failed_check] = completed_checks_on(relay.github, HELLO, HEAD, 1)
    back = wait_for_stage(relay, token, task, "Sealed")
    assert back["result"]["state"] == "Sealed"
    assert (back["ending"], back["last_judge_run"]) == ("NotEnded", "VaultRunEndedWithoutResult")
    # The fake ends this run `failure`, before any time limit, so the check is `cancelled`, never a plain failure.
    assert failed_check["conclusion"] == "cancelled"
    assert failed_check["output"]["title"] == COULD_NOT_JUDGE + JudgeRunState.VAULT_RUN_ENDED_WITHOUT_RESULT
    says_not_judged(failed_check)
    check_becomes(relay, task, POSTED_CANCELLED)
    kept = relay.store().task(task)
    assert (kept.stage, kept.ending, kept.last_judge_run) == (
        TaskStage.SEALED, TaskEnding.NOT_ENDED, JudgeRunState.VAULT_RUN_ENDED_WITHOUT_RESULT)

    # The failed run judged nothing, so an edit of the description judges the same head again.
    relay.github.vault_results["judge"] = judged("Passed", signing_key)
    assert relay.deliver("pull_request", opened | {"action": "edited"})[0] == 202
    wait_for_stage(relay, token, task, "Judged")
    assert [judge["head"] for judge in relay.github.dispatched("judge")] == [HEAD, HEAD]
    assert completed_checks_on(relay.github, HELLO, HEAD, 2)[-1]["conclusion"] == "success"
    judged_task = relay.store().task(task)
    assert (judged_task.ending, judged_task.last_judge_run) == (TaskEnding.NOT_ENDED, JudgeRunState.RESULT_READ)
    assert judged_task.check == CheckOutcome(CheckState.POSTED, "success", None)


def test_a_judge_run_that_left_only_its_run_started_placeholder_is_a_run_that_ended_without_a_result(relay):
    # The vault writes this before the auditor runs, and the auditor replaces it; a run that stopped early leaves it.
    relay.github.vault_results["judge"] = lambda inputs: {"state": "RunStarted", "task": inputs["task"]}
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    assert relay.deliver("pull_request", pull_request(f"Blamingo-Task: {task}"))[0] == 202
    assert wait_for_stage(relay, token, task, "Sealed")["result"]["state"] == "Sealed"
    assert relay.store().task(task).last_judge_run is JudgeRunState.VAULT_RUN_ENDED_WITHOUT_RESULT


JUDGE_WORKFLOW = Path(__file__).parents[2] / "vault-repo" / "template" / ".github" / "workflows" / "judge.yml"


def serve_run_jobs(github, jobs: dict[int, list[dict]]) -> None:
    """Answers GitHub's list of a vault run's jobs from `jobs`, by run id, to the vault token; the fake has no such
    route, so without this the list is 404."""
    answer = github.respond

    def respond(method: str, path: str, authorization: str, body):
        listed = re.fullmatch(rf"/repos/{VAULT}/actions/runs/(\d+)/jobs(?:\?.*)?", path)
        if method == "GET" and listed and authorization == f"Bearer {VAULT_TOKEN}":
            return 200, {"total_count": len(jobs.get(int(listed[1]), [])), "jobs": jobs.get(int(listed[1]), [])}
        return answer(method, path, authorization, body)
    github.respond = respond


def end_held_judge_run(github, conclusion: str, jobs: list[dict] | None) -> None:
    """Ends the held judge run as GitHub does when its job is stopped: the run is `conclusion`, its list of jobs is
    `jobs` (not readable when None), and `commit.sh`, which runs `if: always()`, has pushed the placeholder the job
    script wrote before the auditor ran."""
    def held():
        with github._lock:
            return next((run for run in github.workflow_runs if run["status"] != "completed"), None)
    run = wait_for(held, "the judge run to be dispatched")
    with github._lock:
        if jobs is not None:
            serve_run_jobs(github, {run["id"]: jobs})
        inputs = run["inputs"]
        github.files[(VAULT, "vault-data", f"open/{inputs['task']}/judge-{inputs['request']}.json")] = json.dumps(
            {"state": "RunStarted", "task": inputs["task"], "head_commit": inputs["head"]})
        run["status"], run["conclusion"] = "completed", conclusion


# The real judge run of t20261207-9 on the vault repo (run 47950343816): its job was stopped at `timeout-minutes: 60`,
# and GitHub gave the run and the job the conclusion `cancelled`, with the annotation "The job has exceeded the
# maximum execution time of 1h0m0s".
STOPPED_AT_LIMIT = {"name": "judge", "status": "completed", "conclusion": "cancelled",
                    "started_at": "2026-12-08T00:04:33Z", "completed_at": "2026-12-08T01:04:50Z"}
CANCELLED_EARLY = STOPPED_AT_LIMIT | {"completed_at": "2026-12-08T00:31:02Z"}


@pytest.mark.parametrize("run_conclusion, jobs, conclusion, limit", [
    ("cancelled", [STOPPED_AT_LIMIT], "timed_out", "Hit"),
    ("cancelled", [CANCELLED_EARLY], "cancelled", "NotHit"),
    ("timed_out", None, "timed_out", "Hit"),
    ("cancelled", None, "cancelled", "NotKnown"),
], ids=["stopped at its time limit", "cancelled before it", "run timed out", "jobs not readable"])
def test_a_judge_run_stopped_at_its_time_limit_is_timed_out_and_one_cancelled_otherwise_is_cancelled(
        relay, run_conclusion, jobs, conclusion, limit):
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    relay.github.hold_runs = True
    assert relay.deliver("pull_request", pull_request(f"Blamingo-Task: {task}"))[0] == 202
    end_held_judge_run(relay.github, run_conclusion, jobs)

    [check] = completed_checks_on(relay.github, HELLO, HEAD, 1)
    assert (check["conclusion"], check["output"]["title"]) == (
        conclusion, COULD_NOT_JUDGE + JudgeRunState.VAULT_RUN_ENDED_WITHOUT_RESULT)
    says_not_judged(check)
    assert ("time limit" in check["output"]["summary"]) is (conclusion == "timed_out")
    assert wait_for_stage(relay, token, task, "Sealed")["last_judge_run"] == "VaultRunEndedWithoutResult"
    check_becomes(relay, task, CheckOutcome(CheckState.POSTED, conclusion, None))
    [judge_job] = relay.store().judge_jobs(task)
    assert judge_job.data["run_time_limit"] == limit


@pytest.mark.parametrize("run_conclusion, verdict, conclusion", [
    ("success", "Failed", "failure"),
    ("failure", "Passed", "success"),
    ("failure", "Failed", "failure"),
], ids=["green run of a Failed verdict", "red run with a whole Passed verdict", "red run with a whole Failed verdict"])
def test_the_check_comes_from_the_judges_result_never_from_the_conclusion_of_its_vault_run(
        relay, run_conclusion, verdict, conclusion):
    # Issue #594: a vault run is green whenever its job reached an outcome, Failed among them, and a run before it
    # ended red on a Failed verdict, so the run's conclusion says whether the job broke, never whether the code is right.
    result = judged(verdict, with_signing_key(relay), failed=(REQUIREMENT,) if verdict == "Failed" else ())
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    relay.github.hold_runs = True
    assert relay.deliver("pull_request", pull_request(f"Blamingo-Task: {task}"))[0] == 202
    run = wait_for(lambda: next((r for r in relay.github.workflow_runs if r["status"] != "completed"), None),
                   "the judge run to be dispatched")
    with relay.github._lock:
        inputs = run["inputs"]
        relay.github.files[(VAULT, "vault-data", f"open/{task}/judge-{inputs['request']}.json")] = json.dumps(result(inputs))
        run["status"], run["conclusion"] = "completed", run_conclusion

    [check] = completed_checks_on(relay.github, HELLO, HEAD, 1)
    assert check["conclusion"] == conclusion
    assert check["output"]["title"].startswith(verdict)
    answer = wait_for_stage(relay, token, task, "Judged")
    assert (answer["result"]["state"], answer["last_judge_run"]) == (verdict, JudgeRunState.RESULT_READ)


def test_the_judge_runs_time_limit_is_the_vault_workflows():
    minutes = re.search(r"^    timeout-minutes: (\d+)$", JUDGE_WORKFLOW.read_text(), re.MULTILINE)
    assert vault.JUDGE_RUN_TIME_LIMIT == timedelta(minutes=int(minutes[1]))


def test_a_judge_run_whose_vault_job_fails_gives_a_judged_task_back_as_judged_with_its_last_verdict(relay):
    signing_key = with_signing_key(relay)
    relay.github.vault_results["judge"] = judged("Passed", signing_key)
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    opened = pull_request(f"Blamingo-Task: {task}")
    assert relay.deliver("pull_request", opened)[0] == 202
    passed = wait_for_stage(relay, token, task, "Judged")

    # A result that is not of this task fails the vault job before the task has a result.
    relay.github.vault_results["judge"] = lambda inputs: {"state": "Passed", "task": "t20260101-1"}
    assert relay.deliver("pull_request", pushed(opened, OTHER_HEAD))[0] == 202
    [failed_check] = completed_checks_on(relay.github, HELLO, OTHER_HEAD, 1)
    back = wait_for_stage(relay, token, task, "Judged")
    assert back["result"] == passed["result"]
    assert (passed["last_judge_run"], back["last_judge_run"]) == ("ResultRead", "VaultJobFailed")
    assert failed_check["conclusion"] == "cancelled"
    assert failed_check["output"]["title"] == COULD_NOT_JUDGE + JudgeRunState.VAULT_JOB_FAILED
    kept = relay.store().task(task)
    assert (kept.ending, kept.last_judge_run) == (TaskEnding.NOT_ENDED, JudgeRunState.VAULT_JOB_FAILED)

    # A judge run from the connector, where the app is not installed, records why its check was not posted.
    relay.github.vault_results["judge"] = judged("Passed", signing_key)
    change = {"head": OTHER_HEAD, "agent": "claude-code", "model": "claude-opus-5-5"}
    relay.store().remove_repo(HELLO)
    assert call(relay, token, "POST", f"/connector/tasks/{task}/changes", change)[0] == 202
    wait_for(lambda: relay.store().task(task).last_judge_run is JudgeRunState.RESULT_READ, "the second judge run to end")
    assert relay.store().task(task).check == CheckOutcome(CheckState.CHECK_NOT_POSTED, None, CheckNotPostedReason.NOT_INSTALLED)


def test_a_failed_judge_run_whose_check_cannot_be_posted_still_gives_the_task_back(relay):
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    # Every completion of a check run is answered with a body that is not JSON.
    relay.github.answers_to_garble[("PATCH", "")] = 99
    assert relay.deliver("pull_request", pull_request(f"Blamingo-Task: {task}"))[0] == 202
    wait_for_stage(relay, token, task, "Sealed")
    check_becomes(relay, task, POST_FAILED)
    assert relay.store().task(task).last_judge_run is JudgeRunState.VAULT_RUN_ENDED_WITHOUT_RESULT


def test_a_judge_run_that_has_a_result_keeps_its_verdict_when_its_check_cannot_be_posted(relay):
    relay.github.vault_results["judge"] = judged("Passed", with_signing_key(relay))
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    relay.github.answers_to_garble[("PATCH", "")] = 99
    assert relay.deliver("pull_request", pull_request(f"Blamingo-Task: {task}"))[0] == 202
    judged_answer = wait_for_stage(relay, token, task, "Judged")
    assert judged_answer["result"]["state"] == "Passed"
    kept = relay.store().task(task)
    assert (kept.last_judge_run, kept.check) == (JudgeRunState.RESULT_READ, POST_FAILED)


@pytest.mark.parametrize("verdict, title", [
    ("CouldNotRun", "CouldNotRun: the sealed tests could not run on this change, usually an import or syntax error in it"),
    ("TimedOut", "TimedOut: the sealed tests did not finish on this change, usually code in it that does not finish"),
])
def test_a_verified_could_not_run_or_timed_out_is_a_failure_of_the_change_titled_honestly(relay, verdict, title):
    """A syntax error, a removed function or a missing import makes the sealed tests fail to collect (CouldNotRun),
    and code that never ends stops them at their limit (TimedOut): the change's doing, so the check is a failure. A
    result of an auditor before #472 names no cause, so it is not told from a fault of the setup (#471)."""
    relay.github.vault_results["judge"] = judged(verdict, with_signing_key(relay))
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    assert relay.deliver("pull_request", pull_request(f"Blamingo-Task: {task}"))[0] == 202
    [check] = completed_checks_on(relay.github, HELLO, HEAD, 1)
    assert (check["conclusion"], check["output"]["title"]) == ("failure", title)
    assert not check["output"]["title"].startswith(COULD_NOT_JUDGE)
    assert "The sealed tests' verdict on this change: " + verdict in check["output"]["summary"]
    assert "certificate" in check["output"]["text"]
    assert wait_for_stage(relay, token, task, "Judged")["result"]["state"] == verdict
    check_becomes(relay, task, POSTED_FAILURE)


@pytest.mark.parametrize("verdict, cause, title", [
    ("CouldNotRun", "CollectionFailedOnChange", "CouldNotRun (CollectionFailedOnChange): the sealed tests could not be "
     "collected on this change: a syntax error, a missing name or import, or a dependency the base's image lacks"),
    ("CouldNotRun", "CollectionTimeLimit", "CouldNotRun (CollectionTimeLimit): the change's code did not answer within "
     "one request's time limit while the sealed tests were collected, such as an import that is slow or does not finish"),
    ("CouldNotRun", "TestSkippedOnChange",
     "CouldNotRun (TestSkippedOnChange): a sealed test was skipped on this change and none failed"),
    ("TimedOut", "TestsTimeLimit", "TimedOut (TestsTimeLimit): the sealed tests did not finish within their own time "
     "limit on this change"),
])
def test_a_verified_verdict_caused_by_the_change_is_a_failure_titled_with_its_cause(relay, verdict, cause, title):
    """The judge names the cause and its certificate binds it (#472): the change's doing is a failure."""
    relay.github.vault_results["judge"] = judged_with_cause(verdict, with_signing_key(relay), cause)
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    assert relay.deliver("pull_request", pull_request(f"Blamingo-Task: {task}"))[0] == 202
    [check] = completed_checks_on(relay.github, HELLO, HEAD, 1)
    assert (check["conclusion"], check["output"]["title"]) == ("failure", title)
    assert f"The sealed tests' verdict on this change: {verdict}, caused by {cause}." in check["output"]["summary"]
    assert f'"cause": "{cause}"' in check["output"]["text"]
    assert wait_for_stage(relay, token, task, "Judged")["result"]["cause"] == cause
    check_becomes(relay, task, POSTED_FAILURE)


@pytest.mark.parametrize("verdict, cause", [
    ("CouldNotRun", "SubjectDidNotStart"),
    ("CouldNotRun", "WireBroken"),
    ("CouldNotRun", "WorkspaceUnusable"),
    ("CouldNotRun", "TestFilePathRefused"),
    ("CouldNotRun", "RunnerFault"),
    ("CouldNotRun", "CallbacksBeyondLimit"),
    ("TimedOut", "SubjectDidNotStart"),
])
def test_a_verified_verdict_caused_by_the_setup_is_a_could_not_judge_check_naming_its_cause(relay, verdict, cause):
    """A subject that did not start, a broken wire or a fault of the runner is the setup's doing, so the check says
    Blamingo could not judge the change, and still blocks a merge (#472). So is a change the judge could not serve,
    with more callbacks of its own threads at once than the judge runs, which a correct worker pool can make (#625)."""
    relay.github.vault_results["judge"] = judged_with_cause(verdict, with_signing_key(relay), cause)
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    assert relay.deliver("pull_request", pull_request(f"Blamingo-Task: {task}"))[0] == 202
    [check] = completed_checks_on(relay.github, HELLO, HEAD, 1)
    assert (check["conclusion"], check["output"]["title"]) == ("cancelled", COULD_NOT_JUDGE + cause)
    says_not_judged(check)
    assert f"The sealed tests' verdict on this change: {verdict}, caused by {cause}." in check["output"]["summary"]
    assert f'"cause": "{cause}"' in check["output"]["text"]
    answer = wait_for_stage(relay, token, task, "Judged")
    assert (answer["result"]["state"], answer["result"]["cause"]) == (verdict, cause)
    check_becomes(relay, task, POSTED_CANCELLED)


@pytest.mark.parametrize("said, certified", [
    ("SubjectDidNotStart", "CollectionFailedOnChange"),
    ("SubjectDidNotStart", "NotGiven"),
])
def test_a_cause_the_certificate_does_not_bind_is_a_rejected_certificate(relay, said, certified):
    """The cause decides the conclusion, so a result that names another cause than its certificate is not taken."""
    relay.github.vault_results["judge"] = judged_with_cause("CouldNotRun", with_signing_key(relay), said, certified)
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    assert relay.deliver("pull_request", pull_request(f"Blamingo-Task: {task}"))[0] == 202
    [check] = completed_checks_on(relay.github, HELLO, HEAD, 1)
    assert (check["conclusion"], check["output"]["title"]) == ("failure", "CertificateRejected")
    assert f"it names the cause {certified}, and the judge's result names {said}" in check["output"]["summary"]


def test_a_timed_out_verdict_whose_certificate_does_not_verify_is_still_a_failure(relay):
    with_signing_key(relay)
    other_key, _ = certificate.generate_keys()
    relay.github.vault_results["judge"] = judged("TimedOut", other_key)
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    assert relay.deliver("pull_request", pull_request(f"Blamingo-Task: {task}"))[0] == 202
    [check] = completed_checks_on(relay.github, HELLO, HEAD, 1)
    assert (check["conclusion"], check["output"]["title"]) == ("failure", "CertificateRejected")


def test_a_workspace_that_changed_during_the_judges_run_is_a_could_not_judge_check_and_the_task_stays_judged(relay):
    """The vault's runners run the change's code on a copy of the hashed folder, so the folder changing during the run
    is the judge's host's doing, a fault of the job (vault-repo/README.md, A run's colour): the code was not judged
    (#596). The result has no certificate, so the check needs no signing key; none is on the vault here."""
    relay.github.vault_results["judge"] = lambda inputs: {
        "state": "WorkspaceChangedDuringRun", "task": inputs["task"], "head_commit": inputs["head"],
        "attempts_used": 1, "attempts_left": 2}
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    assert relay.deliver("pull_request", pull_request(f"Blamingo-Task: {task}"))[0] == 202
    [check] = completed_checks_on(relay.github, HELLO, HEAD, 1)
    assert (check["conclusion"], check["output"]["title"]) == ("cancelled", COULD_NOT_JUDGE + "WorkspaceChangedDuringRun")
    says_not_judged(check)
    assert "Attempts used: 1. Attempts left: 2." in check["output"]["summary"]
    answer = wait_for_stage(relay, token, task, "Judged")
    assert (answer["result"]["state"], answer["ending"], answer["last_judge_run"]) == (
        "WorkspaceChangedDuringRun", "NotEnded", "ResultRead")
    check_becomes(relay, task, POSTED_CANCELLED)


@pytest.mark.parametrize("state, more", [
    ("TaskCannotBeRead", {}),
    ("SuiteCannotBeOpened", {"open_failure": "FileMissing"}),
    ("SuiteOfAnotherTask", {}),
    ("VaultUnusable", {}),
])
def test_a_judge_state_that_is_a_fault_of_the_vault_ends_the_task_with_a_could_not_judge_check(relay, state, more):
    """The vault's records do not open with its keys, name another task, or cannot be read or written: the job broke,
    not the change (vault-repo/README.md, A run's colour), so the check is could-not-judge. The task cannot go on, so
    the check says to start a new one, not to Re-run (#596)."""
    relay.github.vault_results["judge"] = lambda inputs: {"state": state, "task": inputs["task"], "head_commit": inputs["head"]} | more
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    assert relay.deliver("pull_request", pull_request(f"Blamingo-Task: {task}"))[0] == 202
    [check] = completed_checks_on(relay.github, HELLO, HEAD, 1)
    summary = check["output"]["summary"]
    assert (check["conclusion"], check["output"]["title"]) == ("cancelled", COULD_NOT_JUDGE + state)
    assert "did not judge this change" in summary and "start a new task" in summary
    assert "can be judged again" not in summary
    answer = wait_for_stage(relay, token, task, "Ended")
    assert (answer["result"]["state"], answer["ending"], answer["last_judge_run"]) == (state, "Result", "ResultRead")
    check_becomes(relay, task, POSTED_CANCELLED)


def feedback_withheld(verdict: str, signing_key: str, cause: str):
    """What the auditor writes when the feedback of a verdict would show part of the seal: the state FeedbackWithheld,
    the verdict in `verdict` and in the certificate, and no `feedback` or `failed_behaviours`."""
    def result(inputs: dict) -> dict:
        made = judged_with_cause(verdict, signing_key, cause)(inputs)
        return {key: value for key, value in made.items() if key not in ("feedback", "failed_behaviours")} | {
            "state": "FeedbackWithheld"}
    return result


@pytest.mark.parametrize("verdict, cause, conclusion, title", [
    ("Failed", "Ran", "failure",
     "FeedbackWithheld: the sealed tests did not pass this change, and which behaviours failed is withheld"),
    ("CouldNotRun", "CollectionFailedOnChange", "failure",
     "FeedbackWithheld: the sealed tests did not pass this change, and which behaviours failed is withheld"),
    ("CouldNotRun", "RunnerFault", "cancelled", COULD_NOT_JUDGE + "RunnerFault"),
    ("TimedOut", "SubjectDidNotStart", "cancelled", COULD_NOT_JUDGE + "SubjectDidNotStart"),
])
def test_a_verified_feedback_withheld_is_taken_by_its_verdict_and_cause(relay, verdict, cause, conclusion, title):
    """The certificate of a FeedbackWithheld binds the sealed tests' verdict, which the result holds in `verdict`, so it
    verifies; a cause of the setup is could-not-judge as for the verdict itself (vault-repo/README.md, A run's colour)."""
    relay.github.vault_results["judge"] = feedback_withheld(verdict, with_signing_key(relay), cause)
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    assert relay.deliver("pull_request", pull_request(f"Blamingo-Task: {task}"))[0] == 202
    [check] = completed_checks_on(relay.github, HELLO, HEAD, 1)
    assert (check["conclusion"], check["output"]["title"]) == (conclusion, title)
    assert f"The sealed tests' verdict on this change: {verdict}" in check["output"]["summary"]
    assert f'"verdict": "{verdict}"' in check["output"]["text"]
    assert wait_for_stage(relay, token, task, "Judged")["result"]["state"] == "FeedbackWithheld"
    check_becomes(relay, task, POSTED_CANCELLED if conclusion == "cancelled" else POSTED_FAILURE)


def test_a_feedback_withheld_whose_verdict_is_not_its_certificates_is_a_rejected_certificate(relay):
    signing_key = with_signing_key(relay)
    relay.github.vault_results["judge"] = lambda inputs: feedback_withheld("Failed", signing_key, "Ran")(inputs) | {
        "verdict": "Passed"}
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    assert relay.deliver("pull_request", pull_request(f"Blamingo-Task: {task}"))[0] == 202
    [check] = completed_checks_on(relay.github, HELLO, HEAD, 1)
    assert (check["conclusion"], check["output"]["title"]) == ("failure", "CertificateRejected")
    assert "it names verdict Failed, and this change's is Passed" in check["output"]["summary"]


VAULT_COMMON = Path(__file__).parents[2] / "vault-repo" / "template" / "scripts" / "common.sh"
# The judge's verdict that carries each cause, for a result whose state is FeedbackWithheld.
VERDICT_OF_CAUSE = {"Ran": "Failed", "TestsTimeLimit": "TimedOut"}


def vault_run_colour(folder: Path, result: dict) -> str:
    """`Outcome` (a green run) or `Broke` (red), as the vault's own `run_outcome judge` reads the result."""
    data = folder / "data"
    (data / "open" / "t1").mkdir(parents=True, exist_ok=True)
    (data / "open" / "t1" / "judge-r1.json").write_text(json.dumps(result))
    env = os.environ | {"VAULT_MAIN": str(folder), "VAULT_DATA": str(data), "WORK": str(folder), "TASK": "t1", "REQUEST": "r1"}
    ran = subprocess.run(["bash", "-c", 'source "$1" && run_outcome judge', "bash", str(VAULT_COMMON)],
                         env=env, capture_output=True, text=True, check=True)
    return ran.stdout.strip()


def server_conclusion(result: dict, public_key: str) -> str:
    """The conclusion of the check the server posts for a judge's result, as the worker takes it."""
    failure = vault.judge_run_failure(result)
    if failure is not None:
        return sealedcheck.run_failed_check(failure, result.get("state"), RunTimeLimit.NOT_HIT).conclusion
    return sealedcheck.sealed_check(result, public_key, HELLO, HEAD, "t1").conclusion


def every_judge_result(signing_key: str) -> dict[str, dict]:
    """Each result a judge run can leave for the server, named: the auditor's every state, with every cause and none
    for the states the vault colours by cause, the vault's wrapper states, and a state nobody knows."""
    inputs = {"task": "t1", "head": HEAD, "agent": "a", "model": "m"}
    results = {}
    for state in map(str, JudgeState):
        if state in ("Passed", "Failed"):
            results[state] = judged_with_cause(state, signing_key, "Ran")(inputs)
        elif state in ("CouldNotRun", "TimedOut", "FeedbackWithheld"):
            for cause in map(str, VerdictCause):
                verdict = VERDICT_OF_CAUSE.get(cause, "CouldNotRun") if state == "FeedbackWithheld" else state
                made = (feedback_withheld if state == "FeedbackWithheld" else judged_with_cause)(verdict, signing_key, cause)
                results[f"{state} {cause}"] = made(inputs)
            uncaused = judged("CouldNotRun" if state == "FeedbackWithheld" else state, signing_key)(inputs)
            results[f"{state} with no cause"] = uncaused | {"state": state}
        else:
            results[state] = {"state": state, "task": "t1", "head_commit": HEAD}
    for state in JUDGE_WRAPPER_STATES:
        results[state] = {"state": state, "task": "t1", "head_commit": HEAD}
    results["AStateNoServerKnowsYet"] = {"state": "AStateNoServerKnowsYet", "task": "t1", "head_commit": HEAD}
    return results


WORKER_POOL = '''\
import threading
import time


def post_from_threads(post, count):
    start = threading.Event()

    def run(number):
        start.wait()
        post(number)

    for number in range(count):
        threading.Thread(target=run, args=(number,), daemon=True).start()
    start.set()
'''
WORKER_POOL_TEST = '''\
import time

import pool


def test_every_worker_posts():
    """Each worker of the pool posts its comment."""
    posted = []

    def post(number):
        time.sleep(2)
        posted.append(number)

    pool.post_from_threads(post, {count})
    time.sleep(4)
    assert sorted(posted) == list(range({count}))
'''


def test_a_correct_change_with_more_callbacks_at_once_than_the_judge_serves_is_could_not_judge_never_a_failure(tmp_path):
    """Arunjay's rule: a pull request fails only when its code is wrong (#625). A correct worker pool that calls a sealed
    test's function from one more thread at once than the judge serves passes in one process; under the split runner
    the judge could not serve it, so the check is could not judge, which still blocks a merge, and the vault run red."""
    workspace = tmp_path / "pool"
    workspace.mkdir()
    (workspace / "pool.py").write_text(WORKER_POOL)
    tests = {"auditor_tests/test_pool.py": WORKER_POOL_TEST.format(count=proxy.MAX_OPEN_CALLBACKS + 1)}
    one_process = runner.LocalRunner().run(workspace, tests, 300)
    assert (one_process.state, set(one_process.outcomes.values())) == (
        runner.RunState.Completed, {runner.TestOutcome.Passed})
    verdict = decide(SealedSuite("T-625", tests, "blamingo-canary-" + "ab" * 16), workspace,
                     SplitRunner(local_transport()), 300)
    assert (verdict.state, verdict.cause) == (VerdictState.CouldNotRun, VerdictCause.CallbacksBeyondLimit)
    signing_key, public_key = certificate.generate_keys()
    result = judged_with_cause(str(verdict.state), signing_key, str(verdict.cause))(
        {"task": "t1", "head": HEAD, "agent": "a", "model": "m"})
    assert server_conclusion(result, public_key) == "cancelled"
    assert vault_run_colour(tmp_path, result) == "Broke"


def test_no_judge_result_the_vault_calls_a_fault_of_the_job_is_posted_as_a_failure_of_the_code(tmp_path):
    """Arunjay's rule (decision 222): a pull request fails only when its code is wrong, and a fault of the job is could
    not judge. The vault's own `run_outcome` is the table of A run's colour, so the two cannot drift apart (#596).
    Left on purpose: a CouldNotRun, TimedOut or FeedbackWithheld with no cause, or the cause NotGiven, which only an
    auditor before #472 writes, stays `failure` (decision 213), and the vault colours it red because it cannot tell
    whose doing it is."""
    signing_key, public_key = certificate.generate_keys()
    rows = {name: (vault_run_colour(tmp_path, result), server_conclusion(result, public_key))
            for name, result in every_judge_result(signing_key).items()}
    broke_as_failure = {name for name, (colour, conclusion) in rows.items() if (colour, conclusion) == ("Broke", "failure")}
    assert broke_as_failure == {f"{state} {cause}" for state in ("CouldNotRun", "TimedOut", "FeedbackWithheld")
                                for cause in ("with no cause", "NotGiven")}
    assert {name for name, (_, conclusion) in rows.items() if conclusion == "success"} == {"Passed"}
    # A green run that is could-not-judge: the vault refused the request by its rules, so the code was not judged.
    assert {name for name, (colour, conclusion) in rows.items() if colour == "Outcome" and conclusion != "failure"} == {
        "Passed", "RepoNotAllowed", "BaseNotFound", "HeadNotFound", "TicketTooLong", "ShapeTooLong", CAP_REACHED}
    # A green verdict on the code by a cause of the change fails the pull request.
    for name in ("Failed", "CouldNotRun CollectionFailedOnChange", "TimedOut TestsTimeLimit", "FeedbackWithheld Ran",
                 "AgreedShapeMissing"):
        assert rows[name] == ("Outcome", "failure"), name


def test_a_start_run_stopped_by_the_tasks_spend_cap_ends_the_task_with_that_state(relay):
    relay.github.vault_results["start"] = lambda inputs: {"state": "CapReached", "task": inputs["task"]}
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = new_task(relay, token)
    ended = wait_for_stage(relay, token, task, "Ended")
    assert (ended["result"], ended["ending"]) == ({"state": "CapReached", "task": task}, "Result")
    assert relay.store().task(task).ending is TaskEnding.RESULT


def test_a_judge_run_stopped_by_the_tasks_spend_cap_keeps_the_task_and_is_a_could_not_judge_check(relay):
    """The vault writes CapReached for start and seal only; a judge's is handled all the same."""
    signing_key = with_signing_key(relay)
    relay.github.vault_results["judge"] = judged("Passed", signing_key)
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    opened = pull_request(f"Blamingo-Task: {task}")
    assert relay.deliver("pull_request", opened)[0] == 202
    wait_for_stage(relay, token, task, "Judged")

    # The vault's wrapper state when the task's spend cap is used up: no auditor run, no certificate.
    relay.github.vault_results["judge"] = lambda inputs: {"state": "CapReached", "task": inputs["task"]}
    assert relay.deliver("pull_request", pushed(opened, OTHER_HEAD))[0] == 202
    [check] = completed_checks_on(relay.github, HELLO, OTHER_HEAD, 1)
    answer = wait_for_stage(relay, token, task, "Judged")
    # It judged nothing, so the task keeps its last result.
    assert answer["result"]["state"] == "Passed"
    assert (answer["ending"], answer["last_judge_run"]) == ("NotEnded", "CapReached")
    assert (check["conclusion"], check["output"]["title"]) == ("cancelled", COULD_NOT_JUDGE + CAP_REACHED)
    assert "spend cap" in check["output"]["summary"]
    says_not_judged(check)
    check_becomes(relay, task, POSTED_CANCELLED)
    kept = relay.store().task(task)
    assert (kept.ending, kept.last_judge_run) == (TaskEnding.NOT_ENDED, JudgeRunState.CAP_REACHED)


@pytest.mark.parametrize("wrapper_state", ["ImageNotBuilt", "HeadNotFound", "BaseNotFound", "FixtureNotFound",
                                           "RepoNotAllowed", "ShapeTooLong", "TicketTooLong"])
def test_a_judge_run_that_ends_in_a_vault_wrapper_state_judged_nothing_so_the_task_is_kept_as_for_a_failed_run(relay, wrapper_state):
    """The vault writes a wrapper state when the job must not run or its image step stopped, with no auditor run."""
    signing_key = with_signing_key(relay)
    relay.github.vault_results["judge"] = lambda inputs: {"state": wrapper_state, "task": inputs["task"],
                                                          "head_commit": inputs["head"]}
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    opened = pull_request(f"Blamingo-Task: {task}")
    assert relay.deliver("pull_request", opened)[0] == 202

    [failed_check] = completed_checks_on(relay.github, HELLO, HEAD, 1)
    back = wait_for_stage(relay, token, task, "Sealed")
    assert (back["result"]["state"], back["last_judge_run"]) == ("Sealed", "WrapperState")
    assert failed_check["conclusion"] == "cancelled"
    assert failed_check["output"]["title"] == COULD_NOT_JUDGE + JudgeRunState.WRAPPER_STATE
    assert f"\n\n    {json.dumps(wrapper_state)}\n" in failed_check["output"]["summary"]
    says_not_judged(failed_check)
    check_becomes(relay, task, POSTED_CANCELLED)
    kept = relay.store().task(task)
    assert (kept.stage, kept.ending, kept.last_judge_run) == (TaskStage.SEALED, TaskEnding.NOT_ENDED, JudgeRunState.WRAPPER_STATE)
    assert wrapper_state in kept.detail

    # It judged nothing, so an edit of the description judges the same head again.
    relay.github.vault_results["judge"] = judged("Passed", signing_key)
    assert relay.deliver("pull_request", opened | {"action": "edited"})[0] == 202
    wait_for_stage(relay, token, task, "Judged")
    assert [judge["head"] for judge in relay.github.dispatched("judge")] == [HEAD, HEAD]
    assert completed_checks_on(relay.github, HELLO, HEAD, 2)[-1]["conclusion"] == "success"


@pytest.mark.parametrize("state", ["AStateNoServerKnowsYet", 7, None])
def test_a_judge_run_whose_state_the_server_does_not_know_keeps_the_task_as_judged_with_its_last_verdict(relay, state):
    signing_key = with_signing_key(relay)
    relay.github.vault_results["judge"] = judged("Failed", signing_key)
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    opened = pull_request(f"Blamingo-Task: {task}")
    assert relay.deliver("pull_request", opened)[0] == 202
    failed = wait_for_stage(relay, token, task, "Judged")

    unknown = {"task": "", "head_commit": ""} if state is None else {"state": state, "task": "", "head_commit": ""}
    relay.github.vault_results["judge"] = lambda inputs: unknown | {"task": inputs["task"], "head_commit": inputs["head"]}
    assert relay.deliver("pull_request", pushed(opened, OTHER_HEAD))[0] == 202
    [failed_check] = completed_checks_on(relay.github, HELLO, OTHER_HEAD, 1)
    back = wait_for_stage(relay, token, task, "Judged")
    assert (back["result"], back["last_judge_run"]) == (failed["result"], "UnknownState")
    assert failed_check["conclusion"] == "cancelled"
    assert failed_check["output"]["title"] == COULD_NOT_JUDGE + JudgeRunState.UNKNOWN_STATE
    assert f"\n\n    {json.dumps(state)}\n" in failed_check["output"]["summary"]
    check_becomes(relay, task, POSTED_CANCELLED)
    kept = relay.store().task(task)
    assert (kept.stage, kept.ending, kept.last_judge_run) == (TaskStage.JUDGED, TaskEnding.NOT_ENDED, JudgeRunState.UNKNOWN_STATE)


def test_a_head_that_waited_through_a_judge_run_that_ended_in_a_wrapper_state_is_judged_next(relay):
    passed = judged("Passed", with_signing_key(relay))
    relay.github.vault_results["judge"] = passed
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    opened = pull_request(f"Blamingo-Task: {task}")
    assert relay.deliver("pull_request", opened)[0] == 202
    wait_for_stage(relay, token, task, "Judged")

    # The image step of the run for OTHER_HEAD stops on a passing fault; LAST_HEAD is pushed while that run goes on.
    relay.github.vault_results["judge"] = lambda inputs: (
        {"state": "ImageNotBuilt", "task": inputs["task"], "reason": "the image build failed", "head_commit": inputs["head"]}
        if inputs["head"] == OTHER_HEAD else passed(inputs))
    relay.github.hold_runs = True
    assert relay.deliver("pull_request", pushed(opened, OTHER_HEAD))[0] == 202
    wait_for(lambda: len(relay.github.dispatched("judge")) == 2, "the judge run for the pushed head")
    assert relay.deliver("pull_request", pushed(opened, LAST_HEAD))[0] == 202
    relay.github.release_runs()

    assert completed_checks_on(relay.github, HELLO, OTHER_HEAD, 1)[0]["conclusion"] == "cancelled"
    assert completed_checks_on(relay.github, HELLO, LAST_HEAD, 1)[0]["conclusion"] == "success"
    assert [judge["head"] for judge in relay.github.dispatched("judge")] == [HEAD, OTHER_HEAD, LAST_HEAD]
    wait_for(lambda: relay.store().task(task).last_judge_run is JudgeRunState.RESULT_READ, "the waiting head's run to end")
    assert wait_for_stage(relay, token, task, "Judged")["result"]["state"] == "Passed"
    assert relay.store().task(task).ending is TaskEnding.NOT_ENDED


def test_a_judge_state_of_the_auditor_in_which_nothing_can_be_judged_again_ends_the_task(relay):
    relay.github.vault_results["judge"] = lambda inputs: {"state": "NoAttemptLeft", "task": inputs["task"], "head_commit": inputs["head"],
                                                          "attempts_used": 3, "attempts_left": 0}
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    assert relay.deliver("pull_request", pull_request(f"Blamingo-Task: {task}"))[0] == 202
    ended_answer = wait_for_stage(relay, token, task, "Ended")
    assert (ended_answer["result"]["state"], ended_answer["ending"], ended_answer["last_judge_run"]) == (
        "NoAttemptLeft", "Result", "ResultRead")
    ended = relay.store().task(task)
    assert (ended.ending, ended.last_judge_run) == (TaskEnding.RESULT, JudgeRunState.RESULT_READ)


def test_the_servers_named_judge_states_are_exactly_the_auditors_and_each_has_one_meaning():
    """A judge state the auditor adds fails this test, so how the server takes it is decided, not defaulted."""
    assert JUDGE_VERDICTS | JUDGE_ENDINGS == {str(state) for state in JudgeState}
    assert not JUDGE_VERDICTS & JUDGE_ENDINGS
    # TaskNotStarted is both a wrapper state and the auditor's, with one meaning: the vault holds no record of the task.
    assert JUDGE_WRAPPER_STATES & (JUDGE_VERDICTS | JUDGE_ENDINGS) == set()
    assert JUDGE_JOB_FAULTS & JUDGE_VERDICTS == {"WorkspaceChangedDuringRun"}
    assert JUDGE_JOB_FAULTS <= JUDGE_VERDICTS | JUDGE_ENDINGS and set(sealedcheck.JOB_FAULTS) == JUDGE_JOB_FAULTS
    assert {vault.stage_after(VaultJob.JUDGE, {"state": state}) for state in JUDGE_VERDICTS} == {TaskStage.JUDGED}
    assert {vault.stage_after(VaultJob.JUDGE, {"state": state}) for state in JUDGE_ENDINGS} == {TaskStage.ENDED}
    for state in JUDGE_VERDICTS | JUDGE_ENDINGS | {CAP_REACHED}:
        assert vault.judge_run_failure({"state": state}) is None
    for state in JUDGE_WRAPPER_STATES - {CAP_REACHED}:
        assert vault.judge_run_failure({"state": state}) is VaultJobFailure.WRAPPER_STATE
    for result in ({"state": "AStateNoServerKnowsYet"}, {"state": 7}, {"state": ["Passed"]}, {}):
        assert vault.judge_run_failure(result) is VaultJobFailure.UNKNOWN_STATE


def test_a_failed_start_run_ends_the_task_and_its_ending_is_its_own_column(relay):
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = new_task(relay, token)
    wait_for_stage(relay, token, task, "Ended")
    ended = relay.store().task(task)
    assert (ended.ending, ended.last_judge_run) == (TaskEnding.VAULT_RUN_ENDED_WITHOUT_RESULT, JudgeRunState.NOT_RUN)
    assert ended.check == CheckOutcome(CheckState.NO_CHECK, None, None)

    # A pull request linked to the ended task gets a failure check that says so, and no judge run.
    assert relay.deliver("pull_request", pull_request(f"Blamingo-Task: {task}")) == (202, {"result": "Accepted"})
    [check] = completed_checks_on(relay.github, HELLO, HEAD, 1)
    assert check["conclusion"] == "failure"
    assert "ended" in check["output"]["title"]
    assert relay.github.dispatched("judge") == []


OLD_TASKS = ("CREATE TABLE tasks (id TEXT PRIMARY KEY, repo TEXT NOT NULL, person TEXT NOT NULL, replies_fixture TEXT NOT NULL, "
             "stage TEXT NOT NULL, result TEXT NOT NULL, detail TEXT NOT NULL, created_at TEXT NOT NULL, changed_at TEXT NOT NULL)")
OLD_JOBS = ("CREATE TABLE jobs (id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, repo TEXT NOT NULL, "
            "installation_id INTEGER NOT NULL, state TEXT NOT NULL, detail TEXT NOT NULL, data TEXT NOT NULL, "
            "created_at TEXT NOT NULL, changed_at TEXT NOT NULL)")


def test_tasks_and_judge_jobs_of_a_database_from_before_the_named_columns_are_read_with_their_states(tmp_path):
    path = tmp_path / "server.sqlite3"
    old = sqlite3.connect(path)
    old.execute(OLD_TASKS)
    old.execute(OLD_JOBS)
    tasks = [("t1", "Ended", None, "VaultRunEndedWithoutResult: open/t1/start-ab.json is not on vault-data"),
             ("t2", "Ended", None, "VaultJobFailed: Dispatch: HTTP 422"),
             ("t3", "Ended", {"state": "RepoNotAllowed"}, "start RepoNotAllowed"),
             ("t4", "Judged", {"state": "Failed"}, "judge Failed; check Posted"),
             ("t5", "Judged", {"state": "Passed"}, "judge Passed; check CertificateRejected"),
             ("t6", "Judged", {"state": "Passed"}, "judge Passed; check CheckNotPosted NotInstalled"),
             ("t7", "Judged", {"state": "Passed"}, "judge Passed; check CheckNotPosted PostFailed"),
             ("t8", "Sealed", {"state": "Sealed"}, "seal Sealed"),
             ("t9", "Judging", {"state": "Sealed"}, f"judge queued for {HEAD}"),
             ("t10", "Judging", {"state": "Passed"}, f"judge queued for {OTHER_HEAD}"),
             ("t11", "Ended", {"state": "Sealed"}, "VaultJobFailed: ReadResult: not a JSON object of the task t11")]
    for task_id, stage, result, detail in tasks:
        old.execute("INSERT INTO tasks VALUES (?, 'o/r', 'ann', '', ?, ?, ?, '2026-12-01T00:00:00+00:00', "
                    "'2026-12-01T00:00:00+00:00')", (task_id, stage, json.dumps(result), detail))
    judge_jobs = [("t4", "Succeeded", {"check": {"state": "Posted", "check_run_id": 1, "conclusion": "failure"}}),
                  ("t5", "Succeeded", {"check": {"state": "CertificateRejected", "check_run_id": 2, "conclusion": "failure"}}),
                  ("t6", "Succeeded", {"check": {"state": "CheckNotPosted", "reason": "NotInstalled"}}),
                  ("t7", "Succeeded", {"check": {"state": "CheckNotPosted", "reason": "PostFailed", "error": "PATCH: 502"}}),
                  ("t9", "Queued", {}),
                  ("t10", "Succeeded", {"check": {"state": "Posted", "check_run_id": 3, "conclusion": "success"}}),
                  ("t10", "Running", {}),
                  ("t11", "Failed", {})]
    for task_id, state, data in judge_jobs:
        old.execute("INSERT INTO jobs (kind, repo, installation_id, state, detail, data, created_at, changed_at) "
                    "VALUES ('Vault', 'o/r', 0, ?, '', ?, '2026-12-01T00:00:00+00:00', '2026-12-01T00:00:00+00:00')",
                    (state, json.dumps({"task": task_id, "job": "judge", "request": "ab", "inputs": {"head": HEAD}} | data)))
    old.commit()
    old.close()

    store = Store(path)
    read = {task.id: (task.stage, task.ending, task.last_judge_run, task.check) for task in store.tasks()}
    no_check = CheckOutcome(CheckState.NO_CHECK, None, None)
    assert read == {
        "t1": (TaskStage.ENDED, TaskEnding.VAULT_RUN_ENDED_WITHOUT_RESULT, JudgeRunState.NOT_RUN, no_check),
        "t2": (TaskStage.ENDED, TaskEnding.VAULT_JOB_FAILED, JudgeRunState.NOT_RUN, no_check),
        "t3": (TaskStage.ENDED, TaskEnding.RESULT, JudgeRunState.NOT_RUN, no_check),
        "t4": (TaskStage.JUDGED, TaskEnding.NOT_ENDED, JudgeRunState.RESULT_READ, POSTED_FAILURE),
        "t5": (TaskStage.JUDGED, TaskEnding.NOT_ENDED, JudgeRunState.RESULT_READ,
               CheckOutcome(CheckState.CERTIFICATE_REJECTED, "failure", None)),
        "t6": (TaskStage.JUDGED, TaskEnding.NOT_ENDED, JudgeRunState.RESULT_READ,
               CheckOutcome(CheckState.CHECK_NOT_POSTED, None, CheckNotPostedReason.NOT_INSTALLED)),
        "t7": (TaskStage.JUDGED, TaskEnding.NOT_ENDED, JudgeRunState.RESULT_READ, POST_FAILED),
        "t8": (TaskStage.SEALED, TaskEnding.NOT_ENDED, JudgeRunState.NOT_RUN, no_check),
        "t9": (TaskStage.JUDGING, TaskEnding.NOT_ENDED, JudgeRunState.NOT_RUN, no_check),
        "t10": (TaskStage.JUDGING, TaskEnding.NOT_ENDED, JudgeRunState.RESULT_READ,
                CheckOutcome(CheckState.POSTED, "success", None)),
        "t11": (TaskStage.ENDED, TaskEnding.VAULT_JOB_FAILED, JudgeRunState.VAULT_JOB_FAILED, no_check),
    }
    # A judge job the old server queued gives back the stage its task had: Judged when it already had a verdict.
    unfinished = {job.data["task"]: job.data["returns_to"] for job in store.jobs() if job.state in (JobState.QUEUED, JobState.RUNNING)}
    assert unfinished == {"t9": TaskStage.SEALED, "t10": TaskStage.JUDGED}
    # A task from before the agreed shape had no proposal.
    assert {task.shape for task in store.tasks()} == {""}
    # Opening the database again changes nothing.
    assert {task.id: task for task in Store(path).tasks()} == {task.id: task for task in store.tasks()}


def test_a_line_naming_no_task_of_the_repo_gets_one_failure_check_per_head_and_no_judge_run(relay):
    relay.start()
    space_task = new_task(relay, connector_token(relay, "bo", SPACE), SPACE)
    unknown = "t20260101-999"

    assert relay.deliver("pull_request", pull_request(f"Blamingo-Task: {unknown}")) == (202, {"result": "Accepted"})
    [not_found] = completed_checks_on(relay.github, HELLO, HEAD, 1)
    assert not_found["conclusion"] == "failure"
    assert "not found" in not_found["output"]["title"]
    assert f"    {unknown}\n" in not_found["output"]["summary"]
    # Another id on the same head, and the same line again as an edit, post no second check.
    assert relay.deliver("pull_request", pull_request(f"Blamingo-Task: {space_task}"))[0] < 300
    assert relay.deliver("pull_request", pull_request(f"Blamingo-Task: {unknown}") | {"action": "edited"})[0] < 300
    # A task of another repo, named on a new head, is not found either.
    assert relay.deliver("pull_request", pushed(pull_request(f"Blamingo-Task: {space_task}"), OTHER_HEAD))[0] == 202
    [elsewhere] = completed_checks_on(relay.github, HELLO, OTHER_HEAD, 1)
    assert "not found" in elsewhere["output"]["title"] and f"    {space_task}\n" in elsewhere["output"]["summary"]
    # A pull request from a fork gets nothing, so it cannot learn which task ids exist.
    from_fork = pull_request("Blamingo-Task: t20260101-998")
    from_fork["pull_request"]["head"]["repo"] = {"full_name": "mallory/Hello-World", "fork": True}
    assert relay.deliver("pull_request", from_fork) == (200, {"result": "Ignored"})
    wait_for(lambda: all(job.state is JobState.SUCCEEDED for job in relay.store().jobs(repo=HELLO)), "every job to end")
    assert len(checks_on(relay.github, HELLO, HEAD)) == 1
    assert relay.github.dispatched("judge") == []
    assert [job.kind for job in relay.store().jobs(repo=HELLO)] == [JobKind.NOTICE_CHECK] * 2


def test_a_judge_run_gets_the_replies_fixture_of_the_tasks_token_on_both_paths(relay):
    relay.github.vault_results["judge"] = judged("Passed", with_signing_key(relay))
    relay.start()
    with_fixture = connector_token(relay, "ann", HELLO, "--replies-fixture", "bank-replies.json")
    from_connector = sealed_task(relay, with_fixture)
    change = {"head": HEAD, "agent": "claude-code", "model": "claude-opus-5-5"}
    assert call(relay, with_fixture, "POST", f"/connector/tasks/{from_connector}/changes", change)[0] == 202
    wait_for_stage(relay, with_fixture, from_connector, "Judged")
    without_fixture = connector_token(relay, "bo", HELLO)
    from_pull_request = sealed_task(relay, without_fixture)
    assert relay.deliver("pull_request", pull_request(f"Blamingo-Task: {from_pull_request}"))[0] == 202
    wait_for_stage(relay, without_fixture, from_pull_request, "Judged")
    assert [(judge["task"], judge["replies_fixture"]) for judge in relay.github.dispatched("judge")] == [
        (from_connector, "bank-replies.json"), (from_pull_request, "")]


STAMP = "2026-12-01T00:00:00+00:00"


def judge_job_data(task: str, request: str, head: str, **more) -> dict:
    inputs = {"task": task, "request": request, "head": head, "agent": "claude-code", "model": "claude-opus-5-5",
              "replies_fixture": ""}
    return {"task": task, "job": "judge", "request": request, "inputs": inputs, **more}


def test_an_old_database_whose_checks_were_neutral_opens_and_its_unfinished_judge_job_ends(relay):
    """A server before decision 213 posted `neutral` for verdicts such as CouldNotRun and kept it in the job's data."""
    relay.state.mkdir(parents=True)
    old = sqlite3.connect(relay.state / "server.sqlite3")
    old.executescript(STORE_SCHEMA)
    for task_id, stage, result in (("t20261201-1", "Judged", {"state": "CouldNotRun", "task": "t20261201-1"}),
                                   ("t20261201-2", "Judging", {"state": "Sealed", "task": "t20261201-2"})):
        old.execute("INSERT INTO tasks VALUES (?, ?, 'ann', '', ?, ?, 'judge CouldNotRun', ?, ?)",
                    (task_id, HELLO, stage, json.dumps(result), STAMP, STAMP))
    neutral = {"state": "Posted", "check_run_id": 1, "conclusion": "neutral"}
    judged_result = {"state": "CouldNotRun", "task": "t20261201-2"}
    for state, data in (("Succeeded", judge_job_data("t20261201-1", "r1", HEAD, check=neutral)),
                        ("Running", judge_job_data("t20261201-2", "r2", HEAD, check=neutral, result=judged_result))):
        old.execute("INSERT INTO jobs (kind, repo, installation_id, state, detail, data, created_at, changed_at) "
                    "VALUES ('Vault', ?, 0, ?, '', ?, ?, ?)", (HELLO, state, json.dumps(data), STAMP, STAMP))
    # The second job's every step succeeded before its server stopped.
    for step in ("Dispatch", "WaitForRun", "ReadResult", "PostSealedCheck"):
        old.execute("INSERT INTO job_steps (job_id, name, attempt, state, detail, started_at, ended_at) "
                    "VALUES (2, ?, 1, 'Succeeded', '', ?, ?)", (step, STAMP, STAMP))
    old.commit()
    old.close()

    relay.start()
    wait_for(lambda: relay.store().task("t20261201-2").stage is TaskStage.JUDGED, "the old judge job to end")
    neutral_check = CheckOutcome(CheckState.POSTED, "neutral", None)
    assert [(task.last_judge_run, task.check) for task in relay.store().tasks()] == [(JudgeRunState.RESULT_READ, neutral_check)] * 2
    assert relay.cli("tasks").returncode == 0


def judged_task_stopped(relay, signing_key: str) -> str:
    """A task Judged through a linked pull request, which installs the app on the repo; the server is stopped after."""
    relay.github.vault_results["judge"] = judged("Passed", signing_key)
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    assert relay.deliver("pull_request", pull_request(f"Blamingo-Task: {task}"))[0] == 202
    wait_for_stage(relay, token, task, "Judged")
    relay.stop()
    return task


def failed_judge_job(store: Store, task: str, request: str, head: str) -> int:
    job_id = store.add_job(JobKind.VAULT, HELLO, 0, judge_job_data(task, request, head, returns_to="Judged"))
    store.transition(job_id, Transition.START)
    store.transition(job_id, Transition.FAIL, "step ReadResult failed")
    return job_id


def notice(store: Store, task: str, head: str, judge_job: int) -> int:
    return store.add_job(JobKind.NOTICE_CHECK, HELLO, 1, {"notice": "JudgeRunFailed", "head_sha": head, "task": task,
                                                          "failure": "VaultJobFailed", "judge_job": judge_job})


def test_a_failure_notice_for_a_head_that_a_later_judge_run_has_is_superseded(relay):
    task = judged_task_stopped(relay, with_signing_key(relay))
    store = relay.store()
    failed = failed_judge_job(store, task, "r1", HEAD)
    # The same head was queued again before the notice of the failed run ran.
    assert store.move_task(task, frozenset({TaskStage.JUDGED}), TaskStage.JUDGING, "judge queued")
    store.add_job(JobKind.VAULT, HELLO, 0, judge_job_data(task, "r2", HEAD, returns_to="Judged"))
    notice_id = notice(store, task, HEAD, failed)

    relay.start()
    wait_for(lambda: relay.store().job(notice_id).state == "Superseded", "the notice to be superseded")
    wait_for(lambda: relay.store().task(task).stage is TaskStage.JUDGED, "the later judge run to end")
    assert not [run for run in checks_on(relay.github, HELLO, HEAD) if run["output"]["title"].startswith(COULD_NOT_JUDGE)]


def test_the_notice_of_the_latest_failed_judge_run_sets_the_tasks_check(relay):
    task = judged_task_stopped(relay, with_signing_key(relay))
    store = relay.store()
    first, second = failed_judge_job(store, task, "r1", HEAD), failed_judge_job(store, task, "r2", OTHER_HEAD)
    store.record_judge_run(task, JudgeRunState.VAULT_JOB_FAILED, CheckOutcome(CheckState.QUEUED, None, None))
    first_notice, second_notice = notice(store, task, HEAD, first), notice(store, task, OTHER_HEAD, second)
    # One worker takes the notices in order, and the first cannot complete its check run.
    relay.env["BLAMINGO_SERVER_WORKERS"] = "1"
    relay.github.answers_to_garble[("PATCH", "")] = 3

    relay.start()
    wait_for(lambda: relay.store().job(second_notice).state is JobState.SUCCEEDED, "the second notice to end")
    assert relay.store().job(first_notice).state is JobState.FAILED
    # A notice queued by a server before #468 has no `run_time_limit`: not known to have hit it, so `cancelled`.
    assert relay.store().task(task).check == POSTED_CANCELLED


def test_a_failed_vault_job_whose_task_cannot_be_settled_fails_alone_and_the_server_goes_on(relay):
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    store = relay.store()
    # A judge job with no `returns_to`, which no server writes: settling its failure raises.
    assert store.move_task(task, frozenset({TaskStage.SEALED}), TaskStage.JUDGING, "judge queued")
    bad = store.add_job(JobKind.VAULT, HELLO, 0, judge_job_data(task, "r1", HEAD))
    wait_for(lambda: relay.store().job(bad).state is JobState.FAILED, "the job to fail")
    assert relay.process.poll() is None
    wait_for_stage(relay, token, new_task(relay, token), "WaitingForAnswers")


def test_a_job_of_a_kind_this_server_does_not_know_is_skipped(relay):
    relay.state.mkdir(parents=True)
    old = sqlite3.connect(relay.state / "server.sqlite3")
    old.executescript(STORE_SCHEMA)
    old.execute("INSERT INTO jobs (kind, repo, installation_id, state, detail, data, created_at, changed_at) "
                "VALUES ('TaskNotFoundCheck', ?, 1, 'Queued', '', ?, ?, ?)",
                (HELLO, json.dumps({"head_sha": HEAD, "task": "t1"}), STAMP, STAMP))
    old.commit()
    old.close()
    relay.github.vault_results["start"] = ready_for_answers
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    wait_for_stage(relay, token, new_task(relay, token), "WaitingForAnswers")
    [unknown] = [job for job in relay.store().jobs() if job.id == 1]
    assert (unknown.kind, unknown.state) == (JobKind.UNKNOWN, JobState.QUEUED)
    listed = relay.cli("jobs")
    assert listed.returncode == 0, listed.stderr
    assert relay.github.check_runs == {}
