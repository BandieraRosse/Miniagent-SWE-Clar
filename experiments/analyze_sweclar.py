"""Verify matched results and export only aggregate figures and per-task numbers."""

import argparse
import hashlib
import json
from pathlib import Path
from random import Random
from statistics import mean

from .sweclar.grade import collect, digest, read, save_once
from .sweclar.plan import GROUPS, protocol_groups
from .sweclar.report import summarize


def _total(rows, name):
    if any(type(row.get(name)) is not int or row.get(name + "_missing") for row in rows):
        return None
    return sum(row[name] for row in rows)


def counts(folder, group, grades):
    stages = [folder / name for name in ("audit.json", group + ".json")] + list(folder.glob("question-*.json"))
    records = [read(path) for path in stages]
    usage = [stage["usage"] for stage in records]
    settings = [item for stage in records for item in stage["request_settings"]]
    exchanges = [read(p) for p in folder.glob("exchange-*.json")]
    roles = [row for exchange in exchanges for row in exchange["usage"]]
    result = {"candidate": {field: _total(usage, field) for field in ("prompt", "completion", "cached")},
              "candidate_requests": len(settings), "question_chars": sum(len(e["question"]) for e in exchanges)}
    if all("repaired" in stage for stage in records):
        result.update(repairs=sum(stage["repaired"] for stage in records), tools=_total(records, "tool_calls"),
                      candidate_seconds=sum(stage["seconds"] for stage in records),
                      client_review_seconds=sum(exchange["seconds"] for exchange in exchanges))
    for role in ("client", "supervisor"):
        result[role] = {key: _total([row[role] for row in roles], key)
                        for key in ("input_tokens", "output_tokens", "cache_read_tokens", "llm_calls")}
    result["judge"] = {key: _total([g.get("usage") or {} for g in grades], key)
                       for key in ("prompt_tokens", "completion_tokens")}
    return result


def read_scores(folder, task):
    audit = read(folder / "audit.json")
    grade = folder / "grading"
    manifest = read(grade / "manifest.json")
    files = sorted(grade.glob("RU-???.input.json"))
    inputs = [read(path) for path in files]
    if not inputs or digest(inputs) != manifest["inputs"]:
        raise ValueError("Incomplete or changed grading inputs")
    if any(f.name != item["target_ru_id"] + ".input.json" for f, item in zip(files, inputs)):
        raise ValueError("Mismatched RU filenames")
    grades = [read(f.with_suffix("").with_suffix(".json")) for f in files]
    if any(a != task for a in (audit["task"], manifest["task"])):
        raise ValueError("Task mismatch")
    scores = collect(grade, inputs, grades[0]["model"], grades[0]["prompt"])
    if digest(grades[0]["prompt"]) != manifest["prompt"] or read(grade / "summary.json") != dict(task=task, **scores):
        raise ValueError("Incomplete or inconsistent scores")
    return scores, grades


def selection_counts(folder, choices):
    multiple = switches = 0
    for number, event in enumerate(choices, 1):
        plan = read(folder / f"question-{number}.json")["answer"]
        eligible = [item["id"] for item in plan["candidates"] if item["id"] not in event["excluded"]]
        if event["selected"] not in eligible or event["ranked"] not in eligible:
            raise ValueError("Selected decision was not eligible")
        first = event["preferred"] if event["preferred"] in eligible else eligible[0]
        multiple += len(eligible) > 1
        switches += event["ranked"] != first
    return dict(multiple_eligible=multiple, policy_differences=switches)


def run_row(folder):
    protocol = read(folder / "protocol.json")
    group, task = protocol["group"], protocol["task"]
    if group not in protocol_groups(protocol["version"]) or protocol["trace"]:
        raise ValueError("Expected one experimental group")
    if hashlib.sha256((folder / "prompts.json").read_bytes()).hexdigest() != protocol["prompts_sha256"]:
        raise ValueError("Prompts changed after the run")
    result = read(folder / f"{group}-evaluation/result.json")
    coding = summarize(result)
    units = sorted(result["metrics"]["per_slot_results"])
    scores, grades = read_scores(folder, task)
    if coding["task"] != task or set(scores["scores"]) != set(units):
        raise ValueError("Mismatched coding and grading results")
    dialogue = read(folder / "dialogue.json")
    choices = [e for e in dialogue["events"] if e["selected"]]
    if dialogue["rounds"] != len(read(folder / "frozen.json")["evidence"]["messages"]) // 2:
        raise ValueError("Wrong dialogue length")
    settings = {key: protocol[key] for key in ("version", "model", "effort", "config_sha256", "prompts_sha256", "rounds")}
    settings["judge"] = grades[0]["model"]
    settings["rubric"] = hashlib.sha256(grades[0]["prompt"].encode()).hexdigest()
    if protocol["version"] >= 2:
        manifest = read(folder / "grading/manifest.json")
        settings.update(judge_helper=manifest["helper"], judge_profile=manifest["profile"])
    selection = selection_counts(folder, choices) if protocol["version"] >= 2 else {}
    return {**coding, **scores, **selection, "group": group, "rounds": dialogue["rounds"], "stop": dialogue["stop"],
            "ru": coding["ru_passed"] / coding["ru_count"], "settings": settings,
            "input": hashlib.sha256((folder / "inputs/input.json").read_bytes()).hexdigest(),
            "passes": [ru for ru in units if result["metrics"]["per_slot_results"][ru]["passed"]],
            "choices": len(choices), "disagreements": sum(e["preferred"] != e["ranked"] for e in choices),
            "usage": counts(folder, group, grades)}


def paired(values, seed):
    result = {"mean": mean(values), "positive": sum(x > 0 for x in values), "negative": sum(x < 0 for x in values)}
    if len(values) >= 2:
        rng = Random(seed)
        samples = sorted(sum(rng.choices(values, k=len(values))) / len(values) for _ in range(10000))
        result["bootstrap95"] = [samples[249], samples[9749]]
    return result


def conversion(rows):
    correct = [(unit in r["passes"]) for r in rows for unit, score in r["scores"].items() if score == 1]
    return dict(understood=len(correct), delivered=sum(correct), missed=len(correct) - sum(correct),
                rate=mean(correct) if correct else None)


def compare(rows, tasks, seed=20261219):
    if not tasks or not rows:
        raise ValueError("Empty experiment")
    table = {(r["task"], r["group"]): r for r in rows}
    if len(table) != len(rows) or set(table) != {(task, group) for task in tasks for group in GROUPS}:
        raise ValueError("Incomplete or duplicate conditions")
    if any(r["settings"] != rows[0]["settings"] for r in rows):
        raise ValueError("Group settings differ")
    for task in tasks:
        if len({table[task, g]["input"] for g in GROUPS}) != 1:
            raise ValueError("Task inputs differ")
    metrics = ("cs", "ru", "resolved", "rounds")
    averages = {g: {k: mean(table[t, g][k] for t in tasks) for k in metrics} for g in GROUPS}
    diffs = {}
    for a, b in [("G2", "G1"), ("G1", "G0"), ("G2-P", "G1"), ("G2", "G2-P")]:
        diffs[f"{a} vs {b}"] = {k: paired([table[t, a][k] - table[t, b][k] for t in tasks], seed)
                                 for k in metrics}
    result = {"tasks": list(tasks), "seed": seed, "means": averages, "paired": diffs, "rows": rows}
    if rows[0]["settings"].get("version", 1) >= 2:
        result["conversion"] = {g: conversion([table[t, g] for t in tasks]) for g in GROUPS}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=["013", "pilot", "formal"], required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("roots", nargs="+", type=Path, help="One or more result roots with completed run folders")
    args = parser.parse_args()
    split = read(Path(__file__).with_name("sweclar") / "split.json")
    tasks = ["SWECLAR-013"] if args.split == "013" else list(split[args.split])
    rows = []
    for root in args.roots:
        for file in sorted(root.glob("*/grading/summary.json")):
            folder = file.parent.parent
            if read(folder / "protocol.json")["task"] in tasks:
                rows.append(run_row(folder))
    data = compare(rows, tasks, split["seed"])
    if args.output:
        save_once(args.output, data)
    print(json.dumps(data["means"], indent=2))


if __name__ == "__main__":
    main()
