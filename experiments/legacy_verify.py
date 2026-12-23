"""Use only the frozen verifier and catalog. Never give a candidate Docker access."""
from concurrent.futures import ThreadPoolExecutor
import os
import sys
import time

from legacy_recover import DEST, configure, plan, preflight, selected
from recovery_verify import evaluate


def run(batch, wait):
    configure(batch)
    end = time.monotonic() + wait
    pending = [(DEST / key, task, group) for key, (b, task, group, stages) in plan().items()
               if batch == b and "coding" in stages]
    while pending:
        ready, todo = [], []
        for root, task, group in pending:
            if not (root / "coding.json").exists():
                todo.append((root, task, group))
                continue
            target = root / "verification"
            if not target.exists():
                ready.append((task, selected(root, "coding") / group, target))
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(evaluate, ready))
        pending = todo
        if not pending or time.monotonic() >= end:
            break
        time.sleep(15)
    print(batch, "awaiting coding", len(pending), flush=True)


if __name__ == "__main__":
    os.umask(0o022)
    preflight()
    run(sys.argv[1], int(sys.argv[2]))
