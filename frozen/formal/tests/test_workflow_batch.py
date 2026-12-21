from pathlib import Path
from collections import Counter
from tempfile import TemporaryDirectory
from threading import Barrier, Lock
from types import SimpleNamespace
import unittest

from experiments.sweclar.grade import read, save_once
from unittest.mock import patch

from experiments.resume_workflow import PacedRun, target
from experiments.sweclar.candidate import branch_prompt
from experiments.sweclar.plan import WORKFLOW_GROUPS, load_split, protocol_groups
from experiments.sweclar.workflow_batch import assignments, freeze, schedule
from miniagent.clarification.prompts import FOCUSED_WORKFLOW, WORKFLOW_STRUCTURED


class WorkflowBatchTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.args = SimpleNamespace(output=self.root, workers=16, seconds=300, ramp=0, failure_limit=4)
        output = patch("builtins.print")
        output.start()
        self.addCleanup(output.stop)

    def test_transport_pacing_has_a_floor_ceiling_and_neutral_zone(self):
        self.assertEqual([target(16, n, 16) for n in (0, 1, 2, 3, 12)], [16, 16, 16, 12, 12])
        self.assertEqual([target(12, n, 16) for n in (0, 1, 2, 3)], [14, 14, 12, 8])
        self.assertEqual(target(8, 6, 16), 8)
        self.assertEqual(target(4, 7, 4), 4)

    def test_pacing_counts_audit_interruptions_once_and_ignores_grading(self):
        runner = PacedRun(16)
        for index in range(24):
            folder = self.root / f"t{index}-G1"
            folder.mkdir()
            save_once(folder.with_suffix(".status.json"), dict(run={"exit": 0}, grade={"exit": 1}))
            if index < 3:
                for name in ("audit", "G1"):
                    save_once(folder / f"{name}-error.json", {"error": "APIError"})
            with patch("experiments.resume_workflow.run_one", return_value=False):
                self.assertFalse(runner(self.args, f"t{index}", "G1"))
            if index == 11:
                self.assertEqual(self.args.workers, 12)
        self.assertEqual(self.args.workers, 14)
        self.assertEqual(len(list(self.root.glob("pace-*.json"))), 2)

    def test_preselected_repeated_comparisons_are_balanced_and_disjoint(self):
        tasks = assignments("comparison")
        self.assertEqual(list(tasks.items()), list(assignments("comparison").items()))
        self.assertEqual(len(tasks), 49)
        self.assertTrue(all(set(groups) == set(WORKFLOW_GROUPS) for groups in tasks.values()))
        self.assertTrue(set(tasks).isdisjoint(assignments("development")))
        self.assertEqual(assignments("development"), {t: ["G2-W+"] for t in load_split("pilot")})
        for split in ("formal", "holdout"):
            for index in range(3):
                counts = Counter(tasks[t][index] for t in load_split(split))
                self.assertEqual(set(counts), set(WORKFLOW_GROUPS))
                self.assertLessEqual(max(counts.values()) - min(counts.values()), 1)

    def test_only_the_interview_changes(self):
        self.assertEqual(protocol_groups(5), WORKFLOW_GROUPS)
        self.assertNotIn("G2-W+", protocol_groups(3))
        ctx = dict(public_task="A task", messages=[], decisions={})
        old = branch_prompt("G2", "clarify", ctx, structured=WORKFLOW_STRUCTURED)
        self.assertEqual(branch_prompt("G2-W", "clarify", ctx), old)
        self.assertEqual(branch_prompt("G2-W+", "clarify", ctx), (FOCUSED_WORKFLOW, old[1]))
        self.assertTrue(FOCUSED_WORKFLOW.startswith(old[0]))
        self.assertNotEqual(old[0], FOCUSED_WORKFLOW)
        frozen = dict(frozen_context=dict(evidence=ctx), audit_questions=[])
        for phase in ("coding", "audit"):
            self.assertEqual(len({branch_prompt(g, phase, frozen) for g in WORKFLOW_GROUPS}), 1)

    def test_frozen_batch_allows_new_concurrency_but_rejects_changed_inputs(self):
        args = self.args
        args.output = self.root / "results"
        args.output.mkdir()
        args.config = self.root / "config"
        args.config.write_bytes(b"{}")
        args.stage, args.timeout, args.rounds, args.protocol, args.score = "development", 1800, 3, 5, True
        catalog = self.root / "catalog"
        tasks = assignments(args.stage)
        save_once(catalog, {"tasks": tasks})
        with patch.dict("os.environ", SWECLAR_RUNTIME_CATALOG=str(catalog)):
            freeze(args, tasks)
            args.workers = 24
            freeze(args, tasks)
            with self.assertRaisesRegex(ValueError, "frozen"):
                freeze(args, dict(reversed(list(tasks.items()))))
            args.config.write_bytes(b'{"change": true}')
            with self.assertRaisesRegex(ValueError, "frozen"):
                freeze(args, tasks)

    def test_direct_runs_exactly_the_missing_19_with_sixteen_workers(self):
        tasks = assignments("direct")
        self.assertEqual(list(tasks), list(load_split("holdout")))
        self.assertEqual(len(tasks), 19)
        barrier = Barrier(16, timeout=10)
        first = set(list(tasks)[:16])
        seen = []

        def launch(args, task, group):
            seen.append((task, group))
            if task in first:
                barrier.wait()
            return True

        schedule(self.args, tasks, launch=launch)
        self.assertCountEqual(seen, [(t, "G0") for t in tasks])
        self.assertEqual(read(next(self.root.glob("end-*.json")))["peak"], 16)

    def test_order_resume_and_no_concurrent_jobs_on_same_task(self):
        tasks = {t: ["A", "B"] for t in "abc"}
        (self.root / "a-A").mkdir()
        save_once(self.root / "a-A.status.json", dict(task="a", group="A", complete=False))
        calls, active, lock = [], set(), Lock()

        def launch(args, task, group):
            with lock:
                self.assertNotIn(task, active)
                active.add(task)
                calls.append((task, group))
            with lock:
                active.remove(task)
            return True

        schedule(self.args, tasks, launch=launch)
        self.assertEqual([g for t, g in calls if t == "a"], ["B"])
        for task in "bc":
            self.assertEqual([g for t, g in calls if t == task], ["A", "B"])

    def test_stop_does_not_reroll_failed_jobs(self):
        self.args.workers = 1
        jobs = []
        with self.assertRaises(SystemExit):
            schedule(self.args, assignments("direct"), launch=lambda _, t, g: jobs.append((t, g)))
        self.assertEqual(len(jobs), 4)
        (self.root / "PAUSE").touch()
        with self.assertRaises(SystemExit):
            schedule(self.args, assignments("direct"), launch=lambda *_: self.fail("paused"))
