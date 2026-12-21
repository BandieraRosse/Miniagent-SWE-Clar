"""Exercise terminal and benchmark policy without calling an external model."""

import json
import unittest
from unittest.mock import patch

from experiments.sweclar.candidate import branch_prompt
from miniagent.clarification.controller import Interview
from miniagent.clarification.prompts import STRICT_STRUCTURED, WORKFLOW_STRUCTURED, request_text
from miniagent.structured import parse_object
from tests import test_cli_interaction as cli
from tests.test_cli import completion


def option(number, impact="core", **changes):
    return dict({"id": f"D{number}", "kind": "choice", "scenario": f"save {number}", "evidence": "save.py",
                 "outcomes": ["keep", "discard"], "impact": impact, "workflows": ["save"], "cost": "short",
                 "question": f"Keep record {number}?"}, **changes)


def plan(*choices, resolved=None):
    return {"candidates": list(choices), "preferred": choices[0]["id"] if choices else None,
            "resolved": resolved or []}


class PolicyTests(unittest.TestCase):
    def test_dynamic_rechecks_deferred_core_after_a_risk(self):
        interview = Interview(3, dynamic=True)
        core, risk = option(1), option(2, "risk")
        self.assertEqual(interview.state, Interview(3).state)
        self.assertEqual(interview.propose(plan(core, risk)), risk)
        interview.answer("No")
        self.assertEqual(interview.state["review"]["D1"]["status"], "deferred")
        self.assertEqual(interview.state["review"]["D2"]["status"], "asked")
        self.assertEqual(interview.propose(plan(core, option(3, "risk"),
                                                resolved=[dict(id="D2", reply=1, quote="No")])), core)
        self.assertEqual(interview.events[-1]["static"], "D3")
        self.assertEqual(interview.events[-1]["revisited"], ["D1"])
        self.assertNotIn("D2", interview.state["review"])
        interview.answer("Only some")
        follow = option(1, question="Keep old records as well?")
        self.assertEqual(interview.propose(plan(follow, option(4, "risk")))["id"], "D4")
        self.assertEqual(interview.state["review"]["D1"]["status"], "partial")

    def test_deferred_never_replays_absent_or_resolved_question(self):
        for next_plan in (plan(), plan(option(1), resolved=[dict(id="D1", reply=1, quote="both")])):
            interview = Interview(3, dynamic=True)
            interview.propose(plan(option(1), option(2, "risk")))
            interview.answer("keep both")
            self.assertIsNone(interview.propose(next_plan))
            self.assertEqual(interview.remaining, 2)
        with self.assertRaises(ValueError):
            Interview(1, model_choice=True, dynamic=True)

    def test_dynamic_promotes_old_core_on_last_turn_only_if_still_core(self):
        for budget, impact, expected in [(3, "core", "D3"), (2, "core", "D2"), (2, "behavior", "D3")]:
            interview = Interview(budget, dynamic=True)
            interview.propose(plan(option(1), option(2)))
            interview.answer("yes")
            self.assertEqual(interview.propose(plan(option(2, impact), option(3, "risk")))["id"], expected)

    def test_dynamic_only_changes_follow_up_clarification(self):
        ctx = dict(public_task="brief", messages=[], decisions=Interview(3).state)
        def prompt(group, phase="clarify"):
            data = ctx if phase == "clarify" else dict(frozen_context={"evidence": ctx}, audit_questions=[])
            return branch_prompt(group, phase, data, structured=STRICT_STRUCTURED)
        self.assertEqual(prompt("G2"), prompt("G2-D"))
        ctx["messages"] = [dict(role="candidate", content="ok?"), dict(role="client", content="yes")]
        ctx["decisions"]["review"] = {"D1": {"status": "deferred"}}
        self.assertNotEqual(prompt("G2"), prompt("G2-D"))
        for phase in ("audit", "coding"):
            self.assertEqual(prompt("G2", phase), prompt("G2-D", phase))
            self.assertNotIn("deferred", prompt("G2-D", phase)[1])

    def test_only_one_object_is_allowed(self):
        self.assertEqual(parse_object('```json\n{"a":1}\n```'), {"a": 1})
        for data in ("[]", "other {}", "{}{}", '{"a":1,"a":2}'):
            with self.assertRaises(ValueError):
                parse_object(data)

    def test_same_candidates_different_selection(self):
        data = plan(option(2), option(1, "risk", cost="detailed"))
        for model, expected in [(True, "D2"), (False, "D1")]:
            interview = Interview(1, model_choice=model)
            self.assertEqual(interview.propose(data)["id"], expected)
            self.assertEqual(interview.events[0]["ranked"], "D1")
            with self.assertRaises(ValueError):
                interview.propose(data)
            interview.answer("Keep all")
            self.assertEqual(interview.stop, "budget")
            self.assertEqual(interview.remaining, 0)
            with self.assertRaises(ValueError):
                interview.propose(data)
            with self.assertRaises(ValueError):
                interview.answer("no")

    def test_workflow_priority_only_for_material_missing_contracts(self):
        risk = option(1, "risk")
        gap = option(2, "core", kind="missing", outcomes=[])
        self.assertEqual(Interview(3).propose(plan(risk, gap)), risk)
        self.assertEqual(Interview(3, workflow_first=True).propose(plan(risk, gap)), gap)
        self.assertEqual(Interview(3, workflow_first=True).propose(plan(risk, dict(gap, impact="behavior"))), risk)
        interview = Interview(3, workflow_first=True)
        interview.propose(plan(risk, gap))
        interview.answer("A settled outcome.")
        self.assertEqual(interview.propose(plan(risk, gap)), risk)

    def test_workflow_prompt_never_changes_baseline_or_downstream(self):
        ctx = {"public_task": "test", "messages": []}
        for group in ("G1", "G2"):
            for phase in ("clarify", "audit", "coding"):
                context = ctx if phase == "clarify" else {"frozen_context": {"evidence": ctx}, "audit_questions": []}
                original = branch_prompt(group, phase, context, structured=STRICT_STRUCTURED)
                updated = branch_prompt(group, phase, context, structured=WORKFLOW_STRUCTURED)
                self.assertEqual(original != updated, group == "G2" and phase == "clarify")

    def test_all_tiebreakers_and_missing_contract(self):
        wide = ["save", "edit"]
        self.assertIsNotNone(Interview(3).propose(plan(option(1, outcomes=["a", "b", "c"]))))
        self.assertEqual(Interview(3).propose(plan(option(1), option(2, workflows=wide, cost="detailed")))["id"], "D2")
        self.assertEqual(Interview(3).propose(plan(option(1, cost="detailed"), option(2)))["id"], "D2")
        self.assertEqual(Interview(3).propose(plan(option(2), option(1, kind="missing", outcomes=[])))["id"], "D1")

    def test_stop_without_asking(self):
        for data, reason in [(plan(), "ready"), (plan(option(1, "minor")), "filtered")]:
            interview = Interview(2)
            self.assertIsNone(interview.propose(data))
            self.assertEqual(interview.stop, reason)
            self.assertEqual(interview.remaining, 2)

    def test_numbered_quotes_and_duplicate_filter(self):
        interview = Interview(3)
        interview.propose(plan(option(1), option(2)))
        interview.answer("keep both")
        payload = json.loads(request_text("save", interview.messages, 2, interview.state))
        self.assertEqual(payload["messages"][1]["reply"], 1)
        self.assertNotIn("reply", interview.messages[1])
        resolved = [{"id": "D2", "reply": 2, "quote": "keep both"}]
        data = plan(option(2), option(3, question=" KEEP  record 1？"), resolved=resolved)
        self.assertIsNone(interview.propose(data))
        self.assertEqual(interview.resolved["D2"]["reply"], 1)
        self.assertEqual(interview.resolved["D2"]["original_reply"], 2)
        self.assertEqual(interview.events[-1]["excluded"], {"D2": "resolved", "D3": "duplicate"})

    def test_invalid_or_ambiguous_evidence(self):
        interview = Interview(3)
        for i in (1, 2):
            interview.propose(plan(option(i)))
            interview.answer("ok")
        for quote in ("ok", "fabricated"):
            with self.assertRaises(ValueError):
                interview.propose(plan(resolved=[{"id": "D1", "reply": 3, "quote": quote}]))
            self.assertFalse(interview.resolved)

    def test_partial_answer_can_lead_to_a_distinct_followup(self):
        interview = Interview(2)
        interview.propose(plan(option(1)))
        interview.answer("Only for active accounts")
        next_question = option(1, question="Should archived accounts be untouched?")
        self.assertEqual(interview.propose(plan(next_question)), next_question)
        self.assertEqual(interview.remaining, 1)

    def test_malformed_is_not_ready(self):
        for data in [{}, plan(option(1), option(1)), plan(*(option(i) for i in range(1, 5))),
                     plan(option(1, outcomes=["keep", "KEEP"])), plan(option(1, impact="unknown")),
                     plan(option(1, question="x" * 601)), dict(plan(option(1)), preferred="D9")]:
            interview = Interview(3)
            with self.assertRaises(ValueError):
                interview.propose(data)
            self.assertIsNone(interview.stop)

    def test_identical_prompts_and_frozen_projection(self):
        ctx = {"public_task": "test", "messages": [], "remaining": 1,
               "decisions": {"known": {"D1": "private-draft"}}}
        self.assertEqual(branch_prompt("G2-P", "clarify", ctx), branch_prompt("G2", "clarify", ctx))
        self.assertNotIn("private-draft", str(branch_prompt("G1", "clarify", ctx)))
        frozen = {"frozen_context": {"evidence": ctx}, "audit_questions": []}
        for phase in ("coding", "audit"):
            prompts = [branch_prompt(g, phase, frozen) for g in ("G0", "G1", "G2-P", "G2")]
            self.assertEqual(len(set(prompts)), 1)
            self.assertNotIn("private-draft", str(prompts))


class TerminalTests(unittest.TestCase):
    def setUp(self):
        self.case = cli.CLIInteractionTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)

    def test_read_only_interview_then_original_permissions(self):
        data = plan(option(2), option(1, "risk"))
        replies = [cli.create_call("a", "forbidden.txt"), completion(json.dumps(data)),
                   cli.create_call("b", "created.txt"), completion("finished")]
        status, out, requests, _ = self.case.invoke("/clarify Save records\nKeep both\n/quit\n",
                                                    replies, ["--max-questions", "1"])
        self.assertEqual(status, 0)
        self.assertFalse((self.case.workspace / "forbidden.txt").exists())
        self.assertTrue((self.case.workspace / "created.txt").exists())
        self.assertIn("PERMISSION_DENIED", str(requests[1]["messages"]))
        final = requests[2]["messages"][-1]["content"]
        self.assertIn("Keep record 1?", final)
        self.assertIn("Keep both", final)
        self.assertIn('我的答复 1  "Keep both"', final)
        self.assertNotIn('"role": "candidate"', out)
        self.assertNotIn("Keep record 2?", final)
        self.assertNotIn("Keep record 2?", out)

    def test_cancel_prevents_implementation(self):
        replies = [completion(json.dumps(plan(option(1))))]
        _, out, requests, _ = self.case.invoke("task\n/stop\n/quit\n", replies, ["--clarify"])
        self.assertEqual(len(requests), 1)
        self.assertIn("已取消", out)

    def test_no_question_only_arms_one_task(self):
        replies = [completion(json.dumps(plan())), completion("ok"), completion("ok")]
        with patch("miniagent.cli.Terminal.ask", side_effect=AssertionError):
            _, _, requests, _ = self.case.invoke("/clarify\nfirst\nsecond\n/quit\n", replies)
        self.assertEqual([r["messages"][-1]["content"] for r in requests[1:]], ["first", "second"])

    def test_failure_never_silently_delivers(self):
        replies = [completion("not a plan"), completion("still invalid")]
        status, _, requests, _ = self.case.invoke("", replies, ["--clarify", "-p", "save"])
        self.assertEqual(status, 1)
        self.assertEqual(len(requests), 2)

    def test_dynamic_terminal_revisits_without_handing_off_drafts(self):
        proposals = [plan(option(1), option(2, "risk")), plan(option(3, "risk"), option(1))]
        replies = [completion(json.dumps(p)) for p in proposals] + [completion("done")]
        status, _, requests, _ = self.case.invoke("/clarify save\nno\nyes\n/quit\n", replies,
                                                   ["--clarify-policy", "dynamic", "--max-questions", "2"])
        self.assertEqual(status, 0)
        self.assertIn("deferred", requests[1]["messages"][-1]["content"])
        last = requests[-1]["messages"][-1]["content"]
        self.assertIn("Keep record 1?", last)
        self.assertNotIn("Keep record 3?", last)

    def test_repair_does_not_consume_a_question(self):
        replies = [completion("{}"), completion(json.dumps(plan(option(1)))), completion("done")]
        status, out, requests, _ = self.case.invoke("/clarify save\nyes\n/quit\n", replies,
                                                    ["--max-questions", "1"])
        self.assertEqual(status, 0)
        self.assertIn("问题 1/1", out)
        self.assertIn("yes", requests[2]["messages"][-1]["content"])
        self.assertNotIn("corrected JSON", str(requests[2]))

    def test_secret_redaction_and_history(self):
        replies = [completion("earlier"), completion(json.dumps(plan(option(1)))), completion("done")]
        _, out, requests, _ = self.case.invoke("prior task\n/clarify save\ntest-secret-key\n/quit\n",
                                                replies, ["--max-questions", "1", "--no-save"])
        self.assertIn("prior task", requests[1]["messages"][-1]["content"])
        self.assertNotIn("test-secret-key", str(requests))
        self.assertNotIn("test-secret-key", out)
