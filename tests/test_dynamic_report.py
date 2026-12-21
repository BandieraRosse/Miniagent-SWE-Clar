import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from experiments.dynamic_report import check_interruption, contrast, decision_turn, export, replay, summarize
from experiments.pilot_status import turn_lengths
from experiments.resume_dynamic import pending_jobs, resume
from experiments.sweclar.grade import save_once
from experiments.sweclar.plan import DYNAMIC_GROUPS, dynamic_plan, load_split, plan
from miniagent.clarification.controller import Interview
from tests.test_clarification import option


class DynamicReportTests(unittest.TestCase):
    def test_resume_preserves_previous_verdict_even_when_a_new_one_exists(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "grading").mkdir()
            saved = folder / "grading/RU-001.json"
            save_once(saved, {"score": 0.5})
            save_once(folder / "grading/RU-002.json", {"score": 1})
            files = {"RU-001": hashlib.sha256(saved.read_bytes()).hexdigest()}
            status = dict(record_type="reconstructed_interruption",
                          grade=dict(interrupted_by_user=True, saved_before_pause=1, verdict_sha256=files))
            check_interruption(folder, status)
            files["RU-001"] = "wrong"
            with self.assertRaisesRegex(ValueError, "changed"):
                check_interruption(folder, status)
            files.clear()
            with self.assertRaisesRegex(ValueError, "Invalid interruption"):
                check_interruption(folder, status)

    def test_network_report_is_separate_and_checks_the_complete_supplement(self):
        with TemporaryDirectory() as tmp:
            main, extra = Path(tmp) / "original", Path(tmp) / "extra"
            tasks = {"t": list(DYNAMIC_GROUPS)}
            split = "experiments/sweclar/dynamic.json"
            path = Path(__file__).resolve().parents[1] / split
            for base in (main, extra):
                base.mkdir()
                save_once(base / "manifest.json", dict(protocol=4, score=True, tasks=tasks,
                          inputs={split: hashlib.sha256(path.read_bytes()).hexdigest()}))
                for group in (DYNAMIC_GROUPS if base == main else ["G1"]):
                    folder = base / ("t-" + group)
                    (folder / "inputs").mkdir(parents=True)
                    save_once(folder / "prompts.json", {})
                    save_once(folder / "inputs/input.json", {})
                    prompts = hashlib.sha256((folder / "prompts.json").read_bytes()).hexdigest()
                    save_once(folder / "protocol.json", dict(task="t", group=group, trace=False,
                              version=4, rounds=3, prompts_sha256=prompts))
                    run = {}
                    if base == main and group == "G1":
                        run["errors"] = ["miniagent.transport.APIError"]
                        save_once(folder / "question-1-error.json", dict(error="APIError", tool_calls=0,
                                  usage={}, request_settings=[{}]))
                    save_once(folder.with_suffix(".status.json"), dict(task="t", group=group, complete=False, run=run))
            with patch("experiments.dynamic_report.load_split", return_value=tasks):
                original = export(main, "holdout")
                recovered = export(main, "holdout", extra)
                self.assertTrue(recovered["sensitivity"])
                self.assertEqual(len(recovered["supplemental_rows"]), 1)
                self.assertEqual(len(recovered["supplemental_rows"][0]["attempts"]), 2)
                self.assertEqual(original, export(main, "holdout"))
                (extra / "unscheduled").mkdir()
                with self.assertRaisesRegex(ValueError, "Unexpected extra"):
                    export(main, "holdout", extra)

    def test_promotion_can_leave_the_static_winner_unchanged(self):
        interview = Interview(3, dynamic=True)
        core = option(1)
        interview.propose(dict(candidates=[core, option(2, "risk")], preferred="D1", resolved=[]))
        interview.answer("No")
        candidate = dict(candidates=[core, option(3, "behavior")], preferred="D3", resolved=[])
        event = dict(revisited=["D1"], excluded={}, selected="D1", static="D1")
        turn = decision_turn(interview, candidate, event)
        self.assertTrue(turn["promoted"])
        self.assertEqual(turn["eligible"], 2)
        self.assertFalse(turn["switched"])
        self.assertEqual(interview.propose(candidate), core)

    def test_resume_rejects_in_flight_or_out_of_order_condition(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            tasks = {"a": DYNAMIC_GROUPS}
            (root / "a-G2").mkdir()
            with self.assertRaisesRegex(ValueError, "Running"):
                pending_jobs(root, tasks)
            save_once(root / "a-G2.status.json", dict(task="a", group="G2", complete=True))
            with self.assertRaisesRegex(ValueError, "schedule"):
                pending_jobs(root, tasks)

    def test_resume_keeps_completed_and_failed_conditions_and_task_order(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            args = SimpleNamespace(output=root, failure_limit=3)
            tasks = {key: DYNAMIC_GROUPS for key in "abcdef"}
            for task in "ab":
                (root / f"{task}-G1").mkdir()
                save_once(root / f"{task}-G1.status.json", dict(task=task, group="G1", complete=task == "a"))
            with patch("experiments.resume_dynamic.run_one", return_value=True) as run:
                resume(args, tasks, workers=4)
            for task in tasks:
                order = [c.args[2] for c in run.call_args_list if c.args[1] == task]
                self.assertEqual(order, list(DYNAMIC_GROUPS)[int(task in "ab"):])

    def test_fixed_independent_groups_and_sampling(self):
        first, second, holdout = map(load_split, ("dev1", "dev2", "holdout"))
        self.assertEqual(list(first), list(load_split("pilot")))
        self.assertEqual(list(first), list(second))
        self.assertTrue(all(first[t][0] != second[t][0] for t in first))
        self.assertEqual(len(holdout), 19)
        self.assertFalse(set(holdout) & (set(first) | set(load_split("formal")) | {"SWECLAR-013"}))
        for tasks in (first, second, holdout):
            self.assertTrue(all(sorted(v) == sorted(DYNAMIC_GROUPS) for v in tasks.values()))

    def test_reproducible_rotation_on_previously_unused_tasks(self):
        with TemporaryDirectory() as tmp:
            data = Path(tmp)
            for i in range(1, 15):
                folder = data / "tasks" / f"SWECLAR-{i:03d}"
                folder.mkdir(parents=True)
                save_once(folder / "environment.json", {"profile": "python-web"})
            before = plan(data, pilot=3, formal=4)
            result = dynamic_plan(data, before)
            self.assertEqual(len(result["holdout"]), 6)
            self.assertEqual(result, dynamic_plan(data, before))
            self.assertEqual({v[0] for v in result["dev1"].values()}, set(DYNAMIC_GROUPS))
            before["formal"][next(iter(before["formal"]))] = []
            with self.assertRaises(ValueError):
                dynamic_plan(data, before)

    def test_missing_does_not_become_zero_except_for_task_pass_count(self):
        rows = [dict(task="t", group=g, cs=0.5, ru=None, resolved=None, rounds=2) for g in DYNAMIC_GROUPS]
        rows[-1].update(ru=1, resolved=True)
        result = summarize(rows, ["t"], 23)
        diff = result["contrasts"]["G2-D vs G1"]
        self.assertEqual(diff["ru"]["bounds"], [0, 1])
        self.assertEqual(diff["ru"]["matched"], 0)
        self.assertIsNone(diff["ru"]["observed"])
        self.assertEqual(diff["is"]["observed"], 1)
        with self.assertRaises(ValueError):
            summarize(rows + rows, ["t"], 23)

    def test_intervals_only_on_complete_pairs(self):
        self.assertEqual(contrast([(1, 0), (1, 0)], 42)["bootstrap95"], [1, 1])
        partial = contrast([(1, 0), (1, 1), (None, 1)], 42)
        self.assertNotIn("bootstrap95", partial)
        self.assertEqual((partial["matched"], partial["wins"], partial["ties"]), (2, 1, 1))

    def test_workflow_counts_sent_text_and_replays_unmodified_proposal(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            plan_data = dict(candidates=[option(1, question="Keep? ")], preferred="D1", resolved=[])
            interview = Interview(3, workflow_first=True)
            interview.propose(plan_data)
            interview.answer("No")
            save_once(folder / "question-1.json", {"answer": plan_data})
            save_once(folder / "exchange-1.json", {"question": "Keep?", "reply": "No"})
            save_once(folder / "dialogue.json", dict(events=interview.events, decisions=interview.state))
            save_once(folder / "frozen.json", dict(evidence=dict(messages=interview.messages)))
            row = dict(rounds=1, usage={"question_chars": 5})
            self.assertEqual(turn_lengths(folder, row, verify_exchanges=True), dict(questions=[5], replies=[2]))
            replay(folder, "G2-W+", 1)
            (folder / "exchange-1.json").write_text('{"question":"Drop?","reply":"No"}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "one sent"):
                turn_lengths(folder, row, verify_exchanges=True)
            with self.assertRaisesRegex(ValueError, "one sent"):
                replay(folder, "G2-W+", 1)

    def test_replay_validates_the_actual_response_and_dynamic_choice(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            interview = Interview(3, dynamic=True)
            for i, risk in enumerate((2, 3), 1):
                plan_data = dict(candidates=[option(1), option(risk, "risk")], resolved=[], preferred="D1")
                selected = interview.propose(plan_data)
                save_once(folder / f"question-{i}.json", {"answer": plan_data})
                save_once(folder / f"exchange-{i}.json", {"question": selected["question"], "reply": "No"})
                interview.answer("No")
            save_once(folder / "dialogue.json", dict(events=interview.events, decisions=interview.state))
            save_once(folder / "frozen.json", dict(evidence=dict(messages=interview.messages)))
            turns = []
            result = replay(folder, "G2-D", 2, turns=turns)
            self.assertEqual((result["dynamic_switches"], result["revisited_turns"]), (1, 1))
            self.assertEqual([t["promoted"] for t in turns], [False, True])
            self.assertTrue(turns[1]["switched"])
            with self.assertRaises(ValueError):
                replay(folder, "G2", 2)
