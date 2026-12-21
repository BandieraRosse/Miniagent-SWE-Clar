"""New-core assignments must not change prior study plans."""

from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from experiments.replication import STAGES, assignments, fingerprint, protocol, supplemental
from experiments.replication_pace import ReplicationPace
from experiments.sweclar.grade import read, save_once
from experiments.sweclar.plan import load_split, protocol_groups
from experiments.sweclar.workflow_batch import assignments as original
from experiments.sweclar.workflow_batch import schedule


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

    def test_supplement_refuses_in_place_and_mismatched_arms(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            args = SimpleNamespace(output=root / "primary", supplement_of=root / "primary")
            args.output.mkdir()
            save_once(args.output / "replication.json", {"seed": 5})
            with self.assertRaisesRegex(ValueError, "separate"):
                supplemental(args, {}, {"seed": 5})
            args.output = root / "extra"
            with self.assertRaisesRegex(ValueError, "Wrong original"):
                supplemental(args, {}, {"seed": 6})


class CapacityTests(unittest.TestCase):
    def test_two_healthy_windows_and_rate_improvement_for_each_step(self):
        pace = ReplicationPace(28, 120)
        self.assertEqual((pace.limit(119), pace.limit(120)), (16, 20))
        self.assertEqual(pace._adjust(0, 10, 900), "observe")
        self.assertEqual(pace._adjust(1, 10, 900), "increase")
        self.assertEqual(pace.limit(500), 24)
        self.assertEqual(pace._adjust(0, 12, 600), "observe")
        self.assertEqual(pace._adjust(1, 10, 600), "increase")
        self.assertEqual(pace.current, 28)
        pace._adjust(0, 12, 1200)
        self.assertEqual(pace._adjust(0, 12, 1200), "no_gain")
        self.assertEqual(pace.current, 24)
        pace._adjust(0, 12, 500)
        self.assertEqual(pace._adjust(0, 12, 500), "hold")

    def test_downshift_and_keep_small_ceilings(self):
        pace = ReplicationPace(28, 0)
        for expected in (16, 12, 8, 8):
            self.assertEqual(pace._adjust(3, 9, 600), "interruptions")
            self.assertEqual(pace.current, expected)
        for ceiling in (1, 4, 8, 12, 16, 20, 24, 28):
            pace = ReplicationPace(ceiling, 60)
            for failures in (4, 4, 2, 0, 1, 0, 0):
                pace._adjust(failures, 8, 600)
                self.assertTrue(1 <= pace.limit(70) <= ceiling)
        for ceiling in (0, 29):
            with self.assertRaises(ValueError):
                ReplicationPace(ceiling, 0)

    def test_record_window_and_admission_limit(self):
        with TemporaryDirectory() as tmp, patch("builtins.print"):
            output = Path(tmp)
            pace = ReplicationPace(28, 0)
            for i in range(12):
                pace.record(output, str(i), i < 3, i >= 5)
            report = read(next(output.glob("pace-*.json")))
            self.assertEqual((report["previous"], report["workers"], report["completed"]), (20, 16, 7))
            self.assertEqual(sum(report["interrupted"].values()), 3)
            args = SimpleNamespace(workers=28, output=output, ramp=0, seconds=90, failure_limit=8)
            schedule(args, {str(i): ["G1"] for i in range(4)},
                     launch=lambda *_: True, dispatch_limit=lambda elapsed: 1)
            self.assertEqual(read(next(output.glob("end-*.json")))["peak"], 1)
            self.assertTrue(read(next(output.glob("start-*.json")))["adaptive"])
