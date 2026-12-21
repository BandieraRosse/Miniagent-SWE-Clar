"""New-core assignments must not change prior study plans."""

from collections import Counter
import unittest
from unittest.mock import patch

from experiments.replication import STAGES, assignments, fingerprint, protocol
from experiments.sweclar.plan import load_split, protocol_groups
from experiments.sweclar.workflow_batch import assignments as original


class ReplicationTests(unittest.TestCase):
    def test_balanced_orders_and_protocols(self):
        for stage, groups in STAGES.items():
            rows = assignments(stage)
            self.assertEqual(list(rows.items()), list(assignments(stage).items()))
            splits = ("pilot",) if stage == "refresh-dev" else ("formal", "holdout")
            self.assertEqual(set(rows), {t for name in splits for t in load_split(name)})
            self.assertTrue(set(groups).issubset(protocol_groups(protocol(stage))))
            for order in rows.values():
                self.assertCountEqual(order, groups)
            for name in splits:
                for i in range(len(groups)):
                    counts = Counter(rows[t][i] for t in load_split(name))
                    self.assertEqual(set(counts), set(groups))
                    self.assertLessEqual(max(counts.values()) - min(counts.values()), 1)

    def test_existing_plans_are_preserved(self):
        for stage in ("comparison", "development", "direct"):
            self.assertEqual(list(assignments(stage).items()), list(original(stage).items()))
        with self.assertRaises(ValueError):
            assignments("unknown")

    def test_reject_the_wrong_core(self):
        with patch("miniagent.__version__", "0.5.3"), self.assertRaises(ValueError):
            fingerprint()
        with patch("miniagent.__version__", "0.6.6"):
            self.assertEqual(fingerprint()["seed"], 20261222)
