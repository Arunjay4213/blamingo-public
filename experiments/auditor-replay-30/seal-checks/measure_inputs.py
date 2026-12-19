"""Issue #431: would a script check at the seal catch a test whose input text is in neither the ticket, an answer, nor
the base code's own files? Read-only over the replay's recorded suites; no model call, no code run.

Usage: measure_inputs.py EXPERIMENT_DIR TREES_DIR
"""

import ast
import json
import sys
from pathlib import Path

from blamingo_auditor import cases, testwriter
from blamingo_auditor.questions import Decision
from blamingo_auditor.suitechecks import (
    Role, _docstring_ids, _expected_texts, _scopes_of, _texts_within, read_claim,
)

experiment, trees_dir = Path(sys.argv[1]), Path(sys.argv[2])
read = cases.read_cases([experiment / "out" / "starts" / "rest-20261203T170632Z-wTo7" / "cases.json"])
tickets = {case.task_id: case.ticket for case in read.cases}

# Strip what a config or command line puts around a value, so a token is the value itself.
EDGES = "\"'`,;:()[]<>=|"
MIN_TOKEN = 4
TEXT_SUFFIXES = {".py", ".toml", ".ini", ".cfg", ".txt", ".rst", ".md", ".json", ".yaml", ".yml", ".in"}


def answers_now(suite: dict) -> list[tuple[str, Decision]]:
    decisions = [(a["name"], Decision(a["name"], a["text"])) for a in suite["answers"] if a["basis"] == "Stated"]
    settled = []
    for record in suite["questions"]:
        if record["asked"] != "Settled":
            continue
        if record["said"] == "SomethingElse":
            settled.append(testwriter.SettledOtherwise(record["topic"], record["quote"]))
        else:
            settled.append(testwriter.SettledInTheirWords(record["topic"], record["quote"]))
    named = testwriter.writer_answers([], settled)
    return decisions + [(answer.name, answer.decision) for answer in named]


def squeezed(text: str) -> str:
    return " ".join(text.split()).lower()


def tokens(text: str) -> list[str]:
    found = []
    for raw in text.split():
        token = raw.strip(EDGES)
        if len(token) >= MIN_TOKEN:
            found.append(token.lower())
    return found


base_cache: dict[str, str] = {}


def base_text(task: str) -> str:
    if task not in base_cache:
        root = trees_dir / task / "base"
        parts = []
        for path in sorted(root.rglob("*")):
            if ".git" in path.parts or not path.is_file() or path.suffix not in TEXT_SUFFIXES:
                continue
            try:
                parts.append(path.read_text(errors="ignore"))
            except OSError:
                continue
        base_cache[task] = squeezed("\n".join(parts))
    return base_cache[task]


def input_texts(files: dict[str, str]) -> dict[str, list[str]]:
    """Per test of new behaviour: the string literals and f-string parts it uses, through names bound once, outside
    every place that expects or forbids a text: what the test gives the code."""
    by_test = {}
    for path in sorted(files):
        tree = ast.parse(files[path])
        docstrings = _docstring_ids(tree)
        new_behaviour = {}
        for names, function in testwriter.collected_tests(tree):
            if read_claim(ast.get_docstring(function, clean=True) or "").role is Role.NewBehaviour:
                new_behaviour[id(function)] = "::".join((path, *names))
        _, functions = _scopes_of(tree)
        for scoped in functions:
            if id(scoped.function) not in new_behaviour:
                continue
            placed: set[int] = set()
            _expected_texts(scoped.function, scoped.inner, tree, placed)
            by_test[new_behaviour[id(scoped.function)]] = [
                text for text in _texts_within(scoped.function.body, scoped.inner, docstrings, set(), placed)
                if text.strip()
            ]
    return by_test


VARIANTS = {
    "A_tokens_ticket_answers_base": ("token", True, False),
    "B_whole_ticket_answers_base": ("whole", True, False),
    "C_tokens_ticket_named_answer": ("token", False, True),
    "D_tokens_ticket_answers": ("token", False, False),
    "E_repo_tokens_ticket_named_answer": ("repo-token", False, True),
}


def unsaid(texts: list[str], unit: str, allowed: str) -> list[str]:
    missing = []
    for text in texts:
        if unit == "whole":
            if len(text.strip()) >= MIN_TOKEN and squeezed(text) not in allowed:
                missing.append(squeezed(text))
        else:
            missing.extend(token for token in tokens(text) if token not in allowed)
    return sorted(set(missing))


rows = []
for out in (experiment / "out", experiment / "check-417" / "out"):
    for folder in sorted(path for path in out.iterdir() if (path / "case.json").exists()):
        record = json.loads((folder / "case.json").read_text())
        suite = record["suite"]
        if not suite or not suite.get("files"):
            continue
        task = record["task_id"]
        named_answers = answers_now(suite)
        answers = [decision for _, decision in named_answers]
        by_name = dict(named_answers)
        named_of = {test["test"]: test["answer"] for test in record["tests"]}
        ticket = tickets[task]
        everything = squeezed(testwriter.allowed_text(ticket, answers))
        for test_id, texts in input_texts(suite["files"]).items():
            for variant, (unit, with_base, only_named) in VARIANTS.items():
                if only_named:
                    named = by_name.get(named_of.get(test_id, ""))
                    allowed = squeezed(testwriter.allowed_text(ticket, [named] if named else []))
                else:
                    allowed = everything
                if with_base:
                    allowed = allowed + "\n" + base_text(task)
                if unit == "repo-token":
                    # Only the repo's own words: a token the base code holds and the ticket and the named answer do not.
                    missing = [token for token in unsaid(texts, "token", allowed) if token in base_text(task)]
                else:
                    missing = unsaid(texts, unit, allowed)
                rows.append({
                    "run": out.parent.name if out.parent.name == "check-417" else "replay-30", "task": task,
                    "ending": suite["ending"], "variant": variant, "test": test_id.split("::")[-1],
                    "named": named_of.get(test_id, ""), "refused": bool(missing), "unsaid": missing[:8],
                })

for row in rows:
    print(json.dumps(row, ensure_ascii=False))
