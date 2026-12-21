"""Start only an unattempted coding branch after a failed pilot audit."""

import argparse
import hashlib
import json
import os
from pathlib import Path
from time import monotonic

from .sweclar.grade import read
from .sweclar.plan import GROUPS


def checked_context(run, config):
    status = read(run.with_suffix(".status.json"))
    protocol = read(run / "protocol.json")
    group, task = protocol["group"], protocol["task"]
    if (group not in GROUPS or protocol["trace"] or status["complete"] or
            (status["group"], status["task"]) != (group, task) or
            status["run"].get("errors") != ["runtime.audit.AuditSchemaError"]):
        raise ValueError("Expected a failed pilot audit")
    if any((run / name).exists() for name in (group, group + ".json", group + "-evaluation")):
        raise ValueError("Coding already started")
    if hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest() != protocol["config_sha256"]:
        raise ValueError("Changed model configuration")
    frozen = read(run / "frozen.json")
    messages = []
    for index in range(1, read(run / "dialogue.json")["rounds"] + 1):
        exchange = read(run / f"exchange-{index}.json")
        messages.extend([dict(role="candidate", content=exchange["question"]),
                         dict(role="client", content=exchange["reply"])])
    public = (run / "inputs/prompt.md").read_bytes().decode()
    if frozen != {"evidence": dict(public_task=public, messages=messages)}:
        raise ValueError("Frozen conversation changed")
    return protocol, frozen


def finish(run, release, config):
    from miniagent.config import Config
    from miniagent.prompts import instruction
    from miniagent.security import Redactor
    from .sweclar.candidate import CODE, LANGUAGE, run_branch
    from .sweclar.pilot import LoggedClient, save
    from .sweclar.verify import verify

    protocol, frozen = checked_context(run, config)
    group, task = protocol["group"], protocol["task"]
    policy = read(run / "prompts.json")
    if (policy["system"], policy["coding"], policy["language"]) != (instruction("instructions"), CODE, LANGUAGE):
        raise ValueError("Changed coding prompts")
    profile = config["candidate"]
    if profile["api"] != "openai-completions" or not profile["base_url"].startswith("https://"):
        raise ValueError("Expected a trusted HTTPS Chat Completions config")
    key = os.environ[profile["api_key_env"]]
    model = Config(provider="openai", base_url=profile["base_url"], model=profile["model"],
                   api_mode="chat", reasoning_effort=protocol["effort"], max_tokens=profile["model_max_output_tokens"])
    client, redact = LoggedClient(model, key), Redactor(key)
    start = monotonic()
    response = run_branch(client, run / "inputs", run / group, group=group, phase="coding",
                          context={"frozen_context": frozen}, redact=redact)
    response.update(seconds=monotonic() - start, request_settings=client.settings)
    save(run / (group + ".json"), redact.value(response))
    verify(release / "SWE-Clar/tasks" / task, run / group, run / (group + "-evaluation"))
    print(task, group, "coding completed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("release", "config", "run"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    finish(args.run.resolve(), args.release.resolve(), read(args.config))
