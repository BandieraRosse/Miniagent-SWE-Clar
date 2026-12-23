"""Evaluate each submitted workspace once, plus a separate interrupted-snapshot diagnostic."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import os
import sys
import time

from recovery_run import BASE, CAT, DEST, ORIGINAL, RELEASE, SOURCE, original, plan, read, save, sha, verify_environment


def files(folder):
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError("Invalid workspace")
    entries = {}
    for path in folder.rglob("*"):
        if path.is_symlink():
            raise ValueError("No links allowed")
        if path.is_file():
            entries[str(path.relative_to(folder))] = sha(path)
    return entries


def paths(row, snapshot):
    name, task, group, stage = row
    root = DEST / (task + "-" + group)
    if snapshot and stage == "coding":
        return original(name, task, group) / group, root / "interrupted"
    if not snapshot and stage != "audit" and (root / "coding.json").is_file():
        attempt = read(root / "coding.json")["attempt"]
        return root / "coding" / str(attempt) / group, root / "verification"
    return None


def evaluate(job):
    from experiments.sweclar.report import summarize
    from experiments.sweclar.verify import verify

    task, source, target = job
    before = files(source)
    target.mkdir(mode=0o700, parents=True, exist_ok=True)
    if (target / "files.json").exists():
        if read(target / "files.json") != before or (target / "evaluation").exists():
            raise ValueError("Cannot reuse an evaluated or changed workspace")
    else:
        save(target / "files.json", before)
    sink = target / "evaluation"
    try:
        verify(RELEASE / "SWE-Clar/tasks" / task, source, sink)
        result = summarize(read(sink / "result.json"))
        if result["task"] != task or before != files(source):
            raise ValueError("Invalid task or modified input")
        save(target / "verified.json", result)
        print(target.parent.name, target.name, "verified", flush=True)
    except Exception as exc:
        save(target / "failure.json", {"error": type(exc).__name__})
        print(target.parent.name, target.name, type(exc).__name__, flush=True)


def run(snapshot, wait, dev):
    jobs = [r for r in plan() if (r[0] == "dev") == dev and r[-1] != "audit" and (not snapshot or r[-1] == "coding")]
    deadline = time.monotonic() + wait
    while True:
        ready, pending = [], 0
        for row in jobs:
            pair = paths(row, snapshot)
            if pair is None:
                pending += 1
            elif not pair[1].exists() or (dev and (pair[1] / "failure.json").exists()
                                         and not (pair[1] / "evaluation").exists()):
                ready.append((row[1], *pair))
        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(evaluate, ready))
        if not pending or time.monotonic() >= deadline:
            print("waiting for coding", pending)
            return
        time.sleep(15)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--snapshot", action="store_true")
    parser.add_argument("--dev", action="store_true")
    parser.add_argument("--wait", type=int, default=0)
    options = parser.parse_args()
    verify_environment()
    catalog = BASE / "sweclar-pilot-v1/catalog.json" if options.dev else CAT
    batch = "dev" if options.dev else "main"
    if sha(catalog) != read(ORIGINAL / f"refresh-{batch}-066/manifest.json")["inputs"][str(catalog)]:
        raise ValueError("Catalog differs from initial run")
    os.environ["SWECLAR_RUNTIME_CATALOG"] = str(catalog)
    os.umask(0o022)
    sys.path[:0] = [str(SOURCE), str(RELEASE / "harness")]
    run(options.snapshot, options.wait, options.dev)
