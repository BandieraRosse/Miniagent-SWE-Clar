"""Run one MiniAgent experiment condition with an optional G3 extension."""

import argparse
import hashlib
import json
import os
from pathlib import Path
from time import monotonic

from llm import RoleConfig
from runtime.audit import validate_audit_output
from runtime.client import SupervisedClientSimulator
from runtime.delivery_contract import private_project_context
from runtime.registry import load_registry
from runtime.role_adapters import ClientSimulatorTransport, DisclosureSupervisorTransport
from runtime.task_runtime import load_task_runtime

from miniagent.api import ChatClient
from miniagent.config import Config
from miniagent.security import Redactor
from miniagent.structured import CORRECTION, InvalidReply

from .candidate import AUDIT, CODE, TRACE, LANGUAGE, run_branch
from .dialogue import clarify
from .plan import GROUPS, WORKFLOW_GROUPS, protocol_groups
from miniagent.clarification.prompts import (
    DYNAMIC_STRUCTURED, FOCUSED_WORKFLOW, FREE, STRUCTURED, STRICT_STRUCTURED, WORKFLOW_STRUCTURED,
)
from miniagent.prompts import instruction
from .prepare import prepare
from .verify import verify


def simulator(task, registry, config):
    project, roots = private_project_context(task, registry)
    client = ClientSimulatorTransport(RoleConfig.from_profile(config["client"]), read_roots=roots)
    reviewer = DisclosureSupervisorTransport(RoleConfig.from_profile(config["supervisor"]), read_roots=roots)
    return SupervisedClientSimulator(registry, client, reviewer, project_context=project)


def save(path, record):
    with path.open("x", encoding="utf-8") as handle:
        json.dump(record, handle, indent=2, ensure_ascii=False)
        handle.write("\n")


class LoggedClient(ChatClient):
    def __init__(self, config, key):
        super().__init__(config, key)
        self.settings = []

    def _send(self, config, body, *args):
        payload = json.loads(body)
        self.settings.append({key: payload.get(key) for key in
                              ("model", "reasoning_effort", "max_completion_tokens")})
        return super()._send(config, body, *args)


def reuse_first(previous, output):
    """Preserve the original proposal after a pre-delivery schema error."""
    if (previous / "exchange-1.json").exists() or (previous / "dialogue.json").exists():
        raise ValueError("Cannot reuse a question already answered or finalized")
    for name in ("protocol.json", "inputs/input.json", "prompts.json"):
        if (previous / name).read_bytes() != (output / name).read_bytes():
            raise ValueError("Changed protocol or input")
    source = previous / "question-1.json"
    data = source.read_bytes()
    save(output / "reused.json", {"sha256": hashlib.sha256(data).hexdigest(), "name": source.name})
    return json.loads(data)


def pilot(dataset, task_id, output, group, rounds, client, config, redact, *, trace=False, previous=None, version=1):
    groups = protocol_groups(version)
    if group not in groups or rounds < 1 or (trace and (group != "G2" or version == 4)):
        raise ValueError("Expected a positive budget and valid group. Only G2 supports --trace.")
    inputs = output / "inputs"
    prepare(dataset, task_id, inputs)
    task = dataset / "tasks" / task_id
    registry = load_registry(task)
    if not load_task_runtime(task) or json.loads((task / "environment.json").read_text(encoding="utf-8"))["profile"] != "python-web":
        raise ValueError("Build a python-web catalog for this task before starting the pilot")
    policies = dict(system=instruction("instructions"), free=FREE, structured=STRUCTURED,
                    language=LANGUAGE, audit=AUDIT, coding=CODE, trace=TRACE)
    if version >= 2:
        policies["correction"] = CORRECTION
        policies["structured"] = WORKFLOW_STRUCTURED if version == 3 else STRICT_STRUCTURED
    if version == 4:
        policies["dynamic_followup"] = DYNAMIC_STRUCTURED
    if version == 5:
        policies.update(structured=WORKFLOW_STRUCTURED, focused=FOCUSED_WORKFLOW)
    save(output / "prompts.json", policies)
    save(output / "protocol.json", dict(version=version, group=group, task=task_id, rounds=rounds, trace=trace,
                                        model=client.config.model, effort=getattr(client.config, "reasoning_effort", None),
                                        prompts_sha256=hashlib.sha256((output/"prompts.json").read_bytes()).hexdigest(),
                                        config_sha256=hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()))

    def record(name, data):
        save(output / (name + ".json"), redact.value(data))

    def ask(condition, phase, context, name, validate=None):
        print(task_id, condition, name, flush=True)
        if previous and name == "question-1":
            response = reuse_first(previous, output)
            record(name, response)
            return response["answer"]
        settings = getattr(client, "settings", [])
        offset = len(settings)
        start = monotonic()
        stats = {}
        try:
            response = run_branch(client, inputs, output / name, group=condition, phase=phase,
                                  context=context, redact=redact, validate=validate if version >= 2 else None,
                                  stats=stats, structured=policies["structured"])
        except Exception as exc:
            if version >= 2:
                record(name + "-error", dict(stats, error=type(exc).__name__, seconds=monotonic() - start,
                                             repaired=isinstance(exc, InvalidReply),
                                             request_settings=settings[offset:]))
            raise
        response["seconds"] = monotonic() - start
        response["request_settings"] = settings[offset:]
        record(name, response)
        return response["answer"]

    customer = simulator(task, registry, config) if group != "G0" else None
    evidence = clarify(group, (inputs / "prompt.md").read_bytes().decode(), ask, customer, rounds, record,
                       workflow_first=version == 3 or group in ("G2-W", "G2-W+"))
    frozen = {"evidence": evidence}
    save(output / "frozen.json", redact.value(frozen))
    questions = [{"ru_id": s.slot_id, "question": s.audit_question} for s in registry.slots]
    audit_context = {"frozen_context": frozen, "audit_questions": questions}
    try:
        audit = ask(group, "audit", audit_context, "audit", lambda a: validate_audit_output(a, registry))
        validate_audit_output(audit, registry)
    except (ValueError, RuntimeError) as exc:
        if version == 1:
            raise
        record("audit-failed", {"error": type(exc).__name__})
    for condition in (("G2", "G3") if trace else (group,)):
        ask(condition, "coding", {"frozen_context": frozen}, condition)
        result = verify(task, output / condition, output / (condition + "-evaluation"))
        print(task_id, condition, "reward", result.get("reward"), flush=True)
    if (output / "audit-failed.json").exists():
        raise ValueError("Audit failed independently of coding")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--task", required=True)
    parser.add_argument("--group", choices=(*GROUPS, "G2-D", *WORKFLOW_GROUPS[1:]), required=True)
    parser.add_argument("--trace", action="store_true", help="Also run the legacy G3 coding prompt with G2")
    parser.add_argument("--rounds", type=int, required=True)
    parser.add_argument("--protocol", type=int, choices=(1, 2, 3, 4, 5), default=1)
    parser.add_argument("--reuse-first", type=Path, help="Prior run rejected before the first client reply")
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding="utf-8"))
    candidate = config["candidate"]
    if candidate["api"] != "openai-completions" or not candidate["base_url"].startswith("https://"):
        parser.error("Expected a trusted HTTPS Chat Completions config")
    key = os.environ[candidate["api_key_env"]]
    model = Config(provider="openai", base_url=candidate["base_url"], model=candidate["model"],
                   api_mode="chat", reasoning_effort="high", max_tokens=candidate["model_max_output_tokens"])
    output = args.output.resolve()
    if output.is_relative_to(args.dataset.resolve()):
        parser.error("Output must be outside the dataset")
    output.mkdir(parents=True, exist_ok=False)
    pilot(args.dataset.resolve(), args.task, output, args.group, args.rounds, LoggedClient(model, key),
          config, Redactor(key), trace=args.trace, previous=args.reuse_first, version=args.protocol)


if __name__ == "__main__":
    main()
