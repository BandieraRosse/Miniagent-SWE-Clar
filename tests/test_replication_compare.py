"""Protect common-task version contrasts against changing denominators."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from experiments.replication_compare import (
    LOCKED, checked_tables, compare, fixed_rows, historical_supplements, matched_changes, save_report,
)
from experiments.replication_report import summarize_pairs


class VersionContrastTests(unittest.TestCase):
    def test_summary_encoding_and_repeated_exports_match_git(self):
        with TemporaryDirectory() as temp:
            dest = Path(temp) / "summary.json"
            data = {"name": "结果"}
            save_report(dest, data)
            save_report(dest, data)
            with self.assertRaisesRegex(ValueError, "replace"):
                save_report(dest, {"name": "different"})
            self.assertEqual(dest.read_bytes(), '{\n  "name": "结果"\n}\n'.encode("utf-8"))

    def test_bootstrap_reproduces_the_workflow_order_without_changing_cross_version_pairs(self):
        groups = ("G1", "G2-W+")
        split = list("abcdefgh")
        order = list("dbhecafg")
        rows = [dict(task=t, group=g, input=t, settings=dict.fromkeys(LOCKED, "same"),
                     cs=(i * i / 50 if g == "G1" else 0.5), ru=None, resolved=None)
                for i, t in enumerate(split) for g in groups]
        result = compare(rows, rows, split, groups, order)
        expected = summarize_pairs(rows, order, groups)
        self.assertEqual(result["contrasts"], expected["contrasts"])
        self.assertEqual(result["cross_version"]["G2-W+ vs G1"]["cs"]["change"], 0)
        with self.assertRaisesRegex(ValueError, "order"):
            compare(rows, rows, split, groups, order[:-1])

    def test_history_sensitivity_keeps_the_concurrent_free_control(self):
        def load(path):
            groups = ("G1", "G2-W", "G2-W+") if path.name.startswith("workflow") else ("G1", "G2", "G2-D")
            return dict(supplemental_rows=[dict(group=g, source=path.stem) for g in groups])

        for groups in [("G1", "G2-W+"), ("G1", "G2-W", "G2-W+", "G0", "G2")]:
            records = historical_supplements(load, Path("."), groups)
            self.assertEqual([row["group"] for row in records], [g for g in groups if g != "G0"])
            self.assertEqual(records[0]["source"], "workflow-network-v5")

    def test_same_four_cells_are_required_for_each_metric(self):
        old = {("a", "+"): {"cs": 1, "ru": 0.8}, ("a", "free"): {"cs": 0.5, "ru": 0.5},
               ("b", "+"): {"cs": 0.5, "ru": 0.5}, ("b", "free"): {"cs": 1, "ru": None}}
        new = {("a", "+"): {"cs": None, "ru": 0.9}, ("a", "free"): {"cs": 0.1, "ru": 0.8},
               ("b", "+"): {"cs": 0.75, "ru": 1}, ("b", "free"): {"cs": 1, "ru": 0}}
        cs = matched_changes(old, new, ["a", "b"], "+", "free", "cs")
        ru = matched_changes(old, new, ["a", "b"], "+", "free", "ru")
        self.assertEqual((cs["matched"], cs["change"]), (1, 0.25))
        self.assertEqual(ru["matched"], 1)
        self.assertAlmostEqual(ru["change"], -0.2)
        self.assertEqual(matched_changes(old, new, ["a"], "+", "free", "cs"), dict(planned=1, matched=0))

    def test_scheduled_passes_retain_all_planned_tasks(self):
        a = {(t, g): {"resolved": None} for t in "ab" for g in "xy"}
        b = {**a, ("b", "x"): {"resolved": True}}
        result = matched_changes(a, b, "ab", "x", "y", "is")
        self.assertEqual((result["matched"], result["change"]), (2, 0.5))

    def test_duplicates_and_changed_roles_or_public_inputs_are_rejected(self):
        row = dict(task="a", group="g", input="one", settings=dict.fromkeys(LOCKED, "same"))
        checked_tables([row], [row], ["a"], ["g"])
        with self.assertRaisesRegex(ValueError, "only appear once"):
            checked_tables([row, row], [row], ["a"], ["g"])
        with self.assertRaisesRegex(ValueError, "inputs differ"):
            checked_tables([row], [dict(row, input="two")], ["a"], ["g"])
        changed = dict(row, settings=dict(row["settings"], judge="new"))
        with self.assertRaisesRegex(ValueError, "settings"):
            checked_tables([row], [changed], ["a"], ["g"])

    def test_network_sensitivity_cannot_replace_scored_attempts(self):
        row = dict(task="a", group="g", input="x", attempts=[1], cs=None, ru=None, rounds=None)
        extra = dict(row, cs=0.5, ru=0.25, attempts=[1, 2])
        self.assertEqual(fixed_rows([row], [extra]), [extra])
        self.assertIsNone(row["cs"])
        for changed in (dict(row, cs=0.0), dict(row, ru=0.0), dict(row, rounds=0), dict(row, attempts=[3])):
            with self.assertRaises(ValueError):
                fixed_rows([changed], [extra])
