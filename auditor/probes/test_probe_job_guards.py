"""Two guards of the jobs that no other test reached (issue #656): the authentication of a Sealed record, and job-seal's
refusal of a suite whose behaviour sentences would leak the seal. Through the commands only, on the made-up repo and
prepared replies of `test_probe_jobs.py`.
"""

import json
import unittest

from blamingo_auditor import sealedvault
from blamingo_auditor.vault import SealedSuite, Specification, canonical_json
from probes.test_probe_jobs import BEHAVIOURS, SUITE, TICKET, Repo, writing_replies


class JobGuardsProbe(unittest.TestCase):
    def test_a_sealed_record_with_an_authentication_not_made_for_its_fields_is_not_taken(self):
        """A record with no authentication is refused for its keys alone (test_probe_jobs.py). One with the right keys
        is refused only by the authentication: whoever holds the public key can seal a weak suite for the task and put
        a record that names it, and the judge must not pass the change that misses a behaviour on that suite."""
        repo = Repo(self)
        repo.sealed()
        weak = SealedSuite("T-7", {"tests/test_bank.py": 'def test_ok():\n    """Anything."""\n    assert True\n'},
                           "made-up-canary", Specification(TICKET, (), "made-up-person"))
        outcome = sealedvault.seal(repo.vault, weak, repo.public_key, "2026-11-24T10:30:00Z")
        true_record = json.loads(sealedvault.take(repo.vault, "T-7", repo.private_key))
        forged = true_record | {"suite_sha256": outcome.entry.suite_sha256}
        for name, authentication in (("made-up", "0" * 64), ("the true record's", true_record["authentication"])):
            with self.subTest(name):
                sealedvault.put(repo.vault, "T-7", canonical_json(forged | {"authentication": authentication}),
                                repo.public_key)
                judged = repo.state(repo.judge_args("bad", out=f"judge-bad-{name.replace(' ', '-')}.json"))
                self.assertEqual(judged["state"], "TaskCannotBeRead")

    def test_job_seal_refuses_a_suite_whose_behaviour_sentence_names_a_test_and_writes_nothing_to_the_log(self):
        """A behaviour sentence is what a failing verdict tells the coding agent, so one that names a test function
        would leak the seal. job-seal is the command the vault's seal.sh runs; the older `seal` has its own test."""
        repo = Repo(self)
        leaking = SUITE.replace(BEHAVIOURS[1], "A negative amount raises ValueError, as test_returns_amount shows.")
        (repo.root / "leak.replies.json").write_text(writing_replies(leaking))
        self.assertEqual(repo.state(repo.start_args())["state"], "ReadyForAnswers")
        self.assertEqual(repo.state(repo.seal_args(writing="leak.replies.json"))["state"], "WouldLeak")
        self.assertEqual(sealedvault.sealed_entries(repo.vault), ())
        self.assertEqual(json.loads(sealedvault.take(repo.vault, "T-7", repo.private_key))["stage"], "WaitingForAnswers")


if __name__ == "__main__":
    unittest.main()
