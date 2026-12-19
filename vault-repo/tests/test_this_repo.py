"""The vault's scripts judge a change to this repo's own server/ under the split runner (issue #438): the image is
built from the base commit's own lock files, and a sealed suite of prepared replies about a pure function of
server/src/blamingo_server/sealedcheck.py ends Failed for a broken change and Passed for a good one, never CouldNotRun.
It needs docker, uv and the network, to build the image; no model call. Nothing here is a result."""

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_scripts import AUDITOR, FOLDER, TASK, git, open_result, run_script

REPO = "Arunjay4213/blamingo"
# sealedcheck imports blamingo_auditor from auditor/src, which imports cryptography, so the subject needs two import
# paths and a third-party package of the lock files.
MODULE = "server/src/blamingo_server/sealedcheck.py"
R1 = ("Add is_linked(description) to server/src/blamingo_server/sealedcheck.py, which tells whether "
      "pull_request_link(description) finds a Blamingo-Task line.")
R2 = "The existing pull_request_link(description) stays as it is."
TICKET = f"The server needs a short test for a linked pull request.\n{R1}\n{R2}\n"
GOOD = "\n\ndef is_linked(description: str) -> bool:\n    return pull_request_link(description).state is LinkState.LINKED\n"
BAD = "\n\ndef is_linked(description: str) -> bool:\n    return bool(description)\n"
SUITE = '''\
from blamingo_server import sealedcheck


def test_is_linked_only_with_a_task_line():
    """is_linked is true only for a description with a Blamingo-Task line.

    Checks the answer on: R1
    """
    assert sealedcheck.is_linked("Fixes it.\\nBlamingo-Task: t20261207-1\\n") is True
    assert sealedcheck.is_linked("Fixes it.") is False


def test_pull_request_link_unchanged():
    """A description with no Blamingo-Task line is still not linked.

    Checks the answer on: R2
    Guards existing behaviour.
    """
    assert sealedcheck.pull_request_link("Fixes it.").state == sealedcheck.LinkState.NOT_LINKED
'''
REPLIES = {
    "prepare": [json.dumps({"outside_documents": [], "alternatives": [], "files": [MODULE]})],
    "requirements": [json.dumps({"requirements": [{"sentence": R1, "kind": "Requirement"},
                                                  {"sentence": R2, "kind": "Requirement"}]})],
    "reading": [json.dumps({"decisions": [{"topic": "empty data", "choice": choice}]})
                for choice in ("allowed", "refused", "allowed")],
    "grouping": [json.dumps({"groups": [{"positions": [{"decisions": ["d1", "d3"]}, {"decisions": ["d2"]}]}]})],
    "writing": [json.dumps({"files": [{"path": "server/tests/test_is_linked.py", "source": SUITE}]})],
}
# The coding agent's proposed shape: a new function of a module under server/src, which the start's shape check must
# find at base through the target's import_paths (issue #451), never call "not in the code yet".
SHAPE = json.dumps([{"name": "blamingo_server.sealedcheck.is_linked", "kind": "function",
                     "signature": "(description: str) -> bool", "change": "New"}])
ANSWERS = {"answered_by": "made-up-person",
           "answers": [{"question": "q1", "no_answer": True}, {"question": "q2", "choice": "q2c1"}]}


def committed(target: Path, base: str, name: str, added: str) -> str:
    git(target, "checkout", "-q", "-b", name, base)
    module = target / MODULE
    module.write_text(module.read_text() + added)
    git(target, "commit", "-q", "-am", name)
    return git(target, "rev-parse", "HEAD")


class ThisRepoTest(unittest.TestCase):
    def test_a_change_to_server_is_judged_failed_when_broken_and_passed_when_good_in_the_image_of_its_lock_files(self):
        if not (shutil.which("docker") and shutil.which("uv")):
            raise AssertionError("This test needs docker and uv")
        scratch = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, scratch, ignore_errors=True)
        target = scratch / "target"
        git(scratch, "clone", "-q", str(FOLDER.parent), str(target))
        base = git(target, "rev-parse", "HEAD")
        heads = {"good": committed(target, base, "good", GOOD), "bad": committed(target, base, "bad", BAD)}

        vault_main = scratch / "main"
        built = subprocess.run(["bash", str(FOLDER / "build.sh"), str(vault_main)], capture_output=True, text=True)
        self.assertEqual(built.returncode, 0, built.stderr)
        target_file = vault_main / "targets" / "Arunjay4213__blamingo.toml"
        lines = target_file.read_text().splitlines()
        target_file.write_text("\n".join(f'url = "{target.as_uri()}"' if line.startswith("url = ") else line
                                         for line in lines) + "\n")
        (vault_main / "fixtures" / "this-repo.json").write_text(json.dumps(REPLIES))
        keys = json.loads(subprocess.run(
            ["uv", "run", "--quiet", "--project", str(AUDITOR), "python", "-c",
             "import json\nfrom blamingo_auditor import certificate, sealedvault\n"
             "print(json.dumps({'vault': sealedvault.new_keys(), 'signing': certificate.generate_keys()}))"],
            capture_output=True, text=True, check=True,
        ).stdout)
        (vault_main / "keys").mkdir(exist_ok=True)
        (vault_main / "keys" / "vault.public.pem").write_text(keys["vault"][1])
        vault_data = scratch / "data"
        vault_data.mkdir()
        secrets = {"VAULT_PRIVATE_KEY": keys["vault"][0], "SIGNING_KEY": keys["signing"][0]}

        def step(job: str, request: str, **variables: str) -> tuple[int, dict]:
            """prepare.sh, build_image.sh plan and build, then the job's script, in one WORK, as the workflow runs them."""
            common = {"TASK": TASK, "REQUEST": request, "REPLIES_FIXTURE": "this-repo.json", **variables}
            work = Path(tempfile.mkdtemp(dir=scratch))
            for arguments in (["prepare.sh", job], ["build_image.sh", "plan", job], ["build_image.sh", "build", job]):
                done = run_script(vault_main, vault_data, scratch, arguments, work=work, **common)
                self.assertEqual(done.returncode, 0, f"{arguments}: {done.stderr}")
            self.assertTrue((work / "image").read_text().startswith("blamingo-target/arunjay4213__blamingo:"))
            done = run_script(vault_main, vault_data, scratch, [f"{job}.sh"], work=work, **common, **secrets)
            return done.returncode, open_result(vault_data, job, request)

        status, started = step("start", "r1", REPO=REPO, BASE=base, TICKET=TICKET, REQUESTED_BY="made-up-person",
                               SHAPE=SHAPE)
        self.assertEqual((status, started["state"], started["shape_state"]), (0, "ReadyForAnswers", "Offered"), started)
        (asked,) = [question for question in started["questions"] if question["kind"] == "Shape"]
        self.assertEqual(asked["id"], "q2", started)
        self.assertIn("is_linked(description: str) -> bool, beside blamingo_server.sealedcheck.", asked["topic"])
        status, sealed = step("seal", "r2", ANSWERS=json.dumps(ANSWERS))
        self.assertEqual((status, sealed["state"], sealed["shape_state"]), (0, "Sealed", "Agreed"), sealed)

        judge = {"AGENT": "made-up-agent", "MODEL": "made-up-model"}
        status, bad = step("judge", "r3", HEAD=heads["bad"], **judge)
        self.assertEqual((status, bad["state"]), (0, "Failed"), bad)
        self.assertEqual(bad["failed_behaviours"], ["is_linked is true only for a description with a Blamingo-Task line."])
        status, good = step("judge", "r4", HEAD=heads["good"], **judge)
        self.assertEqual((status, good["state"], good["failed_behaviours"]), (0, "Passed", []), good)


if __name__ == "__main__":
    unittest.main()
