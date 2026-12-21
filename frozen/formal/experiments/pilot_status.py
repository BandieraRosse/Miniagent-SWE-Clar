"""Account for all scheduled conditions, including interrupted stages."""

import argparse
import hashlib
import json
from pathlib import Path
from statistics import mean

from miniagent.clarification.policy import text

from .analyze_sweclar import read_scores, run_row
from .sweclar.grade import read, save_once
from .sweclar.plan import GROUPS
from .sweclar.report import summarize


def bounded_difference(pairs):
    """Worst and best task-average differences with missing scores in [0,1]."""
    observed = [a - b for a, b in pairs if a is not None and b is not None]
    low = [(a if a is not None else 0) - (b if b is not None else 1) for a, b in pairs]
    high = [(a if a is not None else 1) - (b if b is not None else 0) for a, b in pairs]
    return dict(planned=len(pairs), matched=len(observed), observed=mean(observed) if observed else None,
                bounds=[mean(low), mean(high)])


def _folder(roots, task, group):
    name = f"{task}-{group}"
    folders = [root / name for root in roots if (root / name).is_dir()]
    if len(folders) not in (1, 2):
        raise ValueError(f"Missing or duplicate pilot folder for {name}")
    attempts = [read(folder.with_suffix(".status.json")) for folder in folders]
    if any((s["task"], s["group"]) != (task, group) for s in attempts):
        raise ValueError("Wrong status file")
    if len(folders) == 2:
        first, second = folders
        if first.samefile(second) or not (second / "reused.json").exists():
            raise ValueError("Duplicate pilot condition")
        for file in ("protocol.json", "question-1.json", "inputs/input.json", "prompts.json"):
            if (first / file).read_bytes() != (second / file).read_bytes():
                raise ValueError("Changed first proposal or protocol")
        first_hash = hashlib.sha256((first / "question-1.json").read_bytes()).hexdigest()
        if (attempts[0]["complete"] or (first / "exchange-1.json").exists() or
                (first / "dialogue.json").exists() or read(second / "reused.json")["sha256"] != first_hash):
            raise ValueError("Unexpected repeated condition")
    return folders[-1], attempts


def _observed(folder, task, group):
    graded = (folder / "grading/summary.json").is_file()
    result = folder / f"{group}-evaluation/result.json"
    if graded and result.is_file():
        return run_row(folder)
    row = dict(task=task, group=group, cs=None, ru=None, resolved=None, rounds=None)
    if (folder / "dialogue.json").is_file():
        dialogue = read(folder / "dialogue.json")
        row.update(rounds=dialogue["rounds"], stop=dialogue["stop"])
    if graded:
        row.update(read_scores(folder, task)[0])
    if result.is_file():
        coding = summarize(read(result))
        if coding["task"] != task:
            raise ValueError("Task mismatch")
        row.update(coding, ru=coding["ru_passed"] / coding["ru_count"])
    return row


def _checks(folder, task, group, checks):
    protocol = read(folder / "protocol.json")
    if protocol.pop("task") != task or protocol.pop("group") != group or protocol["trace"]:
        raise ValueError("Wrong task, group or coding condition")
    if hashlib.sha256((folder / "prompts.json").read_bytes()).hexdigest() != protocol["prompts_sha256"]:
        raise ValueError("Prompt changed")
    metadata = {"protocol": protocol, task: read(folder / "inputs/input.json")}
    manifest = folder / "grading/manifest.json"
    if manifest.exists():
        info = read(manifest)
        metadata["judge"] = {k: info[k] for k in ("helper", "prompt", "profile")}
    for key, value in metadata.items():
        if checks.setdefault(key, value) != value:
            raise ValueError(f"Inconsistent inputs for {key}")


def no_response(folder):
    status = read(folder.with_suffix(".status.json"))
    if status["run"].get("errors") != ["miniagent.transport.APIError"]:
        return False
    if list(folder.glob("exchange-*.json")) or list(folder.glob("question-[0-9].json")):
        return False
    if (folder / "audit.json").exists() or (folder / (status["group"] + ".json")).exists():
        return False
    records = [read(p) for p in folder.glob("*-error.json")]
    return bool(records) and all(e["error"] == "APIError" and e["tool_calls"] == 0 and e["usage"] == {}
                                 and len(e["request_settings"]) == 1 for e in records)


def supplemental_folder(root, extra, task, group):
    original = root / f"{task}-{group}"
    if no_response(original) != (extra / original.name).is_dir():
        raise ValueError("Supplement must cover exactly the cases without a response")
    if not (extra / original.name).is_dir():
        return original
    for name in ("protocol.json", "inputs/input.json", "prompts.json"):
        if (original / name).read_bytes() != (extra / original.name / name).read_bytes():
            raise ValueError("Supplement changed the input or protocol")
    return extra / original.name


def turn_lengths(folder, row, *, verify_exchanges=False):
    """Count approved questions and replies without exporting the dialogue."""
    messages = read(folder / "frozen.json")["evidence"]["messages"]
    if [m["role"] for m in messages] != ["candidate", "client"] * row["rounds"]:
        raise ValueError("Turn count or roles differ from the frozen dialogue")
    questions = []
    for index, message in enumerate(messages[::2], 1):
        question = message["content"]
        if verify_exchanges:
            # _action sends text(raw) while Interview retains the selected proposal.
            sent = read(folder / f"exchange-{index}.json")["question"]
            if text(question) != sent:
                raise ValueError("Frozen question differs from the one sent")
            question = sent
        questions.append(len(question))
    if "usage" in row and sum(questions) != row["usage"]["question_chars"]:
        raise ValueError("Question lengths differ from the exchanges")
    return dict(questions=questions, replies=[len(m["content"]) for m in messages[1::2]])


def report(roots, tasks, *, supplement=None, workflow=False):
    if supplement and (len(roots) != 1 or read(roots[0] / "manifest.json") != read(supplement / "manifest.json")):
        raise ValueError("Expected one original batch and an identical supplemental protocol")
    rows, checks = {}, {}
    groups = ("G1", "G2") if workflow else GROUPS
    for task in tasks:
        for group in groups:
            folder, attempts = _folder(roots, task, group)
            if supplement and supplemental_folder(roots[0], supplement, task, group) != folder:
                folder, additional = _folder([supplement], task, group)
                attempts.extend(additional)
            _checks(folder, task, group, checks)
            row = _observed(folder, task, group)
            if workflow and row["rounds"] is not None and (folder / "frozen.json").exists():
                row["turn_chars"] = turn_lengths(folder, row)
            if attempts[-1]["complete"] and (row["ru"] is None or row["cs"] is None):
                raise ValueError("Completed run missing results")
            row["attempts"] = attempts
            rows[task, group] = row
    if (checks["protocol"].get("version") == 3) != workflow:
        raise ValueError("Protocol 3 must be analyzed separately from the original four groups")
    contrasts = {}
    pairs = [("G2", "G1")]
    if not workflow:
        pairs.extend([("G1", "G0"), ("G2-P", "G1"), ("G2", "G2-P")])
    for a, b in pairs:
        contrasts[f"{a} vs {b}"] = {
            k: bounded_difference([(rows[t, a][k], rows[t, b][k]) for t in tasks])
            for k in ("cs", "ru")
        }
    data = dict(tasks=list(tasks), contrasts=contrasts, rows=list(rows.values()))
    if workflow:
        data.update(protocol=3, labels={"G1": "free", "G2": "G2-W (workflow first)"})
    return data


def progress(roots, tasks):
    complete, failed, started, waiting = [], [], [], []
    for task, groups in tasks.items():
        for group in groups:
            name = f"{task}-{group}"
            folders = [root / name for root in roots if (root / name).is_dir()]
            if not folders:
                waiting.append(name)
                continue
            status = folders[-1].with_suffix(".status.json")
            if not status.exists():
                started.append(name)
                continue
            try:
                finished = read(status)["complete"]
            except json.JSONDecodeError:
                started.append(name)
                continue
            (complete if finished else failed).append(name)
    return dict(planned=sum(map(len, tasks.values())), completed=len(complete), failed=failed,
                started_without_status=started, waiting=len(waiting))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("roots", nargs="+", type=Path, help="Batch roots in chronological order")
    parser.add_argument("--split", choices=["pilot", "formal"], default="pilot")
    parser.add_argument("--workflow", action="store_true", help="Check only the protocol 3 pair")
    parser.add_argument("--progress", action="store_true", help="Check scheduling without reading scores")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    split = read(Path(__file__).with_name("sweclar") / "split.json")
    tasks = split[args.split]
    if args.workflow:
        tasks = {t: [g for g in order if g in ("G1", "G2")] for t, order in tasks.items()}
    if args.progress:
        print(json.dumps(progress(args.roots, tasks), indent=2))
        raise SystemExit()
    data = report(args.roots, tasks, workflow=args.workflow)
    if args.output:
        save_once(args.output, data)
    print(json.dumps(data["contrasts"], indent=2))
