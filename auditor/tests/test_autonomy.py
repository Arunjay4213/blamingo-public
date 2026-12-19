"""The steps of an area between a person reading and merging unattended, on made-up records. Nothing here is a result."""

import unittest

from blamingo_auditor.autonomy import AreaRecord, AreaState, Transition, next_state

# The low end of the Wilson interval of n clean audits of n is n / (n + 3.8415): 0.8865 at 30 and 0.9011 at 35.
# With bugs it is 0.9114 for 59 of 60 and 0.8864 for 58 of 60.


class NextStateTest(unittest.TestCase):
    def test_an_area_is_promoted_only_with_enough_audits_and_a_clean_rate_whose_low_end_clears_the_bar(self):
        cases = [
            (AreaRecord(35, 0, 0), {}, (AreaState.MergesUnattended, Transition.Promote)),
            (AreaRecord(30, 0, 0), {}, (AreaState.PersonReads, Transition.Stay)),
            (AreaRecord(60, 1, 0), {}, (AreaState.MergesUnattended, Transition.Promote)),
            (AreaRecord(60, 2, 0), {}, (AreaState.PersonReads, Transition.Stay)),
            (AreaRecord(20, 0, 0), {"bar": 0.8}, (AreaState.PersonReads, Transition.Stay)),
            (AreaRecord(20, 0, 0), {"bar": 0.8, "min_audits": 20}, (AreaState.MergesUnattended, Transition.Promote)),
        ]
        for record, limits, expected in cases:
            with self.subTest(record=record, limits=limits):
                self.assertEqual(next_state(AreaState.PersonReads, record, **limits), expected)

    def test_an_escaped_bug_sends_an_area_that_merges_unattended_back_to_a_person(self):
        self.assertEqual(
            next_state(AreaState.MergesUnattended, AreaRecord(400, 1, 0)),
            (AreaState.BackToPerson, Transition.Demote),
        )
        self.assertEqual(
            next_state(AreaState.MergesUnattended, AreaRecord(400, 0, 0)),
            (AreaState.MergesUnattended, Transition.Stay),
        )

    def test_an_area_sent_back_is_promoted_again_only_on_audits_since_the_demotion(self):
        cases = [
            (AreaRecord(400, 0, 10), (AreaState.BackToPerson, Transition.Stay)),
            (AreaRecord(400, 0, 35), (AreaState.MergesUnattended, Transition.Promote)),
            (AreaRecord(400, 3, 35), (AreaState.BackToPerson, Transition.Stay)),
        ]
        for record, expected in cases:
            with self.subTest(record=record):
                self.assertEqual(next_state(AreaState.BackToPerson, record), expected)


if __name__ == "__main__":
    unittest.main()
