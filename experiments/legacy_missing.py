"""Repair empty judge slots after transport failures, without replacing any returned verdict."""
from concurrent.futures import ThreadPoolExecutor
import os
import subprocess
import sys
import time
from urllib.parse import urlsplit

from legacy_recover import DEST, ORIGINAL, RELEASE, configure, plan, preflight, read, save, selected, sha
from legacy_review import HELPER, RUBRIC, SLOTS, flagged, prepare, validate


def pending_audits(profile, after):
    from experiments.sweclar.grade import requests, save_once
    for key, (batch, task, group, phases) in plan().items():
        if "audit" not in phases or not (DEST / key / "audit.json").exists():
            continue
        branch = selected(DEST / key, "audit")
        if not after and not (branch / "grade-4.json").exists():
            continue
        folder = branch / "grading"
        folder.mkdir(exist_ok=True)
        save_once(branch / "protocol.json", read(ORIGINAL / batch / key / "protocol.json"))
        inputs = requests(RELEASE / "SWE-Clar/tasks" / task, read(branch / "audit.json")["answer"])
        for req in inputs:
            name = req["target_ru_id"]
            path = folder / (name + ".json")
            if path.exists():
                validate(read(path), req, profile["model"])
            else:
                source = folder / (name + ".input.json")
                save_once(source, req)
                yield source, path


def pending_reviews(profile, after):
    for folder in sorted({prepare(src, profile["model"]) for src in flagged().values()}):
        for slot in SLOTS:
            path = folder / (slot + ".json")
            if not path.exists() and (after or (folder / f"try-{slot}-4.json").exists()):
                yield folder / "input.json", path


def complete(job):
    source, dest, profile, wave = job
    marker = dest.with_suffix(f".transport-{wave}.json")
    if marker.exists() or dest.exists():
        return
    cmd = [sys.executable, "-B", str(HELPER), "--input", str(source), "--output", str(dest),
           "--model", profile["model"], "--base-url", profile["base_url"], "--key-env", profile["api_key_env"]]
    start = time.monotonic()
    try:
        p = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=420)
        status = {"exit": p.returncode}
    except subprocess.TimeoutExpired:
        status = {"timeout": True}
    save(marker, dict(status, seconds=round(time.monotonic() - start, 2)))
    if dest.exists():
        validate(read(dest), read(source), profile["model"])
    print("Recovered" if dest.exists() else "Pending", dest.stem, flush=True)


def main(mode, wave, workers):
    os.umask(0o077)
    profile = preflight()["judge"]["pi_profile"]
    configure("workflow-comparison-v5")
    if (sha(HELPER) != "df568b0f7c162782a0923406382c0cdbaa8eee1ad52c1f4ea503b6b65288191c"
            or sha(RUBRIC) != "f6deaa587f60928563016fb03adf601b0afac293371f5b99794a4ce09049d734"):
        raise ValueError("Different judge helper")
    os.environ["SWECLAR_API_KEY"] = sys.stdin.readline().strip()
    if not os.environ["SWECLAR_API_KEY"] or mode not in ("after", "reviews", "exhausted"):
        raise ValueError("Invalid request")
    host = urlsplit(profile["base_url"]).hostname
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "localhost,127.0.0.1," + host
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for lookup in ((pending_reviews,) if mode == "reviews" else (pending_audits, pending_reviews)):
            jobs = [(src, dst, profile, wave) for src, dst in lookup(profile, mode != "exhausted")]
            print(lookup.__name__, len(jobs), flush=True)
            list(pool.map(complete, jobs))


if __name__ == "__main__":
    main(sys.argv[2], int(sys.argv[3]), int(sys.argv[4]))
