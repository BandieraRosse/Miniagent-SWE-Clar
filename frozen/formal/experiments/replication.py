"""Predeclared MiniAgent 0.6.6 study. Reuse the unmodified protocol 2/5 candidate."""

import argparse
import hashlib
import os
from pathlib import Path
from random import Random

from .replication_pace import ReplicationPace
from .sweclar.grade import digest, read, save_once
from .sweclar.plan import WORKFLOW_GROUPS, load_split
from .sweclar.workflow_batch import assignments as previous_assignments
from .sweclar.workflow_batch import freeze, schedule
from .workflow_network import eligible, verify_output

SEED = 20261222
CORE = ("G1", "G2-W+")
STAGES = {
    "refresh-dev": CORE,
    "refresh-core": CORE,
    "refresh-main": WORKFLOW_GROUPS,
    "refresh-direct": ("G0",),
    "refresh-static": ("G2",),
}


def protocol(stage):
    return 2 if stage in ("direct", "refresh-direct", "refresh-static") else 5


def assignments(stage):
    if stage not in STAGES:
        return previous_assignments(stage)
    rng = Random(SEED)
    splits = ("pilot",) if stage == "refresh-dev" else ("formal", "holdout")
    jobs = []
    for split in splits:
        order = list(STAGES[stage])
        for i, task in enumerate(load_split(split)):
            shift = i % len(order)
            if not shift:
                rng.shuffle(order)
            jobs.append((task, order[shift:] + order[:shift]))
    rng.shuffle(jobs)
    expected = 5 if stage == "refresh-dev" else 49
    if len(jobs) != expected or len(dict(jobs)) != expected:
        raise ValueError("Wrong replication task count")
    return dict(jobs)


def fingerprint():
    """Pin the extra launcher without changing the original experiment manifests."""
    from miniagent import __version__

    if __version__ != "0.6.6":
        raise ValueError("Expected a separate 0.6.6 core snapshot")
    root = Path(__file__).parent
    files = ("replication.py", "replication_pace.py", "resume_workflow.py", "workflow_network.py", "pilot_status.py")
    return dict(seed=SEED, version=__version__,
                launchers={name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in files})


def request_profile(groups):
    """Hash the actual filtered instruction prefix and Chat tools, without any task data or key."""
    from miniagent.chat import payload
    from miniagent.clarification.prompts import STRICT_STRUCTURED
    from miniagent.config import Config
    from miniagent.prompts import active_instructions, instruction
    from miniagent.tools.strict import StrictToolRegistry
    from .sweclar.candidate import LANGUAGE, branch_prompt

    model = Config(provider="openai", model="gpt-5.6-luna", base_url="https://offline.invalid/v1",
                   api_mode="chat", reasoning_effort="high", max_tokens=16384)
    ctx = dict(public_task="", messages=[], audit_questions=[])
    ctx["frozen_context"] = {"evidence": dict(public_task="", messages=[])}
    records = {}
    for phase in ("clarify", "audit", "coding"):
        mode = "trust" if phase == "coding" else "read-only"
        tools = StrictToolRegistry(Path.cwd(), None, None, str, lambda mode=mode: mode).schemas
        for group in groups:
            if phase == "clarify" and group == "G0":
                continue
            policy, _ = branch_prompt(group, phase, ctx, structured=STRICT_STRUCTURED)
            fixed = instruction("instructions") + "\n\n" + policy + "\n" + LANGUAGE
            messages = active_instructions([dict(role="system", content=fixed)], tools)
            request = payload(model, messages + [dict(role="user", content="test")], tools, True)
            system = request["messages"][0]["content"]
            records[f"{group}/{phase}"] = dict(system=digest(system), chars=len(system),
                                                tools=digest(request["tools"]), count=len(request["tools"]))
    return records


def separate_roots(args):
    original = args.supplement_of.resolve(strict=True)
    target = args.output.resolve()
    if original.is_relative_to(target) or target.is_relative_to(original):
        raise ValueError("Expected a separate supplement directory")
    return original, target


def supplemental(args, tasks, signature):
    original, target = separate_roots(args)
    if read(original / "replication.json") != signature:
        raise ValueError("Wrong original launchers or prompts")
    previous = argparse.Namespace(**vars(args))
    previous.output = original
    freeze(previous, tasks)
    selected = eligible(original, tasks)
    if selected:
        verify_output(original, target, selected)
    return selected


def run(args):
    import fcntl

    if args.stage not in STAGES or args.output.resolve().is_relative_to(args.release.resolve()):
        raise ValueError("Unknown stage or unsafe result directory")
    signature = fingerprint()
    args.protocol = protocol(args.stage)
    args.score, args.timeout, args.rounds, args.reuse_first = True, 1800, 3, None
    tasks = assignments(args.stage)
    signature["requests"] = request_profile(STAGES[args.stage])
    if args.supplement_of:
        separate_roots(args)
    args.output.mkdir(mode=0o700, exist_ok=True)
    directory = os.open(args.output, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.supplement_of:
            tasks = supplemental(args, tasks, signature)
            if not tasks:
                print("No eligible network supplements")
                return
        else:
            freeze(args, tasks)
        save_once(args.output / "replication.json", signature)
        if args.adaptive:
            pace = ReplicationPace(args.workers, args.ramp)
            schedule(args, tasks, launch=pace, dispatch_limit=pace.limit)
        else:
            schedule(args, tasks)
    finally:
        os.close(directory)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("release", "config", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--stage", choices=tuple(STAGES), required=True)
    parser.add_argument("--workers", type=int, choices=range(1, 29), required=True)
    parser.add_argument("--ramp", type=int, default=45)
    parser.add_argument("--adaptive", action="store_true", help="Start with up to 16 workers, then pace by transport and throughput")
    parser.add_argument("--supplement-of", type=Path, help="Separate sensitivity run for zero-response first calls")
    parser.add_argument("--seconds", type=int, required=True)
    parser.add_argument("--failure-limit", type=int, choices=range(1, 13), default=9)
    args = parser.parse_args()
    if args.seconds < 1 or args.ramp < 0:
        parser.error("Invalid time limit or warmup")
    run(args)


if __name__ == "__main__":
    main()
