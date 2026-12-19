"""The task statement: the text an agent is given for a task. This module is the one place that composes it.

The request is the pull request's own title and body and the issue it closes. It was written for a reviewer who sees
the diff, so it often leaves out what the hidden tests pin down: the name of a new function, a parameter, the exact
text of a message. No change to the repo can make an agent guess those. A completed statement adds them, the same
for every arm and fixed before any attempt, so a failed attempt is the agent's or the repo's and never the task's.

A statement adds only what the hidden tests require. A requirement line gives what the tests pin down, never a line
of the fix (`requirements_verdict` checks that) and never the file the fix goes in. What the repo's own checks ask
for outside the tests (a changelog entry, lint, a registration list, docs) is never added: that is knowledge of the
repo, which is what a run measures.
"""

import hashlib
import re
from pathlib import Path

from . import fairness, git, leaks, prompttext
from .config import ENGINE_DIR, RepoConfig
from .states import (
    HIDDEN_KINDS,
    KINDS_WITH_INTERFACE,
    KINDS_WITH_READING,
    LinkedIssue,
    NameUse,
    PartSource,
    PromptSignal,
    PromptSource,
    ReadingState,
    RejectReason,
    RemovedFrom,
    RewriteState,
    StatementKind,
    StatementState,
    TestCoverage,
)

# Linux's MAX_ARG_STRLEN, 32 pages of 4 KiB, with the closing NUL; checked on a Linux VM: 131,071 bytes run, 131,072 fail.
MAX_ARGUMENT_BYTES = 131_071
# The fixed lines about the tools are under 2 KiB in every prompt of `agents/claude-code.toml`.
MAX_STATEMENT_BYTES = MAX_ARGUMENT_BYTES - 8_192
ISSUE_HEADING = "The issue this pull request closes"
INTERFACE_HEADING = "What the tests of this change require"
INTERFACE_INTRODUCTION = ("The tests that check this change use the names and texts below, and the text above does not "
                          "give them. Provide each one exactly as written.")
BEHAVIOUR_HEADING = "Behaviour the tests of this change also check"
BEHAVIOUR_INTRODUCTION = "The text above does not state these. Each one is required."
# A contributor knows the number of their pull request, and a repo rule can need it (zarr-python names a release note
# `{number}.{type}.md`). The words never say what the number is for: that is knowledge of the repo.
CHANGE_NUMBER_LINE = "This change is pull request #{number}."
REPO_CHECK_WORDS = re.compile(
    r"\b(change ?log|release notes?|news fragment|towncrier|lint\w*|ruff|flake8|pylint|mypy|pyright|pre-commit|"
    r"type[- ]check\w*)\b", re.IGNORECASE)
# What a new run directory gets, and what `recheck` brings a run to that never recorded a kind.
DEFAULT_KIND = StatementKind.PULL_REQUEST_WITH_INTERFACE
# A run directory, and an attempt, from before statements had a kind: the pull request's text and nothing else.
LEGACY_KIND = StatementKind.PULL_REQUEST_TEXT
# The most requirement lines a statement may hold for each line of the fix. Above it the list tells most of the patch.
# Chosen on the stored runs; the table is in docs/DECISIONS.md, decision 116.
MAX_REQUIREMENTS_PER_FIX_LINE = 0.5
WORD = re.compile(r"\w+")
REQUEST_SOURCES = (PartSource.PULL_REQUEST, PartSource.ISSUE, PartSource.TICKET_REWRITTEN)
# What the rewriter of a ticket follows (`rewrite.py`). One file, so its sha256 says which template a rewrite followed.
TICKET_TEMPLATE = ENGINE_DIR / "ticket-template.md"


def compose_request(cfg: RepoConfig, pr: dict, issue: dict, templates: dict[str, str], pr_body: bool = True) -> dict:
    """The request: the pull request's own title and body, then the issue it closes when Mine found one.

    The pull request's text is always there because it states the change the hidden tests check. An issue by itself
    often does not: it can be a question, or be fixed in part at the base commit already.
    `pr_body` False leaves the pull request's body out, for a body that quotes the fix. The title stays, as the
    pull request's own statement of the change.

    A body is read as it stands on GitHub today, and review and summary tools write into it after the change exists.
    That text, and attribution lines, are no part of a request, so they are cut out here and kept under `removed`.
    So are the lines of the repo's pull request templates (`templates`, path to text, at the task's base commit):
    a template's checklist says what the repo asks of every change, which is for the agent to find in the repo.
    """
    removed = []

    def request_text(text: str, where: RemovedFrom) -> str:
        kept, pieces = prompttext.strip_added_text(text, list(templates.values()) if where is RemovedFrom.PR_BODY else None)
        removed.extend({"from": where, **piece} for piece in pieces)
        return kept

    if PromptSource(cfg.prompt_source) is PromptSource.PR_AND_ISSUE and issue["state"] == LinkedIssue.FOUND:
        own = request_text(pr["body"], RemovedFrom.PR_BODY).rstrip() if pr_body else ""
        issue_text = request_text(issue["body"], RemovedFrom.ISSUE_BODY)
        heading = f"## {ISSUE_HEADING} (#{issue['number']}): {issue['title']}"
        return {"source": PromptSource.PR_AND_ISSUE if pr_body else PromptSource.PR_TITLE_AND_ISSUE,
                "title": pr["title"], "body": f"{own}\n\n{heading}\n\n{issue_text}".lstrip(), "removed": removed,
                "parts": [{"source": PartSource.PULL_REQUEST, "text": f"{pr['title']}\n\n{own.strip()}".strip()},
                          {"source": PartSource.ISSUE, "text": f"{heading}\n\n{issue_text}".strip()}]}
    if not pr_body:
        return {"source": PromptSource.PR_TITLE, "title": pr["title"], "body": "", "removed": removed,
                "parts": [{"source": PartSource.PULL_REQUEST, "text": pr["title"]}]}
    own = request_text(pr["body"], RemovedFrom.PR_BODY)
    return {"source": PromptSource.PR, "title": pr["title"], "body": own, "removed": removed,
            "parts": [{"source": PartSource.PULL_REQUEST, "text": f"{pr['title']}\n\n{own.strip()}".strip()}]}


def settle_request(cfg: RepoConfig, mirror: Path, task: dict, kind: StatementKind) -> tuple[RejectReason, str] | None:
    """Compose the task's request and run the leak check on it. Returns the rejection, or None when it is kept.

    When the whole text gives the fix away and there is an issue, the pull request's body is left out and the rest is
    checked again, so a task is not lost because its pull request quotes its own patch. What was found in the body
    is kept on the prompt as `pr_body_left_out`.
    IssueWithRequirements never holds the pull request's body: the request is the title and the issue, or the title
    alone, and the requirement lines have to carry what the tests check.
    A task whose issue could not be fetched is IssueNotFetched before any of this: without the issue the request is
    only part of what a contributor reads.
    """
    issue = task["linked_issue"]
    if issue["state"] == LinkedIssue.FETCH_FAILED:
        return RejectReason.ISSUE_NOT_FETCHED, f"issue #{issue['number']} of the pull request: {issue['detail']}"
    templates = git.pull_request_templates(mirror, task["base_commit"])
    if kind is StatementKind.ISSUE_WITH_REQUIREMENTS:
        task["prompt"] = compose_request(cfg, task["pr"], issue, templates, pr_body=False)
        return check_request(mirror, task)
    task["prompt"] = compose_request(cfg, task["pr"], issue, templates)
    leak = check_request(mirror, task)
    if leak and task["prompt"]["source"] == PromptSource.PR_AND_ISSUE:
        task["prompt"] = {**compose_request(cfg, task["pr"], issue, templates, pr_body=False),
                          "pr_body_left_out": leak[1]}
        leak = check_request(mirror, task)
    return leak


def check_request(mirror: Path, task: dict) -> tuple[RejectReason, str] | None:
    """The leak check on the task's request. Stores `prompt_check`, and returns the rejection when the text already
    contains the fix or the hidden tests."""
    def exists_at_base(name: str) -> bool:
        return git.tree_has_text(mirror, task["base_commit"], name, word=True)

    source_paths = [c["path"] for c in task["changes"] if c["kind"] == "source"]
    result = leaks.check(task["prompt"]["title"], task["prompt"]["body"], task["gold_patch"], task["test_patch"],
                         source_paths, exists_at_base)
    text = request_text(task)
    result["hidden_test_files_named"] = [
        {"path": c["path"], "new_in_pull_request": c["status"] == "A"} for c in task["changes"]
        if c["kind"] == "test" and (leaks.mentions(text, c["path"]) or leaks.mentions(text, c["path"].rsplit("/", 1)[-1]))]
    result["signals"] = [signal for signal, found in (
        (PromptSignal.DESCRIPTION_NAMES_FILES, result["files_or_functions_named"]),
        (PromptSignal.DESCRIPTION_NAMES_HIDDEN_TESTS, result["hidden_test_files_named"])) if found]
    task["prompt_check"] = result
    if result["score"] < leaks.LEAK_THRESHOLD:
        return None
    found = list(dict.fromkeys(result["gold_lines_found"] + result["test_lines_found"] + result["gold_lines_with_spans"]))
    return RejectReason.DESCRIPTION_LEAKS_FIX, (f"score {result['score']} >= {leaks.LEAK_THRESHOLD}; in the prompt text: "
                                                 + " | ".join(found[:5]))


def request_text(task: dict) -> str:
    """The request as one text: what the leak check, the fairness check and the judged check read."""
    return f"{task['prompt']['title']}\n\n{task['prompt']['body'].strip()}"


def _quoted(text: str) -> str:
    return f"`` {text} ``" if "`" in text else f"`{text}`"


def requirement_line(entry: dict) -> str:
    """One line of the statement for one entry of the fairness check: the kind of thing, its name, and what it belongs
    to, then how the tests use it (`how_used`). For a text, the exact text. Where the tests import a name from a
    module, the module is given as the tests spell it. The file the fix puts it in is never given: where a change goes
    is for the agent to find."""
    name, what = _quoted(entry["text"]), entry["what"].removeprefix("new ")
    if entry["kind"] == RejectReason.HIDDEN_MESSAGE and "template" in entry:
        return f"The exact text {_quoted(entry['template'])}, where each part in braces stands for the value it names."
    if entry["kind"] == RejectReason.HIDDEN_MESSAGE:
        return f"The exact text {name}."
    head = None
    for prefix, wording in (("parameter of existing ", "A parameter named {name} on the existing function `{owner}`."),
                            ("parameter of ", "A parameter named {name} on the function `{owner}`."),
                            ("static method of ", "A static method named {name} on the class `{owner}`."),
                            ("class method of ", "A class method named {name} on the class `{owner}`."),
                            ("method of ", "A method named {name} on the class `{owner}`."),
                            ("property of ", "A property named {name} on the class `{owner}`."),
                            ("class attribute of ", "A class attribute named {name} on the class `{owner}`."),
                            ("attribute of ", "An attribute named {name} on instances of the class `{owner}`.")):
        if what.startswith(prefix):
            head = wording.format(name=name, owner=what.removeprefix(prefix))
            break
    if head is None:
        wording = {"function": "A function", "class": "A class", "module level name": "A module level variable",
                   "attribute": "An instance attribute"}[what]
        module = entry["test"].get("imported_from")
        head = f"{wording} named {name}, importable from `{module}`." if module else f"{wording} named {name}."
    return " ".join([head, *how_used(entry)])


def _series(items: list[str]) -> str:
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


def _count(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def _call_form(use: dict) -> str:
    if use["unpacked"]:
        return "arguments unpacked with `*` or `**`"
    parts = [_count(use["positional"], "positional argument")] if use["positional"] else []
    if use["keywords"]:
        parts.append(("the keyword argument " if len(use["keywords"]) == 1 else "the keyword arguments ")
                     + _series([f"`{k}`" for k in use["keywords"]]))
    return " and ".join(parts) or "no arguments"


def _argument_types(calls: list[dict], defined: dict) -> str:
    """What the change annotates for the arguments the tests pass, by position and by keyword, or why it is not read."""
    counted = [use for use in calls if not use["unpacked"]]
    if not counted or not any(use["positional"] or use["keywords"] for use in counted):
        return ""
    if "parameters" not in defined:
        return "The change defines no parameters for it that the engine can read, so their types are not given here."
    positional = [p for p in defined["parameters"] if p["positional"]]
    by_keyword = {p["name"]: p for p in defined["parameters"] if p["keyword"]}
    most = max(use["positional"] for use in counted)
    keywords = list(dict.fromkeys(k for use in counted for k in use["keywords"]))
    if most > len(positional) or any(k not in by_keyword for k in keywords):
        return "Some of those arguments go to `*args` or `**kwargs` in the change, so their types are not given here."
    slots = [p["type"] for p in positional[:most]] + [by_keyword[k]["type"] for k in keywords]
    if not any(slots):
        return "The change does not annotate the types of its parameters."
    types = [f"`{t}`" if t else "not annotated" for t in slots[:most]]
    types += [f"`{k}` as {f'`{t}`' if t else 'not annotated'}" for k, t in zip(keywords, slots[most:])]
    return f"In the change {'the argument is' if len(slots) == 1 else 'the arguments are'} annotated {_series(types)}."


def how_used(entry: dict) -> list[str]:
    """How the hidden tests use a name, read from the tests (`uses`) and the human change (`defined`): the call as
    the tests make it, the type the change gives what the tests pass and use, and whether they call it or read it.
    What cannot be read is said to be not read, never guessed. A text has no such sentences."""
    if entry["kind"] == RejectReason.HIDDEN_MESSAGE or "uses" not in entry:
        return []
    uses, defined = entry["uses"], entry.get("defined", {})
    what = entry["what"].removeprefix("new ")
    if any(use["use"] == NameUse.IN_TEXT for use in uses):
        return ["The tests name it only inside a text, so how they use it is not read here."]
    if what.startswith("parameter of"):
        if not any(use["use"] == NameUse.KEYWORD for use in uses):
            return ["How the tests use it is not read here."]
        kind = defined.get("type")
        return [f"The tests pass it by keyword; in the change its type is `{kind}`." if kind
                else "The tests pass it by keyword; the change does not annotate its type."]
    calls = [use for use in uses if use["use"] == NameUse.CALLED]
    reads = [use for use in uses if use["use"] == NameUse.READ]
    sentences = []
    if what.startswith("property of"):
        if reads:
            returns = defined.get("returns")
            sentences.append("The tests read it as an attribute, without calling it; "
                             + (f"in the change it returns `{returns}`." if returns
                                else "the change does not annotate what it returns."))
    elif what == "class" or "method of" in what or what == "function":
        if calls:
            verb = "create it" if what == "class" else (
                "call it on the class" if "method of" in what and any(u["on_class"] for u in calls) else "call it")
            forms = list(dict.fromkeys(_call_form(use) for use in calls))
            sentences.append(f"The tests {verb} with {', or with '.join(forms)}.")
            if types := _argument_types(calls, defined):
                sentences.append(types)
            if what != "class" and any(use["result_used"] for use in calls):
                returns = defined.get("returns")
                sentences.append(f"The tests use what it returns; in the change that is `{returns}`." if returns
                                 else "The tests use what it returns, and the change does not annotate its type.")
        if reads and what != "class":
            sentences.append("The tests also read it without calling it." if calls
                             else "The tests read it without calling it.")
    else:
        sentences += _attribute_uses(uses, defined)
    return sentences or ["How the tests use it is not read here."]


def _attribute_uses(uses: list[dict], defined: dict) -> list[str]:
    """For a variable or an attribute: whether the tests replace it, set it or read it, and its type."""
    # One phrase per action: "on the class" when any use of it is through the class, the first literal type found.
    merged: dict[tuple, dict] = {}
    for use in uses:
        if use["use"] in (NameUse.REPLACED, NameUse.SET, NameUse.READ):
            seen = merged.setdefault((use["use"], use.get("by")), {"on_class": False, "value_type": None})
            seen["on_class"] |= use.get("on_class", False)
            seen["value_type"] = seen["value_type"] or use.get("value_type")
    actions = []
    for (kind, by), seen in merged.items():
        where = " on the class" if seen["on_class"] else ""
        value = f"a value of type `{seen['value_type']}`" if seen["value_type"] else ""
        if kind == NameUse.REPLACED:
            actions.append(f"replace it{where} through `{by}`" + (f" by {value}" if value else ""))
        elif kind == NameUse.SET:
            actions.append(f"set it{where}" + (f" to {value}" if value else ""))
        else:
            actions.append(f"read it{where}")
    if not actions:
        return []
    sentences = [f"The tests {_series(actions)}."]
    if defined.get("type"):
        sentences.append(f"In the change its type is `{defined['type']}`.")
    elif any(use["use"] == NameUse.READ for use in uses):
        sentences.append("Its type in the change is not read here.")
    return sentences


def interface_requirements(check: dict) -> list[dict]:
    """The fairness check's evidence as requirement lines, each kept with the entry it came from.

    A text that is inside a longer text of the list, or a message template, is left out: whoever provides the longer
    one provides it too. Two entries of one template give one line.
    """
    def given(entry: dict) -> str:
        return entry.get("template", entry["text"])

    texts = [given(entry) for entry in check["evidence"] if entry["kind"] == RejectReason.HIDDEN_MESSAGE]
    items = [{"line": requirement_line(entry), "kind": entry["kind"], "text": entry["text"], "what": entry["what"],
              "test": entry["test"],
              **{key: entry[key] for key in ("template", "unstated", "uses", "defined") if key in entry}}
             for entry in check["evidence"]
             if entry["kind"] != RejectReason.HIDDEN_MESSAGE
             or not any(given(entry) != longer and given(entry) in longer for longer in texts)]
    unique: dict[str, dict] = {}
    for item in items:
        unique.setdefault(item["line"], item)
    return list(unique.values())


def interface_section(items: list[dict]) -> str:
    return "\n".join([f"## {INTERFACE_HEADING}", "", INTERFACE_INTRODUCTION, "", *[f"- {item['line']}" for item in items]])


def fix_lines(task: dict) -> list[str]:
    """The added source lines of the gold patch that carry the change, as the leak check counts them."""
    source_paths = [c["path"] for c in task["changes"] if c["kind"] == "source"]
    return leaks.meaningful_added({p: f for p, f in leaks.parse_patch(task["gold_patch"]).items() if p in source_paths})


def requirements_verdict(task: dict, items: list[dict]) -> tuple[RejectReason, str] | None:
    """Whether the requirement lines may be given. They may not when they amount to the fix, or cannot be written.

    The two ways they amount to the fix are named in the detail. FixLineInRequirement: a line holds a whole added line of the gold patch, the
    leak check's own measure of quoted fix code. A fix line of one word is a name, and a name is what a requirement
    gives, so only a fix line of two or more words counts. TooManyRequirements: there are more lines than
    MAX_REQUIREMENTS_PER_FIX_LINE allows for a fix of this size, so the list tells most of what the patch adds.
    Before both, MessageCannotBeStated: the tests need a formatted message whose template cannot be given.
    """
    unstated = [item for item in items if "unstated" in item]
    if unstated:
        item = unstated[0]
        return RejectReason.MESSAGE_CANNOT_BE_STATED, (
            f"the test line `{item['test']['text'][:160]}` at {item['test']['path']}:{item['test']['line']} checks a "
            f"message the fix formats, after `{item['text'][:80]}`, and these parts of it have no words: "
            + ", ".join(f"`{code[:80]}`" for code in item["unstated"])
            + (f"; {len(unstated) - 1} more such texts" if len(unstated) > 1 else ""))
    gold_lines = fix_lines(task)
    quoted = [(item, line) for item in items for line in gold_lines
              if len(WORD.findall(line)) > 1 and line in leaks.norm(item["line"])]
    if quoted:
        item, line = quoted[0]
        return RejectReason.REQUIREMENTS_AMOUNT_TO_FIX, (
            f"FixLineInRequirement: the requirement `{item['text'][:160]}` would hold a whole added line of the fix "
            f"(`{line[:160]}`); {len({id(i) for i, _ in quoted})} of {len(items)} requirements do")
    allowed = MAX_REQUIREMENTS_PER_FIX_LINE * len(gold_lines)
    if len(items) > allowed:
        return RejectReason.REQUIREMENTS_AMOUNT_TO_FIX, (
            f"TooManyRequirements: the tests need {len(items)} names and texts that only the fix has, and the fix adds "
            f"{len(gold_lines)} lines; more than {MAX_REQUIREMENTS_PER_FIX_LINE} per line is not given. The first: "
            + ", ".join(_quoted(item["text"][:80]) for item in items[:5]))
    return None


def out_of_scope(task: dict, line: str) -> str:
    """The name of the rule a requirement line breaks, or an empty string.

    A statement adds only what the hidden tests require. It never says where the fix goes, and it never states what
    the repo's own checks ask for outside the tests: that is knowledge of the repo, which is what a run measures.
    NamesFixFile: the line holds the path of a file the gold patch touches.
    NamesRepoCheck: the line speaks of a changelog, release notes, lint or type checks.
    """
    if any(c["path"] in line for c in task["changes"] if c["kind"] not in HIDDEN_KINDS):
        return "NamesFixFile"
    if REPO_CHECK_WORDS.search(line):
        return "NamesRepoCheck"
    return ""


def behaviour_section(items: list[dict]) -> str:
    return "\n".join([f"## {BEHAVIOUR_HEADING}", "", BEHAVIOUR_INTRODUCTION, "", *[f"- {item['line']}" for item in items]])


def behaviour_requirements(reading: dict) -> list[dict]:
    """The requirement lines of a reading, each once, with the tests it came from."""
    by_line: dict[str, list[str]] = {}
    for entry in reading["entries"]:
        if entry["state"] == TestCoverage.REQUIRED:
            by_line.setdefault(entry["requirement"], []).extend(entry["tests"])
    return [{"line": line, "tests": tests} for line, tests in by_line.items()]


def contradiction(reading: dict) -> tuple[RejectReason, str] | None:
    """The rejection for a statement that asks for the opposite of what a hidden test checks. Each such test is named."""
    found = [entry for entry in reading["entries"] if entry["state"] == TestCoverage.CONTRADICTED]
    if not found:
        return None
    return RejectReason.STATEMENT_CONTRADICTS_TESTS, "; ".join(
        f"{', '.join(f'`{name}`' for name in entry['tests'])} checks: {entry['checks']} "
        f"The statement says: \"{' '.join(entry['quote'].split())[:200]}\"" for entry in found)


def _store(task: dict, kind: StatementKind, state: StatementState, interface: list[dict], behaviour: list[dict],
           rewritten: str | None = None) -> None:
    """`rewritten` stands in place of the request: the ticket rewritten to the template."""
    parts = list(task["prompt"]["parts"]) if rewritten is None else [{"source": PartSource.TICKET_REWRITTEN, "text": rewritten}]
    if interface:
        parts.append({"source": PartSource.INTERFACE_REQUIREMENTS, "text": interface_section(interface), "items": interface})
    if behaviour:
        parts.append({"source": PartSource.BEHAVIOUR_REQUIREMENTS, "text": behaviour_section(behaviour), "items": behaviour})
    number = task["pr"]["number"]
    parts.append({"source": PartSource.CHANGE_NUMBER, "text": CHANGE_NUMBER_LINE.format(number=number), "number": number})
    request = request_text(task) if rewritten is None else rewritten
    added = [part["text"] for part in parts if part["source"] not in REQUEST_SOURCES]
    task["statement"] = {"kind": kind, "state": state, "parts": parts, "text": "\n\n".join([request, *added])}


def text_before_reading(task: dict) -> str:
    """The statement without the lines of a reading: what the model that reads the tests is given, so that a reading
    never rests on an earlier one."""
    added = [part["text"] for part in task["statement"]["parts"] if part["source"] == PartSource.INTERFACE_REQUIREMENTS]
    return "\n\n".join([request_text(task), *added])


def reading_input_sha256(task: dict) -> str:
    """What a reading was made on. A stored reading counts only while the statement before it and the tests are the same."""
    return hashlib.sha256(f"{text_before_reading(task)}\0{task['test_patch']}".encode("utf-8", "surrogateescape")).hexdigest()


def current_reading(task: dict) -> dict | None:
    """The stored reading with an answer, when it was made on the statement and the tests the task has now."""
    stored = task.get("test_reading")
    if stored and stored["state"] == ReadingState.READ and stored["input_sha256"] == reading_input_sha256(task):
        return stored
    return None


def apply_reading(task: dict) -> tuple[RejectReason, str] | None:
    """Add the lines of the task's current reading to its statement, for a kind that has a reading. Returns the
    rejection when the reading found a test the statement contradicts. With no current reading the statement waits."""
    kind = kind_of(task)
    interface = [item for part in task["statement"]["parts"] if part["source"] == PartSource.INTERFACE_REQUIREMENTS
                 for item in part["items"]]
    reading = current_reading(task)
    if reading is None:
        _store(task, kind, StatementState.AWAITING_TEST_READING, interface, [])
        return None
    _store(task, kind, StatementState.COMPLETE, interface, behaviour_requirements(reading))
    return contradiction(reading)


def ticket_template() -> str:
    return TICKET_TEMPLATE.read_text()


def rewrite_input_sha256(task: dict) -> str:
    """What a rewrite was made from. A stored rewrite counts only while the request and the template are the same."""
    return hashlib.sha256(f"{request_text(task)}\0{ticket_template()}".encode("utf-8", "surrogateescape")).hexdigest()


def current_rewrite(task: dict) -> dict | None:
    """The stored rewrite that passed the engine's checks, when it was made from the request and template of now."""
    stored = task.get("ticket_rewrite")
    if stored and stored["state"] == RewriteState.REWRITTEN and stored["input_sha256"] == rewrite_input_sha256(task):
        return stored
    return None


def refused_rewrite(task: dict) -> str:
    """The check that refused the task's rewrite, when the rewrite was made from the request and template of now, or
    an empty string. Such a task can never be told its ticket rewritten: a refused rewrite is not asked for again."""
    stored = task.get("ticket_rewrite")
    if stored and stored["state"] == RewriteState.REFUSED and stored["input_sha256"] == rewrite_input_sha256(task):
        return stored["detail"]
    return ""


def apply_rewrite(task: dict) -> None:
    """Make the task's statement TicketRewritten: the current rewrite in place of the request, then the interface lines
    the statement has. With no current rewrite the statement waits for one."""
    interface = [item for part in task["statement"]["parts"] if part["source"] == PartSource.INTERFACE_REQUIREMENTS
                 for item in part["items"]]
    rewrite = current_rewrite(task)
    if rewrite is None:
        _store(task, StatementKind.TICKET_REWRITTEN, StatementState.AWAITING_REWRITE, interface, [])
    else:
        _store(task, StatementKind.TICKET_REWRITTEN, StatementState.COMPLETE, interface, [], rewritten=rewrite["text"])


def for_arm(task: dict, kind: StatementKind | None) -> dict:
    """The statement an attempt of an arm of this kind is told. None, or the task's own kind, is the stored statement.

    TicketRewritten on a task of kind PullRequestWithInterface is made from it, so both arms of one run get the same
    interface lines and differ only in the request. Any other pair has no statement here; `not_ready` says so.
    """
    if kind is None or kind is kind_of(task):
        return task["statement"]
    if (kind, kind_of(task)) != (StatementKind.TICKET_REWRITTEN, StatementKind.PULL_REQUEST_WITH_INTERFACE):
        raise ValueError(f"no {kind} statement can be made from a {kind_of(task)} statement")
    made = {**task}
    apply_rewrite(made)
    return made["statement"]


def start(cfg: RepoConfig, mirror: Path, task: dict, kind: StatementKind) -> tuple[RejectReason, str] | None:
    """The request and its leak check, at Mine. The statement then waits for the fairness check, unless its kind adds
    nothing to the request."""
    leak = settle_request(cfg, mirror, task, kind)
    state = StatementState.AWAITING_INTERFACE_CHECK if kind in KINDS_WITH_INTERFACE else StatementState.COMPLETE
    _store(task, kind, state, [], [])
    return leak


def settle(cfg: RepoConfig, mirror: Path, task: dict, kind: StatementKind,
           sources: list[fairness.PublicSource]) -> tuple[RejectReason, str] | None:
    """The whole statement by the current rules: the request, the leak check, the fairness check on the request, then
    what the kind adds. Returns the first rejection, or None. Validate and `recheck` call it; no container runs and
    no model is called.

    PullRequestText: what the hidden tests need and the request does not give rejects the task.
    The other kinds: it becomes the statement's requirement lines, and the task is rejected only when the lines
    would amount to the fix.
    The kinds with a reading: the lines of the stored reading are added when it was made on this statement and
    these tests. Otherwise the statement waits for `recheck --read-tests`.
    """
    leak = start(cfg, mirror, task, kind)
    if leak:
        return leak
    task["fairness_check"] = fairness.check(mirror, task, sources)
    if kind not in KINDS_WITH_INTERFACE:
        _store(task, kind, StatementState.COMPLETE, [], [])
        return fairness.rejection(task["fairness_check"])
    items = interface_requirements(task["fairness_check"])
    verdict = requirements_verdict(task, items)
    _store(task, kind, StatementState.COMPLETE, [] if verdict else items, [])
    if kind is StatementKind.TICKET_REWRITTEN and not verdict:
        apply_rewrite(task)
    if verdict or kind not in KINDS_WITH_READING:
        return verdict
    return apply_reading(task)


def too_long(task: dict) -> tuple[RejectReason, str] | None:
    """The agent is given its prompt as one argument, and Linux takes at most MAX_ARGUMENT_BYTES in one: a longer
    prompt fails every attempt before the agent starts. The fixed lines about the tools follow the statement, so it
    must leave them room."""
    size = len(task["statement"]["text"].encode("utf-8", "surrogateescape"))
    if size > MAX_STATEMENT_BYTES:
        return RejectReason.PROMPT_TOO_LONG, (f"the statement is {size} bytes; an agent's prompt is one argument of at "
                                              f"most {MAX_ARGUMENT_BYTES} bytes, and the statement may have {MAX_STATEMENT_BYTES}")
    return None


def run_kind(run: dict) -> StatementKind:
    """The statement kind of a run directory, from its `run.json`."""
    return StatementKind(run.get("statement_kind", LEGACY_KIND))


def kind_of(task: dict) -> StatementKind:
    return StatementKind(task["statement"]["kind"]) if "statement" in task else LEGACY_KIND


def text(task: dict, kind: StatementKind | None = None) -> str:
    """What the agent of an arm of `kind` is told, before the fixed lines about its tools; see `for_arm`. A task file
    from before statements holds only the request, which is the statement of the legacy kind."""
    return for_arm(task, kind)["text"] if "statement" in task else request_text(task)


def sha256(task: dict, kind: StatementKind | None = None) -> str:
    return hashlib.sha256(text(task, kind).encode("utf-8", "surrogateescape")).hexdigest()


def not_ready(task: dict, kind: StatementKind, arm_kind: StatementKind | None = None) -> str:
    """Why an attempt at this task cannot start on a run of `kind` in an arm of `arm_kind`, or an empty string."""
    if kind_of(task) is not kind:
        return f"its statement is {kind_of(task)}, and the run's kind is {kind}"
    if "statement" in task and task["statement"]["state"] != StatementState.COMPLETE:
        return f"its statement is {task['statement']['state']}"
    if arm_kind is None or arm_kind is kind:
        return ""
    if (arm_kind, kind) != (StatementKind.TICKET_REWRITTEN, StatementKind.PULL_REQUEST_WITH_INTERFACE):
        return f"an arm of kind {arm_kind} runs only on a run of kind {StatementKind.PULL_REQUEST_WITH_INTERFACE}"
    if current_rewrite(task) is None:
        stored = task.get("ticket_rewrite")
        return ("it has no current rewrite of its ticket"
                + (f" (stored: {stored['state']}{', ' + stored['detail'] if 'detail' in stored else ''})" if stored else "")
                + "; run `rewrite`")
    return ""
