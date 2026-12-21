"""Run the preselected tasks in counterbalanced order. No automatic rerolls."""

import argparse
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import hashlib
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
from time import monotonic

from .grade import read, save_once
from .plan import DYNAMIC_GROUPS, GROUPS, load_split


def _run(module, arguments, limit):
    started = monotonic()
    with subprocess.Popen([sys.executable, "-u", "-m", f"experiments.sweclar.{module}", *arguments],
                          stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.PIPE, start_new_session=True) as process:
        try:
            errors = process.communicate(timeout=limit)[1]
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate()
            return {"timeout": True, "seconds": monotonic() - started}
        info = {"exit": process.returncode, "seconds": monotonic() - started}
        if process.returncode:
            # Never persist model responses, transport bodies or environment data.
            info["errors"] = re.findall(r"^([\w.]+(?:Error|Exception)):", errors.decode(errors="replace"),
                                        re.MULTILINE)[-3:]
        return info


def run_one(args, task, group):
    folder = args.output / f"{task}-{group}"
    status = folder.with_suffix(".status.json")
    if status.exists():
        return read(status)["complete"]
    if folder.exists():
        raise ValueError(f"Interrupted run, preserve and inspect {folder}")
    print(task, group, "start", flush=True)
    reuse = ["--reuse-first", args.reuse_first] if args.reuse_first else []
    run = _run("pilot", ["--dataset", args.release / "SWE-Clar", "--config", args.config,
                          "--task", task, "--group", group, "--rounds", str(args.rounds),
                          "--protocol", str(args.protocol),
                          "--output", folder, *reuse], args.timeout)
    result = {"task": task, "group": group, "run": run, "complete": False}
    usable = args.protocol >= 2 and (folder / "audit.json").is_file() and not (folder / "audit-failed.json").exists()
    if (run.get("exit") == 0 or usable) and args.score:
        result["grade"] = _run("grade", ["--release", args.release, "--config", args.config,
                                        "--run", folder, "--score"], args.timeout)
    result["complete"] = run.get("exit") == 0 and result.get("grade", {}).get("exit", 0) == 0
    save_once(status, result)
    print(task, group, result, flush=True)
    return result["complete"]


def fingerprint(args, tasks):
    root = Path(__file__).resolve().parents[2]
    files = [args.config, Path(os.environ["SWECLAR_RUNTIME_CATALOG"])]
    files.extend((root / "experiments/sweclar").glob("*.py"))
    files.append(root / "experiments/sweclar/split.json")
    if args.protocol == 4:
        files.append(root / "experiments/sweclar/dynamic.json")
    files.extend((root / "miniagent").rglob("*.py"))
    files.extend((root / "miniagent/prompts").glob("*.md"))
    return {"tasks": tasks, "rounds": args.rounds, "timeout": args.timeout, "score": args.score,
            "protocol": args.protocol, "failure_limit": args.failure_limit, "workers": args.workers,
            "inputs": {str(p.relative_to(root) if p.is_relative_to(root) else p): hashlib.sha256(p.read_bytes()).hexdigest()
                       for p in files}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("release", "config", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--split", choices=("pilot", "formal", "dev1", "dev2", "holdout"), required=True)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--timeout", type=int, default=1200)
    parser.add_argument("--protocol", type=int, choices=(1, 2, 3, 4), default=1,
                        help="Protocol 3 compares G1 and G2-W. Protocol 4 compares G1, G2 and G2-D")
    parser.add_argument("--failure-limit", type=int, default=1, help="Stop scheduling after this many failures")
    parser.add_argument("--score", action="store_true")
    parser.add_argument("--only", choices=range(1, len(GROUPS)+1), type=int, help="Run only one wave")
    parser.add_argument("--task", help="Run one of the preselected tasks")
    parser.add_argument("--reuse-first", type=Path)
    args = parser.parse_args()
    if (args.protocol == 4) != (args.split in ("dev1", "dev2", "holdout")):
        parser.error("Protocol 4 requires its own split")
    tasks = load_split(args.split)
    if args.task and args.task not in tasks:
        parser.error("Task not in split")
    if args.reuse_first and not (args.task and args.only):
        parser.error("Recovery requires one task and one wave")
    if args.output.resolve().is_relative_to(args.release.resolve()) or min(
            args.rounds, args.timeout, args.workers, args.failure_limit) < 1:
        parser.error("Use positive limits and an external results directory")
    catalog = read(Path(os.environ["SWECLAR_RUNTIME_CATALOG"]))["tasks"]
    groups = DYNAMIC_GROUPS if args.protocol == 4 else GROUPS
    if not set(tasks) <= catalog.keys() or any(sorted(order) != sorted(groups) for order in tasks.values()):
        parser.error("Missing task images or incomplete groups")
    if args.protocol == 3:
        tasks = {t: [g for g in order if g in ("G1", "G2")] for t, order in tasks.items()}
    if args.only and args.only > len(next(iter(tasks.values()))):
        parser.error("Wave not in this protocol")
    args.output.mkdir(exist_ok=True, mode=0o700)
    save_once(args.output / "manifest.json", fingerprint(args, tasks))
    schedule(args, tasks)


def schedule(args, tasks):
    failures = 0
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for index in range(len(next(iter(tasks.values())))):
            if args.only and args.only != index + 1:
                continue
            wave = iter((task, order[index]) for task, order in tasks.items() if not args.task or task == args.task)
            jobs = set()
            while True:
                while len(jobs) < args.workers and (pair := next(wave, None)):
                    jobs.add(pool.submit(run_one, args, *pair))
                if not jobs:
                    break
                done, jobs = wait(jobs, return_when=FIRST_COMPLETED)
                failures += sum(not job.result() for job in done)
                if failures >= args.failure_limit:
                    raise SystemExit("Failure limit reached. Inspect status files before continuing.")
    if failures:
        raise SystemExit("Some conditions are incomplete. Inspect status files.")


if __name__ == "__main__":
    main()
