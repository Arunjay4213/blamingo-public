"""Reproduction of issue #467: the judge of build 5 (task t20261207-9, PR #461, head 5146df9) on a Linux VM, with the
vault's own prepare.sh, build_image.sh and judge.sh as vault-repo/tests/test_this_repo.py runs them, --runner split,
the image of this repo's three lock files, the live base 30dbf67, and the suite #451's reproduction sealed (run 2,
no rule to prove, so no model call). FOUNDRY_ENV is a stand-in that is never read: with no rule to prove the judge
reads no key file.

Usage: python3 judge_repro.py SOURCE_CLONE RUN_DIR
SOURCE_CLONE is the clone whose vault-repo/build.sh (and so whose auditor at HEAD) builds the vault's main.
Writes RUN_DIR/timings.jsonl (one line per step and per phase of the auditor), RUN_DIR/judge.result.json and
RUN_DIR/judge.stderr.txt.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SOURCE = Path(sys.argv[1]).resolve()
RUN = Path(sys.argv[2]).resolve()
sys.path.insert(0, str(SOURCE / "vault-repo"))
from tests.test_scripts import FOLDER, TASK, open_result, run_script  # noqa: E402

SCRATCH = Path(__file__).resolve().parent
SEALED = Path.home() / "blamingo-451-scratch/run2"
TARGET = SCRATCH / "repro" / "target.git"
BASE = "30dbf67a34b71d8306ae502b63c5459134bac639"
HEAD = "5146df9738a048738d9c7afd572d1bb012d0b16b"
REQUEST = "cdd770d2cd6f649c"
TIMINGS = RUN / "timings.jsonl"


def note(**fields):
    with TIMINGS.open("a") as handle:
        handle.write(json.dumps(fields) + "\n")
    print(json.dumps(fields), flush=True)


RUN.mkdir(parents=True)
vault_main, vault_data = RUN / "main", RUN / "data"
built = subprocess.run(["bash", str(FOLDER / "build.sh"), str(vault_main)], capture_output=True, text=True)
assert built.returncode == 0, built.stderr
target_file = vault_main / "targets" / "Arunjay4213__blamingo.toml"
target_file.write_text("\n".join(f'url = "{TARGET.as_uri()}"' if line.startswith("url = ") else line
                                 for line in target_file.read_text().splitlines()) + "\n")
(vault_main / "keys").mkdir(exist_ok=True)
shutil.copy(SEALED / "main" / "keys" / "vault.public.pem", vault_main / "keys" / "vault.public.pem")
shutil.copytree(SCRATCH / "sealed-data", vault_data)
request_file = vault_data / "open" / TASK / "request.json"
request = json.loads(request_file.read_text())
request["base"] = BASE
request_file.write_text(json.dumps(request))
keys = json.loads((SEALED / "state.json").read_text())

common = {"TASK": TASK, "REQUEST": REQUEST, "HEAD": HEAD, "REPLIES_FIXTURE": ""}
work = Path(tempfile.mkdtemp(dir=RUN, prefix="work-judge-"))
for arguments in (["prepare.sh", "judge"], ["build_image.sh", "plan", "judge"], ["build_image.sh", "build", "judge"]):
    started = time.monotonic()
    done = run_script(vault_main, vault_data, RUN, arguments, work=work, **common)
    note(step=" ".join(arguments), seconds=round(time.monotonic() - started, 2), exit=done.returncode)
    assert done.returncode == 0, f"{arguments}: {done.stderr}"

secrets = {"VAULT_PRIVATE_KEY": keys["private"], "SIGNING_KEY": keys["signing"], "FOUNDRY_ENV": "never-read",
           "AGENT": "claude-code", "MODEL": "unknown",
           "PYTHONPATH": str(SCRATCH / "observe"), "TIMINGS_OUT": str(TIMINGS)}
started = time.monotonic()
environment = {name: value for name, value in os.environ.items()
               if name not in {"TARGET_DEPLOY_KEY", "FOUNDRY_ENV", "VAULT_PRIVATE_KEY", "SIGNING_KEY"}}
environment.update(VAULT_MAIN=str(vault_main), VAULT_DATA=str(vault_data), WORK=str(work), **common, **secrets)
# No time limit here, unlike run_script's 1800 seconds: the point is to see how long the judge takes.
with (RUN / "judge.stderr.txt").open("w") as stderr:
    done = subprocess.run(["bash", str(vault_main / "scripts" / "judge.sh")], env=environment, stdout=subprocess.PIPE,
                          stderr=stderr, text=True)
note(step="judge.sh", seconds=round(time.monotonic() - started, 2), exit=done.returncode)
result = open_result(vault_data, "judge", REQUEST)
(RUN / "judge.result.json").write_text(json.dumps(result, indent=1))
print("judge exit", done.returncode, json.dumps({key: result.get(key) for key in
      ("state", "verdict", "edits_state", "edits_run", "proofs_state", "spend_usd")}), flush=True)
