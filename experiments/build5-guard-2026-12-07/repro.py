"""Reproduction of issue #451: start.sh then seal.sh of the vault, as vault-repo/tests/test_this_repo.py runs them,
on this repo at the base of task t20261207-8 (cbdc33a), with ticket #437's text as the live start got it, the shape
the live start got, the answer Agree, keys made here, and the real model through the Foundry file.

Usage: python3 repro.py SOURCE_CLONE RUN_DIR start|seal|both
SOURCE_CLONE is the clone whose vault-repo/build.sh (and so whose auditor at HEAD) builds the vault's main.
Each phase writes RUN_DIR/<job>.result.json and RUN_DIR/<job>.stderr.txt, and seal writes RUN_DIR/seal.observed.json.
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

SOURCE = Path(sys.argv[1]).resolve()
RUN = Path(sys.argv[2]).resolve()
PHASE = sys.argv[3]
sys.path.insert(0, str(SOURCE / "vault-repo"))
from tests.test_scripts import AUDITOR, FOLDER, TASK, git, open_result, run_script  # noqa: E402

REPO = "Arunjay4213/blamingo"
BASE = "cbdc33a4d9936e813d8859b384696adf642fec9b"
FOUNDRY_FILE = Path.home() / ".config" / "blamingo" / "foundry.env"
OBSERVE = Path(__file__).resolve().parent / "observe"
TICKET = (Path(__file__).resolve().parent / "ticket.txt").read_text()
SHAPE = ('[{"name": "blamingo_server.github.retry_after_seconds", "kind": "function", '
         '"signature": "(value: str | None) -> int | None", "change": "New"}]')
ANSWERS = json.loads(os.environ["ANSWERS_JSON"]) if "ANSWERS_JSON" in os.environ else \
    {"answers": [{"question": "q1", "choice": "q1c1"}], "answered_by": "Arunjay"}


def setup() -> dict:
    RUN.mkdir(parents=True, exist_ok=True)
    state_file = RUN / "state.json"
    if state_file.exists():
        return json.loads(state_file.read_text())
    target = RUN / "target"
    git(RUN, "clone", "-q", str(SOURCE), str(target))
    git(target, "checkout", "-q", BASE)
    vault_main = RUN / "main"
    built = subprocess.run(["bash", str(FOLDER / "build.sh"), str(vault_main)], capture_output=True, text=True)
    assert built.returncode == 0, built.stderr
    target_file = vault_main / "targets" / "Arunjay4213__blamingo.toml"
    lines = target_file.read_text().splitlines()
    target_file.write_text("\n".join(f'url = "{target.as_uri()}"' if line.startswith("url = ") else line
                                     for line in lines) + "\n")
    keys = json.loads(subprocess.run(
        ["uv", "run", "--quiet", "--project", str(AUDITOR), "python", "-c",
         "import json\nfrom blamingo_auditor import certificate, sealedvault\n"
         "print(json.dumps({'vault': sealedvault.new_keys(), 'signing': certificate.generate_keys()}))"],
        capture_output=True, text=True, check=True,
    ).stdout)
    (vault_main / "keys").mkdir(exist_ok=True)
    (vault_main / "keys" / "vault.public.pem").write_text(keys["vault"][1])
    vault_data = RUN / "data"
    vault_data.mkdir()
    state = {"vault_main": str(vault_main), "vault_data": str(vault_data), "private": keys["vault"][0],
             "signing": keys["signing"][0]}
    state_file.write_text(json.dumps(state))
    state_file.chmod(0o600)
    return state


def step(state: dict, job: str, request: str, **variables: str) -> dict:
    vault_main, vault_data = Path(state["vault_main"]), Path(state["vault_data"])
    common = {"TASK": TASK, "REQUEST": request, "REPLIES_FIXTURE": "", **variables}
    work = Path(tempfile.mkdtemp(dir=RUN, prefix=f"work-{job}-"))
    for arguments in (["prepare.sh", job], ["build_image.sh", "plan", job], ["build_image.sh", "build", job]):
        done = run_script(vault_main, vault_data, RUN, arguments, work=work, **common)
        assert done.returncode == 0, f"{arguments}: {done.stderr}"
    secrets = {"VAULT_PRIVATE_KEY": state["private"], "SIGNING_KEY": state["signing"],
               "FOUNDRY_ENV": FOUNDRY_FILE.read_text(),
               "PYTHONPATH": str(OBSERVE), "OBSERVE_OUT": str(RUN / f"{job}.observed.json")}
    done = run_script(vault_main, vault_data, RUN, [f"{job}.sh"], work=work, **common, **secrets)
    (RUN / f"{job}.stderr.txt").write_text(done.stderr)
    result = open_result(vault_data, job, request)
    (RUN / f"{job}.result.json").write_text(json.dumps(result, indent=1))
    print(job, "exit", done.returncode, json.dumps(result)[:3000], flush=True)
    return result


state = setup()
if PHASE in ("start", "both"):
    step(state, "start", "aa7448831001a544", REPO=REPO, BASE=BASE, TICKET=TICKET, REQUESTED_BY="Arunjay", SHAPE=SHAPE)
if PHASE in ("seal", "both"):
    step(state, "seal", os.environ.get("SEAL_REQUEST", "2151b172fc466a68"), ANSWERS=json.dumps(ANSWERS))
