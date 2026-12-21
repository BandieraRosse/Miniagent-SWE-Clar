from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from experiments.complete_grades import pending, resume_one
from experiments.dynamic_report import summarize
from experiments.sweclar.grade import save_once
from experiments.sweclar.plan import WORKFLOW_GROUPS, load_split
from experiments.sweclar.workflow_batch import SEED, assignments
from experiments.workflow_network import eligible, verify_output
from experiments.workflow_report import PAIRS, dispatch_history, export, historical, network_rows


def row(task, group, value=None):
    return dict(task=task, group=group, cs=value, ru=None, resolved=None, rounds=None)


class WorkflowReportTests(unittest.TestCase):
    def test_dispatch_uses_pending_differences_and_checks_first_attempts(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            rows = []
            for i, task in enumerate(["a", "b"]):
                start = dict(pending=[[0, t, "G1"] for t in ["a", "b"][i:]], workers=2, ramp=0)
                end = dict(started=1, remaining=1-i, failures=i, peak=1, seconds=15, reason="finished")
                save_once(root / f"start-{i}.json", start)
                save_once(root / f"end-{i}.json", end)
                status = dict(complete=not i, run={"timeout": bool(i)})
                save_once(root / f"{task}-G1.status.json", status)
                rows.append(dict(task=task, group="G1", attempts=[status]))
            history = dispatch_history(root, rows)
            self.assertEqual([r["conditions"] for r in history], [["a-G1"], ["b-G1"]])
            self.assertEqual([r["interrupted"] for r in history], [[], ["b-G1"]])
            rows[-1]["attempts"][-1]["complete"] = True
            with self.assertRaisesRegex(ValueError, "counts"):
                dispatch_history(root, rows)
            save_once(root / "start-2.json", start)
            with self.assertRaisesRegex(ValueError, "Incomplete"):
                dispatch_history(root, rows)

    def test_supplement_resume_refuses_plan_changes_and_unrelated_folders(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            save_once(root / "manifest.json", {"stage": "comparison"})
            extra = root / "extra"
            extra.mkdir()
            tasks = {"t": ["G1"]}
            verify_output(root, extra, tasks)
            (extra / "t-G1").mkdir()
            verify_output(root, extra, tasks)
            with self.assertRaisesRegex(ValueError, "mix"):
                verify_output(root, extra, {"t": ["G2-W"]})
            (extra / "t-G2-W").mkdir()
            with self.assertRaisesRegex(ValueError, "Unexpected"):
                verify_output(root, extra, tasks)

    def test_network_supplement_requires_zero_output_and_all_primary_status_files(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            tasks = {"t": ["G1", "G2-W"]}
            with self.assertRaisesRegex(ValueError, "Finish"):
                eligible(root, tasks)
            for group in tasks["t"]:
                folder = root / f"t-{group}"
                folder.mkdir()
                status = dict(task="t", group=group, complete=False,
                              run={"errors": ["miniagent.transport.APIError"]})
                save_once(folder.with_suffix(".status.json"), status)
                save_once(folder / "question-1-error.json", dict(error="APIError", tool_calls=int(group == "G1"),
                          usage={}, request_settings=[{}]))
            self.assertEqual(eligible(root, tasks), {"t": ["G2-W"]})
            extra = root / "network"
            extra.mkdir()
            save_once(extra / "manifest.json", {})
            save_once(root / "manifest.json", {})
            save_once(extra / "supplement.json", {"t": ["G1"]})
            with self.assertRaisesRegex(ValueError, "conditions"):
                network_rows(root, extra, tasks, [], {})

    def test_only_closed_graded_attempts_without_conflicts_can_resume(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / "t-G1"
            (folder / "grading").mkdir(parents=True)
            save_once(folder / "audit.json", {})
            save_once(folder / "grading/manifest.json", {})
            self.assertFalse(pending(folder, "t", "G1"))
            save_once(folder.with_suffix(".status.json"), dict(task="t", group="G1", grade={"exit": 1}))
            self.assertTrue(pending(folder, "t", "G1"))
            save_once(folder / "grading/RU-001.json", {"verdict": {"reference_conflict": True}})
            self.assertFalse(pending(folder, "t", "G1"))

    def test_grade_recovery_checks_every_existing_verdict(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            args = SimpleNamespace(release=folder, config=folder / "cfg")
            (folder / "grading").mkdir()
            stored = folder / "grading/RU-001.json"
            save_once(stored, {"verdict": {"reference_conflict": False}})

            def changed(*args):
                stored.write_bytes(b"{}")
                return {"exit": 0}

            with patch("experiments.complete_grades._run", side_effect=changed):
                with self.assertRaisesRegex(ValueError, "verdict changed"):
                    resume_one(args, folder)

    def test_paired_comparison_excludes_missing_scores_but_keeps_planned_denominator(self):
        rows = [row(t, g, 0.5) for t in ("a", "b") for g in WORKFLOW_GROUPS]
        rows[2].update(cs=1, ru=1, resolved=True)
        rows[-1]["cs"] = None
        stats = summarize(rows, ("a", "b"), SEED, groups=WORKFLOW_GROUPS, pairs=PAIRS)
        pair = stats["contrasts"]["G2-W+ vs G2-W"]
        self.assertEqual(pair["cs"]["matched"], 1)
        self.assertEqual(pair["cs"]["observed"], 0.5)
        self.assertEqual(pair["ru"]["matched"], 0)
        self.assertEqual(pair["is"]["matched"], 2)
        self.assertEqual(pair["is"]["observed"], 0.5)

    def test_original_controls_are_extended_once(self):
        def batch(name, groups):
            tasks = list(load_split(name))
            return dict(split=name, tasks=tasks, rows=[row(t, g) for t in tasks for g in groups])

        formal = batch("formal", ["G0", "G1", "G2", "G2-P"])
        holdout = batch("holdout", ["G1", "G2", "G2-D"])
        direct = dict(stage="direct", **batch("holdout", ["G0"]))
        result = historical(direct, formal, holdout)
        self.assertEqual(result["groups"]["G0"]["planned"], 49)
        self.assertEqual(result["groups"]["G1"]["cs"]["n"], 0)
        direct["rows"].append(direct["rows"][0])
        with self.assertRaisesRegex(ValueError, "exactly one"):
            historical(direct, formal, holdout)

    def test_export_checks_every_task_and_order_before_reading_results(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            tasks = assignments("development")
            save_once(root / "manifest.json", dict(stage="development", protocol=5, tasks=tasks,
                      order=list(tasks), rounds=3, score=True))
            with self.assertRaisesRegex(ValueError, "Missing"):
                export(root)
            for task in tasks:
                (root / f"{task}-G2-W+").mkdir()

            def mock_condition(root, task, group, checks):
                checks["protocol"] = dict(version=5, rounds=3)
                return row(task, group)

            with patch("experiments.workflow_report.condition", side_effect=mock_condition):
                summary = export(root)
            self.assertEqual(summary["groups"]["G2-W+"]["planned"], 5)
            self.assertEqual(summary["contrasts"], {})
