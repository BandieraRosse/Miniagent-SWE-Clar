"""Offline audit and paired comparisons for one protocol 4 split at a time."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
from statistics import mean

from miniagent.clarification.controller import Interview
from miniagent.clarification.policy import text

from .analyze_sweclar import paired, selection_counts
from .pilot_status import _checks, _folder, _observed, bounded_difference, progress, supplemental_folder, turn_lengths
from .review_sweclar import observed
from .sweclar.grade import read, save_once
from .sweclar.plan import DYNAMIC_GROUPS, load_split


def decision_turn(interview, plan, event):
    """Count opportunities before propose() updates the history for this turn."""
    review = interview.review
    live = [item for item in plan["candidates"] if item["id"] not in event["excluded"]]
    core = [item["id"] for item in live if item["id"] in event["revisited"]
            and item["impact"] == review.open[item["id"]]["impact"] == "core"
            and review.open[item["id"]]["status"] == "deferred"]
    after_risk = "risk" in review.asked and "core" not in review.asked
    promoted = bool(core) and (after_risk or interview.remaining == 1)
    return dict(eligible=len(live), revisited=bool(event["revisited"]), deferred_core=bool(core),
                promoted=promoted, switched=event["selected"] != event["static"])


def replay(folder, group, rounds, *, turns=None):
    """Validate the selected option against the frozen pair, not against grade labels."""
    dialogue = read(folder / "dialogue.json")
    interview = Interview(3, dynamic=group == "G2-D", workflow_first=group in ("G2-W", "G2-W+"))
    for index, event in enumerate(dialogue["events"], 1):
        plan = read(folder / f"question-{index}.json")["answer"]
        if turns is not None and interview.review and event["selected"]:
            turns.append(decision_turn(interview, plan, event))
        question = interview.propose(plan)
        if event != interview.events[-1]:
            raise ValueError("Selection differs from replay")
        if question:
            exchange = read(folder / f"exchange-{index}.json")
            if text(question["question"]) != exchange["question"]:
                raise ValueError("Selected question was not the one sent")
            interview.answer(exchange["reply"])
    if (interview.messages != read(folder / "frozen.json")["evidence"]["messages"] or
            interview.state != dialogue["decisions"] or len(interview.messages) != 2 * rounds):
        raise ValueError("Decision replay differs from the frozen conversation")
    events = [event for event in interview.events if event["selected"]]
    stats = selection_counts(folder, events)
    if group == "G2-D":
        stats.update(revisited_turns=sum(bool(e["revisited"]) for e in events),
                     dynamic_switches=sum(e["static"] != e["selected"] for e in events),
                     partial_turns=sum(bool(e["partial"]) for e in events))
    return stats


def decision_report(root, report):
    """Post-hoc check of how often a deferred core decision could change the order."""
    rows = {}
    for row in report["rows"]:
        if row["group"] == "G2-D" and row["rounds"] is not None:
            task = row["task"]
            rows[task] = []
            replay(root / (task + "-G2-D"), "G2-D", row["rounds"], turns=rows[task])
    turns = [turn for task_turns in rows.values() for turn in task_turns]
    counts = {key: sum(t[key] for t in turns) for key in ("revisited", "deferred_core", "promoted", "switched")}
    counts.update(turns=len(turns), promoted_with_choice=sum(t["promoted"] and t["eligible"] > 1 for t in turns))
    return dict(protocol=4, split=report["split"], counts=counts, by_task=rows)


def check_interruption(folder, status):
    if status.get("record_type") != "reconstructed_interruption":
        return
    grade = status["grade"]
    files = grade["verdict_sha256"]
    expected = {f"RU-{i+1:03d}" for i in range(grade["saved_before_pause"])}
    if not grade["interrupted_by_user"] or set(files) != expected:
        raise ValueError("Invalid interruption record")
    for ru, digest in files.items():
        if hashlib.sha256((folder / "grading" / (ru + ".json")).read_bytes()).hexdigest() != digest:
            raise ValueError("Previously saved verdict changed after pause")


def read_condition(root, task, group, checks):
    folder, attempts = _folder([root], task, group)
    check_interruption(folder, attempts[-1])
    _checks(folder, task, group, checks)
    protocol = checks["protocol"]
    if (protocol["version"], protocol["rounds"]) != (4, 3):
        raise ValueError("Expected the protocol 4 three-turn experiment")
    row = _observed(folder, task, group)
    if attempts[-1]["complete"] and (row["ru"] is None or row["cs"] is None):
        raise ValueError("Completed condition missing results")
    row["attempts"] = attempts
    row["conflicts"] = sorted(p.stem for p in folder.glob("grading/RU-???.json")
                              if read(p)["verdict"]["reference_conflict"])
    if row["rounds"] is not None:
        row["turn_chars"] = turn_lengths(folder, row)
        row.update(question_chars=sum(row["turn_chars"]["questions"]), reply_chars=sum(row["turn_chars"]["replies"]))
        if group != "G1":
            row.update(replay(folder, group, row["rounds"]))
    return row


def contrast(pairs, seed, bounded=True):
    matched = [(a, b) for a, b in pairs if a is not None and b is not None]
    delta = [a - b for a, b in matched]
    result = dict(planned=len(pairs), matched=len(delta), observed=mean(delta) if delta else None,
                  wins=sum(x > 0 for x in delta), ties=delta.count(0), losses=sum(x < 0 for x in delta))
    if bounded:
        result["bounds"] = bounded_difference(pairs)["bounds"]
    if matched:
        result.update(left=mean(a for a, _ in matched), right=mean(b for _, b in matched))
    if len(delta) == len(pairs) and len(delta) > 1:
        result["bootstrap95"] = paired(delta, seed)["bootstrap95"]
    return result


def describe(rows):
    values = {k: observed([r for r in rows if k in r], k)
              for k in ("cs", "ru", "rounds", "question_chars", "reply_chars")}
    values.update(planned=len(rows), passed=sum(row.get("resolved") is True for row in rows),
                  linked=sum(r["cs"] is not None and r["ru"] is not None for r in rows),
                  stops=dict(Counter(r.get("stop", "interrupted") for r in rows)))
    for field in ("multiple_eligible", "policy_differences", "revisited_turns", "dynamic_switches", "partial_turns"):
        if any(field in r for r in rows):
            values[field] = sum(r.get(field, 0) for r in rows)
    return values


def summarize(rows, tasks, seed, *, groups=DYNAMIC_GROUPS, pairs=(("G2-D", "G1"), ("G2-D", "G2"))):
    table = {(row["task"], row["group"]): row for row in rows}
    if len(rows) != len(table) or set(table) != {(t, g) for t in tasks for g in groups}:
        raise ValueError("Expected exactly one row for each scheduled condition")
    summaries = {g: describe([table[t, g] for t in tasks]) for g in groups}
    contrasts = {}
    for candidate, other in pairs:
        metrics = {}
        for key in ("cs", "ru", "rounds", "question_chars", "reply_chars"):
            values = [(table[t, candidate].get(key), table[t, other].get(key)) for t in tasks]
            metrics[key] = contrast(values, seed, bounded=key in ("cs", "ru"))
        # IS uses all scheduled tasks. Keep actual missing outcomes explicit in the rows.
        outcomes = [(int(table[t, candidate]["resolved"] is True), int(table[t, other]["resolved"] is True))
                    for t in tasks]
        metrics["is"] = contrast(outcomes, seed, bounded=False)
        contrasts[candidate + " vs " + other] = metrics
    return dict(groups=summaries, contrasts=contrasts)


def export(root, split, supplement=None):
    tasks = load_split(split)
    manifest = read(root / "manifest.json")
    if (manifest["protocol"] != 4 or not manifest["score"] or
            list(manifest["tasks"].items()) != list(tasks.items())):
        raise ValueError("Wrong split, protocol or order")
    plan = Path(__file__).with_name("sweclar") / "dynamic.json"
    if hashlib.sha256(plan.read_bytes()).hexdigest() != manifest["inputs"]["experiments/sweclar/dynamic.json"]:
        raise ValueError("Split file changed")
    seed = read(plan)["seed"]
    checks = {}
    rows = [read_condition(root, t, g, checks) for t in tasks for g in DYNAMIC_GROUPS]
    if supplement:
        if split != "holdout" or read(supplement / "manifest.json") != manifest:
            raise ValueError("Only matching holdout network supplements are supported")
        for index, original in enumerate(rows):
            t, g = original["task"], original["group"]
            if supplemental_folder(root, supplement, t, g).parent == supplement:
                replacement = read_condition(supplement, t, g, checks)
                replacement["attempts"] = original["attempts"] + replacement["attempts"]
                rows[index] = replacement
        extra = {r["task"] + "-" + r["group"] for r in rows if len(r["attempts"]) > 1}
        if extra != {folder.name for folder in supplement.iterdir() if folder.is_dir()}:
            raise ValueError("Unexpected extra task or group")
        return dict(protocol=4, split=split, seed=seed, sensitivity=True,
                    supplemental_rows=[r for r in rows if len(r["attempts"]) > 1],
                    **summarize(rows, tasks, seed))
    return dict(protocol=4, split=split, seed=seed, tasks=list(tasks), rows=rows,
                **summarize(rows, tasks, seed))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--split", choices=("dev1", "dev2", "holdout"), required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--decisions", type=Path, help="Write a separate G2-D decision audit for the original split")
    parser.add_argument("--supplement", type=Path, help="Separate sensitivity analysis for zero-response outages")
    parser.add_argument("--progress", action="store_true")
    args = parser.parse_args()
    if args.decisions and (args.supplement or args.progress):
        parser.error("--decisions requires the original split without --progress or --supplement")
    if args.progress:
        print(json.dumps(progress([args.root], load_split(args.split)), indent=2))
    else:
        report = export(args.root, args.split, args.supplement)
        if args.output:
            save_once(args.output, report)
        if args.decisions:
            save_once(args.decisions, decision_report(args.root, report))
        print(json.dumps({k: report[k] for k in ("groups", "contrasts")}, indent=2))
