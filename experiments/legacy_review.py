"""Three fixed repeats of each flagged grade. Same official helper, model and rubric."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import sys
import time

from legacy_recover import (DATA, DEST, ORIGINAL, RELEASE, configure, matrix, plan, preflight,
                            read, save, selected, sha)

OUT = ORIGINAL / "review-053-066-v1"
HELPER = RELEASE / "audit/grade_saved_answer.py"
RUBRIC = HELPER.with_name("understanding_judge.txt")
SLOTS = ("1", "2", "3")


def flagged():
    todo = {}
    for (task, group), (batch, old) in matrix().items():
        if old["cs"] is not None:
            continue
        key = f"{task}-{group}"
        if "audit" in plan().get(key, (None, None, None, []))[3]:
            if not (DEST / key / "audit.json").exists():
                continue
            origin = selected(DEST / key, "audit")
        else:
            origin = ORIGINAL / batch / key
        for p in sorted((origin / "grading").glob("RU-???.json")):
            if read(p)["verdict"]["reference_conflict"]:
                todo["053", task, group, p.stem] = p
    for r in read(DATA / "recovery-066.json")["rows"]:
        if r["batch"] == "dev":
            continue
        for unit in r["conflicts"]:
            src = ORIGINAL / ("refresh-" + r["batch"] + "-066") / (r["task"] + "-" + r["group"])
            todo["066", r["task"], r["group"], unit] = src / "grading" / (unit + ".json")
    return todo


def validate(record, request, model):
    v = record["verdict"]
    if (record["request"] != request or record["model"] != model or record["complete"] != (not v["reference_conflict"])
            or v["ru_id"] != request["target_ru_id"] or record["prompt"] != RUBRIC.read_text(encoding="utf8")
            or v["score"] != {"correct": 1, "partial": .5, "incorrect": 0}[v["label"]]):
        raise ValueError("Grade does not match original input")
    return {"score": v["score"], "conflict": v["reference_conflict"]}


def prepare(source, model):
    from experiments.sweclar.grade import requests, save_once
    audit = read(source.parents[1] / "audit.json")
    item, = [q for q in requests(RELEASE / "SWE-Clar/tasks" / audit["task"], audit["answer"])
             if q["target_ru_id"] == source.stem]
    if not validate(read(source), item, model)["conflict"]:
        raise ValueError("Only flagged units are eligible")
    folder = OUT / sha(source)
    folder.mkdir(parents=True, exist_ok=True)
    save_once(folder / "input.json", item)
    return folder


def vote(job):
    folder, slot, profile = job
    path = folder / (slot + ".json")
    cmd = [sys.executable, "-B", str(HELPER), "--input", str(folder / "input.json"),
           "--output", str(path), "--model", profile["model"], "--base-url", profile["base_url"],
           "--key-env", profile["api_key_env"]]
    for i in range(1, 5):
        log = folder / f"try-{slot}-{i}.json"
        if path.exists() or log.exists():
            continue
        start = time.monotonic()
        try:
            p = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=420)
            meta = {"exit": p.returncode}
        except subprocess.TimeoutExpired:
            meta = {"timeout": True}
        save(log, dict(meta, seconds=round(time.monotonic() - start, 2)))
    if not path.exists():
        print("Missing", folder.name[:10], slot, flush=True)
        return
    validate(read(path), read(folder / "input.json"), profile["model"])
    print("Validated", folder.name[:10], slot, flush=True)


def decisions(model):
    results = []
    for (version, task, group, unit), src in sorted(flagged().items()):
        folder = prepare(src, model)
        item = read(folder / "input.json")
        votes = [validate(read(folder / (slot + ".json")), item, model) for slot in SLOTS]
        results.append(dict(version=version, task=task, group=group, unit=unit, original=sha(src),
                            request=sha(folder / "input.json"), votes=votes))
    return results


def main():
    os.umask(0o077)
    profile = preflight()["judge"]["pi_profile"]
    configure("workflow-comparison-v5")
    if (sha(HELPER) != "df568b0f7c162782a0923406382c0cdbaa8eee1ad52c1f4ea503b6b65288191c"
            or sha(RUBRIC) != "f6deaa587f60928563016fb03adf601b0afac293371f5b99794a4ce09049d734"):
        raise ValueError("Unexpected grading material")
    if sys.argv[1] == "export":
        return save(Path(sys.argv[2]), decisions(profile["model"]))
    os.environ["SWECLAR_API_KEY"] = sys.stdin.readline().strip()
    if not os.environ["SWECLAR_API_KEY"]:
        raise ValueError("No key")
    folders = sorted({prepare(src, profile["model"]) for src in flagged().values()})
    jobs = [(folder, slot, profile) for slot in SLOTS for folder in folders if not (folder / (slot + ".json")).exists()]
    print(len(folders), "flagged units,", len(jobs), "pending repeats", flush=True)
    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(vote, jobs))


if __name__ == "__main__":
    main()
