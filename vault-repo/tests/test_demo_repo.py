"""The vault's scripts judge a change to the demo repo's project (issue #643, demo-repo/project) under the split runner,
with the demo's own target file: a sealed suite of prepared replies about a made-up ticket ends Failed for a broken
change and Passed for a good one. It needs docker, uv and the network, to build the image; no model call. Nothing here is
a result, and the ticket is none of demo-repo/tickets."""

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_scripts import AUDITOR, FOLDER, TASK, git, open_result, run_script

REPO = "Arunjay4213/blamingo-demo"
MODULE = "backend/src/toolhire/bookings.py"
R1 = (f"Add is_weekend_hire(booking) to {MODULE}, which tells whether every day of the booking is a Saturday or a "
      "Sunday.")
R2 = "The existing days of a Booking stays as it is."
TICKET = f"The shop wants to know which bookings are for a weekend.\n{R1}\n{R2}\n"
GOOD = (
    "\n\ndef is_weekend_hire(booking: Booking) -> bool:\n"
    "    return all(date.fromordinal(booking.first_day.toordinal() + day).weekday() >= 5 for day in range(booking.days))\n"
)
BAD = "\n\ndef is_weekend_hire(booking: Booking) -> bool:\n    return booking.first_day.weekday() >= 5\n"
SUITE = '''\
from datetime import date

from toolhire import bookings


def test_a_weekend_hire_is_only_on_saturdays_and_sundays():
    """is_weekend_hire is true only for a booking whose every day is a Saturday or a Sunday.

    Checks the answer on: R1
    """
    saturday, sunday, monday = date(2026, 3, 7), date(2026, 3, 8), date(2026, 3, 9)
    assert bookings.is_weekend_hire(bookings.Booking("DRILL", "Ortiz", saturday, sunday)) is True
    assert bookings.is_weekend_hire(bookings.Booking("DRILL", "Ortiz", saturday, monday)) is False


def test_days_unchanged():
    """A booking still counts its first and its last day.

    Checks the answer on: R2
    Guards existing behaviour.
    """
    assert bookings.Booking("DRILL", "Ortiz", date(2026, 3, 2), date(2026, 3, 5)).days == 4
'''
REPLIES = {
    "prepare": [json.dumps({"outside_documents": [], "alternatives": [], "files": [MODULE]})],
    "requirements": [json.dumps({"requirements": [{"sentence": R1, "kind": "Requirement"},
                                                  {"sentence": R2, "kind": "Requirement"}]})],
    "reading": [json.dumps({"decisions": [{"topic": "empty data", "choice": choice}]})
                for choice in ("allowed", "refused", "allowed")],
    "grouping": [json.dumps({"groups": [{"positions": [{"decisions": ["d1", "d3"]}, {"decisions": ["d2"]}]}]})],
    "writing": [json.dumps({"files": [{"path": "backend/tests/test_weekend_hire.py", "source": SUITE}]})],
}
SHAPE = json.dumps([{"name": "toolhire.bookings.is_weekend_hire", "kind": "function",
                     "signature": "(booking: Booking) -> bool", "change": "New"}])
ANSWERS = {"answered_by": "made-up-person",
           "answers": [{"question": "q1", "no_answer": True}, {"question": "q2", "choice": "q2c1"}]}


def make_demo(folder: Path) -> dict[str, str]:
    """A git repo whose main holds demo-repo/project as at HEAD; its commits base, good and bad."""
    folder.mkdir()
    git(folder, "init", "-q", "-b", "main")
    git(folder, "fetch", "-q", str(FOLDER.parent), "HEAD")
    commits = {"base": git(folder, "commit-tree", "FETCH_HEAD:demo-repo/project", "-m", "base")}
    for name, added in (("good", GOOD), ("bad", BAD)):
        git(folder, "checkout", "-q", "-b", name, commits["base"])
        module = folder / MODULE
        module.write_text(module.read_text() + added)
        git(folder, "commit", "-q", "-am", name)
        commits[name] = git(folder, "rev-parse", "HEAD")
    return commits


class DemoRepoTest(unittest.TestCase):
    def test_a_change_to_the_demo_is_judged_failed_when_broken_and_passed_when_good(self):
        if not (shutil.which("docker") and shutil.which("uv")):
            raise AssertionError("This test needs docker and uv")
        scratch = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, scratch, ignore_errors=True)
        commits = make_demo(scratch / "target")

        vault_main = scratch / "main"
        built = subprocess.run(["bash", str(FOLDER / "build.sh"), str(vault_main)], capture_output=True, text=True)
        self.assertEqual(built.returncode, 0, built.stderr)
        target_file = vault_main / "targets" / "Arunjay4213__blamingo-demo.toml"
        url = f"git@github.com:{REPO}.git"
        self.assertIn(url, target_file.read_text())
        target_file.write_text(target_file.read_text().replace(url, (scratch / "target").as_uri()))
        (vault_main / "fixtures" / "demo-repo.json").write_text(json.dumps(REPLIES))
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
            common = {"TASK": TASK, "REQUEST": request, "REPLIES_FIXTURE": "demo-repo.json", **variables}
            work = Path(tempfile.mkdtemp(dir=scratch))
            for arguments in (["prepare.sh", job], ["build_image.sh", "plan", job], ["build_image.sh", "build", job]):
                done = run_script(vault_main, vault_data, scratch, arguments, work=work, **common)
                self.assertEqual(done.returncode, 0, f"{arguments}: {done.stderr}")
            self.assertTrue((work / "image").read_text().startswith("blamingo-target/arunjay4213__blamingo-demo:"))
            done = run_script(vault_main, vault_data, scratch, [f"{job}.sh"], work=work, **common, **secrets)
            return done.returncode, open_result(vault_data, job, request)

        status, started = step("start", "r1", REPO=REPO, BASE=commits["base"], TICKET=TICKET,
                               REQUESTED_BY="made-up-person", SHAPE=SHAPE)
        self.assertEqual((status, started["state"], started["shape_state"]), (0, "ReadyForAnswers", "Offered"), started)
        status, sealed = step("seal", "r2", ANSWERS=json.dumps(ANSWERS))
        self.assertEqual((status, sealed["state"], sealed["shape_state"]), (0, "Sealed", "Agreed"), sealed)

        judge = {"AGENT": "made-up-agent", "MODEL": "made-up-model"}
        status, bad = step("judge", "r3", HEAD=commits["bad"], **judge)
        self.assertEqual((status, bad["state"]), (0, "Failed"), bad)
        self.assertEqual(bad["failed_behaviours"],
                         ["is_weekend_hire is true only for a booking whose every day is a Saturday or a Sunday."])
        status, good = step("judge", "r4", HEAD=commits["good"], **judge)
        self.assertEqual((status, good["state"], good["failed_behaviours"]), (0, "Passed", []), good)


if __name__ == "__main__":
    unittest.main()
