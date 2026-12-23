"""Judge newly created audits with the immutable, 900-second helper from late grading."""
from concurrent.futures import ThreadPoolExecutor
import os
import re
import subprocess
import sys
import time

from recovery_run import DATA, DEST, ORIGINAL, RELEASE, SOURCE, plan, read, save, sha, verify_environment

HELPER = ORIGINAL / "late-066-W-900/audit/grade_saved_answer.py"


def submit(folder, profile, source, target):
    from experiments.sweclar.grade import save_once
    save_once(folder / (target.stem + ".input.json"), source)
    cmd = [sys.executable, "-B", str(HELPER), "--input", folder / (target.stem + ".input.json"),
           "--output", target, "--model", profile["model"], "--base-url", profile["base_url"],
           "--key-env", profile["api_key_env"]]
    for attempt in (1, 2, 3):
        log = folder / (target.stem + f".try-{attempt}.json")
        if log.exists() or target.exists():
            continue
        start = time.monotonic()
        try:
            proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=960)
            errors = re.findall(r"^([\w.]+(?:Error|Exception|Timeout)):", proc.stderr.decode(errors="replace"),
                                re.MULTILINE)[-3:]
            meta = dict(exit=proc.returncode, errors=errors)
        except subprocess.TimeoutExpired:
            meta = {"timeout": True}
        save(log, dict(meta, seconds=round(time.monotonic()-start, 2)))
        if target.exists():
            return


def judge(job):
    from experiments.sweclar.grade import digest, requests, save_once
    task, answer, profile, folder = job
    folder.mkdir(exist_ok=True)
    data = read(answer)
    if data["task"] != task:
        raise ValueError("Mismatched answer")
    inputs = list(requests(RELEASE / "SWE-Clar/tasks" / task, data["answer"]))
    save_once(folder / "manifest.json", dict(task=task, inputs=digest(inputs), helper=sha(HELPER),
              answer=sha(answer), profile=digest(profile), prompt=sha(HELPER.with_name("understanding_judge.txt"))))
    done = []
    for request in inputs:
        path = folder / (request["target_ru_id"] + ".json")
        if not path.exists():
            submit(folder, profile, request, path)
        if path.exists():
            verdict = read(path)
            if verdict["request"] != request or verdict["model"] != profile["model"]:
                raise ValueError("Changed grading request or model")
            done.append(path.stem)
    if len(done) == len(inputs):
        save_once(folder / "finished.json", done)
    print(folder.parent.name, "judge", len(done), "/", len(inputs), flush=True)


def run(profile, wait):
    remaining = [(t, g) for _, t, g, stage in plan() if stage != "coding"]
    deadline = time.monotonic() + wait
    with ThreadPoolExecutor(max_workers=7) as pool:
        futures = []
        while remaining:
            pending = []
            for task, group in remaining:
                parent = DEST / f"{task}-{group}"
                if (parent / "grading/finished.json").exists():
                    continue
                if not (parent / "audit.json").is_file():
                    pending.append((task, group))
                    continue
                answer = parent / "audit" / str(read(parent / "audit.json")["attempt"]) / "audit.json"
                futures.append(pool.submit(judge, (task, answer, profile, parent / "grading")))
            remaining = pending
            if not remaining or time.monotonic() >= deadline:
                break
            time.sleep(12)
        for future in futures:
            future.result()
    print("pending audits", remaining)


if __name__ == "__main__":
    os.umask(0o077)
    cfg = verify_environment()
    settings = read(DATA / "refresh-missing-066.json")["late_grading"]["settings"]
    rubric = RELEASE / "audit/understanding_judge.txt"
    if sha(HELPER) != settings["adapted"] or sha(HELPER.with_name(rubric.name)) != sha(rubric):
        raise ValueError("Changed grading helper or rubric")
    os.environ["PYTHONPATH"] = str(RELEASE / "harness")
    sys.path[:0] = [str(SOURCE), str(RELEASE / "harness")]
    os.environ["SWECLAR_API_KEY"] = sys.stdin.readline().strip()
    if not os.environ["SWECLAR_API_KEY"]:
        raise ValueError("Missing runtime key")
    run(cfg["judge"]["pi_profile"], int(sys.argv[2]))
