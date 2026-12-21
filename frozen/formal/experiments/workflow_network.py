"""One separate sensitivity run for each protocol 5 first call with zero output."""

import argparse
import os
from pathlib import Path

from .pilot_status import no_response
from .resume_dynamic import pending_jobs
from .sweclar.grade import read, save_once
from .sweclar.workflow_batch import assignments, freeze, schedule


def eligible(root, tasks):
    if pending_jobs(root, tasks):
        raise ValueError("Finish the primary schedule before any network supplements")
    failed = {}
    for task, order in tasks.items():
        for group in order:
            folder = root / f"{task}-{group}"
            if no_response(folder):
                failed.setdefault(task, []).append(group)
    return failed


def verify_output(original, extra, failed):
    manifest = read(original / "manifest.json")
    if any(extra.iterdir()):
        if (not (extra / "supplement.json").is_file() or read(extra / "supplement.json") != failed
                or read(extra / "manifest.json") != manifest):
            raise ValueError("Refusing to mix different supplement runs")
        allowed = {f"{task}-{g}" for task, order in failed.items() for g in order}
        if any(p.is_dir() and p.name not in allowed for p in extra.iterdir()):
            raise ValueError("Unexpected supplement directory")
    save_once(extra / "manifest.json", manifest)
    save_once(extra / "supplement.json", failed)


def main():
    import fcntl

    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("release", "config", "output", "original"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--workers", type=int, choices=range(1, 17), default=8)
    args = parser.parse_args()
    original, extra = args.original.resolve(), args.output.resolve()
    if (original.is_relative_to(extra) or extra.is_relative_to(original)
            or extra.is_relative_to(args.release.resolve()) or not (original / "manifest.json").exists()):
        parser.error("Separate approved result directories required")
    args.protocol, args.stage, args.rounds = 5, "comparison", 3
    args.score, args.reuse_first, args.timeout = True, None, 1800
    args.ramp, args.failure_limit, args.seconds = 45, 3, 3600
    tasks = assignments(args.stage)
    args.output = original
    freeze(args, tasks)
    failed = eligible(original, tasks)
    if not failed:
        print("No conditions eligible")
        return
    args.output = extra
    extra.mkdir(mode=0o700, exist_ok=True)
    directory = os.open(extra, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        verify_output(original, extra, failed)
        schedule(args, failed)
    finally:
        os.close(directory)


if __name__ == "__main__":
    main()
