"""`gap`: the repo's merge gate and the content signals on the human changes against one working-set label's attempts,
and for the gaps that count an instruction-file variant written from the checks' own commands and the repo's own rule
text, with no model (issue #213, the step #190 did by hand)."""

import hashlib
import json
import re
import shlex
import tempfile
from pathlib import Path

from . import git, hooks
from .config import GateCheck, RepoConfig, expand
from .fix import fix_files
from .gate import definition_sha256, diff_did_not_apply, state_of
from .prove import PASS_TEST_LEVEL
from .report import permutation_test_p
from .result import newest_base_commit
from .sandbox import INFRA_OUTCOMES, TestOutcome
from .signals import LINTS, SIGNALS, TaskChanges, collect, table
from .states import CandidateState, GapKind, GapResult, GapVerdict, GateDrop, GateState
from .store import RunPaths, load_tasks, write_text
from .variants import NONE, RUN_FIX, patch_paths

# A rule of the repo is one its humans keep, with their own few exceptions: 2 of zarr-python's 62 pull requests add no
# release note. Below this share the humans skip it too, and an agent that skips it is not missing the repo's practice.
HUMAN_MIN_SHARE = 0.9
# One task can be one pull request's quirk; two show that the miss repeats. It is cluster's rule for a cause
# (`MIN_TASKS_PER_CAUSE`). Whether the misses are enough to prove a fix is the best-case rule, not this one.
MIN_GAP_TASKS = 2
# A task counts toward a gap only when the agent missed there at least twice, in at least half of at least 3 attempts
# with a gate result. A single miss is often chance: on tox's 1-round baseline, agents without any line passed 8 of
# the 10 tasks they had missed once (#216, issue #228), and at 2 rounds one miss of two still counted (issue #232).
# Three attempts let a task show two misses beside one chance pass.
MIN_ATTEMPTS_PER_TASK = 3
MIN_TASK_MISSES = 2
MIN_MISS_SHARE = 0.5
# A new test function is in a test file, so its sentence asks for the test file too.
COVERED_BY = {"test-file": "test-function"}
# A quote is the repo's rule, not its whole documentation; tox's "Changelog entries" section has 2,162 characters.
RULE_QUOTE_MAX_CHARS = 3000
GATE_HEADING = "## Before you stop"
GATE_INTRO = "Do each of these for every change; this repository's own checks fail a pull request that skips one:"
SIGNAL_INTRO = "Nearly every merged pull request here also does these, which no check enforces:"


class GapRefused(Exception):
    pass


def _folders(globs: list[str]) -> str:
    names = [f"`{g.removesuffix('*')}`" for g in globs]
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} or {names[-1]}"


SIGNAL_SENTENCES = {
    "test-function": lambda cfg: f"Add a test function (`def test_...`) in a file under {_folders(cfg.test_globs)} that "
                                 "checks the change.",
    "test-file": lambda cfg: f"Add or change a test file under {_folders(cfg.test_globs)} for the change.",
    "release-note": lambda cfg: f"Add a release note: a new file under `{cfg.release_note_folder}`.",
    "docs": lambda cfg: "Update the documentation the change affects, under `docs/` or in the `.rst` or `.md` file "
                        "that covers it.",
    "annotated": lambda cfg: "Give every function you add a type on each parameter and on its return.",
}


def _verdict(human: dict, attempts: dict, tasks: list[str]) -> GapVerdict:
    if not human["of"] or not attempts["of"]:
        return GapVerdict.NO_VALUE
    if human["has"] / human["of"] < HUMAN_MIN_SHARE:
        return GapVerdict.HUMAN_SHARE_LOW
    if len(tasks) < MIN_GAP_TASKS:
        return GapVerdict.TOO_FEW_TASKS
    return GapVerdict.COUNTS


def _gate_check_of(record: dict, name: str) -> dict | None:
    return next((c for c in record.get("checks", []) if c["name"] == name), None)


def _repeats(misses: int, values: int) -> bool:
    return values >= MIN_ATTEMPTS_PER_TASK and misses >= MIN_TASK_MISSES and misses >= MIN_MISS_SHARE * values


def _counted_tasks(task_misses: dict[str, list[int]]) -> list[str]:
    return [task for task, (misses, values) in task_misses.items() if _repeats(misses, values)]


def with_gate_result(cfg: RepoConfig, rows: list[TaskChanges]) -> list[TaskChanges]:
    """Each task with only the attempts that have a result of the gate the config has now (`Passed` or `Failed`) with
    a value of its checks, so not one whose diff did not apply, which has a result and no value: miss, miss and such an
    attempt counted 3 attempts while the check had 2 values (issue #256). It is the one set every count of `gap` is on:
    the attempts per task, the misses, the signals and the best case."""
    current = definition_sha256(cfg)
    return [TaskChanges(row.task, row.human,
                        [(a, change) for a, change in row.attempts
                         if a.get("gate_check", {}).get("definition_sha256") == current
                         and state_of(row.task, a) in (GateState.PASSED, GateState.FAILED)
                         and not diff_did_not_apply(a["gate_check"])])
            for row in rows]


def too_few_attempts(cfg: RepoConfig, rows: list[TaskChanges], label: str) -> list[str]:
    """The tasks with fewer attempts with a gate result than a repeat needs, which count toward no gap. When they are
    half of the tasks or more, the label is a baseline of too few rounds, and `gap` is refused."""
    short = [row.task["id"] for row in with_gate_result(cfg, rows) if len(row.attempts) < MIN_ATTEMPTS_PER_TASK]
    if 2 * len(short) >= len(rows):
        raise GapRefused(f"{len(short)} of {len(rows)} tasks have fewer than {MIN_ATTEMPTS_PER_TASK} attempts of {label} "
                         f"with a result of the current gate ({definition_sha256(cfg)}); a miss counts on a task only "
                         f"when it happened at least {MIN_TASK_MISSES} times there, in at least {MIN_MISS_SHARE:.0%} of "
                         f"at least {MIN_ATTEMPTS_PER_TASK} such attempts, so the baseline needs at least "
                         f"{MIN_ATTEMPTS_PER_TASK} rounds graded by this gate (`gate --label {label}` grades stored "
                         "attempts by it)")
    return short


def gate_rows(cfg: RepoConfig, rows: list[TaskChanges]) -> list[dict]:
    """Per gate check, from the stored records of the gate the config has now: on how many tasks the human change
    passes it, how many attempts pass it, per task where the human change passes and an attempt fails the misses and
    the attempts with a value, and the tasks where those misses repeat (`_repeats`).

    The human change fails a check where the gate dropped it as `HumanChangeFails`; any other drop gives no value. An
    attempt has a value where it has a result of the current gate (`with_gate_result`)."""
    current = definition_sha256(cfg)
    rows = with_gate_result(cfg, rows)
    out = []
    for check in cfg.gate:
        human, attempts, task_misses = {"has": 0, "of": 0}, {"has": 0, "of": 0}, {}
        for row in rows:
            record = row.task.get("gate", {})
            entry = _gate_check_of(record, check.name) if record.get("definition_sha256") == current else None
            if entry is None or not (entry["applies"] or entry.get("dropped") == GateDrop.HUMAN_CHANGE_FAILS):
                continue
            human["of"] += 1
            if not entry["applies"]:
                continue
            human["has"] += 1
            passed = []
            for attempt, _ in row.attempts:
                ran = _gate_check_of(attempt["gate_check"], check.name)
                if ran is not None and ran["outcome"] not in INFRA_OUTCOMES:
                    passed.append(ran["outcome"] == TestOutcome.PASSED)
            attempts["has"] += sum(passed)
            attempts["of"] += len(passed)
            if False in passed:
                task_misses[row.task["id"]] = [passed.count(False), len(passed)]
        tasks = _counted_tasks(task_misses)
        out.append({"kind": GapKind.GATE_CHECK, "name": check.name, "human": human, "attempts": attempts,
                    "task_misses": task_misses, "tasks": tasks, "verdict": _verdict(human, attempts, tasks)})
    return out


def signal_rows(cfg: RepoConfig, rows: list[TaskChanges]) -> list[dict]:
    """Per content signal, from `signals` with no lint: the share of human changes and of attempts that have it, per
    task where the human change has it and an attempt lacks it the lacks and the attempts with a value, and the tasks
    where those lacks repeat. A signal that a gate check is named like or enforces (`signal`) is judged as the check,
    and the lint signals are the gate's hook checks, so neither is a row here."""
    rows = with_gate_result(cfg, rows)
    enforced = {check.signal for check in cfg.gate if check.signal}
    judged_by_gate = {check.name for check in cfg.gate} | enforced
    by_name = {s.name: s for s in SIGNALS}
    unknown = enforced - set(by_name)
    if unknown:
        raise GapRefused(f"gate check signal {', '.join(sorted(unknown))} is not a signal of `signals`")
    out = []
    for r in table(cfg, rows):
        if r["signal"] in LINTS or r["signal"] in judged_by_gate:
            continue
        human = {"has": r["human_tasks"]["has"], "of": r["human_tasks"]["of"]}
        attempts = {"has": r["agent_attempts"]["has"], "of": r["agent_attempts"]["of"]}
        signal, task_misses = by_name[r["signal"]], {}
        for row in rows:
            if not signal.read(cfg, row.human):
                continue
            values = [v for v in (signal.read(cfg, change) for _, change in row.attempts) if v is not None]
            if False in values:
                task_misses[row.task["id"]] = [values.count(False), len(values)]
        tasks = _counted_tasks(task_misses)
        out.append({"kind": GapKind.SIGNAL, "name": r["signal"], "human": human, "attempts": attempts,
                    "task_misses": task_misses, "tasks": tasks, "verdict": _verdict(human, attempts, tasks)})
    counted = {r["name"] for r in out if r["verdict"] is GapVerdict.COUNTS}
    for r in out:
        if r["verdict"] is GapVerdict.COUNTS and r["name"] not in SIGNAL_SENTENCES:
            r["verdict"] = GapVerdict.NO_SENTENCE
        elif r["verdict"] is GapVerdict.COUNTS and COVERED_BY.get(r["name"]) in counted:
            r["verdict"] = GapVerdict.COVERED
            r["covered_by"] = COVERED_BY[r["name"]]
    return out


def best_case(cfg: RepoConfig, rows: list[TaskChanges], counted: dict[str, set[str]]) -> dict:
    """The most a patch for the counted gate gaps could show on the label's own attempts: every attempt whose failed
    checks all count, each on this task (`counted`, check name to the tasks where its misses repeat), passes, and every
    other attempt is as it is. The accept rule's pass test on that pair says whether a proof on tasks like these could
    accept such a patch at all. An attempt whose diff did not apply is in no count (`with_gate_result`)."""
    per_task = []
    for row in with_gate_result(cfg, rows):
        fixable = {name for name, tasks in counted.items() if row.task["id"] in tasks}
        graded, now, best = 0, 0, 0
        for attempt, _ in row.attempts:
            gate_check = attempt["gate_check"]
            failing = {c["name"] for c in gate_check["checks"] if c["outcome"] != TestOutcome.PASSED}
            passed = gate_check["state"] == GateState.PASSED
            graded += 1
            now += passed
            best += passed or bool(failing and failing <= fixable)
        if graded:
            per_task.append((graded, now, best))
    attempts, now, best = (sum(x[i] for x in per_task) for i in range(3))
    p = permutation_test_p(per_task) if per_task else 1.0
    return {"tasks": len(per_task), "attempts": attempts, "passed": now, "best_case_passed": best, "p": p,
            "pass_test_level": PASS_TEST_LEVEL, "accepted": best > now and p <= PASS_TEST_LEVEL}


def _quote(text: str) -> list[str]:
    return [f"  > {line}".rstrip() for line in text.strip("\n").splitlines()]


RST_ADORNMENT = re.compile(r"([=\-~^*#+`:.'\"_!$%&,;/<>?@\\|])\1{2,}\s*")
MD_HEADING = re.compile(r"(#{1,6})\s+(.*?)\s*#*\s*$")


def _headings(lines: list[str]) -> list[tuple[int, int, str, str]]:
    """Each heading of a Markdown or reStructuredText text: (first line, first line after it, title, style). A
    Markdown style is its number of `#`; a reStructuredText one is its adornment character, with or without an
    overline. Lines in a fenced code block, and indented ones, are not headings."""
    out, fenced, i = [], False, 0
    while i < len(lines):
        line = lines[i]
        if line.startswith(("```", "~~~")):
            fenced = not fenced
        elif not fenced and (m := MD_HEADING.fullmatch(line)):
            out.append((i, i + 1, m[2], m[1]))
        elif (not fenced and i + 2 < len(lines) and RST_ADORNMENT.fullmatch(line) and lines[i + 1].strip()
              and lines[i + 2].rstrip() == line.rstrip()):
            out.append((i, i + 3, lines[i + 1].strip(), "over" + line[0]))
            i += 3
            continue
        elif (not fenced and i + 1 < len(lines) and line.strip() and not line[0].isspace()
              and RST_ADORNMENT.fullmatch(lines[i + 1]) and len(lines[i + 1].rstrip()) >= len(line.rstrip())):
            out.append((i, i + 2, line.strip(), lines[i + 1][0]))
            i += 2
            continue
        i += 1
    return out


def section_text(text: str, title: str) -> str:
    """The body of the one section headed `title`, up to the next heading of its level or above. A reStructuredText
    level is the order in which its style first appears, as docutils reads it."""
    lines = text.splitlines()
    headings = _headings(lines)
    styles = list(dict.fromkeys(style for *_, style in headings))

    def level(style: str) -> int:
        return len(style) if style.startswith("#") else styles.index(style)

    found = [h for h in headings if h[2] == title]
    if len(found) != 1:
        raise GapRefused(f"no heading {title!r}" if not found else f"{len(found)} headings {title!r}")
    _, start, _, style = found[0]
    end = next((first for first, _, _, s in headings if first >= start and level(s) <= level(style)), len(lines))
    return "\n".join(lines[start:end]).strip("\n")


def gate_sentence(cfg: RepoConfig, check: GateCheck, pre_commit: str, read) -> tuple[str, list[str]]:
    """The sentence for a gate gap, and the lines quoted under it. A hook check: its command as the gate runs it, in
    the repo's names. A command check with a rule file: the file's text, or the section `rule_section` of it, the
    repo's own words. Else its command, when it is one line; a program is no sentence, and is refused."""
    if check.hook:
        entries = hooks.stated_entries(pre_commit, check.hook)
        if entries is None:
            raise GapRefused(f"the {check.hook} hook of {hooks.PRE_COMMIT_CONFIG} at the newest base commit is not one "
                             "the gate runs, so its command cannot be stated")
        if hooks.always_run(pre_commit, check.hook):
            return (f"Run `{entries[0][0]}`, the `{check.hook}` hook of `{hooks.PRE_COMMIT_CONFIG}`, which checks every "
                    "file its own configuration names whatever you changed, and fix what it reports until it passes.",
                    [])

        def which(include: str, exclude: str) -> str:
            return ((f" whose path matches `{include}`" if include else "")
                    + (f" and not `{exclude}`" if include and exclude else
                       f" whose path does not match `{exclude}`" if exclude else ""))
        (command, include, exclude), *more = entries
        parts = [f"`{command}` on the `.py`, `.pyi` and `.ipynb` files you changed{which(include, exclude)}",
                 *(f"`{c}` on those{which(i, e) or ' too'}" for c, i, e in more)]
        listed = parts[0] if not more else ", ".join(parts[:-1]) + ", and " + parts[-1]
        return (f"Run {listed}, as the `{check.hook}` hook of `{hooks.PRE_COMMIT_CONFIG}` does, and fix what it "
                "reports until it passes.", [])
    if check.rule_file:
        text = read(check.rule_file)
        if text is None:
            raise GapRefused(f"{check.name}: its rule_file {check.rule_file} is not at the newest base commit")
        where = f"`{check.rule_file}`"
        if check.rule_section:
            try:
                text = section_text(text, check.rule_section)
            except GapRefused as e:
                raise GapRefused(f"{check.name}: {check.rule_file} at the newest base commit has {e}") from None
            where = f'the section "{check.rule_section}" of `{check.rule_file}`'
        if len(text) > RULE_QUOTE_MAX_CHARS:
            raise GapRefused(f"{check.name}: {where} has {len(text)} characters, more than the "
                             f"{RULE_QUOTE_MAX_CHARS} a quote may have")
        return f"Follow {where} for every change, as the `{check.name}` check requires; it says:", _quote(text)
    command = shlex.join(expand(check.command, {"python": "python"}, {"changed_files": ["<the files you changed>"]}))
    if "\n" in command:
        raise GapRefused(f"{check.name}: its command is a program of {command.count(chr(10)) + 1} lines, which no "
                         "sentence can name; give the check the rule_file (and rule_section) where the repo states "
                         "its rule")
    return f"Run `{command}` at the repository root and fix what it reports until it exits 0.", []


def file_text(path: str, existing: str, gate: list[dict], signal: list[dict]) -> str:
    """The whole file after the patch: the existing one with the new section after it, or a new one."""
    def bullets(sentences: list[dict]) -> str:
        lines = []
        for s in sentences:
            lines += [f"- {s['text']}", *(["", *s["quote"], ""] if s["quote"] else [])]
        return "\n".join(lines).rstrip("\n")

    parts = [existing.rstrip("\n") if existing.strip() else f"# {path}", GATE_HEADING, GATE_INTRO, bullets(gate)]
    if signal:
        parts += [SIGNAL_INTRO, bullets(signal)]
    return "\n\n".join(parts) + "\n"


def _share(c: dict) -> str:
    return f"{c['has']}/{c['of']}"


def _sentence(row: dict, text: str, quote: list[str]) -> dict:
    return {"text": text, "quote": quote, "kind": row["kind"], "gap": row["name"], "tasks": row["tasks"],
            "human": _share(row["human"]), "attempts": _share(row["attempts"])}


def _check_name(name: str, variants_dir: Path) -> None:
    if name in (NONE, RUN_FIX) or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", name):
        raise GapRefused(f"variant name {name!r}: lower-case letters, digits and dashes, not {NONE} or {RUN_FIX}")
    if (variants_dir / f"{name}.remove").exists():
        raise GapRefused(f"{variants_dir / name}.remove exists; a gap variant is a patch alone, so choose another name")


def gap(cfg: RepoConfig, paths: RunPaths, label: str, name: str, variants_dir: Path) -> dict:
    """The gap table of `label`, and the variant `name` in `variants_dir` when a gate gap counts and its best case could
    be accepted: `<name>.patch` and `<name>.gap.json`, which says which gap each sentence came from."""
    _check_name(name, variants_dir)
    if not cfg.gate:
        raise GapRefused(f"{cfg.repo} has no [[gate]] check in its config, so there is no merge gate to compare")
    rows = collect(paths, label)
    if not rows:
        raise GapRefused(f"no Graded attempt of {label} on a Validated task of the working set")
    short = too_few_attempts(cfg, rows, label)
    gate, signal = gate_rows(cfg, rows), signal_rows(cfg, rows)
    counted = {r["name"]: set(r["tasks"]) for r in gate if r["verdict"] is GapVerdict.COUNTS}
    best = best_case(cfg, rows, counted)
    record = {"run": f"{paths.run_dir.parent.name}/{paths.run_dir.name}", "label": label, "variant": name, "gate_definition_sha256": definition_sha256(cfg),
              "rules": {"HUMAN_MIN_SHARE": HUMAN_MIN_SHARE, "MIN_GAP_TASKS": MIN_GAP_TASKS,
                        "MIN_ATTEMPTS_PER_TASK": MIN_ATTEMPTS_PER_TASK, "MIN_TASK_MISSES": MIN_TASK_MISSES,
                        "MIN_MISS_SHARE": MIN_MISS_SHARE, "COVERED_BY": COVERED_BY,
                        "RULE_QUOTE_MAX_CHARS": RULE_QUOTE_MAX_CHARS, "PASS_TEST_LEVEL": PASS_TEST_LEVEL},
              "tasks": len(rows), "attempts": sum(len(row.attempts) for row in rows),
              "attempts_with_gate_result": sum(len(row.attempts) for row in with_gate_result(cfg, rows)),
              "tasks_with_too_few_attempts": short, "rows": gate + signal, "best_case": best}
    if not counted:
        return {**record, "result": GapResult.NO_GATE_GAP}
    if not best["accepted"]:
        return {**record, "result": GapResult.BEST_CASE_NOT_ACCEPTED}

    # Only `status`, `base_commit` and the merge date of each task are read here, never a held-out attempt or patch.
    tasks = [t for t in load_tasks(paths) if t["status"]["state"] == CandidateState.VALIDATED]
    newest = newest_base_commit(tasks)

    def read(path: str) -> str | None:
        if not git.file_exists(paths.mirror, newest, path):
            return None
        return git.show_file(paths.mirror, newest, path).decode(errors="replace")

    pre_commit = hooks.pre_commit_config(paths.mirror, newest)
    by_name = {check.name: check for check in cfg.gate}
    gate_sentences = [_sentence(r, *gate_sentence(cfg, by_name[r["name"]], pre_commit, read))
                      for r in gate if r["verdict"] is GapVerdict.COUNTS]
    signal_sentences = [_sentence(r, SIGNAL_SENTENCES[r["name"]](cfg), [])
                        for r in signal if r["verdict"] is GapVerdict.COUNTS]
    targets = fix_files(read)
    with tempfile.TemporaryDirectory(prefix="blamingo-gap-") as tmp:
        checkout = Path(tmp) / "checkout"
        git.materialize(paths.mirror, newest, checkout, {})
        for path in targets:
            (checkout / path).write_text(file_text(path, read(path) or "", gate_sentences, signal_sentences))
        patch = git.working_diff(checkout)
        missing = [path for path in targets if path not in patch_paths(patch)]
        if missing:
            raise GapRefused(f"{', '.join(missing)} is ignored by the repo's .gitignore at {newest}, so it cannot be in "
                             "a patch")
        commits = sorted({t["base_commit"] for t in tasks})
        failing = [c for c in commits if not git.applies_at(paths.mirror, c, patch, Path(tmp) / "apply.index")]
    record |= {"made_at_commit": newest, "files": targets, "sentences": gate_sentences + signal_sentences,
               "base_commits_checked": len(commits), "does_not_apply_at": failing,
               "patch_sha256": hashlib.sha256(patch.encode("utf-8", "surrogateescape")).hexdigest()}
    if failing:
        return {**record, "result": GapResult.DID_NOT_APPLY_AT_EVERY_BASE}
    patch_file, notes_file = variants_dir / f"{name}.patch", variants_dir / f"{name}.gap.json"
    notes = json.dumps({**record, "result": GapResult.WRITTEN}, indent=2) + "\n"
    if patch_file.exists() and patch_file.read_text(errors="surrogateescape") != patch:
        raise GapRefused(f"{patch_file} exists with another text; choose another name, or move it away if no run used it")
    write_text(patch_file, patch)
    write_text(notes_file, notes)
    return {**record, "result": GapResult.WRITTEN, "patch_file": str(patch_file)}


def _pr(task_id: str) -> str:
    return task_id.rsplit("-", 1)[-1]


def render(result: dict) -> str:
    rules = result["rules"]
    lines = [f"gap of label {result['label']} on the working set of {result['run']}",
             f"  {result['tasks']} Validated tasks with a Graded attempt, {result['attempts']} Graded attempts, "
             f"{result['attempts_with_gate_result']} with a result of the gate {result['gate_definition_sha256']}; "
             "every count below is on those",
             f"  a gap counts when the human change passes or has it on at least {rules['HUMAN_MIN_SHARE']:.0%} of the "
             f"tasks and the misses repeat on at least {rules['MIN_GAP_TASKS']} tasks where the human change does not: "
             f"at least {rules['MIN_TASK_MISSES']} misses and at least {rules['MIN_MISS_SHARE']:.0%} of the task's "
             f"attempts, of at least {rules['MIN_ATTEMPTS_PER_TASK']} with a value"]
    if result["tasks_with_too_few_attempts"]:
        lines.append(f"  {len(result['tasks_with_too_few_attempts'])} tasks have fewer than "
                     f"{rules['MIN_ATTEMPTS_PER_TASK']} attempts with a gate result and count toward no gap: "
                     + " ".join(map(_pr, result["tasks_with_too_few_attempts"])))
    header = ("kind", "name", "human (tasks)", "agent (attempts)", "gap", "tasks a miss repeats", "missed, not repeated",
              "verdict")
    body = []
    for r in result["rows"]:
        h, a = r["human"], r["attempts"]
        points = f"{round(100 * (h['has'] / h['of'] - a['has'] / a['of'])):+d}" if h["of"] and a["of"] else "-"
        missed = f"{len(r['tasks'])}" + (f": {' '.join(map(_pr, r['tasks']))}" if r["tasks"] else "")
        once = [t for t in r["task_misses"] if t not in r["tasks"]]
        verdict = r["verdict"] + (f"({r['covered_by']})" if "covered_by" in r else "")
        body.append((r["kind"], r["name"], _share(h), _share(a), points, missed, str(len(once)), verdict))
    widths = [max(len(row[i]) for row in [header, *body]) for i in range(len(header))]
    lines += ["  " + "  ".join(cell.ljust(w) for cell, w in zip(row, widths)).rstrip() for row in [header, *body]]
    b = result["best_case"]
    lines.append(f"best case, every attempt whose failed checks all count on its task passing: gate {b['passed']}/{b['attempts']} "
                 f"-> {b['best_case_passed']}/{b['attempts']} on {b['tasks']} tasks, permutation p {b['p']:.4f} "
                 f"({'at most' if b['accepted'] else 'not at most'} {b['pass_test_level']})")
    outcome = result["result"]
    if outcome == GapResult.NO_GATE_GAP:
        lines.append(f"result: {outcome}: no gap that counts on a gate check, so no patch is written. A content signal "
                     "alone makes no patch: the merge gate, which proves the patch, cannot see it.")
    elif outcome == GapResult.BEST_CASE_NOT_ACCEPTED:
        lines.append(f"result: {outcome}: even if every counted gate miss were fixed, the accept rule's pass test would "
                     "not find the gain on these tasks, so no patch is written.")
    else:
        for s in result["sentences"]:
            lines.append(f"  [{s['kind']} {s['gap']}, {len(s['tasks'])} tasks, human {s['human']}, agent "
                         f"{s['attempts']}] {s['text']}")
            lines += [f"    {q}" for q in s["quote"]]
        if outcome == GapResult.DID_NOT_APPLY_AT_EVERY_BASE:
            lines.append(f"result: {outcome}: the patch does not apply at {len(result['does_not_apply_at'])} of "
                         f"{result['base_commits_checked']} task base commits, so no patch is written: "
                         + ", ".join(c[:10] for c in result["does_not_apply_at"]))
        else:
            lines.append(f"result: {outcome}: {result['patch_file']} ({', '.join(result['files'])} at "
                         f"{result['made_at_commit'][:10]}, sha256 {result['patch_sha256'][:12]}), applies at all "
                         f"{result['base_commits_checked']} task base commits; which gap each sentence came from is in "
                         f"{result['variant']}.gap.json beside it")
    return "\n".join(lines)
