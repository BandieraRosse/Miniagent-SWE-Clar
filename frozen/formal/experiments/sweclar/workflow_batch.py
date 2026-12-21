"""Run frozen comparison schedules, preserving first attempts and per-task order."""

import argparse
from collections import deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import hashlib
import os
from pathlib import Path
from random import Random
from time import monotonic, time_ns

from experiments.resume_dynamic import pending_jobs
from .batch import fingerprint, run_one
from .grade import read, save_once
from .plan import WORKFLOW_GROUPS, load_split


SEED = 20261221


def assignments(stage):
    if stage == "direct":
        return {task: ["G0"] for task in load_split("holdout")}
    if stage == "development":
        return {task: ["G2-W+"] for task in load_split("pilot")}
    if stage == "comparison":
        rng = Random(SEED)
        jobs = []
        for split in ("formal", "holdout"):
            order = list(WORKFLOW_GROUPS)
            for i, task in enumerate(load_split(split)):
                shift = i % len(order)
                if shift == 0:
                    rng.shuffle(order)
                jobs.append((task, order[shift:] + order[:shift]))
        rng.shuffle(jobs)
        if len(set(t for t, _ in jobs)) != 49:
            raise ValueError("Expected 49 distinct comparison tasks")
        return dict(jobs)
    raise ValueError("Unknown experiment stage")


def freeze(args, tasks):
    catalog = read(Path(os.environ["SWECLAR_RUNTIME_CATALOG"]))["tasks"]
    if not set(tasks) <= catalog.keys():
        raise ValueError("Missing runtime catalog entries")
    frozen = fingerprint(args, tasks)
    # Resume may use a different worker count. Record it for each invocation.
    frozen.pop("workers")
    frozen.pop("failure_limit")
    frozen["stage"] = args.stage
    frozen["order"] = list(tasks)
    plan = Path(__file__).with_name("dynamic.json")
    frozen["inputs"]["experiments/sweclar/dynamic.json"] = hashlib.sha256(plan.read_bytes()).hexdigest()
    scheduler = plan.parents[1] / "resume_dynamic.py"
    frozen["inputs"]["experiments/resume_dynamic.py"] = hashlib.sha256(scheduler.read_bytes()).hexdigest()
    path = args.output / "manifest.json"
    if not path.is_file() and any(args.output.iterdir()):
        raise ValueError("Expected an empty output directory or a matching manifest")
    save_once(path, frozen)


def schedule(args, tasks, *, launch=run_one, dispatch_limit=None):
    """Ramp up once, stop dispatching on a burst of failures, and drain active jobs."""
    pending = pending_jobs(args.output, tasks)
    if not pending:
        return
    number = time_ns()
    settings = dict(workers=args.workers, ramp=args.ramp, seconds=args.seconds,
                    failure_limit=args.failure_limit, pending=pending)
    if dispatch_limit is not None:
        settings["adaptive"] = True
    save_once(args.output / f"start-{number}.json", settings)
    start = monotonic()
    active = {}
    recent = deque(maxlen=12)
    failures = started = peak = 0
    reason = None
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        while pending or active:
            elapsed = monotonic() - start
            if not reason:
                if (args.output / "PAUSE").exists() or elapsed >= args.seconds:
                    reason = "paused" if elapsed < args.seconds else "deadline"
                elif sum(recent) >= args.failure_limit:
                    reason = "failures"
            capacity = args.workers
            if dispatch_limit is not None:
                capacity = min(capacity, dispatch_limit(elapsed))
                if capacity < 1:
                    raise ValueError("Dispatch limit must be positive")
            elif elapsed < args.ramp:
                capacity = min(8, args.workers)
            for job in list(pending):
                if reason or len(active) >= capacity:
                    break
                _, task, group = job
                if task not in active.values():
                    active[pool.submit(launch, args, task, group)] = task
                    pending.remove(job)
                    started += 1
                    peak = max(peak, len(active))
            if not active:
                break
            done, _ = wait(active, timeout=1, return_when=FIRST_COMPLETED)
            for future in done:
                active.pop(future)
                failed = not future.result()
                recent.append(failed)
                failures += failed
    summary = dict(reason=reason or "finished", started=started, failures=failures,
                   peak=peak, seconds=monotonic() - start, remaining=len(pending))
    save_once(args.output / f"end-{number}.json", summary)
    print(summary, flush=True)
    if pending or failures:
        raise SystemExit("Inspect recorded failures and remaining conditions")


def main():
    import fcntl

    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("release", "config", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--stage", choices=("direct", "development", "comparison"), required=True)
    parser.add_argument("--workers", type=int, choices=range(1, 33), required=True)
    parser.add_argument("--ramp", type=int, default=45)
    parser.add_argument("--seconds", type=int, default=28800)
    parser.add_argument("--failure-limit", type=int, choices=range(1, 13), default=6)
    args = parser.parse_args()
    if args.seconds <= 0 or args.ramp < 0 or args.output.resolve().is_relative_to(args.release.resolve()):
        parser.error("Invalid dispatch time or output directory")
    args.score, args.timeout, args.rounds, args.reuse_first = True, 1800, 3, None
    args.protocol = 2 if args.stage == "direct" else 5
    tasks = assignments(args.stage)
    args.output.mkdir(mode=0o700, exist_ok=True)
    directory = os.open(args.output, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        freeze(args, tasks)
        schedule(args, tasks)
    finally:
        os.close(directory)


if __name__ == "__main__":
    main()
