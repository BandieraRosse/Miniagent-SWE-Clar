"""Audit frozen 0.6.6 runs and export numeric results, without loading any credentials."""

import argparse
from collections import Counter
from hashlib import sha256
from pathlib import Path

from .analyze_sweclar import paired
from .dynamic_report import replay, summarize
from .replication import SEED, STAGES, assignments, protocol
from .replication_snapshot import MAIN_COMMIT, verify
from .sweclar.grade import digest, read, save_once
from .sweclar.plan import load_split
from .workflow_report import condition, dispatch_history, network_rows

MODEL = "gpt-5.6-luna"
PAIRS = (("G2-W+", "G1"), ("G2-W+", "G2-W"), ("G2-W", "G1"))


def check_plan(manifest):
    stage = manifest["stage"]
    if stage not in STAGES:
        raise ValueError("Not a replication plan")
    tasks = assignments(stage)
    if (manifest["protocol"] != protocol(stage) or manifest["tasks"] != tasks
            or manifest["order"] != list(tasks) or manifest["timeout"] != 1800
            or manifest["rounds"] != 3 or manifest["score"] is not True):
        raise ValueError("Unexpected replication design")
    return tasks


def provenance(root, source, manifest):
    snapshot = read(source / "snapshot.json")
    signature = read(root / "replication.json")
    if snapshot["main"] != MAIN_COMMIT or signature["version"] != "0.6.6" or signature["seed"] != SEED:
        raise ValueError("Unexpected core or seed")
    files = snapshot["files"]
    launchers = signature.get("launchers") or {"replication.py": signature.get("launcher")}
    for name, expected in launchers.items():
        if not expected or files.get("experiments/" + name) != expected:
            raise ValueError("Unexpected launcher")
    for name, expected in files.items():
        path = (source / name).resolve(strict=True)
        if not path.is_relative_to(source.resolve()) or sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError("Source snapshot no longer matches the recorded files")
    for name, expected in manifest["inputs"].items():
        if not Path(name).is_absolute() and files.get(name) != expected:
            raise ValueError("Incorrect source or split in run manifest")
    return dict(core=snapshot["main"], experiment=snapshot["experiment"], manifest=digest(manifest),
                signature=digest(signature), requests=signature.get("requests", {}))


def request_count(folder, group):
    total = 0
    paths = [*folder.glob("question-?.json"), *folder.glob("*-error.json"),
             folder / "audit.json", folder / (group + ".json")]
    for path in paths:
        if not path.is_file():
            continue
        settings = read(path)["request_settings"]
        for call in settings:
            if (call["model"], call["reasoning_effort"], call["max_completion_tokens"]) != (MODEL, "high", 16384):
                raise ValueError("Candidate model or budget changed during the run")
        total += len(settings)
    return total


def enrich(root, row):
    folder = root / (row["task"] + "-" + row["group"])
    row["input"] = sha256((folder / "inputs/input.json").read_bytes()).hexdigest()
    row["requests"] = request_count(folder, row["group"])
    row["judge_resumes"] = len(list(folder.glob("judge-resume-*.json")))
    row["errors"] = sorted({read(p)["error"] for p in folder.glob("*-error.json")})
    if row["group"] == "G2" and row["rounds"] is not None:
        row.update(replay(folder, row["group"], row["rounds"]))


def summarize_pairs(rows, tasks, groups, pairs=PAIRS):
    pairs = [(left, right) for left, right in pairs if left in groups and right in groups]
    summary = summarize(rows, tasks, SEED, groups=groups, pairs=pairs)
    table = {(r["task"], r["group"]): r for r in rows}
    for left, right in pairs:
        diff = summary["contrasts"][f"{left} vs {right}"]
        for metric in ("cs", "ru"):
            scores = [(table[t, left][metric], table[t, right][metric]) for t in tasks]
            delta = [a - b for a, b in scores if a is not None and b is not None]
            if len(delta) >= 2:
                diff[metric]["matched_bootstrap95"] = paired(delta, SEED)["bootstrap95"]
    return summary


def dispatch(root, rows):
    history = dispatch_history(root, rows)
    pacing = []
    for entry in sorted(root.glob("pace-*.json")):
        record = read(entry)
        names = record["interrupted"]
        if len(names) != 12:
            raise ValueError("Incomplete pacing window")
        matched = [h for h in history if names.keys() <= set(h["conditions"])]
        if len(matched) != 1 or any(value != (key in matched[0]["interrupted"]) for key, value in names.items()):
            raise ValueError("Pacing record differs from the closed conditions")
        pacing.append(dict(workers=record["workers"], previous=record["previous"], reason=record["reason"],
                           seconds=record["seconds"], completed=record["completed"], interrupted=sum(names.values())))
    return history, pacing


def export(root, source, supplement=None):
    manifest = read(root / "manifest.json")
    stage = manifest["stage"]
    tasks = check_plan(manifest)
    verify("dev" if stage == "refresh-dev" else "formal", (source / "snapshot.json").read_bytes())
    provenance_data = provenance(root, source, manifest)
    expected = {f"{task}-{g}" for task, order in tasks.items() for g in order}
    if {p.name for p in root.iterdir() if p.is_dir()} != expected:
        raise ValueError("Missing or extra conditions")
    checks = {}
    rows = [condition(root, t, g, checks) for t, order in tasks.items() for g in order]
    settings = checks["protocol"]
    if (settings["model"], settings["effort"], settings["version"], settings["rounds"]) != (
            MODEL, "high", protocol(stage), 3):
        raise ValueError("Unexpected candidate settings")
    for row in rows:
        enrich(root, row)
    data = dict(stage=stage, seed=SEED, protocol=protocol(stage), tasks=list(tasks), provenance=provenance_data)
    if supplement is not None:
        if read(supplement / "replication.json") != read(root / "replication.json"):
            raise ValueError("Changed supplemental launcher")
        added = network_rows(root, supplement, tasks, rows, checks)
        for row in added:
            enrich(supplement, row)
        data.update(sensitivity=True, supplemental_rows=added)
        data["dispatch"], data["pacing"] = dispatch(supplement, added)
    else:
        data["rows"] = rows
        data["dispatch"], data["pacing"] = dispatch(root, rows)
    groups = STAGES[stage]
    data.update(summarize_pairs(rows, tasks, groups))
    data["errors"] = dict(Counter(error for r in rows for error in r["errors"]))
    if stage != "refresh-dev":
        data["splits"] = {}
        for name in ("formal", "holdout"):
            split = load_split(name)
            subset = [r for r in rows if r["task"] in split]
            data["splits"][name] = summarize_pairs(subset, split, groups)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--supplement", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = export(args.root, args.source, args.supplement)
    save_once(args.output, report)
    for group, stats in report["groups"].items():
        print(group, stats["cs"], stats["ru"], stats["passed"], stats["planned"])


if __name__ == "__main__":
    main()
