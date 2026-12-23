"""Check the exact legacy recovery cohort without accessing WSL or a model."""
from collections import Counter
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "experiments"), *sys.path]):
    import legacy_recover as legacy


class LegacyRecoveryTests(TestCase):
    def test_known_coverage(self):
        records = legacy.matrix()
        self.assertEqual(len(records), 245)
        self.assertEqual(sum(r["cs"] is not None for _, r in records.values()), 231)
        self.assertEqual(sum(r["ru"] is not None for _, r in records.values()), 205)
        self.assertEqual(sum(None not in (r["cs"], r["ru"]) for _, r in records.values()), 196)

    def test_only_absent_phases(self):
        jobs = legacy.plan()
        self.assertEqual(len(jobs), 43)
        self.assertEqual(len({task for _, task, _, _ in jobs.values()}), 26)
        self.assertEqual(Counter(p for *_, stages in jobs.values() for p in stages),
                         {"coding": 40, "audit": 7, "clarify": 2})
        self.assertEqual(jobs["SWECLAR-045-G1"][-1], ["coding"])
        self.assertNotIn("SWECLAR-045-G0", jobs)
        self.assertEqual(jobs["SWECLAR-047-G2"][-1], ["audit", "coding"])
        for (task, group), (_, r) in legacy.matrix().items():
            stages = jobs.get(task + "-" + group, ([],))[-1]
            self.assertEqual("coding" in stages, r["ru"] is None)
            if r["cs"] is not None:
                self.assertNotIn("audit", stages)

    def test_previously_successful_phases_are_skipped(self):
        calls = []

        def simulate(key, phase, attempt, remaining):
            self.assertTrue(0 < remaining <= 1800)
            (legacy.DEST / key / phase / str(attempt)).mkdir(parents=True)
            calls.append((phase, attempt))
            return phase != "audit" or attempt == 2

        with TemporaryDirectory() as temp, patch.object(legacy, "DEST", Path(temp)):
            with patch.object(legacy, "invoke", simulate):
                for attempt in (1, 2, 3):
                    legacy.dispatch(["SWECLAR-071-G2-W"], attempt)
        self.assertEqual(calls, [("clarify", 1), ("audit", 1), ("coding", 1), ("audit", 2)])
