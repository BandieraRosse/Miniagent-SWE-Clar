"""Probe the first structured decision on the five pilot tasks, without a client dialogue."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path

from miniagent.clarification.controller import Interview
from miniagent.clarification.prompts import STRICT_STRUCTURED
from miniagent.config import Config
from miniagent.security import Redactor
from .analyze_sweclar import selection_counts
from .sweclar.candidate import run_branch
from .sweclar.grade import read, save_once
from .sweclar.pilot import LoggedClient
from .sweclar.prepare import prepare


def probe(task, args, model, key):
    folder = args.output / task
    inputs = folder / "inputs"
    prepare(args.dataset, task, inputs)
    interview = Interview(3)
    context = dict(public_task=(inputs / "prompt.md").read_bytes().decode(), messages=[],
                   remaining=3, decisions=interview.state)
    client = LoggedClient(model, key)
    result = run_branch(client, inputs, folder / "question-1", group="G2", phase="clarify", context=context,
                        redact=Redactor(key), validate=Interview(3).propose)
    save_once(folder / "question-1.json", Redactor(key).value(result))
    plan = result["answer"]
    chosen = interview.propose(plan)
    counts = selection_counts(folder, interview.events if chosen else [])
    return dict(task=task, candidates=len(plan["candidates"]), repaired=result["repaired"],
                requests=len(client.settings), usage=result["usage"], **counts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("dataset", "config", "output"):
        parser.add_argument("--" + name, required=True, type=Path)
    args = parser.parse_args()
    args.dataset = args.dataset.resolve()
    if args.output.resolve().is_relative_to(args.dataset):
        parser.error("Output must be outside the dataset")
    profile = read(args.config)["candidate"]
    if profile["api"] != "openai-completions" or not profile["base_url"].startswith("https://"):
        parser.error("Expected a trusted HTTPS Chat Completions config")
    model = Config(provider="openai", base_url=profile["base_url"], model=profile["model"],
                   api_mode="chat", reasoning_effort="high", max_tokens=profile["model_max_output_tokens"])
    key = os.environ[profile["api_key_env"]]
    tasks = read(Path(__file__).parent / "sweclar/split.json")["pilot"]
    args.output.mkdir(mode=0o700)
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = [pool.submit(probe, task, args, model, key) for task in tasks]
        rows = [job.result() for job in jobs]
    result = dict(rows=rows, model=model.model, prompt_sha256=hashlib.sha256(STRICT_STRUCTURED.encode()).hexdigest())
    save_once(args.output / "summary.json", result)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
