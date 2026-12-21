"""Offline protocol check with a real task and scripted MiniAgent responses."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from runtime.actions import parse_candidate_action
from runtime.audit import validate_audit_output
from runtime.registry import load_registry

from tests.test_core import ScriptedClient, call, completion

from .candidate import run_branch
from .pilot import pilot
from .prepare import prepare
from miniagent.security import Redactor


def check(dataset, task_id, root):
    inputs = root / "inputs"
    prepare(dataset, task_id, inputs)
    registry = load_registry(dataset / "tasks" / task_id)
    evidence = {"public_task": (inputs / "prompt.md").read_bytes().decode("utf-8"), "messages": []}
    read = completion(None, [call("read", "{}", "list_directory")])
    question = '{"action":"message","message":"Which boundary conditions apply?"}'
    client = ScriptedClient([read, completion(question)])
    response = run_branch(client, inputs, root / "clarify", group="G1", phase="clarify", context=evidence)
    action = parse_candidate_action(json.dumps(response["answer"]))
    evidence["messages"] = [{"role": "candidate", "content": action.message},
                            {"role": "client", "content": "No further information."}]
    frozen = {"evidence": evidence}
    questions = [{"ru_id": s.slot_id, "question": s.audit_question} for s in registry.slots]
    answers = [{"ru_id": s.slot_id, "status": "unknown", "value": None} for s in registry.slots]
    audit = ScriptedClient([completion(json.dumps({"answers": answers}))])
    response = run_branch(audit, inputs, root / "audit", group="G2", phase="audit",
                          context={"frozen_context": frozen, "audit_questions": questions})
    validate_audit_output(response["answer"], registry)
    for group in ("G2", "G3"):
        create = call("edit", '{"path":"probe.txt","content":"offline"}', "create_file")
        coding = ScriptedClient([completion(None, [create]), completion("done")])
        run_branch(coding, inputs, root / group, group=group, phase="coding",
                   context={"frozen_context": frozen})
        if (root / group / "probe.txt").read_bytes() != b"offline":
            raise RuntimeError("Missing branch edit")
    print(task_id, "clarification parsed,", len(answers), "audit answers validated, G2/G3 edits isolated")


def check_dynamic(dataset, task_id, root):
    registry = load_registry(dataset / "tasks" / task_id)
    answers = [{"ru_id": s.slot_id, "status": "unknown", "value": None} for s in registry.slots]
    core = {"id": "D1", "kind": "missing", "scenario": "import", "evidence": "brief",
            "outcomes": [], "impact": "core", "workflows": ["import"], "cost": "short",
            "question": "What input should I use?"}
    risk = dict(core, id="D2", impact="risk", scenario="overwrite", question="May I overwrite records?")
    retry = dict(risk, id="D3", scenario="retry", question="Can I retry after a timeout?")
    plans = [{"candidates": [core, risk], "preferred": "D1", "resolved": []},
             {"candidates": [core, retry], "preferred": "D3",
              "resolved": [{"id": "D2", "reply": 1, "quote": "Never overwrite."}]}]
    client = ScriptedClient([completion(json.dumps(p)) for p in [*plans, {"answers": answers}]]
                            + [completion(None, [call("edit", '{"path":"probe.txt","content":"check"}',
                                                      "create_file")]), completion("offline check")])
    with patch("experiments.sweclar.pilot.simulator") as factory:
        factory.return_value.respond.side_effect = [
            SimpleNamespace(text=text, newly_disclosed_hidden_ru_ids=["private-marker"])
            for text in ("Never overwrite.", "Use the supplied input.")]
        pilot(dataset, task_id, root, "G2-D", 2, client, {}, Redactor(), version=4)
        asked = [c.kwargs["candidate_message"] for c in factory.return_value.respond.call_args_list]
    if asked != [risk["question"], core["question"]] or "private-marker" in str(client.requests):
        raise RuntimeError("Dynamic recovery or source isolation failed")
    if retry["question"] in str(client.requests[2:]) or not (root / "G2-D-evaluation/result.json").exists():
        raise RuntimeError("Unselected question leaked or evaluation missing")
    print("Dynamic decision recovery and isolated Docker evaluation checked.")


def check_pipeline(dataset, task_id, root, version=2):
    """Exercise the actual Docker handoff. Responses are scripted, never scored as model results."""
    registry = load_registry(dataset / "tasks" / task_id)
    answers = [{"ru_id": s.slot_id, "status": "unknown", "value": None} for s in registry.slots]
    first = {"id": "D1", "kind": "missing", "scenario": "import", "evidence": "brief",
             "outcomes": [], "impact": "core", "workflows": ["import"], "cost": "short",
             "question": "What input should I use?"}
    second = dict(first, id="D2", impact="behavior", scenario="export", question="What output should I use?")
    if version == 3:
        second.update(kind="choice", impact="risk", outcomes=["keep", "discard"])
    invalid = [dict(answers[0], value="invalid text for unknown"), *answers[1:]]
    replies = [completion("invalid json"),
               completion(json.dumps({"candidates": [second, first], "preferred": "D2", "resolved": []})),
               completion(json.dumps({"candidates": [], "preferred": None, "resolved": [
                   {"id": "D1", "reply": 1, "quote": "supplied input"}]})),
               completion(json.dumps({"answers": invalid})),
               completion(json.dumps({"answers": answers}))]
    for group in ("G2", "G3"):
        edit = call("edit", json.dumps({"path": "probe.txt", "content": group}), "create_file")
        replies.extend([completion(None, [edit]), completion("offline check")])
    client = ScriptedClient(replies)
    with patch("experiments.sweclar.pilot.simulator") as factory:
        factory.return_value.respond.return_value = SimpleNamespace(
            text="Use the supplied input.", newly_disclosed_hidden_ru_ids=["private-marker"])
        pilot(dataset, task_id, root, "G2", 2, client, {}, Redactor(), trace=True, version=version)
        factory.return_value.respond.assert_called_once()
        if factory.return_value.respond.call_args.kwargs["candidate_message"] != first["question"]:
            raise RuntimeError("Policy failed to prioritize core behavior")
    if "private-marker" in str(client.requests):
        raise RuntimeError("Private supervision metadata reached the candidate")
    for name, expected in [("question-1", True), ("question-2", False), ("audit", True), ("G2", False)]:
        if json.loads((root / (name + ".json")).read_bytes())["repaired"] != expected:
            raise RuntimeError("Incorrect format correction accounting")
    for group in ("G2", "G3"):
        delivery = root / (group + "-evaluation") / "deliverable" / "probe.txt"
        if delivery.read_text(encoding="utf-8") != group:
            raise RuntimeError("Incorrect branch delivery")
    print("Scripted paired pilot and Docker handoff checked. No model calls.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--task", default="SWECLAR-013")
    parser.add_argument("--docker", action="store_true", help="Also run the verifier with scripted edits")
    parser.add_argument("--protocol", choices=(2, 3, 4), type=int, default=2)
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        check(args.dataset.resolve(), args.task, Path(tmp))
        if args.docker and args.protocol == 4:
            check_dynamic(args.dataset.resolve(), args.task, Path(tmp) / "dynamic")
        elif args.docker:
            check_pipeline(args.dataset.resolve(), args.task, Path(tmp) / "scripted", args.protocol)
