"""At $0: for PR #461's helper in the paid run's head tree and image, the time the auditor itself spends (no model) and
the prompts it sends, on each path the proof could have taken. Stand-in replies only."""

import json
import time
from pathlib import Path

from blamingo_auditor import jobs, prove
from blamingo_auditor.split_runner import docker_transport

HEAD = Path("/var/tmp/lean-check-461/paid/head-tree")
IMAGE = Path("/var/tmp/lean-check-461/paid/work-judge-yld6e93f/image").read_text().strip()
RULE = ("A Retry-After that is not a whole number of seconds (an HTTP date, an empty value, a negative number) "
        "counts as absent.")
GOOD = ("def _retry_after_seconds (value : Option String) : Option Int :=\n  match value with\n  | none => none\n"
        "  | some text =>\n    let stripped := text.trimAscii.toString\n"
        "    if stripped.isEmpty || !(stripped.all Char.isDigit) then none else some (Int.ofNat stripped.toNat!)\n")
# What a model that knows Lean before the String rework of 2025 would write.
OLD_API = GOOD.replace("text.trimAscii.toString", "text.trim")
STATEMENT = ("theorem blamingo_rule (text : String)\n"
             "    (h : (text.trimAscii.toString.isEmpty || !(text.trimAscii.toString.all Char.isDigit)) = true) :\n"
             "    _retry_after_seconds (some text) = none")
WRONG_PROOF = "by\n  rfl"
PREDICATE = ("import re\n\n\ndef holds(arguments, answer):\n    value = arguments[0]\n"
             "    if value is None or re.fullmatch(r'[0-9]+', value.strip()):\n        return True\n"
             "    return answer == {'returned': None}\n")
PATHS = {
    "translation refused (old String API)": {"translate": [OLD_API], "predicate": [PREDICATE]},
    "statement refused": {"translate": [GOOD], "state": ["theorem blamingo_rule : True"], "predicate": [PREDICATE]},
    "no proof found in 3 attempts": {"translate": [GOOD], "state": [STATEMENT], "prove": [WRONG_PROOF] * 3,
                                     "predicate": [PREDICATE]},
}
function = prove.RepoFunction(HEAD, "blamingo_server.github", "_retry_after_seconds",
                              jobs.import_roots(["server/src", "connector/src", "auditor/src"]))
transport = docker_transport(IMAGE, "/usr/local/bin/python")
for name, replies in PATHS.items():
    prompts = []
    model_seconds = 0.0

    def model(prompt: str) -> str:
        prompts.append(prompt)
        step = prompt.split("\n", 1)[0].removeprefix(prove.PROMPT_STEP_PREFIX)
        return replies[step].pop(0)

    started = time.monotonic()
    attempt = prove.prove_rule(model, function, RULE, lean=prove.find_lean(), transport=transport)
    print(json.dumps({
        "path": name, "auditor_seconds": round(time.monotonic() - started, 1), "calls": len(prompts),
        "prompt_chars": sum(len(prompt) for prompt in prompts), "level": attempt.level,
        "translation": attempt.translation.state, "statement": attempt.statement.state, "search": attempt.search.state,
        "comparison": attempt.comparison.state, "property": attempt.property_check.state,
        "translation_detail": attempt.translation.detail[-600:] if name.startswith("translation") else "",
    }), flush=True)
