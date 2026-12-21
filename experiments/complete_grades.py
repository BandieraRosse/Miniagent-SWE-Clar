"""Resume missing independent judge calls for finished workflow conditions only."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
from pathlib import Path
from time import time_ns

from .sweclar.batch import _run
from .sweclar.grade import read, save_once
from .replication import assignments


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verdicts(folder):
    return {p.name: sha(p) for p in folder.glob("grading/RU-???.json")}


def pending(folder, task, group):
    status = folder.with_suffix(".status.json")
    if not status.is_file():
        return False
    record = read(status)
    if (record["task"], record["group"]) != (task, group):
        raise ValueError("Unexpected recorded condition")
    if not record.get("grade") or record["grade"].get("exit") == 0:
        return False
    grading = folder / "grading"
    if (grading / "summary.json").exists() or not (grading / "manifest.json").is_file():
        return False
    if not (folder / "audit.json").is_file() or (folder / "audit-failed.json").exists():
        return False
    # A conflicting judgment must not be retried or silently turned into a score.
    if any(read(p)["verdict"]["reference_conflict"] for p in grading.glob("RU-???.json")):
        return False
    return True


def resume_one(args, folder):
    before = verdicts(folder)
    result = _run("grade", ["--release", args.release, "--config", args.config,
                            "--run", folder, "--score"], 1800)
    if not before.items() <= verdicts(folder).items():
        raise ValueError("Saved verdict changed")
    save_once(folder / f"judge-resume-{time_ns()}.json", dict(before=before, result=result))
    ok = result.get("exit") == 0
    print(folder.name, "restored" if ok else "incomplete", flush=True)
    return ok


def resume(args):
    manifest = read(args.output / "manifest.json")
    tasks = assignments(manifest["stage"])
    if manifest["tasks"] != tasks or not manifest["score"]:
        raise ValueError("Wrong scoring plan")
    paths = {str(args.config): args.config,
             "experiments/sweclar/grade.py": Path(__file__).parent / "sweclar/grade.py"}
    if any(sha(path) != manifest["inputs"][name] for name, path in paths.items()):
        raise ValueError("Judge runner or model configuration changed")
    jobs = [args.output / f"{task}-{g}" for task, order in tasks.items() for g in order
            if pending(args.output / f"{task}-{g}", task, g)]
    print("Missing independent grades", len(jobs), flush=True)
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        results = list(pool.map(lambda folder: resume_one(args, folder), jobs))
    if not all(results):
        raise SystemExit("Some judgments remain incomplete")


def main():
    import fcntl

    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("release", "config", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--workers", type=int, choices=range(1, 5), default=2)
    args = parser.parse_args()
    with (args.output / "judge-resume.lock").open("a", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        resume(args)


if __name__ == "__main__":
    main()
