"""Offline reconstruction of both recovered five-group panels, including disputed grades."""
from collections import Counter
from copy import deepcopy
import csv
import json
from pathlib import Path
from statistics import mean, median
import sys

from experiments.analyze_sweclar import paired
from experiments.recovery_report import GROUPS, PAIRS, SEED, contrast, index, validate_units
from experiments.recovery_run import DATA, read, sha


def adjudicate(votes):
    if len(votes) != 3 or any(type(v["conflict"]) is not bool or v["score"] not in (0, .5, 1) for v in votes):
        raise ValueError("Invalid votes")
    valid = Counter(v["score"] for v in votes if not v["conflict"])
    agreed = next((k for k, n in valid.items() if n >= 2), None)
    return agreed, median(v["score"] for v in votes)


def review(rows, cases, version):
    lookup = {(c["task"], c["group"], c["unit"]): c for c in cases}
    expected = {(r["task"], r["group"], u) for r in rows for u in r["conflicts"]}
    if len(lookup) != len(cases) or set(lookup) != expected:
        raise ValueError("Unexpected, missing or duplicate review")
    for row in rows:
        validate_units(row)
        clean = dict(row["scores"])
        estimate = dict(clean)
        for unit in row["conflicts"]:
            case = lookup[row["task"], row["group"], unit]
            if case["version"] != version:
                raise ValueError("Wrong review version")
            clean[unit], estimate[unit] = adjudicate(case["votes"])
        row["pending"] = sorted(u for u, s in clean.items() if s is None)
        row["cs_reviewed"] = None if row["pending"] else mean(clean.values())
        row["cs_median"] = mean(estimate.values())
        row["cs_min"] = mean(0 if s is None else s for s in clean.values())
        row["cs_max"] = mean(1 if s is None else s for s in clean.values())


def old_check(rows):
    from legacy_recover import matrix, plan
    known, jobs = matrix(), plan()
    table = index(rows)
    if table.keys() != known.keys():
        raise ValueError("Different coverage")
    for (task, group), (batch, old) in known.items():
        r = table[task, group]
        phases = jobs.get(task + "-" + group, ([],))[-1]
        if r["batch"] != batch or set(r["recovery"]) != set(phases):
            raise ValueError("Different plan")
        if old["ru"] is not None and any(r[k] != old[k] for k in ("ru", "ru_passed", "resolved")):
            raise ValueError("Changed code acceptance")
        if old["cs"] is not None and (old["cs"] != r["cs"] or r["scores"] != old["scores"]):
            raise ValueError("Changed original score")
        if "clarify" not in phases and old["rounds"] != r["rounds"]:
            raise ValueError("Changed interview")


def summarize(rows):
    summary = {k: mean(r[k] for r in rows) for k in
               ("cs_median", "cs_min", "cs_max", "ru", "rounds", "question_chars", "reply_chars")}
    for k in ("cs", "cs_reviewed"):
        scores = [r[k] for r in rows if r[k] is not None]
        summary[k] = mean(scores) if scores else None
        summary[k + "_n"] = len(scores)
    summary.update(resolved=sum(r["resolved"] for r in rows), passed=sum(r["ru_passed"] for r in rows),
                   units=sum(r["ru_count"] for r in rows), pending=sum(len(r["pending"]) for r in rows))
    return summary


def compare(table, tasks, a, b):
    result = {m: contrast(table, tasks, a, b, m) for m in ("cs", "cs_reviewed", "cs_median", "ru", "resolved")}
    result["review_bounds"] = [mean(table[t, a][low] - table[t, b][high] for t in tasks)
                               for low, high in (("cs_min", "cs_max"), ("cs_max", "cs_min"))]
    return result


def build(old, votes):
    old = deepcopy(old)
    old_check(old)
    new = [r for r in read(DATA / "recovery-066.json")["rows"] if r["batch"] != "dev"]
    tasks = read(DATA / "refresh-main-066.json")["tasks"]
    if set(v["version"] for v in votes) != {"053", "066"} or len(tasks) != len(set(tasks)) or len(tasks) != 49:
        raise ValueError("Unexpected cohort")
    result = dict(seed=SEED, tasks=tasks, reviews=votes, versions={}, changes={})
    for r in old:
        for name in ("cs_median", "cs_min", "cs_max", "pending", "cs_reviewed"):
            r.pop(name, None)
    tables = []
    for version, rows in (("053", old), ("066", new)):
        table = index(rows)
        if set(table) != {(t, g) for t in tasks for g in GROUPS}:
            raise ValueError("Incomplete matrix")
        review(rows, [v for v in votes if v["version"] == version], version)
        tables.append(table)
        groups = {g: summarize([table[t, g] for t in tasks]) for g in GROUPS}
        if any(g["units"] != 249 for g in groups.values()):
            raise ValueError("Different number of units")
        comparisons = {f"{a} vs {b}": compare(table, tasks, a, b) for a, b in PAIRS}
        result["versions"][version] = dict(groups=groups, comparisons=comparisons, rows=rows)
    for task in tasks:
        if len({tuple(sorted(table[task, g]["scores"])) for table in tables for g in GROUPS}) != 1:
            raise ValueError("Mismatched RU identifiers")
    for group in ("G2-W", "G2-W+"):
        changes = {}
        for metric in ("cs_median", "ru", "resolved"):
            values = [[table[t, group][metric] - table[t, "G1"][metric] for t in tasks] for table in tables]
            changes[metric] = paired([y-x for x, y in zip(*values)], SEED)
        result["changes"][group] = changes
    result["source_066"] = sha(DATA / "recovery-066.json")
    return result


def export_csv(result, path):
    keys = ["task", "group", "batch", "cs", "cs_reviewed", "cs_median", "cs_min", "cs_max", "ru",
            "ru_passed", "ru_count", "resolved", "rounds", "question_chars", "reply_chars"]
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["version", *keys, "original_flags", "pending", "recovered_stages"])
        for version, report in result["versions"].items():
            for row in report["rows"]:
                writer.writerow(["0." + ".".join(version[1:]), *[row[k] for k in keys],
                                 " ".join(row["conflicts"]), " ".join(row["pending"]), " ".join(row["recovery"])])


def main():
    if len(sys.argv) == 2:
        original = read(Path(sys.argv[1]))
        result = build(original["versions"]["053"]["rows"], original["reviews"])
        if result != original:
            raise ValueError("Summary does not reproduce")
    else:
        result = build(read(Path(sys.argv[1])), read(Path(sys.argv[2])))
        with Path(sys.argv[3]).open("x", encoding="utf8", newline="\n") as f:
            json.dump(result, f, separators=(",", ":"))
            f.write("\n")
        export_csv(result, Path(sys.argv[4]))
    for v, report in result["versions"].items():
        for g, s in report["groups"].items():
            print(v, g, s["cs_reviewed_n"], s["cs_median"], s["ru"], s["resolved"])


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    main()
