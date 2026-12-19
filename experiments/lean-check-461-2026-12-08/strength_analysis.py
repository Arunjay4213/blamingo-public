"""At $0, why the strength check of the paid judge-again measured nothing: the alterations of the model's translation
of R2, by the definition each edits and whether the statement reaches it, and the strength measured again, unchanged
and with the edits the statement reaches left out before the limit is applied. No model is asked.

Usage (from auditor/): uv run python ../experiments/lean-check-461-2026-12-08/strength_analysis.py RUN_DIR
RUN_DIR is the judge-again run folder; its proof-records.json is read and nothing of it is printed but the counts.
"""

import json
import sys
from collections import Counter
from pathlib import Path

from blamingo_auditor import jobs, prove
from blamingo_auditor.inputs import constants_of, generate
from blamingo_auditor.split_runner import docker_transport

RUN = Path(sys.argv[1])
(last,) = [item for item in json.loads((RUN / "proof-records.json").read_text())["records"]][-1:]
proof = last["record"]["proofs"][0]
translation_text = proof["translation"]["tries"][-1]["text"]
statement_text = proof["statement"]["tries"][-1]["text"]
work = next(RUN.glob("work-judge-*"))
image = (work / "image").read_text().strip()
function = prove.RepoFunction(RUN / "head-tree", "blamingo_server.github", "_retry_after_seconds",
                              jobs.import_roots(["server/src", "connector/src", "auditor/src"]))
lean = prove.find_lean()
transport = docker_transport(image, "/usr/local/bin/python")

source = prove.read_function(function).source
inputs = generate(prove.signature_of(source).parameters, constants_of(source), prove.DEFAULT_INPUT_COUNT, 0)
translation = prove.Translation(prove.TranslationState.Translated, translation_text, "", "_retry_after_seconds")
statement = prove.Statement(prove.StatementState.Accepted, statement_text, "")
search = prove.ProofSearch(prove.SearchState.Found, proof["lean_file"], 1, ())

alterations = prove._alterations(translation_text, "_retry_after_seconds", statement_text)
definitions = prove._definitions(translation_text, prove._hidden_spans(translation_text))


def edited_definition(altered: str) -> str:
    first = next(index for index, (a, b) in enumerate(zip(translation_text, altered)) if a != b)
    return next(name for name, (start, end) in definitions.items() if start <= first < end)


by_definition = Counter((edited_definition(item.source), str(item.reach)) for item in alterations)
print(json.dumps({"alterations": len(alterations), "first_40_reach": Counter(str(item.reach) for item in alterations[:40]),
                  "by_definition_and_reach": {f"{name} {reach}": count for (name, reach), count in by_definition.items()}},
                 default=dict), flush=True)

measured = prove.measure_strength(translation, statement, search, function, inputs, transport, lean)
print(json.dumps({"as_the_judge": {"state": measured.state, "refused": measured.refused, "counted": measured.counted,
                                   "dropped": measured.dropped, "not_tried": measured.not_tried}}), flush=True)

# The proposed fix: an edit the statement reaches is dropped without Lean, so it does not use the limit.
original = prove._alterations
prove._alterations = lambda *given: [item for item in original(*given) if item.reach is prove._EditReach.FunctionOnly]
fixed = prove.measure_strength(translation, statement, search, function, inputs, transport, lean)
print(json.dumps({"reached_edits_outside_the_limit": {"state": fixed.state, "refused": fixed.refused,
                                                      "counted": fixed.counted, "dropped": fixed.dropped,
                                                      "not_tried": fixed.not_tried}}), flush=True)
