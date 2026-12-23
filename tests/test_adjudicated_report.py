"""Verify the frozen decisions, missingness, and delivery invariants without model calls."""
from copy import deepcopy
from unittest import TestCase

from experiments import adjudicated_report as report


class AdjudicatedTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = report.read(report.SOURCE)
        cls.log = report.read(report.LOG)
        cls.output = report.build()

    def test_frozen_output_and_coverage(self):
        self.assertEqual(self.output, report.read(report.REPORT))
        for version, count in [("053", 245), ("066", 244)]:
            rows = self.output["versions"][version]["rows"]
            self.assertEqual(len(rows), 245)
            self.assertEqual(sum(len(r["scores"]) for r in rows), 1245)
            self.assertEqual(sum(r["cs"] is not None for r in rows), count)
            original = report.index(self.source["versions"][version]["rows"])
            for r in rows:
                old = original[r["task"], r["group"]]
                for key in ("passes", "resolved", "ru", "ru_count", "ru_passed", "cs_reviewed"):
                    self.assertEqual(r[key], old[key])
                for unit, score in old["scores"].items():
                    if score is not None:
                        self.assertEqual(score, r["scores"][unit])
                        self.assertEqual(score, r["first"][unit])

    def test_two_flags_and_unresolved_timing(self):
        panel = self.output["versions"]["066"]
        table = report.index(panel["rows"])
        signals = table["SWECLAR-068", "G2-W"]
        self.assertEqual((signals["scores"]["RU-002"], signals["scores"]["RU-005"]), (1, .5))
        self.assertEqual(signals["cs"], .8)
        invoice = table["SWECLAR-062", "G2-W+"]
        self.assertEqual(invoice["pending"], ["RU-004"])
        self.assertEqual((invoice["cs"], invoice["cs_min"], invoice["cs_max"]), (None, .2, .4))
        pair = panel["comparisons"]["G2-W+ vs G1"]
        self.assertEqual((pair["cs"]["n"], pair["ru"]["n"]), (48, 49))
        self.assertAlmostEqual(pair["cs"]["mean"], .13489583333333335)
        self.assertAlmostEqual(pair["cs_bounds"][1] - pair["cs_bounds"][0], 1 / 245)

    def test_reject_duplicate_missing_or_revised_repeat(self):
        for change in ("duplicate", "missing", "repeat"):
            log = deepcopy(self.log)
            cases = log["cases"]
            if change == "duplicate":
                cases.append(cases[0])
            elif change == "missing":
                cases.pop()
            else:
                next(c for c in cases if c[-1] == "repeat" and c[-2] == 1)[-2] = 0
            with self.assertRaises(ValueError):
                report.decisions(self.source, log)
