"""Exercise the experimental candidate without Docker, benchmark data or a model API."""

import tempfile
from pathlib import Path
from types import SimpleNamespace

from experiments.sweclar.candidate import branch_prompt, run_branch
from experiments.sweclar.prepare import export
from experiments.sweclar.report import aggregate
from tests.storage_case import StorageCase
from tests.test_core import ScriptedClient, call, completion


class CandidateTests(StorageCase):
    def setUp(self):
        super().setUp()
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        task = self.root / "SWECLAR-013"
        (task / "workspace").mkdir(parents=True)
        (task / "workspace" / "main.py").write_text("pass", encoding="utf-8")
        (task / "evaluation").mkdir()
        (task / "evaluation" / "hidden.py").write_text("secret", encoding="utf-8")
        self.task = task
        self.initial = SimpleNamespace(public_task="Write a program", starter_code_paths=["workspace/main.py"],
                                       attachment_paths=[], public_test_paths=[], visible_requirement_unit_ids=[])
        self.inputs = self.root / "inputs"
        export(task, self.initial, self.inputs)
        self.visible = {"public_task": self.initial.public_task, "messages": []}
        self.branch = {"frozen_context": {"evidence": self.visible}, "audit_questions": [
            {"ru_id": "RU-1", "question": "hidden question", "reference": "private answer"}
        ]}

    def test_reject_paths_outside_public_tree_and_reused_directories(self):
        with self.assertRaises(FileExistsError):
            export(self.task, self.initial, self.inputs)
        for path in ("evaluation/hidden.py", "workspace/../evaluation/hidden.py"):
            self.initial.starter_code_paths = [path]
            with self.assertRaises(ValueError):
                export(self.task, self.initial, self.root / "bad")

    def test_clarification_cannot_modify_files(self):
        client = ScriptedClient([completion(None, [call("a", "{}", "create_file")]),
                                 completion('{"action":"message","message":"What should be printed?"}')])
        result = run_branch(client, self.inputs, self.root / "clarify",
                            group="G2", phase="clarify", context=self.visible)
        self.assertEqual(result["answer"]["action"], "message")
        self.assertIn("PERMISSION_DENIED", str(client.requests[1]["messages"]))
        for group in ("G0", "G3"):
            with self.assertRaises(ValueError):
                branch_prompt(group, "clarify", self.visible)

    def test_audit_and_coding_only_receive_their_own_inputs(self):
        audit = ScriptedClient([completion('{"answers":[{"ru_id":"RU-1","status":"unknown","value":null}]}')])
        run_branch(audit, self.inputs, self.root / "audit", group="G2", phase="audit", context=self.branch)
        self.assertIn("hidden question", str(audit.requests))
        self.assertNotIn("private answer", str(audit.requests))
        create = call("b", '{"path":"new.py","content":"pass"}', "create_file")
        for group in ("G2", "G3"):
            client = ScriptedClient([completion(None, [create]), completion("implemented")])
            work = self.root / group
            run_branch(client, self.inputs, work, group=group, phase="coding", context=self.branch)
            self.assertEqual({p.name for p in work.iterdir()}, {"main.py", "new.py"})
            self.assertNotIn("hidden question", str(client.requests))
            self.assertNotIn("private answer", str(client.requests))
            self.assertEqual("Track each requirement" in str(client.requests), group == "G3")
        self.assertFalse((self.inputs / "workspace" / "new.py").exists())

    def test_reject_modified_starter(self):
        (self.inputs / "workspace" / "main.py").write_text("changed", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Starter input changed"):
            run_branch(ScriptedClient([]), self.inputs, self.root / "G0",
                       group="G0", phase="coding", context=self.branch)


class ReportTests(StorageCase):
    def test_task_weighting_and_lifecycle(self):
        failed = {"resolved": False, "evaluation_incomplete": False, "per_slot_results": {
            "one": {"passed": False, "missing_or_skipped": False}
        }}
        native = {"task_id": "A", "status": "succeeded", "branches": {"coding": {"metrics": failed}}}
        passed = {"task": "B", "metrics": {"resolved": True, "evaluation_incomplete": False,
                                           "per_slot_results": {
                                               str(i): {"passed": True, "missing_or_skipped": False}
                                               for i in range(3)
                                           }}}
        result = aggregate([native, passed])
        self.assertEqual(result["task_pass_rate"], 0.5)
        self.assertEqual(result["ru_pass_rate"], 0.5)
        with self.assertRaises(ValueError):
            aggregate([native, native])
        failed["evaluation_incomplete"] = True
        with self.assertRaises(ValueError):
            aggregate([native])
