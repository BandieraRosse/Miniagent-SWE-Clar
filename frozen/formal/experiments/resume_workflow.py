"""Pace unstarted protocol 5 conditions according to candidate transport failures."""

import argparse
from hashlib import sha256
import os
from pathlib import Path
from threading import Lock
from time import time_ns

from .sweclar.batch import run_one
from .sweclar.grade import read, save_once
from .sweclar.workflow_batch import assignments, freeze, schedule


def interrupted(folder):
    status = read(folder.with_suffix(".status.json"))
    if status["run"].get("timeout"):
        return True
    if any(err.endswith("APIError") for err in status["run"].get("errors", [])):
        return True
    # A failed audit may still yield valid code. Count that condition once.
    return any(read(p).get("error") == "APIError" for p in folder.glob("*-error.json"))


def target(current, failures, ceiling):
    if failures >= 3:
        return max(min(8, ceiling), current - 4)
    if failures <= 1:
        return min(ceiling, current + 2)
    return current


class PacedRun:
    """The fixed pool is the ceiling. The dispatch loop rereads args.workers."""

    def __init__(self, ceiling):
        self.ceiling = ceiling
        self.lock = Lock()
        self.window = {}

    def __call__(self, args, task, group):
        complete = run_one(args, task, group)
        folder = args.output / f"{task}-{group}"
        failed = interrupted(folder)
        with self.lock:
            self.window[folder.name] = failed
            if len(self.window) == 12:
                previous = args.workers
                args.workers = target(previous, sum(self.window.values()), self.ceiling)
                save_once(args.output / f"pace-{time_ns()}.json",
                          dict(previous=previous, workers=args.workers, interrupted=self.window))
                print("dispatch limit", args.workers, flush=True)
                self.window = {}
        return complete


def main():
    import fcntl

    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("release", "config", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--workers", type=int, choices=range(1, 17), default=16)
    parser.add_argument("--seconds", type=int, default=28800)
    args = parser.parse_args()
    if args.seconds < 1 or args.output.resolve().is_relative_to(args.release.resolve()):
        parser.error("Invalid dispatch duration or output directory")
    args.stage, args.score, args.timeout, args.rounds = "comparison", True, 1800, 3
    args.reuse_first, args.protocol, args.ramp, args.failure_limit = None, 5, 45, 9
    tasks = assignments(args.stage)
    directory = os.open(args.output, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if not (args.output / "manifest.json").is_file():
            parser.error("Expected an existing workflow trial")
        freeze(args, tasks)
        save_once(args.output / f"resume-{time_ns()}.json",
                  dict(ceiling=args.workers, sha256=sha256(Path(__file__).read_bytes()).hexdigest()))
        schedule(args, tasks, launch=PacedRun(args.workers))
    finally:
        os.close(directory)


if __name__ == "__main__":
    main()
