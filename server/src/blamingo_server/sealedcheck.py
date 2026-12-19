"""The check named Blamingo for a change the sealed suite judged, and the link from a pull request to its task.

The certificate is checked with the auditor's own `certificate.verify`, so there is one verifier.

A `pull_request` delivery, `opened`, `synchronize` or `edited`, whose description links a task dispatches `judge.yml`
for the head only when the task belongs to the pull request's repo and its stage is Sealed or Judged; the stage is
checked and moved to Judging in the delivery's transaction, so a second delivery while the judge runs dispatches
nothing. A link to no task of the repo gets `task_not_found_check`, a link to an ended task `task_ended_check`, and a
judge run that failed before it had a result, or whose result judged nothing, `run_failed_check`. Every check here is
`success` only for a Passed verdict whose certificate verifies and records no rule of the ticket that did not hold on
the change's code (`docs/DECISIONS.md`, decision 213; review of 2026-12-12, A16: that is `action_required`). A run that ended
without a verdict on the code is `could_not_judge_check`, `timed_out` or `cancelled`, never a plain `failure` (#468),
and so is a verified CouldNotRun or TimedOut whose signed cause is the setup's (#472), a result that is a fault of
the job (JUDGE_JOB_FAULTS, #596), and a result whose certificate could not be checked because the vault's public
signing key could not be read (#670); every other outcome is `failure`. Such a pull request gets no earlier review check;
one with no link gets it as before.
Re-run on a check named Blamingo of a head that a judge job had judges that head again (`webhook._judge_to_run_again`).
A task belongs to one pull request (decision 229, `webhook._judge_linked`): a link to a task of another pull request
gets `task_of_another_pull_request_check`, a bound pull request whose line names another task
`pull_request_of_another_task_check`, and a verdict on a head that another task's pull request has too
`head_of_another_task_check`. Every check but the not-found one names its task and ticket (`about_task`).
"""

import dataclasses
import json
import re
import unicodedata
from dataclasses import dataclass
from enum import StrEnum

from blamingo_auditor import certificate
from blamingo_auditor.jobs import RulesOnInputs

from .states import (
    AGREED_SHAPE_MISSING,
    ATTEMPT_GIVEN_BACK,
    CAP_REACHED,
    FEEDBACK_WITHHELD,
    JUDGE_ENDINGS,
    JUDGE_JOB_FAULTS,
    JUDGED_NOTHING,
    CheckConclusion,
    CheckState,
    RunTimeLimit,
    VaultJobFailure,
)

UNKNOWN = "unknown"
COULD_NOT_JUDGE_TITLE = "Blamingo could not judge this change: "
RE_RUN_SPENDS = ("Re-run on this check judges this change again while it is the task's latest judged change. A judge run "
                 "spends one of the task's attempts, unless the vault gives it back because the run ended for a fault "
                 "of its setup that the change cannot cause.")
# A CouldNotRun or TimedOut of an auditor before #472 names no cause, so it is not told from a fault of the setup; it
# is `failure`, since a syntax error, a removed function or a missing import in the change makes the sealed tests fail
# to collect, and code that never ends stops them at their limit (#471). Its title says what usually causes it.
FAILURE_TITLES = {
    "CouldNotRun": "CouldNotRun: the sealed tests could not run on this change, usually an import or syntax error in it",
    "TimedOut": "TimedOut: the sealed tests did not finish on this change, usually code in it that does not finish",
}
# The causes (the auditor's `verdict.VerdictCause`) of a CouldNotRun or TimedOut that are the change's doing, since the
# seal ran the same suite on the base: `failure`, titled with the cause (#472). A dependency the change adds is the
# change's: the image is built from the base's lock files, and the change must not choose what is installed where the
# vault's keys are, so it lands in the base first.
CHANGE_CAUSES = {
    "CollectionFailedOnChange": "the sealed tests could not be collected on this change: a syntax error, a missing "
                                "name or import, or a dependency the base's image lacks",
    "CollectionTimeLimit": "the change's code did not answer within one request's time limit while the sealed tests "
                           "were collected, such as an import that is slow or does not finish",
    "TestSkippedOnChange": "a sealed test was skipped on this change and none failed",
    "TestsTimeLimit": "the sealed tests did not finish within their own time limit on this change",
}
# The causes that are the setup's doing: `could_not_judge_check`, `cancelled`, titled with the cause (#472).
SETUP_CAUSES = {
    "SubjectDidNotStart": "the process that runs the change's code did not start, a fault of the judge's setup such as "
                          "its image",
    "WireBroken": "the process that runs the change's code stopped answering the judge while the sealed tests were "
                  "collected; a container that is killed does this, and so does a change that exits or writes on the "
                  "judge's wire while it is imported, and the judge cannot tell these apart",
    "WorkspaceUnusable": "the change's workspace could not be copied to be tested",
    "TestFilePathRefused": "the judge's runner refused the path of a sealed test file",
    "RunnerFault": "the judge's test runner failed",
    # A correct worker pool can do it, and one process would serve it, so it is never the change's (#625).
    "CallbacksBeyondLimit": "the change called the sealed tests' functions from more of its own threads at once than "
                            "the judge serves, or such a call still ran after its test ended and could not be "
                            "stopped, so the judge did not run the later tests",
}
# What each of JUDGE_JOB_FAULTS means: `job_fault_check`, `cancelled`, titled with the state (#596).
JOB_FAULTS = {
    "WorkspaceChangedDuringRun": "the judge's copy of this change's workspace, or of the base's, changed while the "
                                 "sealed tests ran, so the judge cannot say which code it tested and issued no "
                                 "certificate; the vault's runners run the change's code on a copy, so the judge's "
                                 "host changed it",
    "TaskCannotBeRead": "the vault's record of the task does not open with the vault's keys",
    "SuiteCannotBeOpened": "the task's sealed suite does not open with the vault's keys",
    "SuiteOfAnotherTask": "the sealed suite the task's record names was sealed for another task",
    "VaultUnusable": "a file or folder of the vault could not be read or written",
}
# A failed run's head is not taken as judged, so an edit of the description judges it again; a run that has a result
# made its head the task's last judged head, and an edit then only posts that run's check again (decision 229).
JUDGE_AGAIN = "push a commit, edit this pull request's description, or press Re-run on this check"
JUDGE_AGAIN_AFTER_A_RESULT = "push a commit, or press Re-run on this check"
SIGNING_KEY_NOT_READ = "SigningKeyNotRead"
NO_CAUSE = "NotGiven"
# The judge's result key that names, for AgreedShapeMissing, each agreed name the change lacks or has with another
# signature: a list of `{"name", "difference", "detail"}`, `difference` a named state and `detail` one sentence on what
# differs (#352, section 7).
SHAPE_MISSING_KEY = "shape_missing"
# GitHub refuses a check run whose `output.summary` or `output.text` is longer than 65535 characters (REST API, check
# runs). It does not say how it counts them, so the server counts bytes of UTF-8, never fewer than characters.
OUTPUT_MAX_BYTES = 65_535
# The first line of a ticket shown at the start of a check's summary; the whole ticket comes after.
FIRST_LINE_MAX_CHARS = 300
CONCLUSIONS = {"Passed": CheckConclusion.SUCCESS, "Failed": CheckConclusion.FAILURE}
# The judge's result keys of the review of 2026-12-12, A16: `rules_on_inputs`, the auditor's `jobs.RulesOnInputs` by
# name, and `rules_not_held`, a list of `{"behaviour", "rule", "function", "inputs"}`, each input
# `{"arguments", "answer"}`. A check shows the first INPUTS_SHOWN inputs of each rule.
RULES_ON_INPUTS_KEY = "rules_on_inputs"
RULES_NOT_HELD_KEY = "rules_not_held"
INPUTS_SHOWN = 5
LINE = re.compile(r"^[ \t]*(Blamingo-Task|Blamingo-Agent|Blamingo-Model):[ \t]*(.*?)[ \t]*$", re.MULTILINE)


class LinkState(StrEnum):
    LINKED = "Linked"
    # The description has no `Blamingo-Task:` line, so the pull request gets the earlier review check.
    NOT_LINKED = "NotLinked"


@dataclass(frozen=True)
class PullRequestLink:
    state: LinkState
    # The fields below are empty unless LINKED.
    task: str
    agent: str
    model: str


@dataclass(frozen=True)
class SealedCheck:
    state: CheckState
    conclusion: CheckConclusion
    title: str
    summary: str
    text: str


def pull_request_link(description: str) -> PullRequestLink:
    """The task a pull request's description links to, by a line `Blamingo-Task: <task>`.

    `agent` and `model` come from the lines `Blamingo-Agent:` and `Blamingo-Model:`, and are `unknown` when a line is
    missing. A description with no `Blamingo-Task:` line is NOT_LINKED.
    """
    lines: dict[str, str] = {}
    for key, value in LINE.findall(description.replace("\r\n", "\n")):
        lines.setdefault(key, value)
    if "Blamingo-Task" not in lines:
        return PullRequestLink(LinkState.NOT_LINKED, "", "", "")
    return PullRequestLink(LinkState.LINKED, lines["Blamingo-Task"], lines.get("Blamingo-Agent") or UNKNOWN,
                           lines.get("Blamingo-Model") or UNKNOWN)


def sealed_check(result: dict, signing_public_pem: str, repo: str, head: str, task: str) -> SealedCheck:
    """The check for a judge's open result on the pull request's head.

    The certificate verifies when `certificate.verify` with `signing_public_pem` says Valid, it names this `repo`,
    `head` as `head_commit` and `task` as `ticket_id`, its `verdict` is the result's (`_verdict`), and its `cause` is
    the result's `cause` (NotGiven for a result with none). Then the state is Posted and the conclusion `success` for
    Passed and `failure` for every other state, titled with the state, except a verdict CouldNotRun or TimedOut, also
    under FeedbackWithheld, whose cause is in SETUP_CAUSES, which is `could_not_judge_check`, `cancelled`, titled with
    the cause; one whose cause is in CHANGE_CAUSES is titled with the cause, and one with no cause with FAILURE_TITLES.
    A Passed verdict whose result names RuleDidNotHold is `rule_did_not_hold_check`, `action_required`.
    A certificate that is missing or does not verify is CertificateRejected, a `failure` whose title or summary names
    `CertificateRejected`; so is one whose proof records give another RulesOnInputs than the result's
    `rules_on_inputs` (a record `on_inputs` DidNotHold gives RuleDidNotHold, and none gives NoneDidNotHold). A key
    that does not parse is `signing_key_not_read_check`, since nothing was checked. A result that has no certificate
    by its state is `uncertified_check`.
    The summary holds the failed behaviour sentences, the attempts used and left, the unnoticed edits and the proof
    results; the text holds the certificate as JSON. Nothing of a test is shown, since the open result holds none.
    """
    if (shown := uncertified_check(result)) is not None:
        return shown
    try:
        why = _why_rejected(result, signing_public_pem, repo, head, task)
    except KeyNotRead as error:
        return signing_key_not_read_check(result, f"the vault's public signing key does not parse ({error})")
    if why:
        return rejected_check(result, why)
    state, verdict, cause = _state(result), _verdict(result), _cause(result)
    if verdict in FAILURE_TITLES and cause in SETUP_CAUSES:
        return setup_cause_check(result, _cap(_certificate_text(result["certificate"])))
    if state == "Passed" and _rules_on_inputs(result) == RulesOnInputs.RuleDidNotHold:
        return rule_did_not_hold_check(result)
    return SealedCheck(CheckState.POSTED, CONCLUSIONS.get(state, CheckConclusion.FAILURE), _title(result),
                       _cap(_summary(result)), _cap(_certificate_text(result["certificate"])))


def rule_did_not_hold_check(result: dict) -> SealedCheck:
    """The `action_required` check for a Passed verdict whose certificate records a rule of the ticket that did not
    hold on the change's code at the judge's generated inputs (the auditor's `jobs.RulesOnInputs.RuleDidNotHold`).
    The rule's predicate is a model's text, so this is evidence and not proof that the change is wrong: the verdict is
    shown as it is, and the check blocks a required check, as `failure` does, until a person looks. Each rule's
    behaviour, sentence, function and the inputs it did not hold on are text the change or the coding agent shaped,
    so they are shown only in indented code blocks."""
    rules = []
    for entry in _listed(result, RULES_NOT_HELD_KEY):
        if not isinstance(entry, dict):
            rules.append(_code(_plain(" ".join(str(entry).split()))))
            continue
        inputs = entry.get("inputs") if isinstance(entry.get("inputs"), list) else []
        lines = [f"Behaviour: {entry.get('behaviour')}", f"Rule: {entry.get('rule')}"] + [
            f"{entry.get('function')}({', '.join(_json(argument) for argument in shown.get('arguments', []))}) gave "
            f"{_json(shown.get('answer'))}" if isinstance(shown, dict) and isinstance(shown.get("arguments"), list)
            else str(shown)
            for shown in inputs[:INPUTS_SHOWN]
        ]
        rules.append("\n".join(_code(_plain(" ".join(line.split()))) for line in lines))
    named = "\n\n".join(rules) if rules else "The judge's result names none."
    summary = (f"{RulesOnInputs.RuleDidNotHold}: the sealed tests passed this change. Then Blamingo ran the change's "
               "function on inputs it generated, and each rule below, as the auditor's model wrote it in Python, "
               "rejected the function's answer to the inputs shown under it. This is evidence, not proof, that the change breaks "
               "a rule of the ticket, since the model's Python can read the rule wrongly. So Blamingo does not pass this "
               "change unread: where this check is required it blocks a merge, as a failure does, until a person "
               f"looks.\n\nThe rules that did not hold:\n\n{named}\n\n"
               "A person reads each rule and its inputs. If the change is wrong, fix it and push a commit. If the change "
               "is right and the rule was read wrongly, an admin can merge without this check.\n\n" + _summary(result))
    return SealedCheck(CheckState.POSTED, CheckConclusion.ACTION_REQUIRED,
                       "A rule of the ticket did not hold on this change: a person must look", _cap(summary),
                       _cap(_certificate_text(result["certificate"])))


def setup_cause_check(result: dict, text: str) -> SealedCheck:
    """The `cancelled` could-not-judge check for a verified CouldNotRun or TimedOut whose signed cause is in
    SETUP_CAUSES, with `text` as its details. It says whether the vault gave the run's attempt back (`attempt`
    ATTEMPT_GIVEN_BACK, #670) or counted it."""
    verdict, cause = _verdict(result), _cause(result)
    why = (f"The sealed tests' verdict on this change: {verdict}, caused by {cause}. The judge's signed certificate "
           f"names this cause, which means {SETUP_CAUSES[cause]}.")
    if "attempts_used" in result:
        attempts = f"Attempts used: {result['attempts_used']}. Attempts left: {result.get('attempts_left', '-')}."
        if result.get("attempt") == ATTEMPT_GIVEN_BACK:
            why += f" The vault gave this run's attempt back, so it spent none. {attempts}"
        else:
            why += f" The vault counted this run as one of the task's attempts. {attempts}"
    return could_not_judge_check(cause, CheckConclusion.CANCELLED, why, _judged_again(JUDGE_AGAIN_AFTER_A_RESULT), text)


def signing_key_not_read_check(result: dict, why: str) -> SealedCheck:
    """The `cancelled` could-not-judge check for a judge result whose certificate the server could not check, since
    it could not read the vault's public signing key: `why` says how. A fault of the setup, never of the change (#670).
    Its state is SigningKeyNotRead, so an edit of the pull request's description posts the result's check again, with
    no new run (`relay.queue_held_verdict`); a certificate that was checked and does not verify is `rejected_check`."""
    said = (f"{SIGNING_KEY_NOT_READ}: {why}. The vault's judge gave a result for this change, and Blamingo could not "
            "check its certificate, so it does not show that result as the sealed tests' verdict. This is a fault of "
            f"Blamingo's setup, not of the change.\n\nWhat the judge's result says, unconfirmed: {_verdict(result)}.")
    if "attempts_used" in result:
        said += f" Attempts used: {result['attempts_used']}. Attempts left: {result.get('attempts_left', '-')}."
    again = ("Once Blamingo can read the key, edit this pull request's description to post this result's check, with "
             "no new run and no attempt spent. Pushing a commit judges the new change, and Re-run on this check judges "
             "this change again; each spends one of the task's attempts.")
    shown = result.get("certificate")
    checked = could_not_judge_check(SIGNING_KEY_NOT_READ, CheckConclusion.CANCELLED, said, again,
                                    _cap(_certificate_text(shown)) if shown is not None else "")
    return dataclasses.replace(checked, state=CheckState.SIGNING_KEY_NOT_READ)


def uncertified_check(result: dict) -> SealedCheck | None:
    """The check for a judge's result that holds no certificate by its state, so no signing key is needed for it, or
    None when the check rests on the certificate. The vault's CapReached is `cap_reached_check`, the judge's
    AgreedShapeMissing `agreed_shape_missing_check`, and JUDGE_JOB_FAULTS `job_fault_check`."""
    state = _state(result)
    if state == CAP_REACHED:
        return cap_reached_check()
    if state == AGREED_SHAPE_MISSING:
        return agreed_shape_missing_check(result)
    if state in JUDGE_JOB_FAULTS:
        return job_fault_check(result)
    return None


def could_not_judge_check(reason: str, conclusion: CheckConclusion, why: str, again: str, text: str = "") -> SealedCheck:
    """The check for a run that ended with no verdict on the code: `timed_out` or `cancelled`, never a plain
    `failure`, which says the code is wrong (#468). Both block a required check as `failure` does. `reason` is the
    named reason of the title, `why` opens the summary, `again` says whether and how the change is judged again
    (`_judged_again` for a task that goes on), and `text` is the check's details."""
    summary = (f"{why}\n\nBlamingo did not judge this change, so this check says nothing of whether its code is right, "
               f"and where this check is required it blocks a merge as a failure does. {again}\n")
    return SealedCheck(CheckState.POSTED, conclusion, COULD_NOT_JUDGE_TITLE + reason, _cap(summary), text)


def _judged_again(how: str) -> str:
    return f"The task can be judged again: {how}. {RE_RUN_SPENDS}"


def job_fault_check(result: dict) -> SealedCheck:
    """The `cancelled` could-not-judge check for a judge's result in JUDGE_JOB_FAULTS: the vault's job broke, not the
    change (vault-repo/README.md, A run's colour; #596). A state in JUDGE_ENDINGS ended the task, so the check says to
    start a new task once the vault is mended; Re-run on an ended task's check does nothing."""
    state = _state(result)
    why = f"{state}: {JOB_FAULTS[state]}. This is a fault of the vault's judge job, not of the change."
    if "attempts_used" in result:
        why += (f" The vault counted the run as one of the task's attempts. Attempts used: {result['attempts_used']}. "
                f"Attempts left: {result.get('attempts_left', '-')}.")
    if state in JUDGE_ENDINGS:
        again = ("The task has ended, so it judges no more changes and Re-run on this check does nothing: once the "
                 "vault's admin has mended the vault, start a new task with the editor's connector and link this pull "
                 "request to it.")
    else:
        again = _judged_again(JUDGE_AGAIN_AFTER_A_RESULT)
    return could_not_judge_check(state, CheckConclusion.CANCELLED, why, again)


def rejected_check(result: dict, why: str) -> SealedCheck:
    """The `failure` check for a judge result whose certificate is not taken: `why` says what was wrong with it."""
    summary = (f"{CheckState.CERTIFICATE_REJECTED}: {why}\n\n"
               "Blamingo does not show this verdict as the sealed tests' own, since its certificate is not one the vault's "
               "signing key issued for this change.\n\n" + _summary(result, "What the judge's result says, unconfirmed"))
    shown = result.get("certificate")
    return SealedCheck(CheckState.CERTIFICATE_REJECTED, CheckConclusion.FAILURE, f"{CheckState.CERTIFICATE_REJECTED}",
                       _cap(summary), _cap(_certificate_text(shown)) if shown is not None else "")


def cap_reached_check() -> SealedCheck:
    """The `cancelled` could-not-judge check for the vault's CapReached: the task's spend cap is used up, so nothing
    was judged."""
    why = (f"{CAP_REACHED}: the task's spend cap in the vault is used up, so the sealed tests did not run on this "
           "change and no attempt was spent. The task keeps its last verdict.")
    return could_not_judge_check(CAP_REACHED, CheckConclusion.CANCELLED, why,
                                 _judged_again("once the vault's admin raises the cap (`cap_usd_per_task` in "
                                               "`vault.toml`), push a commit, have the coding agent check this change "
                                               "again with the editor's connector, or press Re-run on this check"))


def agreed_shape_missing_check(result: dict) -> SealedCheck:
    """The `failure` check for the judge's AgreedShapeMissing: the change lacks a name of the shape the person agreed
    to, or has it with another signature, so the sealed tests did not run. It is a failure whatever its certificate
    says, so no certificate is needed to post it. Each name the result gives is shown in an indented code block."""
    named = [f"{entry.get('name')} ({entry.get('difference')}): {entry.get('detail')}" if isinstance(entry, dict) else str(entry)
             for entry in _listed(result, SHAPE_MISSING_KEY)]
    names = ("The names it lacks, or has with another signature:\n\n" + "\n".join(_code(" ".join(n.split())) for n in named)
             if named else "The judge's result names none.")
    summary = (f"{AGREED_SHAPE_MISSING}: this change lacks the shape the person agreed to when the task started, so the "
               f"sealed tests did not run on it and no attempt was spent. {names}\n\n"
               "Give each agreed name the agreed signature, then push again.\n")
    return SealedCheck(CheckState.POSTED, CheckConclusion.FAILURE, f"{AGREED_SHAPE_MISSING}: the change lacks the agreed shape",
                       _cap(summary), "")


def run_failed_check(failure: VaultJobFailure, state: object, time_limit: RunTimeLimit) -> SealedCheck:
    """The could-not-judge check on a head whose judge run failed: it had no result, or one whose `state`, shown for a
    failure in JUDGED_NOTHING in an indented code block, is not a verdict. Nothing was judged. It is `timed_out` when
    the vault's run hit its time limit, else `cancelled`."""
    if failure in JUDGED_NOTHING:
        why = (f"The vault's judge run for this change ended with a result that is not a verdict of the sealed tests: "
               f"{failure}. Its state:\n\n{_code(json.dumps(state))}")
    else:
        why = f"The vault's judge run for this change failed before it had a result: {failure}."
    if time_limit is RunTimeLimit.HIT:
        why += "\n\nGitHub stopped the vault's run at its time limit."
    # The judge counts the attempt before anything runs, so a run stopped after it began, such as at its time limit,
    # used one; a wrapper state is written with no judge run.
    why += "\n\nThe task keeps its stage and its last verdict."
    if failure is VaultJobFailure.WRAPPER_STATE:
        why += " The vault's judge did not start, so the run spent no attempt."
    else:
        why += " If the vault's judge had begun before the run ended, it counted one of the task's attempts."
    conclusion = CheckConclusion.TIMED_OUT if time_limit is RunTimeLimit.HIT else CheckConclusion.CANCELLED
    return could_not_judge_check(failure, conclusion, why, _judged_again(JUDGE_AGAIN))


def task_not_found_check(task: str) -> SealedCheck:
    """The `failure` check on a pull request whose `Blamingo-Task:` line names no task of its repo. It does not say
    whether the task exists in another repo."""
    summary = ("This pull request's description names a task with the line `Blamingo-Task:`, and this repo has no such "
               "task, so the sealed tests did not judge it. The line names:\n\n" + _code(task) + "\n\n"
               "Copy the line from the task the editor's connector started for this repo.\n")
    return SealedCheck(CheckState.POSTED, CheckConclusion.FAILURE, "Blamingo task not found", _cap(summary), "")


def task_ended_check(task: str) -> SealedCheck:
    """The `failure` check on a pull request whose `Blamingo-Task:` line names a task of its repo that has ended."""
    summary = ("This pull request's description names this task with the line `Blamingo-Task:`, and the task has ended, "
               "so it judges no more changes:\n\n" + _code(task) + "\n\n"
               "Start a new task with the editor's connector, and link the pull request to it.\n")
    return SealedCheck(CheckState.POSTED, CheckConclusion.FAILURE, "Blamingo task ended", _cap(summary), "")


def task_of_another_pull_request_check(pull_request: int) -> SealedCheck:
    """The `failure` check on a pull request whose `Blamingo-Task:` line names a task bound to another pull request
    of its repo (decision 229); `about_task` adds the task."""
    summary = (f"This pull request's description names a task with the line `Blamingo-Task:`, and that task belongs to "
               f"pull request #{pull_request}, the first pull request that named it. A task judges one pull request's "
               "change, so the sealed tests did not judge this one.\n\n"
               "Start a new task with the editor's connector for this pull request's ticket, and link the pull request "
               "to it.\n")
    return SealedCheck(CheckState.POSTED, CheckConclusion.FAILURE, "Blamingo task belongs to another pull request",
                       _cap(summary), "")


def pull_request_of_another_task_check(own: str, named: str) -> SealedCheck:
    """The `failure` check on a pull request bound to the task `own`, which has not ended, whose line now names
    `named` (decision 229); `about_task` adds `own`."""
    summary = (f"This pull request belongs to task {own}, the first task it was judged for, which has not ended. Its "
               "description now names another task with the line `Blamingo-Task:`, so the sealed tests did not judge "
               "it for that task. The line names:\n\n" + _code(_plain(named)) + "\n\n"
               f"Put the line back to `Blamingo-Task: {own}`. A pull request takes a new task only once its own task "
               "has ended, such as when it has no attempt left.\n")
    return SealedCheck(CheckState.POSTED, CheckConclusion.FAILURE, "This pull request belongs to another Blamingo task",
                       _cap(summary), "")


def head_of_another_task_check(other: str, pull_request: int) -> SealedCheck:
    """The `failure` check posted instead of a verdict on a head that is also the head of pull request
    `pull_request`, bound to the task `other`, which has not ended (decision 229): a check on a commit counts for every
    pull request of that commit, so one task's verdict must not land on another task's pull request."""
    summary = (f"This commit is also the head of pull request #{pull_request}, which belongs to task {other}. A check on "
               "a commit counts for every pull request of that commit, so Blamingo does not post this task's verdict "
               "on it, and this check blocks a merge as a failure does.\n\n"
               "Give each task's pull request its own commit.\n")
    return SealedCheck(CheckState.HEAD_OF_ANOTHER_TASK, CheckConclusion.FAILURE,
                       "This commit is the head of another Blamingo task's pull request", _cap(summary), "")


class KeyNotRead(Exception):
    """The vault's public signing key does not parse, so no certificate can be checked with it."""


def _why_rejected(result: dict, signing_public_pem: str, repo: str, head: str, task: str) -> str | None:
    """What is wrong with the result's certificate, or None when it verifies and is about this change. Raises
    KeyNotRead when the key does not parse."""
    stored = result.get("certificate")
    if stored is None:
        return f"the judge's result, {_state(result)}, holds no certificate"
    try:
        issued = certificate.from_json(json.dumps(stored))
    except ValueError as e:
        return f"the certificate cannot be read: {e}"
    if certificate.form_of(issued) is not certificate.CertificateForm.Bound:
        return "the certificate names no repo or commit, so it is not bound to this change"
    try:
        signature = certificate.verify(issued, signing_public_pem)
    except ValueError as error:
        raise KeyNotRead(str(error)) from None
    if signature is not certificate.SignatureState.Valid:
        return "its signature is not the vault's signing key's over these fields"
    for field, expected in (("repo", repo), ("head_commit", head), ("ticket_id", task), ("verdict", _verdict(result))):
        if str(getattr(issued, field)) != expected:
            return f"it names {field} {getattr(issued, field)!s}, and this change's is {expected}"
    # The cause decides the conclusion, so it is taken only as the certificate binds it.
    if str(issued.cause) != _cause(result):
        return f"it names the cause {issued.cause!s}, and the judge's result names {_cause(result)}"
    # So does a rule that did not hold, which the certificate binds in its proof records.
    certified = (RulesOnInputs.RuleDidNotHold if any(
        isinstance(proof.about, certificate.RuleLevel) and proof.about.on_inputs is certificate.RuleOnInputs.DidNotHold
        for proof in issued.proofs
    ) else RulesOnInputs.NoneDidNotHold)
    if certified != _rules_on_inputs(result):
        return f"its proof records give {certified}, and the judge's result names {_rules_on_inputs(result)}"
    return None


def _state(result: dict) -> str:
    return str(result.get("state"))


def _verdict(result: dict) -> str:
    """The sealed tests' verdict, which the certificate binds: the result's state, but for FeedbackWithheld its
    `verdict` key."""
    return str(result.get("verdict")) if _state(result) == FEEDBACK_WITHHELD else _state(result)


def _cause(result: dict) -> str:
    """The result's `cause`, the auditor's `verdict.VerdictCause` by name, and NotGiven when it has none."""
    return str(result.get("cause", NO_CAUSE))


def _rules_on_inputs(result: dict) -> str:
    """The result's `rules_on_inputs`, the auditor's `jobs.RulesOnInputs` by name, and NoneDidNotHold when it has none,
    as a judge before the review of 2026-12-12 (A16) wrote it."""
    return str(result.get(RULES_ON_INPUTS_KEY, RulesOnInputs.NoneDidNotHold))


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False)


def _listed(result: dict, key: str) -> list:
    """The auditor owns these keys' types; a value that is not a list is shown as nothing rather than stopping the check."""
    value = result.get(key)
    return value if isinstance(value, list) else []


def _title(result: dict) -> str:
    state = _state(result)
    failed = _listed(result, "failed_behaviours")
    if state == "Passed":
        return "Passed: the sealed tests pass"
    if state == "Failed" and failed:
        return f"Failed: {len(failed)} behaviour{'' if len(failed) == 1 else 's'} failed"
    if state == FEEDBACK_WITHHELD:
        return f"{state}: the sealed tests did not pass this change, and which behaviours failed is withheld"
    cause = _cause(result)
    if state in FAILURE_TITLES and cause in CHANGE_CAUSES:
        return f"{state} ({cause}): {CHANGE_CAUSES[cause]}"
    return FAILURE_TITLES.get(state, f"{state}: the sealed tests did not pass this change")


def _code(text: str) -> str:
    """Text Blamingo did not write, as an indented code block: GitHub shows it as it is and acts on none of it, and
    every line starts with four spaces, so nothing in it can end the block."""
    return "\n".join("    " + line for line in str(text).splitlines() or [""])


def _summary(result: dict, verdict_line: str = "The sealed tests' verdict on this change") -> str:
    cause = _cause(result)
    named = f", caused by {cause}" if cause in CHANGE_CAUSES or cause in SETUP_CAUSES else ""
    parts = [f"{verdict_line}: {_verdict(result)}{named}."]
    if _state(result) == FEEDBACK_WITHHELD:
        parts.append(f"{FEEDBACK_WITHHELD}: which behaviours failed is not shown, since saying it would show part of "
                     "the sealed tests.")
    failed = _listed(result, "failed_behaviours")
    if failed:
        parts.append("Behaviours that failed:\n\n" + "\n".join(_code(" ".join(str(s).split())) for s in failed))
    if "attempts_used" in result:
        parts.append(f"Attempts used: {result['attempts_used']}. Attempts left: {result.get('attempts_left', '-')}.")
    if "edits_state" in result:
        parts.append(f"Deliberate edits of the change's code: {result['edits_state']}.")
    unnoticed = _listed(result, "unnoticed_edits")
    if unnoticed:
        lines = [f"{e.get('path')} lines {e.get('first_line')}-{e.get('last_line')} {e.get('kind')} in {e.get('scope')}"
                 if isinstance(e, dict) else str(e) for e in unnoticed]
        parts.append("Edits of the change's code the sealed tests did not notice:\n\n" + _code("\n".join(lines)))
    proofs = result.get("proofs")
    if isinstance(proofs, list):
        if proofs:
            lines = [f"{p.get('behaviour')}: {p.get('level')}. {p.get('detail')}" if isinstance(p, dict) else str(p)
                     for p in proofs]
            parts.append("Proofs:\n\n" + _code("\n".join(" ".join(line.split()) for line in lines)))
        else:
            parts.append("Proofs: no requirement was tried.")
    parts.append(RE_RUN_SPENDS)
    if result.get("certificate") is not None:
        parts.append("The certificate is in the details below.")
    return "\n\n".join(parts) + "\n"


def _certificate_text(stored: object) -> str:
    return "The certificate, as the vault's judge issued it:\n\n" + _code(json.dumps(stored, indent=2, sort_keys=True))


def _cap(text: str) -> str:
    """`text` cut to OUTPUT_MAX_BYTES of UTF-8, with a note that says so. Every outside text is in an indented code
    block, so a cut inside one leaves nothing open, and the note, after a blank line, starts a paragraph of its own."""
    data = text.encode()
    if len(data) <= OUTPUT_MAX_BYTES:
        return text
    note = "\n\nThe rest is not shown, because a check's summary and details each hold at most 65535 characters.\n"
    return data[:OUTPUT_MAX_BYTES - len(note.encode())].decode(errors="ignore") + note


def about_task(shown: SealedCheck, task: str, ticket: str, behaviours: list) -> SealedCheck:
    """`shown` with the task it is for: a summary that opens with the task id and the first line of the task's ticket
    and ends with the whole ticket as sealed and the behaviours sealed from it (decision 229). The title stays the
    verdict's.

    The ticket and the behaviours are text the coding agent wrote, so they are shown only in indented code blocks,
    after `_plain`: GitHub shows them as they are and acts on none of it, and every line starts with four spaces, so
    no backtick, tag or markdown in them can end the block. A summary over GitHub's limit is cut at its end
    (`_cap`), so the task and the first line, at its start, are always shown. The task id is a name of
    `sealedvault.NAME_FORM`, so it needs no code block.
    """
    text = _plain(ticket)
    first = next((line.strip() for line in text.split("\n") if line.strip()), "")
    if len(first) > FIRST_LINE_MAX_CHARS:
        first = first[:FIRST_LINE_MAX_CHARS] + " ..."
    lines = [f"{b.get('name')} ({b.get('basis')}): {b.get('text')}" if isinstance(b, dict) else str(b) for b in behaviours]
    sealed = ("\n".join(_code(" ".join(_plain(line).split())) for line in lines) if lines
              else "None: the task was not sealed.")
    summary = (f"This check is for task {task}. The first line of its ticket:\n\n{_code(first)}\n\n{shown.summary}\n"
               f"The ticket of task {task}, as sealed:\n\n{_code(text)}\n\n"
               f"The behaviours sealed from it, which the sealed tests check:\n\n{sealed}\n")
    return dataclasses.replace(shown, summary=_cap(summary))


def _plain(text: str) -> str:
    """Text with its line breaks as `\\n`, and each other control character and each format character, such as a
    direction mark that would reorder what is shown, as U+FFFD."""
    lines = str(text).replace("\r\n", "\n").replace("\r", "\n")
    return "".join(c if c in "\n\t" or unicodedata.category(c) not in ("Cc", "Cf") else "�" for c in lines)
