"""Summarize observed outcomes and optionally prepare a masked question-count worksheet."""

import argparse
from collections import Counter
import json
from pathlib import Path
from random import Random
from statistics import mean

from .analyze_sweclar import conversion, selection_counts
from .pilot_status import report, supplemental_folder
from .sweclar.grade import read, save_once
from .sweclar.plan import GROUPS


def worksheet(questions, seed):
    """Keep condition labels and outcome information out of the annotation sheet."""
    shuffled = list(questions)
    Random(seed).shuffle(shuffled)
    sheet, key = [], []
    for number, (task, group, index, question) in enumerate(shuffled, 1):
        label = f"Q{number:04d}"
        sheet.append(dict(id=label, question=question, independent_decisions=None, notes=""))
        key.append(dict(id=label, task=task, group=group, turn=index))
    return sheet, key


def interview(folder, row, questions):
    files = sorted(folder.glob("exchange-*.json"))
    for index, file in enumerate(files, 1):
        questions.append((row["task"], row["group"], index, read(file)["question"]))
    plans = [read(p) for p in folder.glob("question-*.json")]
    correction = sum(p.get("repaired", False) for p in plans)
    if row["rounds"] is None:
        return dict(stop="interrupted", turns=len(files), repairs=correction)
    if len(files) != row["rounds"]:
        raise ValueError("Inconsistent approved question count")
    events = [e for e in read(folder / "dialogue.json")["events"] if e["selected"]]
    if row["group"] in ("G2-P", "G2") and len(events) != len(files):
        raise ValueError("Missing decision event")
    return dict(stop=row["stop"], turns=len(files), repairs=correction, choices=len(events),
                **selection_counts(folder, events))


def observed(rows, field):
    values = [r[field] for r in rows if r[field] is not None]
    return {"n": len(values), "observed_mean": mean(values) if values else None}


def condition(rows, dialogue):
    linked = [r for r in rows if r["cs"] is not None and r["ru"] is not None]
    counts = {k: sum(d.get(k, 0) for d in dialogue)
              for k in ("turns", "repairs", "choices", "multiple_eligible", "policy_differences")}
    return dict(planned=len(rows), linked=len(linked), cs=observed(rows, "cs"), ru=observed(rows, "ru"),
                resolved=sum(r["resolved"] is True for r in rows), conversion=conversion(linked),
                stops=dict(Counter(d["stop"] for d in dialogue)), **counts)


def review(root, split, supplement=None):
    data = report([root], split["formal"], supplement=supplement)
    questions, groups, missing = [], {}, []
    for group in GROUPS:
        rows = [r for r in data["rows"] if r["group"] == group]
        interviews = []
        for row in rows:
            folder = root / f"{row['task']}-{group}"
            if supplement:
                folder = supplemental_folder(root, supplement, row["task"], group)
            interviews.append(interview(folder, row, questions))
            if row["cs"] is None or row["ru"] is None:
                conflicts = [p.stem for p in sorted(folder.glob("grading/RU-???.json"))
                             if read(p)["verdict"]["reference_conflict"]]
                missing.append(dict(task=row["task"], group=group, reference_conflicts=conflicts,
                                    missing_cs=row["cs"] is None, missing_ru=row["ru"] is None))
        groups[group] = condition(rows, interviews)
    extra = [r for r in data["rows"] if len(r["attempts"]) > 1]
    return dict(groups=groups, missing=missing, contrasts=data["contrasts"], supplemental_rows=extra), questions


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--supplement", type=Path, help="Separate sensitivity analysis of API failures without replies")
    parser.add_argument("--worksheet", type=Path, help="New private directory for questions and separate ID key")
    args = parser.parse_args()
    sample = read(Path(__file__).with_name("sweclar") / "split.json")
    summary, questions = review(args.root, sample, args.supplement)
    if args.output:
        save_once(args.output, summary)
    if args.worksheet:
        args.worksheet.mkdir(mode=0o700)
        sheet, key = worksheet(questions, sample["seed"])
        save_once(args.worksheet / "questions.json", sheet)
        save_once(args.worksheet / "key.json", key)
    print(json.dumps(summary, indent=2))
