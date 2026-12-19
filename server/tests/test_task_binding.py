"""A task belongs to one pull request, and every check named Blamingo says which task and ticket it is for
(`docs/DECISIONS.md`, decision 229; review of 2026-12-12, A1, A2, A3 and B1)."""

import copy
import json
import sqlite3
import unicodedata

from test_relay import REQUIREMENT, TICKET, call, connector_token, judged, sealed_task, wait_for_stage
from test_sealed_check import pull_request, with_signing_key
from test_server import HELLO, updated_at, wait_for
from test_task_states import LAST_HEAD, OTHER_HEAD, checks_on, pushed

from blamingo_server import sealedcheck
from blamingo_server.states import CheckNotPostedReason, CheckState, JobState, TaskBinding, TaskEnding, TaskStage
from blamingo_server.store import CheckOutcome, Store

CHANGE = {"agent": "claude-code", "model": "claude-opus-5-5"}


def by_task(results: dict):
    """A judge result per task: `results` maps a task id to `judged(...)`."""
    return lambda inputs: results[inputs["task"]](inputs)


def numbered(opened: dict, number: int, head: str) -> dict:
    """Another pull request of the same repo: its own number and head."""
    other = copy.deepcopy(opened)
    other["number"] = other["pull_request"]["number"] = number
    other["pull_request"]["head"]["sha"] = head
    return other


def with_line(opened: dict, description: str, action: str, second: int) -> dict:
    """The same pull request, its description now `description`, as GitHub sends it for `action` a moment later."""
    later = updated_at(opened, second) | {"action": action}
    later["pull_request"]["body"] = description
    return later


def closed(opened: dict, merged: bool, second: int) -> dict:
    later = updated_at(opened, second) | {"action": "closed"}
    later["pull_request"] |= {"state": "closed", "merged": merged}
    return later


def done(relay, head: str, count: int) -> list[dict]:
    """The completed checks named Blamingo on `head`, oldest first, once there are `count`."""
    def reached():
        runs = [run for run in checks_on(relay.github, HELLO, head) if run.get("status") == "completed"]
        return runs if len(runs) >= count else None
    return wait_for(reached, f"{count} completed Blamingo checks on {head}")


def idle(relay) -> None:
    wait_for(lambda: all(job.state not in (JobState.QUEUED, JobState.RUNNING) for job in relay.store().jobs()),
             "every job to end")


def names_task_and_ticket(check: dict, task: str) -> None:
    """The check's summary opens with the task and the ticket's first line, and shows the whole ticket and the sealed
    behaviour as indented code."""
    summary = check["output"]["summary"]
    assert summary.startswith(f"This check is for task {task}. The first line of its ticket:\n\n    {TICKET}\n\n")
    assert f"as sealed:\n\n    {TICKET}\n" in summary
    assert f"    r1 (Stated): {REQUIREMENT}" in summary


def test_a_pull_request_whose_line_is_edited_to_another_task_is_not_judged_for_it_and_edited_back_shows_its_own_verdict(relay):
    key = with_signing_key(relay)
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    own, other = sealed_task(relay, token), sealed_task(relay, token)
    relay.github.vault_results["judge"] = by_task({own: judged("Failed", key, failed=(REQUIREMENT,)),
                                                    other: judged("Passed", key)})
    opened = pull_request(f"Blamingo-Task: {own}")
    assert relay.deliver("pull_request", opened)[0] == 202
    [first] = done(relay, opened["pull_request"]["head"]["sha"], 1)
    assert first["conclusion"] == "failure"
    names_task_and_ticket(first, own)

    # The coding agent edits the line to name an older task whose suite would pass.
    assert relay.deliver("pull_request", with_line(opened, f"Blamingo-Task: {other}", "edited", 1)) == (202, {"result": "Accepted"})
    second = done(relay, first["head_sha"], 2)[-1]
    assert second["conclusion"] == "failure"
    names_task_and_ticket(second, own)
    assert f"    {other}\n" in second["output"]["summary"]
    assert [judge["task"] for judge in relay.github.dispatched("judge")] == [own]
    assert relay.store().task(other).binding.state is TaskBinding.UNBOUND

    # Edited back, the head's newest check is its own task's verdict again, with no new judge run.
    assert relay.deliver("pull_request", with_line(opened, f"Blamingo-Task: {own}\n", "edited", 2))[0] == 202
    third = done(relay, first["head_sha"], 3)[-1]
    assert (third["conclusion"], third["output"]["title"]) == ("failure", "Failed: 1 behaviour failed")
    names_task_and_ticket(third, own)
    idle(relay)
    assert len(relay.github.dispatched("judge")) == 1
    assert len(checks_on(relay.github, HELLO, first["head_sha"])) == 3


def test_a_task_bound_to_one_pull_request_is_not_judged_for_another_and_ends_when_its_pull_request_is_merged_or_closed(relay):
    key = with_signing_key(relay)
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    old, new = sealed_task(relay, token), sealed_task(relay, token)
    relay.github.vault_results["judge"] = by_task({old: judged("Passed", key), new: judged("Failed", key, failed=(REQUIREMENT,))})
    old_pr = pull_request(f"Blamingo-Task: {old}")
    assert relay.deliver("pull_request", old_pr)[0] == 202
    assert done(relay, old_pr["pull_request"]["head"]["sha"], 1)[0]["conclusion"] == "success"
    wait_for_stage(relay, token, old, "Judged")
    assert relay.store().task(old).binding.number == 2

    # Another pull request names the passed task: it is not judged, and its check says whose task it is.
    new_pr = numbered(pull_request(f"Unrelated work.\n\nBlamingo-Task: {old}"), 99, OTHER_HEAD)
    assert relay.deliver("pull_request", new_pr) == (202, {"result": "Accepted"})
    [borrowed] = done(relay, OTHER_HEAD, 1)
    assert borrowed["conclusion"] == "failure"
    names_task_and_ticket(borrowed, old)
    assert "pull request #2" in borrowed["output"]["summary"]
    assert [judge["task"] for judge in relay.github.dispatched("judge")] == [old]

    # The old pull request is merged: its task ends, and reopening it does not bring the task back.
    assert relay.deliver("pull_request", closed(old_pr, True, 1)) == (202, {"result": "Accepted"})
    ended = wait_for_stage(relay, token, old, "Ended")
    assert ended["ending"] == TaskEnding.PULL_REQUEST_MERGED
    assert relay.deliver("pull_request", with_line(old_pr, f"Blamingo-Task: {old}", "reopened", 2))[0] == 202
    reopened = done(relay, old_pr["pull_request"]["head"]["sha"], 2)[-1]
    assert reopened["conclusion"] == "failure" and "ended" in reopened["output"]["title"]
    assert relay.store().task(old).stage is TaskStage.ENDED
    assert call(relay, token, "POST", f"/connector/tasks/{old}/changes", {"head": LAST_HEAD, **CHANGE})[0] == 409

    # The other pull request now names its own task, which binds to it; closed unmerged, that task ends too.
    assert relay.deliver("pull_request", with_line(new_pr, f"Blamingo-Task: {new}", "edited", 3))[0] == 202
    judged_new = done(relay, OTHER_HEAD, 2)[-1]
    assert judged_new["output"]["title"] == "Failed: 1 behaviour failed"
    names_task_and_ticket(judged_new, new)
    wait_for_stage(relay, token, new, "Judged")
    assert relay.deliver("pull_request", closed(new_pr, False, 4)) == (202, {"result": "Accepted"})
    assert wait_for_stage(relay, token, new, "Ended")["ending"] == TaskEnding.PULL_REQUEST_CLOSED
    # A pull request bound to no task that closes changes nothing.
    assert relay.deliver("pull_request", closed(numbered(pull_request("No line."), 7, LAST_HEAD), True, 5)) == (
        200, {"result": "Ignored"})


def test_a_pass_of_another_task_judged_by_the_connector_on_a_pull_requests_head_posts_nothing_on_it(relay):
    key = with_signing_key(relay)
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    own, easy = sealed_task(relay, token), sealed_task(relay, token)
    relay.github.vault_results["judge"] = by_task({own: judged("Failed", key, failed=(REQUIREMENT,)), easy: judged("Passed", key)})
    opened = pull_request(f"Blamingo-Task: {own}")
    head = opened["pull_request"]["head"]["sha"]
    assert relay.deliver("pull_request", opened)[0] == 202
    assert done(relay, head, 1)[0]["conclusion"] == "failure"

    # The agent has a trivial task judged on the same head through the connector.
    assert call(relay, token, "POST", f"/connector/tasks/{easy}/changes", {"head": head, **CHANGE}) == (202, {"stage": "Judging"})
    assert wait_for_stage(relay, token, easy, "Judged")["result"]["state"] == "Passed"
    wait_for(lambda: relay.store().task(easy).check.state is not CheckState.NO_CHECK, "the easy task's check to settle")
    assert relay.store().task(easy).check == CheckOutcome(CheckState.CHECK_NOT_POSTED, None, CheckNotPostedReason.NO_PULL_REQUEST)
    idle(relay)
    assert [run["conclusion"] for run in checks_on(relay.github, HELLO, head)] == ["failure"]


def test_a_verdict_judged_before_any_pull_request_is_posted_when_a_pull_request_binds_the_task_with_no_new_attempt(relay):
    key = with_signing_key(relay)
    relay.github.vault_results["judge"] = judged("Passed", key)
    relay.start()
    relay.store().install_repo(HELLO, 1)
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    assert call(relay, token, "POST", f"/connector/tasks/{task}/changes", {"head": OTHER_HEAD, **CHANGE})[0] == 202
    wait_for_stage(relay, token, task, "Judged")
    wait_for(lambda: relay.store().task(task).check.state is not CheckState.NO_CHECK, "the check to settle")
    assert relay.store().task(task).check.reason is CheckNotPostedReason.NO_PULL_REQUEST
    assert checks_on(relay.github, HELLO, OTHER_HEAD) == []

    opened = numbered(pull_request(f"Blamingo-Task: {task}"), 4, OTHER_HEAD)
    assert relay.deliver("pull_request", opened) == (202, {"result": "Accepted"})
    [posted] = done(relay, OTHER_HEAD, 1)
    assert posted["conclusion"] == "success"
    names_task_and_ticket(posted, task)
    wait_for(lambda: relay.store().task(task).check == CheckOutcome(CheckState.POSTED, "success", None), "the task's check")
    # The same head again posts nothing more.
    assert relay.deliver("pull_request", with_line(opened, f"Blamingo-Task: {task}\n", "edited", 1))[0] < 300
    idle(relay)
    assert len(checks_on(relay.github, HELLO, OTHER_HEAD)) == 1 and len(relay.github.dispatched("judge")) == 1

    # A pull request that names a task whose connector judge run is still going on waits for it, then gets its verdict.
    second = sealed_task(relay, token)
    relay.github.hold_runs = True
    assert call(relay, token, "POST", f"/connector/tasks/{second}/changes", {"head": LAST_HEAD, **CHANGE})[0] == 202
    wait_for(lambda: len(relay.github.dispatched("judge")) == 2, "the second judge run")
    assert relay.deliver("pull_request", numbered(pull_request(f"Blamingo-Task: {second}"), 5, LAST_HEAD))[0] == 202
    relay.github.release_runs()
    assert done(relay, LAST_HEAD, 1)[0]["conclusion"] == "success"
    idle(relay)
    assert len(checks_on(relay.github, HELLO, LAST_HEAD)) == 1 and len(relay.github.dispatched("judge")) == 2
    assert relay.store().task(second).binding.number == 5


def test_a_bound_tasks_verdict_is_posted_only_on_its_own_pull_requests_head(relay):
    key = with_signing_key(relay)
    relay.github.vault_results["judge"] = judged("Passed", key)
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    own, borrowed = sealed_task(relay, token), sealed_task(relay, token)
    opened = pull_request(f"Blamingo-Task: {own}")
    head = opened["pull_request"]["head"]["sha"]
    assert relay.deliver("pull_request", opened)[0] == 202
    assert done(relay, head, 1)[0]["conclusion"] == "success"
    # The check is posted before the judge job moves the task to Judged, and a change is taken only once it is.
    wait_for_stage(relay, token, own, "Judged")

    # The connector judges a commit that is not the pull request's head: the verdict is kept and not posted.
    assert call(relay, token, "POST", f"/connector/tasks/{own}/changes", {"head": OTHER_HEAD, **CHANGE})[0] == 202
    wait_for(lambda: len(relay.github.dispatched("judge")) == 2 and relay.store().task(own).stage is TaskStage.JUDGED,
             "the connector's judge run")
    wait_for(lambda: relay.store().task(own).check.reason is CheckNotPostedReason.NOT_HEAD_OF_PULL_REQUEST, "the check")
    assert checks_on(relay.github, HELLO, OTHER_HEAD) == []

    # A second pull request on the same commit, bound to another task, gets a failure instead of that task's pass.
    assert relay.deliver("pull_request", numbered(pull_request(f"Blamingo-Task: {borrowed}"), 8, head))[0] == 202
    shared = done(relay, head, 2)[-1]
    assert shared["conclusion"] == "failure"
    assert shared["output"]["title"] == "This commit is the head of another Blamingo task's pull request"
    names_task_and_ticket(shared, borrowed)
    assert f"pull request #2, which belongs to task {own}" in shared["output"]["summary"]
    wait_for(lambda: relay.store().task(borrowed).check.state is CheckState.HEAD_OF_ANOTHER_TASK, "the shared head's check")


RIGHT_TO_LEFT, POP = chr(0x202E), chr(0x202C)
HOSTILE = ("Fix the parser\n```\n</code></pre><details open>@octocat closes #1 [x](https://example.com)\n"
           "~~~\n\tindented\r\nnext " + RIGHT_TO_LEFT + "evil" + POP + " line\n\n<!-- -->")


def test_the_ticket_and_behaviours_are_shown_as_inert_code_and_a_long_one_is_cut_within_githubs_limit():
    behaviours = [{"name": "r1", "basis": "Stated", "text": "``` closes #2\n@octocat"}, "odd", {"name": 7}]
    base = sealedcheck.task_not_found_check("x")
    for ticket in (HOSTILE, HOSTILE + "\n" * 30_000 + "é" * 20_000):
        check = sealedcheck.about_task(base, "t20261212-3", ticket, behaviours)
        summary = check.summary
        assert check.title == base.title
        assert len(summary.encode()) <= sealedcheck.OUTPUT_MAX_BYTES
        assert summary.startswith("This check is for task t20261212-3. The first line of its ticket:\n\n    Fix the parser\n\n")
        # Every text from outside is on a line indented by four spaces, after a blank line, so nothing ends the block.
        outside = ("```", "<details", "@octocat", "closes #", "](", "~~~", "<!--", RIGHT_TO_LEFT, "é")
        for line in summary.split("\n"):
            if any(marker in line for marker in outside):
                assert line.startswith("    "), line
        assert "\r" not in summary and not any(unicodedata.category(c) == "Cf" for c in summary)
    assert "    r1 (Stated): ``` closes #2 @octocat" in sealedcheck.about_task(base, "t1", HOSTILE, behaviours).summary
    assert "The rest is not shown" in summary and summary.endswith("\n")


OLD_TASKS = ("CREATE TABLE tasks (id TEXT PRIMARY KEY, repo TEXT NOT NULL, person TEXT NOT NULL, replies_fixture TEXT NOT "
             "NULL, stage TEXT NOT NULL, result TEXT NOT NULL, detail TEXT NOT NULL, created_at TEXT NOT NULL, changed_at "
             "TEXT NOT NULL)")
OLD_WAITING_HEADS = ("CREATE TABLE waiting_heads (task TEXT PRIMARY KEY REFERENCES tasks(id), head TEXT NOT NULL, agent TEXT "
                     "NOT NULL, model TEXT NOT NULL, received_at TEXT NOT NULL)")


def test_tasks_of_a_database_from_before_binding_are_unbound_and_a_head_that_waited_there_is_dropped(tmp_path):
    path = tmp_path / "server.sqlite3"
    old = sqlite3.connect(path)
    old.execute(OLD_TASKS)
    old.execute(OLD_WAITING_HEADS)
    stamp = "2026-12-01T00:00:00+00:00"
    for task_id, stage in (("t1", "Judged"), ("t2", "Judging")):
        old.execute("INSERT INTO tasks VALUES (?, 'o/r', 'ann', '', ?, ?, '', ?, ?)",
                    (task_id, stage, json.dumps({"state": "Passed"}), stamp, stamp))
    old.execute("INSERT INTO waiting_heads VALUES ('t2', ?, 'claude-code', 'm', ?)", (OTHER_HEAD, stamp))
    old.commit()
    old.close()

    store = Store(path)
    assert {task.id: (task.stage, task.binding.state, task.binding.number) for task in store.tasks()} == {
        "t1": (TaskStage.JUDGED, TaskBinding.UNBOUND, None), "t2": (TaskStage.JUDGING, TaskBinding.UNBOUND, None)}
    assert store.take_waiting_head("t2") is None
    assert {task.id: task for task in Store(path).tasks()} == {task.id: task for task in store.tasks()}


def test_a_push_to_a_bound_pull_request_while_its_task_is_judged_is_judged_next_for_it(relay):
    relay.github.vault_results["judge"] = judged("Passed", with_signing_key(relay))
    relay.start()
    token = connector_token(relay, "ann", HELLO)
    task = sealed_task(relay, token)
    opened = pull_request(f"Blamingo-Task: {task}")
    relay.github.hold_runs = True
    assert relay.deliver("pull_request", opened)[0] == 202
    wait_for(lambda: relay.github.dispatched("judge"), "the first judge run")
    assert relay.deliver("pull_request", pushed(opened, OTHER_HEAD))[0] == 202
    relay.github.release_runs()
    assert done(relay, OTHER_HEAD, 1)[0]["conclusion"] == "success"
    assert [judge["head"] for judge in relay.github.dispatched("judge")] == [opened["pull_request"]["head"]["sha"], OTHER_HEAD]
    assert relay.store().task(task).binding.head == OTHER_HEAD
