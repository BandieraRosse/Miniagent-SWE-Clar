"""MiniAgent side of the SWE-Clar dialogue, audit and coding interfaces.

Only the trusted caller sees the dataset, client and reference answers. Each
branch receives the same initial export and a new in-memory MiniAgent session.
"""

import hashlib
import json
from pathlib import Path
from shutil import copyfile

from miniagent.clarification.prompts import (
    DYNAMIC_STRUCTURED, FOCUSED_WORKFLOW, FREE, STRUCTURED, STRICT_STRUCTURED, WORKFLOW_STRUCTURED, request_text,
)
from miniagent.core import Agent
from miniagent.processes import ProcessManager
from miniagent.prompts import instruction
from miniagent.security import Redactor
from miniagent.sessions import Session
from miniagent.structured import checked_reply
from miniagent.tools.strict import StrictToolRegistry
from miniagent.web import BrowserUI

from .prepare import public_file


LANGUAGE = "Use English for all questions, answers and other generated text. Preserve exact quotes."
AUDIT = """Answer each supplied question from the available evidence. Return only
{"answers":[{"ru_id":"...","status":"known","value":"..."}]}.
For an unknown answer use status "unknown" and a null value. Do not edit files."""
CODE = """Implement the requested software in this workspace. No further client
interaction is available. Inspect your changes and describe any unverified behavior.
You have file tools only. Do not claim execution of commands or tests."""
TRACE = """Track each requirement by source, acceptance condition, implementation
location and verification evidence. Distinguish client confirmations from assumptions.
Recheck the implementation against each condition, fix omissions, and report the
trace in your final answer. Mark any check you could not perform as unverified."""


def fresh_workspace(inputs: Path, destination: Path):
    """Never copy a previous branch's output, extra files or metadata."""
    manifest = json.loads((inputs / "input.json").read_text(encoding="utf-8"))
    destination.mkdir(parents=True, exist_ok=False)
    for name, expected in manifest["files"].items():
        source = public_file(inputs.resolve() / "workspace", Path(name))
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        copyfile(source, target)
        if hashlib.sha256(target.read_bytes()).hexdigest() != expected:
            raise ValueError(f"Starter input changed: {name}")
    return manifest


def branch_prompt(group, phase, context, *, structured=STRUCTURED):
    if group not in ("G0", "G1", "G2-P", "G2", "G2-D", "G2-W", "G2-W+", "G3"):
        raise ValueError("Unknown experiment group")
    if phase == "clarify":
        if group in ("G0", "G3"):
            raise ValueError("G0 skips clarification and G3 reuses G2")
        if group == "G2-D":
            structured = DYNAMIC_STRUCTURED if context["messages"] else STRICT_STRUCTURED
        elif group in ("G2-W", "G2-W+"):
            structured = WORKFLOW_STRUCTURED if group == "G2-W" else FOCUSED_WORKFLOW
        return (FREE if group == "G1" else structured,
                request_text(context["public_task"], context["messages"], context.get("remaining", 3),
                             context.get("decisions") if group != "G1" else None))
    elif phase in ("audit", "coding"):
        evidence = context["frozen_context"]["evidence"]
        policy = AUDIT if phase == "audit" else CODE
        if group == "G3" and phase == "coding":
            policy += "\n" + TRACE
    else:
        raise ValueError("Unknown phase")
    payload = {"public_task": evidence["public_task"], "messages": [
        {"role": row["role"], "content": row["content"]} for row in evidence["messages"]
    ]}
    if phase == "audit":
        payload["audit_questions"] = [
            {"ru_id": row["ru_id"], "question": row["question"]} for row in context["audit_questions"]
        ]
    return policy, json.dumps(payload, ensure_ascii=False, sort_keys=True)


def run_branch(client, inputs, destination, *, group, phase, context, redact=None, max_rounds=40,
               validate=None, stats=None, structured=None):
    structured = structured or (STRICT_STRUCTURED if validate else STRUCTURED)
    policy, prompt = branch_prompt(group, phase, context, structured=structured)
    manifest = fresh_workspace(inputs, destination)
    if hashlib.sha256(json.loads(prompt)["public_task"].encode()).hexdigest() != manifest["prompt_sha256"]:
        raise ValueError("Public request does not match exported task")
    mode = "trust" if phase == "coding" else "read-only"
    ui = BrowserUI(mode)
    ui.redact = redact or Redactor()
    session = Session(destination, "openai", client.config.model, save=False, redact=ui.redact)
    processes = ProcessManager(destination, ui.approve, ui.redact)
    try:
        tools = StrictToolRegistry(destination, processes, ui.approve, ui.redact, lambda: mode)
        fixed = [{"role": "system", "content": instruction("instructions") + "\n\n" + policy + "\n" + LANGUAGE}]
        agent = Agent(client, session, tools, fixed, ui, max_rounds=max_rounds)
        if not agent.run(prompt, interactive=False):
            raise RuntimeError(f"MiniAgent stopped: {session.data['status']}")
        answer, repaired = session.messages[-1]["content"], False
        if phase != "coding":
            if validate is None:
                answer = json.loads(answer)
            else:
                answer, repaired = checked_reply(agent, validate)
        return {"answer": answer, "usage": session.data["usage"], "task": manifest["task"],
                "tool_calls": sum(m["role"] == "tool" for m in session.messages), "repaired": repaired}
    finally:
        if stats is not None:
            stats.update(usage=session.data["usage"], status=session.data["status"],
                         tool_calls=sum(m["role"] == "tool" for m in session.messages))
        processes.close()
        session.close()
        ui.close()
