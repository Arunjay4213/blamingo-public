"""The text Blamingo posts on GitHub, as pure functions of a result file. A number that is not measured is a hyphen.

Text that Blamingo did not write (a path or an area name, which a fork's pull request chooses, and a cause or a fix line,
which a model wrote) enters the text only through `inert` or `_added_lines`.
"""

import html
import unicodedata
from collections import Counter

from .engine import GapRule, area_of
from .result import FIX_STATES, Measurement, RunData, Score, Stat

PENDING_MARK = "-"
FIX_STATE_NAMES = {"BeforeFix": "before the fix", "AfterFix": "after the fix"}
UNMEASURED: Measurement = {"kind": "Unmeasured"}
# The sets a result file's trust map can count, as `result-detail.json` names them in `trust_map.set`.
HELD_OUT, WORKING_SET = "HeldOut", "WorkingSet"
SET_NAMES = {HELD_OUT: "held-out", WORKING_SET: "working-set"}
NOT_MEASURED_YET = "Blamingo has not measured this repo yet, so no area has a pass rate."
# What the check says of the pull request itself (`docs/DECISIONS.md`, decisions 37 and 198).
NOT_JUDGED = ("Not judged. Blamingo grades an agent's change only by the tests the team merged for the same work, which "
              "the agent never saw. For a new pull request those tests are not written yet, and this check does not run "
              "its code.")
NO_SETUPS = ("No two agent setups have been compared on this repo's past pull requests yet, so this check shows no number "
             "about which one passes the team's tests more often.")
LOCKED = ("Locked. An agent's change here needs a person's review. Blamingo does not offer merging without one: no area "
          "of the code has enough measured past tasks to decide it.")
# A difference between two setups is called shown at this permutation p or below, as the experiments judge one.
SHOWN_AT_P = 0.05
# GitHub refuses a check run whose summary is longer than 65,535 characters.
SUMMARY_MAX_CHARS = 65_535
# What a pass is in every held-out count of a result file, its `heldOutOutcome`: `prove --outcome`, Tests by default.
TESTS, GATE, TESTS_AND_GATE = "Tests", "Gate", "TestsAndGate"
MERGE_GATE = "the repo's merge gate, the checks of its own CI that Blamingo runs"
PASSED = {TESTS: "passed the task's hidden tests", GATE: "passed the merge gate",
          TESTS_AND_GATE: "passed the task's hidden tests and the merge gate"}
JUDGED = {TESTS: "A task counts as passed when every attempt at it passed the tests its pull request added, which the agent did not see.",
          GATE: f"A task counts as passed when every attempt at it passed {MERGE_GATE}; the hidden tests were not judged.",
          TESTS_AND_GATE: ("A task counts as passed when every attempt at it passed both the tests its pull request added, which "
                           f"the agent did not see, and {MERGE_GATE}.")}
RATE_NAMES = {TESTS: "pass rate", GATE: "merge-gate pass rate", TESTS_AND_GATE: "tests-and-gate pass rate"}
RULE_KINDS = {"GateCheck": "A check of the merge gate", "Signal": "A habit no check enforces"}


def outcome_of(result: RunData) -> str:
    return result.get("heldOutOutcome", TESTS)


def _number(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else f"{value:.2f}"


def _dollars(value: float) -> str:
    """The one rule for a cost, the same as `dollars` in `site/src/data/run.ts`: 4 decimal places, which is what the
    result file holds, without the zeros after the cents. 0.5 is "$0.50" and 0.0236 is "$0.0236"."""
    digits = f"{value:.4f}"
    for _ in range(2):
        digits = digits.removesuffix("0")
    return f"${digits}"


def show_stat(stat: Stat, fmt=_number) -> str:
    return fmt(stat["value"]) if stat["kind"] == "Measured" else PENDING_MARK


def show_score(score: Score) -> str:
    return f"{show_stat(score['passed'])} of {show_stat(score['total'])}"


def _has_rate(measurement: Measurement) -> bool:
    return measurement["kind"] == "Measured" and measurement["total"] > 0


def show_pass_rate(measurement: Measurement) -> str:
    """Rounded down to a whole percent, so 43 of 48 is 89% and never reads as 90%. Whether an area has enough tasks for a
    rate is the engine's decision, which the file states as `TooFewTasks`."""
    if measurement["kind"] == "TooFewTasks":
        return f"{measurement['passed']} of {measurement['total']}, fewer than {measurement['needed']} tasks"
    if not _has_rate(measurement):
        return PENDING_MARK
    return f"{100 * measurement['passed'] // measurement['total']}% ({measurement['passed']} of {measurement['total']})"


def _inert_character(character: str) -> str:
    if character.isspace():
        return " "
    if unicodedata.category(character).startswith("C"):
        # Control and format characters, which can hide text or reverse the order it is shown in.
        character = "\N{REPLACEMENT CHARACTER}"
    return character if character.isascii() and character.isalnum() else f"&#{ord(character)};"


class Html(str):
    """HTML that is safe to place in an HTML block as it is. A plain `str` is escaped by whatever places it there."""

    __slots__ = ()


def inert(text: str) -> Html:
    """Text Blamingo did not write, as HTML that GitHub shows as it is and never acts on.

    It must be placed in an HTML block (`_table`, `_paragraph`), where markdown is not read at all.
    The code element is for what GitHub does after markdown, on the text of the page: it turns `@name`, `#12`,
    a commit id and an address into links, and acts on "fixes #12", everywhere except inside code.
    Every character but an ASCII letter, a digit and a space is written as a character reference, so the text
    cannot hold a tag, and would not be read as a markdown link, image or table border outside an HTML block either.
    There, markdown would still link an email address, which is why the HTML block is required.
    """
    return Html(f"<code>{''.join(_inert_character(c) for c in text)}</code>")


def _html(cell: str) -> str:
    return cell if isinstance(cell, Html) else html.escape(cell, quote=False)


def _paragraph(content: Html) -> str:
    """One line that starts with `<p>`, which makes it an HTML block up to the next blank line."""
    return f"<p>{content}</p>"


def _table(header: list[str], rows: list[list[str]]) -> str:
    """An HTML block: it starts with `<table>` and has no blank line, so nothing in it is read as markdown."""
    lines = ["<tr>" + "".join(f"<th>{_html(cell)}</th>" for cell in header) + "</tr>"]
    lines += ["<tr>" + "".join(f"<td>{_html(cell)}</td>" for cell in row) + "</tr>" for row in rows]
    return "\n".join(["<table>", *lines, "</table>"])


def _added_lines(lines: list[str]) -> str:
    """A fenced diff of added lines. Every line inside starts with `+`, so no text in it can close the fence."""
    physical = [part for line in lines for part in (line.splitlines() or [""])]
    return "```diff\n" + "\n".join(f"+{line}" for line in physical) + "\n```"


def _count_outcomes(result: RunData, outcome: str) -> str:
    """How many working-set tasks had the outcome, a hyphen while a task has not run. A task that ran and was never
    graded is counted under `NeverGraded` only, so it is in neither the passed nor the failed count."""
    outcomes = result["outcomes"]
    return PENDING_MARK if "Pending" in outcomes else str(outcomes.count(outcome))


def _found(result: RunData, rules: list[GapRule] | None) -> tuple[str, str]:
    """The title and the section "What Blamingo found": the rules of a fix of `gap`, or the causes of a fix of `fix`."""
    if rules is not None:
        title = f"Add the {len(rules)} rule{'' if len(rules) == 1 else 's'} coding agents miss in this repo"
        table = _table(
            ["Rule", "What it is", "Human changes that follow it", "Agent attempts that follow it", "Tasks where the agent's miss repeats"],
            [[inert(r.name), RULE_KINDS[r.kind], f"{r.human_has} of {r.human_of}", f"{r.attempts_have} of {r.attempts_of}", str(r.tasks)]
             for r in rules])
        return title, f"""Blamingo replayed this repo's merged pull requests against a coding agent and ran {MERGE_GATE}, on each change: the human one and the agent's.
These are the rules the human changes follow and the agent's changes miss, again and again on the same tasks.

{table}"""
    named = sum(1 for c in result["clusters"] if c["cause"]["kind"] == "Named")
    title = f"Fix {named} cause{'' if named == 1 else 's'} of agent failure"
    causes = _table(
        ["Area", "Failed runs", "Cause"],
        [[inert(c["area"]), show_stat(c["failures"]), inert(c["cause"]["text"]) if c["cause"]["kind"] == "Named" else "No cause named"]
         for c in result["clusters"]])
    return title, f"""Blamingo replayed this repo's merged pull requests against a coding agent, with the tests of each one hidden.
It grouped the failed runs by the cause they share.

{causes}"""


def fix_pull_request(result: RunData, rules: list[GapRule] | None = None) -> tuple[str, str]:
    """Title and body of the pull request that carries the fix. `rules` are those of a fix `gap` wrote, None for a fix
    of `fix`. The proof's counts say what a pass was, the result's `heldOutOutcome`."""
    title, found = _found(result, rules)
    outcome = outcome_of(result)
    change = "\n\n".join(f"{_paragraph(inert(f['path']))}\n\n{_added_lines(f['added'])}" for f in result["fix"]["files"])
    prove, cost = result["prove"], result["costPerTask"]
    proof_rows = [[f"Held-out tasks whose every attempt {PASSED[outcome]}", show_score(prove["heldOut"]["before"]),
                   show_score(prove["heldOut"]["after"])]]
    if prove["area"]["name"] != PENDING_MARK:
        proof_rows.append([Html(f"The same in {inert(prove['area']['name'])}"), show_score(prove["area"]["before"]),
                           show_score(prove["area"]["after"])])
    proof_rows.append(["Cost per task", show_stat(cost["before"], _dollars), show_stat(cost["after"], _dollars)])
    proof = _table(["", "Before this change", "After this change"], proof_rows)
    mine = result["mine"]
    body = f"""## What Blamingo found

{found}

## The change

{change}

## The proof

Measured on held-out tasks, which were not used to find {'the rules' if rules is not None else 'the causes'} or to choose this change.
{JUDGED[outcome]}

{proof}

## How it was measured

- Merged pull requests scanned: {show_stat(mine['scanned'])}
- Gradable tasks kept: {show_stat(mine['kept'])}
- Tasks held out: {show_stat(mine['heldOut'])}
- Working-set tasks where every attempt passed the task's hidden tests: {_count_outcomes(result, 'Pass')}
- Working-set tasks where an attempt failed them: {_count_outcomes(result, 'Fail')}
- Working-set tasks that ran and were never graded, because every attempt ended in an error: {_count_outcomes(result, 'NeverGraded')}

A hyphen means the number is not measured.
"""
    return title, body


def _area_key(area: str) -> str:
    return area.rstrip("/")


def verdict_text(verdict: str, reason: str, power: float | None) -> str:
    """A verdict with its power beside it, as the engine prints it (`docs/DECISIONS.md`, decision 177)."""
    return f"{verdict} ({reason}), power {PENDING_MARK if power is None else f'{power:.2f}'}"


PROOF_JUDGED_ON = {TESTS: "the hidden tests", GATE: "the merge gate", TESTS_AND_GATE: "the hidden tests and the merge gate"}


def _proof_lines(proof: dict, outcome: str) -> str:
    rule = proof["power_rule"]
    return (f"The proof of Blamingo's fix on the held-out tasks, judged on {PROOF_JUDGED_ON[outcome]}: "
            f"{verdict_text(proof['verdict'], proof['reason'], proof['power'])}.\n"
            f"The power is the chance that a proof like this one accepts a fix that makes the {rule['effect_tasks']} tasks "
            f"the agent passed least often pass every time. Below {rule['min_power']}, a proof that shows no gain cannot say "
            "that the fix has none.\n")


def _cost_of(arm: dict) -> str:
    if arm["cost_usd_mean"] is None:
        return PENDING_MARK
    if not arm["attempts_without_measured_cost"]:
        return _dollars(arm["cost_usd_mean"])
    return (f"at least {_dollars(arm['cost_usd_at_least_mean'])}; {arm['attempts_without_measured_cost']} of "
            f"{arm['graded_attempts']} attempts of unknown cost")


def _setups_section(compared: dict) -> str:
    """Two setups side by side on the repo's own past pull requests, each number as `compare` printed it on the stored
    run, with the run and the write-up named."""
    first, second = compared["arms"]
    table = _table(["Setup", "Agent", "Attempts that passed every hidden test", "Cost per attempt, mean"], [
        [Html(f"{html.escape(name, quote=False)} {inert(arm['label'])}"), arm["agent"],
         f"{arm['attempts_passed']} of {arm['graded_attempts']}", _cost_of(arm)]
        for name, arm in zip(compared["names"], compared["arms"], strict=True)])
    gap, p = compared["attempts_passed_gap"], compared["permutation_test_p"]
    moved = (f"{abs(gap)} {'more' if gap > 0 else 'fewer'} attempt{'' if abs(gap) == 1 else 's'} passed" if gap
             else "the same number of attempts passed")
    tested = "" if p is None else f" (permutation test over the tasks, p = {p:.4f})"
    told = ("" if p is None else "On these tasks that gap is larger than chance alone gives, at p of 0.05 or less." if p <= SHOWN_AT_P
            else "These runs do not show that either setup passes the team's tests more often.")
    lines = [f"{inert(second['label'])} against {inert(first['label'])}: {moved}{tested}. {told}".rstrip(),
             f"The cost per attempt was higher with {inert(second['label'])} on {compared['tasks_cost_higher']} tasks and "
             f"lower on {compared['tasks_cost_lower']}.",
             *([html.escape(compared["caution"], quote=False)] if compared["caution"] else []),
             f"From Blamingo's stored run {inert(compared['run'])}: the engine's {inert('compare')} of the labels "
             f"{inert(first['label'])} and {inert(second['label'])}, task files sha256 {inert(compared['task_files_sha256'][:16])}, "
             f"written up in {inert(compared['source'])} in Blamingo's repository."]
    paragraphs = "\n".join(_paragraph(Html(line)) for line in lines)
    return f"""On {compared['matched_tasks']} past pull requests of this repo, a coding agent in each setup below was given the work of each one, in a copy of the repo from before it, and its change was graded by the tests the team merged with that pull request, which the agent never saw.

{table}

{paragraphs}"""


def _fix_section(result: RunData | None, no_result: str | None, trust_map_set: str, proof: dict | None) -> str:
    if not result:
        return no_result or NOT_MEASURED_YET
    if not proof:
        return (f"Blamingo measured this repo's agent on its {SET_NAMES[trust_map_set]} tasks in one setup only and proved no "
                "fix there, so this check shows no pass rate of it: a number here is always set beside the one it is "
                "compared with.")
    outcome = outcome_of(result)
    what = {TESTS: "a coding agent completed, by the tests its pull request added",
            GATE: f"where every coding-agent attempt passed {MERGE_GATE}",
            TESTS_AND_GATE: f"where every coding-agent attempt passed the task's hidden tests and {MERGE_GATE}"}[outcome]
    return (_proof_lines(proof, outcome)
            + f"The pass rates in the table above are the share of held-out past tasks in each area {what}, before and after "
              "the fix; an area shows them only when the fix was accepted, so that each is beside the other.\n"
            + ("The hidden tests were not judged. A change can pass the merge gate and still be wrong, so these rates say how often "
               "agent changes meet the repo's own checks, not whether they are correct.\n" if outcome == GATE else "")
            + "An area with too few held-out tasks has no rate; its row says how many it needs.")


def check_output(changed_paths: list[str], result: RunData | None, no_result: str | None = None,
                 trust_map_set: str = HELD_OUT, proof: dict | None = None, setups: dict | None = None) -> dict:
    """The `output` of the check run on a pull request: that the change itself is not judged, the areas it touches,
    which of two agent setups passes the team's tests on its past pull requests, what Blamingo's own fix did, and that
    merging without a person is locked (`docs/DECISIONS.md`, decision 198). Every number is set beside the one it is compared with.

    `no_result` says why there is no result, when Blamingo knows why. `trust_map_set` is the set the result's trust map
    counts. `proof` is the verdict on Blamingo's fix, with its power, when the held-out set was run with one; only then
    are the areas' rates shown, before and after the fix. `setups` is what the step CompareSetups kept.
    """
    files_per_area = Counter(area_of(path) for path in changed_paths)
    header = ["Area", "Files changed"]
    areas_touched = sorted(files_per_area)
    rows = [[inert(area), str(files_per_area[area])] for area in areas_touched]
    if result and proof:
        outcome = outcome_of(result)
        measured_areas = {_area_key(row["area"]): row["measurements"] for row in result["trustMap"]}
        header += [f"Held-out {RATE_NAMES[outcome]} {FIX_STATE_NAMES[state]}" for state in FIX_STATES]
        for area, row in zip(areas_touched, rows, strict=True):
            # An area the result file has no row for had no gradable task.
            measurements = measured_areas.get(_area_key(area), {state: UNMEASURED for state in FIX_STATES})
            # The engine leaves "after" Pending for a fix it did not accept, and a rate alone would be a level.
            compared = all(measurements[state]["kind"] != "Pending" for state in FIX_STATES)
            row += [show_pass_rate(measurements[state]) if compared else PENDING_MARK for state in FIX_STATES]
    areas, files = len(files_per_area), len(changed_paths)
    title = (f"{len(setups['arms'])} agent setups compared on {setups['matched_tasks']} past pull requests" if setups
             else f"{areas} area{'' if areas == 1 else 's'} of the code touched")
    compared = _setups_section(setups) if setups else NO_SETUPS
    fix = _fix_section(result, no_result, trust_map_set, proof)

    def summary(shown: int) -> str:
        left_out = len(rows) - shown
        left_out_line = f"\n{left_out} more area{' is' if left_out == 1 else 's are'} not shown, because a check has a size limit.\n" if left_out else ""
        return f"""This pull request changes {files} file{'' if files == 1 else 's'} in {areas} area{'' if areas == 1 else 's'} of the code.

## This change
{NOT_JUDGED}

{_table(header, rows[:shown])}
{left_out_line}
## Which setup passes the team's tests
{compared}

## Blamingo's fix
{fix}

## Merging without a person's review
{LOCKED}

A hyphen means the number is not measured.
"""

    shown = len(rows)
    while shown and len(summary(shown)) > SUMMARY_MAX_CHARS:
        # Rows are about the same length, so this reaches the limit in a few rounds.
        shown = min(shown - 1, shown * SUMMARY_MAX_CHARS // len(summary(shown)))
    return {"title": title, "summary": summary(shown)}


def check_not_finished_output() -> dict:
    return {"title": "Check did not finish", "summary": "Blamingo could not finish this check because of an error on its own side.\n"}
