"""The Lean check on PR #461 (plan.md): #437's ticket on this repo at PR #461's base, the agreed shape naming
blamingo_server.github._retry_after_seconds, and PR #461's head as the one attempt, through the vault's own scripts
with a local vault, --runner split and proofs on.

Usage: python3 run.py dry RUN_DIR
       python3 run.py paid RUN_DIR --foundry-file FILE
       python3 run.py judge-again RUN_DIR --first-run DIR (--foundry-file FILE | --stand-in)

dry costs $0: it checks the setup, runs prepare.sh, both build_image.sh steps and start.sh with stored replies, and
proves the head's helper with a hand-written Lean translation as the model's replies.
paid runs start, seal and judge with the real model, within a hard cap of $3.00 for the task.
judge-again runs only judge.sh once more on a copy of the first run's vault (the same seal, the same head) with the
vault's main built from this HEAD, so the auditor of PR #548 (#544), which records each Lean step; the first run's
folder is only read. Its hard cap is $1.00: the copy's cap_usd_per_task is set to what the task spent plus $1.00.
With --stand-in it costs $0: the proof steps answer from JUDGE_AGAIN_REPLIES, a translation Lean refuses then one it
takes. It refuses a task with no attempt left.
Each refuses a dirty setup before anything runs (plan.md, "A setup that is refused"). RUN_DIR must not exist; it
holds keys and the sealed suite and stays out of the repo. Writes RUN_DIR/summary.json, which holds neither;
judge-again also writes RUN_DIR/proof-records.json, the private record of the proofs (the model's texts and Lean's
output), readable by its owner only.
"""

import argparse
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import tomllib
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parents[1]
VAULT_REPO = SOURCE / "vault-repo"
AUDITOR = SOURCE / "auditor"
REPO = "Arunjay4213/blamingo"
BASE = "30dbf67a34b71d8306ae502b63c5459134bac639"
HEAD = "5146df9738a048738d9c7afd572d1bb012d0b16b"
FIX_COMMIT = "8ef2175"
# PR #548 (#544): each Lean step recorded, three translation tries, the Lean version in the prompts.
PROOF_STEPS_COMMIT = "efaad01"
TASK = "t20261208-461"
HARD_CAP_USD = Decimal("3.00")
JUDGE_AGAIN_CAP_USD = Decimal("1.00")
HELPER = "blamingo_server.github._retry_after_seconds"
SHAPE = [{"name": HELPER, "kind": "function", "signature": "(value: str | None) -> int | None", "change": "New"}]
TICKET = (HERE / "ticket.txt").read_text()
ABSENT_RULE = ("A Retry-After that is not a whole number of seconds (an HTTP date, an empty value, a negative number) "
               "counts as absent.")
REQUIREMENTS = [
    "When GitHub answers 429, or 403 with a Retry-After header, the server retries after the number of seconds "
    "Retry-After gives, but never waits more than 60 seconds.",
    ABSENT_RULE,
    "When there is no usable Retry-After, the server waits 1 second before its second try and 2 seconds before its "
    "third, as today.",
    "Other statuses keep today's behaviour.",
]
# The dry check's stand-ins for the model. The Lean texts were checked by hand with Lean 4.36.0 on 2026-12-08.
START_REPLIES = {
    "prepare": [{"outside_documents": [], "alternatives": [], "files": ["server/src/blamingo_server/github.py"]}],
    "requirements": [{"requirements": [{"sentence": sentence, "kind": "Requirement"} for sentence in REQUIREMENTS]}],
    "reading": [{"decisions": []}] * 3,
    "grouping": [{"groups": []}],
}
PROOF_REPLIES = {
    "translate": [
        "def _retry_after_seconds (value : Option String) : Option Int :=\n"
        "  match value with\n"
        "  | none => none\n"
        "  | some text =>\n"
        "    let stripped := text.trimAscii.toString\n"
        "    if stripped.isEmpty || !(stripped.all Char.isDigit) then none else some (Int.ofNat stripped.toNat!)\n"
    ],
    "state": [
        "theorem blamingo_rule (text : String)\n"
        "    (h : (text.trimAscii.toString.isEmpty || !(text.trimAscii.toString.all Char.isDigit)) = true) :\n"
        "    _retry_after_seconds (some text) = none"
    ],
    "prove": ["by\n  unfold _retry_after_seconds\n  simp only [h, ite_true]"],
    "predicate": [
        "import re\n\n\ndef holds(arguments, answer):\n    value = arguments[0]\n"
        "    if value is None or re.fullmatch(r'[0-9]+', value.strip()):\n        return True\n"
        "    return answer == {'returned': None}\n"
    ],
}
# judge-again --stand-in: first a translation with String.trim, which Lean 4.36.0 no longer has, then the one above, so
# the dry check shows the second try of #544 reaching Proved.
JUDGE_AGAIN_REPLIES = PROOF_REPLIES | {
    "translate": [PROOF_REPLIES["translate"][0].replace("text.trimAscii.toString", "text.trim"),
                  PROOF_REPLIES["translate"][0]],
}


class Refused(Exception):
    """The setup is not one this check may run on; nothing has run."""


def run(*argv: str, cwd: Path | None = None, stdin: str | None = None) -> str:
    done = subprocess.run(argv, cwd=cwd, input=stdin, capture_output=True, text=True)
    if done.returncode != 0:
        raise RuntimeError(f"{' '.join(argv[:4])} exited {done.returncode}: {done.stderr[-2000:]}")
    return done.stdout


def git(*arguments: str, cwd: Path = SOURCE) -> str:
    return run("git", "-c", "user.name=lean-check", "-c", "user.email=lean-check@example.com", *arguments, cwd=cwd)


def auditor_side(command: str, given: dict | None = None) -> dict:
    return json.loads(run("uv", "run", "--quiet", "--project", str(AUDITOR), "python", str(HERE / "auditor_side.py"),
                          command, stdin=json.dumps(given) if given is not None else None))


def target_settings(vault_main: Path) -> dict:
    return tomllib.loads((vault_main / "targets" / "Arunjay4213__blamingo.toml").read_text())


def refuse_a_dirty_setup(run_dir: Path, foundry_file: Path | None, commits: tuple[str, ...] = (FIX_COMMIT,)) -> None:
    if git("status", "--porcelain", "--untracked-files=all").strip():
        raise Refused(f"{SOURCE} has uncommitted or untracked files")
    for commit in commits:
        if subprocess.run(["git", "merge-base", "--is-ancestor", commit, "HEAD"], cwd=SOURCE).returncode != 0:
            raise Refused(f"HEAD does not hold the commit {commit}")
    if run_dir.exists():
        raise Refused(f"{run_dir} exists; each run gets a folder of its own")
    for program in ("docker", "uv", "git"):
        if shutil.which(program) is None:
            raise Refused(f"{program} is not on the PATH")
    if not any(Path(candidate).is_file() for candidate in
               (os.environ.get("BLAMINGO_LEAN", ""), shutil.which("lean") or "", str(Path.home() / ".elan/bin/lean"))):
        raise Refused("no Lean program is found")
    for commit in (BASE, HEAD):
        if subprocess.run(["git", "cat-file", "-e", f"{commit}^{{commit}}"], cwd=SOURCE).returncode != 0:
            raise Refused(f"the commit {commit} is not in {SOURCE}; git fetch origin pull/461/head")
    if "_retry_after_seconds" in git("show", f"{BASE}:server/src/blamingo_server/github.py"):
        raise Refused("the base already has _retry_after_seconds")
    if foundry_file is not None:
        if not foundry_file.is_file():
            raise Refused(f"{foundry_file} is not a file")
        if stat.S_IMODE(foundry_file.stat().st_mode) & 0o077:
            raise Refused(f"{foundry_file} can be read by others than its owner")


def set_up(run_dir: Path) -> dict:
    """The bare target holding base and head, the head's tree, the vault's main built from HEAD, the keys and the data
    folder. Refuses a cap other than HARD_CAP_USD and a head without the agreed shape."""
    run_dir.mkdir(parents=True)
    target = run_dir / "target.git"
    git("init", "-q", "--bare", str(target))
    git("push", "-q", str(target), f"{BASE}:refs/heads/base", f"{HEAD}:refs/heads/head")
    head_tree = run_dir / "head-tree"
    head_tree.mkdir()
    archive = subprocess.run(["git", "archive", HEAD], cwd=SOURCE, capture_output=True, check=True).stdout
    subprocess.run(["tar", "-x", "-C", str(head_tree)], input=archive, check=True)

    vault_main = run_dir / "main"
    run("bash", str(VAULT_REPO / "build.sh"), str(vault_main))
    cap = tomllib.loads((vault_main / "vault.toml").read_text(), parse_float=Decimal).get("cap_usd_per_task")
    if cap != HARD_CAP_USD:
        raise Refused(f"vault.toml's cap_usd_per_task is {cap}, not {HARD_CAP_USD}")
    target_file = vault_main / "targets" / "Arunjay4213__blamingo.toml"
    target_file.write_text("\n".join(f'url = "{target.as_uri()}"' if line.startswith("url = ") else line
                                     for line in target_file.read_text().splitlines()) + "\n")
    import_paths = target_settings(vault_main)["import_paths"]
    missing = auditor_side("shape", {"workspace": str(head_tree), "import_paths": import_paths, "shape": SHAPE})
    if missing["differences"]:
        raise Refused(f"the head does not have the agreed shape: {missing['differences']}")

    keys = auditor_side("keys")
    (vault_main / "keys").mkdir(exist_ok=True)
    (vault_main / "keys" / "vault.public.pem").write_text(keys["vault"][1])
    vault_data = run_dir / "data"
    vault_data.mkdir()
    state = {"vault_main": str(vault_main), "vault_data": str(vault_data), "head_tree": str(head_tree),
             "private": keys["vault"][0], "signing": keys["signing"][0]}
    state_file = run_dir / "state.json"
    state_file.write_text(json.dumps(state))
    state_file.chmod(0o600)
    return state


def script(state: dict, run_dir: Path, arguments: list[str], work: Path, secrets: dict, **variables: str):
    """A vault script as the workflow runs it, with no time limit of its own: the auditor runs under the vault's
    auditor_stop_seconds."""
    environment = {name: value for name, value in os.environ.items()
                   if name not in {"TARGET_DEPLOY_KEY", "FOUNDRY_ENV", "VAULT_PRIVATE_KEY", "SIGNING_KEY"}}
    environment.update(GIT_AUTHOR_NAME="lean-check", GIT_AUTHOR_EMAIL="lean-check@example.com",
                       GIT_COMMITTER_NAME="lean-check", GIT_COMMITTER_EMAIL="lean-check@example.com",
                       VAULT_MAIN=state["vault_main"], VAULT_DATA=state["vault_data"], WORK=str(work),
                       **variables, **secrets)
    return subprocess.run(["bash", str(Path(state["vault_main"]) / "scripts" / arguments[0]), *arguments[1:]],
                          env=environment, capture_output=True, text=True)


def step(state: dict, run_dir: Path, job: str, request: str, foundry_env: str, fixture: str, **variables: str):
    """prepare.sh, build_image.sh plan and build, then the job's script, in one WORK. Gives the open result and WORK."""
    common = {"TASK": TASK, "REQUEST": request, "REPLIES_FIXTURE": fixture, **variables}
    work = Path(tempfile.mkdtemp(dir=run_dir, prefix=f"work-{job}-"))
    for arguments in (["prepare.sh", job], ["build_image.sh", "plan", job], ["build_image.sh", "build", job]):
        done = script(state, run_dir, arguments, work, {}, **common)
        if done.returncode != 0:
            raise RuntimeError(f"{arguments} exited {done.returncode}: {done.stderr[-3000:]}")
    secrets = {"VAULT_PRIVATE_KEY": state["private"], "SIGNING_KEY": state["signing"]}
    if foundry_env:
        secrets["FOUNDRY_ENV"] = foundry_env
    done = script(state, run_dir, [f"{job}.sh"], work, secrets, **common)
    (run_dir / f"{job}.stderr.txt").write_text(done.stderr)
    result = json.loads((Path(state["vault_data"]) / "open" / TASK / f"{job}-{request}.json").read_text())
    print(f"{job}: exit {done.returncode}, state {result.get('state')}, spend_usd {result.get('spend_usd')}", flush=True)
    return result, work


def spent(state: dict) -> Decimal:
    """The task's spend so far, from every open result, as the vault's cap_left counts it."""
    total = Decimal(0)
    for path in (Path(state["vault_data"]) / "open" / TASK).glob("*-*.json"):
        if path.name == "request.json":
            continue
        result = json.loads(path.read_text())
        total += Decimal(str(max(result.get("spend_usd", 0), result.get("proofs_spend_usd", 0))))
    return total


def answers_for(started: dict) -> dict:
    """The Shape question answered Agree, every other question no_answer (plan.md, Inputs)."""
    answers = []
    for question in started["questions"]:
        if question["kind"] == "Shape":
            (agree,) = [choice["id"] for choice in question["choices"] if choice["text"] == "Agree"]
            answers.append({"question": question["id"], "choice": agree})
        else:
            answers.append({"question": question["id"], "no_answer": True})
    return {"answered_by": "lean-check-461 stand-in (Agree to the shape, no other answer)", "answers": answers}


def dry(run_dir: Path) -> dict:
    refuse_a_dirty_setup(run_dir, None)
    state = set_up(run_dir)
    fixture = Path(state["vault_main"]) / "fixtures" / "lean-check-461-dry.json"
    fixture.write_text(json.dumps({kind: [json.dumps(reply) for reply in replies]
                                   for kind, replies in START_REPLIES.items()}))
    started, work = step(state, run_dir, "start", "dry-start", "", fixture.name, REPO=REPO, BASE=BASE, TICKET=TICKET,
                         REQUESTED_BY="lean-check-461", SHAPE=json.dumps(SHAPE))
    shape_questions = [question for question in started.get("questions", []) if question["kind"] == "Shape"]
    settings = target_settings(Path(state["vault_main"]))
    proved = auditor_side("prove", {
        "workspace": state["head_tree"], "import_paths": settings["import_paths"],
        "image": (work / "image").read_text().strip(), "python": settings["python"],
        "environment": settings.get("environment", {}), "rule": ABSENT_RULE, "replies": PROOF_REPLIES,
    })
    passed = (started.get("state") == "ReadyForAnswers" and started.get("shape_state") == "Offered"
              and len(shape_questions) == 1 and "_retry_after_seconds" in shape_questions[0]["topic"]
              and proved["level"] == "Proved" and proved["strength"]["state"] == "SaysSomething")
    return {
        "mode": "dry", "auditor_commit": git("rev-parse", "HEAD").strip(), "base": BASE, "head": HEAD,
        "start": {key: started.get(key) for key in ("state", "shape_state", "shape_faults", "spend_usd")}
        | {"questions": [{"id": question["id"], "kind": question["kind"]} for question in started.get("questions", [])],
           "shape_question": shape_questions[0]["topic"] if shape_questions else None},
        "proof_of_the_head_helper": proved, "spend_usd": str(spent(state)), "passed": passed,
    }


def paid(run_dir: Path, foundry_file: Path) -> dict:
    refuse_a_dirty_setup(run_dir, foundry_file)
    state = set_up(run_dir)
    foundry_env = foundry_file.read_text()
    summary: dict = {"mode": "paid", "auditor_commit": git("rev-parse", "HEAD").strip(), "base": BASE, "head": HEAD,
                     "cap_usd": str(HARD_CAP_USD)}

    def within_cap(after: str) -> bool:
        summary["spend_usd"] = str(spent(state))
        if spent(state) >= HARD_CAP_USD:
            summary["stopped"] = f"the cap of ${HARD_CAP_USD} was reached after {after}"
            return False
        return True

    started, _ = step(state, run_dir, "start", "paid-start", foundry_env, "", REPO=REPO, BASE=BASE, TICKET=TICKET,
                      REQUESTED_BY="lean-check-461", SHAPE=json.dumps(SHAPE))
    summary["start"] = {key: started.get(key) for key in ("state", "shape_state", "shape_faults", "spend_usd")} | {
        "questions": [{"id": question["id"], "kind": question["kind"]} for question in started.get("questions", [])]}
    if started.get("state") != "ReadyForAnswers" or started.get("shape_state") != "Offered" or not within_cap("start"):
        summary.setdefault("stopped", "the start did not offer the shape")
        return summary
    answers = answers_for(started)
    summary["answers"] = answers
    sealed, _ = step(state, run_dir, "seal", "paid-seal", foundry_env, "", ANSWERS=json.dumps(answers))
    summary["seal"] = {key: sealed.get(key) for key in
                       ("state", "shape_state", "rules_state", "rules_to_prove", "behaviours", "spend_usd",
                        "fault_kinds")}
    if sealed.get("state") != "Sealed" or not within_cap("seal"):
        summary.setdefault("stopped", "the seal did not seal")
        return summary
    judged, _ = step(state, run_dir, "judge", "paid-judge", foundry_env, "", HEAD=HEAD, AGENT="claude-code",
                     MODEL="unknown")
    summary["judge"] = {key: judged.get(key) for key in
                        ("state", "verdict", "cause", "failed_behaviours", "edits_state", "edits_run",
                         "unnoticed_edits", "proofs_state", "proofs", "proofs_spend_usd", "spend_usd")}
    summary["certificate_proofs"] = (judged.get("certificate") or {}).get("proofs")
    within_cap("judge")
    on_helper = [proof for proof in judged.get("proofs", []) if proof.get("function") == HELPER]
    summary["answered_yes"] = (
        sealed.get("rules_state") == "Chosen"
        and any(rule["function"] == HELPER and rule.get("chosen_from") == "AgreedShape"
                for rule in sealed.get("rules_to_prove", []))
        and judged.get("state") == "Passed"
        and any(proof.get("function_state") == "Tried" and proof.get("level") == "Proved" for proof in on_helper)
    )
    return summary


def judge_again(run_dir: Path, first_run: Path, foundry_file: Path | None) -> dict:
    """judge.sh once more on a copy of the first run's vault, with the vault's main built from HEAD (module docstring).
    foundry_file None is the stand-in run at $0."""
    refuse_a_dirty_setup(run_dir, foundry_file, (FIX_COMMIT, PROOF_STEPS_COMMIT))
    first_state_file = first_run / "state.json"
    sealed = list((first_run / "data" / "open" / TASK).glob("seal-*.json"))
    if not first_state_file.is_file() or not (first_run / "target.git").is_dir() or not sealed:
        raise Refused(f"{first_run} is not a run of this check with a seal")
    if not any(json.loads(path.read_text()).get("state") == "Sealed" for path in sealed):
        raise Refused(f"{first_run} has no Sealed result")
    first = json.loads(first_state_file.read_text())
    first_main = Path(first["vault_main"])
    max_attempts = tomllib.loads((first_main / "vault.toml").read_text())["max_attempts"]
    used = auditor_side("attempts", {"vault": str(first_run / "data" / "vault"), "task": TASK,
                                     "private_key": first["private"]})["attempts_used"]
    if used >= max_attempts:
        raise Refused(f"the task has used {used} of its {max_attempts} attempts; none is left")
    if "_retry_after_seconds" in git("show", f"{BASE}:server/src/blamingo_server/github.py"):
        raise Refused("the base already has _retry_after_seconds")

    run_dir.mkdir(parents=True)
    shutil.copytree(first_run / "data", run_dir / "data", symlinks=True)
    shutil.copytree(first_run / "target.git", run_dir / "target.git", symlinks=True)
    head_tree = run_dir / "head-tree"
    head_tree.mkdir()
    archive = subprocess.run(["git", "archive", HEAD], cwd=SOURCE, capture_output=True, check=True).stdout
    subprocess.run(["tar", "-x", "-C", str(head_tree)], input=archive, check=True)
    vault_main = run_dir / "main"
    run("bash", str(VAULT_REPO / "build.sh"), str(vault_main))
    settings_text = (vault_main / "vault.toml").read_text()
    if tomllib.loads(settings_text, parse_float=Decimal).get("cap_usd_per_task") != HARD_CAP_USD:
        raise Refused(f"vault.toml's cap_usd_per_task is not {HARD_CAP_USD}")
    state = {"vault_main": str(vault_main), "vault_data": str(run_dir / "data"), "head_tree": str(head_tree),
             "private": first["private"], "signing": first["signing"]}
    spent_before = spent(state)
    task_cap = spent_before + JUDGE_AGAIN_CAP_USD
    if task_cap > HARD_CAP_USD:
        raise Refused(f"the task spent ${spent_before}, so ${JUDGE_AGAIN_CAP_USD} more would pass ${HARD_CAP_USD}")
    cap_lines = [line for line in settings_text.splitlines() if line.startswith("cap_usd_per_task")]
    if len(cap_lines) != 1:
        raise Refused("vault.toml does not name cap_usd_per_task once")
    (vault_main / "vault.toml").write_text(settings_text.replace(cap_lines[0], f"cap_usd_per_task = {task_cap}"))
    target_file = vault_main / "targets" / "Arunjay4213__blamingo.toml"
    target_file.write_text("\n".join(f'url = "{(run_dir / "target.git").as_uri()}"' if line.startswith("url = ")
                                     else line for line in target_file.read_text().splitlines()) + "\n")
    (vault_main / "keys").mkdir(exist_ok=True)
    shutil.copy(first_main / "keys" / "vault.public.pem", vault_main / "keys" / "vault.public.pem")
    missing = auditor_side("shape", {"workspace": str(head_tree),
                                     "import_paths": target_settings(vault_main)["import_paths"], "shape": SHAPE})
    if missing["differences"]:
        raise Refused(f"the head does not have the agreed shape: {missing['differences']}")
    state_file = run_dir / "state.json"
    state_file.write_text(json.dumps(state))
    state_file.chmod(0o600)

    fixture = ""
    if foundry_file is None:
        fixture_file = vault_main / "fixtures" / "lean-check-461-judge-again.json"
        fixture_file.write_text(json.dumps(JUDGE_AGAIN_REPLIES))
        fixture = fixture_file.name
    request = "stand-in-judge" if foundry_file is None else "again-judge"
    judged, _ = step(state, run_dir, "judge", request, foundry_file.read_text() if foundry_file else "", fixture,
                     HEAD=HEAD, AGENT="claude-code", MODEL="unknown")
    judge_spend = (spent(state) - spent_before).quantize(Decimal("0.000001"))
    records = auditor_side("proof-records", {"vault": str(Path(state["vault_data"]) / "vault"), "task": TASK,
                                             "private_key": state["private"]})
    records_file = run_dir / "proof-records.json"
    records_file.write_text(json.dumps(records, indent=1))
    records_file.chmod(0o600)
    summary = {
        "mode": "judge-again" + (" stand-in" if foundry_file is None else ""),
        "auditor_commit": git("rev-parse", "HEAD").strip(), "first_run": str(first_run), "head": HEAD,
        "attempts_used_before": used, "max_attempts": max_attempts,
        "cap_usd": str(JUDGE_AGAIN_CAP_USD), "spend_before_usd": str(spent_before), "judge_spend_usd": str(judge_spend),
        "judge": {key: judged.get(key) for key in
                  ("state", "verdict", "cause", "attempts_used", "attempts_left", "edits_state", "edits_run",
                   "proofs_state", "proofs", "proofs_spend_usd", "proofs_record", "spend_usd")},
        "certificate_proofs": (judged.get("certificate") or {}).get("proofs"),
        "over_the_cap": judge_spend > JUDGE_AGAIN_CAP_USD,
        "proof_records": {"state": records["state"], "attempts": [item["attempt"] for item in records["records"]]},
    }
    on_helper = [proof for proof in judged.get("proofs", []) if proof.get("function") == HELPER]
    summary["proved"] = any(proof.get("level") == "Proved" for proof in on_helper)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mode", choices=("dry", "paid", "judge-again"))
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("--foundry-file", type=Path)
    parser.add_argument("--first-run", type=Path)
    parser.add_argument("--stand-in", action="store_true")
    arguments = parser.parse_args()
    run_dir = arguments.run_dir.resolve()
    if arguments.mode == "judge-again":
        if arguments.first_run is None or (arguments.foundry_file is None) == (not arguments.stand_in):
            parser.error("judge-again takes --first-run and one of --foundry-file and --stand-in")
    elif arguments.first_run is not None or arguments.stand_in:
        parser.error("--first-run and --stand-in are for judge-again only")
    elif (arguments.mode == "paid") != (arguments.foundry_file is not None):
        parser.error("--foundry-file is given with paid, and only with paid")
    try:
        if arguments.mode == "dry":
            summary = dry(run_dir)
        elif arguments.mode == "paid":
            summary = paid(run_dir, arguments.foundry_file.resolve())
        else:
            foundry_file = arguments.foundry_file.resolve() if arguments.foundry_file else None
            summary = judge_again(run_dir, arguments.first_run.resolve(), foundry_file)
    except Refused as refused:
        print(f"refused: {refused}", file=sys.stderr)
        return 2
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=1))
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
