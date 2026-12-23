"""Use the original saved-answer grader on new 0.5.3 answer branches only."""
from concurrent.futures import ThreadPoolExecutor
import os
from shutil import copyfile
import sys
import time

from legacy_recover import CFG, DEST, ORIGINAL, RELEASE, configure, plan, preflight, selected, sha
from recovery_run import save


def grade(job):
    from experiments.sweclar.grade import grade as original_grade
    key, batch = job
    root = DEST / key
    folder = selected(root, "audit")
    src = ORIGINAL / batch / key / "protocol.json"
    target = folder / "protocol.json"
    if not target.exists():
        copyfile(src, target)
    if sha(src) != sha(target):
        raise ValueError(key)
    for i in range(1, 5):
        marker = folder / f"grade-{i}.json"
        if marker.exists() or (folder / "graded.json").exists():
            continue
        try:
            original_grade(RELEASE, folder, CFG, True)
        except Exception as exc:
            save(marker, {"error": type(exc).__name__})
            print(key, type(exc).__name__, flush=True)
            if isinstance(exc, ValueError):
                break
        else:
            save(folder / "graded.json", {"attempt": i})


def run(wait):
    preflight()
    configure("workflow-comparison-v5")
    os.environ["SWECLAR_API_KEY"] = sys.stdin.readline().strip()
    if not os.environ["SWECLAR_API_KEY"]:
        raise ValueError("No key")
    remaining = [(key, batch) for key, (batch, _, _, stages) in plan().items() if "audit" in stages]
    end = time.monotonic() + wait
    with ThreadPoolExecutor(max_workers=5) as pool:
        futures = []
        while remaining:
            ready = [j for j in remaining if (DEST / j[0] / "audit.json").exists()]
            futures.extend(pool.submit(grade, j) for j in ready)
            remaining = [j for j in remaining if j not in ready]
            if not remaining or time.monotonic() >= end:
                break
            time.sleep(15)
        for future in futures:
            future.result()
    print("pending", remaining)


if __name__ == "__main__":
    os.umask(0o077)
    run(int(sys.argv[2]))
