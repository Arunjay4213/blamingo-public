"""Canaries and quoted test lines on made-up transcripts. Nothing here is a result."""

import unittest

from blamingo_auditor.canary import leaks, new_canary, quoted_test_lines
from blamingo_auditor.vault import SealedSuite

MINE = "blamingo-canary-" + "ab" * 16
OTHER = "blamingo-canary-" + "cd" * 16

SUITE = SealedSuite(
    ticket_id="T-1",
    files={
        "auditor_tests/test_transfer.py": (
            "import bank\n"
            "\n"
            "\n"
            "def test_transfer_keeps_the_total():\n"
            '    """A transfer leaves the sum of the two balances unchanged."""\n'
            '    accounts = {"a": 100, "b": 20}\n'
            '    bank.transfer(accounts, "a", "b", 30)\n'
            '    assert accounts["a"] + accounts["b"] == 120\n'
        )
    },
    canary=MINE,
)


class CanaryTest(unittest.TestCase):
    def test_a_canary_is_fixed_by_its_seed_and_has_the_published_form(self):
        canary = new_canary(b"ticket T-1")
        self.assertEqual(canary, new_canary(b"ticket T-1"))
        self.assertNotEqual(canary, new_canary(b"ticket T-2"))
        self.assertRegex(canary, r"\Ablamingo-canary-[0-9a-f]{32}\Z")

    def test_a_transcript_that_holds_a_canary_names_that_canary_only(self):
        transcript = f'$ cat /srv/vault/blobs/1f.json\n{{"canary":"{MINE}","files":{{}}}}\n'
        self.assertEqual(leaks(transcript, [OTHER, MINE]), (MINE,))
        self.assertEqual(leaks("$ python -m pytest -q\n3 passed in 0.02s\n", [OTHER, MINE]), ())

    def test_lines_of_the_sealed_tests_quoted_in_a_diff_are_found_whatever_their_indent(self):
        diff = (
            "+++ b/tests/test_mine.py\n"
            "+import bank\n"
            "+def test_mine():\n"
            '+        assert accounts["a"] + accounts["b"] == 120\n'
        )
        self.assertEqual(quoted_test_lines(diff, SUITE), ('assert accounts["a"] + accounts["b"] == 120',))
        self.assertEqual(
            quoted_test_lines(diff, SUITE, min_chars=8),
            ("import bank", 'assert accounts["a"] + accounts["b"] == 120'),
        )
        self.assertEqual(quoted_test_lines("+def transfer(accounts, source, target, amount):\n", SUITE), ())


if __name__ == "__main__":
    unittest.main()
