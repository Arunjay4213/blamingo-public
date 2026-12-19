"""Seal into a copy of #451's run 2 vault a suite like its own, as build 5's live seal had it: no agreed shape
(live: shape_state NotProposed) and no rule to prove, with the test file calling the private name PR #461 gives the
helper (`_retry_after_seconds`). No model call. The record is put as Sealed with 0 attempts, as job-seal leaves it.

Usage: uv run --project AUDITOR python reseal.py DATA_DIR STATE_JSON
"""

import dataclasses
import json
import sys
from pathlib import Path

from blamingo_auditor import jobs, sealedvault

data, state = Path(sys.argv[1]), json.loads(Path(sys.argv[2]).read_text())
vault, task = data / "vault", "t20261203-1"
private = state["private"]
record = jobs._taken(vault, task, private)
suite = sealedvault.open(vault, record.suite_sha256, private)
files = {path: source.replace("github.retry_after_seconds", "github._retry_after_seconds")
         for path, source in suite.files.items()}
suite = dataclasses.replace(suite, files=files, agreed_shape=(), rules_to_prove=())
outcome = sealedvault.seal(vault, suite, sealedvault.public_key_of(private), "2026-12-08T02:00:00Z")
jobs._put_sealed(vault, task, jobs.SealedTask(outcome.entry.suite_sha256, record.answered_by, 0), private)
print(outcome.state, outcome.entry.suite_sha256, "tests files:", list(files))
