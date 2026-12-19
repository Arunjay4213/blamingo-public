"""The golden set's Lean part: PR #461's helper `_retry_after_seconds` through `prove.prove_rule`, with stand-in replies,
on each path the proof of experiments/lean-check-461-2026-12-08 can take. It calls no model.

The replies are that experiment's: the dry check's hand-written Lean, which Lean proves (run.py, PROOF_REPLIES), and
the three paths of proof_paths.py that give the paid run's records (a translation Lean refuses, a statement Lean
refuses, no proof found in 3 attempts), and since #548 a translation Lean refuses three times. A path whose stand-in
has no reply left for a call ends with `raised` ModelUnreachable, as `job-judge --replies` ends it. The model's own replies of the paid run were not kept by the judge, so they
cannot be replayed (experiments/lean-check-461-2026-12-08/README.md, "What the records cannot show").

The head tree is PR #461's head 5146df9, only the two files the proof reads (golden/inputs/lean461/head-tree).
The subject runs through `local_transport`, so the part needs Lean 4.36.0 and no docker image.

Run in the auditor's environment: `uv run --project auditor python -I golden/lean461.py OUT_FILE`.
Writes one JSON object, path name to the whole ProofAttempt, as dataclasses give it.
"""

import dataclasses
import enum
import json
import sys
from pathlib import Path

from blamingo_auditor import jobs, prove
from blamingo_auditor.model import ModelUnreachable
from blamingo_auditor.split_runner import local_transport

HEAD = Path(__file__).resolve().parent / "inputs" / "lean461" / "head-tree"
RULE = ("A Retry-After that is not a whole number of seconds (an HTTP date, an empty value, a negative number) "
        "counts as absent.")
GOOD = ("def _retry_after_seconds (value : Option String) : Option Int :=\n  match value with\n  | none => none\n"
        "  | some text =>\n    let stripped := text.trimAscii.toString\n"
        "    if stripped.isEmpty || !(stripped.all Char.isDigit) then none else some (Int.ofNat stripped.toNat!)\n")
OLD_API = GOOD.replace("text.trimAscii.toString", "text.trim")
STATEMENT = ("theorem blamingo_rule (text : String)\n"
             "    (h : (text.trimAscii.toString.isEmpty || !(text.trimAscii.toString.all Char.isDigit)) = true) :\n"
             "    _retry_after_seconds (some text) = none")
PROOF = "by\n  unfold _retry_after_seconds\n  simp only [h, ite_true]"
WRONG_PROOF = "by\n  rfl"
PREDICATE = ("import re\n\n\ndef holds(arguments, answer):\n    value = arguments[0]\n"
             "    if value is None or re.fullmatch(r'[0-9]+', value.strip()):\n        return True\n"
             "    return answer == {'returned': None}\n")
PATHS = {
    "proved": {"translate": [GOOD], "state": [STATEMENT], "prove": [PROOF], "predicate": [PREDICATE]},
    "translation refused": {"translate": [OLD_API], "predicate": [PREDICATE]},
    # Since #548 a refused translation is asked for twice more: a model that keeps the old String API each time.
    "translation refused 3 times": {"translate": [OLD_API] * 3, "predicate": [PREDICATE]},
    "statement refused": {"translate": [GOOD], "state": ["theorem blamingo_rule : True"], "predicate": [PREDICATE]},
    "no proof found in 3 attempts": {"translate": [GOOD], "state": [STATEMENT], "prove": [WRONG_PROOF] * 3,
                                     "predicate": [PREDICATE]},
}


def plain(value: object) -> object:
    if dataclasses.is_dataclass(value):
        return {field.name: plain(getattr(value, field.name)) for field in dataclasses.fields(value)}
    if isinstance(value, enum.Enum):
        return value.value
    if isinstance(value, dict):
        return {str(key): plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    if isinstance(value, Path):
        return str(value.relative_to(HEAD)) if value.is_relative_to(HEAD) else str(value)
    return value


def main() -> None:
    function = prove.RepoFunction(HEAD, "blamingo_server.github", "_retry_after_seconds",
                                  jobs.import_roots(["server/src"]))
    attempts = {}
    for name, given in PATHS.items():
        replies = {step: list(texts) for step, texts in given.items()}
        prompts = []

        def model(prompt: str) -> str:
            prompts.append(prompt)
            step = prompt.split("\n", 1)[0].removeprefix(prove.PROMPT_STEP_PREFIX)
            if not replies.get(step):
                raise ModelUnreachable(f"the stand-in has no reply left for the step {step}")
            return replies[step].pop(0)

        try:
            attempt = plain(prove.prove_rule(model, function, RULE, lean=prove.find_lean(),
                                             transport=local_transport()))
        except ModelUnreachable as error:
            # As job-judge --replies: a change that asks more than the recorded replies hold ends the proof here.
            attempt = {"raised": type(error).__name__, "detail": str(error)}
        attempts[name] = {"attempt": attempt, "prompts": prompts}
    Path(sys.argv[1]).write_text(json.dumps(attempts, indent=1, ensure_ascii=False, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
