"""Separate confirmed repeat verdicts from the sensitivity estimates."""
from copy import deepcopy
from unittest import TestCase

from experiments.legacy_report import adjudicate, review


def vote(score, flagged=False):
    return {"score": score, "conflict": flagged}


class LegacyReviewTests(TestCase):
    def test_require_two_clean_agreeing_labels(self):
        self.assertEqual(adjudicate([vote(0), vote(0), vote(1, True)]), (0, 0))
        self.assertEqual(adjudicate([vote(1, True), vote(1), vote(.5)]), (None, 1))
        self.assertEqual(adjudicate([vote(1), vote(.5), vote(0)]), (None, .5))
        self.assertEqual(adjudicate([vote(.5, True)] * 3), (None, .5))
        with self.assertRaises(ValueError):
            adjudicate([vote(1)] * 2)

    def test_original_zero_and_other_units_survive(self):
        row = dict(task="T", group="G", scores={"U": None, "V": 0}, conflicts=["U"], cs=None,
                   passes=["V"], ru_count=2, ru_passed=1, ru=.5, resolved=False)
        before = deepcopy(row)
        case = dict(task="T", group="G", version="053", unit="U", votes=[vote(1)] * 3)
        review([row], [case], "053")
        self.assertEqual(row["cs_reviewed"], .5)
        self.assertEqual({k: row[k] for k in before}, before)
        review([row], [dict(case, votes=[vote(.5, True)] * 3)], "053")
        self.assertEqual(row["pending"], ["U"])
        self.assertIsNone(row["cs_reviewed"])
        self.assertEqual((row["cs_min"], row["cs_median"], row["cs_max"]), (0, .25, .5))
        for invalid in ([], [case, case], [dict(case, group="other")], [dict(case, version="066")]):
            with self.assertRaises(ValueError):
                review([row], invalid, "053")
