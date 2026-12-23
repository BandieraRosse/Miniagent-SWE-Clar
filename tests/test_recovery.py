"""Recovery must be decided by missing stages, independently of the eventual score."""
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from experiments import recovery_run as run
from experiments.recovery_report import common_scores, contrast, index, validate_origin, validate_units


class RecoveryTests(TestCase):
    def test_exact_plan(self):
        rows = run.plan()
        self.assertEqual(len({(t, g) for _, t, g, _ in rows}), 28)
        self.assertEqual(Counter(s for name, _, _, s in rows if name != "dev"),
                         dict(clarify=8, audit=1, coding=17))
        self.assertIn(("static", "SWECLAR-045", "G2", "coding"), rows)
        self.assertIn(("direct", "SWECLAR-009", "G0", "audit"), rows)
        self.assertFalse(any(t in {"SWECLAR-008", "SWECLAR-046"} and g == "G2-W"
                             for _, t, g, _ in rows))

    def test_retry_preserves_completed_steps(self):
        with TemporaryDirectory() as temp, patch.object(run, "DEST", Path(temp)):
            row = ("main", "SWECLAR-004", "G1", "clarify")
            calls = []

            def simulate(entry, phase, evidence, folder, settings, seconds):
                calls.append(phase)
                folder.mkdir(parents=True)
                run.save(folder / "status.json", {"seconds": 1})
                return phase != "audit" or folder.name == "2"

            with patch.object(run, "invoke", simulate):
                run.dispatch(row, 1, run.DEFAULTS)
                run.dispatch(row, 2, run.DEFAULTS)
                run.dispatch(row, 3, run.DEFAULTS)
            self.assertEqual(calls, ["clarify", "audit", "coding", "audit"])

    def test_stage_specific_retries(self):
        self.assertEqual(run.stages("audit"), ("audit",))
        self.assertEqual(run.stages("coding"), ("coding",))
        self.assertEqual(run.stages("clarify"), ("clarify", "audit", "coding"))

    def test_global_exclusions_keep_valid_zero(self):
        rows = [dict(group="X", task="A", scores={"a": 0, "b": None}, conflicts=["b"], cs=None),
                dict(group="Y", task="A", scores={"a": 1, "b": 0}, conflicts=[], cs=.5)]
        self.assertEqual(common_scores(rows), {"A": ["b"]})
        self.assertEqual([r["cs_common"] for r in rows], [0, 1])
        self.assertEqual(contrast(index(rows), ["A"], "Y", "X", "cs"), {"n": 0})
        self.assertEqual(contrast(index(rows), ["A"], "Y", "X", "cs_common")["mean"], 1)
        with self.assertRaises(ValueError):
            index([rows[0], rows[0]])

    def test_no_automatic_scoring_of_conflicts(self):
        item = dict(scores={"a": None, "b": 0}, conflicts=["a"], cs=None, passes=["a"],
                    ru_count=2, ru_passed=1, ru=.5, resolved=False)
        validate_units(item)
        for change in (dict(cs=0), dict(ru=1), dict(conflicts=[])):
            with self.assertRaises(ValueError):
                validate_units(dict(item, **change))

    def test_frozen_zero_cannot_be_replaced(self):
        row = dict(stage="coding", batch="direct", scores={"x": 0}, cs=0, ru=None,
                   rounds=0, stop="direct", recovery={"coding": {}}, interrupted={})
        validate_origin(row, row, "coding")
        with self.assertRaises(ValueError):
            validate_origin(dict(row, cs=1), row, "coding")
