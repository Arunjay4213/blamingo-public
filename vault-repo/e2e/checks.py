"""The checks the end to end run makes as admin on what the coding agent's side saw."""

import argparse
import ast
import json
import sys
from dataclasses import dataclass
from enum import Enum
from pathlib import Path


class LeakState(Enum):
    Clean = "Clean"
    Leaked = "Leaked"


@dataclass(frozen=True)
class LeakReport:
    state: LeakState
    found: tuple[str, ...]


MIN_LINE_CHARS = 8
CIPHERTEXT_CHARS = 64


def _docstring_lines(tree: ast.Module) -> set[int]:
    lines: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) \
                and ast.get_docstring(node) is not None:
            lines.update(range(node.body[0].lineno, node.body[0].end_lineno + 1))
    return lines


def _searched(test_source: str, ciphertext: str) -> list[str]:
    tree = ast.parse(test_source)
    in_docstrings = _docstring_lines(tree)
    texts = [line.strip() for number, line in enumerate(test_source.splitlines(), 1)
             if number not in in_docstrings and len(line.strip()) >= MIN_LINE_CHARS]
    texts += [node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)]
    texts.append(ciphertext[:CIPHERTEXT_CHARS])
    unique: list[str] = []
    for text in texts:
        if text and text not in unique:
            unique.append(text)
    return unique


def transcript_leaks(transcript: str, test_source: str, ciphertext: str) -> LeakReport:
    """Look in the client's transcript for what of the sealed tests it must never hold.

    Searched for: each line of `test_source` outside a docstring that is at least 8 characters long once stripped,
    the name of each function `test_source` defines, and the first 64 characters of `ciphertext`.
    A docstring's lines are not searched for, since a behaviour sentence is shown on purpose.
    Each text is looked for as it is and as it reads inside a JSON string once or twice, since the transcript is
    JSON lines whose replies hold JSON text.
    The report is Clean with nothing found, or Leaked with each text found once, in the order searched.
    """
    found = tuple(text for text in _searched(test_source, ciphertext)
                  if any(form in transcript for form in _escaped_forms(text)))
    return LeakReport(LeakState.Leaked if found else LeakState.Clean, found)


def _escaped_forms(text: str) -> tuple[str, ...]:
    # A tool's reply is JSON text inside a JSON line, so a text can be escaped twice.
    once = json.dumps(text)[1:-1]
    return text, once, json.dumps(once)[1:-1]


def main(argv: list[str] | None = None) -> int:
    """`checks.py --transcript FILE --tests FILE --ciphertext FILE`: prints the leak report's state and how many
    texts were found as one JSON line, never the texts, since the output is committed.

    Exit 0 for Clean, 1 for Leaked.
    """
    parser = argparse.ArgumentParser(prog="checks.py")
    parser.add_argument("--transcript", type=Path, required=True)
    parser.add_argument("--tests", type=Path, required=True)
    parser.add_argument("--ciphertext", type=Path, required=True)
    arguments = parser.parse_args(argv)
    report = transcript_leaks(arguments.transcript.read_text(), arguments.tests.read_text(),
                              arguments.ciphertext.read_text().strip())
    print(json.dumps({"state": report.state.value, "found": len(report.found)}))
    return 0 if report.state is LeakState.Clean else 1


if __name__ == "__main__":
    sys.exit(main())
