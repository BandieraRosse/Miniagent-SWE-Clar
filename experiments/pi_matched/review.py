"""Repeat flagged judgments only. The candidate and its approved dialogue stay frozen."""

import os
import re
import sys
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

from prepare import ROOT, SRC, config, read
from extract import numeric, requests
from experiments.sweclar.grade import save_once


def flags():
    requests_seen = []
    for t in read(ROOT / "manifest.json")["tasks"]:
        p = ROOT / t
        if not (p / "audit.json").exists():
            continue
        for req in requests(SRC / "SWE-Clar/tasks" / t, read(p / "audit.json")["answer"]):
            k = req["target_ru_id"]
            src = p / "grading" / (k + ".json")
            if not src.exists() or not numeric(src, req)["conflict"]:
                continue
            folder = p / "repeat" / k
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            save_once(folder / "input.json", req)
            for i in (1, 2, 3):
                if not (folder / f"{i}.json").exists():
                    requests_seen.append((folder, i))
    return requests_seen


def vote(job):
    folder, i = job
    dest = folder / f"{i}.json"
    profile = config()["judge"]["pi_profile"]
    cmd = [
        sys.executable,
        "-B",
        SRC / "audit/grade_saved_answer.py",
        "--input",
        folder / "input.json",
        "--output",
        dest,
        "--model",
        profile["model"],
        "--base-url",
        profile["base_url"],
        "--key-env",
        profile["api_key_env"],
    ]
    for delay in (0, 20, 60):
        if dest.exists():
            break
        time.sleep(delay)
        if dest.exists():
            break
        started = time.monotonic()
        try:
            proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=420)
            info = proc.stderr.decode(errors="replace")
            names = re.findall(r"^([a-zA-Z_.]+(?:Error|Exception|Timeout)):", info, re.MULTILINE)
            status = dict(exit=proc.returncode, errors=names[-2:],
                          http=re.findall(r"\b(?:4\d\d|5\d\d)\b", info)[-1:])
        except subprocess.TimeoutExpired:
            status = dict(timeout=True)
        print(folder.parent.parent.name, folder.name, i, status, round(time.monotonic()-started, 1), flush=True)
    if not dest.exists():
        return False
    numeric(dest, read(folder / "input.json"))
    print(folder.parent.parent.name, folder.name, i, "graded", flush=True)
    return True


if __name__ == "__main__":
    os.umask(0o077)
    pending = flags()
    print(len(pending), "remaining blinded repeats", flush=True)
    if sys.argv[1:] == ["review"] and pending:
        os.environ["SWECLAR_API_KEY"] = sys.stdin.readline().strip()
        assert os.environ["SWECLAR_API_KEY"]
        with ThreadPoolExecutor(max_workers=3) as pool:
            done = list(pool.map(vote, pending))
        sys.exit(int(not all(done)))
