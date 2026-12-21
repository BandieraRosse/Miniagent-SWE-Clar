"""Exploratory G2/G1 analysis. Keep paired CS and its two thresholds together."""

import argparse
import json
from pathlib import Path
from statistics import mean

from .analyze_sweclar import paired
from .sweclar.grade import read, save_once


GROUPS = ("G1", "G2")


def thresholds(row):
    values = list(row["scores"].values())
    if not values or any(type(v) not in (int, float) or v not in (0, 0.5, 1) for v in values):
        raise ValueError("Expected official three-level scores")
    if mean(values) != row["cs"]:
        raise ValueError("Inconsistent CS")
    return {"at_least_partial": mean(v > 0 for v in values),
            "full": mean(v == 1 for v in values), "cs": row["cs"]}


def contrast(pairs, seed):
    if not pairs:
        raise ValueError("No paired observations")
    output = {}
    for key in pairs[0][0]:
        a, b = zip(*[(left[key], right[key]) for left, right in pairs])
        delta = paired([y - x for x, y in zip(a, b)], seed)
        delta["ties"] = len(pairs) - delta["positive"] - delta["negative"]
        output[key] = dict(G1=mean(a), G2=mean(b), difference=delta)
    return output


def understanding(table, tasks, seed):
    included, pairs, units = [], [], 0
    for task in tasks:
        a, b = (table[task, g] for g in GROUPS)
        if a["cs"] is None or b["cs"] is None:
            continue
        if a["scores"].keys() != b["scores"].keys():
            raise ValueError("Mismatched requirement units")
        units += len(a["scores"])
        included.append(task)
        pairs.append((thresholds(a), thresholds(b)))
    return dict(tasks=included, units=units, **contrast(pairs, seed))


def question_counts(root, table, tasks):
    """Export lengths only. Interrupted interviews do not count as zero-length."""
    counts = {}
    for task in tasks:
        for group in GROUPS:
            row = table[task, group]
            if row["rounds"] is None:
                continue
            folder = root / f"{task}-{group}"
            transcript = read(folder / "frozen.json")["evidence"]["messages"]
            questions = [m["content"] for m in transcript if m["role"] == "candidate"]
            if len(questions) != row["rounds"] or len(transcript) != 2 * len(questions):
                raise ValueError("Incomplete frozen dialogue")
            counts.setdefault(task, {})[group] = list(map(len, questions))
    return counts


def interaction(table, tasks, counts, seed):
    included, pairs = [], []
    for task in tasks:
        if any(table[task, g]["rounds"] is None for g in GROUPS):
            continue
        group_values = []
        for group in GROUPS:
            row = table[task, group]
            lengths = counts[task][group]
            if len(lengths) != row["rounds"] or any(type(n) is not int or n < 1 for n in lengths):
                raise ValueError("Invalid question lengths")
            if "usage" in row and sum(lengths) != row["usage"]["question_chars"]:
                raise ValueError("Question lengths differ from run record")
            group_values.append(dict(question_chars=sum(lengths), turns=len(lengths)))
        included.append(task)
        pairs.append(group_values)
    return dict(tasks=included, **contrast(pairs, seed))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, help="Reconstruct anonymous lengths from the original WSL runs")
    parser.add_argument("--output", type=Path, help="Optional new report path")
    args = parser.parse_args()
    base = Path(__file__).parent
    data = base / "results"
    split = read(base / "sweclar/split.json")
    seed, tasks = split["seed"], list(split["formal"])
    rows = read(data / "formal-coverage.json")["rows"]
    table = {(r["task"], r["group"]): r for r in rows}
    if len(table) != len(rows) or set(table) != {(t, g) for t in tasks for g in split["formal"][t]}:
        raise ValueError("Expected all scheduled conditions exactly once")
    path = data / "question-lengths.json"
    if args.root:
        save_once(path, question_counts(args.root, table, tasks))
    original = understanding(table, tasks, seed)
    length_stats = interaction(table, tasks, read(path), seed)
    for row in read(data / "formal-sensitivity.json")["supplemental_rows"]:
        key = row["task"], row["group"]
        if table[key]["cs"] is not None:
            raise ValueError("Supplement cannot replace a recorded score")
        table[key] = row
    report = dict(exploratory=True, seed=seed, main=original, interaction=length_stats,
                  sensitivity=understanding(table, tasks, seed))
    if args.output:
        save_once(args.output, report)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
