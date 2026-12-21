"""Continue only previously unstarted protocol 4 conditions after a stopped batch."""

import argparse
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path

from .sweclar.batch import fingerprint, run_one
from .sweclar.grade import read, save_once
from .sweclar.plan import load_split


def pending_jobs(root, tasks):
    pending = []
    for task, order in tasks.items():
        missing = False
        for index, group in enumerate(order):
            folder = root / f"{task}-{group}"
            status = folder.with_suffix(".status.json")
            if status.exists():
                record = read(status)
                if missing or (record["task"], record["group"]) != (task, group) or not folder.is_dir():
                    raise ValueError("Wrong task, group, or prior schedule")
            elif folder.exists():
                raise ValueError(f"Running or interrupted condition: {folder.name}")
            else:
                pending.append((index, task, group))
                missing = True
    return sorted(pending, key=lambda row: row[0])


def resume(args, tasks, workers):
    """Each task has one active condition at most, even across wave boundaries."""
    pending = pending_jobs(args.output, tasks)
    if not pending:
        return
    name = f"schedule-{len(pending)}-remaining.json"
    save_once(args.output / name, {"workers": workers, "pending": [list(p) for p in pending]})
    active, failures = {}, 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        while active or pending:
            for job in list(pending):
                if len(active) >= workers or failures >= args.failure_limit:
                    break
                _, task, group = job
                if task not in active.values():
                    active[pool.submit(run_one, args, task, group)] = task
                    pending.remove(job)
            if not active:
                break
            done, _ = wait(active, return_when=FIRST_COMPLETED)
            for future in done:
                active.pop(future)
                failures += not future.result()
    if failures:
        raise SystemExit("Inspect recorded failures before further scheduling")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("config", "release", "output"):
        parser.add_argument("--" + option, type=Path, required=True)
    parser.add_argument("--workers", type=int, choices=range(1, 13), required=True)
    args = parser.parse_args()
    tasks = load_split("holdout")
    manifest = read(args.output / "manifest.json")
    workers = args.workers
    for key in ("protocol", "score", "timeout", "workers", "failure_limit", "rounds"):
        setattr(args, key, manifest[key])
    args.reuse_first = None
    if args.protocol != 4 or not args.score or manifest != fingerprint(args, tasks):
        parser.error("Mismatched inputs or protocol")
    resume(args, tasks, workers)


if __name__ == "__main__":
    main()
