"""The ticket rewritten to the engine's template, by a model that sees only the ticket and the repo at the base commit.

This is the fix that decision 140 proves: a ticket template a repo can add. The rewriter never sees the hidden tests,
the gold patch or the completed statement, so nothing it writes can come from the change or its tests. The engine
checks the text it writes against both, and a text that holds a fix line or names a hidden test is never used.
"""

import hashlib
import re
from pathlib import Path

from . import git, leaks, modelcall, statement, workspace
from .agentbinary import AgentBinary
from .config import RepoConfig
from .runset import _run_lock
from .states import HIDDEN_KINDS, CallEnd, CallsStop, CandidateState, RecheckResult, RewriteState, StatementKind, now
from .store import RunPaths, read_json, record_end, save_task
from .variants import NONE, load_variant

REWRITE_MODEL = "claude-opus-5-5"
# A rewrite reads files of the repo over several turns; the measured costs are in docs/DECISIONS.md, decision 142.
MAX_REWRITE_COST_USD = 0.50
READER = modelcall.Reader(tools="Read,Grep,Glob", max_turns=40)

# What the rewriter must do is in the template file, so that its sha256, stored with each rewrite, covers it.
SYSTEM = """\
You rewrite a ticket for a code change so that an engineer can make the change from the ticket and the repository
alone. You get the ticket as it was written and a template with its rules. The working directory is the repository at
the commit the change starts from. Read it with Read, Grep and Glob; you cannot change it.
Write the ticket again to the template, following its rules. Answer with the rewritten ticket only, in Markdown."""

SCHEMA = {"type": "object", "additionalProperties": False, "required": ["ticket"],
          "properties": {"ticket": {"type": "string"}}}
TEST_FUNCTION = re.compile(r"^\+\s*(?:async\s+)?def (test\w*)", re.MULTILINE)


def refusal(task: dict, text: str, mirror: Path) -> str:
    """Why the rewritten text may not be used, or an empty string. The last two checks compare with the ticket as
    written, so what the ticket itself already said is never held against the rewrite.

    LeaksFix: the leak check of the request, on the rewrite, reaches its threshold.
    AddsFixLine: it holds a whole added line of the fix, of two or more words, with a word the ticket does not have. A
    line made only of the ticket's words (`resource: aws.servicediscovery-service` for a ticket that names the
    resource) tells nothing of the fix.
    NamesFixFile: it names the path of a file the fix changes that the ticket does not name. A statement never says
    where the fix goes (decision 118), and a model that read the repo could.
    NamesHiddenTest: it names a test function the hidden tests add, or a hidden test file, that the ticket does not name.
    """
    request = statement.request_text(task)
    source_paths = [c["path"] for c in task["changes"] if c["kind"] == "source"]
    checked = leaks.check("", text, task["gold_patch"], task["test_patch"], source_paths,
                          lambda name: git.tree_has_text(mirror, task["base_commit"], name, word=True))
    if checked["score"] >= leaks.LEAK_THRESHOLD:
        return f"LeaksFix: score {checked['score']} >= {leaks.LEAK_THRESHOLD}"
    flat = leaks.norm(text)
    ticket_words = {word.lower() for word in statement.WORD.findall(request)}
    for line in statement.fix_lines(task):
        words = statement.WORD.findall(line)
        if len(words) > 1 and line in flat and any(word.lower() not in ticket_words for word in words):
            return f"AddsFixLine: `{line[:160]}`"
    for change in task["changes"]:
        if change["kind"] not in HIDDEN_KINDS and change["path"] in text and change["path"] not in request:
            return f"NamesFixFile: `{change['path']}`"
    names = set(TEST_FUNCTION.findall(task["test_patch"]))
    names |= {c["path"].rsplit("/", 1)[-1] for c in task["changes"] if c["kind"] == "test"}
    for name in sorted(names):
        if leaks.mentions(text, name) and not leaks.mentions(request, name):
            return f"NamesHiddenTest: `{name}`"
    return ""


def prompt(task: dict) -> str:
    return "\n".join(["== The ticket as written", statement.request_text(task), "", "== The template",
                      statement.ticket_template()])


def rewrite_one(cfg: RepoConfig, paths: RunPaths, task: dict, model: str, binary: AgentBinary,
                budget: modelcall.Budget | modelcall.Reservation) -> dict | None:
    """One rewrite, stored as `ticket_rewrite` on the task. None when the call was not started: the cost cap did not
    cover it, or calls in a row had ended on limits.

    The model reads a sealed checkout of the base commit, the same tree an agent starts from, made for this call and
    removed after it.
    """
    checkout = paths.agent_workspace(f"rewrite-{task['id']}")
    record = {"at": now(), "model": model, "input_sha256": statement.rewrite_input_sha256(task),
              "template_sha256": hashlib.sha256(statement.ticket_template().encode()).hexdigest(),
              "system_sha256": hashlib.sha256(SYSTEM.encode()).hexdigest()}
    try:
        problems = workspace.build_sealed(paths.mirror, task, checkout, cfg.checkout_files, load_variant(NONE))
        if problems:
            task["ticket_rewrite"] = {**record, "state": RewriteState.CALL_FAILED,
                                      "detail": "NotSealed: " + "; ".join(problems)}
            return task["ticket_rewrite"]
        made = modelcall.call(f"rewrite {task['id']}", model, binary, SYSTEM, prompt(task), SCHEMA, budget, checkout,
                              READER)
    finally:
        workspace.remove_workspace(checkout)
    if made.end is not CallEnd.ANSWERED and modelcall.not_started(made.record.get("detail", "")):
        return None
    record["call"] = made.record
    if made.end is not CallEnd.ANSWERED:
        task["ticket_rewrite"] = {**record, "state": RewriteState.CALL_FAILED,
                                  "detail": made.record.get("detail", "the model call failed")}
        return task["ticket_rewrite"]
    text = made.output["ticket"].strip()
    refused = refusal(task, text, paths.mirror)
    task["ticket_rewrite"] = {**record, "text": text,
                              **({"state": RewriteState.REFUSED, "detail": refused} if refused
                                 else {"state": RewriteState.REWRITTEN})}
    if statement.kind_of(task) is StatementKind.TICKET_REWRITTEN:
        statement.apply_rewrite(task)
    return task["ticket_rewrite"]


def told_rewrite(task: dict) -> int:
    """How many of the task's attempts were told its rewritten ticket."""
    return sum(1 for a in task.get("attempts", []) if a.get("statement_kind") == StatementKind.TICKET_REWRITTEN)


def needs_rewrite(task: dict) -> bool:
    """A task gets a call unless it holds an answer made from its request and template of now. A refused rewrite is
    an answer: asking again until a text passes would choose the text by the engine's checks.

    A task whose attempts were told its rewrite keeps it, whatever the template is now: a new rewrite, made after
    their outcomes were seen, could be refused and drop the task from both arms (decision 154)."""
    stored = task.get("ticket_rewrite")
    return not told_rewrite(task) and not (stored and stored["state"] != RewriteState.CALL_FAILED
                                           and stored["input_sha256"] == statement.rewrite_input_sha256(task))


def rewrite(cfg: RepoConfig, paths: RunPaths, task_ids: list[str], model: str, binary: AgentBinary, max_cost: float,
            calls: int, say=print) -> dict:
    """Rewrite the ticket of every task named that needs one, `calls` at once, under the cost cap. Resumable."""
    with _run_lock(paths):
        budget = modelcall.Budget(max_cost, MAX_REWRITE_COST_USD)
        tasks = [read_json(paths.task_file(task_id)) for task_id in task_ids]
        validated = [t for t in tasks if t["status"]["state"] == CandidateState.VALIDATED]
        todo = [t for t in validated if needs_rewrite(t)]
        kept = [t for t in validated if told_rewrite(t)
                and t.get("ticket_rewrite", {}).get("input_sha256") != statement.rewrite_input_sha256(t)]
        for task in kept:
            say(f"{task['id']}: kept, its request or the template changed since, and {told_rewrite(task)} attempts "
                "were told its rewrite; rewrite it in a new run")
        asked, not_started = [], []

        def one(task: dict, room) -> dict | None:
            """The rewrite, stored on the task as soon as its call ends, whatever the order."""
            made = rewrite_one(cfg, paths, task, model, binary, room)
            if made is not None:
                save_task(paths, task)
            return made

        def say_task(task: dict, made: dict | None) -> None:
            if made is None:
                not_started.append(task["id"])
                return
            asked.append(task["id"])
            cost = made.get("call", {}).get("cost", {}).get("usd")
            say(f"{task['id']}: {made['state']}" + (f" | {made['detail']}" if "detail" in made else "")
                + (f" | ${cost:.4f}" if cost is not None else ""))

        try:
            modelcall.each(budget, calls, todo, one, say_task)
        except KeyboardInterrupt:
            # A stop signal: the running calls were killed (proc.STOP), and their tasks keep what they had.
            result = RecheckResult.STOPPED_BY_USER
        else:
            result = (RecheckResult.STOPPED_BY_RATE_LIMITS if budget.stop is CallsStop.RATE_LIMITS
                      else RecheckResult.STOPPED_BY_BUDGET if not_started else RecheckResult.COMPLETED)
        record_end(paths, "rewrite_commands", {"model": model, "max_cost": max_cost, "result": result,
                                               "asked": len(asked), "not_started": len(not_started),
                                               "spent_usd": round(budget.spent, 4),
                                               "unknown_cost_calls": budget.unknown_cost_calls})
    states_now = [read_json(paths.task_file(task_id)).get("ticket_rewrite", {}).get("state", "None") for task_id in task_ids]
    return {"result": result,
            "asked": len(asked), "not_started": len(not_started), "kept_for_attempts": len(kept),
            "spent_usd": round(budget.spent, 4),
            "unknown_cost_calls": budget.unknown_cost_calls,
            "states": {state: states_now.count(state) for state in sorted(set(states_now))}}


def render(result: dict, max_cost: float) -> str:
    return (f"rewrite: {result['result']}; {result['asked']} calls, {result['not_started']} not started, "
            f"{result['kept_for_attempts']} kept because attempts were told them; "
            f"${result['spent_usd']:.4f} spent of ${max_cost:.2f}"
            + (f", {result['unknown_cost_calls']} calls of unknown cost" if result["unknown_cost_calls"] else "")
            + "; rewrites of the tasks named: " + ", ".join(f"{s} {n}" for s, n in result["states"].items()))
