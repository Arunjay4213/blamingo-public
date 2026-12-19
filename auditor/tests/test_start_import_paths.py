"""`job-start` checks a proposed shape against the modules under the repo's import paths, as `job-seal` and `job-judge`
read them (issue #451): on this repo, whose packages are under `server/src`, the Shape question of build 5 said that
`blamingo_server.github` "is not in the code yet". A made-up repo whose package is under `lib/src`, prepared replies,
no model call. Nothing here is a result."""

import contextlib
import io
import json
import unittest

from blamingo_auditor import cli
from tests import test_import_paths, test_jobs

TRANSFER = {"name": "bank_pkg.bank.transfer", "kind": "function", "signature": "(amount)", "change": "New"}
BALANCE = {"name": "bank_pkg.bank.balance", "kind": "function", "signature": "(account)", "change": "Changed"}


class StartReadsTheImportPaths(unittest.TestCase):
    write = test_jobs.JobsTest.write
    job = test_jobs.JobsTest.job
    setUp = test_import_paths.SrcLayoutJobs.setUp
    settings = test_import_paths.SrcLayoutJobs.settings

    def start(self, task: str, proposal: list[dict]) -> dict:
        status, started = self.job(
            "job-start", "--task", task, "--ticket", self.root / "ticket.txt", "--repo", "made/up",
            "--base-workspace", self.root / "src-base", "--vault", self.vault,
            "--public-key", self.root / "vault.public.pem", "--cap-usd", 0,
            "--replies", self.root / "src-start.replies.json",
            "--shape", self.write(f"{task}.shape.json", json.dumps(proposal)),
            "--settings", self.settings(["lib/src"]),
        )
        self.assertEqual((status, started["state"]), (0, "ReadyForAnswers"), started)
        return started

    def test_a_new_name_in_a_module_under_an_import_path_is_shown_beside_its_neighbour(self):
        started = self.start("S-1", [TRANSFER])
        self.assertEqual((started["shape_state"], started["shape_faults"]), ("Offered", []), started)
        (asked,) = [question for question in started["questions"] if question["kind"] == "Shape"]
        self.assertIn("bank_pkg.bank.transfer(amount), beside bank_pkg.bank.balance", asked["topic"])

    def test_a_changed_name_of_a_module_under_an_import_path_is_found_at_base(self):
        started = self.start("S-2", [BALANCE])
        self.assertEqual((started["shape_state"], started["shape_faults"]), ("Offered", []), started)

    def test_a_settings_file_without_the_repo_is_a_wrong_argument(self):
        settings = self.write("other-settings.json", json.dumps(
            {"other/repo": {"python": "python3", "user": "0:0", "environment": {}, "import_paths": ["lib/src"]}}
        ))
        out = self.root / "wrong.json"
        with contextlib.redirect_stdout(io.StringIO()) as printed, contextlib.redirect_stderr(io.StringIO()) as errors:
            with self.assertRaises(SystemExit) as caught:
                cli.main(["job-start", "--task", "S-3", "--ticket", str(self.root / "ticket.txt"), "--repo", "made/up",
                          "--base-workspace", str(self.root / "src-base"), "--vault", str(self.vault),
                          "--public-key", str(self.root / "vault.public.pem"), "--cap-usd", "0",
                          "--replies", str(self.root / "src-start.replies.json"), "--settings", str(settings),
                          "--out", str(out)])
        self.assertEqual(caught.exception.code, 2)
        self.assertIn("made/up", errors.getvalue())
        self.assertEqual(printed.getvalue(), "")
        self.assertFalse(out.exists())
        self.assertFalse(self.vault.exists() and any(self.vault.iterdir()))


if __name__ == "__main__":
    unittest.main()
