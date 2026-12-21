"""Regression tests for offline sampling, blinded grades and paired reporting."""

from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from experiments.analyze_sweclar import compare, conversion, paired, selection_counts
from experiments.clarification_breakdown import interaction, thresholds, understanding
from experiments.finish_coding import checked_context
from experiments.pilot_status import bounded_difference, no_response, progress, report, supplemental_folder, turn_lengths
from experiments.review_sweclar import condition, worksheet
from experiments.sweclar.batch import run_one, schedule
from experiments.sweclar.build_pilot import STAGE, preflight_spec
from experiments.sweclar.dialogue import clarify
from experiments.sweclar.grade import collect, save_once
from experiments.sweclar.plan import GROUPS, plan
from miniagent.structured import InvalidReply


class AnalysisTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_split_counterbalance_and_exclusion(self):
        for n in range(1, 18):
            folder = self.root / "tasks" / f"SWECLAR-{n:03d}"
            folder.mkdir(parents=True)
            save_once(folder / "environment.json", {"profile": "other" if n == 15 else "python-web"})
        result = plan(self.root, pilot=4, formal=11)
        self.assertEqual(result, plan(self.root, pilot=4, formal=11))
        self.assertFalse(set(result["pilot"]) & set(result["formal"]))
        self.assertNotIn("SWECLAR-013", {**result["pilot"], **result["formal"]})
        self.assertNotIn("SWECLAR-015", {**result["pilot"], **result["formal"]})
        self.assertEqual(set(x[0] for x in result["pilot"].values()), set(GROUPS))

    def test_preflight_does_not_modify_runtime(self):
        original = {"phase_sealed_support": True, "preflight_command": "python -I /public_tests/preflight.py"}
        self.assertEqual(preflight_spec(original)["preflight_command"], STAGE + " && " + original["preflight_command"])
        self.assertNotIn(STAGE, original["preflight_command"])
        direct = dict(original, preflight_command="python -I /opt/sweclar/preflight.py")
        self.assertEqual(preflight_spec(direct), direct)

    def test_collect_rejects_missing_or_conflicting_sources(self):
        inputs = [{"target_ru_id": "a"}, {"target_ru_id": "b"}]
        for request, label, score in zip(inputs, ("correct", "partial"), (1, 0.5)):
            ru = request["target_ru_id"]
            verdict = dict(ru_id=ru, label=label, score=score, reference_conflict=False)
            save_once(self.root / (ru + ".json"), dict(request=request, model="m", prompt="p",
                                                       complete=True, verdict=verdict))
        self.assertEqual(collect(self.root, inputs, "m", "p")["cs"], 0.75)
        with self.assertRaises(ValueError):
            collect(self.root, inputs, "different", "p")
        with self.assertRaises(ValueError):
            collect(self.root, inputs + inputs, "m", "p")
        with self.assertRaises(ValueError):
            save_once(self.root / "a.json", {})
        conflict = {"target_ru_id": "c"}
        save_once(self.root / "c.json", dict(request=conflict, model="m", prompt="p", complete=False,
                                            verdict={"reference_conflict": True}))
        with self.assertRaises(ValueError):
            collect(self.root, [*inputs, conflict], "m", "p")

    def test_paired_differences_and_complete_matrix(self):
        rows = [dict(task="t", group=g, input="abc", settings={}, rounds=1, ru=0.5, cs=float(g == "G2"),
                     resolved=False) for g in GROUPS]
        data = compare(rows, ["t"])
        self.assertEqual(data["paired"]["G2 vs G1"]["cs"], {"mean": 1, "positive": 1, "negative": 0})
        self.assertEqual(paired([1, 1], 7)["bootstrap95"], [1, 1])
        changed = deepcopy(rows)
        changed[2]["input"] = "different"
        for bad in (rows[:-1], rows + rows, changed):
            with self.assertRaises(ValueError):
                compare(bad, ["t"])

    def test_missing_scores_keep_all_tasks_in_bounds(self):
        data = bounded_difference([(0.5, 0.25), (None, 1), (0, None), (None, None)])
        self.assertEqual(data, dict(planned=4, matched=1, observed=0.25, bounds=[-0.6875, 0.3125]))

    def test_two_thresholds_recover_cs_with_equal_task_weights(self):
        rows = {
            ("a", "G1"): dict(scores={"1": 0, "2": 1}, cs=0.5),
            ("a", "G2"): dict(scores={"1": 0.5, "2": 0.5}, cs=0.5),
            ("b", "G1"): dict(scores={"1": 0}, cs=0),
            ("b", "G2"): dict(scores={"1": 1}, cs=1),
            ("c", "G1"): dict(cs=None),
            ("c", "G2"): dict(scores={"1": 1}, cs=1),
        }
        stats = understanding(rows, ["a", "b", "c"], 1)
        self.assertEqual(stats["tasks"], ["a", "b"])
        self.assertEqual(stats["units"], 3)
        self.assertEqual(stats["at_least_partial"]["difference"]["mean"], 0.75)
        self.assertEqual(stats["full"]["difference"]["mean"], 0.25)
        self.assertEqual(stats["cs"]["difference"]["mean"], 0.5)
        with self.assertRaises(ValueError):
            thresholds(dict(scores={"1": 0.3}, cs=0.3))
        with self.assertRaises(ValueError):
            thresholds(dict(scores={"1": 1}, cs=0))
        rows["a", "G1"]["scores"] = {"1": 1, "3": 0}
        with self.assertRaises(ValueError):
            understanding(rows, ["a"], 1)

    def test_interaction_distinguishes_no_questions_from_incomplete(self):
        rows = {("t", "G1"): dict(rounds=0), ("t", "G2"): dict(rounds=2, usage={"question_chars": 6}),
                ("u", "G1"): dict(rounds=None), ("u", "G2"): dict(rounds=1)}
        counts = {"t": {"G1": [], "G2": [2, 4]}}
        stats = interaction(rows, ["t", "u"], counts, 1)
        self.assertEqual(stats["tasks"], ["t"])
        self.assertEqual(stats["question_chars"]["difference"]["mean"], 6)
        counts["t"]["G2"] = [2, 3]
        with self.assertRaises(ValueError):
            interaction(rows, ["t"], counts, 1)

    def test_workflow_exports_only_frozen_message_lengths(self):
        messages = [dict(role="candidate", content="a?"), dict(role="client", content="yes")]
        save_once(self.root / "frozen.json", {"evidence": {"messages": messages}})
        row = dict(rounds=1, usage={"question_chars": 2})
        self.assertEqual(turn_lengths(self.root, row), dict(questions=[2], replies=[3]))
        with self.assertRaises(ValueError):
            turn_lengths(self.root, dict(row, rounds=2))
        with self.assertRaises(ValueError):
            turn_lengths(self.root, dict(row, usage={"question_chars": 1}))

    def test_selection_counts_after_exclusion(self):
        ids = [{"id": k} for k in ("D1", "D2", "D3")]
        for n in (1, 2):
            save_once(self.root / f"question-{n}.json", {"answer": {"candidates": ids}})
        event = dict(preferred="D1", ranked="D3", selected="D3", excluded={"D1": "minor"})
        fallback = dict(event, excluded={"D1": "minor", "D2": "resolved"})
        self.assertEqual(selection_counts(self.root, [event, fallback]),
                         dict(multiple_eligible=1, policy_differences=1))

    def test_blind_sheet_and_observed_denominators(self):
        data = [("task", "G1", 1, "Keep?"), ("task", "G2", 2, "Revert?")]
        sheet, key = worksheet(data, 29)
        self.assertEqual((sheet, key), worksheet(data, 29))
        self.assertTrue(all(set(q) == {"id", "question", "independent_decisions", "notes"} for q in sheet))
        self.assertEqual([q["id"] for q in sheet], [q["id"] for q in key])
        rows = [dict(cs=0.5, ru=None, resolved=None), dict(cs=None, ru=0, resolved=False)]
        stats = condition(rows, [dict(stop="budget", turns=3), dict(stop="invalid_format", turns=0)])
        self.assertEqual((stats["planned"], stats["linked"], stats["resolved"]), (2, 0, 0))
        self.assertEqual(stats["cs"], {"n": 1, "observed_mean": 0.5})
        self.assertEqual(stats["ru"], {"n": 1, "observed_mean": 0})

    def test_terminal_format_failure_is_distinct_from_ready(self):
        def invalid(*args):
            raise InvalidReply("invalid")

        for group in ("G1", "G2-P", "G2"):
            records = {}
            evidence = clarify(group, "task", invalid, None, 3, records.__setitem__)
            self.assertEqual(evidence["messages"], [])
            self.assertEqual(records["dialogue"]["stop"], "invalid_format")
            self.assertEqual(records["dialogue"]["rounds"], 0)
        self.assertIsNone(conversion([])["rate"])
        self.assertEqual(conversion([dict(scores={"a": 1, "b": 1, "c": 0.5}, passes=["a", "c"])]),
                         dict(understood=2, delivered=1, missed=1, rate=0.5))

    def test_grade_existing_answer_even_if_coding_failed(self):
        args = SimpleNamespace(output=self.root, release=self.root, config="cfg", timeout=100, rounds=3,
                               score=True, protocol=2, reuse_first=None)
        folder = self.root / "t-G2"
        def invoke(stage, *_):
            if stage == "pilot":
                folder.mkdir()
                save_once(folder / "audit.json", {})
                return {"exit": 1}
            return {"exit": 0}

        with patch("experiments.sweclar.batch._run", side_effect=invoke) as launch, patch("builtins.print"):
            self.assertFalse(run_one(args, "t", "G2"))
            self.assertFalse(run_one(args, "t", "G2"))
            self.assertEqual([c.args[0] for c in launch.call_args_list], ["pilot", "grade"])

    def test_failure_limit_stops_scheduling(self):
        args = SimpleNamespace(workers=1, only=None, task=None, failure_limit=2)
        with patch("experiments.sweclar.batch.run_one", return_value=False) as launch:
            with self.assertRaisesRegex(SystemExit, "Failure limit"):
                schedule(args, {"a": GROUPS, "b": GROUPS})
            self.assertEqual(launch.call_count, 2)

    def test_two_condition_schedule_preserves_preselected_order(self):
        args = SimpleNamespace(workers=1, only=None, task=None, failure_limit=1)
        with patch("experiments.sweclar.batch.run_one", return_value=True) as launch:
            schedule(args, {"a": ["G1", "G2"], "b": ["G2", "G1"]})
            self.assertEqual([job.args[1:] for job in launch.call_args_list],
                             [("a", "G1"), ("b", "G2"), ("a", "G2"), ("b", "G1")])

    def test_incomplete_pilot_needs_explicit_failures(self):
        import hashlib

        for group in GROUPS:
            folder = self.root / ("t-" + group)
            (folder / "inputs").mkdir(parents=True)
            save_once(folder / "inputs/input.json", {"task": "t"})
            save_once(folder / "prompts.json", {})
            prompts = hashlib.sha256((folder / "prompts.json").read_bytes()).hexdigest()
            save_once(folder / "protocol.json", dict(task="t", group=group, trace=False, prompts_sha256=prompts))
            status = dict(task="t", group=group, complete=False, run={"timeout": True})
            save_once(folder.with_suffix(".status.json"), status)
        data = report([self.root], ["t"])
        self.assertEqual(len(data["rows"]), 4)
        with self.assertRaisesRegex(ValueError, "Protocol 3"):
            report([self.root], ["t"], workflow=True)
        self.assertTrue(all(row["resolved"] is None for row in data["rows"]))
        self.assertEqual(data["contrasts"]["G2 vs G1"]["cs"]["bounds"], [-1, 1])
        with self.assertRaises(ValueError):
            report([self.root, self.root], ["t"])
        folder.with_suffix(".status.json").unlink()
        current = progress([self.root], {"t": GROUPS, "other": GROUPS})
        self.assertEqual(current["started_without_status"], ["t-" + GROUPS[-1]])
        self.assertEqual((current["waiting"], len(current["failed"])), (4, 3))
        with self.assertRaises(FileNotFoundError):
            report([self.root], ["t"])

    def test_network_supplement_excludes_partial_or_successful_calls(self):
        folder = self.root / "t-G1"
        folder.mkdir()
        save_once(folder.with_suffix(".status.json"), dict(group="G1", run={"errors": ["miniagent.transport.APIError"]}))
        stage = dict(error="APIError", tool_calls=0, usage={}, request_settings=[{}])
        save_once(folder / "question-1-error.json", stage)
        self.assertTrue(no_response(folder))
        extra = self.root / "supplement"
        with self.assertRaises(ValueError):
            supplemental_folder(self.root, extra, "t", "G1")
        other = extra / folder.name
        for path in (folder, other):
            (path / "inputs").mkdir(parents=True)
            for name in ("protocol.json", "prompts.json", "inputs/input.json"):
                save_once(path / name, {})
        self.assertEqual(supplemental_folder(self.root, extra, "t", "G1"), other)
        save_once(folder / "question-2-error.json", dict(stage, usage={"prompt": 100}))
        self.assertFalse(no_response(folder))
        with self.assertRaises(ValueError):
            supplemental_folder(self.root, extra, "t", "G1")

    def test_new_coding_requires_original_frozen_evidence(self):
        import hashlib

        run = self.root / "t-G2"
        (run / "inputs").mkdir(parents=True)
        (run / "inputs/prompt.md").write_bytes(b"task")
        save_once(run.with_suffix(".status.json"), dict(task="t", group="G2", complete=False,
                  run={"errors": ["runtime.audit.AuditSchemaError"]}))
        save_once(run / "protocol.json", dict(group="G2", task="t", trace=False,
                  config_sha256=hashlib.sha256(b"{}").hexdigest()))
        save_once(run / "dialogue.json", {"rounds": 0})
        save_once(run / "frozen.json", dict(evidence=dict(public_task="task", messages=[])))
        self.assertEqual(checked_context(run, {})[1]["evidence"]["public_task"], "task")
        with self.assertRaises(ValueError):
            checked_context(run, {"changed": True})
        (run / "G2").mkdir()
        with self.assertRaisesRegex(ValueError, "already started"):
            checked_context(run, {})
