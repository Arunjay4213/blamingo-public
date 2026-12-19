"""A dry run of `pilot3.py` on a made-up repo with made-up replies and no paid call.

Run from `auditor/` before any paid run: `uv run python ../experiments/auditor-first-calls-2026-11/dry_run3.py`.
The writer's first reply is refused by its own checks (a requirement no test names), its second by the checks at the
seal is not; the run ends with the outcomes on both trees and the deliberate edits.
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import pilot3  # noqa: E402

from blamingo_auditor.model import Spend  # noqa: E402
from blamingo_auditor.runner import LocalRunner  # noqa: E402
from blamingo_auditor.testwriter import listed_files_call  # noqa: E402

BASE = "def balance():\n    return 0\n"
GOLD = BASE + "\ndef transfer(amount):\n    if amount < 0:\n        raise ValueError('negative amount')\n    audit = amount\n    return amount\n"
TICKET = ("Transfers are missing.\nAdd transfer(amount) to bank.py, which returns the amount moved.\n"
          "A negative amount is refused with ValueError.\nThe message could be e.g. 'negative amount'.\nThe balance stays as it is.")


def test_source(name: str, sentence: str, check: str, body: str, guard: bool = False) -> str:
    marked = "\n    Guards existing behaviour." if guard else ""
    return f'\n\ndef {name}():\n    """{sentence}\n\n    {check}{marked}\n    """\n    import bank\n\n{body}\n'


def main() -> None:
    with tempfile.TemporaryDirectory() as scratch:
        scratch = Path(scratch)
        repo = scratch / "repo"
        repo.mkdir()
        (repo / "bank.py").write_text(BASE)
        for command in (["git", "init", "-q"], ["git", "add", "."],
                        ["git", "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-qm", "base"]):
            subprocess.run(command, cwd=repo, check=True)
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip()
        trees = scratch / "trees"
        for tree, text in (("base", BASE), ("gold", GOLD)):
            (trees / "t-1" / tree).mkdir(parents=True)
            (trees / "t-1" / tree / "bank.py").write_text(text)
        case = {"task_id": "t-1", "repo": "made/up", "base_commit": head, "gold_workspace": {"mirror": str(repo / ".git")},
                "human_text": {"items": [{"kind": "Issue", "author": "a", "text": TICKET},
                                         {"kind": "PullRequest", "author": "b", "text": "The wording of the message is free."}]}}
        negative = test_source("test_negative", "A negative amount raises ValueError.", "Checks the answer on: R2",
                               "    with pytest.raises(ValueError):\n        bank.transfer(-1)")
        full = ("import pytest\n"
                + test_source("test_returns_amount", "A transfer returns the amount moved.", "Checks the answer on: R1", "    assert bank.transfer(5) == 5")
                + negative
                + test_source("test_balance", "The balance is unchanged.", "Checks the answer on: R3", "    assert bank.balance() == 0", guard=True)
                + test_source("test_message_free", "A negative amount gives some message.", "Checks the answer on: Q1",
                              "    with pytest.raises(ValueError) as e:\n        bank.transfer(-1)\n    assert str(e.value)"))
        replies = iter([json.dumps({"files": [{"path": "tests/test_bank.py", "source": full.replace(negative, "")}]}),
                        json.dumps({"files": [{"path": "tests/test_bank.py", "source": full}]})])
        prompts = []

        def writer(prompt: str) -> str:
            prompts.append(prompt)
            return next(replies)

        asks = {
            "prepare": lambda prompt: json.dumps({"outside_documents": [], "alternatives": [], "files": ["bank.py"]}),
            "requirements": lambda prompt: json.dumps({"requirements": [
                {"sentence": "Add transfer(amount) to bank.py, which returns the amount moved.", "kind": "Requirement"},
                {"sentence": "A negative amount is refused with ValueError.", "kind": "Requirement"},
                {"sentence": "The message could be e.g. 'negative amount'.", "kind": "Example"},
                {"sentence": "The balance stays as it is.", "kind": "Requirement"}]}),
            "reading": lambda prompt: json.dumps({"decisions": [{"topic": "zero amount", "choice": "allowed"}]}),
            "grouping": lambda prompt: json.dumps({"groups": [{"positions": [{"decisions": ["d1", "d2", "d3"]}]}]}),
            "stand-in": lambda prompt: json.dumps({"answers": [{"question": "q1", "choice": "q1c2", "quote": "The wording of the message is free.", "answer": ""}]}),
            "writing": listed_files_call(writer),
        }
        result = pilot3.run_task(case, asks, Spend(), trees, scratch / "out" / "t-1", lambda case: LocalRunner(), 3)
        print("requirements:", [(item.get("name"), str(item["kind"])) for item in result["requirements"]["listed"]])
        print("questions:", [(str(entry["kind"]), str(entry["asked"]), entry.get("name")) for entry in result["questions"]])
        print("attempts:", [(attempt["attempt"], str(attempt["state"]), attempt.get("checks", {}).get("held")) for attempt in result["tests"]["attempts"]])
        print("seal:", result["seal"], "| the rewrite was told why:", len(prompts) > 1 and "AnswerNotNamed" in prompts[1])
        print("tests:", [(test["topic"], str(test["role"]), test["base"], test["gold"]) for test in result["tests"].get("tests", [])])
        print("edits:", [(str(edit["state"]), str(edit["kind"]), edit["first_line"]) for edit in result.get("edits", {}).get("edits", [])])


if __name__ == "__main__":
    main()
