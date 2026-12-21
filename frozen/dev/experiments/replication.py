"""Predeclared MiniAgent 0.6.6 study. Reuse the unmodified protocol 2/5 candidate."""

import argparse
import hashlib
import os
from pathlib import Path
from random import Random

from .sweclar.grade import save_once
from .sweclar.plan import WORKFLOW_GROUPS, load_split
from .sweclar.workflow_batch import assignments as previous_assignments
from .sweclar.workflow_batch import freeze, schedule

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
    return dict(seed=SEED, version=__version__, launcher=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())


def run(args):
    import fcntl

    if args.stage not in STAGES or args.output.resolve().is_relative_to(args.release.resolve()):
        raise ValueError("Unknown stage or unsafe result directory")
    signature = fingerprint()
    args.protocol = protocol(args.stage)
    args.score, args.timeout, args.rounds, args.reuse_first = True, 1800, 3, None
    tasks = assignments(args.stage)
    args.output.mkdir(mode=0o700, exist_ok=True)
    directory = os.open(args.output, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        freeze(args, tasks)
        save_once(args.output / "replication.json", signature)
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
    parser.add_argument("--seconds", type=int, required=True)
    parser.add_argument("--failure-limit", type=int, choices=range(1, 13), default=9)
    args = parser.parse_args()
    if args.seconds < 1 or args.ramp < 0:
        parser.error("Invalid time limit or warmup")
    run(args)


if __name__ == "__main__":
    main()
