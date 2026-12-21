"""Integrity checks for paired results from the new-core snapshot."""

from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from experiments.replication import CORE, SEED, assignments
from experiments.replication_report import (
    MAIN_COMMIT, MODEL, check_plan, provenance, request_count, summarize_pairs,
)
from experiments import replication_snapshot as snapshot
from experiments.sweclar.grade import save_once


class ReplicationReportTests(unittest.TestCase):
    def test_snapshot_rejects_overlay_replacement_and_manifest_drift(self):
        with patch.object(snapshot, "archive", side_effect=[{"core.py": b"x"}, {"core.py": b"y"}]):
            with self.assertRaisesRegex(ValueError, "replace"):
                snapshot.build("formal")
        with patch.object(snapshot, "archive", return_value={}):
            with self.assertRaisesRegex(ValueError, "recorded experiment"):
                snapshot.build("dev")

    def test_snapshot_requires_a_new_directory(self):
        with TemporaryDirectory() as tmp, patch.object(snapshot, "build", return_value={"a/b": b"fixed"}):
            target = Path(tmp) / "existing"
            target.mkdir()
            with self.assertRaises(FileExistsError):
                snapshot.materialize("formal", target)
            self.assertFalse(list(target.iterdir()))

    def test_plan_requires_exact_order_and_whole_interview_budget(self):
        stage = "refresh-main"
        tasks = assignments(stage)
        plan = dict(tasks=tasks, order=list(tasks), stage=stage, protocol=5, rounds=3, score=True, timeout=1800)
        self.assertEqual(check_plan(plan), tasks)
        for override in (dict(rounds=4), dict(protocol=2), dict(timeout=1200), dict(score=False),
                         dict(stage="comparison"), dict(order=list(reversed(tasks))), dict(tasks={})):
            with self.assertRaises(ValueError):
                check_plan(dict(plan, **override))

    def test_manifest_and_code_must_match_the_frozen_snapshot(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            file = "experiments/replication.py"
            (root / "experiments").mkdir()
            (root / file).write_bytes(b"example")
            sha = sha256(b"example").hexdigest()
            save_once(root / "snapshot.json", dict(main=MAIN_COMMIT, experiment="demo", files={file: sha}))
            save_once(root / "replication.json", dict(seed=SEED, version="0.6.6", launcher=sha))
            manifest = dict(inputs={file: sha})
            self.assertEqual(provenance(root, root, manifest)["core"], MAIN_COMMIT)
            with self.assertRaisesRegex(ValueError, "Incorrect source"):
                provenance(root, root, dict(inputs={file: "mismatch"}))
            (root / file).write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "snapshot"):
                provenance(root, root, manifest)

    def test_check_even_incomplete_request_settings(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            req = dict(model=MODEL, reasoning_effort="high", max_completion_tokens=16384)
            save_once(root / "question-1.json", dict(request_settings=[req, req]))
            save_once(root / "audit-error.json", dict(request_settings=[req]))
            self.assertEqual(request_count(root, "G1"), 3)
            save_once(root / "G1.json", dict(request_settings=[dict(req, model="other")]))
            with self.assertRaisesRegex(ValueError, "Candidate model"):
                request_count(root, "G1")

    def test_missing_and_scheduled_denominators_stay_separate(self):
        rows = [dict(task=t, group=g, cs=(1 if g == "G2-W+" else 0.5), ru=None, resolved=None, rounds=1)
                for t in "abc" for g in CORE]
        rows[0]["cs"] = None
        rows[-1]["resolved"] = True
        stats = summarize_pairs(rows, list("abc"), CORE)
        delta = stats["contrasts"]["G2-W+ vs G1"]
        self.assertEqual(delta["cs"]["matched"], 2)
        self.assertEqual(delta["cs"]["matched_bootstrap95"], [0.5, 0.5])
        self.assertEqual(delta["ru"]["matched"], 0)
        self.assertIsNone(delta["ru"]["observed"])
        self.assertAlmostEqual(delta["is"]["observed"], 1 / 3)
        self.assertEqual(stats["groups"]["G2-W+"]["planned"], 3)
        with self.assertRaisesRegex(ValueError, "exactly one row"):
            summarize_pairs(rows + [rows[0]], list("abc"), CORE)
