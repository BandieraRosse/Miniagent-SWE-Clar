"""Validate and aggregate the numeric recovery archive. No WSL or model access."""
import argparse
from collections import defaultdict
import csv
from hashlib import sha256
import json
from pathlib import Path
from statistics import mean

from .analyze_sweclar import paired
from .recovery_run import DATA, plan, stages
from .sweclar.grade import read
from .sweclar.plan import load_split

GROUPS = ("G0", "G1", "G2", "G2-W", "G2-W+")
PAIRS = (("G2-W+", "G1"), ("G2-W", "G1"), ("G2-W+", "G2-W"), ("G2", "G1"),
         ("G1", "G0"), ("G2-W+", "G2"), ("G2-W+", "G0"))
SEED = 20261222


def index(rows):
    table = {(r["task"], r["group"]): r for r in rows}
    if len(table) != len(rows):
        raise ValueError("Duplicate condition")
    return table


def frozen():
    rows = []
    for part in ["main", "direct", "static", "dev"]:
        data = read(DATA / f"refresh-{part}-066.json")
        rows.extend(dict(row, batch=part) for row in data["rows"])
    before = index(rows)
    for key, row in index(read(DATA / "refresh-missing-066.json")["late_grading"]["tasks"]).items():
        if before[key]["cs"] is not None:
            raise ValueError("Late judge cannot replace a score")
        before[key].update(cs=row["cs"], scores=row["scores"])
    return before


def validate_units(row):
    units = row["scores"]
    missing = sorted(k for k, score in units.items() if score is None)
    if (missing != row["conflicts"] or not set(units.values()) <= {None, 0, .5, 1}
            or len(units) != row["ru_count"] or not units):
        raise ValueError("Invalid understanding units")
    if row["cs"] != (None if missing else mean(units.values())):
        raise ValueError("Invalid strict understanding mean")
    passed = set(row["passes"])
    if (len(passed) != len(row["passes"]) or not passed <= units.keys() or len(passed) != row["ru_passed"]
            or len(passed) / len(units) != row["ru"] or type(row["resolved"]) is not bool):
        raise ValueError("Invalid implementation scores")


def validate_origin(row, old, stage):
    if row["stage"] != stage or row["batch"] != old["batch"]:
        raise ValueError("Stage outside recovery schedule")
    if old["cs"] is not None and (row["cs"], row["scores"]) != (old["cs"], old["scores"]):
        raise ValueError("A frozen answer was changed")
    if old["ru"] is not None and any(row[k] != old[k] for k in ("ru", "resolved", "ru_passed", "ru_count")):
        raise ValueError("A completed implementation was changed")
    if old.get("conflicts") and sorted(old["conflicts"]) != row["conflicts"]:
        raise ValueError("An original reference conflict disappeared")
    if stage != "clarify" and (row["stop"], row["rounds"]) != (old["stop"], old["rounds"]):
        raise ValueError("A frozen interview was changed")
    if set(row["recovery"]) != (set(stages(stage)) if stage else set()):
        raise ValueError("Missing stage provenance")
    if ("interrupted" in row) != (stage == "coding"):
        raise ValueError("Missing interrupted-workspace diagnostic")


def common_scores(rows):
    """Drop each disputed unit for every policy on the same task, never fill it with zero."""
    tasks = defaultdict(list)
    for row in rows:
        tasks[row["task"]].append(row)
    excluded = {}
    for task, cohort in tasks.items():
        ids = set(cohort[0]["scores"])
        if any(set(r["scores"]) != ids for r in cohort):
            raise ValueError("Unit identifiers differ between groups")
        omit = set().union(*(r["conflicts"] for r in cohort))
        if omit:
            excluded[task] = sorted(omit)
        kept = sorted(ids - omit)
        if not kept:
            raise ValueError("No common units")
        for row in cohort:
            row["cs_common"] = mean(row["scores"][u] for u in kept)
            row["common_count"] = len(kept)
    return excluded


def group_summary(rows):
    valid = [r["cs"] for r in rows if r["cs"] is not None]
    return dict(n=len(rows), strict_n=len(valid), cs=mean(valid) if valid else None,
                common_count=sum(r["common_count"] for r in rows), cs_common=mean(r["cs_common"] for r in rows),
                ru=mean(r["ru"] for r in rows), resolved=sum(r["resolved"] for r in rows),
                units=sum(r["ru_count"] for r in rows), passed=sum(r["ru_passed"] for r in rows),
                rounds=mean(r["rounds"] for r in rows), question_chars=mean(r["question_chars"] for r in rows),
                reply_chars=mean(r["reply_chars"] for r in rows),
                recovery=sum(r["stage"] is not None for r in rows))


def contrast(table, tasks, left, right, metric):
    cells = [(table[t, left][metric], table[t, right][metric]) for t in tasks]
    valid = [(x, y) for x, y in cells if x is not None and y is not None]
    if not valid:
        return dict(n=0)
    diff = [x-y for x, y in valid]
    result = paired(diff, SEED)
    result.update(n=len(valid), ties=diff.count(0), left=mean(x for x, _ in valid),
                  right=mean(y for _, y in valid))
    return result


def panel(rows, tasks, groups, pairs):
    table = index(rows)
    if set(table) != {(t, g) for t in tasks for g in groups}:
        raise ValueError("Incomplete panel")
    excluded = common_scores(rows)
    summary = {g: group_summary([table[t, g] for t in tasks]) for g in groups}
    contrasts = {f"{a} vs {b}": {m: contrast(table, tasks, a, b, m)
                 for m in ("cs", "cs_common", "ru", "resolved")} for a, b in pairs}
    return dict(excluded=excluded, groups=summary, contrasts=contrasts)


def build(rows):
    before = frozen()
    expected = {(t, g): s for _, t, g, s in plan()}
    if index(rows).keys() != before.keys():
        raise ValueError("Unexpected coverage")
    for row in rows:
        key = row["task"], row["group"]
        validate_units(row)
        validate_origin(row, before[key], expected.get(key))
    formal = [r for r in rows if r["batch"] != "dev"]
    dev = [r for r in rows if r["batch"] == "dev"]
    tasks = read(DATA / "refresh-main-066.json")["tasks"]
    main = panel(formal, tasks, GROUPS, PAIRS)
    if any(g["units"] != 249 for g in main["groups"].values()):
        raise ValueError("Wrong formal unit coverage")
    pilot = panel(dev, list(load_split("pilot")), ("G1", "G2-W+"), PAIRS[:1])
    snapshots = [r for r in formal if "interrupted" in r]
    diag = dict(n=len(snapshots), previous=mean(r["interrupted"]["ru_passed"]/r["ru_count"] for r in snapshots),
                current=mean(r["ru"] for r in snapshots),
                previous_pass=sum(r["interrupted"]["resolved"] for r in snapshots),
                current_pass=sum(r["resolved"] for r in snapshots))
    table = index(formal)
    split = {name: {m: contrast(table, list(load_split(name)), "G2-W+", "G1", m)
                    for m in ("cs", "cs_common", "ru", "resolved")} for name in ("formal", "holdout")}
    sources = {p.name: sha256(p.read_bytes()).hexdigest() for p in DATA.glob("refresh-*-066.json")
               if p.name.split("-")[1] in ("main", "direct", "static", "dev", "missing")}
    return dict(seed=SEED, sources=sources, formal=main, dev=pilot, splits=split, interrupted=diag,
                rows=sorted(rows, key=lambda r: (r["batch"] == "dev", r["task"], GROUPS.index(r["group"]))))


def write_csv(data, path):
    fields = ["task", "group", "batch", "stage", "rounds", "stop", "question_chars", "reply_chars",
              "cs", "cs_common", "common_count", "ru", "ru_passed", "ru_count", "resolved"]
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        out = csv.writer(handle)
        out.writerow(fields + ["conflicts", "excluded_from_common", "interrupted_passed", "interrupted_resolved"])
        for row in data["rows"]:
            which = "dev" if row["batch"] == "dev" else "formal"
            omitted = data[which]["excluded"].get(row["task"], [])
            old = row.get("interrupted", {})
            out.writerow([row[k] for k in fields] + [" ".join(row["conflicts"]), " ".join(omitted),
                                                   old.get("ru_passed"), old.get("resolved")])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path, help="Local numeric extraction or published archive")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--csv", type=Path)
    args = parser.parse_args()
    value = read(args.source)
    rows = value if isinstance(value, list) else value["rows"]
    result = build(rows)
    if isinstance(value, dict) and result != value:
        raise ValueError("Published summary did not reproduce")
    if args.output:
        with args.output.open("x", encoding="utf-8", newline="\n") as stream:
            json.dump(result, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
    if args.csv:
        write_csv(result, args.csv)
    print("verified", len(rows), "rows")
    print(json.dumps(result["formal"]["groups"], indent=2))


if __name__ == "__main__":
    main()
