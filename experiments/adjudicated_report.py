"""Reproduce the course report from frozen P1 grades and a separate decision log."""
import argparse
import csv
import json
from pathlib import Path
from statistics import mean

from .legacy_report import adjudicate
from .recovery_report import GROUPS, PAIRS, SEED, contrast, index, validate_units
from .recovery_run import DATA, read, sha

SOURCE = DATA / "review-053-066.json"
LOG = DATA / "decisions-053-066.json"
REPORT = DATA / "adjudicated-053-066.json"
RULES = {"entry": .5, "display": .5, "contradiction": 0, "unanswered": 0,
         "exception": 1, "complete": 1, "invoice": None}


def decisions(source, log):
    cases = {(c["version"], c["task"], c["group"], c["unit"]): c for c in source["reviews"]}
    results = {}
    for version, task, group, unit, initial, score, reason in log["cases"]:
        key = version, "SWECLAR-" + task, group, f"RU-{unit:03}"
        if key not in cases or key in results or initial not in (0, .5, 1):
            raise ValueError(f"Invalid flag record {key}")
        repeat, _ = adjudicate(cases[key]["votes"])
        if repeat is not None:
            if reason != "repeat" or score != repeat:
                raise ValueError(f"Automatic decision changed {key}")
        elif reason not in RULES or score != RULES[reason]:
            raise ValueError(f"Unrecognized decision {key}")
        results[key] = (initial, repeat, score, reason)
    if cases.keys() != results.keys() or len(results) != 23:
        raise ValueError("Incomplete decisions")
    return results


def score_row(version, row, flags):
    validate_units(row)
    first, reviewed, final, reasons = {}, {}, {}, {}
    for unit, score in row["scores"].items():
        values = (score, score, score, "original")
        if score is None:
            values = flags[version, row["task"], row["group"], unit]
        first[unit], reviewed[unit], final[unit], reasons[unit] = values
    if sorted(u for u, s in reviewed.items() if s is None) != row["pending"]:
        raise ValueError("P1 review mismatch")
    pending = [u for u, s in final.items() if s is None]
    result = {k: row[k] for k in ("task", "group", "batch", "rounds", "question_chars", "reply_chars",
                                  "cs_reviewed", "ru", "ru_passed", "ru_count", "resolved", "passes")}
    return dict(result, first=first, after_repeat=reviewed, scores=final, reasons=reasons, pending=pending,
                cs=None if pending else mean(final.values()),
                cs_min=mean(0 if v is None else v for v in final.values()),
                cs_max=mean(1 if v is None else v for v in final.values()))


def summary(rows):
    valid = [r["cs"] for r in rows if r["cs"] is not None]
    stats = {m: mean(r[m] for r in rows)
             for m in ("cs_min", "cs_max", "ru", "rounds", "question_chars", "reply_chars")}
    return dict(stats, cs=mean(valid), cs_n=len(valid), passed=sum(r["ru_passed"] for r in rows),
                units=sum(r["ru_count"] for r in rows), resolved=sum(r["resolved"] for r in rows))


def build():
    log, source = read(LOG), read(SOURCE)
    if log["source_sha256"] != sha(SOURCE):
        raise ValueError("Frozen P1 source changed")
    flags = decisions(source, log)
    tasks = source["tasks"]
    result = dict(protocol=log["protocol"], source_sha256=sha(SOURCE), decisions_sha256=sha(LOG),
                  seed=SEED, tasks=tasks, versions={})
    for version, panel in source["versions"].items():
        rows = [score_row(version, r, flags) for r in panel["rows"]]
        table = index(rows)
        groups = {g: summary([table[t, g] for t in tasks]) for g in GROUPS}
        comparisons = {}
        for a, b in PAIRS:
            key = f"{a} vs {b}"
            old = panel["comparisons"][key]
            comparisons[key] = dict(cs=contrast(table, tasks, a, b, "cs"), ru=old["ru"], resolved=old["resolved"],
                                    cs_bounds=[mean(table[t, a][lo] - table[t, b][hi] for t in tasks)
                                               for lo, hi in (("cs_min", "cs_max"), ("cs_max", "cs_min"))])
        result["versions"][version] = dict(groups=groups, comparisons=comparisons, rows=rows)
    return result


def export(report, folder):
    folder.mkdir(parents=True, exist_ok=True)
    fields = ["task", "group", "cs", "cs_reviewed", "cs_min", "cs_max", "ru", "ru_passed", "ru_count",
              "resolved", "rounds", "question_chars", "reply_chars", "batch"]
    with (folder / "scores.csv").open("w", encoding="utf-8-sig", newline="") as f, \
            (folder / "units.csv").open("w", encoding="utf-8-sig", newline="") as u:
        scores, units = csv.writer(f), csv.writer(u)
        scores.writerow(["version", *fields, "pending"])
        units.writerow(["version", "task", "group", "unit", "first", "flagged", "after_repeat",
                        "adjudicated", "reason", "passed"])
        for version, panel in report["versions"].items():
            for row in panel["rows"]:
                prefix = ["0." + ".".join(version[1:]), row["task"], row["group"]]
                scores.writerow([prefix[0], *[row[k] for k in fields], " ".join(row["pending"])])
                for unit, value in row["scores"].items():
                    reason = row["reasons"][unit]
                    units.writerow([*prefix, unit, row["first"][unit], reason != "original",
                                    row["after_repeat"][unit], value, reason, unit in row["passes"]])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Update the derived report only")
    parser.add_argument("--csv", type=Path)
    args = parser.parse_args()
    report = build()
    if args.write:
        REPORT.write_text(json.dumps(report, separators=(",", ":")) + "\n", encoding="utf-8", newline="\n")
    if read(REPORT) != report:
        raise ValueError("Derived report does not reproduce")
    if args.csv:
        export(report, args.csv)
    for v, panel in report["versions"].items():
        for g, s in panel["groups"].items():
            print(v, g, s["cs_n"], f'{s["cs"]:.2%}', f'{s["ru"]:.2%}', s["resolved"])


if __name__ == "__main__":
    main()
